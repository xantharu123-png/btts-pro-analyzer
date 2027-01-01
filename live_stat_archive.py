"""Compact offline research evidence from already-received API-Football packets."""
from collections.abc import Mapping
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
from pathlib import Path
import sqlite3

import football_event_stats as event_stats
import live_corner_profile as corner_profile
import redcard_events as football
from runtime_paths import (RUNTIME_STATE_DIR, RuntimeArtifactTrustError,
                           prepare_trusted_runtime_database_path)


DB_PATH = RUNTIME_STATE_DIR / "live_stat_archive.db"
MAX_FIXTURES = 2_500
MAX_SAMPLES_PER_FIXTURE = 130
MAX_PAGES = 16_384  # 64 MiB main file at the pinned 4096-byte page size.
_LOG = logging.getLogger(__name__)
_CANCELLED = frozenset({"PST", "CANC", "ABD", "AWD", "WO"})
_FIELDS = ("total shots", "shots on goal", "corner kicks", "red cards", "expected_goals") + corner_profile.FIELDS
_SCHEMA = """
CREATE TABLE IF NOT EXISTS fixtures (
    id INTEGER PRIMARY KEY, home_id INTEGER NOT NULL, away_id INTEGER NOT NULL,
    league INTEGER NOT NULL, kickoff TEXT NOT NULL, season INTEGER,
    result_at TEXT, final_home INTEGER, final_away INTEGER, result_source TEXT,
    result_conflict INTEGER NOT NULL DEFAULT 0, result_conflict_at TEXT,
    corners_at TEXT, final_home_corners INTEGER, final_away_corners INTEGER,
    corners_source TEXT, corner_conflict INTEGER NOT NULL DEFAULT 0, corner_conflict_at TEXT
);
CREATE TABLE IF NOT EXISTS live_samples (
    fixture_id INTEGER NOT NULL REFERENCES fixtures(id), phase TEXT NOT NULL,
    minute INTEGER NOT NULL, extra INTEGER NOT NULL, observed_at TEXT NOT NULL,
    home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
    home_shots INTEGER, away_shots INTEGER, home_target INTEGER, away_target INTEGER,
    home_corners INTEGER, away_corners INTEGER, home_red INTEGER, away_red INTEGER,
    home_own_goals INTEGER, away_own_goals INTEGER, regime TEXT, has_xg INTEGER NOT NULL,
    revised INTEGER NOT NULL DEFAULT 0, revised_at TEXT,
    PRIMARY KEY(fixture_id,phase,minute,extra)
) WITHOUT ROWID;
PRAGMA user_version = 1;
"""

# Additive schema. The native sample owns the clock; old availability bits
# never become numeric values. xG-only corrections do not change the original
# (shots/corners) study's eligibility or timestamps.
_XG_SCHEMA = """
CREATE TABLE IF NOT EXISTS live_xg_v1 (
    fixture_id INTEGER NOT NULL, phase TEXT NOT NULL, minute INTEGER NOT NULL, extra INTEGER NOT NULL,
    home_xg REAL CHECK (home_xg BETWEEN 0 AND 20), away_xg REAL CHECK (away_xg BETWEEN 0 AND 20),
    xg_revised_at TEXT,
    PRIMARY KEY(fixture_id,phase,minute,extra),
    FOREIGN KEY(fixture_id,phase,minute,extra) REFERENCES live_samples(fixture_id,phase,minute,extra)
) WITHOUT ROWID
"""

_PAIR_SCHEMA = """
CREATE TABLE IF NOT EXISTS live_phase_pairs_v2 (
    fixture_id INTEGER PRIMARY KEY, phase TEXT NOT NULL, minute INTEGER NOT NULL, extra INTEGER NOT NULL,
    start_minute INTEGER NOT NULL, start_extra INTEGER NOT NULL, recorded_at TEXT NOT NULL,
    v3 REAL NOT NULL CHECK(v3 BETWEEN 0 AND 1), anchor REAL NOT NULL CHECK(anchor BETWEEN 0 AND 1),
    shots_up INTEGER NOT NULL CHECK(shots_up IN (0,1)), target_up INTEGER NOT NULL CHECK(target_up IN (0,1)),
    pressure_up INTEGER NOT NULL CHECK(pressure_up IN (0,1)),
    matched TEXT NOT NULL CHECK(length(matched) <= 2048),
    FOREIGN KEY(fixture_id,phase,minute,extra) REFERENCES live_xg_v1(fixture_id,phase,minute,extra),
    FOREIGN KEY(fixture_id,phase,start_minute,start_extra) REFERENCES live_xg_v1(fixture_id,phase,minute,extra)
)
"""


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _id(value):
    return type(value) is int and 0 < value <= 2**63 - 1


def _utc(value):
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        return parsed.astimezone(timezone.utc) if isinstance(parsed, datetime) and parsed.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _stamp(value):
    return value.isoformat(timespec="microseconds")


def _fixture(row):
    row = _mapping(row)
    native, league, teams = (_mapping(row.get(k)) for k in ("fixture", "league", "teams"))
    home, away = (_mapping(teams.get(k)) for k in ("home", "away"))
    fid, a, b, competition = native.get("id"), home.get("id"), away.get("id"), league.get("id")
    kickoff, season = _utc(native.get("date")), league.get("season")
    if (not all(_id(x) for x in (fid, a, b, competition)) or a == b or kickoff is None
            or (season is not None and not _id(season))):
        return None
    if "timestamp" in native and (type(native["timestamp"]) is not int or native["timestamp"] != kickoff.timestamp()):
        return None
    return (fid, a, b, competition, _stamp(kickoff), season), {a: home.get("name"), b: away.get("name")}


def _counts(payload, fid, names, *, period=False):
    """A missing value or duplicate statistic never becomes a real zero."""
    from live_football_source import _valid_child

    def missing(reason):
        # Only the native fixture ID and a bounded code, never provider text.
        _LOG.warning("Live statistics fixture=%d reason=%s", fid, reason)
        return {}, {}

    if payload is None:
        return missing("provider_missing")
    if isinstance(payload, list) and not payload:
        return missing("provider_empty")
    if not isinstance(payload, list) or not 1 <= len(payload) <= 2:
        return missing("invalid_groups")
    by_team = {}
    issue = None
    for group in payload:
        if not _valid_child(group, fid, names):
            return missing("identity_mismatch")
        if not isinstance(group.get("statistics"), list):
            return missing("invalid_fields")
        tid = group["team"]["id"]
        if tid in by_team:
            return missing("duplicate_team")
        fields = by_team[tid] = {}
        for field in group["statistics"]:
            label = _mapping(field).get("type")
            key = label.strip().casefold() if isinstance(label, str) else None
            if key == "total crosses":
                key = "crosses"
            if key in _FIELDS or period and key in event_stats.COUNTERS:
                # This provider explicitly uses null for zero red cards only.
                value = field.get("value")
                if not period and key == "red cards" and "value" in field and value is None:
                    value = 0
                if key in _FIELDS[:3] and key in fields:
                    issue = "duplicate_counter"
                elif key in _FIELDS[:3] and value is not None and not (type(value) is int and 0 <= value <= 5000):
                    issue = "invalid_counter"
                fields[key] = None if key in fields else value
    pair = tuple(by_team.get(tid, {}) for tid in names)
    if issue or any(team.get(key) is None for team in pair for key in _FIELDS[:3]):
        _LOG.warning("Live statistics fixture=%d reason=%s", fid, issue or "provider_incomplete")
    return pair


def _count(values, key):
    n = values.get(key)
    return n if type(n) is int and 0 <= n <= 5000 else None


def _numeric_xg(fields):
    raw = fields.get("expected_goals")
    if type(raw) not in (int, float, str):
        return None
    try:
        value = float(raw)
        return value if 0 <= value <= 20 else None
    except (ValueError, OverflowError):
        return None


def _verified_regime(row, names, clock, reds):
    """Fingerprint only source-verified goals/dismissals and VAR revisions."""
    from live_football_source import _corroborate

    if None in reds or not _corroborate(row, names, clock, dict(zip(("red_cards_home", "red_cards_away"), reds)))[0]:
        return None, None, None
    events, own = [], dict.fromkeys(names, 0)
    phase = row["fixture"]["status"]["short"]
    for event in row["events"]:
        kind, detail = event["type"], event["detail"].strip().casefold()
        if kind not in ("Goal", "Var") and not (kind == "Card" and detail in ("red card", "second yellow card")):
            continue
        team = event["team"]["id"]
        if kind == "Goal" and detail == "own goal":
            own[team] += 1
        player_id = _mapping(event.get("player")).get("id")
        events.append((football.regulation_clock(event, phase), team, kind, detail,
                       player_id if _id(player_id) else 0))
    digest = sha256(json.dumps(sorted(events), separators=(",", ":")).encode()).hexdigest()
    return digest, *own.values()


def _sample(row, identity, names, received):
    status = _mapping(row["fixture"].get("status"))
    phase = status.get("short")
    extra = status.get("extra")
    clock = football.period_clock(phase, status.get("elapsed"), 0 if extra is None else extra)
    score = football.score_pair(row.get("goals"))
    if (phase not in ("1H", "2H") or clock is None or score is None
            or received - datetime.fromisoformat(identity[4]) < timedelta(minutes=clock[1] + clock[2] - 2)):
        return None
    home, away = _counts(row.get("statistics"), identity[0], names)
    shots = [_count(x, "total shots") for x in (home, away)]
    targets = [_count(x, "shots on goal") for x in (home, away)]
    for i, (total, target) in enumerate(zip(shots, targets)):
        if total is not None and target is not None and target > total:
            _LOG.warning("Live statistics fixture=%d reason=inconsistent_shots", identity[0])
            shots[i] = targets[i] = None
    corners = [_count(x, "corner kicks") for x in (home, away)]
    reds = tuple(_count(x, "red cards") for x in (home, away))
    try:
        digest, home_own, away_own = _verified_regime(row, names, clock, reds)
    except (ValueError, TypeError, KeyError, AttributeError):
        digest = home_own = away_own = None
    xg = (_numeric_xg(home), _numeric_xg(away))
    attack = tuple(_count(team, key) for key in corner_profile.FIELDS for team in (home, away))
    return (*clock[1:], phase, *score, *shots, *targets, *corners, *reds,
            home_own, away_own, digest, int(None not in xg), (xg, attack))


def _store_sample(conn, identity, sample, received):
    fid = identity[0]
    started = conn.execute("SELECT * FROM fixtures WHERE id=?", (fid,)).fetchone()
    if started is None:
        if conn.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0] >= MAX_FIXTURES:
            return False
        conn.execute("INSERT INTO fixtures(id,home_id,away_id,league,kickoff,season) VALUES (?,?,?,?,?,?)", identity)
    elif not _same_fixture(started, identity) or started["result_at"] is not None or started["result_conflict"]:
        return False

    minute, extra, phase, *facts, (xg, attack) = sample
    prior = conn.execute(
        "SELECT * FROM live_samples WHERE fixture_id=? ORDER BY phase DESC,minute DESC,extra DESC LIMIT 1", (fid,),
    ).fetchone()
    stamp = _stamp(received)
    if prior is not None:
        previous_clock = tuple(prior[k] for k in ("phase", "minute", "extra"))
        if (phase, minute, extra) < previous_clock or stamp <= prior["observed_at"]:
            return False
        if started["season"] is None and identity[5] is not None:
            conn.execute("UPDATE fixtures SET season=? WHERE id=?", (identity[5], fid))
        if (phase, minute, extra) == previous_clock:
            corner_profile.record(conn, (fid, phase, minute, extra), attack, repeat_at=stamp)
            conn.execute("""UPDATE live_xg_v1 SET xg_revised_at=?
                         WHERE fixture_id=? AND phase=? AND minute=? AND extra=?
                         AND xg_revised_at IS NULL AND (home_xg IS NOT ? OR away_xg IS NOT ?)""",
                         (stamp, fid, phase, minute, extra, *xg))
            if tuple(facts) == tuple(prior)[5:-2] or prior["revised"]:
                return False
            conn.execute("""UPDATE live_samples SET revised=1,revised_at=?
                         WHERE fixture_id=? AND phase=? AND minute=? AND extra=?""",
                         (stamp, fid, phase, minute, extra))
            return True
    if conn.execute("SELECT COUNT(*) FROM live_samples WHERE fixture_id=?", (fid,)).fetchone()[0] >= MAX_SAMPLES_PER_FIXTURE:
        return False
    conn.execute("INSERT INTO live_samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,NULL)",
                 (fid, phase, minute, extra, stamp, *facts))
    conn.execute("INSERT INTO live_xg_v1 VALUES (?,?,?,?,?,?,NULL)", (fid, phase, minute, extra, *xg))
    corner_profile.record(conn, (fid, phase, minute, extra), attack)
    return True


def _same_fixture(stored, identity):
    return (tuple(stored)[:5] == identity[:5] and (stored["season"] is None or identity[5] is None
                                                  or stored["season"] == identity[5]))


def _checkpoint(conn, row, identity, names, received, statistics=None, *, source, automatic=None):
    native_status = _mapping(row["fixture"].get("status"))
    phase = native_status.get("short")
    if phase != "HT" and phase not in football.FINISHED_STATUSES and phase not in _CANCELLED:
        return False
    fid = identity[0]
    prior = conn.execute("SELECT * FROM fixtures WHERE id=?", (fid,)).fetchone()
    if prior is None or not _same_fixture(prior, identity):
        return False
    stamp = _stamp(received)
    last = conn.execute("SELECT phase,observed_at FROM live_samples WHERE fixture_id=? "
                        "ORDER BY observed_at DESC LIMIT 1", (fid,)).fetchone()
    if (last is None or stamp <= last["observed_at"] or prior["result_conflict"]
            or any(stamp < prior[k] for k in ("result_at", "corners_at") if prior[k] is not None)):
        return False

    if phase == "HT":
        # Only a native break after an observed first half. No new live samples,
        # no last-minute estimates and no change to automatic selections.
        score = football.score_pair(row.get("goals"))
        extra = native_status.get("extra")
        clock = football.period_clock("HT", native_status.get("elapsed"), 0 if extra is None else extra)
        periods = row.get("score")
        if (prior["result_at"] or last["phase"] != "1H" or score is None or clock is None
                or received - datetime.fromisoformat(identity[4]) < timedelta(minutes=45)
                or periods is not None and not isinstance(periods, Mapping)):
            return False
        half = _mapping(periods).get("halftime")
        if half is not None and football.score_pair(half) != score:
            return False
        if any(_mapping(periods).get(k) not in (None, {"home": None, "away": None})
               for k in ("fulltime", "extratime", "penalty")):
            return False
        counts = _counts(row.get("statistics"), fid, names, period=True)
        return event_stats.record(conn, row, names, score, counts, stamp, source)

    def settle(final):
        if automatic is not None:
            from live_automatic import settle as settle_tips
            automatic["automatic_settled"] += settle_tips(conn, row, names, phase, final, stamp)

    def conflict():
        if automatic is not None:
            conn.execute("UPDATE live_automatic_tips_v1 SET status='conflict' WHERE fixture_id=?", (fid,))
        conn.execute("UPDATE fixtures SET result_conflict=1,result_conflict_at=? WHERE id=?", (stamp, fid))
        return True

    if phase in _CANCELLED:
        if prior["result_at"] or phase == "PST":
            return conflict()
        settle(None)
        conn.execute("UPDATE fixtures SET result_conflict=1,result_conflict_at=? WHERE id=?", (stamp, fid))
        return True
    elapsed = native_status.get("elapsed")
    if elapsed is not None and (type(elapsed) is not int or not 90 <= elapsed <= 130):
        return False
    final = football.regulation_result(row)
    if final is None or received - datetime.fromisoformat(identity[4]) < timedelta(minutes=85):
        return False
    if phase in ("AET", "PEN"):
        # Only explicit regulation scores count. Never label ET totals as final corners.
        if not prior["result_at"]:
            settle(final)
        return False
    score = _mapping(row.get("score"))
    if any(score.get(field) not in (None, {"home": None, "away": None}) for field in ("extratime", "penalty")):
        return False
    if prior["result_at"] is None:
        conn.execute("""UPDATE fixtures SET result_at=?,final_home=?,final_away=?,result_source=?,
                     season=COALESCE(season,?) WHERE id=?""", (stamp, *final, source, identity[5], fid))
        changed = True
    elif final != (prior["final_home"], prior["final_away"]):
        return conflict()
    else:
        changed = False
    settle(final)
    payload = row.get("statistics") if statistics is None else statistics
    counts = _counts(payload, fid, names, period=True)
    corners = tuple(_count(x, "corner kicks") for x in counts)
    if None not in corners and not prior["corner_conflict"]:
        if prior["corners_at"] is None:
            conn.execute("""UPDATE fixtures SET corners_at=?,final_home_corners=?,final_away_corners=?,
                         corners_source=? WHERE id=?""", (stamp, *corners, source, fid))
            changed = True
        elif corners != (prior["final_home_corners"], prior["final_away_corners"]):
            conn.execute("UPDATE fixtures SET corner_conflict=1,corner_conflict_at=? WHERE id=?", (stamp, fid))
            changed = True
    return event_stats.record(conn, row, names, final, counts, stamp, source) or changed


def _ingest(rows, received_at, db_path, *, only_terminal=False, statistics=None, automatic_clock=None, report=None):
    received = _utc(received_at)
    if received is None:
        return 0
    path = Path(DB_PATH if db_path is None else db_path)
    if only_terminal and not path.is_file():
        return 0
    prepared = []
    for row in rows:
        binding = _fixture(row)
        if binding is None:
            continue
        identity, names = binding
        phase = _mapping(row["fixture"].get("status")).get("short")
        if not isinstance(phase, str):
            continue
        if phase in football.FINISHED_STATUSES or phase in _CANCELLED or (not only_terminal and phase == "HT"):
            prepared.append((row, identity, names, None))
        elif not only_terminal and (sample := _sample(row, identity, names, received)) is not None:
            prepared.append((row, identity, names, sample))
    if not prepared or (not path.is_file() and all(entry[-1] is None for entry in prepared)):
        return 0
    counts = dict(automatic_new=0, automatic_settled=0, automatic_errors=0)
    if automatic_clock is not None:
        import live_automatic
    try:
        with closing(sqlite3.connect(prepare_trusted_runtime_database_path(path), timeout=.075)) as conn, conn:
            conn.row_factory = sqlite3.Row
            if conn.execute("PRAGMA user_version").fetchone()[0] == 0:
                conn.execute("PRAGMA page_size=4096")
                conn.executescript(_SCHEMA)
            if (conn.execute("PRAGMA user_version").fetchone()[0] != 1
                    or conn.execute("PRAGMA page_size").fetchone()[0] != 4096):
                return 0
            conn.execute(f"PRAGMA max_page_count={MAX_PAGES}")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if not only_terminal:
                conn.execute(_XG_SCHEMA)
                conn.execute(_PAIR_SCHEMA)
                conn.execute(corner_profile.SCHEMA)
            if automatic_clock is not None:
                conn.execute(live_automatic.SCHEMA)
            active = automatic_clock is not None or conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_automatic_tips_v1'").fetchone()
            source = ("forecast_stats" if statistics is not None else "forecast_inline") if only_terminal else "ticker"
            written = 0
            for row, identity, names, sample in prepared:
                if sample is None:
                    written += _checkpoint(conn, row, identity, names, received, statistics, source=source,
                                           automatic=counts if active else None)
                elif _store_sample(conn, identity, sample, received):
                    written += 1
                    if automatic_clock is not None and sample[-2]:
                        try:
                            counts["automatic_new"] += live_automatic.capture(conn, row, received, automatic_clock)
                        except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError) as error:
                            counts["automatic_errors"] += 1
                            _LOG.warning("Live selection fixture=%d failed: %s", identity[0], type(error).__name__)
        if report is not None:
            for key, count in counts.items():
                report[key] += count
        return written
    except (sqlite3.Error, OSError, RuntimeArtifactTrustError) as error:
        if report is not None:
            report["automatic_errors"] += 1
        _LOG.warning("Live research archive unavailable: %s", type(error).__name__)
        return 0


def record_live_batch(rows, *, received_at, db_path=None, automatic_clock=None, report=None):
    """Record successful, identity-bound detail packets only; no outbound I/O."""
    return _ingest(rows, received_at, db_path, automatic_clock=automatic_clock, report=report)


def record_terminal_fixture(fixture, received_at, *, statistics=None, db_path=None):
    """Reuse a verified terminal response, never enqueue or revisit a fixture."""
    return bool(_ingest((fixture,), received_at, db_path, only_terminal=True, statistics=statistics))


def settle_extra_time_tips(fixture, received_at):
    """An explicit regulation score can settle automatic tips, never the FT-only study."""
    if _mapping(_mapping(fixture.get("fixture")).get("status")).get("short") in ("AET", "PEN"):
        _ingest((fixture,), received_at, DB_PATH, only_terminal=True)
