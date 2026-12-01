from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from types import SimpleNamespace

import pytest

from esports_shadow import EsportsShadowLog
from ev_signal_sources import esports_signals
from riskobet_candidates import adapt_esports_shadow
from tests.test_esports_shadow import _match


_SETTLE_AT = datetime(2099, 8, 4, tzinfo=timezone.utc)


def _stored_forecast(db):
    with closing(sqlite3.connect(db)) as connection:
        return connection.execute('SELECT * FROM esports_shadow_predictions WHERE match_id=55').fetchone()


@pytest.mark.parametrize('changed', [
    {'begin_at': '2099-08-03T18:00:00Z'},
    {'team1_id': 40, 'team1': 'Different team'},
    {'series_type': 5},
])
def test_verified_fixture_revision_hides_stale_pick_without_rewriting_first_prediction(tmp_path, changed):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)
    original = _match()
    assert log.log_predictions([original]) == 1
    initial = _stored_forecast(db)
    # A changed matchup without enough modeling history must still revoke the
    # old row. An unchanged second scan may not reactivate a superseded row.
    assert log.log_predictions([original | changed | {'team1_history': []}]) == 0
    assert log.log_predictions([original]) == 0
    assert _stored_forecast(db) == initial
    assert esports_signals(db, require_released=False) == []
    assert adapt_esports_shadow(db) == ()
    assert log.superseded_fixture_count() == 1


def test_equivalent_timezone_and_provider_team_order_are_not_a_revision(tmp_path):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)
    original = _match()
    assert log.log_predictions([original]) == 1
    reordered = original | {'begin_at': '2099-08-01T20:00:00+02:00',
                            'team1_id': original['team2_id'], 'team2_id': original['team1_id'],
                            'team1': original['team2'], 'team2': original['team1']}
    assert log.log_predictions([reordered]) == 0
    assert len(esports_signals(db, require_released=False)) == 1
    assert len(adapt_esports_shadow(db)) == 1


@pytest.mark.parametrize('changed', [
    {'scheduled_at': '2099-08-03T18:00:00Z'},
    {'series_type': 5},
    {'team1_id': 40, 'winner_team_id': 40},
])
def test_revised_terminal_result_cannot_be_credited_to_frozen_match(tmp_path, changed):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)
    original = _match() | {'provider_scheduled_at': '2099-08-01T18:00:00Z'}
    assert log.log_predictions([original]) == 1
    initial = _stored_forecast(db)
    result = {'scheduled_at': '2099-08-01T18:00:00Z', 'series_type': 3, 'team1_id': 7, 'team2_id': 8,
              'winner_team_id': 7, 'score1': 2, 'score2': 0, 'termination': 'normal'} | changed
    assert log.settle_open(lambda _: result, now=_SETTLE_AT) == 0
    assert _stored_forecast(db) == initial
    assert log.superseded_fixture_count() == 1

    def unexpected_request(_):
        pytest.fail('Verified superseded games must not consume more result quota')

    assert log.settle_open(unexpected_request, now=_SETTLE_AT) == 0
    assert log.settlement_diagnostics['checked'] == 0


def test_cached_wettfinder_and_riskobet_views_hide_only_the_revised_match(tmp_path, monkeypatch):
    import ev_signal_sources as sources
    from riskobet_ui import RiskBetView, upcoming_riskobet_candidates
    from wettfinder_automation import _signal_record

    db = tmp_path / 'esports.db'
    monkeypatch.setattr(sources, 'ESPORTS_DB', db)
    log = EsportsShadowLog(db)
    original = _match()
    other = _match(56)
    assert log.log_predictions([original, other]) == 2
    now = datetime.now(timezone.utc)
    archived = [_signal_record(signal) for signal in esports_signals(db, require_released=False, now=now)]
    snapshot = ({'model_candidates': archived, 'target_search_date': now.date().isoformat()}, now, [])
    artifact = tmp_path / 'wettfinder_latest.json'
    risk = adapt_esports_shadow(db, as_of=now)
    assert len(risk) == 2
    view = RiskBetView('test-run', 'COMPLETED', now, now,
        tuple(candidate for entry in risk for candidate in entry.candidates), (),
        {entry.snapshot.snapshot_id: entry.snapshot for entry in risk})

    def wettfinder_ids():
        return {signal.provider_event_id for signal in
                sources.automated_wettfinder_forecasts(artifact, now=now, _loaded=snapshot)}

    def riskobet_events():
        return {candidate.event_key for candidate in upcoming_riskobet_candidates(view, now=now, esports_db_path=db)}

    assert wettfinder_ids() == {'55', '56'}
    assert len(riskobet_events()) == 2
    assert log.log_predictions([original | {'series_type': 5}]) == 0
    assert wettfinder_ids() == {'56'}
    assert riskobet_events() == {risk[1].snapshot.event_key}
    assert len(archived) == 2


def test_legacy_frozen_begin_at_is_not_compared_with_distinct_terminal_announced_date(tmp_path):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)
    assert log.log_predictions([_match()]) == 1  # no historical provider_scheduled_at receipt
    result = {'scheduled_at': '2099-08-01T17:58:00Z', 'series_type': 3,
              'team1_id': 7, 'team2_id': 8, 'winner_team_id': 7,
              'score1': 2, 'score2': 1, 'termination': 'normal'}
    assert log.settle_open(lambda _: result, now=_SETTLE_AT) == 1
    assert log.summary()['hits'] == 1


@pytest.mark.parametrize('conflicting_duplicate', [False, True])
def test_already_fetched_schedule_outside_model_horizon_only_revokes_when_unambiguous(
    tmp_path, monkeypatch, conflicting_duplicate,
):
    from scanners.esports_scanner import EsportsScanner

    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)
    assert log.log_predictions([_match()]) == 1
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.api_key = 'offline'
    scanner.pandascore_base, scanner.headers = 'https://pandascore.test', {}
    raw = {'id': 55, 'begin_at': '2099-08-07T18:00:00Z', 'number_of_games': 3,
           'status': 'not_started', 'opponents': [{'opponent': {'id': 7, 'name': 'Alpha'}},
                                                  {'opponent': {'id': 8, 'name': 'Beta'}}]}
    rows = [raw]
    if conflicting_duplicate:
        rows.append(raw | {'begin_at': '2099-08-06T18:00:00Z'})
    calls = []

    def get(url, **_):
        calls.append(url)
        return SimpleNamespace(status_code=200, json=lambda: rows)

    monkeypatch.setattr('scanners.esports_scanner.requests.get', get)
    assert scanner.get_wettfinder_matches('cs2', now=datetime(2099, 8, 1, 15, tzinfo=timezone.utc)) == []
    assert calls == ['https://pandascore.test/csgo/matches/upcoming']
    assert log.log_predictions([], fixture_observations=scanner.wettfinder_fixture_observations) == 0
    assert log.superseded_fixture_count() == (0 if conflicting_duplicate else 1)
