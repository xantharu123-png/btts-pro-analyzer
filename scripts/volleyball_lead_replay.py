"""Offline only: replay the two lead rules on the same archived best-of-five matches."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

from volleyball_history import _won
from volleyball_model import LEAGUE_IDS, forecast, lead_markets, parse_game, unambiguous_games


def plus_pair(markets):
    """Freeze #231 on full, unpriced forecasts, independent of the current order."""
    winner = max((m for m in markets if m.kind == "winner"), key=lambda m: m.probability)
    if winner.probability < .60:
        return None
    # A majority on underdog +1.5 excludes both negative lines by construction.
    dog = next(m for m in markets if m.kind == "set_handicap" and m.line == 1.5 and m.side != winner.side)
    return (dog, winner) if dog.probability > .50 else None


def archived_leagues(folder):
    """Read existing local fixtures only, in kickoff order for each league."""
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
        yield league, sorted(clean, key=lambda game: (game.kickoff, game.game_id))


def replay(folder, *, pairs=None):
    samples = defaultdict(list)
    exclusions = Counter()
    for league, games in archived_leagues(folder):
        prior = []
        for g in games:
            if g.season != 2022:
                fit = forecast(replace(g, periods=()), prior)
                if fit is None:
                    exclusions[g.season] += 1
                else:
                    old = max(fit.markets, key=lambda m: m.probability)
                    new = lead_markets(fit, fit.markets)[0]
                    if pairs is not None and (pair := plus_pair(fit.markets)):
                        dog, winner = pair
                        margin = (g.home_sets, g.away_sets) if winner.side == "home" else (g.away_sets, g.home_sets)
                        pairs.append((g, dog, winner, margin, new))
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


def compare(pairs):
    # Recorded on 5952d4a before reordering. No results in this identifier.
    ids = sorted((g.game_id, winner.side) for g, _, winner, _, _ in pairs)
    digest = sha256("\n".join(f"{i}:{s}" for i, s in ids).encode()).hexdigest()
    if digest != "d85bfc6148f70976c3e3db5d271778e2d19cd6c324fba7243e01b1e21a8ee24e":
        raise ValueError("not the original 424 matches and favourite sides")
    groups = defaultdict(list)
    for g, dog, winner, score, lead in pairs:
        for key in ("all", g.season, f"league {g.league_id}"):
            groups[key].append((score, dog.probability, winner.probability))
    print("Current favourite leads:", sum(m == w for _, _, w, _, m in pairs))
    for key, rows in groups.items():
        print(key, "dog +1.5", describe([(b >= 2, p) for (_, b), p, _ in rows]),
              "winner", describe([(a == 3, p) for (a, _), _, p in rows]))
        print("   Favourite scores:", sorted(Counter(s for s, _, _ in rows).items()))
        if isinstance(key, int):
            print("   Expected clear wins / 3-2 / upsets:",
                  *(round(sum(col), 1) for col in zip(*[(1-d, w+d-1, 1-w) for _, d, w in rows])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="existing local archive of games-{league}-{season}.json")
    parser.add_argument("--paired", action="store_true", help="compare the archived #231 underdog +1.5 subset")
    args = parser.parse_args()
    pairs = [] if args.paired else None
    samples, excluded = replay(args.folder, pairs=pairs)
    if pairs is not None:
        compare(pairs)
    print("No forecast:", dict(excluded))
    for key in sorted(samples):
        print(*key, describe(samples[key]))
    for rule in ("old", "new"):
        print(rule, describe(samples[2023, rule] + samples[2024, rule]))
