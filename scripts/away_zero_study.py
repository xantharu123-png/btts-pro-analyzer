"""Offline paired test; input is already archived domestic_*.json.gz results only."""
from __future__ import annotations

import argparse
import gzip
import json
import math
import socket
import sys
from array import array
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import challenge_engine as ce
from football_away_zero import fit, redistribute, venue_features, zero_chance
from scripts.form_strength_measurement import league_losses, verdict

CUT = date(2026, 1, 1)
CELLS = tuple(sorted(ce.score_matrix(1., 1.)))
TARGET = "AWAY_OVER_0_5"


@dataclass(frozen=True)
class Sample:
    day: date
    identity: int
    p0: float
    features: tuple[float, ...]
    goals: tuple[int, int]
    cells: array | None

    @property
    def y0(self):
        return int(self.goals[1] == 0)

    def matrix(self):
        return dict(zip(CELLS, self.cells, strict=True))


def read_games(root):
    leagues = defaultdict(list)
    seen = set()
    for path in sorted(root.glob("domestic_*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as source:
            for row in json.load(source):
                if row["status"] != "FT":
                    continue
                fid, lid = row["id"], row["league"]
                if fid in seen or row["home"] == row["away"]:
                    raise ValueError("duplicate fixture or club")
                seen.add(fid)
                fixture = {
                    "fixture": {"id": fid, "date": row["date"], "status": {"short": "FT"}},
                    "league": {"id": lid, "season": row["season"]},
                    "teams": {"home": {"id": row["home"]}, "away": {"id": row["away"]}},
                    "goals": {"home": row["hg"], "away": row["ag"]},
                }
                if ce._fixture_datetime(fixture) is None or ce._fixture_score(fixture) is None:
                    raise ValueError("invalid result")
                leagues[lid].append(fixture)
    return leagues


def replay(rows, cutoff=CUT, *, opponents=False, combined=False):
    """Observe the production validation path within this single offline worker."""
    if opponents and combined:
        raise ValueError("choose only one study variant")
    schedules = {}
    if opponents or combined:
        from football_away_opponents import schedule_features
        schedules = schedule_features(rows)
    original = ce.fixture_market_probabilities
    samples = []
    skipped = 0

    def observe(fixture, prior, *args, **kwargs):
        nonlocal skipped
        result = original(fixture, prior, *args, **kwargs)
        if result is None:
            return None
        day = ce._fixture_datetime(fixture).date()
        strength = schedules.get(fixture["fixture"]["id"])
        features = strength if opponents else venue_features(fixture, prior)
        if combined:
            features = features + strength if features is not None and strength is not None else None
        active = result["distribution_capture"]["families"]["goals"]["active"]
        if features is None or active["diagnostics"]["success"] is not True:
            skipped += 1
            return result
        p0 = 1. - result["probabilities"][TARGET][0]
        cells = None
        if day >= cutoff:
            law = {(h, a): p for h, a, p in active["effective_cells"]}
            if len(law) != len(CELLS):
                raise ValueError("unexpected score grid")
            cells = array("d", (law[key] for key in CELLS))
        samples.append(Sample(day, fixture["fixture"]["id"], p0, features,
                              ce._fixture_score(fixture), cells))
        return result

    with patch.object(ce, "fixture_market_probabilities", observe):
        ce._walk_forward_market_records(rows, goal_model=ce.PRODUCTION_GOAL_MODEL)
    return samples, skipped


def paired_summary(pairs):
    """Each day is one cluster, each game gets equal weight within the full sample."""
    if not pairs:
        return {"n": 0, "passed": False}
    losses = defaultdict(list)
    metrics = {"n": len(pairs), "hits": sum(row[-1] for row in pairs)}
    for day, p, q, y in pairs:
        losses[day].append([(p-y)**2, (q-y)**2, -math.log(p if y else 1-p),
                            -math.log(q if y else 1-q), p, q, y])
    daily = np.array([np.sum(rows, axis=0) for rows in losses.values()])
    sizes = np.array([len(rows) for rows in losses.values()])
    n = len(pairs)
    means = daily.sum(axis=0) / n
    metrics.update(days=len(sizes), brier=means[:2].tolist(), logloss=means[2:4].tolist(),
                   expected=means[4:6].tolist(), observed=float(means[6]))
    if len(sizes) < 2:
        return dict(metrics, passed=False)
    # Paired, day-clustered sandwich interval, same ratio estimator as the league test.
    for name, i in (("brier", 0), ("logloss", 2)):
        delta = means[i+1] - means[i]
        centered = daily[:, i+1] - daily[:, i] - delta * sizes
        se = np.linalg.norm(centered) * math.sqrt(len(sizes) / (len(sizes) - 1)) / n
        metrics[name + "_delta_ci"] = [float(delta - 1.96 * se), float(delta + 1.96 * se)]
    metrics["passed"] = bool(metrics["brier_delta_ci"][1] < 0 and metrics["logloss_delta_ci"][1] < 0
                             and abs(means[5]-means[6]) <= abs(means[4]-means[6]))
    return metrics


def evaluate(groups, weights, *, retain_home_favorites=False):
    all_pairs, favorites, league_results, per = [], [], {}, {}
    bands = {arm: defaultdict(lambda: [0, 0., 0]) for arm in ("live", "form")}
    for league, samples in sorted(groups.items()):
        same = []
        old, new = defaultdict(dict), defaultdict(dict)
        for item in samples:
            if item.day < CUT:
                continue
            matrix = item.matrix()
            base = ce._market_probabilities(matrix, ce.GOAL_MARKET_SPECS)
            if retain_home_favorites and base["RESULT_HOME"] > .5:
                q0, adjusted = item.p0, base
            else:
                q0 = zero_chance(item.p0, item.features, weights)
                proposal = redistribute(matrix, q0)
                adjusted = ce._market_probabilities(proposal, ce.GOAL_MARKET_SPECS)
            if abs(base[TARGET] + item.p0 - 1) > 1e-9 or abs(adjusted[TARGET] + q0 - 1) > 1e-9:
                raise ValueError("partition mismatch")
            pair = (item.day, base[TARGET], adjusted[TARGET], 1 - item.y0)
            same.append(pair)
            all_pairs.append(pair)
            if base["RESULT_HOME"] > .5:
                favorites.append(pair)
            for spec in ce.GOAL_MARKET_SPECS:
                y = int(ce.market_outcome(spec, *item.goals))
                old[spec.key][item.identity] = base[spec.key], y
                new[spec.key][item.identity] = adjusted[spec.key], y
        if not same:
            raise ValueError(f"no held-out games in league {league}")
        per[league], buckets = league_losses(old, new)
        league_results[league] = paired_summary(same)
        for arm in bands:
            for band, values in buckets[arm].items():
                for i, v in enumerate(values):
                    bands[arm][band][i] += v
    broad = verdict(per, bands)
    primary = paired_summary(all_pairs)
    return {"guest": primary, "home_favorite": paired_summary(favorites), "all_markets": broad,
            "leagues": league_results, "release": primary["passed"] and broad["status"] == "passed"}


def _offline(*args, **kwargs):
    raise OSError("offline replay only")


def worker(rows, opponents=False, combined=False):
    socket.socket.connect = socket.socket.connect_ex = _offline
    return replay(rows, opponents=opponents, combined=combined)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument("--opponents", action="store_true",
                          help="Use pre-match opposing attack/defence instead of zero frequencies")
    variants.add_argument("--combined", action="store_true",
                          help="Fit both zero frequencies and both opponent features jointly")
    args = parser.parse_args()
    socket.socket.connect = socket.socket.connect_ex = _offline
    leagues = read_games(args.data)
    if len(leagues) != 31 or sum(map(len, leagues.values())) != 18310:
        raise ValueError("unexpected archive coverage")
    groups = {}
    excluded = 0
    print("model", ce.CHALLENGE_PREDICTION_VERSION, flush=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = pool.map(worker, leagues.values(), [args.opponents] * len(leagues),
                           [args.combined] * len(leagues))
        for league, (group, skipped) in zip(leagues, results, strict=True):
            groups[league] = group
            excluded += skipped
            print(f"{len(groups)}/{len(leagues)} league={league} usable={len(group)} skipped={skipped}", flush=True)
    train = [(r.day, r.p0, r.features, r.y0) for group in groups.values() for r in group if r.day < CUT]
    weights = fit(train, CUT, combined=args.combined)
    print("training", len(train), "coefficients", weights, "skipped", excluded, flush=True)
    print(json.dumps(evaluate(groups, weights), allow_nan=False))


if __name__ == "__main__":
    main()
