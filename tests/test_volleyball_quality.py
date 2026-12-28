from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import log, sqrt

import pytest
from scipy.special import expit

from volleyball_model import Game, forecast, scorelines
from volleyball_quality import Params, features, predict, train


G = Game(100, 66, 2022, datetime(2023, 2, 1, 14, tzinfo=UTC), 1, 2, "H", "A")
FIVE = ((25, 19), (21, 25), (24, 26), (26, 24), (15, 11))
BASE = Params((1., 0., 0., 0., 0., 0., 0.), (0., 0.))


def past(periods, n=8):
    return [replace(G, game_id=i, kickoff=G.kickoff - timedelta(days=i), periods=periods)
            for i in range(1, n+1)]


def panel(rows):
    base = forecast(G, rows)
    assert base is not None
    return base, features(G, rows, base)


def test_margin_closeness_and_winner_are_distinct():
    clear, a = panel(past(((25, 12),)*3))
    close, b = panel(past(((25, 23),)*3))
    _, c = panel(past(((29, 31),)*3))
    assert clear == close
    assert a.points > b.points > 0
    assert a.home.close_wins == a.away.close_losses == 0
    assert b.home.close_wins == b.away.close_losses == c.away.close_wins == 24
    assert b.close_balance == pytest.approx(-c.close_balance)
    assert b.close_balance > 0 and b.close_frequency == 0
    assert a.deciders == 0
    assert predict(clear, a, Params((0., 1., 0., 0., 0., 0., 0.), (0., 0.))).home_set_probability > .5


def test_own_court_differs_for_two_hosts_in_same_league():
    rows = past(((25, 10),)*3)
    rows += [replace(g, game_id=g.game_id+20, home_id=3, kickoff=g.kickoff-timedelta(days=10),
                     periods=((12, 25),)*3) for g in rows]
    rows += [replace(g, game_id=g.game_id+40, home_id=2, away_id=3,
                     kickoff=g.kickoff-timedelta(days=20)) for g in rows[:8]]
    other = replace(G, home_id=3)
    _, first = panel(rows)
    second = features(other, rows, forecast(other, rows))
    assert first.league_home == second.league_home
    assert first.team_home > second.team_home
    assert first.close_frequency == 0


def test_earlier_days_same_league_only_and_no_target_result():
    rows = past(FIVE)
    base, reference = panel(rows)
    outside = [replace(rows[0], game_id=92+i, kickoff=G.kickoff-timedelta(hours=h))
               for i, h in enumerate((1, -24, 366*24))]
    outside.append(replace(rows[0], game_id=99, league_id=97))
    assert features(G, outside + rows[::-1], base) == reference
    with pytest.raises(ValueError):
        features(replace(G, periods=FIVE), rows, base)
    with pytest.raises(ValueError):
        features(G, rows[:-1], base)


def test_decider_changes_only_the_split_at_two_all():
    base, f = panel(past(FIVE))
    assert f.home.fifth_wins == f.away.fifth_losses == 8
    assert f.deciders > 0
    predicted = predict(base, f, BASE)
    x = predicted.scorelines
    y = predict(base, f, replace(BASE, fifth=(0., 1.))).scorelines
    assert x[3, 2] < y[3, 2] and x[2, 3] > y[2, 3]
    assert sum(x.values()) == pytest.approx(1.)
    assert len(predicted.markets) == 16
    p = base.home_set_probability
    assert x[3, 2] / (x[3, 2]+x[2, 3]) == pytest.approx(expit(sqrt(.6)*log(p/(1-p))))
    for score, prob in scorelines(p).items():
        if sum(score) < 5:
            assert x[score] == pytest.approx(prob) == y[score]


def test_train_rejects_wrong_year_wrong_target_duplicate_and_missing_deciders():
    _, f = panel(past(FIVE))
    result = replace(G, periods=FIVE)
    for batch in ([], [(f, replace(result, season=2023))], [(f, replace(result, game_id=19))],
                  [(f, result)]*2, [(f, G)], [(f, replace(result, periods=((25, 13),)*3))]):
        with pytest.raises(ValueError):
            train(batch)


def test_fit_and_predict_all_paths_against_exhaustive_enumeration():
    from itertools import product

    base, f = panel(past(FIVE))
    samples = []
    for i, periods in enumerate((FIVE, FIVE[:-1] + ((11, 15),), ((25, 8),)*3)):
        target = replace(G, game_id=100+i, kickoff=G.kickoff+timedelta(hours=i))
        samples.append((replace(f, fixture=target), replace(target, periods=periods)))
    params = train(samples)
    assert params == train(samples)
    result = predict(base, f, params)
    z = sum(a*b for a, b in zip(f.inputs(), params.normal[:5], strict=True))
    scores = dict.fromkeys(scorelines(.5), 0.)
    for n in (3, 4, 5):
        for path in product([0, 1], repeat=n):
            if max(sum(path[:-1]), n-1-sum(path[:-1])) != 2:
                continue
            wins = sum(path)
            if (wins, n-wins) not in scores:
                continue
            mass = 1.
            for j, home in enumerate(path):
                gap = 2*sum(path[:j])-j
                shift = {0: 0, 1: params.normal[5], 2: params.normal[6]}[abs(gap)]
                p = expit(z + (shift if gap > 0 else -shift)) if j < 4 else expit(
                    z*(sqrt(.6) + params.fifth[0]) + params.fifth[1]*f.deciders)
                mass *= p if home else 1-p
            scores[wins, n-wins] += mass
    assert result.scorelines == pytest.approx(scores, abs=1e-12)
    for m in result.markets:
        if m.kind == "first_set":
            continue
        from volleyball_history import _won

        covered = 0.
        for (h, a), mass in scores.items():
            last = (15, 10) if h+a == 5 else (25, 18)
            periods = ((25, 18),)*2 + ((18, 25),)*min(h, a) + (last,)
            if a == 3:
                periods = tuple((y, x) for x, y in periods)
            if _won(replace(G, periods=periods), m.kind, m.side, m.line):
                covered += mass
        assert m.probability == pytest.approx(covered, abs=1e-12)


@pytest.mark.parametrize("periods", [FIVE, tuple((y, x) for x, y in FIVE)])
def test_hybrid_preserves_all_pre_decider_states_and_uses_calibrated_split(periods):
    from volleyball_model import calibrate_sets, _markets
    from volleyball_quality import predict_hybrid

    raw, f = panel(past(periods))
    params = Params((.5, .7, .2, .3, -.4, .3, .45), (-.7, .5))
    old = calibrate_sets(raw).scorelines
    expected = old[3, 2] / (old[3, 2] + old[2, 3])
    assert expected != pytest.approx(raw.home_set_probability)
    previous = predict(raw, f, params)
    hybrid = predict_hybrid(raw, f, params)
    scores = hybrid.scorelines
    mass = previous.scorelines[3, 2] + previous.scorelines[2, 3]
    assert scores[3, 2] == pytest.approx(mass * expected)
    assert scores[2, 3] == pytest.approx(mass * (1-expected))
    assert hybrid.markets == _markets(previous.home_set_probability, scores)
    assert hybrid == predict_hybrid(raw, f, replace(params, fifth=(1., -3.)))
    for key in scores:
        if sum(key) < 5:
            assert scores[key] == previous.scorelines[key]
    with pytest.raises(ValueError):
        predict_hybrid(calibrate_sets(raw), f, params)


def test_production_matches_historical_challenger_with_all_twenty_paths():
    from volleyball_quality import (
        HYBRID_PARAMS, HybridForecast, hybrid_forecast, hybrid_paths, predict_hybrid, rebuild_hybrid,
    )
    rows = past(FIVE)
    base, x = panel(rows)
    fit = hybrid_forecast(G, rows, observed_at=G.kickoff - timedelta(minutes=2))
    assert isinstance(fit, HybridForecast)
    assert fit == predict_hybrid(base, x, HYBRID_PARAMS)
    assert fit == rebuild_hybrid(fit, base.home_set_probability)
    paths = hybrid_paths(fit)
    assert len(paths) == 20
    assert sum(paths.values()) == pytest.approx(1.)
    for score, prob in fit.scorelines.items():
        assert sum(w for path, w in paths.items()
                   if (sum(path), len(path)-sum(path)) == score) == pytest.approx(prob)
    with pytest.raises(ValueError):
        hybrid_paths(replace(fit, scorelines=base.scorelines))
    with pytest.raises(ValueError):
        hybrid_paths(replace(fit, markets=base.markets))
    for p in (0., 1., float("nan"), True, "0.5", None):
        with pytest.raises(ValueError):
            rebuild_hybrid(fit, p)


def test_daily_rejects_missing_history_and_future_rows_without_old_fallback():
    from volleyball_quality import hybrid_forecast
    before = G.kickoff - timedelta(minutes=30)
    rows = past(FIVE)
    assert hybrid_forecast(G, rows, observed_at=G.kickoff) is None
    assert hybrid_forecast(G, rows[:-1], observed_at=before) is None
    assert hybrid_forecast(G, rows, observed_at=G.kickoff-timedelta(days=2)) is None
    assert hybrid_forecast(replace(G, periods=FIVE), rows, observed_at=before) is None
    extra = replace(rows[0], game_id=101, kickoff=G.kickoff-timedelta(minutes=10))
    # Same pairing twice that day is an identity conflict even before modelling.
    assert hybrid_forecast(G, rows + [extra], observed_at=before) is None
    extra = replace(extra, away_id=3)
    assert hybrid_forecast(G, rows + [extra], observed_at=before) == hybrid_forecast(G, rows, observed_at=before)
