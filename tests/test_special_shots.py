"""Shot majority: contrast fit, labels, chronology and deployed logit basis."""

import numpy as np
import pytest

from scripts.fit_special_shots import evaluate_shots, fit_shots
from special_football import _SHOTS, _shot_majority


def _archive():
    return [
        {
            "day": f"2026-11-{1 + i % 28:02d}" if i < 120 else f"2026-12-{1 + i % 27:02d}",
            "league": i % 2,
            "profile": (1 + i % 7 / 4, 0.7 + i % 11 / 8),
            "Total Shots": ((12, 10), (9, 9), (6, 13))[i % 3],
            "Shots on Goal": (0, 6),
        }
        for i in range(147)
    ]


def test_time_split_excludes_future_results_and_never_uses_shots_on_goal():
    games = _archive()
    report = evaluate_shots(games)
    assert report["test"] == [9, 9, 9]
    for g in games[120:]:
        g["Total Shots"] = (11, 7)
    games[-1].pop("Total Shots")
    revised = evaluate_shots(games)
    assert revised["test"] == [26, 0, 0]
    assert revised["weights"] == report["weights"]
    with pytest.raises(ValueError, match="training window"):
        fit_shots(games[:121])


@pytest.mark.parametrize("shots", [(1, -1), (True, 1), (1, 2.5), (1,)])
def test_bad_final_counts_do_not_become_draws_or_wins(shots):
    games = _archive()
    games[0]["Total Shots"] = shots
    with pytest.raises(ValueError, match="invalid shot counts"):
        evaluate_shots(games)


def test_runtime_matches_multinomial_logits_at_home_and_away_extremes():
    weights = np.array([_SHOTS["SHOTS_" + side] for side in ("HOME", "DRAW", "AWAY")])
    for h, a in [(0.1, 4.9), (1.4, 1.4), (3.9, 1.2)]:
        fitted = np.exp(weights @ np.array([1, h - a]))
        assert list(_shot_majority(h, a).values()) == pytest.approx(fitted / fitted.sum())


def test_a_larger_mismatch_cannot_inflate_the_draw():
    neutral = _shot_majority(1, 1)
    assert neutral == pytest.approx(_shot_majority(2, 2))
    for h, a, leader in ((4.9, 0.2, "HOME"), (0.2, 4.9, "AWAY")):
        extreme = _shot_majority(h, a)
        assert extreme["SHOTS_DRAW"] < neutral["SHOTS_DRAW"]
        assert extreme["SHOTS_" + leader] > neutral["SHOTS_" + leader]
