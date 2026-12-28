"""One offline, price-blind volleyball challenger. Fit 2022, test 2023 and 2024."""
import argparse
from collections import Counter
from dataclasses import asdict, dataclass, replace
from itertools import groupby
import json
from math import isclose, log
from pathlib import Path

import numpy as np

from scripts.volleyball_lead_replay import archived_leagues
from volleyball_history import _won
from volleyball_model import Game, calibrate_sets, forecast, lead_markets, scorelines, set_markets


_COUNTS = {2022: 796, 2023: 996, 2024: 1011}
_DRAWS, _SEED = 20_000, 232


def walk(folder, features):
    for _, games in archived_leagues(folder):
        prior = []
        for _, group in groupby(games, key=lambda g: g.day):
            today = list(group)
            for game in today:
                target = replace(game, periods=())
                base = forecast(target, prior)
                if base is not None:
                    yield game, base, features(target, prior, base)
            prior.extend(today)


def _key(m):
    return m.kind, m.side, m.line


def _lead(fit):
    leads = lead_markets(fit, fit.markets)
    if not leads:
        raise ValueError("No lead on paired fixture")
    return _key(leads[0])


@dataclass(frozen=True)
class Pair:
    game: Game
    old: dict
    new: dict
    fixed: tuple
    chosen: tuple

    @property
    def changed(self):
        return self.fixed != self.chosen


def compare(game, old, new):
    """Fix the old card for paired accuracy. Only hit counts use each own lead."""
    h, a = game.home_sets, game.away_sets
    fixed, chosen = _lead(old), _lead(new)

    def metrics(fit, lead):
        s = fit.scorelines
        p = {_key(m): m.probability for m in fit.markets}
        if (set(s) != set(scorelines(.5)) or (h, a) not in s
                or not all(0 < v < 1 for v in s.values())
                or not isclose(sum(s.values()), 1., rel_tol=0, abs_tol=1e-12)
                or set(p) != {_key(m) for m in set_markets(.5)} or len(fit.markets) != len(p)
                or not all(0 <= v <= 1 for v in p.values())):
            raise ValueError("Invalid volleyball prediction or result")
        home = p["winner", "home", None]
        if (not isclose(home, sum(v for (i, _), v in s.items() if i == 3))
                or not isclose(1-home, p["winner", "away", None], abs_tol=1e-12)):
            raise ValueError("Inconsistent winner distribution")
        fifth = s[3, 2] + s[2, 3]
        return dict(
            winner_brier=(home - (h == 3))**2,
            winner_logloss=-log(home if h == 3 else 1-home),
            score_brier=sum((v - (key == (h, a)))**2 for key, v in s.items()),
            score_logloss=-log(s[h, a]),
            fixed_lead_brier=(p[fixed] - _won(game, *fixed))**2,
            lead_hit=int(_won(game, *lead)),
            favourite_p=max(home, 1-home),
            favourite_hit=int((home >= .5) == (h == 3)),
            fifth_p=fifth,
            fifth_brier=(fifth - (h + a == 5))**2,
            decider_brier=(s[3, 2]/fifth - (h == 3))**2 if h+a == 5 else None,
        )

    return Pair(game, metrics(old, fixed), metrics(new, chosen), fixed, chosen)


def _paired(rows, keys):
    """Resample whole Zurich days, preserving both predictions and game weights."""
    days = {day: i for i, day in enumerate(sorted({r.game.day for r in rows}))}
    daily = np.zeros((len(days), len(keys) + 1))
    old, new = np.array([[[m[k] for k in keys] for m in (r.old, r.new)] for r in rows]).transpose(1, 0, 2)
    daily[:, 0] = np.bincount([days[r.game.day] for r in rows])
    np.add.at(daily[:, 1:], [days[r.game.day] for r in rows], new-old)
    rng = np.random.default_rng(_SEED)
    draws = []
    for _ in range(_DRAWS // 500):
        weights = rng.multinomial(len(days), np.full(len(days), 1/len(days)), size=500)
        sample = weights @ daily
        draws.append(sample[:, 1:] / sample[:, :1])
    limits = np.quantile(np.vstack(draws), [.025, .975], axis=0)
    return {key: dict(old=float(x), new=float(y), delta=float(d), ci95=ci.tolist())
            for key, x, y, d, ci in zip(keys, old.mean(0), new.mean(0), (new-old).mean(0), limits.T)}


def summarize(rows):
    if not rows:
        return {"n": 0}
    deciders = [r for r in rows if len(r.game.periods) == 5]
    report = dict(n=len(rows), days=len({r.game.day for r in rows}), five_sets=len(deciders),
                  lead_changes=sum(r.changed for r in rows),
                  hits=[sum(getattr(r, model)["lead_hit"] for r in rows) for model in ("old", "new")])
    # Descriptive only: do not turn a more permissive line into evidence
    # of better accuracy for the existing market or use it for training.
    swaps = dict(saved=0, lost=0, same_outcome=0)
    transitions = {}
    for row in rows:
        if not row.changed:
            continue
        diff = row.new["lead_hit"] - row.old["lead_hit"]
        swaps[{-1: "lost", 0: "same_outcome", 1: "saved"}[diff]] += 1
        change = " -> ".join(k if line is None else f"{k} {line}" for k, _, line in (row.fixed, row.chosen))
        tally = transitions.setdefault(change, dict(n=0, net=0))
        tally["n"] += 1
        tally["net"] += diff
    report.update(swaps=swaps, transitions=transitions)
    report.update(_paired(rows, [k for k in rows[0].old if k != "decider_brier"]))
    if deciders:
        report.update(_paired(deciders, ["decider_brier"]))
    return report


def passes(first, second, pooled):
    return pooled["winner_brier"]["ci95"][1] < 0 and all(
        season["winner_brier"]["delta"] < 0 and season["winner_logloss"]["delta"] < 0
        and all(season[key]["delta"] <= 0 for key in ("score_brier", "score_logloss", "fixed_lead_brier"))
        and season["lead_hit"]["delta"] >= 0 for season in (first, second)
    )


def replay(folder, model, *, hybrid=False):
    data = list(walk(folder, model.features))
    counts = Counter(g.season for g, _, _ in data)
    if counts != _COUNTS:
        raise ValueError(f"Unexpected paired archive size: {counts}")
    training = [(x, g) for g, _, x in data if g.season == 2022]
    test = [(g, base, x) for g, base, x in data if g.season in (2023, 2024)]
    if max(g.day for _, g in training) >= min(g.day for g, _, _ in test):
        raise ValueError("Training must precede test")
    params = model.train(training)
    candidate = _report(test, model.predict, params, len(training))
    if not hybrid:
        return candidate
    result = _report(test, model.predict_hybrid, params, len(training))
    result["candidate"] = candidate
    return result


def _report(test, predict, params, training_n):
    pairs = [compare(g, calibrate_sets(base), predict(base, x, params)) for g, base, x in test]
    seasons = {year: summarize([r for r in pairs if r.game.season == year]) for year in (2023, 2024)}
    pooled = summarize(pairs)
    return dict(params=asdict(params), training_n=training_n, seasons=seasons, all=pooled,
                bootstrap=dict(unit="Zurich day", seed=_SEED, draws=_DRAWS, delta="new minus old"),
                favourite_75_80=summarize([r for r in pairs if .75 <= r.old["favourite_p"] < .80]),
                bundesliga=summarize([r for r in pairs if r.game.league_id == 66]),
                release=passes(seasons[2023], seasons[2024], pooled))


if __name__ == "__main__":
    import volleyball_quality

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Existing local archive of games-{league}-{season}.json")
    parser.add_argument("--hybrid", action="store_true", help="Use production decider, also report first candidate")
    args = parser.parse_args()
    print(json.dumps(replay(args.folder, volleyball_quality, hybrid=args.hybrid), indent=2, allow_nan=False))
