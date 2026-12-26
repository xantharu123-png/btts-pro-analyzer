"""As-of player receipts (isolated synthetic database, no provider calls)."""

from datetime import timedelta

import pytest

from context_models.dataset import _reader
from context_observations import append_observation_batch
from context_sources.football import _appearance_records
from context_training_helpers import NOW, detail
from football_week_exposure import load_exposure

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
START = NOW - 7 * DAY


def _put(path, game, received, *, partial=False):
    rows = _appearance_records(game, observed_at=received)
    if partial:
        rows.pop(0)
    append_observation_batch(path, tuple((r, received) for r in rows))


def _read(path):
    with _reader(path) as db:
        return load_exposure(db, NOW - 70 * DAY, NOW + DAY)


def test_real_minutes_revisions_competition_identity_and_cutoff(tmp_path):
    path = tmp_path / "evidence.db"
    game = detail(4, START)
    _put(path, game, START + 2 * HOUR)
    # A second observation is a replacement, never a second appearance.
    revised = detail(4, START, minutes=75)
    _put(path, revised, NOW)
    before = path.stat().st_mtime_ns
    ledger = _read(path)
    assert path.stat().st_mtime_ns == before
    assert ledger.team(4, START, 39, 1, START + HOUR) == {}
    assert ledger.team(4, START, 39, 1, NOW - HOUR)[1] == (True, 60)
    assert ledger.team(4, START, 39, 1, NOW)[1] == (True, 75)
    assert ledger.team(4, START + HOUR, 39, 1, NOW) == {}
    assert ledger.team(4, START, 40, 1, NOW) == {}
    assert ledger.team(4, START, 39, 3, NOW) == {}
    assert ledger.other_minutes(1, 3, NOW, NOW) == 75
    assert ledger.other_minutes(1, 3, NOW, NOW - HOUR) == 60
    assert ledger.other_minutes(1, 1, NOW, NOW) == 0


def test_seven_days_other_teams_cups_and_national_team(tmp_path):
    path = tmp_path / "evidence.db"
    for i, (offset, status, minutes) in enumerate(
        [(-HOUR, "FT", 50), (0 * DAY, "AET", 110), (3 * DAY, "PEN", 120)], 1
    ):
        game = detail(i, START + offset, minutes=minutes)
        game["fixture"]["status"]["short"] = status
        game["league"]["id"] = 900 + i
        _put(path, game, START + offset + 4 * HOUR)
    ledger = _read(path)
    assert ledger.other_minutes(1, 3, NOW, NOW - HOUR) == 230
    assert ledger.other_minutes(1, 3, NOW, NOW - HOUR, weighted=True) == pytest.approx(
        110 / 8 + 120 / 5
    )
    assert ledger.other_minutes(1, 3, NOW, START + DAY) == 110
    assert ledger.team(2, START, 902, 1, NOW)[1] == (True, 110)
    assert ledger.other_minutes(99, 3, NOW, NOW) == 0


@pytest.mark.parametrize("status", ["empty", "partial", "conflict", "rescheduled"])
def test_correction_never_resurrects_old_collection(tmp_path, status):
    path = tmp_path / "evidence.db"
    game = detail(1, START)
    _put(path, game, START + DAY)
    if status == "empty":
        game["players"] = []
    if status == "rescheduled":
        game = detail(1, START - DAY)
    if status == "conflict":
        _put(path, detail(1, START, minutes=80), NOW)
    _put(path, game, NOW, partial=status == "partial")
    ledger = _read(path)
    assert ledger.team(1, START, 39, 1, NOW - HOUR)[1] == (True, 60)
    assert not ledger.team(1, START, 39, 1, NOW)
    expected = None if status in {"partial", "conflict"} else 0
    assert ledger.other_minutes(1, 3, NOW, NOW) == expected


@pytest.mark.parametrize("minutes", [0, None, 22])
def test_preserves_explicit_zero_unknown_and_bench_minutes(tmp_path, minutes):
    path = tmp_path / "evidence.db"
    game = detail(1, START, minutes=minutes)
    game["lineups"] = []
    game["players"][0]["players"][0]["statistics"][0]["games"]["substitute"] = True
    _put(path, game, START + DAY)
    ledger = _read(path)
    assert ledger.team(1, START, 39, 1, NOW)[1] == (False, minutes)
    assert ledger.other_minutes(1, 3, NOW, NOW) == minutes


def test_do_not_alias_python_booleans_to_native_ids(tmp_path):
    path = tmp_path / "evidence.db"
    _put(path, detail(1, START), START + DAY)
    ledger = _read(path)
    with pytest.raises(ValueError):
        ledger.team(True, START, 39, 1, NOW)
    with pytest.raises(ValueError):
        ledger.other_minutes(True, 3, NOW, NOW)


def test_snapshot_window_and_cutoff_are_causal(tmp_path):
    path = tmp_path / "evidence.db"
    _put(path, detail(7, START), START + DAY)
    _put(path, detail(8, START), NOW)
    with _reader(path) as db:
        ledger = load_exposure(db, START + DAY, NOW)
    assert ledger.team(7, START, 39, 1, NOW)[1] == (True, 60)
    assert not ledger.team(8, START, 39, 1, NOW)
    with pytest.raises(ValueError):
        ledger.team(7, START.replace(tzinfo=None), 39, 1, NOW)
    with pytest.raises(ValueError):
        ledger.other_minutes(1, 3, NOW, NOW + HOUR)


def test_bound_collection_distinguishes_missing_from_revoked_or_mismatched(tmp_path):
    path = tmp_path / "evidence.db"
    game = detail(7, START)
    _put(path, game, START + DAY)
    _put(path, {**game, "players": []}, NOW)
    ledger = _read(path)
    assert ledger.bound_team(7, START, 39, 1, START + HOUR) is None
    assert ledger.bound_team(7, START, 39, 1, NOW - HOUR)[1] == (True, 60)
    assert ledger.bound_team(7, START, 999, 1, NOW - HOUR) == {}
    assert ledger.bound_team(7, START + HOUR, 39, 1, NOW - HOUR) == {}
    assert ledger.bound_team(7, START, 39, 9, NOW - HOUR) == {}
    assert ledger.bound_team(7, START, 39, 1, NOW) == {}
    assert ledger.bound_team(7, START, 39, True, NOW) == {}


def test_extra_club_cup_minutes_only_for_unaccounted_fixtures(tmp_path):
    path = tmp_path / "evidence.db"
    _put(path, detail(7, START), START + DAY)
    cup = detail(8, NOW - 2 * DAY, minutes=115)
    cup["fixture"]["status"]["short"] = "PEN"
    _put(path, cup, NOW - HOUR)
    ledger = _read(path)
    assert ledger.other_minutes(1, 1, NOW, NOW) == 0
    assert ledger.other_minutes(1, 1, NOW, NOW, exclude_club_games={7}) == 115
    assert ledger.other_minutes(1, 1, NOW, NOW, exclude_club_games=set()) == 175
    assert ledger.other_minutes(1, 1, NOW, NOW, exclude_club_games={7, 8}) == 0
    assert ledger.other_minutes(
        1, 1, NOW, NOW, weighted=True, exclude_club_games={7}
    ) == pytest.approx(115 / 3)
    assert ledger.other_minutes(1, 1, NOW, NOW - DAY, exclude_club_games={7}) == 0
    assert ledger.other_minutes(99, 1, NOW, NOW, exclude_club_games={7}) is None
    assert ledger.other_minutes(99, 1, NOW + 6 * DAY, NOW, exclude_club_games={7}) == 0
    # Exclusion belongs to the target club, not to the player's foreign appearances.
    assert ledger.other_minutes(1, 3, NOW, NOW, exclude_club_games={7, 8}) == 175


def test_conflicting_additional_fixture_fails_closed_even_for_unlisted_player(tmp_path):
    path = tmp_path / "evidence.db"
    _put(path, detail(7, START), NOW, partial=True)
    ledger = _read(path)
    assert ledger.bound_team(7, START, 39, 1, NOW) == {}
    assert ledger.other_minutes(99, 1, NOW, NOW, exclude_club_games=set()) is None
