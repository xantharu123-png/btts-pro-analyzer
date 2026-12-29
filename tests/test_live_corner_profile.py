"""No ticker requests: reuse ordinary, identity-bound packets."""

from contextlib import closing
import sqlite3

import pytest

from live_stat_archive import record_live_batch, record_terminal_fixture
from tests.test_live_stat_archive import _at, _select, packet


def _report(path, t=135):
    from live_corner_profile import report

    return report(path, as_of=_at(t))


def _row(minute, corners, goals=(), *, phase="2H", counters=()):
    score = goals.count(7), goals.count(8)
    row = packet(minute, phase, score=score, stats=((8, 2, corners[0]), (9, 3, corners[1])))
    row["events"] = [{"type": "Goal", "detail": "Normal Goal", "time": {"elapsed": 10+j},
                      "team": {"id": team}} for j, team in enumerate(goals)]
    for stat, home, away in counters:
        for group in row["statistics"]:
            group["statistics"].append({"type": stat, "value": home if group["team"]["id"] == 7 else away})
    return row


def _record(path, row, t=None):
    clock = row["fixture"]["status"]["elapsed"] + 16 if t is None else t
    return record_live_batch([row], received_at=_at(clock), db_path=path)


def _finish(path, goals=(), corners=(8, 8)):
    return record_terminal_fixture(_row(90, corners, goals, phase="FT"), _at(120), db_path=path)


@pytest.mark.parametrize("goals,h,a", [((), "level", "level"), ((7,), "leading", "trailing"),
                                       ((8,), "trailing", "leading")])
def test_verified_consecutive_intervals_not_full_match_or_opening_totals(tmp_path, goals, h, a):
    path = tmp_path / "live.db"
    for minute, corners in [(50, (4, 2)), (52, (5, 2)), (53, (5, 2))]:
        _record(path, _row(minute, corners, goals))
    assert _report(path)["rows"] == []
    assert _finish(path, goals)
    assert _report(path, 120)["rows"] == []
    result = _report(path)
    assert (result["fixtures"], result["intervals"]) == (1, 2)
    assert [(r["league_id"], r["team_id"], r["state"], r["games"], r["minutes"],
             r["corners"], r["corners_against"]) for r in result["rows"]] == [
        (39, 7, h, 1, 3, 1, 0), (39, 8, a, 1, 3, 0, 1)]


def test_measured_counters_support_explicit_zero_but_not_a_proxy_or_missing_value(tmp_path):
    path = tmp_path / "live.db"
    _record(path, _row(51, (0, 2), counters=[("Blocked Shots", 1, 0), ("Total Crosses", 4, None),
                                              ("Attacks", 10, 5), ("Dangerous Attacks", 2, 1)]))
    _record(path, _row(53, (1, 2), counters=[("Blocked Shots", 1, 0), ("Total Crosses", 6, 2),
                                              ("Attacks", 14, 5), ("Dangerous Attacks", 4, 2)]))
    _record(path, _row(55, (1, 3), counters=[("Accurate Crosses", 8, 4), ("Attacks", True, 6),
                                              ("Attacks", 15, 6), ("Blocked Shots", 11, None)]))
    _finish(path)
    home, away = _report(path)["rows"]
    assert (home["minutes"], home["shots"], home["shots_minutes"]) == (4, 0, 4)
    assert (home["crosses"], home["crosses_minutes"], away["crosses"], away["crosses_minutes"]) == (2, 2, None, 0)
    assert (home["blocked"], home["blocked_minutes"]) == (0, 2)
    assert (home["attacks"], home["attacks_minutes"], away["attacks"]) == (4, 2, 0)
    assert (home["dangerous_attacks"], away["dangerous_attacks"]) == (2, 1)


@pytest.mark.parametrize("reason", ["goal", "unknown", "red", "var", "phase", "gap", "minutes",
                                     "missing", "decrease", "over_final", "revised", "wrong_team", "conflict"])
def test_never_credit_an_unverified_corner_interval(tmp_path, reason):
    path = tmp_path / "live.db"
    a, b = _row(50, (1, 2)), _row(52, (2, 3))
    if reason == "goal":
        b = _row(52, (2, 3), (7,))
    if reason == "unknown":
        a.pop("events")
    if reason == "red":
        for row in (a, b):
            row["statistics"][0]["statistics"][-1]["value"] = 1
            row["events"] = [{"team": {"id": 8}, "type": "Card", "detail": "Red Card",
                              "time": {"elapsed": 25}, "player": {"id": 123}}]
    if reason == "var":
        a, b = _row(50, (1, 2), (7,)), _row(52, (2, 3), (7,))
        b["events"][0]["time"]["elapsed"] = 11
    if reason == "phase":
        a, b = _row(45, (1, 2), phase="1H"), _row(46, (2, 3))
    if reason == "minutes":
        b["fixture"]["status"]["elapsed"] = 55
    if reason == "missing":
        b = _row(52, (None, 3))
    if reason == "decrease":
        b = _row(52, (0, 3))
    if reason == "wrong_team":
        b["statistics"][0]["team"]["id"] = 91
    _record(path, a, 66)
    if reason == "revised":
        _record(path, _row(50, (1, 3)), 66.5)
    _record(path, b, 69 if reason == "gap" else 68)
    _finish(path, (7,), (1, 4) if reason == "over_final" else (8, 8))
    if reason == "conflict":
        record_terminal_fixture(_row(90, (9, 8), (7,), phase="FT"), _at(125), db_path=path)
        assert _report(path, 124)["intervals"] == 1
    assert _report(path)["rows"] == []


def test_missing_db_legacy_table_and_same_clock_replay_never_fabricate_values(tmp_path):
    path = tmp_path / "live.db"
    assert _report(path)["rows"] == [] and not path.exists()
    _record(path, _row(50, (0, 0)))
    _record(path, _row(52, (0, 1)))
    assert not _select(path, "SELECT * FROM live_attack_v1")
    with closing(sqlite3.connect(path)) as c:
        c.execute("DROP TABLE live_attack_v1")
    _finish(path)
    assert _report(path)["rows"][0]["crosses"] is None
    assert not _select(path, "SELECT 1 FROM sqlite_master WHERE name='live_attack_v1'")
    path = tmp_path / "fresh.db"
    _record(path, _row(50, (0, 0), counters=[("Crosses", 2, 3)]))
    _record(path, _row(50, (0, 0), counters=[("Crosses", 3, 3)]), 66.5)
    _record(path, _row(52, (1, 1), counters=[("Crosses", 4, 4)]))
    _finish(path)
    assert _select(path, "SELECT revised FROM live_samples") == [(0,), (0,)]
    home = _report(path)["rows"][0]
    assert (home["corners"], home["crosses"], home["crosses_minutes"]) == (1, None, 0)


def test_clock_jumps_and_rolled_back_attack_counts_are_not_real_play(tmp_path):
    path = tmp_path / "live.db"
    for minute, seen, crosses in ((50, 66, 6), (53, 66.5, 6), (54, 67.5, 4), (55, 68.5, 6)):
        _record(path, _row(minute, (1, 1), counters=[("Crosses", crosses, 3)]), seen)
    _finish(path)
    home, away = _report(path)["rows"]
    assert home["minutes"] == 2
    assert (home["crosses"], home["crosses_minutes"]) == (None, 0)
    assert (away["crosses"], away["crosses_minutes"]) == (0, 2)
