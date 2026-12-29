"""Shadow combo projection: no prices, no outcome leakage or invented lines."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest

import corner_joint_model as model
from scripts import corner_joint_replay as replay

NOW = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)


def game(i, *, future=False):
    kickoff = NOW + timedelta(days=(1 if future else i - 11))
    return {
        "fixture": {
            "id": 200 + i,
            "date": kickoff.isoformat(),
            "status": {"short": "NS" if future else "FT"},
        },
        "league": {"id": 78, "season": 2026},
        "teams": {"home": {"id": 1 if i % 2 else 2}, "away": {"id": 2 if i % 2 else 1}},
        "goals": {"home": None if future else 2, "away": None if future else 1},
        "score": {
            "fulltime": {"home": None if future else 2, "away": None if future else 1}
        },
        "challenge_stats": {"corners_home": 8, "corners_away": 2},
    }


def test_shadow_forecasts_both_families_no_prices():
    rows = [game(i) for i in range(6)]
    target = game(6, future=True)
    p = model.predict(target, rows, as_of=NOW)
    assert len(p) == 16 and all(0 < v < 1 for v in p.values())
    assert p["GOALS_HOME_OVER_9_5"] > p["GOALS_HOME_OVER_10_5"]
    for family in ("GOALS", "CORNERS"):
        for side in ("HOME", "AWAY"):
            totals = [
                sum(p[f"{family}_{side}_{d}_{line}"] for d in ("UNDER", "OVER"))
                for line in ("9_5", "10_5")
            ]
            assert totals[0] == pytest.approx(totals[1])
    assert (
        model.predict(
            dict(target, odds=5), [dict(g, odds=4) for g in rows[::-1]], as_of=NOW
        )
        == p
    )


def test_pregame_excludes_same_day_future_wrong_competition_and_season():
    target = game(6, future=True)
    rows = [game(i) for i in range(4)]
    for invalid in (
        game(12),
        game(13),
        dict(game(4), league={"id": 78, "season": 2025}),
        dict(game(4), league={"id": 39, "season": 2026}),
        dict(game(4), challenge_stats={}),
    ):
        assert not model.predict(target, rows + [invalid], as_of=NOW)
    assert not model.predict(target, rows + [game(4)], as_of=NOW + timedelta(days=1))
    assert not model.predict(
        dict(target, league={"id": 99999, "season": 2026}), rows + [game(4)], as_of=NOW
    )
    assert not model.predict(target, rows + [game(4)], as_of=NOW.replace(tzinfo=None))


def test_ambiguity_and_missing_data_fail_closed():
    target = game(6, future=True)
    rows = [game(i) for i in range(5)]
    assert model.predict(target, rows, as_of=NOW)
    assert not model.predict(
        target,
        rows + [dict(game(4), challenge_stats={"corners_home": 4, "corners_away": 7})],
        as_of=NOW,
    )
    assert not model.predict(
        target,
        rows[:-1]
        + [dict(game(4), challenge_stats={"corners_home": True, "corners_away": 2})],
        as_of=NOW,
    )


def test_runtime_matches_replay_features_and_joint_probabilities():
    rows = [
        replay.Game(
            "2627",
            "D1",
            date(2026, 11, 29) + timedelta(days=i),
            (1, 2) if i % 2 else (2, 1),
            (1, 0),
            (2, 1),
            (8, 2),
            (12, 8),
            (5, 2),
        )
        for i in range(7)
    ]
    obs = replay.build(rows)[-1]
    x = np.array(
        [sum(obs.features[:2], ()) + tuple(int(k == "D1") for k in replay.LEAGUES[1:])]
    )
    params = model.parameters()
    logits = np.column_stack(
        [np.ones(1), (x - params["mean"]) / params["sd"]]
    ) @ np.asarray(params["weights"])
    w = np.exp(logits - logits.max())
    reference = np.concatenate(replay.marginals(w / w.sum()), axis=1)[0]
    p = model.predict(game(6, future=True), [game(i) for i in range(6)], as_of=NOW)
    assert np.allclose([p[key] for key in model.KEYS], reference, atol=1e-10, rtol=0)


def test_csv_only_knows_the_day_and_must_not_borrow_todays_result():
    rows = [game(i) for i in range(4)]
    past = dict(
        game(4),
        challenge_source="football-data-results-only",
        fixture={"id": -99, "date": "2026-12-09T00:00:00+00:00"},
    )
    target = game(6, future=True)
    assert model.predict(target, rows + [past], as_of=NOW)
    past["fixture"]["date"] = "2026-12-10T00:00:00+00:00"
    assert not model.predict(target, rows + [past], as_of=NOW)
    past["fixture"]["date"] = "2025-12-07T00:00:00+00:00"
    assert not model.predict(target, rows + [past], as_of=NOW)


def test_frozen_does_not_replay_before_training_end():
    rows = [game(i) for i in range(5)]
    target = game(6, future=True)
    for g in rows + [target]:
        g["league"]["season"] = 2024
        g["fixture"]["date"] = (
            g["fixture"]["date"]
            .replace("2026-12", "2024-04")
            .replace("2026-11", "2024-03")
        )
    assert not model.predict(target, rows, as_of=NOW.replace(year=2024, month=4))
