"""Prospective corner tempo: replay ordinary packets, never poll the provider."""

from contextlib import closing
from datetime import timedelta
import sqlite3

import pytest

from corner_tempo_profiles import load_profiles, variants
from live_corner_profile import report
from live_stat_archive import record_live_batch, record_terminal_fixture
from tests.test_live_corner_profile import _row
from tests.test_live_stat_archive import START

AS_OF = START + timedelta(days=1)
INPUTS = tuple(range(12)) + (4., 5., 6., 7., 3., 4., 8., 9.) + (0,) * 13


def _game(path, fid, home, away, *, league=39, season=2026, start=START,
          lead=1, gain=(1, 1), length=2, confirmed=None, revise=False):
    def packet(minute, corners, phase="2H"):
        goals = (7,) if lead > 0 else (8,) if lead < 0 else ()
        row = _row(minute, corners, goals, phase=phase)
        row["fixture"].update(id=fid, date=start.isoformat(), timestamp=int(start.timestamp()))
        row["league"].update(id=league, season=season)
        row["teams"]["home"]["id"], row["teams"]["away"]["id"] = home, away
        for part in row["events"] + row["statistics"]:
            part["team"]["id"] = home if part["team"]["id"] == 7 else away
        return row

    for minute, corners, offset in [
        (50, (2, 2), 66), (50 + length, (2 + gain[0], 2 + gain[1]), 68)
    ]:
        stamp = start + timedelta(minutes=offset)
        assert record_live_batch([packet(minute, corners)], received_at=stamp, db_path=path)
    if revise:
        assert record_live_batch([packet(50 + length, (6, 6))],
                                 received_at=stamp + timedelta(seconds=10), db_path=path)
    assert record_terminal_fixture(packet(90, (7, 7), "FT"),
                                   confirmed or start + timedelta(hours=2), db_path=path)


def test_interval_observer_sees_only_verified_deltas_inside_report(tmp_path):
    path = tmp_path / "live.db"
    _game(path, 1, 7, 8, lead=-1, gain=(0, 2))
    _game(path, 2, 9, 10, revise=True)
    seen = []
    result = report(path, as_of=AS_OF, on_interval=lambda f, *obs: seen.append((f["id"], *obs)))
    assert result == report(path, as_of=AS_OF)
    assert seen == [(1, 2, -1, 0, 2)]


def test_two_teams_four_season_fields_weighted_against_90_other_features_unchanged(tmp_path):
    path = tmp_path / "live.db"
    _game(path, 1, 7, 9)  # Team 7 leading two minutes, +1 each
    _game(path, 2, 10, 8)  # Team 8 trailing two minutes, +1 each
    _game(path, 3, 11, 7, length=3, gain=(1, 0), start=START - timedelta(days=7))
    # Reference consists solely of this game in another trained division.
    # Leading side scored 3, trailing 1 => factors 2/3 and 2.
    _game(path, 4, 12, 13, league=40, lead=-1, gain=(1, 3))
    _game(path, 5, 14, 15, league=999, gain=(4, 1))
    _game(path, 6, 7, 8, lead=0, gain=(4, 1))
    _game(path, 7, 7, 8, league=40, gain=(4, 1))
    _game(path, 8, 7, 8, season=2025, gain=(4, 1), start=START - timedelta(days=365))
    profiles = load_profiles(path, as_of=AS_OF)
    raw, state = variants(profiles, INPUTS, league=39, season=2026, home=7, away=8)
    assert raw[12:18] == pytest.approx((450/95, 630/95, 6., 7., 360/92, 450/92))
    assert state[12:18] == pytest.approx((420/95, 690/95, 6., 7., 450/92, 420/92))
    for x in raw, state:
        assert isinstance(x, tuple)
        assert x[:12] == INPUTS[:12] and x[18:] == INPUTS[18:]
    # Reuse the same snapshot, including when both teams previously met.
    second, _ = variants(profiles, INPUTS, league=39, season=2026, home=7, away=9)
    assert second[16:18] == pytest.approx((360/92, 450/92))


@pytest.mark.parametrize("missing", [
    "home", "away", "season", "league", "level", "revised", "today_zurich",
    "at_deadline", "reference", "leading_rate", "trailing_rate",
])
def test_no_pair_if_either_team_or_independent_reference_is_missing(tmp_path, missing):
    path = tmp_path / "live.db"
    if missing != "home":
        _game(path, 1, 7, 9)
    if missing != "away":
        _game(path, 2, 10, 8, season=None if missing == "season" else 2026,
              league=40 if missing == "league" else 39, lead=0 if missing == "level" else 1,
              revise=missing == "revised", confirmed=AS_OF if missing == "at_deadline" else None,
              start=START + timedelta(hours=4) if missing == "today_zurich" else START)
    if missing != "reference":
        _game(path, 3, 11, 12, gain=(int(missing != "leading_rate"), int(missing != "trailing_rate")))
    profiles = load_profiles(path, as_of=AS_OF)
    assert variants(profiles, INPUTS, league=39, season=2026, home=7, away=8) is None


def test_missing_archive_and_naive_deadline_do_not_create_a_file(tmp_path):
    path = tmp_path / "not-recorded.db"
    with pytest.raises(ValueError):
        load_profiles(path, as_of=START.replace(tzinfo=None))
    assert not load_profiles(path, as_of=AS_OF)
    assert not path.exists()


def test_snapshot_before_corner_confirmation_or_after_conflict_is_ineligible(tmp_path):
    path = tmp_path / "live.db"
    _game(path, 1, 7, 8)
    _game(path, 2, 9, 10)
    # The fixture had an early result, but its corner count arrived later.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE fixtures SET corners_at=?, corner_conflict=1, corner_conflict_at=? WHERE id=1",
                   (AS_OF.isoformat(timespec="microseconds"),
                    (AS_OF + timedelta(seconds=2)).isoformat(timespec="microseconds")))
    def pair(offset):
        snapshot = load_profiles(path, as_of=AS_OF + timedelta(seconds=offset))
        return variants(snapshot, INPUTS, league=39, season=2026, home=7, away=8)
    assert pair(0) is None
    assert pair(1) is not None
    assert pair(2) is not None
    assert pair(3) is None


@pytest.mark.parametrize("col,value", [
    ("away_id", 9), ("home_id", 0),
    ("corners_at", "2026-12-06T18:00:00.000000-01:00"),
    ("result_at", "2026-12-06T18:00:00.000000-01:00"),
])
def test_ambiguous_or_late_reference_cannot_normalise_any_pair(tmp_path, col, value):
    path = tmp_path / "live.db"
    _game(path, 1, 7, 8)
    _game(path, 2, 9, 10)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE fixtures SET {col}=? WHERE id=2", (value,))
    profiles = load_profiles(path, as_of=AS_OF)
    assert variants(profiles, INPUTS, league=39, season=2026, home=7, away=8) is None


def test_require_distinct_real_teams_and_complete_finite_v1_features(tmp_path):
    path = tmp_path / "live.db"
    _game(path, 1, 7, 8)
    _game(path, 2, 9, 10)
    profiles = load_profiles(path, as_of=AS_OF)
    assert variants(profiles, INPUTS, league=39, season=2026, home=7, away=7) is None
    for values in (INPUTS[:-1], INPUTS[:-1] + (float("nan"),)):
        assert variants(profiles, values, league=39, season=2026, home=7, away=8) is None
