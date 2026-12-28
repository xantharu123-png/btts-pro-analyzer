"""Reproduce the frozen Nov 2026 coefficients. No network, DB or file access.

Pass the in-memory datasets from the 28 Dec archive replay, or concatenate this
file after fussball-replay.py on isolated Python stdin. Rows: Zurich kick-off
day, league, [sum of rates, absolute gap, signed home gap for team markets],
binary outcome. November results had to be recorded before Dec 1 00:00 Zurich.
No December labels, optimised thresholds or prices enter this fit.
"""

import json

import numpy as np


TARGETS = {
    "HALF_WIN_HOME": ("won_half_home", 488),
    "HALF_WIN_AWAY": ("won_half_away", 488),
    "RACE2_NONE": ("race_none", 488),
    "RACE2_HOME": ("race_home", 249),
    "RACE2_AWAY": ("race_away", 249),
    "STREAK2_HOME": ("two_run_home", 249),
    "STREAK2_AWAY": ("two_run_away", 249),
}


def fit_november(datasets):
    result = {}
    for key, (label, count) in TARGETS.items():
        rows = [(x, y) for day, _, x, y in datasets[label] if "2026-11-01" <= day < "2026-12-01"]
        if len(rows) != count:
            raise ValueError(f"unexpected cohort size for {label}")
        x, y = (np.array(col, dtype=float) for col in zip(*rows))
        if x.shape != (count, 2 if key == "RACE2_NONE" else 3) or not np.isin(y, [0, 1]).all():
            raise ValueError("invalid training data")
        mu, scale = x.mean(axis=0), x.std(axis=0)
        if not np.isfinite(x).all() or not (scale > 0).all():
            raise ValueError("invalid rates")
        design = np.column_stack([np.ones(count), (x - mu) / scale])
        penalty = np.diag([0] + [10] * x.shape[1])
        beta = np.zeros(design.shape[1])
        for _ in range(40):
            p = 1 / (1 + np.exp(-design @ beta))
            hessian = (design.T * (p * (1 - p))) @ design + penalty
            step = np.linalg.solve(hessian, design.T @ (y - p) - penalty @ beta)
            beta += step
            if abs(step).max() < 1e-9:
                break
        else:
            raise ValueError("logit did not converge")
        weights = beta[1:] / scale
        result[key] = [float(beta[0] - mu @ weights), *weights.tolist()]
    return result


if __name__ == "__main__":
    if "datasets" not in globals():
        raise SystemExit("Append this helper to fussball-replay.py in the isolated archive runner.")
    print(json.dumps(fit_november(globals()["datasets"]), sort_keys=True, allow_nan=False))
