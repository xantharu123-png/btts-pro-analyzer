"""Offline, chronological calibration of best-of-five scores. No network or prices."""
import argparse
from collections import Counter
from dataclasses import replace
from math import isclose, isfinite, log
from pathlib import Path

import numpy as np
from scipy.optimize import brentq
from scipy.special import expit, logit

from scripts.volleyball_lead_replay import archived_leagues
from volleyball_history import _won
from volleyball_model import calibrate_sets, forecast, lead_markets, profile_order, scorelines


def fit_factor(data):
    """Conditional likelihood of 3:0 given winner and either 3 or 5 sets."""
    ratios = []
    sweeps = 0
    for season, p, h, a in data:
        if season != 2022 or h + a not in (3, 5):
            continue
        ratios.append(6 * (1 - p if h > a else p)**2)
        sweeps += h + a == 3
    if not 0 < sweeps < len(ratios):
        raise ValueError("Need both sweeps and five-set wins in 2022/23")
    return brentq(lambda k: sum(k / (k + r) for r in ratios) - sweeps, 0., 6 * len(ratios))


def walk(folder):
    for _, games in archived_leagues(folder):
        prior = []
        for game in games:
            fit = forecast(replace(game, periods=()), prior)
            if fit is not None:
                yield game, fit
            prior.append(game)


def fit_paths(training):
    """Offset logistic estimates, oriented to the team in front before each set."""
    rows = {1: [], 2: []}
    for game, fit in training:
        if game.season != 2022:
            raise ValueError("unexpected training season")
        gap = 0
        for h, a in game.periods:
            if gap:
                sign = 1 if gap > 0 else -1
                rows[abs(gap)].append((sign * logit(fit.home_set_probability), (h > a) == (gap > 0)))
            gap += 1 if h > a else -1
    offsets = []
    for entries in rows.values():
        x, y = np.transpose(entries)
        if not 0 < sum(y) < len(entries):
            raise ValueError("Insufficient observations")
        offsets.append(brentq(lambda b: (expit(x + b) - y).sum(), -30, 30))
    return tuple(offsets)


def path_scores(p, offsets):
    final = Counter()
    pending = {(0, 0): 1.}
    for _ in range(5):
        following = Counter()
        for (h, a), mass in pending.items():
            gap = h - a
            shift = offsets[abs(gap)-1] * (1 if gap > 0 else -1) if gap else 0.
            q = float(expit(logit(p) + shift))
            for pair, weight in (((h+1, a), q), ((h, a+1), 1-q)):
                bucket = final if 3 in pair else following
                bucket[pair] += mass * weight
        pending = following
    return dict(final)


def sweep_scores(p, sweep_factor):
    scores = scorelines(p)
    if type(sweep_factor) not in (int, float) or not isfinite(sweep_factor) or sweep_factor <= 0:
        raise ValueError("Invalid sweep factor")
    for short, long, loss in (((3, 0), (3, 2), 1-p), ((0, 3), (2, 3), p)):
        mass = scores[short] + scores[long]
        ratio = 6 * loss**2
        scores[short] = mass * (sweep_factor / (sweep_factor + ratio))
        scores[long] = mass * (ratio / (sweep_factor + ratio))
    return scores


def path_markets(markets, scores, *, hold_winner=False):
    result = []
    for m in markets:
        if m.kind == "first_set" or (hold_winner and m.kind == "winner"):
            result.append(m)
            continue
        if m.kind == "total_sets":
            prob = sum(v for (a, b), v in scores.items() if (a+b > m.line) == (m.side == "over"))
        else:
            prob = sum(v for (a, b), v in scores.items()
                       if (a-b if m.side == "home" else b-a) + (m.line or 0) > 0)
        result.append(replace(m, probability=prob))
    return tuple(result)


def fixed_losses(game, fit, scores, lead):
    """One six-way score per fixture, then each distinct binary event once."""
    if (set(scores) != set(scorelines(.5)) or not isclose(sum(scores.values()), 1., abs_tol=1e-12, rel_tol=0)
            or not all(0 < v < 1 for v in scores.values())):
        raise ValueError("Invalid score distribution")
    actual = game.home_sets, game.away_sets
    if actual not in scores:
        raise ValueError("Missing final score")
    losses = {"score": sum((prob - (pair == actual))**2 for pair, prob in scores.items()),
              "nll": -log(scores[actual])}
    # Both signs of the opponent's handicap are complements of these lines.
    fav = "home" if fit.home_set_probability >= .5 else "away"
    markets = {(m.kind, m.side, m.line): m.probability for m in path_markets(fit.markets, scores)}
    keys = {"main": (lead.kind, lead.side, lead.line), "winner": ("winner", fav, None),
            "first": ("first_set", fav, None)}
    for line in (-2.5, -1.5, 1.5, 2.5):
        keys[f"fav{line:+}"] = ("set_handicap", fav, line)
    for line in (3.5, 4.5):
        keys[f"over{line}"] = ("total_sets", "over", line)
    for name, key in keys.items():
        losses[name] = (markets[key] - _won(game, *key))**2
    return losses


def evaluate(game, fit, factor):
    p = fit.home_set_probability
    h, a = game.home_sets, game.away_sets
    side = (3, 0) if p >= .5 else (0, 3)
    if isinstance(factor, tuple):
        scores = path_scores(p, factor)
        markets = path_markets(fit.markets, scores)
    elif factor == 1:
        scores, markets = fit.scorelines, fit.markets
    else:
        scores = sweep_scores(p, factor)
        markets = path_markets(fit.markets, scores, hold_winner=True)
    # Deliberately replay the rejected coupled change, not today's fixed profile.
    card = profile_order(markets)[0]
    actual = (h, a) == side
    win = next(m.probability for m in markets if m.kind == "winner" and m.side == "home")
    frozen = lead_markets(fit, fit.markets)[0]
    fixed = next(m for m in markets if (m.kind, m.side, m.line) == (frozen.kind, frozen.side, frozen.line))
    fixed_hit = _won(game, fixed.kind, fixed.side, fixed.line)
    return np.array([scores[side], actual, (scores[side] - actual)**2,
                     -log(scores[h, a]), _won(game, card.kind, card.side, card.line),
                     card.probability, scores[3, 0] + scores[0, 3], h+a == 3,
                     (win - (h > a))**2, (fixed.probability-fixed_hit)**2]), card


def compare(rows, factor):
    # Resample complete Zurich match days, preserving both paired forecasts.
    days = {}
    totals = np.zeros((2, 10))
    changed = Counter()
    phase = np.zeros(6)
    for g, f in rows:
        base, old = evaluate(g, f, 1.)
        candidate, new = evaluate(g, f, factor)
        totals += (base, candidate)
        days.setdefault(g.day, np.zeros(6))[:] += (1, *(candidate-base)[[2, 3, 4, 8, 9]])
        if (old.kind, old.side, old.line) != (new.kind, new.side, new.line):
            changed[old.line, new.line, bool(base[4]), bool(candidate[4])] += 1
        home = f.home_set_probability >= .5
        p = f.home_set_probability if home else 1 - f.home_set_probability
        first, second, third = [(h > a) == home for h, a in g.periods[:3]]
        phase += (first, p, first and second, p*p, first and second and third, p*first*second)
    n = len(rows)
    print("n", n, "days", len(days), "phase (first, 2-0, 3-0 given 2-0):", phase.round(2))
    for label, line in zip(("base", "candidate"), totals):
        print(label, "fav sweeps expected/actual", line[:2].round(2),
              "Brier/NLL", (line[2:4]/n).round(6), "lead hits/expected", line[4:6].round(2),
              "all sweeps expected/actual", line[6:8].round(2),
              "winner and fixed market Brier", (line[8:]/n).round(6))
    vals = np.stack(list(days.values()))
    rng = np.random.default_rng(232)
    draws = rng.multinomial(len(vals), np.full(len(vals), 1/len(vals)), size=5000) @ vals
    print("paired delta 95% interval Brier, NLL, lead hits, winner, fixed market:",
          np.quantile(draws[:, 1:] / draws[:, :1], [.025, .975], axis=0).round(6))
    print("changed:", dict(changed))


def compare_fixed(rows, factor, offsets):
    """Hold side, market and line fixed. Resample whole days, not lines or individual sets."""
    flat = []
    hits = changed = 0
    below_floor = Counter()
    for g, f in rows:
        lead = lead_markets(f, f.markets)[0]
        p = f.home_set_probability
        a, b = sweep_scores(p, factor), path_scores(p, offsets)
        losses = [fixed_losses(g, f, scores, lead) for scores in (f.scorelines, a, b)]
        flat.append([list(row.values()) for row in losses])
        key = lead.kind, lead.side, lead.line
        hits += _won(g, *key)
        for label, scores in (("A", a), ("B", b)):
            markets = path_markets(f.markets, scores, hold_winner=label == "A")
            prob = next(m.probability for m in markets if (m.kind, m.side, m.line) == key)
            if prob <= .5 or (lead.kind != "total_sets" and prob < .60):
                below_floor[label, g.season, lead.kind] += 1
        # Verify the real release implementation against the independent replay.
        production = calibrate_sets(f)
        selected = lead_markets(production, production.markets)[0]
        if (selected.kind, selected.side, selected.line) != key:
            raise ValueError(f"Lead changed for {g.game_id}")
        changed += selected.probability != lead.probability
        actual = {(m.kind, m.side, m.line): m.probability for m in production.markets}
        for m in path_markets(f.markets, a, hold_winner=True):
            if not isclose(m.probability, actual[m.kind, m.side, m.line], abs_tol=1e-12, rel_tol=0):
                raise ValueError(f"Candidate A differs from production for {g.game_id}")
    print("Threshold breaches:", dict(below_floor))
    print("Production: fixed leads", len(rows), "hits", hits, "changed probabilities", changed)
    values = np.array(flat)
    fields = list(losses[0])
    for year in (2023, 2024):
        subset = values[[g.season == year for g, _ in rows]]
        print("season", year, len(subset), "base/A/B", fields, subset.mean(axis=0).round(7))
    days, idx = np.unique([g.day for g, _ in rows], return_inverse=True)
    sums = np.zeros((len(days), 1 + 2 * len(fields)))
    np.add.at(sums[:, 0], idx, 1)
    np.add.at(sums[:, 1:], idx, (values[:, 1:] - values[:, :1]).reshape(len(rows), -1))
    draws = np.random.default_rng(232).multinomial(len(days), np.full(len(days), 1/len(days)), 20000) @ sums
    ci = np.quantile(draws[:, 1:] / draws[:, :1], [.0125, .9875], axis=0).reshape(2, 2, -1)
    print("n", len(rows), "days", len(days), "base/A/B, paired delta intervals A and B (97.5%)")
    for i, name in enumerate(fields):
        print(name, values[:, :, i].mean(axis=0).round(7), *ci[:, :, i].T.round(7))
    for league in sorted({g.league_id for g, _ in rows}):
        subset = values[[g.league_id == league for g, _ in rows]]
        print("league", league, len(subset), "score Brier base/A/B", subset[:, :, 0].mean(axis=0).round(6))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fixed", action="store_true", help="Evaluate without reselecting markets")
    args = parser.parse_args()
    matches = list(walk(args.folder))
    training = [(g, f) for g, f in matches if g.season == 2022]
    future = [(g, f) for g, f in matches if g.season > 2022]
    if max(g.day for g, _ in training) >= min(g.day for g, _ in future):
        raise ValueError("Overlapping periods")
    k = fit_factor((g.season, f.home_set_probability, g.home_sets, g.away_sets) for g, f in training)
    print("training", len(training), Counter(len(g.periods) for g, _ in training), "k", k)
    offsets = fit_paths(training)
    if args.fixed:
        compare_fixed(future, k, offsets)
        raise SystemExit(0)
    for variant in (k, offsets):
        print("variant", variant)
        for year in (2023, 2024):
            print("season", year)
            compare([(g, f) for g, f in future if g.season == year], variant)
        print("Pooled")
        compare(future, variant)
