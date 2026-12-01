"""Supplemental combos share the original score law, not the training catalog."""

from datetime import datetime, timedelta, timezone

import pytest

import challenge_engine as engine
from tests.test_football_form_comparison_capture import _match


def test_only_the_named_compounds_are_projectable_and_legacy_sizes_do_not_change():
    result_codes = ("1", "X", "2", "1X", "12", "X2")
    btts = {f"RESULT_BTTS_{side}_{yn}" for side in result_codes for yn in ("YES", "NO")}
    totals = {f"RESULT_TOTAL_{side}_{direction}_{line}_5" for side in result_codes
              for direction in ("OVER", "UNDER") for line in (1, 2, 3, 4)}
    ranges = {f"RESULT_RANGE_{side}_{low}_{high}" for side in ("1", "2")
              for low in range(1, 6) for high in range(low + 1, 7)}
    ranges |= {"RESULT_RANGE_1_7_PLUS", "RESULT_RANGE_2_7_PLUS"}
    ranges |= {f"RESULT_RANGE_X_{low}_{high}" for low, high in ((2, 2), (2, 4), (2, 6), (4, 4), (4, 6), (6, 6))}
    expected = (btts | totals | ranges) - engine.MARKET_BY_KEY.keys()
    assert len(expected) == 95
    assert set(engine.SUPPLEMENTAL_MARKET_BY_KEY) == expected
    assert len(engine.SUPPLEMENTAL_MARKET_SPECS) == len(expected)
    assert {market.key for market in engine.COMPOUND_GOAL_MARKET_SPECS} == btts | totals | ranges
    assert not (engine.SUPPLEMENTAL_MARKET_BY_KEY.keys() & engine.MARKET_BY_KEY.keys())
    assert len(engine.MARKET_SPECS) == len(engine.MARKET_BY_KEY) == 96
    assert len(engine.LEGACY_MARKET_SPECS) == len(engine.JOINT_FIT_MARKET_SPECS) == 90
    old = engine.MARKET_BY_KEY["RESULT_TOTAL_1X_UNDER_3_5"]
    assert engine.market_spec_for_projection(old.key) is old
    assert engine.market_spec_for_projection("RESULT_RANGE_X_ANY_OTHER") is None
    assert engine.market_spec_for_projection("RESULT_RANGE_X_0_0") is None


@pytest.mark.parametrize("key,score,expected", [
    ("RESULT_BTTS_1_YES", (3, 2), True), ("RESULT_BTTS_1_YES", (3, 0), False),
    ("RESULT_BTTS_1_YES", (1, 2), False), ("RESULT_BTTS_1_NO", (3, 0), True),
    ("RESULT_BTTS_2_YES", (1, 2), True), ("RESULT_BTTS_X_NO", (0, 0), True),
    ("RESULT_BTTS_X_NO", (1, 1), False), ("RESULT_BTTS_12_YES", (1, 1), False),
    ("RESULT_BTTS_X2_NO", (0, 1), True), ("RESULT_BTTS_1X_YES", (1, 1), True),
    ("RESULT_TOTAL_2_OVER_2_5", (1, 2), True), ("RESULT_TOTAL_2_OVER_2_5", (2, 1), False),
    ("RESULT_TOTAL_2_OVER_2_5", (0, 2), False), ("RESULT_TOTAL_X2_UNDER_3_5", (1, 2), True),
    ("RESULT_TOTAL_X_UNDER_1_5", (0, 0), True), ("RESULT_TOTAL_12_UNDER_1_5", (0, 0), False),
    ("RESULT_RANGE_1_2_4", (2, 0), True), ("RESULT_RANGE_1_2_4", (3, 1), True),
    ("RESULT_RANGE_1_2_4", (4, 1), False), ("RESULT_RANGE_1_2_4", (0, 2), False),
    ("RESULT_RANGE_2_7_PLUS", (3, 4), True), ("RESULT_RANGE_2_7_PLUS", (2, 4), False),
    ("RESULT_RANGE_2_7_PLUS", (4, 4), False), ("RESULT_RANGE_2_7_PLUS", (3, 11), True),
    ("RESULT_RANGE_X_2_2", (1, 1), True), ("RESULT_RANGE_X_2_2", (2, 2), False),
    ("RESULT_RANGE_X_2_4", (2, 2), True), ("RESULT_RANGE_X_2_4", (3, 3), False),
    ("RESULT_RANGE_X_2_6", (3, 3), True), ("RESULT_RANGE_X_2_6", (4, 4), False),
])
def test_projection_and_settlement_use_the_same_and_predicate(key, score, expected):
    spec = engine.market_spec_for_projection(key)
    assert engine.market_outcome(spec, *score) == expected
    assert engine.market_probability({score: 1.0}, spec) == float(expected)
    final = {"fixture": {"status": {"short": "FT"}}, "goals": dict(zip(("home", "away"), score))}
    assert engine._fixture_market_outcome(spec, final) == expected


def test_unbounded_range_overlap_is_not_mistaken_for_a_contradiction():
    assert not engine.markets_mutually_exclusive("RESULT_RANGE_1_7_PLUS", "RESULT_HOME")
    assert engine.markets_mutually_exclusive("RESULT_RANGE_1_7_PLUS", "RESULT_AWAY")


def _model_with_distribution(cells, *, success=True):
    return {"distribution_capture": {"families": {"goals": {"active": {
        "effective_cells": cells, "diagnostics": {"success": success},
    }}}}}


def test_exact_active_score_mass_for_combo_is_not_product_of_marginals():
    model = _model_with_distribution([(0, 0, .15), (1, 0, .20), (1, 1, .20), (1, 2, .25), (3, 1, .20)])
    key = "RESULT_BTTS_1_YES"
    assert engine.supplemental_goal_probabilities(model, keys=(key,)) == {key: pytest.approx(.20)}
    assert .20 != pytest.approx(.40 * .65)  # Heimwahrscheinlichkeit × BTTS wäre falsch.


@pytest.mark.parametrize("cells,success", [
    ([(1, 1, 1.)], False), ([(1, 1, .4)], True), ([(1, 1, .5), (1, 1, .5)], True),
    ([(True, 1, 1.)], True), ([(1, 1, True)], True), ([(1, 1, float("nan"))], True),
    ([(1, 1, -0.5), (0, 0, 1.5)], True),
])
def test_invalid_or_fallback_active_distribution_never_creates_combo(cells, success):
    assert engine.supplemental_goal_probabilities(_model_with_distribution(cells, success=success)) == {}


def test_optional_capture_does_not_change_legacy_candidates_or_rerun_the_model(monkeypatch):
    match, history = _match()
    calibration = {"RESULT_HOME": lambda p: .1 + .8 * p}
    options = dict(candidate_profile=engine.CANDIDATE_PROFILE_WETTFINDER, goal_model=engine.PRODUCTION_GOAL_MODEL)
    baseline = engine.build_fixture_candidates(match, history, {}, calibration, **options)
    compute = engine.fixture_market_probabilities
    models = []

    def observe(*args, **kwargs):
        result = compute(*args, **kwargs)
        models.append(result)
        return result

    monkeypatch.setattr(engine, "fixture_market_probabilities", observe)
    captures = []
    before = datetime.now(timezone.utc)
    actual = engine.build_fixture_candidates(match, history, {}, calibration,
                                             supplemental_capture=captures.append, **options)
    after = datetime.now(timezone.utc)

    assert actual == baseline and actual
    assert len(models) == len(captures) == 1
    capture, = captures
    clock = datetime.fromisoformat(capture["modeled_at"])
    assert before <= clock <= after and clock.utcoffset() == timedelta(0)
    assert capture == {"fixture_id": 9001, "league_id": 39, "home_id": 10, "away_id": 11,
                       "scheduled_start": match["fixture"]["date"], "modeled_at": clock.isoformat(),
                       "model_scope": engine.MODEL_SCOPE_SAME_COMPETITION,
                       "model_version": engine.CHALLENGE_PREDICTION_VERSION,
                       "probabilities": engine.supplemental_goal_probabilities(models[0])}
    assert len(capture["probabilities"]) == 98
    assert all(candidate.market_key in engine.MARKET_BY_KEY for candidate in actual)
    old = "RESULT_TOTAL_12_OVER_1_5"
    assert capture["probabilities"][old] == models[0]["probabilities"][old][0]
    assert capture["probabilities"][old] != pytest.approx(models[0]["raw_probabilities"][old][0])


@pytest.mark.parametrize("scenario", ["non_wettfinder", "legacy_goal", "live", "no_clock", "wrong_clock", "already_late"])
def test_capture_does_not_leak_into_other_modes_or_unverified_times(scenario):
    kickoff = datetime.now(timezone.utc) + timedelta(days=-1 if scenario == "already_late" else 1)
    match, history = _match(kickoff)
    options = dict(candidate_profile=engine.CANDIDATE_PROFILE_WETTFINDER, goal_model=engine.PRODUCTION_GOAL_MODEL)
    if scenario == "non_wettfinder":
        options["candidate_profile"] = engine.CANDIDATE_PROFILE_CHALLENGE
    elif scenario == "legacy_goal":
        options["goal_model"] = engine.GOAL_MODEL_LEGACY
    elif scenario == "live":
        match["fixture"]["status"]["short"] = "1H"
    elif scenario == "no_clock":
        match["fixture"]["date"] = kickoff.replace(tzinfo=None).isoformat()
    elif scenario == "wrong_clock":
        match["fixture"]["timestamp"] = int(kickoff.timestamp()) - 120
    captures = []
    engine.build_fixture_candidates(match, history, {}, supplemental_capture=captures.append, **options)
    assert not captures
