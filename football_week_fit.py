"""Offline fixture-week 1X2 comparison. Callers own the frozen temporal split."""

from collections import defaultdict
from datetime import date
import math

import numpy as np
from scipy.optimize import minimize
from scipy.special import log_softmax


_L2 = 10.0
_SIGN = np.array([1.0, 0.0, -1.0])


def _vector(values, *, optional=False):
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError("missing vector")
    # Zero contribution only; absence is never a fitted indicator or a rest day.
    items = tuple(0.0 if optional and v is None else v for v in values)
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in items):
        raise ValueError("invalid value in fixture-week model")
    return tuple(map(float, items))


def _base(p):
    p = _vector(p)
    if len(p) != 3 or not all(0 < v < 1 for v in p) or abs(math.fsum(p) - 1) > 1e-6:
        raise ValueError("invalid 1X2 distribution")
    total = math.fsum(p)
    return tuple(v / total for v in p)


def _row(row, size):
    if (
        not isinstance(row, (tuple, list))
        or len(row) != size
        or type(row[2]) is not int
        or row[2] not in (0, 1, 2)
    ):
        raise ValueError("invalid fixture-week row")
    return _base(row[0]), _vector(row[1], optional=True), row[2]


def fit(rows):
    """Minimize summed NLL + 10/2 * ||beta||²; no intercept or odds input."""
    data = [_row(row, 3) for row in rows]
    if not data or len({len(x) for _, x, _ in data}) != 1:
        raise ValueError("missing or inconsistent training data")
    p, x, y = map(np.asarray, zip(*data))
    offset, index = np.log(p), np.arange(len(y))

    def loss(beta):
        logs = log_softmax(offset + (x @ beta)[:, None] * _SIGN, axis=1)
        grad = x.T @ (np.exp(logs) @ _SIGN - _SIGN[y]) + _L2 * beta
        return -logs[index, y].sum() + 0.5 * _L2 * (beta @ beta), grad

    result = minimize(
        loss,
        np.zeros(x.shape[1]),
        jac=True,
        method="L-BFGS-B",
        options={"ftol": 1e-14, "gtol": 1e-8, "maxiter": 500},
    )
    if (
        not result.success
        or not np.isfinite(result.fun)
        or not np.isfinite(result.x).all()
    ):
        raise ValueError("fixture-week fit did not converge")
    return tuple(map(float, result.x))


def _adjust(p, x, beta):
    eta = math.fsum(a * b for a, b in zip(x, beta, strict=True))
    if not math.isfinite(eta):
        raise ValueError("invalid fixture-week offset")
    if eta == 0:
        return p
    return _base(tuple(map(float, np.exp(log_softmax(np.log(p) + eta * _SIGN)))))


def predict(p, features, beta):
    return _adjust(_base(p), _vector(features, optional=True), _vector(beta))


def _scores(daily):
    """Equal weight per game; paired sandwich interval clustered by game day."""
    count = sum(len(values) for values in daily.values())
    if not count:
        return dict.fromkeys(("old", "new", "delta", "low", "high"))
    old, new = (
        math.fsum(r[i] for rows in daily.values() for r in rows) / count for i in (0, 1)
    )
    delta, low, high = new - old, None, None
    days = len(daily)
    if days > 1:
        centered = [
            math.fsum(b - a - delta for a, b in rows) for rows in daily.values()
        ]
        se = math.sqrt(days / (days - 1) * math.fsum(v**2 for v in centered)) / count
        low, high = delta - 1.96 * se, delta + 1.96 * se
    return dict(old=old, new=new, delta=delta, low=low, high=high)


def compare(rows, beta):
    """Score both complete distributions on identical, settled rows by UTC day."""
    weights = _vector(beta)
    brier, loss = defaultdict(list), defaultdict(list)
    n = hits_old = hits_new = 0
    for row in rows:
        p, x, y = _row(row, 4)
        day = row[3]
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError("expected YYYY-MM-DD")
        q = _adjust(p, x, weights)
        n += 1
        hits_old += p.index(max(p)) == y
        hits_new += q.index(max(q)) == y
        brier[day].append(
            tuple(
                math.fsum((v - (i == y)) ** 2 for i, v in enumerate(r)) for r in (p, q)
            )
        )
        loss[day].append((-math.log(p[y]), -math.log(q[y])))
    return dict(
        n=n,
        days=len(brier),
        brier=_scores(brier),
        log_loss=_scores(loss),
        hits_old=hits_old,
        hits_new=hits_new,
    )
