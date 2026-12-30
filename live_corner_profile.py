"""Team corner exposure, reconstructed only from adjacent, verified live observations."""
from contextlib import closing
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path
import sqlite3


FIELDS = ("crosses", "blocked shots", "attacks", "dangerous attacks")
_EXTRA = ("crosses", "blocked", "attacks", "dangerous_attacks")
_METRICS = ("shots", "target", *_EXTRA)
_SIDES = ("home", "away")
SCHEMA = """
CREATE TABLE IF NOT EXISTS live_attack_v1 (
    fixture_id INTEGER NOT NULL, phase TEXT NOT NULL, minute INTEGER NOT NULL, extra INTEGER NOT NULL,
    home_crosses INTEGER, away_crosses INTEGER, home_blocked INTEGER, away_blocked INTEGER,
    home_attacks INTEGER, away_attacks INTEGER, home_dangerous_attacks INTEGER, away_dangerous_attacks INTEGER,
    attack_revised_at TEXT,
    PRIMARY KEY(fixture_id,phase,minute,extra),
    FOREIGN KEY(fixture_id,phase,minute,extra) REFERENCES live_samples(fixture_id,phase,minute,extra)
) WITHOUT ROWID
"""


def record(conn, clock, values, *, repeat_at=None):
    """Never fill or overwrite a past clock. Optional corrections affect only the extra counters."""
    if repeat_at is None:
        if any(v is not None for v in values):
            conn.execute("INSERT INTO live_attack_v1 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)", (*clock, *values))
        return
    where = "fixture_id=? AND phase=? AND minute=? AND extra=? AND attack_revised_at IS NULL"
    old = conn.execute("SELECT * FROM live_attack_v1 WHERE " + where, clock).fetchone()
    if old is not None and tuple(old)[4:-1] != values:
        conn.execute("UPDATE live_attack_v1 SET attack_revised_at=? WHERE " + where, (repeat_at, *clock))


def _consistent(fixture, samples):
    # Reject a rollback anywhere: otherwise the same corner can count twice.
    for side in _SIDES:
        for fact in ("goals", "corners"):
            key = f"{side}_{fact}"
            final = fixture[f"final_{side}" + ("_corners" if fact == "corners" else "")]
            if type(final) is not int or final < 0:
                return False
            known = 0
            for row in samples:
                value = row[key]
                if value is not None:
                    if type(value) is not int or not known <= value <= final:
                        return False
                    known = value
    return True


def _minutes(a, b):
    if (not isinstance(a["regime"], str) or len(a["regime"]) != 64 or a["regime"] != b["regime"]
            or a["phase"] != b["phase"] or a["phase"] not in ("1H", "2H")
            or any(a[side + "_goals"] != b[side + "_goals"] for side in _SIDES)
            or any(row[side + "_red"] != 0 or row[side + "_corners"] is None
                   for row in (a, b) for side in _SIDES)):
        return 0
    elapsed = b["minute"] + b["extra"] - a["minute"] - a["extra"]
    seconds = (datetime.fromisoformat(b["observed_at"]) - datetime.fromisoformat(a["observed_at"])).total_seconds()
    # Whole-minute rounding can explain at most one minute's difference.
    return elapsed if 1 <= elapsed <= 3 and 0 < seconds <= 150 and seconds >= 60 * (elapsed - 1) else 0


def _aggregate(out, a, b, side, other, minutes):
    out["minutes"] += minutes
    out["corners"] += b[side + "_corners"] - a[side + "_corners"]
    out["corners_against"] += b[other + "_corners"] - a[other + "_corners"]
    for key in _METRICS:
        column = f"{side}_{key}"
        start, end = a.get(column), b.get(column)
        if start is None or end is None or end < start:
            continue
        if key in ("target", "blocked"):
            shots = side + "_shots"
            if (a[shots] is None or b[shots] is None or start > a[shots]
                    or end > b[shots] or end - start > b[shots] - a[shots]):
                continue
        out[key] = (out[key] or 0) + end - start
        out[key + "_minutes"] += minutes


def _new(league, team, state):
    return dict(league_id=league, team_id=team, state=state, games=0, minutes=0, corners=0, corners_against=0,
                **dict.fromkeys(_METRICS), **{k + "_minutes": 0 for k in _METRICS})


def report(db_path, *, as_of, on_interval=None):
    """Read confirmed FT games known strictly before as_of. Never bridge gaps.

    Optional observer receives (fixture, minutes, home goal difference,
    home corner gain, away corner gain) once per verified interval.
    """
    if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("as_of must have a timezone")
    cutoff = as_of.astimezone(timezone.utc).isoformat(timespec="microseconds")
    path = Path(db_path)
    if not path.is_file():
        return {"fixtures": 0, "intervals": 0, "rows": []}
    groups = {}
    fixtures = intervals = 0
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("unsupported live archive")
        extra = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_attack_v1'").fetchone()
        query = "SELECT * FROM live_samples "
        if extra:
            query += "LEFT JOIN live_attack_v1 USING(fixture_id,phase,minute,extra) "
        query += "WHERE fixture_id=? AND observed_at<? ORDER BY phase,minute,extra"
        for f in conn.execute("""
            SELECT * FROM fixtures
            WHERE result_at < :cut AND corners_at < :cut
              AND (result_conflict=0 OR result_conflict_at >= :cut)
              AND (corner_conflict=0 OR corner_conflict_at >= :cut)
        """, {"cut": cutoff}):
            samples = [dict(row) for row in conn.execute(query, (f["id"], f["result_at"]))]
            if len(samples) < 2 or not _consistent(f, samples):
                continue
            high = {}
            for row in samples:
                if row["revised"] and (not row["revised_at"] or row["revised_at"] < cutoff):
                    row["regime"] = None  # retain the boundary, do not bridge the correction
                if row.get("attack_revised_at") and row["attack_revised_at"] < cutoff:
                    for key in _EXTRA:
                        for side in _SIDES:
                            row[side + "_" + key] = None
                # A corrected cumulative counter must not be credited a second time.
                for side in _SIDES:
                    for metric in _METRICS:
                        name = side + "_" + metric
                        value = row.get(name)
                        if value is not None:
                            if type(value) is not int or value < high.get(name, 0):
                                row[name] = None
                            else:
                                high[name] = value
            seen = set()
            for a, b in pairwise(samples):
                minutes = _minutes(a, b)
                if not minutes:
                    continue
                intervals += 1
                if on_interval is not None:
                    on_interval(f, minutes, a["home_goals"] - a["away_goals"],
                                b["home_corners"] - a["home_corners"],
                                b["away_corners"] - a["away_corners"])
                for side, other in (("home", "away"), ("away", "home")):
                    lead = a[side + "_goals"] - a[other + "_goals"]
                    state = "leading" if lead > 0 else "trailing" if lead < 0 else "level"
                    key = (f["league"], f[side + "_id"], state)
                    if key not in groups:
                        groups[key] = _new(*key)
                    if key not in seen:
                        groups[key]["games"] += 1
                        seen.add(key)
                    _aggregate(groups[key], a, b, side, other, minutes)
            fixtures += int(bool(seen))
    return {"fixtures": fixtures, "intervals": intervals, "rows": [groups[k] for k in sorted(groups)]}
