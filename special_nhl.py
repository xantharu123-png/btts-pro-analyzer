"""NHL scoring at least one point, conditional on a skater taking part.

Probabilities from the early archive block. No bookmaker odds, live feed,
announced ice times or actual performance of the target game are inputs.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
import math
import sqlite3

from runtime_paths import CONTEXT_MODEL_DB_PATH


@dataclass(frozen=True)
class PlayerPoint:
    player_id: int
    name: str
    side: str
    minutes: float
    probability: float
    role: str


_ROLES = {"F": "Stürmer", "D": "Verteidiger"}
_TRAINING = {
    "F": ((393, 1569), (835, 2059), (695, 1183)),
    "D": ((27, 184), (133, 552), (567, 1667)),
}


def _probability(role, minutes):
    if (
        role not in _ROLES or type(minutes) not in (float, int)
        or not math.isfinite(minutes) or not 0 < minutes <= 65
    ):
        return None
    band = 0 if minutes < 14 else 1 if minutes < 18 else 2
    hits, n = _TRAINING[role][band]
    return hits / n


def _clock(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone.utc)
    return None


@lru_cache(maxsize=1)
def _receipts(path, stamp, oldest, newest):
    uri = path.resolve().as_uri() + "?mode=ro"
    records = []
    with closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        sql = """
            SELECT r.event_key, r.observed_at, r.content_digest, c.payload
            FROM context_observations r JOIN context_contents c USING(content_digest)
            WHERE r.source='nhl' AND r.kind='native_boxscore'
              AND r.observed_at >= ? AND r.observed_at <= ?
            ORDER BY r.observed_at DESC
        """
        for key, seen, digest, raw in db.execute(sql, (oldest, newest)):
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("unbound NHL content")
            doc = json.loads(raw)
            if doc["event_key"] != key or doc["source_schema"] != "nhl-boxscore-measured-v1":
                raise ValueError("unexpected NHL content")
            body = doc["payload"]
            if body["event"]["status"] != "completed" or body["scope"]["game_type"] != 2:
                continue
            # Bound cache use: only the player identities and exposure fields are needed.
            body["native"] = {"playerByGameStats": {
                side: {g: [
                    {k: p.get(k) for k in ("playerId", "name", "firstName", "lastName")}
                    for p in players.get(g) or []
                ] for g in ("forwards", "defense")}
                for side, players in (body["native"].get("playerByGameStats") or {}).items()
                if side in ("homeTeam", "awayTeam") and players
            }}
            for side in body["data"]["teams"].values():
                for p in side.get("players") or []:
                    p.pop("stats", None)
            records.append((_clock(seen), key, body))
    return tuple(records)


def _records(cutoff):
    db = CONTEXT_MODEL_DB_PATH
    if not db.is_file():
        return ()
    early = (cutoff - timedelta(days=46)).date().isoformat()
    late = (cutoff + timedelta(days=1)).date().isoformat()
    files = (db, db.with_name(db.name + "-wal"))
    stamps = tuple((p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in files)
    return _receipts(db, stamps, early, late)


def _player_name(player):
    def value(field):
        raw = player.get(field)
        if isinstance(raw, dict):
            raw = raw.get("default")
        return raw.strip() if isinstance(raw, str) else ""

    first, last = value("firstName"), value("lastName")
    name = f"{first} {last}" if first and last else value("name")
    if len(name.split()) < 2 or len(name) > 95 or any(c in name for c in "<>\r\n"):
        return None
    return name


def _history(records, start, cutoff):
    latest = {}
    for seen, key, body in records:
        if not seen or seen > cutoff:
            continue
        if key not in latest or seen > latest[key][0]:
            latest[key] = (seen, body)
        elif seen == latest[key][0] and body != latest[key][1]:
            raise ValueError("ambiguous NHL receipt")
    history = defaultdict(list)
    recent = {}
    current = {}
    for key, (seen, body) in latest.items():
        event = body["event"]
        date = _clock(event["scheduled_start"])
        if event["status"] != "completed" or body["scope"]["game_type"] != 2:
            continue
        if not date or not start - timedelta(days=45) <= date < seen:
            continue
        data = body["data"]
        if (
            event["event_key"] != key or data["total_toi_scope"] != "whole_game"
            or data["terminal_phase"] not in ("REG", "OT", "SO")
            or set(data["teams"]) != {event["home_id"], event["away_id"]}
        ):
            raise ValueError("inconsistent NHL boxscore")
        used = set()
        for team, side in data["teams"].items():
            native_side = "homeTeam" if team == event["home_id"] else "awayTeam"
            native = body["native"]["playerByGameStats"].get(native_side) or {}
            names = {
                item["playerId"]: _player_name(item)
                for group in ("forwards", "defense") for item in native.get(group) or []
            }
            recent[team] = max(date, recent.get(team, date))
            if side["missing_groups"]:
                continue
            for player in side["players"]:
                pid, seconds = player["player_id"], player["total_seconds"]
                if pid in used:
                    raise ValueError("duplicate NHL player")
                used.add(pid)
                role = {"forwards": "F", "defense": "D"}.get(player["source_group"])
                if not role or player["role"] != "skater" or not seconds:
                    continue
                if type(seconds) is not int or not 0 < seconds <= (3600 if data["terminal_phase"] == "REG" else 3900):
                    raise ValueError("invalid ice time")
                pid = int(pid.removeprefix("nhl:ice_hockey:player:"))
                name = names.get(pid)
                if pid not in current or date > current[pid][0]:
                    current[pid] = (date, team, role, name)
                elif date == current[pid][0]:
                    raise ValueError("ambiguous NHL player")
                history[team, pid, role].append((date, seconds))
    return history, recent, current


def _points(records, start, cutoff, home, away):
    history, recent, current = _history(records, start, cutoff)
    out = []
    for (team, pid, role), appearances in history.items():
        if team not in (home, away) or len(appearances) < 5:
            continue
        ordered = sorted(appearances, reverse=True)
        if ordered[0][0] != recent[team]:
            continue
        if recent[team] < start - timedelta(days=14):
            continue
        _, last_team, last_role, name = current[pid]
        if not name or last_team != team or last_role != role:
            continue
        if sum(t == team and n == name for _, t, _, n in current.values()) != 1:
            continue
        minutes = sum(seconds for _, seconds in ordered[:5]) / 300
        p = _probability(role, minutes)
        if p is not None:
            out.append(PlayerPoint(pid, name, "HOME" if team == home else "AWAY", minutes, p, _ROLES[role]))
    return tuple(sorted(out, key=lambda x: (-x.probability, -x.minutes, x.name, x.player_id)))


def _fixture(signal, as_of):
    if (
        getattr(signal, "source", None) != "team_sport_research"
        or getattr(signal, "fixture_source", None) != "NHL"
        or getattr(signal, "competition", None) != "NHL"
    ):
        return None
    from team_sport_forecasts import research_signal_row, valid_research_row

    try:
        row = research_signal_row(signal)
        if not valid_research_row(row, now=as_of):
            return None
        f = row["team_sport_snapshot"]["team_sport_forecast"]
        start, modeled = _clock(f["starts_at"]), _clock(f["modeled_at"])
        cutoff = _clock(row["input_cutoff_at"])
        home, away = f["home_id"], f["away_id"]
        if (
            f["provider"] != "NHL" or f["sport"] != "ice_hockey"
            or not start or not cutoff or not modeled or not cutoff <= modeled <= as_of < start
            or not home.isdecimal() or not away.isdecimal() or home == away
            or not str(row["provider_event_id"]).startswith(f"{start.year if start.month > 6 else start.year - 1}02")
        ):
            return None
        return start, cutoff, "nhl:ice_hockey:team:" + home, "nhl:ice_hockey:team:" + away
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def player_points(signals, *, now):
    """Estimate P(at least one point | participates), restricted to NHL skaters."""
    as_of = _clock(now)
    if not as_of:
        return {}
    result = {}
    matches = {}
    records = None
    for signal in signals:
        event = _fixture(signal, as_of)
        if event is None:
            continue
        if event not in matches:
            start, cutoff, home, away = event
            try:
                if records is None:
                    records = _records(as_of)
                matches[event] = _points(records, start, cutoff, home, away)
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, AttributeError):
                return {}
        if matches[event]:
            result[str(signal.key)] = matches[event]
    return result
