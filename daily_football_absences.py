"""Price-free football counterevidence only for Doublebet and new public daily slips."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from functools import lru_cache
import logging
import math
import sqlite3

from challenge_engine import COUNT_MARKET_KINDS, market_outcome, market_spec_for_projection
from forecast_analysis import (
    DAILY_MODEL_HIGHLIGHT_MAX_AGE, football_context_highlight_reason, read_football_analysis,
)


@lru_cache(maxsize=512)
def _adverse_axes(key):
    """A role can oppose only a market with a single direction on that goal axis."""
    spec = market_spec_for_projection(key)
    if spec is None or spec.kind in COUNT_MARKET_KINDS:
        return frozenset()
    bound = math.ceil(max(1, spec.threshold or 0, spec.high or 0, spec.low or 0)) + 2
    adverse = set()
    for side, other in (("home", "away"), ("away", "home")):
        changes = set()
        for h in range(bound + 1):
            for a in range(bound + 1):
                changes.add(market_outcome(spec, h+(side == "home"), a+(side == "away"))
                            - market_outcome(spec, h, a))
        if 1 in changes and -1 not in changes:
            adverse.add((side, "attack"))
        if -1 in changes and 1 not in changes:
            adverse.add((other, "defence"))
    return frozenset(adverse)


def _records(db, fixture, start, cutoff):
    """Only indexed events on this exact schedule, as known at selection time."""
    from context_models.contracts import canonical_timestamp, digest
    from context_models.football import _selected
    from context_observations import _SELECT, _decode_receipt

    key = f"api-football:football:{fixture}"
    if start is not None:
        stamp = canonical_timestamp(start)
        revision = digest({"event_key": key, "scheduled_start": stamp})
        rows = db.execute(_SELECT + """
            WHERE r.event_key=? AND r.schedule_revision=? AND r.observed_at<=?
              AND r.source='api-football' AND r.kind IN ('availability','confirmed_lineup') LIMIT 513""",
            (key, revision, canonical_timestamp(cutoff))).fetchall()
    else:
        rows = db.execute(_SELECT + """
            WHERE r.event_key=? AND r.observed_at<=? AND r.source='api-football'
              AND r.kind='appearance' LIMIT 513""", (key, canonical_timestamp(cutoff))).fetchall()
        if len({row[4] for row in rows}) != 1:
            return ()  # A withdrawal or unresolved rescheduling cannot prove a role.
    if len(rows) > 512:
        raise ValueError("football roster receipt bound exceeded")
    records = []
    for raw in rows:
        row = _decode_receipt(raw)
        actual = canonical_timestamp(row["payload"]["scheduled_start"])
        if row["schedule_revision"] != digest({"event_key": key, "scheduled_start": actual}):
            raise ValueError("inconsistent schedule")
        if row["format"] != "90min":
            continue
        records.append(dict(row, evidence_class="prospective", effective_at=row["observed_at"],
                            publication_resolution=None))
    return _selected(tuple(records), cutoff=cutoff)


def _out(rows, team, now):
    """The latest team list must still contain the same native player."""
    reports = [r for r in rows if r["kind"] == "availability" and r["subject_id"] == team
               and r["source_schema"] == "injuries-v3-coverage-v1"]
    if len(reports) != 1:
        return set()
    report, = reports
    stamp = report["observed_at"]
    if (report["payload"]["team_id"] != team
            or now-datetime.fromisoformat(stamp) > DAILY_MODEL_HIGHLIGHT_MAX_AGE):
        return set()
    available = {r["subject_id"] for r in rows if r["kind"] == "confirmed_lineup"
                 and r["payload"].get("status") == "available"}
    facts = [r for r in rows if r["kind"] == "availability" and r["observed_at"] == stamp
             and r["source_schema"] == "injuries-v3-context-v1"]
    counts = Counter(r["subject_id"] for r in facts)
    missing = set()
    for row in facts:
        player, data = row["subject_id"], row["payload"]
        if (counts[player] == 1 and player not in available and data["team_id"] == team
                and data["player_id"] == player and player in report["payload"]["reported_players"]
                and data["reported_type"] == "Missing Fixture" and data["status"] in ("out", "suspended")
                and data["absence_category"] not in ("selection", "transfer")):
            missing.add(player)
    return missing


def _player_games(db, out, now):
    """Discover whole event IDs only. The roster and its latest revision are checked below."""
    from context_models.contracts import canonical_timestamp
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='context_football_player_games'").fetchone():
        return ()  # No table scan on an older store before its first regular writer.
    marks = ",".join("?" for _ in out)
    games = db.execute(f"""
        SELECT DISTINCT event_key FROM context_observations INDEXED BY context_football_player_games
        WHERE source='api-football' AND kind='appearance' AND subject_id IN ({marks})
          AND observed_at BETWEEN ? AND ? LIMIT 41""",
        (*out, canonical_timestamp(now-timedelta(days=30)), canonical_timestamp(now))).fetchall()
    if len(games) > 40:
        raise ValueError("football roster history bound exceeded")
    return [int(key.removeprefix("api-football:football:")) for key, in games]


def _roles(db, evidence, now):
    from context_models.football import _appearance_payload, _collection_conflicts
    identity = evidence["identity"]
    rows = _records(db, identity["fixture_id"], identity["scheduled_start"], now)
    roles = set()
    for side in ("home", "away"):
        team = f"api-football:team:{identity[side+'_id']}"
        out = _out(rows, team, now)
        if not out:
            continue
        squad = {player: [] for player in out}
        for fixture in _player_games(db, out, now):
            if fixture == identity["fixture_id"]:
                continue
            history = _records(db, fixture, None, now)
            conflicts = _collection_conflicts(history)
            for r in history:
                player = r["subject_id"]
                if player not in out or player in conflicts:
                    continue
                data = _appearance_payload(r, cutoff=now)
                stamp = datetime.fromisoformat(data["scheduled_start"])
                if data["team_id"] == team and now-timedelta(days=30) <= stamp < now:
                    squad[player].append((stamp, data))
        for appearances in squad.values():
            starts = Counter()
            for _, data in sorted(appearances, key=lambda pair: pair[0], reverse=True)[:3]:
                if data["started"] is not True or not data["regulation_minutes"]:
                    continue
                role = data["role"]
                if role == "M":
                    goals = data["performance"].get("goals")
                    if not isinstance(goals, dict) or not any(
                        type(goals.get(k)) is int and goals[k] > 0 for k in ("total", "assists")
                    ):
                        continue
                if role in ("G", "D", "F", "M"):
                    starts[role] += 1
            for role, count in starts.items():
                if count >= 2:
                    roles.add((side, "attack" if role in ("F", "M") else "defence"))
    return roles


def daily_football_allowed(signal, now, cache):
    """Never alter probabilities or reward an absence. Cache only within this selection."""
    from runtime_paths import CONTEXT_MODEL_DB_PATH as path
    evidence = read_football_analysis(vars(signal), now=now)
    if not evidence:
        return False
    opts = ({"max_age": DAILY_MODEL_HIGHLIGHT_MAX_AGE}
            if signal.source == "automated_wettfinder_forecast" else {})
    if football_context_highlight_reason(evidence["context"], now=now, uncovered_injuries_ok=True, **opts):
        return False
    # Existing native football rows predate fixture_source. Never join
    # another provider's numeric IDs to API-Football players.
    if signal.fixture_source not in (None, "api-football"):
        return True
    axes = _adverse_axes(signal.market_key)
    if not axes or not path.is_file():
        return True
    if cache is None:
        cache = {}
    key = (signal.fixture_id, signal.home_team_id, signal.away_team_id, signal.scheduled_start)
    if key not in cache:
        try:
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.25)) as db:
                db.execute("BEGIN")
                exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_observations'")
                cache[key] = _roles(db, evidence, now) if exists.fetchone() else set()
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
            logging.getLogger(__name__).warning("Unverifiable daily football roster: %s", signal.fixture_id)
            cache[key] = None
    return cache[key] is not None and axes.isdisjoint(cache[key])
