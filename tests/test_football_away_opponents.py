"""No provider, no target score and no retrospective refitting of a rival."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import permutations

import pytest

import football_away_opponents as study

START = datetime(2024, 8, 1, 16, tzinfo=timezone.utc)


def game(i, h, a, *, day=None):
    start = START + timedelta(days=i if day is None else day)
    return {"fixture": {"id": i, "date": start.isoformat(), "status": {"short": "FT"}},
            "teams": {"home": {"id": h}, "away": {"id": a}},
            "league": {"id": 39}, "goals": {"home": 1, "away": 1 + 2*(h == 3) + 2*(a == 4)}}


def games():
    base = [game(i, h, a) for i, (h, a) in enumerate(list(permutations(range(1, 5), 2))*4, 1)]
    return base + [game(49+i, 3, 2) for i in range(5)] + [
        game(54+i, 1, 4) for i in range(5)] + [game(59, 1, 2)]


def test_defence_faced_by_visitor_and_attack_faced_by_host():
    rows = games()
    values = study.schedule_features(rows)
    assert 40 not in values
    weak_defence, strong_attack = values[59]
    assert weak_defence > 0 and strong_attack > 0
    assert study.schedule_features(rows[::-1]) == values


def test_no_same_day_receipt_or_target_result_in_inputs():
    rows = games()
    before = study.schedule_features(rows)[59]
    rows[-1]["goals"] = {"home": 0, "away": 10}
    rows.extend([game(100, 3, 2, day=59), game(101, 1, 4, day=65)])
    rows[0]["result_observed_at"] = (START + timedelta(days=2)).isoformat()
    assert study.schedule_features(rows)[59] == pytest.approx(before)


def test_schedule_uses_only_ratings_known_before_each_old_match(monkeypatch):
    from types import SimpleNamespace

    def fit(league, matches):
        # Ratings encode the number of results available *then*, not the final sample.
        n = len(matches)
        return SimpleNamespace(teams=(1, 2, 3, 4),
                               coefficients=(1, 2, 3, n, -1, -2, -n, -4, 0, 0))

    monkeypatch.setattr(study.opp, "_fit", fit)
    rows = games()
    # Before fixture 49 the last days of the warm-up include matches at both venues.
    rows = rows[:48] + [game(49+i, 3, 2) for i in range(13)] + [
        game(62+i, 1, 4) for i in range(13)] + [game(75, 1, 2)]
    assert study.schedule_features(rows)[75] == pytest.approx((-54.5, 67.5))


@pytest.mark.parametrize("flag", ["challenge_neutral_venue", "challenge_venue_unknown"])
def test_no_neutral_game_or_unknown_as_observation(flag):
    rows = games()
    rows[-1][flag] = True
    assert 59 not in study.schedule_features(rows)


def test_strict_identity():
    rows = games()
    with pytest.raises(ValueError):
        study.schedule_features(rows + [deepcopy(rows[0])])
    rows[-1]["league"]["id"] = 4
    with pytest.raises(ValueError):
        study.schedule_features(rows)


def test_replay_uses_only_opponents_and_same_production_probabilities(monkeypatch):
    from scripts import away_zero_study as runner

    rows = games()
    original, _ = runner.replay(rows)
    expected = study.schedule_features(rows)
    monkeypatch.setattr(runner, "venue_features", lambda *_: pytest.fail("wrong hypothesis"))
    updated, omitted = runner.replay(rows, opponents=True)
    assert updated and omitted > 0
    assert all(r.features == expected[r.identity] for r in updated)
    assert {r.identity: r.p0 for r in updated} == {
        r.identity: r.p0 for r in original if r.identity in expected}


def test_missing_ratings_do_not_expand_last_twelve():
    ratings = {i: (i, -i) for i in [0, 1, 2, 3, 12]}
    assert study._mean(iter(range(13)), ratings, 0) is None
    ratings[11] = (11, -11)
    assert study._mean(iter(range(13)), ratings, 1) == pytest.approx(-3.4)


def test_unobserved_or_extra_time_game_cannot_affect_next_schedule():
    rows = games()
    before = study.schedule_features(rows)[59]
    late = game(90, 3, 2, day=50)
    late["result_observed_at"] = (START + timedelta(days=62)).isoformat()
    extra = game(91, 1, 4, day=53)
    extra["fixture"]["status"]["short"] = "AET"
    assert study.schedule_features(rows + [late, extra])[59] == pytest.approx(before)


def test_no_crossing_the_730_day_horizon():
    rows = games()
    rows[-1] = game(59, 1, 2, day=900)
    assert 59 not in study.schedule_features(rows)


def test_combined_replay_pairs_both_histories_without_changing_the_baseline(monkeypatch):
    from scripts import away_zero_study as runner

    rows = games()
    zero = {s.identity: s for s in runner.replay(rows)[0]}
    strength = {s.identity: s for s in runner.replay(rows, opponents=True)[0]}
    joint, skipped = runner.replay(rows, combined=True)
    assert joint and skipped > 0
    assert {s.identity for s in joint} == zero.keys() & strength.keys()
    for item in joint:
        left, right = zero[item.identity], strength[item.identity]
        assert item.features == left.features + right.features
        assert item.p0 == left.p0 == right.p0
    monkeypatch.setattr(runner, "venue_features", lambda *_: None)
    assert not runner.replay(rows, combined=True)[0]
    with pytest.raises(ValueError):
        runner.replay(rows, combined=True, opponents=True)


def test_combined_fit_requires_four_inputs_and_excludes_future_outcomes():
    from scripts import away_zero_study as runner

    train = [(START.date(), .25, x, i % 2) for i, x in enumerate([
        (1., 0., 0., 0.), (0., 1., 0., 0.), (0., 0., 1., 0.), (0., 0., 0., 1.)])]
    weights = runner.fit(train, runner.CUT, combined=True)
    assert weights[0] == pytest.approx(weights[2])
    assert weights[1] == pytest.approx(weights[3])
    assert weights[0] < 0 < weights[1]
    future = (runner.CUT, .25, (0., 0., 1., 0.), 1)
    assert runner.fit(train + [future] * 20, runner.CUT, combined=True) == pytest.approx(weights)
    with pytest.raises(ValueError):
        runner.fit([(d, p, pair[:2], y) for d, p, pair, y in train], runner.CUT, combined=True)
