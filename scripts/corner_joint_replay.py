"""Offline joint outcomes only. No access to prices, production, or providers."""

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from itertools import groupby
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import log_softmax

LEAGUES = "B1 D1 D2 E0 E1 E2 E3 F1 G1 I1 N1 P1 SP1 T1".split()
SEASONS = "1920 2021 2122 2223 2324 2425 2526".split()


@dataclass(frozen=True)
class Game:
    season: str
    league: str
    day: date
    teams: tuple
    ht: tuple
    ft: tuple
    corners: tuple
    shots: tuple | None
    on: tuple | None


@dataclass(frozen=True)
class Observation:
    season: str
    league: str
    day: date
    features: tuple
    label: int


def outcome(pair):
    return 0 if pair[0] > pair[1] else 2 if pair[0] < pair[1] else 1


def cell(goals, corners):
    band = int(sum(corners) >= 10) + int(sum(corners) >= 11)
    return 9 * outcome(goals) + 3 * outcome(corners) + band


def parse(r, season, league, *, keep_target=False):
    def pair(h, a):
        return int(r[h]), int(r[a])

    try:
        shots, on = pair("HS", "AS"), pair("HST", "AST")
        if min(shots + on) < 0 or any(u > v for u, v in zip(on, shots)):
            raise ValueError("shot mismatch")
    except (ValueError, TypeError):
        if not keep_target:
            return None
        shots = on = None
    try:
        g = Game(
            season,
            league,
            datetime.strptime(r["Date"], "%d/%m/%Y").date(),
            (r["HomeTeam"].strip(), r["AwayTeam"].strip()),
            pair("HTHG", "HTAG"),
            pair("FTHG", "FTAG"),
            pair("HC", "AC"),
            shots,
            on,
        )
    except (ValueError, TypeError, AttributeError):
        return None
    if (
        r["Div"] != league
        or not all(g.teams)
        or g.teams[0] == g.teams[1]
        or min(g.ht + g.ft + g.corners) < 0
        or r["FTR"] != "HDA"[outcome(g.ft)]
        or r["HTR"] != "HDA"[outcome(g.ht)]
        or any(g.ht[i] > g.ft[i] for i in (0, 1))
    ):
        return None
    return g


def read(root):
    games = []
    counts = Counter()
    for league in LEAGUES:
        for season in SEASONS:
            with (root / f"{season}_{league}.csv").open(
                encoding="utf-8-sig", newline=""
            ) as f:
                for r in csv.DictReader(f):
                    counts["input"] += 1
                    g = parse(r, season, league, keep_target=True)
                    if g is not None:
                        counts["invalid_shots"] += int(g.shots is None)
                        if (
                            not 2000 + int(season[:2])
                            <= g.day.year
                            <= 2000 + int(season[2:])
                        ):
                            raise ValueError("season")
                        counts["clean"] += 1
                        games.append(g)
    return games, counts


def mean(values):
    return math.fsum(values) / len(values)


def team_features(history, rating, side):
    same = [(g, j) for g, j, _ in history if j == side]
    if len(history) < 5 or len(same) < 2:
        return None
    leads, trails = [], []
    for g, j, _ in history:
        gap = g.ht[j] - g.ht[1 - j]
        if gap:
            (leads if gap > 0 else trails).append(g.ft[j] - g.ft[1 - j] - gap)
    if not leads or not trails:
        return None

    def both(items, field):
        return tuple(mean([getattr(g, field)[j ^ k] for g, j in items]) for k in (0, 1))

    all_games = [(g, j) for g, j, _ in history]
    strength = (
        (rating, mean([v for _, _, v in history]))
        + both(all_games, "ft")
        + both(same, "ft")
    )
    corners = both(all_games, "corners") + both(same, "corners")
    usable = [(g, j) for g, j in all_games if g.shots is not None and g.on is not None]
    if len(usable) < 5:
        return None
    pressure = both(usable, "shots") + both(usable, "on")
    return strength, corners, pressure, (mean(leads), mean(trails))


def build(games):
    history = defaultdict(list)
    ratings = defaultdict(float)
    rows = []
    for day, group in groupby(sorted(games, key=lambda g: g.day), key=lambda g: g.day):
        pending = []
        seen = set()
        for g in group:
            keys = [(g.season, g.league, t) for t in g.teams]
            if seen.intersection(keys):
                raise ValueError("team plays twice in the same league on the same day")
            seen.update(keys)
            h, a = (ratings[k] for k in keys)
            # Opponent-adjusted points. K fixed; no fitted price or residual data.
            update = 20 * ((1 - outcome(g.ft) / 2) - 1 / (1 + 10 ** ((a - h) / 400)))
            parts = [
                team_features(history[k], ratings[k], j) for j, k in enumerate(keys)
            ]
            if all(parts):
                features = tuple(x + y for x, y in zip(*parts))
                rows.append(
                    Observation(
                        g.season, g.league, day, features, cell(g.ft, g.corners)
                    )
                )
            for j, k in enumerate(keys):
                pending.append((k, (g, j, (a, h)[j]), (-1) ** j * update))
        for k, item, delta in pending:
            history[k].append(item)
            ratings[k] += delta
    return rows


def _estimate(x, labels):
    if not np.array_equal(np.unique(labels), np.arange(27)):
        raise ValueError("incomplete joint training support")
    mu, sd = x.mean(axis=0), x.std(axis=0)
    if not np.isfinite(sd).all() or min(sd) <= 0:
        raise ValueError("missing or constant input")

    def design(z):
        return np.column_stack([np.ones(len(z)), (z - mu) / sd])

    train = design(x)
    y = np.eye(27)[labels]

    def objective(w):
        b = w.reshape(-1, 27)
        lp = log_softmax(train @ b, axis=1)
        gradient = train.T @ (np.exp(lp) - y)
        gradient[1:] += 10 * b[1:]
        loss = -(y * lp).sum() + 5 * (b[1:] ** 2).sum()
        return loss, gradient.ravel()

    result = minimize(
        objective,
        np.zeros(train.shape[1] * 27),
        jac=True,
        method="L-BFGS-B",
        options={"ftol": 1e-11, "maxiter": 800},
    )
    if not result.success:
        raise ValueError(result.message)
    return mu, sd, result.x.reshape(-1, 27)


def fit(x, labels, new):
    if not np.isfinite(new).all():
        raise ValueError("missing input")
    mu, sd, weights = _estimate(x, labels)
    matrix = np.column_stack([np.ones(len(new)), (new - mu) / sd])
    return np.exp(log_softmax(matrix @ weights, axis=1))


def _features(g, dimension):
    return sum(g.features[:dimension], ()) + tuple(
        int(g.league == lg) for lg in LEAGUES[1:]
    )


def frozen(root):
    """Only fit the joint strength + historical corners shadow, never holdout results."""
    games, _ = read(root)
    train = build([g for g in games if g.season in SEASONS[:5]])
    if len(train) != 20453 or max(g.day for g in train) >= date(2024, 7, 1):
        raise ValueError("unexpected training window")
    mean_, sd, weights = _estimate(
        np.array([_features(g, 2) for g in train]), np.array([g.label for g in train])
    )
    return {
        "version": "corner-joint-strength-counts-v1",
        "training": len(train),
        "divisions": LEAGUES,
        "mean": mean_.tolist(),
        "sd": sd.tolist(),
        "weights": weights.tolist(),
    }


def marginals(p):
    tensor = p.reshape(-1, 3, 3, 3)
    tables = []
    for axis in (2, 1):
        joint = tensor.sum(axis=axis)
        tables.append(
            np.column_stack(
                [
                    joint[:, side, :cap].sum(axis=1)
                    if not over
                    else joint[:, side, cap:].sum(axis=1)
                    for side in (0, 2)
                    for cap in (1, 2)
                    for over in (False, True)
                ]
            )
        )
    return tables


def intervals(diff, weeks):
    _, index = np.unique(weeks, return_inverse=True)
    n = np.bincount(index)
    if len(n) < 2:
        raise ValueError("insufficient blocks")
    total = np.bincount(index, weights=diff)
    weights = np.random.default_rng(291226).multinomial(
        len(n), np.full(len(n), 1 / len(n)), 4000
    )
    return np.quantile((weights @ total) / (weights @ n), [0.025, 0.975]).tolist()


def results(truth, models, weeks):
    out = {}
    for i, family in enumerate(("goals", "corners")):
        y = truth[i]
        losses = {}
        best_hits = {}
        info = {}
        for name, prediction in models.items():
            p = prediction[i]
            brier = ((y - p) ** 2).mean(axis=1)
            logloss = -(y * np.log(p) + (1 - y) * np.log1p(-p)).mean(axis=1)
            losses[name] = brier
            top = np.argmax(p, axis=1)
            hit = y[np.arange(len(y)), top]
            best_hits[name] = hit
            info[name] = dict(
                brier=float(brier.mean()),
                logloss=float(logloss.mean()),
                top=int(hit.sum()),
                top_p=float(p.max(axis=1).mean()),
                top_ci=intervals(hit, weeks),
            )
        for name in ("strength", "with_corners"):
            diff = losses[name] - losses["extended"]
            top_diff = best_hits["extended"] - best_hits[name]
            info[name].update(
                gain=float(diff.mean()),
                ci=intervals(diff, weeks),
                top_gain_ci=intervals(top_diff, weeks),
                gained=int((top_diff > 0).sum()),
                lost=int((top_diff < 0).sum()),
            )
        out[family] = info
    return out


def run(root):
    games, counts = read(root)
    rows = build(games)
    if not rows or max(g.day for g in games if g.season < "2425") >= min(
        g.day for g in games if g.season >= "2425"
    ):
        raise ValueError("overlap")
    seasons = np.array([g.season for g in rows])
    train = seasons < "2425"
    labels = np.array([g.label for g in rows])
    models = {}
    for dimension, name in [(1, "strength"), (2, "with_corners"), (4, "extended")]:
        x = np.array([_features(g, dimension) for g in rows])
        models[name] = fit(x[train], labels[train], x[~train])
    hold = [r for r in rows if r.season >= "2425"]
    weeks = np.array([r.day.toordinal() // 7 for r in hold])
    truth = np.eye(27)[labels[~train]]
    report = {
        "coverage": counts,
        "samples": Counter(seasons.tolist()),
        "league_counts": Counter(r.league for r in hold),
    }
    for period in ("2425", "2526", "both"):
        select = np.array([r.season == period or period == "both" for r in hold])
        report[period] = results(
            marginals(truth[select]),
            {n: marginals(p[select]) for n, p in models.items()},
            weeks[select],
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--frozen", action="store_true", help="Emit shadow parameters to stdout"
    )
    args = parser.parse_args()
    print(
        json.dumps(frozen(args.archive) if args.frozen else run(args.archive), indent=2)
    )
