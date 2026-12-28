import sqlite3
from contextlib import closing

from live_stat_archive import record_live_batch
from tests.test_live_stat_archive import packet, _at


def test_background_with_no_viewer_still_compares_an_identical_market(tmp_path):
    from scripts.audit_model_pairs import replay_live
    db = tmp_path / "stats.db"
    for minute in (15, 20, 25):
        row = packet(minute, "1H")
        for team, xg in zip(row["statistics"], (0.04, 0.07)):
            team["statistics"].append({"type": "expected_goals", "value": xg})
        record_live_batch([row], received_at=_at(minute), db_path=db)
    assert replay_live(db)["pending"] == 1
    record_live_batch([packet(90, "FT", score=(1, 0))], received_at=_at(110), db_path=db)
    frozen = db.read_bytes()
    res = replay_live(db)
    assert frozen == db.read_bytes()
    assert res["further"]["n"] == res["leader"]["n"] == 1
    assert res["leader"]["new_brier"] < res["leader"]["old_brier"]
    assert res["leader"]["old_hits"] == 0
    assert res["candidate_tips"] == 0
    assert replay_live(db, from_minute=75)["further"]["n"] == 0
    assert replay_live(db, as_of=_at(100))["pending"] == 1
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE fixtures SET result_conflict=1")
    assert replay_live(db)["further"]["n"] == 0


def test_archive_never_invents_missing_xg_or_creates_files(tmp_path):
    from scripts.audit_model_pairs import replay_live
    db = tmp_path / "none"
    assert replay_live(db)["further"]["n"] == 0
    assert not db.exists()
    for m in (30, 37):
        record_live_batch([packet(m, "1H")], received_at=_at(m), db_path=db)
    assert not replay_live(db)["pending"]
