"""Public latest-phase comparison only, without touching historical market keys."""

import math

import pytest

import live_market_comparison as comparison
from scanners.ultra_live_scanner_v3 import UltraLiveScanner


def _snapshot(xg, *, score=(0, 0), minute=60, phase="2H", red=0, extra=0):
    return {
        "model_version": comparison.LIVE_ONLY_MODEL_VERSION,
        "live_data_quality": "LOW", "fixture_id": 81, "home_team_id": 7, "away_team_id": 9,
        "home_team": "Heim", "away_team": "Gast", "home_score": score[0], "away_score": score[1],
        "minute": minute,
        "phase_data": UltraLiveScanner._regulation_clock({"short": phase, "elapsed": minute, "extra": extra}),
        "xg_data": {"home_xg": xg[0], "away_xg": xg[1]},
        "red_cards": UltraLiveScanner._red_card_state(
            {"red_cards_home": 0, "red_cards_away": red},
            home_score=score[0], away_score=score[1], minute=minute, red_card_minute=48 if red else None,
        ),
    }


def _window(delta, *, minute=60, duration=8):
    counts = tuple(2 if dx else 0 for dx in delta)
    return {"minutes": duration, "from_minute": minute - duration, "from_extra": 0,
            "to_minute": minute, "to_extra": 0,
            "deltas": {"xg": delta, "shots": counts, "on_target": counts, "corners": (0, 0)}}


def _pick(picks, market, side):
    return next(row for row in picks if (row.market, row.side) == (market, side))


def test_anchored_phase_limits_quiet_start_and_does_not_replace_the_public_model():
    current = _snapshot((.07, .04), minute=20, phase="1H")
    window = _window((0., 0.), minute=20, duration=5)
    original = comparison.compare_recent_phase_markets(current, window)
    assert _pick(original, "ft_total", "under_0_5").probability > .65
    candidate = comparison.compare_anchored_phase_markets(current, window, league=39)
    assert _pick(candidate, "ft_total", "under_0_5").probability < .4
    assert comparison.compare_recent_phase_markets(current, window) == original
    assert comparison.compare_anchored_phase_markets(current, window, league=None) is None
    assert comparison.compare_anchored_phase_markets(current, window, league=9999999) is None
    assert comparison.compare_anchored_phase_markets(current, {}, league=39) is None


def test_anchored_phase_uses_added_time_score_and_verified_dismissal_only_once():
    late = _snapshot((1., .8), minute=89, score=(1, 0))
    window = _window((.10, .04), minute=89)
    probe = comparison.compare_anchored_phase_markets
    picks = probe(late, window, league=39)
    assert _pick(picks, "ft_total", "over_1_5").probability > .07
    assert _pick(picks, "ft_result", "home").probability > .8
    ten = _snapshot((1., .8), minute=89, score=(1, 0), red=1)
    assert (_pick(probe(ten, window, league=39), "team_scores", "away").probability
            < _pick(picks, "team_scores", "away").probability)
    assert not any(p.has_clear_lift for p in probe(
        _snapshot((2., 1.), minute=64, red=1), _window((.25, .125), minute=64), league=39))
    assert probe(dict(late, prematch_prior_source="forbidden"), window, league=39) is None


def test_latest_verified_acceleration_can_support_overall_goal_market():
    current = _snapshot((1.1, 1.1), score=(1, 1))
    recent = _window((.95, .95))
    assert comparison.compare_live_markets(current) == []
    selection = _pick(comparison.compare_recent_phase_markets(current, recent), "ft_total", "over_2_5")
    prior_per_side = .15 / 52
    exposure = 52 + 2 * 8 + 30
    reference_per_side = (.15 + 2 * 8 * prior_per_side + 30 * prior_per_side) / exposure
    active_per_side = (.15 + 2 * .95 + 30 * prior_per_side) / exposure
    assert selection.reference == pytest.approx(1 - math.exp(-2 * reference_per_side * 30))
    assert selection.probability == pytest.approx(1 - math.exp(-2 * active_per_side * 30))
    assert selection.probability >= .55 and selection.has_clear_lift


def test_steady_playing_rates_cannot_turn_a_lead_or_existing_side_imbalance_into_a_signal():
    current = _snapshot((2., 1.), score=(4, 0), minute=64)
    assert comparison.compare_recent_phase_markets(current, _window((.25, .125), minute=64)) == []
    current["xg_data"] = {"home_xg": 2., "away_xg": 2.}
    assert comparison.compare_recent_phase_markets(current, _window((.25, .25), minute=64)) == []


def test_rounding_a_nearly_steady_but_asymmetric_phase_does_not_manufacture_clear_lift():
    current = _snapshot((2.11, 0), minute=15, phase="1H")
    picks = comparison.compare_recent_phase_markets(current, _window((.71, 0), minute=15, duration=5))
    assert picks is not None
    assert not any(pick.has_clear_lift for pick in picks)


@pytest.mark.parametrize(("away_shots", "away_corners"), [(0, 1), (1, 0), (1, 1)])
def test_zero_xg_blocked_shot_or_corner_does_not_erase_opponents_valid_pressure(away_shots, away_corners):
    current = _snapshot((2.2, .7), score=(1, 0))
    recent = _window((1.4, 0.0))
    original = comparison.compare_recent_phase_markets(current, recent)
    assert any(pick.has_clear_lift for pick in original)
    recent["deltas"].update(shots=(2, away_shots), corners=(0, away_corners))
    assert comparison.compare_recent_phase_markets(current, recent) == original
    assert comparison.paired_live_market_probabilities(current, recent) == ()  # frozen V2 research behavior


@pytest.mark.parametrize(("elapsed", "extra"), [(45, 3), (48, 0), (48, 3)])
def test_first_half_stoppage_uses_true_elapsed_and_conservative_regulation_horizon(elapsed, extra):
    current = _snapshot((1.1, 1.1), score=(1, 1), minute=elapsed, phase="1H", extra=extra)
    recent = _window((.95, .95), minute=48) | {"to_minute": 45, "to_extra": 3}
    pick = _pick(comparison.compare_recent_phase_markets(current, recent) or [], "ft_total", "over_2_5")
    earlier_pace = .15 / 40
    recent_rate = (.15 + 2 * .95 + 30 * earlier_pace) / (40 + 2 * 8 + 30)
    assert pick.probability == pytest.approx(1 - math.exp(-2 * recent_rate * 45))


def test_red_card_state_without_recent_change_is_not_a_new_signal():
    current = _snapshot((2., 1.), score=(1, 0), minute=64, red=1)
    assert comparison.compare_recent_phase_markets(current, _window((.25, .125), minute=64)) == []


@pytest.mark.parametrize("damage", [
    {},
    {"to_minute": 61},
    {"from_extra": 1},
    {"deltas": {"xg": (.7, .1), "shots": (0, 0), "on_target": (0, 0), "corners": (0, 0)}},
    {"deltas": {"xg": (.7, .0), "shots": (2, 1), "on_target": (2, 1), "corners": (0, 0)}},
    {"deltas": {"xg": (.7, .0), "shots": (1, 0), "on_target": (2, 0), "corners": (0, 0)}},
    {"deltas": {"xg": (2.01, .0), "shots": (2, 0), "on_target": (1, 0), "corners": (0, 0)}},
])
def test_missing_future_or_uncorroborated_window_never_uses_the_old_model(damage):
    current = _snapshot((2., 1.), score=(1, 0))
    assert comparison.compare_recent_phase_markets(current, _window((.7, .1)) | damage if damage else {}) is None
    assert comparison.compare_recent_phase_markets(current, None) is None


def test_a_window_cannot_bridge_halves_even_if_the_counters_would_be_plausible():
    current = _snapshot((2., 1.), score=(1, 0), minute=48)
    assert comparison.compare_recent_phase_markets(current, _window((.7, .1), minute=48)) is None


def test_identical_settlement_canonicalizes_to_win_and_double_chance_in_public_v3_only():
    # A clear home acceleration makes the win/−0.5 event genuinely competitive.
    current = _snapshot((2.2, .7), score=(1, 0))
    recent = _window((1.4, .0))
    picks = comparison.compare_recent_phase_markets(current, recent)
    assert _pick(picks, "ft_result", "home").has_clear_lift
    assert not any(pick.market == "ft_handicap" and pick.side.endswith("_0_5") for pick in picks)
    assert comparison.canonical_live_market("ft_handicap", "away_minus_0_5") == ("ft_result", "away")
    assert comparison.canonical_live_market("ft_handicap", "home_plus_0_5") == ("ft_dc", "1x")
    assert comparison.canonical_live_market("ft_handicap", "away_plus_0_5") == ("ft_dc", "x2")
    assert comparison.canonical_live_market("ft_handicap", "home_minus_1_5") == ("ft_handicap", "home_minus_1_5")
    assert comparison.canonical_live_market("ft_handicap", "unsupported") is None
    assert comparison.final_verdict("ft_handicap", "home_minus_0_5", 1, 0) is True
    assert _pick(comparison.compare_live_markets(current), "ft_handicap", "home_minus_0_5")
