"""Offline only: replay the two lead rules on the same archived best-of-five matches."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
import json
from pathlib import Path

from volleyball_history import _won
from volleyball_model import LEAGUE_IDS, forecast, lead_markets, parse_game, unambiguous_games


def replay(folder):
    samples = defaultdict(list)
    exclusions = Counter()
    for league in sorted(LEAGUE_IDS):
        games = []
        for year in (2022, 2023, 2024):
            for row in json.loads((folder / f"games-{league}-{year}.json").read_bytes()):
                g = parse_game(row)
                if g is not None and g.status == "FT" and (g.league_id, g.season) == (league, year):
                    games.append(g)
        clean = unambiguous_games(games)
        if len(clean) != len(games):
            raise ValueError(f"ambiguous fixtures in {league}")
        prior = []
        for g in sorted(clean, key=lambda game: (game.kickoff, game.game_id)):
            if g.season != 2022:
                fit = forecast(replace(g, periods=()), prior)
                if fit is None:
                    exclusions[g.season] += 1
                else:
                    old = max(fit.markets, key=lambda m: m.probability)
                    new = lead_markets(fit, fit.markets)[0]
                    for key, m in (("old", old), ("new", new), (f"league {league}", new),
                                   (f"{new.kind} {new.line}", new)):
                        won = _won(g, m.kind, m.side, m.line)
                        samples[g.season, key].append((won, m.probability))
            prior.append(g)
    return samples, exclusions


def describe(rows):
    n = len(rows)
    hits = sum(won for won, _ in rows)
    p = hits / n
    z = 1.96
    d = 1 + z*z/n
    mid = (p + z*z/(2*n))/d
    radius = z*(p*(1-p)/n + z*z/(4*n*n))**.5/d
    mean = sum(prob for _, prob in rows)/n
    return f"{hits}/{n} {p:.1%} [{mid-radius:.1%}, {mid+radius:.1%}] model {mean:.1%}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="existing local archive of games-{league}-{season}.json")
    samples, excluded = replay(parser.parse_args().folder)
    print("No forecast:", dict(excluded))
    for key in sorted(samples):
        print(*key, describe(samples[key]))
    for rule in ("old", "new"):
        print(rule, describe(samples[2023, rule] + samples[2024, rule]))
