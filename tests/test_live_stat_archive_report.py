from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from live_stat_archive import record_live_batch
from test_live_stat_archive import START, packet


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "live_stat_archive_report.py"
STATS = ((7, 3, 3), (4, 0, 2))


def _cli(path):
    return subprocess.run([sys.executable, "-B", str(SCRIPT), "--db-path", str(path)],
                          capture_output=True, text=True, timeout=10, check=False)


def _report(path):
    result = _cli(path)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _add(path, fixture, minute, *, elapsed=None, stats=STATS, xg=False, phase="1H", score=(0, 0), events=()):
    row = packet(minute, phase, stats=stats, score=score)
    row["fixture"]["id"] = fixture
    row["events"] = list(events)
    if xg:
        for group in row["statistics"]:
            group["statistics"].append({"type": "expected_goals", "value": 0.3})
    stamp = START + timedelta(minutes=minute if elapsed is None else elapsed)
    assert record_live_batch([row], received_at=stamp, db_path=path) == 1


def test_missing_database_reports_zero_without_creating_any_files(tmp_path):
    path = tmp_path / "unknown" / "stats.db"
    report = _report(path)
    assert (report["fixtures_observed"], report["samples"], report["goals"]["eligible_fixtures"]) == (0, 0, 0)
    assert (report["archive_exists"], report["pages"], report["first_sample_at"], report["last_sample_at"]) == (
        False, 0, None, None)
    assert list(tmp_path.iterdir()) == []


def test_incompatible_database_fails_instead_of_reporting_no_coverage(tmp_path):
    path = tmp_path / "foreign.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("CREATE TABLE unrelated (id INTEGER); PRAGMA user_version=1;")
    before = path.read_bytes()
    result = _cli(path)
    assert result.returncode != 0 and not result.stdout
    assert path.read_bytes() == before


def test_distinguish_early_viewing_from_broken_windows_and_xg_coverage(tmp_path):
    path = tmp_path / "stats.db"
    _add(path, 501, 16)
    _add(path, 502, 30)
    for minute in range(55, 61):
        _add(path, 503, minute, phase="2H", elapsed=minute + 15, xg=True)
    report = _report(path)
    assert report["windows"] == {
        "before_minute_30_only": 1, "fixtures_at_checkpoint": 2,
        "fixtures_at_checkpoint_without_xg": 1, "max_samples_per_fixture": 6,
    }
    assert report["goals_without_xg"]["eligible_fixtures"] == 0
    assert report["corners"]["eligible_fixtures"] == 1


def test_readiness_requires_usable_window_and_distinguishes_missing_results(tmp_path):
    path = tmp_path / "stats.db"
    for minute in range(25, 31):
        _add(path, 501, minute, xg=minute < 30)
        _add(path, 502, minute, stats=((None, 0, 3), (4, 0, 2)))
    for minute in (25, 30):
        _add(path, 503, minute)
    _add(path, 501, 90, elapsed=110, phase="FT", score=(2, 0), stats=((10, 5, None), (8, 0, 3)))
    _add(path, 503, 90, elapsed=110, phase="FT", score=(3, 1))
    before = path.read_bytes()
    report = _report(path)
    assert report["archive_exists"] and report["pages"] > 0
    assert report["first_sample_at"] == "2026-12-05T19:25:00.000000+00:00"
    assert report["last_sample_at"] == "2026-12-05T19:30:00.000000+00:00"
    assert report["goal_result_sources"] == {"ticker": 2}
    assert report["corner_result_sources"] == {"ticker": 1}
    assert (report["fixtures_observed"], report["fixtures_with_xg"], report["fixtures_without_xg"]) == (3, 1, 3)
    assert report["samples"] == 14
    assert report["goals"] == {
        "fixtures_with_complete_counters": 2, "complete_samples": 8, "fixtures_with_verified_result": 2,
        "eligible_fixtures": 1, "eligible_fixtures_with_result": 1,
    }
    assert report["goals_without_xg"] == {**report["goals"], "complete_samples": 3}
    assert report["corners"] == {
        "fixtures_with_complete_counters": 3, "complete_samples": 14, "fixtures_with_verified_result": 1,
        "eligible_fixtures": 2, "eligible_fixtures_with_result": 0,
    }
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("problem,goal_ok,corner_ok", [
    ("wall_gap", 0, 0), ("clock_gap", 0, 0), ("short_wall", 0, 0), ("clock_jump", 0, 0), ("anchor_jump", 0, 0),
    ("revision", 0, 0), ("unknown_regime", 0, 0), ("other_shots_reverse", 0, 1), ("outside_anchor", 0, 0),
])
def test_intermediate_history_must_be_verified_not_just_matching_endpoints(tmp_path, problem, goal_ok, corner_ok):
    path = tmp_path / "stats.db"
    minutes = {
        "clock_gap": (25, 26, 29, 30), "clock_jump": (25, 26, 28, 29, 30),
        "anchor_jump": (25, 27, 29, 31, 33), "outside_anchor": range(20, 26),
    }.get(problem, range(25, 31))
    for minute in minutes:
        observed = (minute + 3 if problem == "wall_gap" and minute > 27 else
                    30 + (minute - 25) / 2 if problem == "short_wall" else minute)
        if problem == "clock_jump":
            observed = {28: 26.5, 29: 28.5}.get(minute, minute)
        elif problem == "anchor_jump":
            observed = 40 + (minute - 25) * 0.625
        # The third shot on target catches up with total shots without a matching total-shot increment.
        stats = ((7, 4, 3), (4, 0, 2)) if problem == "other_shots_reverse" and minute >= 28 else STATS
        events = [None] if problem == "unknown_regime" and minute == 28 else []
        _add(path, 501, minute, elapsed=observed, stats=stats, events=events)
        if problem == "revision" and minute == 28:
            _add(path, 501, minute, elapsed=observed + 0.25, stats=((8, 3, 4), (4, 0, 3)))
    report = _report(path)
    assert report["goals"]["eligible_fixtures"] == goal_ok
    assert report["corners"]["eligible_fixtures"] == corner_ok


@pytest.mark.parametrize("conflict,goals_labeled", [(True, 0), (False, 1)])
def test_conflicting_or_lower_terminal_counter_never_supplies_anchor_label(tmp_path, conflict, goals_labeled):
    path = tmp_path / "stats.db"
    for minute in range(55, 61):
        _add(path, 501, minute, elapsed=minute + 16, phase="2H")
    _add(path, 501, 90, elapsed=110, phase="FT", score=(1, 0), stats=((8, 3, 2), (4, 0, 2)))
    if conflict:
        _add(path, 501, 90, elapsed=111, phase="FT", score=(2, 0), stats=((8, 3, 2), (4, 0, 2)))
    report = _report(path)
    for branch in ("goals", "corners"):
        assert report[branch]["eligible_fixtures"] == 1
    assert report["goals"]["eligible_fixtures_with_result"] == goals_labeled
    assert report["corners"]["eligible_fixtures_with_result"] == 0
