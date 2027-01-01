"""Regular NBA owner: Ball Exclusives daily slates; no scores or prices used as forecasts."""
from collections import Counter
from contextlib import closing
from datetime import timedelta
import json
import logging
import re
import sqlite3
from time import monotonic

import requests

from scanners.basketball_periods import with_periods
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
    return None, with_periods(dict(row, source="BallExclusives"), home, away, detail=detail)


def parse(doc, day, received, *, rejected=None):
    """Validate the entire envelope. The scheduled owner can quarantine individual games."""
    if (not isinstance(doc, dict) or doc.get("source") != "BTL_DATA_PRIV"
            or doc.get("league") != "nba" or doc.get("date") != day):
        raise _SlateError("slate_identity")
    if doc.get("stale") is not False:
        raise _SlateError("slate_stale")
    stamp = utc_time(doc.get("generated_at"))
    if not stamp:
        raise _SlateError("slate_clock")
    if stamp <= received-timedelta(days=1):
        raise _SlateError("slate_clock_expired")
    if stamp > received:
        raise _SlateError("slate_clock_future")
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


# nba.com ids are separate from both Ball Exclusives event ids and ESPN team ids.
_LEAGUE_IDS = dict(zip(
    "ATL BOS CLE NOP CHI DAL DEN GSW HOU LAC LAL MIA MIL MIN BKN NYK ORL IND PHI PHX POR SAC SAS OKC TOR UTA MEM WAS DET CHA".split(),
    range(1610612737, 1610612767), strict=True))
LEAGUE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json"


def previous_fixtures(rows):
    """Use the original, pre-tip-off model snapshot, not a reconstructed fixture."""
    from team_sport_forecasts import valid_research_row
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("fixture_source") != PROVIDER or not valid_research_row(row):
            continue
        snapshot = row["team_sport_snapshot"]
        if snapshot["snapshot_id"] in seen:
            continue
        seen.add(snapshot["snapshot_id"])
        yield _fixture(snapshot)


def _fixture(snapshot):
    f = snapshot["team_sport_forecast"]
    return dict(provider=f["provider"], game_id=f["provider_event_id"], provider_event_id=f["provider_event_id"],
                sport=snapshot["sport"], league=snapshot["competition"], competition=snapshot["competition"],
                home_team=f["home"], away_team=f["away"], home_team_id=f["home_id"], away_team_id=f["away_id"],
                start_time=snapshot["starts_at"], source_observed_at=snapshot["modeled_at"])


def _archived_fixtures(path, now):
    """Recover identities after the daily card rotates, never scores or model inputs."""
    if path is None or not path.is_file():
        return ()
    from riskobet_automation import snapshot_from_dict
    from riskobet_store import RiskBetStore
    # At most three days before tip-off plus three days for a late result.
    since = (now-timedelta(days=6)).isoformat()
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""
            SELECT s.*, r.completed_at AS run_end FROM snapshots s
            JOIN run_snapshots rs USING(snapshot_id) JOIN runs r USING(run_id)
            WHERE s.sport='basketball' AND s.modeled_at BETWEEN ? AND ?
              AND r.status IN ('COMPLETE','PARTIAL') LIMIT 513
        """, (since, now.isoformat())).fetchall()
    if len(rows) > 512:
        raise _SlateError("archive_bound")
    fixtures = []
    for row in rows:
        payload = RiskBetStore._verified_snapshot_row(row)
        if payload.get("competition") != "NBA" or not payload.get("team_sport_forecast"):
            continue
        snapshot = snapshot_from_dict(payload)
        completed = utc_time(row["run_end"])
        if completed and snapshot.modeled_at <= completed < snapshot.starts_at and completed <= now:
            fixtures.append(_fixture(payload))
    return fixtures


def _observed(events, now):
    for r in events:
        start = utc_time(r.get("start_time"))
        observed = utc_time(r.get("source_observed_at"))
        a, b = r.get("home_team_id"), r.get("away_team_id")
        eid = r.get("provider_event_id")
        if (r.get("provider") != PROVIDER or r.get("league") != "NBA" or r.get("competition") != "NBA"
                or r.get("sport") != "basketball" or not start or not observed or observed > now or observed >= start
                or start > now+timedelta(days=3)
                or now-start > timedelta(days=3) or not re.fullmatch("[1-9][0-9]{0,15}", eid or "")
                or r.get("game_id") != eid or a not in TEAMS or b not in TEAMS or a == b
                or (r.get("home_team"), r.get("away_team")) != (TEAMS[a][1], TEAMS[b][1])):
            continue
        yield eid, start, a, b, observed


def _remember(store, events):
    """Only identities, not snapshots. A game can still be live when its card expires."""
    now = store.clock()
    lower = (now-timedelta(days=3)).isoformat()
    with closing(store._connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS nba_pregame_v1 (
                    game TEXT, start TEXT, home TEXT, away TEXT, observed TEXT,
                    PRIMARY KEY(game, start, home, away))""")
        db.execute("DELETE FROM nba_pregame_v1 WHERE start < ?", (lower,))
        db.executemany("INSERT OR IGNORE INTO nba_pregame_v1 VALUES(?,?,?,?,?)",
                       ((eid, t.isoformat(), a, b, at.isoformat())
                        for eid, t, a, b, at in _observed(events, now)))
        return [dict(provider=PROVIDER, game_id=eid, provider_event_id=eid,
                     sport="basketball", league="NBA", competition="NBA", start_time=t,
                     home_team=TEAMS[a][1], away_team=TEAMS[b][1], home_team_id=a, away_team_id=b,
                     source_observed_at=at)
                for eid, t, a, b, at in db.execute("SELECT game, start, home, away, observed FROM nba_pregame_v1")
                if a in TEAMS and b in TEAMS]


def _pending(events, known, now):
    blocked = {r["event_id"] for r in known}
    by_id, by_game = {}, {}
    for eid, start, a, b, _ in _observed(events, now):
        key = (start, a, b)
        by_game.setdefault(key, set()).add(eid)
        by_id.setdefault(eid, set()).add(key)
    return {key: eid for key, ids in by_game.items() if len(ids) == 1 and key[0] < now
            for eid in ids if len(by_id[eid]) == 1 and eid not in blocked}


def _league_denied(store):
    """An explicit refusal is not a reason to keep polling the same host."""
    with closing(store._connect()) as db:
        row = db.execute("SELECT error FROM history_requests WHERE provider=? AND cache_key LIKE ? "
                         "ORDER BY attempted_at DESC LIMIT 1", (PROVIDER, PROVIDER+":nba.com-%")).fetchone()
    return bool(row and row[0] in {"HTTP 401", "HTTP 403"})


def _frozen_day(pending, target):
    # No new discovery. Prefer the outstanding US date with the most known
    # games; skip every date already requested by the first three slots.
    dates = Counter(start.astimezone(ESPN_TIMEZONE).date() for start, _, _ in pending)
    candidates = [d for d in dates if d < target-timedelta(days=1)]
    if candidates:
        return max(candidates, key=lambda d: (dates[d], d)).strftime("%Y%m%d")


def league_finals(doc, events, known, now, rejected):
    """One bounded league file; consume only exact, already frozen games."""
    pending = _pending(events, known, now)
    schedule = doc["leagueSchedule"]
    dates = schedule["gameDates"]
    if schedule.get("leagueId") != "00" or type(dates) is not list or not 1 <= len(dates) <= 370:
        raise _SlateError("league_identity")
    games = []
    for day in dates:
        if type(day["games"]) is not list or len(day["games"]) > 30:
            raise _SlateError("league_count")
        games.extend(day["games"])
    counts = Counter(str(g.get("gameId")) for g in games if isinstance(g, dict))
    claimed, finals = Counter(), []
    for g in games:
        try:
            start = utc_time(g["gameDateTimeUTC"])
            if not start or not now-timedelta(days=3) <= start < now:
                continue
            home, away = g["homeTeam"], g["awayTeam"]
            h, a = home["teamTricode"], away["teamTricode"]
            key = (start, ALIASES.get(h, h), ALIASES.get(a, a))
            eid = pending.get(key)
            if not eid:
                continue
            claimed[eid] += 1
            gid = g["gameId"]
            year = start.year - (start.month < 9)
            if (schedule.get("seasonYear") != f"{year}-{(year+1)%100:02d}"
                    or not re.fullmatch(rf"00[2456]{year%100:02d}[0-9]{{5}}", gid)
                    or counts[gid] != 1 or type(g["gameStatus"]) is not int or g["gameStatus"] != 3
                    or not re.fullmatch(r"Final(?:/(?:OT[1-9]?|[1-9]OT))?", g["gameStatusText"].strip())
                    or home["teamId"] != _LEAGUE_IDS[h] or away["teamId"] != _LEAGUE_IDS[a]):
                continue
            hs, aws = home["score"], away["score"]
            if not all(type(v) is int and v > 0 for v in (hs, aws)) or hs == aws:
                continue
            _, first, second = key
            row = result_row(provider=PROVIDER, event_id=eid, start=start, home=TEAMS[first][1],
                             away=TEAMS[second][1], home_id=first, away_id=second, home_score=hs,
                             away_score=aws, sport="basketball", league="NBA", competition="NBA",
                             result_scope="including_overtime", source_event_id=gid)
            finals.append(with_periods(dict(row, source="NBA.com"), home, away, detail=g["gameStatusText"]))
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
            continue
    finals = [r for r in finals if claimed[r["event_id"]] == 1]
    if len(finals) < len(pending):
        rejected["unmatched_final"] += len(pending)-len(finals)
    return finals


def _download(day, *, as_file=False):
    params = {"league": "nba"}
    if day is not None:
        params["date"] = day
        if as_file:
            params["download"] = 1
    return _json_page(URL, params, 262144)


def _json_page(url, params, limit):
    deadline = monotonic()+10
    # Revalidate reused preview / results URLs. Never trust a successful
    # transport in place of the provider generation and date checks in parse().
    headers = {"Cache-Control": "no-cache"} if url == URL else {}
    reply = requests.get(url, params=params, timeout=(3, 5), headers=headers,
                         stream=True, allow_redirects=False)
    try:
        if reply.status_code != 200:
            raise requests.HTTPError(response=reply)
        if reply.history or reply.url.split("?")[0] != url:
            raise _SlateError("redirect")
        data = bytearray()
        for part in reply.iter_content(chunk_size=16384):
            if len(data)+len(part) > limit or monotonic() > deadline:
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
    def __init__(self, target, store, *, previous_events=(), archive_path=None):
        self.target, self.store = target, store
        self.archive_path = archive_path
        self.previous_events = tuple(previous_events)
        self.events, self.errors = [], {}
        self.started = False

    def load(self):
        if self.started:
            return
        self.started = True
        try:
            archived = _archived_fixtures(self.archive_path, self.store.clock())
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            self.errors["archive"] = type(exc).__name__
            logging.getLogger(__name__).warning("NBA-Slate archive: %s", type(exc).__name__)
            archived = ()
        bindings = _remember(self.store, (*self.previous_events, *archived))
        # A successful preview can be yesterday's cached download. On the
        # actual US date switch to the current slate BEFORE it expires, not
        # only the day after a failure. Keep the dated reservation/validator.
        eastern = self.store.clock().astimezone(ESPN_TIMEZONE).date()
        yesterday = (eastern - timedelta(days=1)).strftime("%Y%m%d")
        expired = {"slate_clock_expired", "slate_stale"}
        current_page = (self.store.request_error(PROVIDER, eastern.strftime("%Y%m%d")) in {None, *expired}
                        or self.store.request_error(PROVIDER, yesterday) in expired)
        slate_blocked = False
        # Replace only the fourth slot if we have an outstanding, previously
        # modelled fixture. Never request an independent per-game follow-up.
        seen = []
        for delta in (-1, 0, 1, -2):
            day = (self.target+timedelta(days=delta)).strftime("%Y%m%d")
            independent = False
            frozen = None
            if delta == -2:
                if self.events:
                    bindings = _remember(self.store, self.events)
                existing = self.store.read((PROVIDER,), self.target-timedelta(days=4), self.target,
                                           include_retracted=True)
                known = [*existing, *seen]
                pending = _pending(bindings, known, self.store.clock())
                independent = bool(pending)
                if independent and _league_denied(self.store):
                    if slate_blocked:
                        break
                    day = _frozen_day(pending, self.target)
                    if not day:
                        break
                    independent, frozen = False, pending
                if independent:
                    day = "nba.com-"+day
            if slate_blocked and not independent:
                continue
            # A dated preview can still return yesterday's cached generation at the
            # next daily run. Use the documented file view in the same date slot.
            # Never retry a denial or relax generated_at, stale or identity checks.
            previous_error = self.store.request_error(PROVIDER, day) if not independent else None
            # Never spend the frozen-result slot on an already expired file.
            # Require a fresh ordinary page and the exact pregame binding instead.
            refresh_date = (not independent and (delta != -2 or frozen)
                            and (previous_error is None or (not frozen and previous_error in expired)))
            if not self.store.reserve(PROVIDER, day, ttl=timedelta(hours=12), daily_limit=4):
                self.errors[day] = "day budget"
                continue
            error = None
            try:
                rejected = Counter()
                if independent:
                    data = _json_page(LEAGUE_URL, None, 16777216)
                    events = []
                    finals = league_finals(data, bindings, known, self.store.clock(), rejected)
                else:
                    use_current = current_page and delta != -2 and day == eastern.strftime("%Y%m%d")
                    if refresh_date and not use_current:
                        data = _download(day, as_file=True)
                    else:
                        data = _download(None if use_current else day)
                    events, finals = parse(data, day, self.store.clock(), rejected=rejected)
                    if frozen is not None:
                        events = []
                        finals = [r for r in finals if r["status"] == "completed" and frozen.get((
                            utc_time(r["start_time"]), r["home_team_id"], r["away_team_id"])) == r["event_id"]]
                        if not finals:
                            rejected["no_matching_final"] += 1
                    seen.extend(finals)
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
                logging.getLogger(__name__).warning("NBA-Slate %s: %s", day, error)
                if error in {"HTTP 401", "HTTP 403", "HTTP 429"}:
                    # Stop this host, not the independent result slot.
                    slate_blocked = True
        counts = Counter(e["game_id"] for e in self.events)
        if any(n > 1 for n in counts.values()):
            self.errors["moved"] = "ambiguous event"
            self.events = [e for e in self.events if counts[e["game_id"]] == 1]

    def upcoming(self, target):
        self.load()
        return [e for e in self.events if utc_time(e["start_time"]).astimezone(SEARCH_TIMEZONE).date() == target]

    def schedule_errors(self, target):
        """Only Eastern dates overlapping this Zurich day; finals stay in the result journal."""
        dates = {(target - timedelta(days=1)).strftime("%Y%m%d"), target.strftime("%Y%m%d")}
        first = (self.target - timedelta(days=1)).strftime("%Y%m%d")
        for key, error in self.errors.items():
            if key.startswith("nba.com-") or (key.isdecimal() and key < first):
                continue  # fourth slot is results-only, even when it uses a dated page
            if key.isdecimal() and key not in dates:
                # A host refusal also prevents later dates from being requested.
                if key != first or error not in {"HTTP 401", "HTTP 403", "HTTP 429"}:
                    continue
            yield key, error

    def history(self, cutoff):
        rows = self.store.read((PROVIDER, "ESPN"), self.target-timedelta(days=365), self.target,
                               as_of=cutoff, include_retracted=True)
        return tuple(_training_view(rows))
