from copy import deepcopy
from datetime import datetime, timedelta, timezone
from math import log

import pytest


DECIDED = datetime(2026, 11, 25, 7, tzinfo=timezone.utc)
KICKOFF = DECIDED + timedelta(hours=10)


def _review(rows):
    from handball_market_review import review_handball_market

    return review_handball_market(iter(rows))


def _forecast(**changes):
    return {
        'fixture': [39, 2026, 1, 2, KICKOFF.isoformat()],
        'p': {'home': .5, 'draw': .2, 'away': .3},
        'decided_at': DECIDED.isoformat(),
        'price_source_at': (DECIDED - timedelta(minutes=5)).isoformat(),
        'price_observed_at': (DECIDED + timedelta(minutes=10)).isoformat(),
        'odds': {'Book A': [2., 4., 4.], 'Book B': [4., 2., 4.]},
        'result': 'draw',
        **changes,
    }


def test_home_choices_are_frozen_before_prices_and_split_by_calendar():
    from handball_market_review import home_win_review

    win = _forecast(result='home')
    lose = _forecast(odds={'a': [1.2, 4., 5.]})
    later = KICKOFF + timedelta(days=12)
    lose.update(fixture=[40, 2026, 1, 2, later.isoformat()],
                decided_at=(later-timedelta(hours=2)).isoformat(),
                price_observed_at=(later-timedelta(hours=2)).isoformat(),
                price_source_at=(later-timedelta(hours=2)).isoformat())
    low = _forecast(result='home', odds={'a': [1.19, 4., 6.]},
                    fixture=[41, 2026, 3, 4, KICKOFF.isoformat()])
    away = _forecast(result='home', p={'home': .3, 'away': .5, 'draw': .2})
    r = home_win_review([win, lose, low, away], later+timedelta(days=1))
    assert (r['n'], r['hits'], r['priced'], r['priced_hits']) == (3, 2, 2, 1)
    assert r['roi'] == pytest.approx(0)
    assert r['by_month']['2026-11']['roi'] == 1.
    assert r['by_month']['2026-12']['roi'] == -1.


def test_home_panel_rejects_ties_and_late_invalid_prices():
    from handball_market_review import home_win_review

    tied = _forecast(p={'home': .4, 'away': .4, 'draw': .2})
    unpriced = _forecast(odds={}, result='home')
    late = _forecast(price_observed_at=KICKOFF.isoformat())
    r = home_win_review([tied, unpriced, late], KICKOFF + timedelta(days=1))
    assert (r['n'], r['priced'], r['roi']) == (2, 0, None)
    assert home_win_review([unpriced], DECIDED)['n'] == 0

def test_home_register_only_counts_reconciled_current_fixtures(tmp_path):
    import json
    from handball_pilot import home_archive

    row = _forecast(result='home')
    state = dict(version=2, run={}, forecasts={"39": row},
                 study_input=dict(version=1, observed_at=(KICKOFF+timedelta(hours=3)).isoformat(),
                                  games=[[39, KICKOFF.isoformat(), 1, 2, 30, 22]]))
    path = tmp_path/"handball_pilot_2026.json"
    def league():
        path.write_text(json.dumps(state), encoding="utf-8")
        return home_archive(tmp_path, KICKOFF+timedelta(days=1))["leagues"]["DE"]
    assert league()["hits"] == 1
    # The fixture id is the register key, not the league id in fixture[0].
    state.update(version=3, publication={"league_id": 39, "league_code": "DE"})
    state['forecasts'] = {"87123": row}
    state['study_input']['games'][0][0] = 87123
    assert league()["hits"] == 1
    state["publication"]["league_id"] = 999
    assert league()["status"] == "unknown_league"
    # When the day's fixture list is empty publication has no numerical id.
    state["publication"]["league_id"] = None
    assert league()["hits"] == 1
    state["publication"]["league_code"] = "HU"
    assert league()["status"] == "unknown_league"
    state["publication"]["league_code"] = "DE"
    state['study_input']['games'][0][2] = 78
    assert league()["n"] == 0
    state['study_input']['games'][0][2] = 1
    row["result"] = "draw"
    assert league()["n"] == 0

def test_report_pairs_one_result_and_averages_no_vig_books_without_mutating_evidence():
    row = _forecast()
    before = deepcopy(row)
    result = _review([row])
    # Book A implies (1/2, 1/4, 1/4), B (1/4, 1/2, 1/4); average (3/8, 3/8, 1/4).
    assert result['paired'] == 1
    assert result['model_brier'] == pytest.approx(.98)
    assert result['market_brier'] == pytest.approx(.59375)
    assert result['model_log_loss'] == pytest.approx(-log(.20))
    assert result['market_log_loss'] == pytest.approx(-log(.375))
    assert result['first_paired_kickoff'] == result['last_paired_kickoff'] == KICKOFF.isoformat()
    assert result['exclusions'] == {}
    assert row == before


def test_margin_is_removed_per_book_before_averaging():
    # A is 125% overround -> (2/5, 2/5, 1/5); B is 100% -> (1/4, 1/2, 1/4).
    result = _review([_forecast(odds={'Book A': [2., 2., 4.], 'Book B': [4., 2., 4.]})])
    assert result['market_brier'] == pytest.approx(.45875)
    assert result['market_log_loss'] == pytest.approx(-log(.45))


@pytest.mark.parametrize(('field', 'value', 'reason'), [
    ('odds', {}, 'missing_price'),
    ('odds', {'Book A': [2., 4.]}, 'invalid_market'),
    ('odds', {'Book A': [2., 4., 4.], 'BOOK A': [4., 2., 4.]}, 'invalid_market'),
    ('odds', {'Book A': [2., True, 4.]}, 'invalid_market'),
    ('odds', {'Book A': [2., 10**400, 4.]}, 'invalid_market'),
    ('p', {'home': .5, 'draw': .03, 'away': .3}, 'invalid_model'),
    ('p', {'home': .5, 'draw': float('nan'), 'away': .5}, 'invalid_model'),
    ('result', 'postponed', 'invalid_result'),
    ('fixture', [39, 2026, 1, 1, KICKOFF.isoformat()], 'invalid_fixture'),
    ('price_source_at', None, 'missing_clock'),
    ('price_source_at', '2026-11-25T07:01:00', 'invalid_clock'),
    ('price_source_at', (DECIDED + timedelta(minutes=15)).isoformat(), 'unmatched_clock'),
    ('price_observed_at', (DECIDED - timedelta(seconds=1)).isoformat(), 'unmatched_clock'),
    ('price_observed_at', KICKOFF.isoformat(), 'unmatched_clock'),
    ('price_source_at', (DECIDED + timedelta(minutes=10) - timedelta(hours=36)).isoformat(), 'stale_price'),
    ('price_source_at', (DECIDED - timedelta(hours=1, seconds=1)).isoformat(), 'asynchronous'),
    ('price_observed_at', (DECIDED + timedelta(hours=1, seconds=1)).isoformat(), 'asynchronous'),
])
def test_rejected_observations_do_not_score(field, value, reason):
    result = _review([_forecast(**{field: value})])
    assert result['paired'] == 0
    assert result['exclusions'] == {reason: 1}
    assert all(result[key] is None for key in (
        'model_brier', 'market_brier', 'model_log_loss', 'market_log_loss',
        'first_paired_kickoff', 'last_paired_kickoff',
    ))


def test_both_one_hour_boundaries_are_inclusive_at_observation():
    old = (DECIDED - timedelta(hours=1)).isoformat()
    observed = (DECIDED + timedelta(hours=1)).isoformat()
    assert _review([_forecast(price_source_at=old, price_observed_at=observed)])['paired'] == 1


def test_rescheduled_forecast_requires_price_from_confirmed_new_fixture():
    confirmed = (DECIDED - timedelta(minutes=1)).isoformat()
    stale = _forecast(revision_confirmed_at=confirmed)
    refreshed = _forecast(revision_confirmed_at=confirmed, price_source_at=confirmed)
    rejected = _review([stale])
    assert rejected['paired'] == 0
    assert rejected['exclusions'] == {'unmatched_revision_clock': 1}
    assert _review([refreshed])['paired'] == 1


@pytest.mark.parametrize('confirmed', [None, '2026-11-25T07:00:00',
                                       (DECIDED + timedelta(seconds=1)).isoformat()])
def test_present_invalid_reschedule_clock_does_not_fall_back_to_legacy(confirmed):
    source = (DECIDED + timedelta(minutes=2)).isoformat()
    result = _review([_forecast(revision_confirmed_at=confirmed, price_source_at=source)])
    assert result['paired'] == 0
    assert result['exclusions'] == {'unmatched_revision_clock': 1}


def test_report_sorts_kickoff_by_instant_and_ignores_not_yet_settled_rows():
    earlier = (KICKOFF - timedelta(minutes=15)).astimezone(timezone(timedelta(hours=2)))
    upcoming = _forecast()
    del upcoming['result']
    result = _review([_forecast(), upcoming, _forecast(fixture=[39, 2026, 3, 4, earlier.isoformat()])])
    assert result['paired'] == 2
    assert result['exclusions'] == {}
    assert result['first_paired_kickoff'] == earlier.astimezone(timezone.utc).isoformat()
    assert result['last_paired_kickoff'] == KICKOFF.isoformat()


def test_impossible_model_outcome_does_not_emit_infinite_json_loss():
    result = _review([_forecast(p={'home': .5, 'draw': 0., 'away': .5})])
    assert result['paired'] == 1
    assert result['model_brier'] == 1.5
    assert result['model_log_loss'] == pytest.approx(-log(1e-15))
