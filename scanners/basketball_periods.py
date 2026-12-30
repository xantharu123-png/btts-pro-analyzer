"""Research-only basketball periods. Never change a model's result payload or clock."""
from contextlib import closing
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import sqlite3


class PeriodFinal(dict):
    """Transient companion. Only the unchanged final is serialized in result history."""
    __slots__ = ("evidence",)


def _number(value):
    if type(value) is int or (type(value) is float and value.is_integer()):
        if 0 <= value <= 999:
            return int(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,3}", value):
        return int(value)
    raise ValueError("invalid number")


def _line(values):
    if not isinstance(values, list) or not 4 <= len(values) <= 13:
        raise ValueError("incomplete")
    scores = []
    for index, item in enumerate(values, 1):
        if isinstance(item, dict):
            if _number(item.get("period")) != index:
                raise ValueError("period sequence")
            if "periodType" in item and item["periodType"] != ("REGULAR" if index <= 4 else "OVERTIME"):
                raise ValueError("period type")
            numbers = {_number(item[key]) for key in ("value", "score", "displayValue") if key in item}
            if len(numbers) != 1:
                raise ValueError("conflicting score")
            scores.append(numbers.pop())
        else:
            scores.append(_number(item))
    return scores


def _check(scores, final):
    h = a = 0
    for index, pair in enumerate(scores):
        if index >= 4 and h != a:
            raise ValueError("overtime without draw")
        x, y = pair
        h += _number(x)
        a += _number(y)
    if (h, a) != final or h == a or min(h, a) <= 0:
        raise ValueError("periods disagree with final")


def _sections(status, count=None, pairs=(), total=None):
    return dict(status=status, period_count=count, quarters=list(pairs[:4]),
                overtime=list(pairs[4:]), overtime_total=total)


def _parse(row, home, away, period, detail):
    count = None
    if period is not None:
        count = _number(period)
        if not 4 <= count <= 13:
            raise ValueError("period count")
    if detail is not None:
        if not isinstance(detail, str):
            raise ValueError("invalid detail")
        detail = detail.strip().lower()
        match = re.fullmatch(r"final/(?:([1-9])ot|ot([1-9])?)", detail)
        if match:
            expected = 4 + int(match[1] or match[2] or 1)
            if count is not None and count != expected:
                raise ValueError("contradictory overtime")
            count = expected
        elif detail != "final":
            raise ValueError("unrecognized final detail")
        elif row["source"] == "NBA.com":
            count = 4
    fields = [name for name in ("linescores", "periods", "quarters") if name in home or name in away]
    if not fields:
        return _sections("count_only" if count else "missing", count)
    field, = fields
    points = list(zip(_line(home.get(field)), _line(away.get(field)), strict=True))
    if count is not None and len(points) != count:
        raise ValueError("period count disagrees")
    _check(points, (row["home_score"], row["away_score"]))
    return _sections("complete", len(points), points)


def with_periods(row, home, away, *, period=None, detail=None):
    result = PeriodFinal(row)
    try:
        result.evidence = _parse(row, home, away, period, detail)
    except (ValueError, TypeError):
        result.evidence = _sections("invalid")
    return result


def check_duplicates(rows):
    """Disagreeing copies in a single provider page cannot be ordered by observation time."""
    seen = {}
    for row in rows:
        prior = seen.setdefault(row["event_id"], row)
        if prior != row or prior.evidence != row.evidence:
            prior.evidence = row.evidence = _sections("invalid")
    return rows


_IDENTITY = ("provider", "event_id", "league", "home_team_id", "away_team_id",
             "home_team", "away_team", "start_time", "home_score", "away_score")
_TABLE = """CREATE TABLE IF NOT EXISTS basketball_periods_v1(
    provider TEXT NOT NULL, event_id TEXT NOT NULL, observed_at TEXT NOT NULL,
    result_at TEXT, payload TEXT NOT NULL, PRIMARY KEY(provider,event_id,observed_at))"""


def _stamp(value):
    if value.tzinfo is None:
        raise ValueError("aware receipt clock required")
    return value.astimezone(timezone.utc).isoformat()


def _insert(db, row, observed, result_at, evidence):
    identity = row["provider"], row["event_id"]
    record = {key: row[key] for key in _IDENTITY}
    record.update(evidence, source=row.get("source", row["provider"]))
    payload = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
    previous = db.execute(
        "SELECT payload FROM basketball_periods_v1 WHERE provider=? AND event_id=? "
        "AND result_at IS ? AND observed_at<=? ORDER BY observed_at DESC LIMIT 1",
        (*identity, result_at, observed),
    ).fetchone()
    if previous:
        if previous[0] == payload:
            return 0
        if record["status"] in {"missing", "count_only"}:
            old = json.loads(previous[0])
            if old["status"] == "complete" and record["period_count"] in (None, old["period_count"]):
                return 0
    return db.execute("INSERT OR IGNORE INTO basketball_periods_v1 VALUES(?,?,?,?,?)",
                      (*identity, observed, result_at, payload)).rowcount


def archive_native(db, row, observed, result_at):
    """Bind each receipt to a single immutable final revision, never just to a score."""
    db.execute(_TABLE)
    _insert(db, row, _stamp(observed), result_at, row.evidence)


def archive_external(path, observed, entries):
    """Separate provider namespace. AOT totals are not scores for a single OT period."""
    stamp = _stamp(observed)
    count = 0
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute(_TABLE)
        for row in entries:
            try:
                if (row["provider"] != "API-Basketball" or row["league"] not in ("NBA", "Euroleague")
                        or not all(isinstance(row[k], str) and row[k].strip() for k in _IDENTITY[:-2])
                        or row["home_team_id"] == row["away_team_id"]
                        or datetime.fromisoformat(row["start_time"]) >= observed):
                    continue
                final = (row["home_score"], row["away_score"])
                if not all(type(v) is int and v > 0 for v in final):
                    continue
                pairs, ot = row["quarters"], row["overtime_total"]
                if len(pairs) != 4:
                    continue
                _check([*pairs, ot] if ot is not None else pairs, final)
                evidence = _sections("complete", 4 if ot is None else None, pairs, ot)
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
            count += _insert(db, row, stamp, None, evidence)
    return count


def read_periods(path, as_of):
    """Research view by source/event as known at cutoff, without cross-feed deduplication."""
    stamp = _stamp(as_of)
    if not Path(path).is_file():
        return []
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "basketball_periods_v1" not in tables:
            return []
        # Native rows expire with a corrected/withdrawn final. An external
        # observation never supplies a missing native result or its time.
        binding = """OR p.result_at = (
            SELECT MAX(h.observed_at) FROM history_result_revisions h
            WHERE h.provider=p.provider AND h.event_id=p.event_id AND h.observed_at<=:stamp
        )""" if "history_result_revisions" in tables else ""
        rows = db.execute(f"""
            SELECT p.observed_at,p.payload FROM basketball_periods_v1 p
            WHERE p.observed_at<=:stamp AND (p.result_at IS NULL {binding})
            AND p.observed_at=(
                SELECT MAX(q.observed_at) FROM basketball_periods_v1 q
                WHERE q.provider=p.provider AND q.event_id=p.event_id AND q.observed_at<=:stamp
            ) ORDER BY p.provider,p.event_id""", {"stamp": stamp})
        results = []
        for at, payload in rows:
            try:
                record = json.loads(payload)
                if not isinstance(record, dict) or any(k not in record for k in _IDENTITY):
                    raise ValueError("shape")
                if record["status"] == "complete":
                    points = record["quarters"]
                    extra = record["overtime"]
                    total = record["overtime_total"]
                    if len(points) != 4 or (total is not None and extra):
                        raise ValueError("scope")
                    if record["period_count"] != (None if total is not None else 4+len(extra)):
                        raise ValueError("period count")
                    _check([*points, total] if total is not None else [*points, *extra],
                           (record["home_score"], record["away_score"]))
                elif (record["status"] not in {"count_only", "missing", "invalid"}
                      or record["quarters"] or record["overtime"] or record["overtime_total"] is not None):
                    raise ValueError("invalid status")
                results.append(dict(record, observed_at=at))
            except (TypeError, ValueError, KeyError, OverflowError):
                logging.getLogger(__name__).warning("Invalid basketball period receipt, skipped")
        return results
