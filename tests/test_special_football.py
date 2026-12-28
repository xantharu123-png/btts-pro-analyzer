import math

import pytest

from challenge_engine import CHALLENGE_PREDICTION_VERSION
from special_football import projections


def row(market_key, probability):
    return {
        "sport": "Fußball",
        "source": "football_challenge",
        "fixture_id": 123,
        "event_identity": "football:123",
        "home_id": 12,
        "away_id": 35,
        "model_version": CHALLENGE_PREDICTION_VERSION,
        "input_cutoff_at": "2026-12-28T04:00:00+01:00",
        "modeled_at": "2026-12-28T04:01:00+01:00",
        "scheduled_start": "2026-12-28T14:00:00+01:00",
        "market_key": market_key,
        "probability": probability,
    }


def pair(home=1.5, away=1.1):
    return [row("HOME_OVER_0_5", 1 - math.exp(-home)), row("AWAY_UNDER_1_5", (1 + away) * math.exp(-away))]


def test_ten_markets_no_uncorroborated_draw_or_price_effect():
    rows = pair()
    p = projections(rows)
    assert set(p) == {
        "HALF_WIN_HOME",
        "HALF_WIN_AWAY",
        "RACE2_HOME",
        "RACE2_AWAY",
        "RACE2_NONE",
        "STREAK2_HOME",
        "STREAK2_AWAY",
        "SHOTS_HOME",
        "SHOTS_DRAW",
        "SHOTS_AWAY",
    }
    assert all(0 < q < 1 for q in p.values())
    assert sum(p[key] for key in p if key.startswith("RACE2_")) == pytest.approx(1)
    assert sum(p[key] for key in p if key.startswith("SHOTS_")) == pytest.approx(1)
    assert p == projections(
        [
            dict(r, reference_quote=object(), minimum_odds=0, odds=8, reference_price_bound=object())
            for r in reversed(rows)
        ]
    )
    assert p == projections(rows + [row("AWAY_CORNERS_OVER_2_5", 0.9)])
    assert p == pytest.approx(
        projections(
            [
                row("HOME_UNDER_0_5", math.exp(-1.5)),
                row("AWAY_OVER_2_5", 1 - (1 + 1.1 + 1.1**2 / 2) * math.exp(-1.1)),
            ]
        ),
        abs=1e-11,
    )


@pytest.mark.parametrize("value", [None, 0, 1, -1, True, float("nan"), float("inf"), "0.8"])
def test_invalid_probability(value):
    assert not projections(pair() + [row("HOME_OVER_2_5", value)])


@pytest.mark.parametrize(
    "field,value",
    [
        ("sport", "Basketball"),
        ("source", "manual"),
        ("model_version", "other"),
        ("fixture_id", True),
        ("event_identity", "football:124"),
        ("home_id", 35),
        ("away_id", 55),
        ("scheduled_start", "2026-12-28T13:00:00+01:00"),
        ("modeled_at", "2026-12-28T03:59:59+01:00"),
        ("modeled_at", "bad"),
        ("input_cutoff_at", "2026-12-28T02:00:00"),
        ("market_key", None),
    ],
)
def test_mixed_or_invalid_snapshot_is_not_a_match(field, value):
    rows = pair()
    rows[0][field] = value
    assert not projections(rows)


def test_missing_side_invalid_clock_and_contradictory_lines_are_blocked():
    assert not projections([])
    assert not projections(pair()[:1])
    assert not projections(pair() + [None])
    assert not projections(pair() + [row("HOME_OVER_0_5", 0.5)])
    assert not projections(pair() + [row("HOME_UNDER_0_5", 0.5)])
    assert not projections(pair() + [row("HOME_OVER_1_5", 0.99)])
    assert not projections([dict(r, modeled_at=r["scheduled_start"]) for r in pair()])
    assert not projections([dict(r, input_cutoff_at=None) for r in pair()])


@pytest.mark.parametrize("home,away", [(0.4, 0.7), (1.8, 1.3), (0.9, 2.8), (2.7, 0.5)])
def test_known_team_goal_margins_are_respected(home, away):
    rows = pair(home, away)
    p2 = {}
    for side, rate in (("HOME", home), ("AWAY", away)):
        p2[side] = 1 - math.exp(-rate) * (1 + rate)
        rows.append(row(side + "_OVER_1_5", p2[side]))
    p = projections(rows)
    for side in p2:
        assert 0 < p["RACE2_" + side] <= p2[side] + 1e-10
        assert 0 < p["STREAK2_" + side] <= p2[side] + 1e-10
    assert 1 - sum(p2.values()) - 1e-10 <= p["RACE2_NONE"] <= 1 - max(p2.values()) + 1e-10
    assert p["HALF_WIN_HOME"] <= rows[0]["probability"] + 1e-10


def test_frozen_logit_inputs_and_additional_regulation_bounds():
    rows = pair()
    direct = projections(rows)
    assert direct["HALF_WIN_AWAY"] == pytest.approx(0.3923798336693593)
    assert direct["HALF_WIN_HOME"] == pytest.approx(0.5575584057500896)
    assert direct["STREAK2_HOME"] == pytest.approx(0.3017452611759328)
    assert direct["STREAK2_AWAY"] == pytest.approx(0.19102757357142905)
    assert projections(rows + [row("RESULT_HOME", 0.62)])["HALF_WIN_HOME"] >= 0.62
    assert not projections(rows + [row("RESULT_HOME", 0.97)])
    assert not projections(rows + [row("RESULT_HOME", 0.6), row("RESULT_AWAY", 0.6)])
    assert not projections([dict(r, model_version="another-version") for r in rows])
    assert not projections([dict(r, prediction_version="conflicting-version") for r in rows])


def test_shot_majority_is_a_separate_three_way_market():
    for home, away, favorite, opponent in [(2.0, 0.9, "HOME", "AWAY"), (0.9, 2.0, "AWAY", "HOME")]:
        rows = pair(home, away)
        p = projections(rows)
        assert 0 < p["SHOTS_DRAW"] < 1
        assert p["SHOTS_" + favorite] > p["SHOTS_" + opponent]
        assert p == projections([dict(r, total_shots=99, shots_on_goal=1, odds=1.25) for r in rows])
        assert p["SHOTS_HOME"] != p["HALF_WIN_HOME"]
        assert p["SHOTS_HOME"] + p["SHOTS_AWAY"] < 1
