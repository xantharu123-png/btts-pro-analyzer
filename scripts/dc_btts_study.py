"""Offline paired comparison of DC & BTTS; no quotes, no deployment, no writes to BetBoy."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from itertools import groupby
from math import sqrt
from pathlib import Path
import json
import sys

import numpy as np
from scipy.optimize import minimize
from scipy.special import log_softmax

from scripts import dc_btts_replay as base

CUT = 0.455
BOOT = 10000
ALPHA = 0.05 / 3


@dataclass
class Stats:
    played: int = 0
    points: int = 0
    goals: int = 0
    scored: int = 0
    conceded: int = 0

    def add(self, x, y):
        self.played += 1
        self.points += 3 if x > y else int(x == y)
        self.goals += x
        self.scored += int(x > 0)
        self.conceded += int(y > 0)


def pressure(teams, h, a):
    for i in (h, a):
        team = teams[i]
        if not any(
            t not in (h, a)
            and r.played == team.played
            and 2 <= r.points - team.points <= 3
            for t, r in teams.items()
        ):
            return 0.0
    return min(1.0, min(teams[h].played, teams[a].played) / (2 * (len(teams) - 1)))


def features(teams, h, a, home_p, away_p, expected):
    if not (h in teams and a in teams) or min(teams[h].played, teams[a].played) < 5:
        return None
    if abs(home_p - away_p) < 1e-12:
        return None
    n = sum(t.played for t in teams.values())
    mean = sum(t.goals for t in teams.values()) / n
    rate = sum(t.scored for t in teams.values()) / n
    fav, dog = (teams[h], teams[a]) if home_p > away_p else (teams[a], teams[h])
    return [
        min((t.goals + 5 * mean) / (t.played + 5) for t in (fav, dog)),
        (fav.conceded + 5 * rate) / (fav.played + 5),
        (dog.scored + 5 * rate) / (dog.played + 5),
        home_p + away_p,
        expected,
        pressure(teams, h, a),
    ]


def ids(g):
    return tuple(g["teams"][s]["id"] for s in ("home", "away"))


def samples(games, probs):
    teams = defaultdict(Stats)
    played = set()
    for d, rows in groupby(games, key=lambda g: g["fixture"]["date"][:10]):
        batch = list(rows)
        if any(ids(g) in played for g in batch):
            break
        for g in batch:
            event = str(g["fixture"]["id"])
            if event not in probs:
                continue
            law, home, away, expected = probs[event]
            x = features(teams, *ids(g), home, away, expected)
            if x is None:
                continue
            day = date.fromisoformat(d)
            label = base.onehot(g["goals"]["home"], g["goals"]["away"])
            yield day, law, x, label
        for g in batch:
            h, a = ids(g)
            hg, ag = g["goals"]["home"], g["goals"]["away"]
            teams[h].add(hg, ag)
            teams[a].add(ag, hg)
            played.add((h, a))


def load(root, cache):
    entries = []
    raw = forecast = 0
    for lid, league in base.LEAGUES.items():
        for season in base.SEASONS:
            g = base.games(root, lid, season)
            probs = json.loads(
                (cache / f"base_{lid}_{season}.json").read_text(encoding="utf-8")
            )
            assert set(probs) <= set(str(v["fixture"]["id"]) for v in g)
            raw += len(g)
            forecast += len(probs)
            entries.extend((season, league, *s) for s in samples(g, probs))
    if raw != 36369:
        raise ValueError(f"reconcile raw sample first: {raw}")
    print(f"source={raw} valid_model={forecast} pairs={len(entries)}", file=sys.stderr)
    return entries


def fit(laws, x, y, training):
    """Shared multinomial offset, not independent bets; no labels after training."""
    if np.any(laws <= 0) or not np.allclose(laws.sum(axis=1), 1):
        raise ValueError("invalid base laws")
    mu, sd = x[training].mean(axis=0), x[training].std(axis=0)
    if not np.all(sd > 0):
        raise ValueError("missing feature variation")
    design = np.column_stack([np.ones(len(x)), (x - mu) / sd])
    X = design[training]
    Y = y[training]
    L = np.log(laws[training])

    def objective(flat):
        beta = flat.reshape(X.shape[1], 4)
        ll = log_softmax(L + X @ beta, axis=1)
        grad = X.T @ (np.exp(ll) - Y)
        grad[1:] += 100 * beta[1:]
        return -(Y * ll).sum() + 50 * np.sum(beta[1:] ** 2), grad.ravel()

    fit = minimize(
        objective,
        np.zeros(X.shape[1] * 4),
        jac=True,
        method="L-BFGS-B",
        options={"ftol": 1e-13, "maxiter": 400},
    )
    if not fit.success:
        raise ValueError(fit.message)
    beta = fit.x.reshape(X.shape[1], 4)
    return np.exp(log_softmax(np.log(laws) + design @ beta, axis=1)), beta


def counts(p, y, cut=CUT):
    choose = p >= cut
    n = int(choose.sum())
    wins = int(y[choose].sum())
    rate = wins / n if n else None
    if not n:
        return dict(n=0, wins=0, rate=None)
    z = 1.959964
    denom = 1 + z * z / n
    center = (rate + z * z / 2 / n) / denom
    hw = z * sqrt(rate * (1 - rate) / n + (z / 2 / n) ** 2) / denom
    return dict(
        n=n,
        wins=wins,
        rate=rate,
        model=float(p[choose].mean()),
        wilson=[center - hw, center + hw],
    )


def paired(blocks, numer, denom):
    _, index = np.unique(blocks, return_inverse=True)
    a = np.bincount(index, weights=numer)
    b = np.bincount(index, weights=denom)
    if not b.sum() or len(a) < 2:
        return None, None
    draw = np.random.default_rng(29122026).integers(0, len(a), size=(BOOT, len(a)))
    weights = b[draw].sum(axis=1)
    if np.any(weights == 0):
        return None, None
    lo, hi = np.quantile(a[draw].sum(axis=1) / weights, [ALPHA / 2, 1 - ALPHA / 2])
    return float(lo), float(hi)


def joint(laws):
    return laws @ np.array([[1, 1, 0], [0, 1, 1], [1, 0, 1], [0, 0, 0]])


def stats(p, y):
    loss = -np.mean(y * np.log(p) + (1 - y) * np.log1p(-p))
    return dict(
        brier=float(np.mean((p - y) ** 2)),
        logloss=float(loss),
        selected=counts(p, y),
        mean=float(p.mean()),
        hit=float(y.mean()),
    )


def matched_volume(p, q, y):
    """Retrospective rank diagnostic only: no use in selection or release gates."""
    n = int((q >= CUT).sum())
    incumbent = np.argsort(-p, kind="stable")[:n]
    candidate = np.argsort(-q, kind="stable")[:n]
    return dict(
        n=n,
        base=int(y[incumbent].sum()),
        six=int(y[candidate].sum()),
        overlap=int(np.intersect1d(incumbent, candidate).size),
    )


def evaluate(period, week, y, orig, six, five):
    results = {}
    for k, market in enumerate(base.SIDES):
        m = results[market] = {}
        for label, mask in [
            ("2024", period == 2024),
            ("2025", period == 2025),
            ("both", period >= 2024),
        ]:
            actual = y[mask, k]
            p, q, r = orig[mask, k], six[mask, k], five[mask, k]
            c = m[label] = dict(
                n=len(actual),
                base=stats(p, actual),
                six=stats(q, actual),
                five=stats(r, actual),
            )
            c["difference"] = c["six"]["brier"] - c["base"]["brier"]
            c["both_selected"] = int(((q >= CUT) & (p >= CUT)).sum())
            if label != "both":
                c["volume"] = matched_volume(p, q, actual)
            if label == "both":
                c["brier_interval"] = paired(
                    week[mask], (q - actual) ** 2 - (p - actual) ** 2, np.ones(len(p))
                )
                c["rate_interval"] = paired(week[mask], actual * (q >= CUT), q >= CUT)
                c["pressure_interval"] = paired(
                    week[mask], (q - actual) ** 2 - (r - actual) ** 2, np.ones(len(p))
                )
                c["added"] = counts(q[p < CUT], actual[p < CUT])
                c["removed"] = counts(p[q < CUT], actual[q < CUT])
        full = m["both"]
        m["passed"] = bool(
            all(
                m[j]["difference"] < 0 and (m[j]["six"]["selected"]["rate"] or 0) > CUT
                for j in ["2024", "2025"]
            )
            and full["brier_interval"][1] is not None
            and full["brier_interval"][1] < 0
            and full["rate_interval"][0] is not None
            and full["rate_interval"][0] > CUT
            and full["six"]["logloss"] <= full["base"]["logloss"]
            and full["six"]["selected"]["rate"]
            >= (full["base"]["selected"]["rate"] or 0)
        )
    return results


def compare(entries):
    seasons, leagues, days, L, X, Y = zip(*entries)
    period = np.asarray(seasons)
    week = np.array([(d.toordinal() - 1) // 7 for d in days])
    laws, x, y = map(lambda v: np.asarray(v, dtype=float), (L, X, Y))
    train = period < 2024
    assert max(d for d, t in zip(days, train) if t) < min(
        d for d, t in zip(days, train) if not t
    )
    assert max(d for d, s in zip(days, seasons) if s == 2024) < min(
        d for d, s in zip(days, seasons) if s == 2025
    )
    full, beta = fit(laws, x, y, train)
    reduced, _ = fit(laws, x[:, :5], y, train)
    older = joint(laws)
    proposed = joint(full)
    actual = joint(y)
    results = evaluate(period, week, actual, older, proposed, joint(reduced))
    results["sample"] = {
        "train": int(train.sum()),
        "pressure": int((x[~train, -1] > 0).sum()),
        "weeks": len(set(week[~train])),
        "league_count": len(set(leagues)),
        "begin": min(d for d, t in zip(days, train) if not t).isoformat(),
        "end": max(days).isoformat(),
    }
    results["weights"] = beta.tolist()
    results["league"] = {}
    for lg in sorted(set(leagues)):
        m = (np.asarray(leagues) == lg) & (~train)
        results["league"][lg] = {
            s: dict(
                n=int(m.sum()),
                base=counts(older[m, k], actual[m, k]),
                six=counts(proposed[m, k], actual[m, k]),
            )
            for k, s in enumerate(base.SIDES)
        }
    return results


if __name__ == "__main__":
    base.install_guard()
    print(
        json.dumps(compare(load(Path(sys.argv[1]), Path(sys.argv[2]))), allow_nan=False)
    )
