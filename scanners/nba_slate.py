"""Regular NBA owner: Ball Exclusives daily slates; no scores or prices used as forecasts."""
from collections import Counter
from datetime import timedelta
import json
import logging
import re
from time import monotonic

import requests

from scanners.completed_history import (ESPN_TIMEZONE, SEARCH_TIMEZONE, result_row,
                                        utc_time, whole)

PROVIDER = "NBA-Slate"
URL = "https://ballexclusives.com/wp-json/btl-data/v1/slate"
# Explicit crosswalk: source abbreviation, legacy NBA-only ESPN ID, full display name.
TEAMS = {
    "ATL": ("1", "Atlanta Hawks"), "BKN": ("17", "Brooklyn Nets"),
    "BOS": ("2", "Boston Celtics"), "CHA": ("30", "Charlotte Hornets"),
    "CHI": ("4", "Chicago Bulls"), "CLE": ("5", "Cleveland Cavaliers"),
    "DAL": ("6", "Dallas Mavericks"), "DEN": ("7", "Denver Nuggets"),
    "DET": ("8", "Detroit Pistons"), "GS": ("9", "Golden State Warriors"),
    "HOU": ("10", "Houston Rockets"), "IND": ("11", "Indiana Pacers"),
    "LAC": ("12", "Los Angeles Clippers"), "LAL": ("13", "Los Angeles Lakers"),
    "MEM": ("29", "Memphis Grizzlies"), "MIA": ("14", "Miami Heat"),
    "MIL": ("15", "Milwaukee Bucks"), "MIN": ("16", "Minnesota Timberwolves"),
    "NO": ("3", "New Orleans Pelicans"), "NY": ("18", "New York Knicks"),
    "OKC": ("25", "Oklahoma City Thunder"), "ORL": ("19", "Orlando Magic"),
    "PHI": ("20", "Philadelphia 76ers"), "PHX": ("21", "Phoenix Suns"),
    "POR": ("22", "Portland Trail Blazers"), "SA": ("24", "San Antonio Spurs"),
    "SAC": ("23", "Sacramento Kings"), "TOR": ("28", "Toronto Raptors"),
    "UTAH": ("26", "Utah Jazz"), "WSH": ("27", "Washington Wizards"),
}
ALIASES = {"GSW": "GS", "NOP": "NO", "NYK": "NY", "SAS": "SA", "UTA": "UTAH", "WAS": "WSH"}


class _SlateError(ValueError):
    """Only fixed, non-provider reason codes may reach the request journal."""


def _team(side):
    abbr = side["abbr"].strip().upper()
    code = ALIASES.get(abbr, abbr)
    name = TEAMS.get(code, (None, None))[1]
    if not name:
        raise _SlateError("team_code")
    names = {name, name.split()[-1], name.replace("Los Angeles", "LA")}
    if code == "POR":
        names.add("Trail Blazers")
    if " ".join(side["name"].split()).casefold() not in {v.casefold() for v in names}:
        raise _SlateError("team_name")
    return code, name


def _game(g, day, received, stamp):
    eid, start, state = g["id"], utc_time(g["start"]), g["state"]
    if not start or start.astimezone(ESPN_TIMEZONE).strftime("%Y%m%d") != day:
        raise _SlateError("game_clock")
    if state not in ("pre", "in", "post"):
        raise _SlateError("game_state")
    detail = g["detail"].strip().casefold()
    withdrawn = dict(provider=PROVIDER, event_id=eid, status="retracted",
                     retraction_reason="no_longer_final")
    if state == "in" or re.search("postpon|cancel|suspend|delay|ppd|forfeit|abandon|tbd", detail):
        return None, withdrawn
    home, away = g["home"], g["away"]
    hid, hname = _team(home)
    aid, aname = _team(away)
    if hid == aid:
        raise _SlateError("same_team")
    if state == "pre":
        if start <= received:
            return None, withdrawn
        return dict(provider=PROVIDER, source="BallExclusives", game_id=eid, provider_event_id=eid,
                    sport="basketball", competition="NBA", league="NBA", status="upcoming",
                    home_team=hname, away_team=aname, home_team_id=hid, away_team_id=aid,
                    start_time=start.isoformat(), source_observed_at=received.isoformat()), withdrawn
    hs, aws = whole(home["score"]), whole(away["score"])
    if not detail.startswith("final") or start >= stamp:
        raise _SlateError("final_state")
    if not hs or not aws or hs == aws:
        raise _SlateError("final_score")
    if home["winner"] is not (hs > aws) or away["winner"] is not (aws > hs):
        raise _SlateError("final_winner")
    row = result_row(provider=PROVIDER, event_id=eid, start=start, home=hname, away=aname,
                     home_id=hid, away_id=aid, home_score=hs, away_score=aws, sport="basketball",
                     league="NBA", competition="NBA", result_scope="including_overtime")
    return None, dict(row, source="BallExclusives")


def parse(doc, day, received, *, rejected=None):
    """Validate the entire envelope. The scheduled owner can quarantine individual games."""
    if (not isinstance(doc, dict) or doc.get("source") != "BTL_DATA_PRIV"
            or doc.get("league") != "nba" or doc.get("date") != day):
        raise _SlateError("slate_identity")
    if doc.get("stale") is not False:
        raise _SlateError("slate_stale")
    stamp = utc_time(doc.get("generated_at"))
    if not stamp or not received-timedelta(days=1) < stamp <= received:
        raise _SlateError("slate_clock")
    games = doc.get("games")
    if (type(games) is not list or len(games) > 30 or type(doc.get("count")) is not int
            or doc["count"] != len(games)):
        raise _SlateError("slate_count")
    # Count before reading either copy. A duplicate cannot leave a result or a retraction.
    counts = Counter(str(g["id"]) for g in games if isinstance(g, dict) and "id" in g)
    events, results = [], []
    for g in games:
        try:
            if not isinstance(g, dict):
                raise _SlateError("game_shape")
            eid = g.get("id")
            if not isinstance(eid, str) or not re.fullmatch("[1-9][0-9]{0,15}", eid):
                raise _SlateError("game_id")
            if counts[eid] != 1:
                raise _SlateError("duplicate_id")
            event, result = _game(g, day, received, stamp)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            reason = str(exc) if isinstance(exc, _SlateError) else "game_shape"
            if rejected is None:
                raise _SlateError(reason) from None
            rejected[reason] += 1
            continue
        if event:
            events.append(event)
        results.append(result)
    return events, results


def _download(day):
    deadline = monotonic()+10
    reply = requests.get(URL, params={"league": "nba", "date": day}, timeout=(3, 5),
                         stream=True, allow_redirects=False)
    try:
        if reply.status_code != 200:
            raise requests.HTTPError(response=reply)
        if reply.history or reply.url.split("?")[0] != URL:
            raise _SlateError("redirect")
        data = bytearray()
        for part in reply.iter_content(chunk_size=16384):
            if len(data)+len(part) > 262144 or monotonic() > deadline:
                raise _SlateError("response_bound")
            data.extend(part)
        return json.loads(data)
    finally:
        reply.close()


def _training_view(rows):
    """Merge only in memory. Never import an ESPN final into the new settlement namespace."""
    native = [r for r in rows if r["provider"] == PROVIDER]
    yield from native
    ids = {r["event_id"] for r in native}
    fixtures = {(r["start_time"], r["home_team_id"], r["away_team_id"]) for r in native}
    for r in rows:
        if (r["provider"] != "ESPN" or r.get("source") != "ESPN" or r.get("sport") != "basketball"
                or r.get("league") != "NBA" or r.get("competition") != "NBA"
                or r["event_id"] in ids or r["event_id"] != r.get("provider_event_id")
                or r["status"] != "completed"):
            continue
        a, b = r["home_team"], r["away_team"]
        if (a not in TEAMS or b not in TEAMS or a == b or TEAMS[a][0] != r["home_team_id"]
                or TEAMS[b][0] != r["away_team_id"] or (r["start_time"], a, b) in fixtures):
            continue
        eid = "espn-" + r["event_id"]
        yield dict(r, provider=PROVIDER, event_id=eid, provider_event_id=eid, home_team=TEAMS[a][1],
                   away_team=TEAMS[b][1], home_team_id=a, away_team_id=b)


class ScheduledNBA:
    """Single regular discovery owner shared by both Zürich day windows."""
    def __init__(self, target, store):
        self.target, self.store = target, store
        self.events, self.errors = [], {}
        self.started = False

    def load(self):
        if self.started:
            return
        self.started = True
        # Today/tomorrow overlap three US dates. Two nights back catches the late finals.
        for delta in (-1, 0, 1, -2):
            day = (self.target+timedelta(days=delta)).strftime("%Y%m%d")
            if not self.store.reserve(PROVIDER, day, ttl=timedelta(hours=12), daily_limit=4):
                self.errors[day] = "day budget"
                continue
            error = None
            try:
                data = _download(day)
                rejected = Counter()
                events, finals = parse(data, day, self.store.clock(), rejected=rejected)
                if rejected:
                    error = "partial: " + ", ".join(f"{k}={v}" for k, v in sorted(rejected.items()))
                self.store.record(PROVIDER, day, finals, error=error)
                self.events.extend(events)
            except requests.HTTPError as exc:
                error = f"HTTP {exc.response.status_code}"
                self.store.record(PROVIDER, day, (), error=error)
            except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
                error = str(exc) if isinstance(exc, _SlateError) else type(exc).__name__
                self.store.record(PROVIDER, day, (), error=error)
            if error:
                self.errors[day] = error
                logging.getLogger(__name__).warning("NBA Ball Exclusives %s: %s", day, error)
                if error in {"HTTP 401", "HTTP 403", "HTTP 429"}:
                    break
        counts = Counter(e["game_id"] for e in self.events)
        if any(n > 1 for n in counts.values()):
            self.errors["moved"] = "ambiguous event"
            self.events = [e for e in self.events if counts[e["game_id"]] == 1]

    def upcoming(self, target):
        self.load()
        return [e for e in self.events if utc_time(e["start_time"]).astimezone(SEARCH_TIMEZONE).date() == target]

    def history(self, cutoff):
        rows = self.store.read((PROVIDER, "ESPN"), self.target-timedelta(days=365), self.target,
                               as_of=cutoff, include_retracted=True)
        return tuple(_training_view(rows))
