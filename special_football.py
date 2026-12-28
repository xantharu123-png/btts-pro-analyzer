"""Price-blind football special markets, research estimates for regulation time.

Frozen 01–30 Nov 2026 Zurich archive fit, see scripts/fit_special_football.py.
Team goal tails are converted to Poisson-equivalent rates as in the replay;
these are not observed xG. The December holdout did not enter the fit. Its
binary Brier results do not certify the constrained race or a betting edge.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from statistics import median


MODEL_VERSION = "football-special:nov2026-ridge10-race-simplex-shots-v2"
_INPUT_VERSION = "challenge-engine:legacy-form-strength-joint-calibration-v1"
_TEAM_LINE = re.compile(r"(HOME|AWAY)_(OVER|UNDER)_([012])_5")
_SIDES = ("HOME", "AWAY")

# Logits on raw units: intercept, sum, absolute difference, signed home gap.
# Half wins / neither reaches 2: n=488. Ordered races and streaks: n=249.
_WEIGHTS = {
    "HALF_WIN_AWAY": (0.02324418958251573, -0.038383175845611996, -0.11310464344772886, -0.7888142530690144),
    "HALF_WIN_HOME": (-0.9268271849099272, 0.23130156127900492, 0.4881680520657349, 0.9035867523541292),
    "RACE2_AWAY": (-1.1079149245906657, 0.0016479023089222798, 0.2577692594922521, -0.9701878428997587),
    "RACE2_HOME": (-2.057624696079621, 0.5193479430876733, -0.07559040499155965, 0.6729855780113888),
    "RACE2_NONE": (1.595663323727992, -0.6865933213953506, -0.4404983916896313),
    "STREAK2_AWAY": (-1.426366173254275, 0.11951555067377789, 0.20016477293638796, -1.0194680468741741),
    "STREAK2_HOME": (-3.4560144549720557, 0.8897045284722234, 0.16125258197038467, 0.5982020300548047),
}


# Multinomial ridge logits for regulation Total Shots, not Shots on Goal.
# November archive only; see scripts/fit_special_shots.py for the full fit.
_SHOTS = {
    "SHOTS_HOME": (0.21149718180256857, 0.6333872163643903),
    "SHOTS_DRAW": (-2.305337003452252, 0.0),
    "SHOTS_AWAY": (-0.21149718180256857, -0.6333872163643903),
}


def _shot_majority(home: float, away: float) -> dict[str, float]:
    logits = {k: offset + slope * (home - away) for k, (offset, slope) in _SHOTS.items()}
    maximum = max(logits.values())
    values = {k: math.exp(value - maximum) for k, value in logits.items()}
    total = sum(values.values())
    return {k: value / total for k, value in values.items()}


def _snapshot(row: dict) -> tuple | None:
    fixture, home, away = (row.get(k) for k in ("fixture_id", "home_id", "away_id"))
    if (
        any(type(n) is not int or n <= 0 for n in (fixture, home, away))
        or home == away
        or row.get("event_identity") != f"football:{fixture}"
        or row.get("source") != "football_challenge"
        or row.get("sport") != "Fußball"
        or row.get("model_version") != _INPUT_VERSION
        or row.get("prediction_version", _INPUT_VERSION) != _INPUT_VERSION
    ):
        return None
    try:
        cutoff, modeled, start = (
            datetime.fromisoformat(row.get(key))
            for key in ("input_cutoff_at", "modeled_at", "scheduled_start")
        )
        if any(t.tzinfo is None for t in (cutoff, modeled, start)) or not cutoff <= modeled < start:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return fixture, home, away, cutoff, modeled, start


def _cdf(k: int, rate: float) -> float:
    return math.exp(-rate) * (1 + (rate if k else 0) + (rate * rate / 2 if k == 2 else 0))


def _rate(k: int, under: float) -> float:
    """Invert P(G <= k) for the goal line k + 0.5, k in {0, 1, 2}."""
    lo, hi = 0.0, 64.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _cdf(k, mid) > under:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _team_profile(lines: dict[str, float], side: str):
    # A missing line is not a zero. Only implications of observed lines
    # constrain the estimate, e.g. P(3+) <= P(2+) <= P(1+).
    rates = []
    tails = {}
    for k in range(3):
        for direction in ("OVER", "UNDER"):
            key = f"{side}_{direction}_{k}_5"
            if key not in lines:
                continue
            p = lines[key]
            under = p if direction == "UNDER" else 1 - p
            if not _cdf(k, 64.0) < under < 1 or (k in tails and abs(1 - under - tails[k]) > 1e-10):
                return None
            tails[k] = 1 - under
            rates.append(_rate(k, under))
    if not rates:
        return None
    lower = [max((p for j, p in tails.items() if j >= k), default=0.0) for k in range(3)]
    upper = [min((p for j, p in tails.items() if j <= k), default=1.0) for k in range(3)]
    if any(lo > hi for lo, hi in zip(lower, upper)):
        return None
    return median(rates), lower, upper


def _raw(home: float, away: float) -> dict[str, float]:
    features = (1.0, home + away, abs(home - away), home - away)
    return {
        key: 1 / (1 + math.exp(-sum(a * b for a, b in zip(weights, features))))
        for key, weights in _WEIGHTS.items()
    }


def _constrain(raw, home, away, lines):
    """Normalise the three-way race, then apply known marginal bounds.

    The race has a winner iff H>=2 or A>=2. Neither side can win the race
    more often than it reaches two goals. Retain the fitted conditional
    home:away ratio wherever the observed team lines permit it.
    """
    raw_some = raw["RACE2_HOME"] + raw["RACE2_AWAY"]
    some = raw_some / (raw_some + raw["RACE2_NONE"])
    h_lo, a_lo = home[1][1], away[1][1]
    h_hi, a_hi = home[2][1], away[2][1]
    some = min(h_hi + a_hi, max(some, h_lo, a_lo))
    race_home = min(h_hi, max(some - a_hi, some * raw["RACE2_HOME"] / raw_some))
    out = {"RACE2_NONE": 1 - some, "RACE2_HOME": race_home, "RACE2_AWAY": some - race_home}
    for side, team, opp in (("HOME", home, away), ("AWAY", away, home)):
        _, lo, hi = team
        opp_hi = opp[2]
        # Every regulation win implies a won half, and a won half a goal.
        # A team scoring k goals while the other scores <k must win.
        min_half = max(lines.get(f"RESULT_{side}", 0.0), max(a - b for a, b in zip(lo, opp_hi)))
        if min_half > hi[0]:
            return {}
        half = f"HALF_WIN_{side}"
        out[half] = min(hi[0], max(min_half, raw[half]))
        # Without a two-goal run a side can outscore its opponent by at
        # most one; a run also implies that the race has a winner.
        streak = f"STREAK2_{side}"
        min_run = max(lo[1] - opp_hi[0], lo[2] - opp_hi[1])
        out[streak] = min(hi[1], some, max(min_run, raw[streak]))
    return out if all(0 < value < 1 for value in out.values()) else {}


def projections(rows: list[dict]) -> dict[str, float]:
    """One validated, price-unfiltered fixture snapshot. No I/O or clock.

    The caller is responsible for the as-of time and eligibility. Require the
    same dated model revision on every row and a team goal line on both sides.
    """
    if not isinstance(rows, list) or not rows:
        return {}
    identity = None
    lines = {}
    for row in rows:
        if not isinstance(row, dict):
            return {}
        revision = _snapshot(row)
        key, p = row.get("market_key"), row.get("probability")
        if (
            revision is None
            or (identity is not None and identity != revision)
            or not isinstance(key, str)
            or not key.strip()
            or type(p) not in (int, float)
            or not 0 < p < 1
        ):
            return {}
        identity = revision
        if _TEAM_LINE.fullmatch(key) or key in ("RESULT_HOME", "RESULT_AWAY"):
            if key in lines and lines[key] != p:
                return {}
            lines[key] = p
    if lines.get("RESULT_HOME", 0) + lines.get("RESULT_AWAY", 0) > 1:
        return {}
    home, away = (_team_profile(lines, side) for side in _SIDES)
    if not home or not away:
        return {}
    out = _constrain(_raw(home[0], away[0]), home, away, lines)
    if out:
        out.update(_shot_majority(home[0], away[0]))
    return out
