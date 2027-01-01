"""Native receipts only: isolated API-Football ticker and forecast replays."""
from contextlib import closing
import json
import sqlite3

import pytest

from live_stat_archive import record_live_batch, record_terminal_fixture
from scripts.live_stat_archive_report import _report
from tests.test_live_stat_archive import _at, _select, packet


def _records(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "football_event_stats_v1" not in tables:
            return {}
        return {(r["phase"], r["metric"]): dict(r) for r in db.execute("SELECT * FROM football_event_stats_v1")}


def _goal(team, minute, extra=None, kind="Normal Goal"):
    return {"team": {"id": team}, "time": {"elapsed": minute, "extra": extra},
            "type": "Goal", "detail": kind, "player": {"name": "private-player", "id": 99999}}


def _end():
    row = packet(90, "FT", score=(2, 1), stats=((9, 4, 3), (6, 3, 1)))
    row["score"] = {"halftime": {"home": 1, "away": 0}}
    row["events"] = [_goal(8, 46), _goal(7, 90, 2, "Penalty"), _goal(7, 45, 4, "Own Goal")]
    for group, counts in zip(row["statistics"], ((8, 0, 3, 1, 2, 1), (6, 2, 1, 2, 4, 1))):
        group["statistics"].extend(
            {"type": label, "value": value} for label, value in zip(
                ("Fouls", "Offsides", "Yellow Cards", "Goalkeeper Saves", "Shots off Goal", "Blocked Shots"), counts))
    return row


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "sports.db"
    assert record_live_batch([packet(34, "1H")], received_at=_at(35), db_path=path) == 1
    return path


def test_native_ft_orders_stoppage_time_and_preserves_bilateral_statistics_without_names(archive):
    row = _end()
    assert record_terminal_fixture(row, _at(112), db_path=archive)
    entries = _records(archive)
    assert {(phase, metric): (v["home"], v["away"]) for (phase, metric), v in entries.items()} == {
        ("HT", "goals"): (1, 0), ("FT", "goal_timeline"): (None, None),
        ("FT", "shots"): (9, 6), ("FT", "target"): (4, 3),
        ("FT", "off_target"): (4, 2), ("FT", "blocked"): (1, 1), ("FT", "saves"): (2, 1),
        ("FT", "fouls"): (6, 8), ("FT", "offsides"): (2, 0),
        ("FT", "yellow"): (1, 3), ("FT", "red"): (0, 0),
    }
    timeline = entries["FT", "goal_timeline"]
    assert json.loads(timeline["timeline_json"]) == [
        [1, 45, 4, "home", "own"], [2, 46, 0, "away", "goal"], [2, 90, 2, "home", "penalty"]]
    assert "private-player" not in str(entries) and "99999" not in str(entries)
    assert timeline["observed_at"] == _at(112).isoformat(timespec="microseconds")
    assert timeline["source"] == "forecast_inline"
    assert not record_terminal_fixture(row, _at(113), db_path=archive)
    assert _records(archive) == entries


def test_actual_break_counts_are_separate_from_ft_and_live_samples(archive):
    half = packet(45, "HT", score=(1, 0), stats=((7, 3, 2), (4, 0, 1)))
    assert record_live_batch([half], received_at=_at(49), db_path=archive) == 1
    assert record_live_batch([half], received_at=_at(54), db_path=archive) == 0
    assert record_live_batch([packet(52)], received_at=_at(68), db_path=archive) == 1
    half["statistics"][0]["statistics"][2]["value"] = 0
    assert not record_live_batch([half], received_at=_at(70), db_path=archive)
    assert record_live_batch([_end()], received_at=_at(110), db_path=archive)
    details = _records(archive)
    assert (details["HT", "corners"]["home"], details["HT", "corners"]["away"]) == (2, 1)
    assert details["HT", "corners"]["conflict_at"] is None
    assert details["HT", "goals"]["observed_at"] == _at(49).isoformat(timespec="microseconds")
    assert details["FT", "shots"]["home"] == 9 and details["HT", "shots"]["home"] == 7
    assert _select(archive, "SELECT phase FROM live_samples ORDER BY observed_at") == [("1H",), ("2H",)]
    assert _select(archive, "SELECT final_home_corners,final_away_corners FROM fixtures") == [(3, 1)]


def test_dedicated_receipt_fills_missing_pairs_at_real_time_and_quarantines_conflicts(archive):
    row = _end()
    counts = row.pop("statistics")
    record_terminal_fixture(row, _at(114), db_path=archive)
    record_terminal_fixture(row, _at(116), db_path=archive, statistics=counts)
    counts[0]["statistics"][4]["value"] = 10
    record_terminal_fixture(row, _at(117), db_path=archive, statistics=counts)
    record_terminal_fixture(row, _at(119), db_path=archive, statistics=counts)
    entries = _records(archive)
    assert ("FT", "fouls") in entries
    fouls = entries["FT", "fouls"]
    assert (fouls["home"], fouls["away"], fouls["source"]) == (6, 8, "forecast_stats")
    assert fouls["observed_at"] == _at(116).isoformat(timespec="microseconds")
    assert fouls["conflict_at"] == _at(117).isoformat(timespec="microseconds")
    before = archive.read_bytes()
    stats = _report(archive)["event_stats"]
    assert stats["FT"]["fouls"] == 0 and stats["FT"]["shots"] == 1
    assert stats["FT"]["goal_timeline"] == stats["HT"]["goals"] == 1
    assert stats["conflicting_metrics"] == 1
    assert archive.read_bytes() == before
    row["goals"]["away"] = 2
    record_terminal_fixture(row, _at(120), db_path=archive)
    assert not any(_report(archive)["event_stats"]["FT"].values())


@pytest.mark.parametrize("problem", ["wrong_fixture", "tie", "wrong_half", "missing", "overflow", "var"])
def test_unproven_goal_order_does_not_block_independent_statistics(archive, problem):
    row = _end()
    if problem == "wrong_fixture":
        row["events"][0]["fixture_id"] = 123
    elif problem == "tie":
        row["events"][0]["time"] = {"elapsed": 90, "extra": 2}
    elif problem == "wrong_half":
        row["score"]["halftime"]["away"] = 1
    elif problem == "missing":
        row.pop("events")
    elif problem == "overflow":
        row["events"].extend([{"team": {"id": 7}, "type": "subst"}] * 500)
    else:
        row["events"].append(dict(_goal(7, 90, 4), type="Var", detail="Goal cancelled"))
    record_terminal_fixture(row, _at(110), db_path=archive)
    entries = _records(archive)
    assert ("FT", "shots") in entries and ("FT", "goal_timeline") not in entries


def test_invalid_counters_never_turn_into_zero_or_partial_pairs(archive):
    row = _end()
    fields = row["statistics"][0]["statistics"]
    fields.extend([{"type": " Fouls ", "value": 2}])
    fields[1]["value"] = 9  # more on target than total shots
    fields[5]["value"] = False
    fields[6]["value"] = None
    fields[7]["value"] = "0"
    row["score"]["halftime"]["home"] = 3
    record_terminal_fixture(row, _at(110), db_path=archive)
    entries = _records(archive)
    assert ("FT", "red") in entries
    assert ("HT", "goals") not in entries
    assert all(("FT", k) not in entries for k in ("fouls", "shots", "target", "offsides", "yellow", "saves"))


def test_legacy_archive_reports_zero_coverage_without_schema_changes(archive):
    with closing(sqlite3.connect(archive)) as db:
        db.execute("DROP TABLE IF EXISTS football_event_stats_v1")
    before = archive.read_bytes()
    stats = _report(archive)["event_stats"]
    assert stats["FT"]["shots"] == stats["FT"]["goal_timeline"] == stats["HT"]["goals"] == 0
    assert archive.read_bytes() == before


def test_incompatible_optional_table_never_rolls_back_the_verified_result(archive, caplog):
    with closing(sqlite3.connect(archive)) as db:
        db.execute("CREATE TABLE football_event_stats_v1 (unknown TEXT)")
    assert record_terminal_fixture(_end(), _at(110), db_path=archive)
    assert _select(archive, "SELECT final_home,final_away,final_home_corners FROM fixtures") == [(2, 1, 3)]
    assert "private-player" not in caplog.text


def test_auxiliary_table_yields_to_main_result_at_archive_size_limit(archive, monkeypatch):
    import live_stat_archive

    pages = _select(archive, "PRAGMA page_count")[0][0]
    monkeypatch.setattr(live_stat_archive, "MAX_PAGES", pages)
    assert record_terminal_fixture(_end(), _at(110), db_path=archive)
    assert _select(archive, "SELECT final_home,final_away FROM fixtures") == [(2, 1)]
    assert _select(archive, "PRAGMA page_count") == [(pages,)]
    assert not _records(archive)


def test_counter_decrease_and_goal_order_contradicting_break_do_not_count_as_coverage(archive):
    half = packet(45, "HT", score=(0, 0), stats=((10, 3, 4), (4, 0, 0)))
    record_live_batch([half], received_at=_at(50), db_path=archive)
    ft = _end()
    ft.pop("score")  # Only the earlier HT receipt can disprove this goal order.
    record_terminal_fixture(ft, _at(115), db_path=archive)
    coverage = _report(archive)["event_stats"]
    assert coverage["HT"]["shots"] == coverage["FT"]["shots"] == 0
    assert coverage["HT"]["corners"] == 0
    assert coverage["FT"]["goal_timeline"] == 0
    assert coverage["HT"]["target"] == coverage["FT"]["target"] == 1


def test_unfinished_review_and_missing_native_red_are_not_final_observations(archive):
    ft = _end()
    ft["events"][1]["comments"] = "Goal under review"
    ft["statistics"][0]["statistics"][3]["value"] = None
    record_terminal_fixture(ft, _at(115), db_path=archive)
    details = _records(archive)
    assert ("FT", "goal_timeline") not in details and ("FT", "red") not in details
    assert ("FT", "offsides") in details
