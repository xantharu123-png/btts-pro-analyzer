"""The background reader never discovers fixtures or initializes the shadow ledger."""
from contextlib import closing
from datetime import datetime, timezone
import sqlite3

import pytest

from live_football_schedule import ScheduledFixture, scheduled_fixtures


def _schedule(path, rows):
    with closing(sqlite3.connect(path)) as db:
        db.execute("""CREATE TABLE shadow_fixtures (
            fixture_id INTEGER PRIMARY KEY, zurich_date TEXT, league_id INTEGER,
            season INTEGER, home_team TEXT, away_team TEXT, kickoff TEXT, evaluated INTEGER)""")
        db.executemany("INSERT INTO shadow_fixtures VALUES (?, ?, ?, 2026, ?, ?, ?, ?)", rows)
        db.commit()


def test_reads_both_zurich_days_across_midnight_without_prediction_filter(tmp_path):
    path = tmp_path / "Spielplan #1.db"
    now = datetime(2026, 7, 15, 22, 24, tzinfo=timezone.utc)  # 16. Juli, 00:24
    _schedule(path, [
        (10, "2026-07-16", 39, "A", "B", "2026-07-16T00:00:00+02:00", 0),
        (20, "2026-07-15", 78, "C", "D", "2026-07-15T21:00:00+00:00", 1),
        (30, "2026-07-14", 39, "E", "F", "2026-07-14T21:30:00+00:00", 1),
        (40, "2026-07-17", 39, "G", "H", "2026-07-17T14:00:00+00:00", 0),
    ])
    before = path.read_bytes()
    assert scheduled_fixtures(now, db_path=path) == (
        ScheduledFixture(20, now.replace(hour=21, minute=0), 78, None, None, "C", "D"),
        ScheduledFixture(10, now.replace(minute=0), 39, None, None, "A", "B"),
    )
    assert path.read_bytes() == before


def test_rejects_bad_identities_times_and_unsupported_leagues_per_fixture(tmp_path):
    path = tmp_path / "shadow_clv.db"
    now = datetime(2026, 12, 26, 18, tzinfo=timezone.utc)
    day, stamp = now.date().isoformat(), now.isoformat()
    _schedule(path, [
        (-1, day, 39, "A", "B", stamp, 0),
        (1, day, 999999, "C", "D", stamp, 0),
        (2, day, 39, "", "B", stamp, 0),
        (3, day, 39, "A", "A", stamp, 0),
        (4, day, 39, "A", "B", "n/a", 0),
        (5, day, 39, "A", "B", stamp[:19], 0),
        (6, day, 39, "A", "B", "2026-12-26T23:30:00+00:00", 0),
        (7, day, 39, "A", "B", stamp, 1),
    ])
    assert scheduled_fixtures(now, db_path=path) == (
        ScheduledFixture(7, now, 39, None, None, "A", "B"),
    )
    with pytest.raises(ValueError):
        scheduled_fixtures(now.replace(tzinfo=None), db_path=path)


def test_missing_ledger_is_not_created_or_treated_as_an_empty_matchday(tmp_path):
    path = tmp_path / "shadow_clv.db"
    with pytest.raises(sqlite3.Error):
        scheduled_fixtures(datetime.now(timezone.utc), db_path=path)
    assert not path.exists()


def test_oversized_schedule_never_returns_an_arbitrary_partial_batch(tmp_path, monkeypatch):
    path = tmp_path / "shadow_clv.db"
    now = datetime(2026, 12, 26, 18, tzinfo=timezone.utc)
    _schedule(path, [(n, "2026-12-26", 39, "A", "B", now.isoformat(), 0) for n in (1, 2)])
    monkeypatch.setattr("live_football_schedule._MAX_FIXTURES", 1)
    with pytest.raises(sqlite3.DataError):
        scheduled_fixtures(now, db_path=path)
