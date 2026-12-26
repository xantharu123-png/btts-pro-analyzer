from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from contextlib import nullcontext
import sqlite3

import app
import pytest
from live_stat_archive import record_live_batch, record_terminal_fixture
from test_live_ticker_live_only import recent_uefa


def test_regular_ticker_probe_is_bound_deduplicated_and_scores_only_future_finals(tmp_path):
    import live_phase_probe as probe
    from live_recent_pressure import assess_recent_pressure

    path = tmp_path / "stats.db"
    # The preliminary probe did not store markets. Its rows are not eligible.
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE live_phase_pairs_v1 (fixture_id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO live_phase_pairs_v1 VALUES (81)")
    older, row = recent_uefa()
    when = datetime.now(timezone.utc)
    record_live_batch([older], received_at=when - timedelta(minutes=5), db_path=path)
    record_live_batch([row], received_at=when, db_path=path)
    ordinary, _ = app._analyze_ticker_fixture(row, object())
    window, _ = assess_recent_pressure(row, [older])
    game = SimpleNamespace(fixture=row, id=81, detailed_at=when)
    feed = SimpleNamespace(current_detail=lambda *_: nullcontext(True))

    def submit(*, shown=True, stamp=when, change=None):
        return probe.record(feed, game, ordinary | (change or {}), window,
                            stamp, now=when, viewer_active=lambda: shown, db_path=path)

    assert not submit(shown=False)
    assert not submit(stamp=when-timedelta(seconds=1))
    assert not submit(change={"fixture_id": 78})
    assert not submit(change={"home_score": 4})
    assert not submit(change={"scheduled_start": (when - timedelta(days=1)).isoformat()})
    before = deepcopy(window)
    window["deltas"]["xg"] = (.3, .02)
    assert not submit()
    window.update(before)
    assert submit()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM live_phase_pairs_v1").fetchall() == [(81,)]
    assert not submit()
    assert probe.report(path)["pending"] == 1
    final = deepcopy(row)
    final["fixture"]["status"].update(short="FT", elapsed=90)
    final["score"]["fulltime"] = final["goals"] = {"home": 2, "away": 0}
    record_terminal_fixture(final, when + timedelta(minutes=40), db_path=path)
    result = probe.report(path)
    assert result["pending"] == 0 and result["games"] == 1
    for group in ("all", "shots_up", "target_up", "pressure_up"):
        assert result["further_goal"][group]["v3"]["hits"] == 1
        assert result["further_goal"][group]["anchor"]["settled"] == 1
    assert result["further_goal"]["all"]["v3"]["brier"] != result["further_goal"]["all"]["anchor"]["brier"]
    # Strictly matched sides, not comparing the hit rates of easier vs harder events.
    assert {"ft_result", "ft_dc", "ft_total", "ft_team_total", "ft_multigoal"} <= result["markets"].keys()
    assert "next_scorer" not in result["markets"]
    for key, pair in result["markets"].items():
        assert pair["v3"]["settled"] == pair["anchor"]["settled"] == 1
        assert pair["v3"]["hits"] == pair["anchor"]["hits"]
    final["score"]["fulltime"] = final["goals"] = {"home": 1, "away": 0}
    record_terminal_fixture(final, when + timedelta(minutes=45), db_path=path)
    assert probe.report(path)["games"] == 0


@pytest.mark.parametrize("missing", [True, False])
def test_packed_clock_requires_both_points_and_result_after_prediction(tmp_path, missing):
    import live_phase_probe as probe
    from live_recent_pressure import assess_recent_pressure

    path = tmp_path / "reg.db"
    older, row = recent_uefa()
    now = datetime.now(timezone.utc)
    when = now - timedelta(seconds=20)
    for detail, minute in ((older, 43), (row, 48)):
        detail["fixture"]["status"].update(short="1H", elapsed=minute)
        detail["fixture"]["date"] = (now-timedelta(minutes=92)).isoformat()
        detail["score"]["halftime"] = {"home": None, "away": None}
    if not missing:
        record_live_batch([older], received_at=when - timedelta(minutes=5), db_path=path)
    record_live_batch([row], received_at=when, db_path=path)
    window, _ = assess_recent_pressure(row, [older])
    ordinary, _ = app._analyze_ticker_fixture(row, object())
    assert window and ordinary
    feed = SimpleNamespace(current_detail=lambda *_: nullcontext(True))
    game = SimpleNamespace(fixture=row, id=81, detailed_at=when)
    assert probe.record(feed, game, ordinary, window, when, now=now,
                        viewer_active=lambda: True, db_path=path) is not missing
    if not missing:
        row["fixture"]["status"].update(short="FT", elapsed=90)
        row["score"]["fulltime"] = row["goals"]
        assert record_terminal_fixture(row, when + timedelta(seconds=5), db_path=path)
        assert probe.report(path)["conflicts"] == 1
