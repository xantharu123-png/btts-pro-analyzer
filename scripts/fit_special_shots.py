"""Historical fit of the shot 1X2 from the frozen December 28 match archive.

Run after defining samples() from the football replay, never in production.
Only aggregate counts, coefficients and errors are returned. Fixed windows,
features, ridge and league comparator; held-out labels never used for fitting.
"""

import json

import numpy as np


def _features(games):
    return np.array([h - a for h, a in (g["profile"] for g in games)])


def _labels(games):
    pairs = [g["Total Shots"] for g in games]
    if not all(len(p) == 2 and all(type(v) is int and v >= 0 for v in p) for p in pairs):
        raise ValueError("invalid shot counts")
    return np.eye(3)[[0 if h > a else 1 if h == a else 2 for h, a in pairs]]


def _softmax(scores):
    exp = np.exp(scores - scores.max(axis=1, keepdims=True))
    return exp / exp.sum(axis=1, keepdims=True)


def fit_shots(training):
    if len(training) < 80 or any(not "2026-11-01" <= g["day"] < "2026-12-01" for g in training):
        raise ValueError("unexpected training window or sample size")
    x, y = _features(training), _labels(training)
    mu, scale = x.mean(), x.std()
    if not np.isfinite(x).all() or scale <= 0 or not (y.sum(axis=0) > 0).all():
        raise ValueError("invalid training cohort")
    # With few ties only learn a draw intercept. For a signed pre-match
    # difference d, logit(home) = b + w*d and logit(away) = -(b + w*d).
    design = np.zeros((len(x), 3, 3))
    design[:, 0, 0] = 1
    design[:, 1, 1] = 1
    design[:, 0, 2] = (x - mu) / scale
    design[:, 2] = -design[:, 0]
    penalty = np.diag([0, 0, 2 * 10])  # ridge 10 on both opposed slopes
    beta = np.zeros(3)
    for _ in range(40):
        p = _softmax(design @ beta)
        g = np.einsum("nki,nk->i", design, y - p) - penalty @ beta
        cov = p[:, :, None] * (np.eye(3) - p[:, None, :])
        hessian = np.einsum("nki,nkl,nlj->ij", design, cov, design)
        step = np.linalg.solve(hessian + penalty, g)
        beta += step
        if abs(step).max() < 1e-10:
            break
    else:
        raise ValueError("multinomial fit did not converge")
    slope = beta[2] / scale
    offset = beta[0] - mu * slope
    return np.array([[offset, slope], [beta[1], 0], [-offset, -slope]])


def evaluate_shots(games):
    usable = [g for g in games if g.get("profile") and "Total Shots" in g]
    training = [g for g in usable if "2026-11-01" <= g["day"] < "2026-12-01"]
    test = [g for g in usable if "2026-12-01" <= g["day"] < "2026-12-28"]
    if not test:
        raise ValueError("empty test window")
    w = fit_shots(training)
    t, y = _labels(training), _labels(test)
    p = _softmax(np.column_stack([np.ones(len(test)), _features(test)]) @ w.T)
    league = np.array([g["league"] for g in training])
    priors = {}
    for lid in sorted(set(league)):
        take = league == lid
        priors[lid] = (t[take].sum(axis=0) + 20 * t.mean(axis=0)) / (take.sum() + 20)
    baseline = np.array([priors.get(g["league"], t.mean(axis=0)) for g in test])
    days, ix = np.unique([g["day"] for g in test], return_inverse=True)
    gain = (baseline - y) ** 2 - (p - y) ** 2
    daily = np.array([gain[ix == i].sum(axis=0) for i in range(len(days))])
    draws = np.random.default_rng(2412).multinomial(len(days), np.full(len(days), 1 / len(days)), size=20000)
    boot = draws @ daily / (draws @ np.bincount(ix))[:, None]
    return {
        "weights": w.tolist(),
        "training": t.sum(axis=0).tolist(),
        "test": y.sum(axis=0).tolist(),
        "test_days": len(days),
        "predicted": p.mean(axis=0).tolist(),
        "brier": ((p - y) ** 2).mean(axis=0).tolist(),
        "league": ((baseline - y) ** 2).mean(axis=0).tolist(),
        "gain": gain.mean(axis=0).tolist(),
        "interval": np.quantile(boot, [.025, .975], axis=0).tolist(),
        "summed_interval": np.quantile(boot.sum(axis=1), [.025, .975]).tolist(),
    }


if __name__ == "__main__":
    if "samples" not in globals():
        raise SystemExit("Use the read-only football replay up to and including samples().")
    print(json.dumps(evaluate_shots(globals()["samples"]()), allow_nan=False))
