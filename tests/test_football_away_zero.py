from datetime import date, datetime, timedelta, timezone
from math import fsum

import pytest

import challenge_engine as ce
from football_away_zero import fit, redistribute, venue_features, zero_chance

DAY = datetime(2025, 1, 30, 20, tzinfo=timezone.utc)


def game(i, h=1, a=2, goals=0, league=39, before=1):
    return {"fixture": {"id": i, "date": (DAY - timedelta(days=before)).isoformat(),
                        "status": {"short": "FT"}},
            "teams": {"home": {"id": h}, "away": {"id": a}},
            "league": {"id": league}, "goals": {"home": 1, "away": goals}}


def history():
    return ([game(i, h=3, goals=int(i < 4), before=i + 1) for i in range(12)]
            + [game(i+12, a=4, goals=int(i < 8), before=i + 1) for i in range(12)])


def test_smoothed_guest_blanks_and_home_clean_sheets_are_separate():
    # 8/12 without scoring away and 4/12 home clean sheets; league 12/24.
    assert venue_features(game(100, before=0), history()) == pytest.approx((.125, -.125))


def test_no_target_same_day_late_result_neutral_foreign_or_non_ft():
    excluded = [game(101, before=-1), game(102, league=78),
                dict(game(103), challenge_neutral_venue=True),
                game(104, before=0), game(105), game(106, before=0)]
    excluded[-2]['fixture']['status']['short'] = 'AET'
    excluded[-1]['fixture']['date'] = DAY.replace(hour=9).isoformat()
    assert venue_features(game(100, before=0), excluded + history()) == pytest.approx((.125, -.125))
    assert venue_features(game(100, before=0), history()[:15]) is None
    assert venue_features(game(100, league=2, before=0), history()) is None


def test_old_match_only_updates_league_not_last_twelve():
    prior = history() + [game(92, goals=1, before=18)]
    p = 12/25
    assert venue_features(game(100, before=0), prior) == pytest.approx(((8-12*p)/16, (4-12*p)/16))


def test_reweight_keeps_joint_odds_within_each_partition_and_complements():
    m = {(0, 0): .1, (1, 0): .2, (0, 1): .3, (2, 1): .4}
    new = redistribute(m, .45)
    assert new == pytest.approx({(0, 0): .15, (1, 0): .30, (0, 1): .3*.55/.7, (2, 1): .4*.55/.7})
    assert m[(0, 0)] == .1
    assert fsum(new.values()) == pytest.approx(1)
    p = ce._market_probabilities(new, ce.GOAL_PROJECTION_MARKET_SPECS)
    assert p['AWAY_OVER_0_5'] == pytest.approx(.55)
    assert sum(p['RESULT_' + side] for side in ('HOME', 'DRAW', 'AWAY')) == pytest.approx(1)


def test_fail_closed_for_invalid_inputs():
    for value in (0, 1, float("nan"), -1):
        with pytest.raises(ValueError):
            zero_chance(value, (.1, .2), (1., 1.))
    with pytest.raises(ValueError):
        redistribute({(1, 0): 1.}, .5)


def test_no_outcome_on_or_after_cutoff_can_train_weights():
    cut = date(2026, 1, 1)
    rows = [(DAY.date(), .3, (.2, 0.), 1), (DAY.date(), .3, (0., .1), 0)] * 20
    weights = fit(rows, cut)
    assert weights[0] > 0 > weights[1]
    assert zero_chance(.3, (0., 0.), weights) == pytest.approx(.3)
    assert fit(rows + [(cut, .25, (.1, .1), 0)] * 100, cut) == pytest.approx(weights)
    with pytest.raises(ValueError):
        fit([], cut)


def test_measurement_observes_production_forecasts_without_changing_them():
    from scripts.away_zero_study import replay
    rows = history() + [game(100, before=0)]
    original = ce.fixture_market_probabilities
    sample, skipped = replay(rows, date(2025, 1, 1))
    assert ce.fixture_market_probabilities is original
    assert not skipped
    assert len(sample) == 1
    item = sample[0]
    assert item.features == pytest.approx((.125, -.125))
    reference = ce._walk_forward_market_records(rows, goal_model=ce.PRODUCTION_GOAL_MODEL)
    assert item.p0 == pytest.approx(1 - reference['AWAY_OVER_0_5']['probabilities'][0])
    assert item.y0 == 1
    assert sum(item.matrix().values()) == pytest.approx(1)
    assert replay(rows, date(2026, 1, 1))[0][0].cells is None


def test_identical_probabilities_never_pass_even_with_many_markets():
    from scripts.away_zero_study import paired_summary
    paired = [(date(2026, 1, i), .6, .6, i % 2) for i in range(1, 28)]
    result = paired_summary(paired)
    assert not result["passed"]
    assert result["brier_delta_ci"] == [0., 0.]


def test_real_grid_comparison_paired_scoring_and_no_fit_data_in_test():
    from scripts.away_zero_study import evaluate, replay
    games = history() + [game(500, before=0)]
    games.append(game(600, before=-400))
    samples, skipped = replay(games)
    assert not skipped
    study = evaluate({39: samples}, (.7, -.1))
    assert study["guest"]["n"] == 1
    assert study["guest"]["hits"] == 0
    assert study["guest"]["expected"][1] < study["guest"]["expected"][0]
    assert study["all_markets"]["forecasts"] == len(ce.GOAL_MARKET_SPECS)
    assert not study["release"]
