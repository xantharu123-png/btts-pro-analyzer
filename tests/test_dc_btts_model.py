"""Price-blind prospective DC & BTTS must exactly reproduce the frozen study."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from scipy.special import softmax

import challenge_engine as ce
import dc_btts_weights as weights
from scripts import dc_btts_replay as replay
from scripts import dc_btts_study as study

NOW = datetime(2026, 10, 18, 9, tzinfo=timezone.utc)


def fixture(i, h, a, days, goals=None):
    return {
        "fixture": {
            "id": i,
            "date": (NOW + timedelta(days=days)).isoformat(),
            "status": {"short": "NS" if goals is None else "FT"},
        },
        "league": {"id": 78, "season": 2026},
        "teams": {"home": {"id": h}, "away": {"id": a}},
        "goals": dict(zip(("home", "away"), goals or (None, None))),
    }


@pytest.fixture
def case():
    games = [
        fixture(
            100 + day * 6 + club,
            club + 1,
            11 + (day + club) % 6,
            day - 6,
            (2 if club < 3 else day % 2, (day + club) % 3),
        )
        for day in range(5)
        for club in range(6)
    ]
    target = fixture(500, 1, 16, 1)
    law = ce.fixture_market_probabilities(
        target, games, goal_model=ce.PRODUCTION_GOAL_MODEL
    )
    assert law is not None
    return target, games, law


def test_runtime_is_the_exact_study_offset_and_active_model(case):
    from dc_btts_model import KEYS, predict

    target, games, data = case
    assert KEYS == replay.KEYS
    actual = predict(target, games, data, as_of=NOW)
    base = ce.supplemental_goal_probabilities(data, keys=KEYS)
    assert actual["base"] == pytest.approx(base, abs=1e-12)
    active = data["distribution_capture"]["families"]["goals"]["active"]
    matrix = {(h, a): p for h, a, p in active["effective_cells"]}
    law = replay.from_matrix(matrix)
    values = [
        law,
        sum(p for (h, a), p in matrix.items() if h > a),
        sum(p for (h, a), p in matrix.items() if a > h),
        sum(data["active_lambdas"]),
    ]
    # Outcome is used only to produce an unused reference label in the offline code.
    (sample,) = study.samples(
        games + [dict(target, goals=dict(home=2, away=2))], {"500": values}
    )
    x = np.r_[1, (np.asarray(sample[2]) - weights.MEAN) / weights.SCALE]
    p = softmax(np.log(law) + x @ weights.WEIGHTS)
    assert actual["six"] == pytest.approx(dict(zip(KEYS, replay.joint(p))), abs=1e-12)
    assert actual["six"] != actual["base"]
    assert (
        predict(
            dict(target, price=3.2),
            [dict(g, odds=1.2) for g in games[::-1]],
            dict(data, quotes={"provider": 10}),
            as_of=NOW,
        )
        == actual
    )


def test_actual_forecast_to_form_result_without_extra_requests(
    case, tmp_path, monkeypatch
):
    import dc_btts_review as study
    import football_form_comparison as forms

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(ce, "datetime", Frozen)
    target, games, _ = case
    pairs, packets = [], []
    collector = study.Collector(packets)
    ce.build_fixture_candidates(
        target,
        games,
        {},
        candidate_profile=ce.CANDIDATE_PROFILE_WETTFINDER,
        goal_model=ce.PRODUCTION_GOAL_MODEL,
        supplemental_capture=collector,
        form_comparison_capture=pairs.append,
    )
    assert len(collector.pending) == len(pairs) == len(packets) == 1
    assert study.save(tmp_path, collector.pending, now=NOW) == 1
    path = tmp_path / "football_form_comparison.db"
    assert forms.append_pairs(path, pairs, recorded_at=NOW)["inserted"] == 1
    observed = NOW + timedelta(hours=27)
    assert (
        forms.settle_pairs(path, fixture(500, 1, 16, 1, (2, 1)), observed_at=observed)[
            "settled"
        ]
        == 1
    )
    report = study.review(tmp_path, now=observed)
    assert report["settled"] == 1
    for k, hit in zip(study.KEYS, (1, 1, 0), strict=True):
        market = report["markets"][k]
        assert market["coverage"]["missing"] == 1
        for i, label in enumerate(("base", "six"), 1):
            assert market[label]["brier"] == pytest.approx(
                (collector.pending[0][i][k] - hit) ** 2
            )
            assert market[label]["fresh"]["roi"] is None


def test_old_season_is_not_part_of_current_table_or_minimum_sample(case):
    from dc_btts_model import predict

    target, games, data = case
    old = fixture(1100, 1, 16, -366, (10, 2))
    old["league"]["season"] = 2025
    baseline = predict(target, games, data, as_of=NOW)
    assert baseline
    assert predict(target, [old, *games], data, as_of=NOW) == baseline
    assert predict(target, [old, *games[1:]], data, as_of=NOW) is None
    assert predict(target, games, data, as_of=NOW + timedelta(days=1)) is None
    assert predict(target, games, data, as_of=NOW.replace(tzinfo=None)) is None
    assert predict(target, games, data, as_of=NOW.replace(year=2023)) is None


@pytest.mark.parametrize(
    "problem",
    [
        "same_day",
        "not_yet_known",
        "different_league",
        "duplicate",
        "second_leg_same_ground",
        "already_played",
        "missing_goal",
        "ambiguous_score",
        "extra_time",
        "wrong_timestamp",
    ],
)
def test_no_silent_season_gaps_or_unconfirmed_results(case, problem):
    from dc_btts_model import predict

    target, games, data = case
    row = games[0]
    if problem == "same_day":
        row["fixture"]["date"] = (NOW + timedelta(hours=23)).isoformat()
    elif problem == "not_yet_known":
        row["fixture"]["date"] = (NOW + timedelta(hours=1)).isoformat()
    elif problem == "different_league":
        row["league"]["id"] = 39
    elif problem == "duplicate":
        games.append(row)
    elif problem == "second_leg_same_ground":
        games.append(fixture(604, 1, 11, -1, (3, 1)))
    elif problem == "already_played":
        games.append(fixture(605, 1, 16, -1, (1, 0)))
    elif problem == "missing_goal":
        row["goals"]["home"] = None
    elif problem == "ambiguous_score":
        row["score"] = {"fulltime": dict(home=6, away=0)}
    elif problem == "extra_time":
        row["fixture"]["status"]["short"] = "AET"
    elif problem == "wrong_timestamp":
        row["fixture"]["timestamp"] = 1
    assert predict(target, games, data, as_of=NOW) is None


@pytest.mark.parametrize(
    "problem",
    [
        "untrained",
        "live",
        "goal",
        "neutral",
        "national",
        "scope",
        "different_model",
        "failed_calibration",
        "duplicate_cell",
        "wrong_lambdas",
        "invalid_law",
        "equal_sides",
    ],
)
def test_no_unusable_target_or_broken_distribution(case, problem):
    from dc_btts_model import predict

    target, games, data = case
    active = data["distribution_capture"]["families"]["goals"]["active"]
    if problem == "untrained":
        target["league"]["id"] = 999
    elif problem == "live":
        target["fixture"]["status"]["short"] = "1H"
    elif problem == "goal":
        target["goals"]["away"] = 0
    elif problem == "neutral":
        target["challenge_neutral_venue"] = True
    elif problem == "national":
        data["national_samples"] = []
    elif problem == "scope":
        data["model_scope"] = "other"
    elif problem == "different_model":
        data["goal_model"] = ce.GOAL_MODEL_LEGACY
    elif problem == "failed_calibration":
        active["diagnostics"]["success"] = False
    elif problem == "duplicate_cell":
        active["effective_cells"].append([0, 0, 0.0])
    elif problem == "wrong_lambdas":
        data["active_lambdas"] = (1.0, 8.1)
    elif problem == "invalid_law":
        active["effective_cells"][0][2] = float("nan")
    elif problem == "equal_sides":
        active["effective_cells"] = [
            [0, 0, 0.25],
            [2, 1, 0.25],
            [1, 1, 0.25],
            [1, 2, 0.25],
        ]
        data["active_lambdas"] = (1.0, 1.0)
    assert predict(target, games, data, as_of=NOW) is None
