"""Pregame evidence only. Neither a projection nor an injury list is a final lineup."""
from collections import defaultdict
from datetime import timedelta
import re
from zoneinfo import ZoneInfo

from context_models.contracts import canonical_timestamp, digest
from context_sources.nhl import _FORMATS
from scanners.completed_history import utc_time

EAST = ZoneInfo("America/New_York")
GOALIE = "nhl-fantasy-data"
INJURY = "puckapi"
PLAYERWON = "playerwon"
SCHEMA = "nhl-reported-personnel-v1"
ESPN = "espn-nhl"
NIGHTLY = "puck-nightly"
COUNTS = (ESPN, NIGHTLY)
KINDS = {GOALIE: "confirmed_lineup", INJURY: "availability", PLAYERWON: "availability",
         ESPN: "availability", NIGHTLY: "availability"}


def _id(value):
    return type(value) is int and 0 < value < 10**10


def _keeper(outlook):
    if any(other.get("externally_confirmed") is not False for other in outlook["alternatives"]):
        return None
    player = outlook["starter"]
    if (player and player.get("externally_confirmed") is True
            and type(player.get("start_probability")) in (float, int) and player["start_probability"] == 1
            and _id(player.get("nhl_player_id"))):
        return player["nhl_player_id"]
    return None


def _goalies(feed, row, start):
    if feed.get("schema_version") != "1.0" or feed.get("projection_source") != "nhl_fantasy_data_models":
        return None
    matches = [g for g in feed["games"] if g["nhl_game_id"] == int(row["provider_event_id"])]
    if not matches:
        return None
    # A changed fixture must invalidate a previous confirmation, without
    # copying either of the new players onto the old pairing.
    if len(matches) != 1:
        return [None, None]
    g = matches[0]
    if (not _id(g["nhl_game_id"]) or utc_time(g["start_time"]) != start
            or (g["home_team"], g["away_team"]) != (row["competitor_a"], row["competitor_b"])):
        return [None, None]
    a, b = (_keeper(g["goalies"][s]) for s in ("home", "away"))
    # An explicit empty/withdrawn confirmation is also a revision.
    if a == b and a is not None:
        return [None, None]
    return [a, b]


def _outs(feed, row):
    people = feed["injuries"]
    if (type(people) is not list or not 0 < len(people) <= 1000
            or type(feed["count"]) is not int or feed["count"] != len(people)):
        return None
    seen, teams = set(), defaultdict(list)
    for entry in people:
        p, status, team = entry["player_id"], entry["status"], entry["team"]
        if (not _id(p) or p in seen or not re.fullmatch("[A-Z]{2,3}", team)
                or status not in ("Out", "Suspension", "Injured Reserve", "Day-To-Day")):
            return None
        seen.add(p)
        if status != "Day-To-Day":
            teams[team].append(p)
    return [sorted(teams[row[key]]) for key in ("competitor_a", "competitor_b")]


class PlayerWONError(ValueError):
    """Safe reason token only; never interpolate player data or response text."""


def _availability(feed, row, day, now):
    """PlayerWON CSV: one coherent pregame report per team, no inferred injuries."""
    teams = (row["competitor_a_id"], row["competitor_b_id"])
    game = row["provider_event_id"]
    season = game[:4] + str(int(game[:4])+1)
    out = {team: [] for team in teams}
    seen, projected, captures = set(), set(), {}
    yes, no = {"1", "true", "yes"}, {"0", "false", "no"}
    if not feed:
        raise PlayerWONError("no_rows")
    for person in feed:
        if person["game_id"] != game:
            continue
        if None in person or None in person.values():
            raise PlayerWONError("csv_shape")
        team, player = person["team_id"], person["player_id"]
        status = person["reported_category"].strip().lower()
        stamp = utc_time(person["captured_at"])
        if person["game_date"] != day.isoformat() or person["season"] != season or team not in teams:
            raise PlayerWONError("fixture_identity")
        if person["review_required"].lower() not in no:
            raise PlayerWONError("review_required")
        if person["capture_type"].lower() != "live" or person["eligible_pregame"].lower() not in yes:
            raise PlayerWONError("not_pregame")
        if not stamp or stamp > now or stamp.astimezone(EAST).date() != day:
            raise PlayerWONError("capture_clock")
        if status not in {"projected", "injured", "suspended", "scratched"}:
            raise PlayerWONError("category")
        if (person["player_id_resolved"].lower() not in yes
                or not re.fullmatch("[1-9][0-9]{0,9}", player) or player in seen):
            raise PlayerWONError("player_identity")
        seen.add(player)
        if captures.setdefault(team, stamp) != stamp:
            raise PlayerWONError("conflicting_captures")
        if status == "projected":
            projected.add(team)
        elif status in {"injured", "suspended"}:
            out[team].append(int(player))
    if not seen:
        raise PlayerWONError("game_missing")
    if len(captures) != 2:
        raise PlayerWONError("team_missing")
    if len(projected) != 2:
        raise PlayerWONError("lineup_missing")
    return max(captures.values()), [sorted(out[t]) for t in teams]


# The feed identifies clubs by full name. ESPN athlete ids are NOT NHL ids.
_CLUBS = {
    "ANA": ("24", "Anaheim Ducks"), "BOS": ("6", "Boston Bruins"), "BUF": ("7", "Buffalo Sabres"),
    "CGY": ("20", "Calgary Flames"), "CAR": ("12", "Carolina Hurricanes"), "CHI": ("16", "Chicago Blackhawks"),
    "COL": ("21", "Colorado Avalanche"), "CBJ": ("29", "Columbus Blue Jackets"), "DAL": ("25", "Dallas Stars"),
    "DET": ("17", "Detroit Red Wings"), "EDM": ("22", "Edmonton Oilers"), "FLA": ("13", "Florida Panthers"),
    "LAK": ("26", "Los Angeles Kings"), "MIN": ("30", "Minnesota Wild"), "MTL": ("8", "Montreal Canadiens"),
    "NSH": ("18", "Nashville Predators"), "NJD": ("1", "New Jersey Devils"), "NYI": ("2", "New York Islanders"),
    "NYR": ("3", "New York Rangers"), "OTT": ("9", "Ottawa Senators"), "PHI": ("4", "Philadelphia Flyers"),
    "PIT": ("5", "Pittsburgh Penguins"), "STL": ("19", "St. Louis Blues"), "SJS": ("28", "San Jose Sharks"),
    "SEA": ("55", "Seattle Kraken"), "TBL": ("14", "Tampa Bay Lightning"), "TOR": ("10", "Toronto Maple Leafs"),
    "UTA": ("59", "Utah Mammoth"), "VAN": ("23", "Vancouver Canucks"), "VGK": ("54", "Vegas Golden Knights"),
    "WSH": ("15", "Washington Capitals"), "WPG": ("52", "Winnipeg Jets"),
}


def _wanted_clubs(row):
    wanted = []
    for key in ("competitor_a", "competitor_b"):
        team, name = _CLUBS[row[key]]
        if row[key+"_id"] != team or name in wanted:
            raise PlayerWONError("team_identity")
        wanted.append(name)
    return wanted


def _club_counts(feed, row, day, now, source):
    when = utc_time(feed["issued"])
    if not when or when.astimezone(EAST).date() != day or not when <= now < when + timedelta(hours=3):
        raise PlayerWONError("report_clock")
    wanted = _wanted_clubs(row)
    if source == NIGHTLY:
        counts = [feed["counts"].get(name) for name in wanted]
        if not all(type(n) is int and 0 <= n <= 60 for n in counts):
            raise PlayerWONError("team_missing")
        return when, counts
    clubs = feed["data"]["injuries"]
    if type(clubs) is not list or not 1 <= len(clubs) <= 32:
        raise PlayerWONError("report_shape")
    values = {}
    seen, team_ids = set(), set()
    for club in clubs:
        name = club["displayName"].replace("Montréal", "Montreal")
        if name not in wanted:
            continue
        team_id = str(club["id"])
        if not re.fullmatch("[1-9][0-9]*", team_id) or team_id in team_ids or name in values:
            raise PlayerWONError("team_identity")
        team_ids.add(team_id)
        entries = club["injuries"]
        if type(entries) is not list or not 1 <= len(entries) <= 60:
            raise PlayerWONError("team_missing")
        count = 0
        for item in entries:
            person = str(item["athlete"]["id"])
            if not re.fullmatch("[1-9][0-9]{0,9}", person) or person in seen:
                raise PlayerWONError("player_identity")
            seen.add(person)
            date = utc_time(item["date"])
            if not date or date > now:
                raise PlayerWONError("entry_clock")
            status = item["status"]
            if status in ("Out", "Injured Reserve", "Suspension", "Suspended"):
                count += 1
            elif status not in ("Day-To-Day", "Day-to-Day", "Questionable", "Doubtful", "Probable"):
                raise PlayerWONError("injury_status")
        values[name] = count
    if len(values) != 2:
        raise PlayerWONError("team_missing")
    return when, [values[name] for name in wanted]


def _receipt(row, feed, source, start, now):
    day = start.astimezone(EAST).date()
    if source in COUNTS:
        when, values = _club_counts(feed, row, day, now, source)
    elif source == PLAYERWON:
        when, values = _availability(feed, row, day, now)
    else:
        when = utc_time(feed["generated_at" if source == GOALIE else "captured_at"])
        if (not when or feed["date"] != day.isoformat() or not when <= now < start
                or source == INJURY and when.astimezone(EAST).date() != day
                or source == GOALIE and now-when > timedelta(hours=6)):
            return None
        values = _goalies(feed, row, start) if source == GOALIE else _outs(feed, row)
    if values is None:
        return None
    key = "nhl:ice_hockey:" + row["provider_event_id"]
    stamp = canonical_timestamp(start)
    teams = [row["competitor_a_id"], row["competitor_b_id"]]
    payload = dict(game=key, teams=teams, start=stamp, issued=canonical_timestamp(when), values=values)
    return dict(event_key=key, sport="ice_hockey", competition="nhl",
                format=_FORMATS[int(key[-6:-4])], subject_id=key+":participants:"+digest(teams),
                kind=KINDS[source], source=source, source_schema=SCHEMA, source_revision=digest(payload),
                schedule_revision=digest({"event_key": key, "scheduled_start": stamp}),
                published_at=None, publication_proof=None, valid_from=canonical_timestamp(now),
                valid_until=stamp, complete=False, payload=payload)


def receipts(rows, goalies, injuries, now, *, injury_source=INJURY, rejections=None):
    if injury_source not in (INJURY, PLAYERWON, *COUNTS):
        raise ValueError("unknown availability source")
    records = []
    for row in rows:
        start = utc_time(row["scheduled_start"])
        for source, feed in ((GOALIE, goalies), (injury_source, injuries)):
            if feed is None or not start or start <= now:
                continue
            try:
                receipt = _receipt(row, feed, source, start, now)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
                if source in (PLAYERWON, *COUNTS) and rejections is not None:
                    shape = "csv_shape" if source == PLAYERWON else "report_shape"
                    rejections[str(exc) if isinstance(exc, PlayerWONError) else shape] += 1
                continue
            if receipt:
                records.append((receipt, now))
    return tuple(records)


def selected(rows, target, cutoff, start):
    """Only the latest received version of each feed; no time travel or backfill."""
    teams = [target[s+"_team_id"] for s in ("home", "away")]
    key = "nhl:ice_hockey:" + target["provider_event_id"]
    result = {}
    for source, kind in KINDS.items():
        known = [r for r in rows if r["source_schema"] == SCHEMA and r["source"] == source
                 and r["event_key"] == key and r["kind"] == kind and utc_time(r["observed_at"]) < cutoff]
        if not known:
            continue
        latest = max(r["observed_at"] for r in known)
        batch = [r for r in known if r["observed_at"] == latest]
        if len(batch) != 1:
            continue
        r = batch[0]
        p = r["payload"]
        issued = utc_time(p["issued"])
        if (not issued or not issued <= utc_time(latest) < cutoff < start
                or any(v["payload"]["issued"] >= p["issued"] and v["payload"] != p for v in known)
                or p["game"] != key or p["teams"] != teams or p["start"] != canonical_timestamp(start)
                or r["source_revision"] != digest(p) or len(p["values"]) != 2
                or source == GOALIE and cutoff-issued > timedelta(hours=6)
                or source in COUNTS and (cutoff-issued >= timedelta(hours=3)
                    or any(type(n) is not int or not 0 <= n <= 60 for n in p["values"]))
                or source != GOALIE and issued.astimezone(EAST).date() != start.astimezone(EAST).date()):
            continue
        result[source] = {"nhl:ice_hockey:team:"+t: v for t, v in zip(teams, p["values"])}
    return result
