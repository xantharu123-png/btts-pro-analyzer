"""Offline challenger for the guest clean-sheet mass of the calibrated score law."""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit

from football_form_strength import EXCLUDED_LEAGUE_IDS


def venue_features(fixture, history):
    """Guest blanks away and host clean sheets at home, centered on previous league games."""
    import challenge_engine as ce

    league = fixture["league"]["id"]
    cutoff = ce._fixture_datetime(fixture)
    if not cutoff or league in EXCLUDED_LEAGUE_IDS or league == 5 or ce._venue_home_edge_unknown(fixture):
        return None
    cutoff = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    home, guest = (fixture["teams"][k]["id"] for k in ("home", "away"))
    games = [r for r in history if r["league"]["id"] == league
             and r["fixture"]["id"] != fixture["fixture"]["id"]
             and not ce._venue_home_edge_unknown(r) and ce._is_completed_before(r, cutoff)]
    if len(games) < ce.MIN_LEAGUE_MATCHES:
        return None
    rate = sum(ce._fixture_score(r)[1] == 0 for r in games) / len(games)
    visits = ce._team_observations(games, guest, cutoff, venue="away", limit=12)
    hosts = ce._team_observations(games, home, cutoff, venue="home", limit=12)
    if min(len(visits), len(hosts)) < ce.MIN_VENUE_MATCHES:
        return None

    def centered(seq, index):
        return (sum(row[index] == 0 for row in seq) - len(seq) * rate) / (len(seq) + 4)

    return centered(visits, 0), centered(hosts, 1)


def fit(samples, cutoff, *, combined=False):
    """One ridge-logistic offset fit. All coefficients stay frozen after cutoff."""
    train = [(p, pair, y) for day, p, pair, y in samples if day < cutoff]
    if not train:
        raise ValueError("no earlier training games")
    p, x, y = map(np.asarray, zip(*train))
    width = 4 if combined else 2
    if (x.shape != (len(train), width) or not np.isfinite(x).all() or not ((p > 0) & (p < 1)).all()
            or set(y) != {0, 1}):
        raise ValueError("invalid training data")
    offset = logit(p)

    def loss(w):
        z = offset + x @ w
        return np.sum(np.logaddexp(0, z) - y * z) + .5 * w @ w, x.T @ (expit(z) - y) + w

    result = minimize(loss, np.zeros(width), jac=True, method="BFGS")
    if not result.success or not np.isfinite(result.x).all():
        raise ValueError("guest zero model did not converge")
    return tuple(map(float, result.x))


def zero_chance(p, features, weights):
    if not 0 < p < 1:
        raise ValueError("invalid original zero chance")
    q = float(expit(logit(p) + math.fsum(a * b for a, b in zip(features, weights, strict=True))))
    if not 0 < q < 1:
        raise ValueError("invalid corrected zero chance")
    return q


def redistribute(matrix, target):
    """Change only the mass of the two partitions. Never fabricate missing support."""
    if not 0 < target < 1 or not all(math.isfinite(p) and p >= 0 for p in matrix.values()):
        raise ValueError("invalid law")
    zero = math.fsum(p for (_, a), p in matrix.items() if a == 0)
    positive = math.fsum(p for (_, a), p in matrix.items() if a > 0)
    if min(zero, positive) <= 0 or abs(zero + positive - 1) > 1e-10:
        raise ValueError("incomplete law")
    return {cell: p / zero * target if cell[1] == 0 else p / positive * (1 - target)
            for cell, p in matrix.items()}
