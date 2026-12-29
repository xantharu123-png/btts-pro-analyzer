from datetime import timedelta
import sqlite3

import pytest

from live_stat_archive import _SCHEMA
import corner_joint_review as study
from tests.test_corner_joint_review import model, NOW, START, AFTER


def setup(tmp_path, **changes):
    study.save(tmp_path, [model()], [], now=NOW)
    values = dict(
        id=7,
        home_id=2,
        away_id=3,
        league=39,
        kickoff=study._clock(START),
        result_at=study._clock(AFTER),
        corners_at=study._clock(AFTER),
        result_source="ticker",
        corners_source="ticker",
        final_home=1,
        final_away=0,
        final_home_corners=4,
        final_away_corners=6,
    )
    values.update(changes)
    path = tmp_path / "live_stat_archive.db"
    with sqlite3.connect(path) as con:
        con.executescript(_SCHEMA)
        con.execute(
            f"INSERT INTO fixtures ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
            tuple(values.values()),
        )
    con.close()
    return path


def test_verified_live_final_only_imported_by_daily_writer(tmp_path):
    path = setup(tmp_path)
    original = path.read_bytes()
    assert study.review(tmp_path, now=AFTER)["settled"] == 0
    assert study.write_review(tmp_path, now=START)["settled"] == 0
    for _ in range(2):
        r = study.write_review(tmp_path, now=AFTER)
        assert r["settled"] == r["modeled"] == 1
        assert r["leaders"]["CORNERS"]["wins"] == 1
        assert r["leaders"]["GOALS"]["wins"] == 1
    assert path.read_bytes() == original
    assert study.review(tmp_path, now=AFTER - timedelta(seconds=1))["settled"] == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"home_id": 3, "away_id": 2},
        {"league": 40},
        {"id": 8},
        {"kickoff": study._clock(START + timedelta(minutes=1))},
        {"result_at": study._clock(START)},
        {"corners_at": study._clock(AFTER - timedelta(minutes=1))},
        {"corners_at": None},
        {"final_away_corners": None},
        {"final_home": -1},
        {"corners_source": "unknown"},
        {"corner_conflict": 1},
        {"result_conflict": 1},
    ],
)
def test_unverified_result_not_used(tmp_path, changes):
    setup(tmp_path, **changes)
    assert study.write_review(tmp_path, now=AFTER)["settled"] == 0


@pytest.mark.parametrize(
    "field", ["corner_conflict", "result_conflict", "final_home_corners"]
)
def test_later_conflict_persistent_even_if_archive_changes_again(tmp_path, field):
    path = setup(tmp_path)
    assert study.write_review(tmp_path, now=AFTER)["settled"] == 1
    later = AFTER + timedelta(hours=1)
    with sqlite3.connect(path) as con:
        con.execute(f"UPDATE fixtures SET {field}=1")
    con.close()
    r = study.write_review(tmp_path, now=later)
    assert r["settled"] == 0 and r["conflicts"] == 1
    with sqlite3.connect(path) as con:
        con.execute(
            "UPDATE fixtures SET result_conflict=0,corner_conflict=0,final_home_corners=4"
        )
    con.close()
    assert study.write_review(tmp_path, now=later)["conflicts"] == 1
