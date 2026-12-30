"""Research-only finals on previously retrieved API-Basketball /games UTC pages.

Schema and NBA IDs: https://api-sports.io/documentation/basketball/v1
Exact competition/country pairs: https://api-sports.io/sports/basketball
No catalogue lookup. Euroleague IDs must bind uniquely within the run.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone


_COMPETITIONS = {("NBA", "USA"), ("Euroleague", "Europe")}
_QUARTERS = ("quarter_1", "quarter_2", "quarter_3", "quarter_4")


def _id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("native ID required")
    return value


def _name(value):
    if type(value) is not str or not value or value != value.strip():
        raise ValueError("native name required")
    return value


def _points(pair):
    if any(type(n) is not int or not 0 <= n <= 999 for n in pair):
        raise ValueError("score missing or invalid")
    return pair


def _entry(game, day, observed, status):
    start = datetime.fromisoformat(game["date"])
    if start.tzinfo is None:
        return None
    start = start.astimezone(timezone.utc)
    if (start.date().isoformat() != day or start >= observed
            or ("timestamp" in game and _id(game["timestamp"]) != start.timestamp())):
        return None
    home, away = game["teams"]["home"], game["teams"]["away"]
    h_id, a_id = _id(home["id"]), _id(away["id"])
    h_name, a_name = _name(home["name"]), _name(away["name"])
    if h_id == a_id or h_name.casefold() == a_name.casefold():
        return None

    h, a = game["scores"]["home"], game["scores"]["away"]
    if any(key.startswith("quarter_") and key not in _QUARTERS for side in (h, a) for key in side):
        return None
    quarters = [_points((h[key], a[key])) for key in _QUARTERS]
    total = _points((h["total"], a["total"]))
    regulation = tuple(map(sum, zip(*quarters)))
    if total[0] == total[1] or min(total) == 0:
        return None
    extra = h["over_time"], a["over_time"]
    if status == "FT":
        if regulation != total or (extra != (None, None) and _points(extra) != (0, 0)):
            return None
        extra = None
    else:
        if regulation[0] != regulation[1] or tuple(map(sum, zip(regulation, _points(extra)))) != total:
            return None
    return dict(provider="API-Basketball", event_id=str(game["id"]), league=game["league"]["name"],
                home_team_id=str(h_id), away_team_id=str(a_id), home_team=h_name, away_team=a_name,
                start_time=start.isoformat(), home_score=total[0], away_score=total[1],
                quarters=quarters, overtime_total=extra)


def capture(path, pages):
    """Reject ambiguous games across all pages, then write by actual receipt time."""
    report = dict(pages=len(pages), finals=0, eligible=0, archived=0, errors=0)
    events, fixtures = Counter(), Counter()
    bindings, names = defaultdict(set), defaultdict(set)
    batches = []
    for day, observed, games in pages:
        batch = []
        batches.append((observed, batch))
        for game in games:
            try:
                event = _id(game["id"])
                events[event] += 1
                league, country = game["league"], game["country"]
                key = _name(league["name"]), _name(country["name"])
                league_id, country_id = _id(league["id"]), _id(country["id"])
                names[league_id].add(key)
                if key not in _COMPETITIONS:
                    continue
                bindings[key].add((league_id, country_id))
                status = game["status"]["short"]
                if status not in ("FT", "AOT"):
                    continue
                report["finals"] += 1
                if (league["type"] != "League" or (key[0] == "NBA" and (league_id, country_id) != (12, 5))
                        or (key[0] == "Euroleague" and (league_id == 12 or country_id == 5))):
                    continue
                entry = _entry(game, day, observed, status)
                if entry is None:
                    continue
                fixture = key, entry["start_time"], frozenset((entry["home_team_id"], entry["away_team_id"]))
                fixtures[fixture] += 1
                batch.append((event, fixture, key, league_id, entry))
            except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                continue

    for observed, batch in batches:
        entries = [entry for event, fixture, key, league_id, entry in batch
                   if events[event] == fixtures[fixture] == len(bindings[key]) == len(names[league_id]) == 1]
        if not entries:
            continue
        report["eligible"] += len(entries)
        try:
            from scanners.basketball_periods import archive_external
            report["archived"] += archive_external(path, observed, entries)
        except Exception:
            report["errors"] += 1
    return report
