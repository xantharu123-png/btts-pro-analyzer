"""The existing single background detail call should cover upcoming opponents."""

from datetime import timedelta

import pytest

from context_models.contracts import ContextIntegrityError, canonical_timestamp
from context_sources import football_appearances as worker
from context_training_helpers import NOW, detail
from test_football_appearance_backfill import seed


def _game(fid, hours, home, away):
    row = detail(
        fid,
        NOW + timedelta(hours=hours),
        terminal="NS" if hours > 0 else "FT",
    )
    row["teams"]["home"]["id"] = home
    row["teams"]["away"]["id"] = away
    row.pop("lineups")
    row.pop("players")
    return row


def test_priority_covers_both_opponents_before_more_matches_for_one_team(tmp_path):
    path = tmp_path / "context.db"
    for row in (
        _game(1, -160, 5, 6),
        _game(2, -144, 1, 3),
        _game(3, -96, 2, 9),
        _game(4, -48, 7, 1),
        _game(5, -24, 3, 4),
        _game(6, 12, 1, 2),
        _game(7, 24, 3, 4),
    ):
        seed(path, row, NOW)
    assert worker.pending_appearance_ids(path, now=NOW, limit=2) == (3, 4)


def test_priority_cannot_revive_stale_or_reserved_details(tmp_path, monkeypatch):
    path = tmp_path / "context.db"
    reserved = _game(2, -96, 1, 4)
    for row in (
        _game(1, -120, 5, 6),
        reserved,
        _game(3, -60, 2, 9),
        _game(4, 4, 1, 2),
    ):
        seed(path, row, NOW)
    attempts = {
        worker._attempt_key(worker._identity(reserved)): canonical_timestamp(NOW)
    }
    monkeypatch.setattr(worker, "_recent_attempts", lambda *args, **kwargs: attempts)
    assert worker.pending_appearance_ids(path, now=NOW, limit=1) == (3,)


def test_complete_result_recheck_cannot_displace_missing_minutes(tmp_path):
    path = tmp_path / "context.db"
    seed(path, detail(1, NOW - timedelta(days=2)), NOW - timedelta(hours=25))
    seed(path, _game(2, -96, 2, 8), NOW)
    seed(path, _game(3, 12, 1, 2), NOW)
    assert worker.pending_appearance_ids(path, now=NOW, limit=1) == (2,)
    assert worker.pending_appearance_ids(path, now=NOW, limit=2) == (1, 2)


def test_priority_not_based_on_withdrawn_or_late_schedule(tmp_path):
    path = tmp_path / "context.db"
    for row in (
        _game(1, -100, 1, 2),
        _game(2, -24, 3, 4),
        _game(3, 18, 1, 2),
    ):
        seed(path, row, NOW)
    soon = _game(4, 4, 3, 4)
    seed(path, soon, NOW - timedelta(hours=1))
    soon["fixture"]["status"]["short"] = "PST"
    seed(path, soon, NOW)
    seed(path, _game(5, 2, 3, 4), NOW + timedelta(seconds=1))
    assert worker.pending_appearance_ids(path, now=NOW, limit=1) == (1,)


def test_observer_sees_only_validated_actual_fixtures_even_without_request(tmp_path):
    path = tmp_path / "context.db"
    row = _game(4, 12, 1, 2)
    seed(path, row, NOW - timedelta(minutes=3))
    seed(path, _game(5, 14, 1, 2), NOW + timedelta(minutes=1))
    collected = []
    report = worker.refresh_football_appearances(
        None,
        path=path,
        now=NOW,
        on_fixture=lambda d, clock: collected.append((d, clock)),
    )
    assert collected == [(row, canonical_timestamp(NOW - timedelta(minutes=3)))]
    assert report["requested_count"] == 0


def test_replaced_source_between_high_water_mark_and_page_cannot_be_observed(
    tmp_path, monkeypatch
):
    first, other = tmp_path / "first.db", tmp_path / "other.db"
    seed(first, _game(1, 5, 1, 2), NOW)
    seed(other, _game(2, 5, 1, 2), NOW)
    read = worker._reader
    sources = iter((first, other))
    monkeypatch.setattr(worker, "_reader", lambda path: read(next(sources)))
    collected = []
    with pytest.raises(ContextIntegrityError, match="identity changed"):
        worker.refresh_football_appearances(
            None, path=first, now=NOW, on_fixture=lambda row, at: collected.append(row)
        )
    assert collected == []


def test_priority_preserves_history_slots_when_older_details_also_missing():
    old, recent, upcoming = [], [], []
    for i in range(15):
        old.append(worker._identity(_game(1 + i, -500 - i, 2, 3)))
        recent.append(worker._identity(_game(100 + i, -50 - i, 10 + i, 50 + i)))
        upcoming.append(worker._identity(_game(200 + i, i + 1, 10 + i, 80 + i)))
    chosen = worker._plan(old[::-1] + recent[::-1], [], upcoming, {}, now=NOW, limit=20)
    assert len(chosen) == len(set(chosen)) == 20
    assert set(chosen) & set(recent) == set(recent[:10])
