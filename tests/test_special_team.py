"""Offline projections only: no receipt writes, quote or provider calls."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import math
from statistics import NormalDist

import pytest

from handball_lines import probabilities
from handball_pilot_model import ScoreDistribution, predict_score_distribution
from handball_publication import HandballSelection
from multi_sport_recommendations import ESPORTS_MODEL_VERSION

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
START = NOW + timedelta(hours=3)


def _selection():
    return HandballSelection(
        'DE:39:2026:501', 'Bundesliga', 'Alpha', 'Beta', START, 'home', .60, START,
        fixture=(39, 2026, 11, 22, START.isoformat()), decided_at=NOW,
        outcome_probabilities=(.60, .10, .30),
        line_fit=ScoreDistribution(32.5, 29.5, 4., 3., 5., 2., 60),
    )


def test_handball_is_29_5_not_30_5_and_33_agrees_with_frozen_lines():
    from special_team import handball

    row = vars(_selection())
    result = handball([row], now=NOW)
    regular = probabilities(row['line_fit'])
    assert result == pytest.approx({
        'HOME_30': NormalDist().cdf(.75),
        'HOME_33': regular['home_over_32.5'],
        'AWAY_30': .5,
        'AWAY_33': regular['away_over_32.5'],
    })
    assert 'home_over_29.5' not in regular   # persisted reference keys stay unchanged
    assert result['HOME_30'] > regular['home_over_30.5'] > result['HOME_33']
    assert handball([dict(row, reference_quote={'odds': 1.01})]) == result
    assert row == vars(_selection())


def test_handball_opposing_defence_and_home_role_move_forecasts():
    from special_team import handball

    def forecast(*, defend=0, edge=0):
        history = [(i, j, 30 + (k+i) % 3 + edge - defend * (j == 22), 30 + (k+j) % 3 - defend * (i == 22))
                   for k in range(5) for i in (11, 22, 33, 44) for j in (11, 22, 33, 44) if i != j]
        fit = predict_score_distribution(history, home_id=11, away_id=22, weights=[1.] * len(history))
        return handball([vars(replace(_selection(), line_fit=fit))])

    base = forecast()
    assert forecast(defend=2)['HOME_30'] < base['HOME_30'] < forecast(edge=1)['HOME_30']


@pytest.mark.parametrize('changes', [
    {'line_fit': None}, {'fixture': None}, {'event_id': 'FR:39:2026:501'},
    {'event_id': 'DE:39:2025:501'}, {'event_id': 'DE:39:2026:0'}, {'away': 'ALPHA'},
    {'fixture': (39, 2026, 22, 22, START.isoformat())}, {'fixture': (39, 2026, 11, 22, NOW.isoformat())},
    {'starts_at': START.replace(tzinfo=None)}, {'decided_at': START},
    {'decided_at': START - timedelta(hours=37)}, {'expires_at': NOW},
    {'line_fit': replace(_selection().line_fit, home_sd=0.)},
    {'line_fit': replace(_selection().line_fit, away=math.nan)},
    {'line_fit': replace(_selection().line_fit, games=39)},
    {'line_fit': replace(_selection().line_fit, games=True)},
    {'line_fit': replace(_selection().line_fit, home_edge=math.inf)},
])
def test_handball_missing_or_unbound_fit_does_not_reconstruct_from_winner(changes):
    from special_team import handball

    assert handball([dict(vars(_selection()), **changes)]) == {}


def _series(length=3, chance=.648, selected='Alpha'):
    elo_gap = 400 * math.log10(chance / (1 - chance))
    return dict(
        sport='E-Sport', source='esports_shadow', market_key='H2H',
        key='esports-501', provider_event_id='501', fixture_source='pandascore',
        competitor_a='Alpha', competitor_b='Beta', competitor_a_id='11', competitor_b_id='22',
        selected_competitor=selected, probability=chance, model_version=ESPORTS_MODEL_VERSION,
        scheduled_start=START.isoformat(), modeled_at=NOW.isoformat(), input_cutoff_at=NOW.isoformat(),
        context_evidence=dict(
            schema='esports-card-basis-v1', series_type=length, provider_event_id='501',
            modeled_at=NOW.isoformat(), competitor_a='Alpha', competitor_b='Beta',
            elo_a=1500. + (elo_gap if selected == 'Alpha' else -elo_gap), elo_b=1500.,
        ),
    )


@pytest.mark.parametrize('source', ['esports_shadow', 'automated_wettfinder_forecast'])
def test_bo3_map_plus_1_5_wins_even_when_losing_1_2_and_follows_selected_side(source):
    from special_team import esports

    # A 60% map favourite wins a Bo3 with .648, NOT .648 per map.
    row = dict(_series(), source=source)
    result = esports([row], now=NOW)
    assert result == pytest.approx({'MAP_PLUS_1_5_HOME': .84, 'MAP_PLUS_1_5_AWAY': .64})
    assert esports([_series(selected='Beta')]) == pytest.approx(
        {'MAP_PLUS_1_5_HOME': .64, 'MAP_PLUS_1_5_AWAY': .84})
    assert esports([dict(row, reference_quote={'odds': 11.}, minimum_odds=1.20)]) == result
    assert row == dict(_series(), source=source)


def test_bo5_plus_1_5_needs_two_maps_but_plus_2_5_only_one():
    from special_team import esports

    # In a fair Bo5 the chances are 11/16 and 7/8. No Bo3 shortcut.
    assert esports([_series(5, .5)]) == pytest.approx({
        'MAP_PLUS_1_5_HOME': .6875, 'MAP_PLUS_1_5_AWAY': .6875,
        'MAP_PLUS_2_5_HOME': .875, 'MAP_PLUS_2_5_AWAY': .875,
    })
    row = _series(5, .68256)
    result = esports([row])
    assert result == pytest.approx({
        'MAP_PLUS_1_5_HOME': .68256 + 6 * .6**2 * .4**3,
        'MAP_PLUS_1_5_AWAY': .31744 + 6 * .4**2 * .6**3,
        'MAP_PLUS_2_5_HOME': 1 - .4**3, 'MAP_PLUS_2_5_AWAY': 1 - .6**3,
    })
    assert esports([dict(row, probability=.6826)])  # two decimals in percentage points
    assert not esports([dict(row, probability=.6827)])


@pytest.mark.parametrize('changes', [
    {'sport': 'Tennis'}, {'source': 'tennis_shadow'}, {'fixture_source': 'NHL'},
    {'market_key': 'TOTALS'}, {'key': 'esports-502'}, {'provider_event_id': None},
    {'selected_competitor': 'Beta'}, {'selected_competitor': 'unknown'}, {'competitor_b_id': '11'},
    {'modeled_at': START.isoformat()}, {'input_cutoff_at': START.isoformat()},
    {'scheduled_start': NOW.isoformat()}, {'model_version': 'old'}, {'context_evidence': None},
    {'probability': .48}, {'probability': math.nan}, {'probability': True}, {'probability': 64.8},
])
def test_invalid_esports_forecast_blocks_projection(changes):
    from special_team import esports

    assert esports([dict(_series(), **changes)]) == {}


@pytest.mark.parametrize('changes', [
    {'schema': 'other'}, {'competitor_a': 'Beta'}, {'provider_event_id': '502'},
    {'modeled_at': START.isoformat()}, {'elo_b': 2500.}, {'elo_a': math.inf},
    *({'series_type': x} for x in (None, 1, 2, '3', True, 3., 7)),
])
def test_invalid_format_identity_or_elo_blocks_projection(changes):
    from special_team import esports

    row = _series()
    row['context_evidence'].update(changes)
    assert esports([row]) == {}


def test_no_double_counting_invalid_time_or_partial_input():
    from special_team import esports, handball

    for predict, row in ((handball, vars(_selection())), (esports, _series())):
        for rows in (None, [], [None], [{}], [row, row]):
            assert predict(rows) == {}
        assert not predict([row], now=NOW.replace(tzinfo=None))
        assert not predict([row], now=NOW - timedelta(seconds=1))
        assert not predict([row], now=START)


def test_real_handball_reader_only_transports_validated_lines(tmp_path, monkeypatch):
    from handball_pilot import run_europe
    from handball_publication import read_handball_model_selections
    from special_team import handball
    from tests.test_handball_lines import LeagueFeed, NOW as feed_time

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    run_europe(LeagueFeed(), directory=tmp_path, clock=lambda: feed_time)
    selections = read_handball_model_selections(now=feed_time, directory=tmp_path)
    assert len(selections) == 5
    for selection in selections:
        actual = handball([vars(selection)], now=feed_time)
        assert actual.keys() == {'HOME_30', 'HOME_33', 'AWAY_30', 'AWAY_33'}
        assert actual['HOME_33'] == probabilities(selection.line_fit)['home_over_32.5']


@pytest.mark.parametrize('length', [3, 5])
def test_frozen_esports_row_survives_wettfinder_bridge_until_revision(tmp_path, monkeypatch, length):
    import ev_signal_sources as sources
    from esports_shadow import EsportsShadowLog
    from special_team import esports
    from tests.test_esports_shadow import _match
    from wettfinder_automation import _signal_record

    db = tmp_path / 'esports.db'
    monkeypatch.setattr(sources, 'ESPORTS_DB', db)
    log = EsportsShadowLog(db)
    match = _match() | {'series_type': length}
    assert log.log_predictions([match]) == 1
    now = datetime.now(timezone.utc)
    signal, = sources.esports_signals(db, require_released=False, now=now)
    raw = _signal_record(signal)
    snapshot = ({'model_candidates': [raw], 'target_search_date': now.date().isoformat()}, now, [])

    def current():
        return sources.automated_wettfinder_forecasts(tmp_path / 'latest.json', now=now, _loaded=snapshot)

    forecast, = current()
    projected = esports([raw], now=now)
    assert len(projected) == (2 if length == 3 else 4)
    assert projected == esports([vars(forecast)], now=now)
    assert log.log_predictions([match | {'series_type': 8-length}]) == 0
    assert current() == []
