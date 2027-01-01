"""Read-only coverage of real live windows; never scores or qualifies a model."""

import argparse
from collections import deque
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import stat
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from football_event_stats import coverage as event_coverage  # noqa: E402
from live_stat_archive import DB_PATH, MAX_FIXTURES, MAX_PAGES, MAX_SAMPLES_PER_FIXTURE, _utc  # noqa: E402


_BRANCHES = ("goals", "goals_without_xg", "corners")
_ANCHORS = ((30, 34), (60, 64), (75, 79))
_COUNTS = ("fixtures_with_complete_counters", "complete_samples", "fixtures_with_verified_result",
           "eligible_fixtures", "eligible_fixtures_with_result")
_FIVE, _TEN = timedelta(minutes=5), timedelta(minutes=10)
_MAX_RECEIPT_GAP = timedelta(seconds=150)
_TERMINAL_SOURCES = {"ticker", "forecast_inline", "forecast_stats"}


def _known(values):
    return all(type(value) is int and value >= 0 for value in values)


def _counters(row, *, corners):
    if corners:
        values = (row["home_corners"], row["away_corners"])
        return values if _known(values) else None
    total = (row["home_shots"], row["away_shots"])
    on = (row["home_target"], row["away_target"])
    if not _known(total + on) or any(y > x for x, y in zip(total, on)):
        return None
    return total + on + tuple(x - y for x, y in zip(total, on))


def _regime(row):
    score = (row["home_goals"], row["away_goals"], row["home_red"], row["away_red"])
    digest = row["regime"]
    if not isinstance(digest, str) or len(digest) != 64 or not _known(score):
        return None
    return (row["phase"], digest, *score)


def _plausible_clock(minutes, observed):
    # Whole-minute rounding grants one minute, once, to the compared span.
    return timedelta(minutes=minutes - 1) <= observed


def _eligible_anchors(samples, *, corners, without_xg=False):
    anchors, suffix = {}, deque()
    for row in samples:
        minute = row["minute"]
        received = _utc(row["observed_at"])
        values = _counters(row, corners=corners)
        regime = _regime(row)
        regular_clock = (row["phase"] == "1H" and 0 <= minute < 45 or
                         row["phase"] == "2H" and 45 <= minute < 90)
        if (received is None or values is None or regime is None
                or not regular_clock or row["extra"] != 0 or row["revised"] != 0):
            suffix.clear()
            continue
        if suffix:
            prior_minute, prior_seen, prior_values, prior_regime = suffix[-1]
            if (regime != prior_regime
                    or not 0 < minute - prior_minute <= 2
                    or not timedelta(0) < received - prior_seen <= _MAX_RECEIPT_GAP
                    or not _plausible_clock(minute - prior_minute, received - prior_seen)
                    or any(new < old for old, new in zip(prior_values, values))):
                suffix.clear()
        while suffix and (minute - suffix[0][0] > 10 or received - suffix[0][1] > _TEN):
            suffix.popleft()
        for start, end in _ANCHORS:
            if (start <= minute <= end and start not in anchors
                    and (not without_xg or row["has_xg"] == 0)
                    and any(minute - old_minute >= 5 and received - old_seen >= _FIVE
                            and _plausible_clock(minute - old_minute, received - old_seen)
                            for old_minute, old_seen, _, _ in suffix)):
                count = values if corners else (row["home_goals"], row["away_goals"])
                anchors[start] = (received, count)
        suffix.append((minute, received, values, regime))
    return anchors.values()


def _verified_result(fixture, *, corners):
    if fixture["result_conflict"] != 0:
        return None
    if corners:
        if fixture["corner_conflict"] != 0:
            return None
        stamp = _utc(fixture["corners_at"])
        count = (fixture["final_home_corners"], fixture["final_away_corners"])
    else:
        stamp = _utc(fixture["result_at"])
        count = (fixture["final_home"], fixture["final_away"])
    return (stamp, count) if stamp is not None and _known(count) else None


def _add_fixture(report, fixture, samples):
    xg = any(row["has_xg"] == 1 for row in samples)
    no_xg = any(row["has_xg"] == 0 for row in samples)
    report["fixtures_observed"] += 1
    report["fixtures_with_xg"] += xg
    report["fixtures_without_xg"] += no_xg
    report["samples"] += len(samples)
    # Raw viewing coverage only. Reaching a checkpoint does not prove a
    # continuous 5–10 minute window, a valid counter or a final result.
    windows = report["windows"]
    windows["max_samples_per_fixture"] = max(windows["max_samples_per_fixture"], len(samples))
    windows["before_minute_30_only"] += all(row["minute"] < _ANCHORS[0][0] for row in samples)
    checkpoints = [row for row in samples if row["extra"] == 0 and any(
        start <= row["minute"] <= end for start, end in _ANCHORS)]
    windows["fixtures_at_checkpoint"] += bool(checkpoints)
    windows["fixtures_at_checkpoint_without_xg"] += any(row["has_xg"] == 0 for row in checkpoints)
    for name in _BRANCHES:
        corners = name == "corners"
        without_xg = name == "goals_without_xg"
        if without_xg and not no_xg:
            continue
        branch = report[name]
        complete = sum(
            _counters(row, corners=corners) is not None for row in samples if not without_xg or row["has_xg"] == 0)
        branch["complete_samples"] += complete
        branch["fixtures_with_complete_counters"] += bool(complete)
        result = _verified_result(fixture, corners=corners)
        branch["fixtures_with_verified_result"] += result is not None
        if result is not None and not without_xg:
            sources = report["corner_result_sources" if corners else "goal_result_sources"]
            source = fixture["corners_source" if corners else "result_source"]
            key = source if source in _TERMINAL_SOURCES else "unknown"
            sources[key] = sources.get(key, 0) + 1
        anchors = _eligible_anchors(samples, corners=corners, without_xg=without_xg)
        branch["eligible_fixtures"] += bool(anchors)
        if result is not None:
            end_stamp, end_values = result
            branch["eligible_fixtures_with_result"] += any(
                end_stamp > seen and all(final >= live for final, live in zip(end_values, count))
                for seen, count in anchors)


def _report(path):
    report = dict(archive_exists=False, pages=0, first_sample_at=None, last_sample_at=None,
                  goal_result_sources={}, corner_result_sources={}, event_stats=event_coverage(),
                  windows=dict(before_minute_30_only=0, fixtures_at_checkpoint=0,
                               fixtures_at_checkpoint_without_xg=0, max_samples_per_fixture=0),
                  fixtures_observed=0, fixtures_with_xg=0, fixtures_without_xg=0, samples=0,
                  caps=dict(fixtures=MAX_FIXTURES, samples_per_fixture=MAX_SAMPLES_PER_FIXTURE, pages=MAX_PAGES),
                  **{name: dict.fromkeys(_COUNTS, 0) for name in _BRANCHES})
    try:
        info = path.stat()
    except FileNotFoundError:
        return report
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("archive path is not a regular file")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("BEGIN")  # Keep both tables at the same committed database revision.
        if (conn.execute("PRAGMA user_version").fetchone()[0] != 1
                or conn.execute("PRAGMA page_size").fetchone()[0] != 4096):
            raise ValueError("unsupported live archive schema")
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        if pages > MAX_PAGES:
            raise ValueError("archive page limit exceeded")
        first, last = conn.execute("SELECT MIN(observed_at),MAX(observed_at) FROM live_samples").fetchone()
        report.update(archive_exists=True, pages=pages, first_sample_at=first, last_sample_at=last)
        fixtures = conn.execute("""
            SELECT id,result_at,final_home,final_away,result_conflict,result_source,
                   corners_at,final_home_corners,final_away_corners,corner_conflict,corners_source
            FROM fixtures LIMIT ?
        """, (MAX_FIXTURES + 1,)).fetchall()
        if len(fixtures) > MAX_FIXTURES:
            raise ValueError("archive fixture limit exceeded")
        report["event_stats"] = event_coverage(conn)
        sample_query = """
            SELECT phase,minute,extra,observed_at,home_goals,away_goals,home_shots,away_shots,
                   home_target,away_target,home_corners,away_corners,home_red,away_red,regime,has_xg,revised
            FROM live_samples WHERE fixture_id=? ORDER BY phase,minute,extra LIMIT ?
        """
        # Validate this half of the schema even for an archive with zero fixtures.
        conn.execute(sample_query, (None, 0)).fetchall()
        for fixture in fixtures:
            samples = conn.execute(sample_query, (fixture["id"], MAX_SAMPLES_PER_FIXTURE + 1)).fetchall()
            if len(samples) > MAX_SAMPLES_PER_FIXTURE:
                raise ValueError("archive sample limit exceeded")
            if samples:
                _add_fixture(report, fixture, samples)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, default=DB_PATH)
    args = parser.parse_args()
    try:
        report = _report(args.db_path)
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
