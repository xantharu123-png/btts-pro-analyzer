from datetime import datetime, timedelta, timezone
from dataclasses import replace

import numpy as np
import pytest

from nhl_markets import Forecast
from scripts.nhl_offline_review import (
    Sample, fit, forecast, outcomes, schedule, partition, score, goalie_features,
)

T = datetime(2026, 11, 20, 1, tzinfo=timezone.utc)


def model():
    return Forecast("2026020001", T, "1", "2", "NYR", "SEA", T - timedelta(hours=3),
                    "a" * 64, 3.8, 2.3, .73)


def test_puck_line_uses_regulation_even_after_overtime():
    m = model()
    assert outcomes(m, (1, 1, True)) == (True, True, False, True)
    assert outcomes(m, (4, 2, True)) == (True, False, True, True)
    assert outcomes(m, (3, 4, False)) == (False, True, True, False)
    assert outcomes(replace(m, home_win=.27), (1, 3, False)) == (True, False, False, True)
    assert outcomes(replace(m, home_win=.5), (1, 3, False)) is None


def test_schedule_uses_venue_not_team_zone_and_requires_a_complete_window():
    past = [(T - timedelta(hours=h), city) for h, city in
            [(240, "EDM"), (168, "CHI"), (120, "BOS"), (68, "COL"), (24, "SEA")]]
    assert schedule(past, T, "NYR") == (1, 2, 1, 3)
    assert schedule(past, T, "SEA") == (1, 2, 0, 0)
    assert schedule(past[:-1], T, "NYR") is None
    assert schedule(past, T, "???") is None
    assert schedule([*past[:-1], (T, "SEA")], T, "NYR") is None
    assert schedule([*past[:-1], (past[-1][0], None)], T, "NYR") is None


def test_only_confirmed_paired_goalies_with_form_and_workload():
    h = dict(starter_save_rate=.92, starter_seconds_72h=0)
    a = dict(starter_save_rate=.85, starter_seconds_72h=3600)
    assert goalie_features(dict(home=h, away=a)) == ((.92, 0), (.85, 1))
    assert goalie_features(dict(home=h, away={})) is None
    assert goalie_features(dict(home=h, away=dict(a, starter_save_rate=2))) is None


def test_temporal_split_no_unseen_finals_or_active_study():
    s = Sample(replace(model(), modeled=T), (2, 3, False), T + timedelta(hours=4))
    early = replace(s, m=replace(s.m, start=T-timedelta(days=2), modeled=T-timedelta(days=3)))
    train, test = partition([s, early], T, T + timedelta(days=3))
    assert train == [] and test == [s]
    assert partition([s], T, s.seen) == ([], [])
    assert fit([s], "attack") is None


def test_no_change_to_frozen_input_and_no_borrowed_context():
    s = Sample(model(), (1, 1, True), T + timedelta(hours=4))
    assert forecast(s, "base", ()) == pytest.approx((3.8, 2.3, .73))
    assert forecast(s, "travel", (0,) * 8) is None
    assert score([s])["hits"] == [1, 1, 0, 1]
    assert score([]) == {"n": 0}


def test_model_frozen_before_the_training_cut_is_not_a_later_prediction():
    before = Sample(replace(model(), modeled=T-timedelta(hours=12)), (2, 3, False),
                    T + timedelta(hours=4))
    assert partition([before], T-timedelta(hours=3), before.seen+timedelta(days=1)) == ([], [])


def test_estimation_calibrates_on_earlier_games_and_preserves_tie_rule():
    from scipy.stats import skellam
    from scripts.nhl_offline_review import paired_interval

    samples = [Sample(replace(model(), event=str(i)), (2+i % 2, 2, True), T+timedelta(hours=4))
               for i in range(60)]
    s = samples[0]
    coef = fit(samples, "attack")
    h, a, p = forecast(s, "attack", coef)
    assert h < s.m.home_goals
    tie = (p-skellam.sf(0, h, a))/skellam.pmf(0, h, a)
    assert tie == pytest.approx((.73-skellam.sf(0, 3.8, 2.3))/skellam.pmf(0, 3.8, 2.3))
    assert paired_interval(samples, "attack", coef) is None
    assert fit(samples, "goalie") is None
    assert score(samples)["hits"][0] == 60


def test_late_coverage_never_replaces_an_early_forecast():
    from scripts.nhl_offline_review import keeper_coverage
    first = Sample(model(), (1, 1, True), T + timedelta(hours=4))
    other = replace(first, m=replace(first.m, event="2026020002"))
    late = {first.m.event, "not-in-the-study"}
    assert keeper_coverage([first, other], late) == {
        "games": 2, "at_first": 0, "near_start": 1, "late_only": 1}
    assert fit([first, other], "goalie") is None
    assert first.goalie is None


def test_hockey_intervals_are_paired_by_day_and_repeatable():
    from scripts.nhl_offline_review import paired_interval
    games = [Sample(replace(model(), start=T+timedelta(days=i)), (3, 2, True),
                    T+timedelta(days=i, hours=4)) for i in range(3)]
    assert np.allclose(paired_interval(games, "base", None), np.zeros((5, 2)))
