"""Replay ordinary ticker packets; no provider calls or public tip receipts."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import partial
import sqlite3

from live_football_feed import LiveFootballFeed


START = datetime(2026, 12, 5, 19, tzinfo=timezone.utc)


def packet(minute=59, phase="2H", *, stats=((7, 3, 1), (4, 0, 0)), score=(0, 0), extra=None):
    return {
        "fixture": {"id": 501, "date": START.isoformat(), "timestamp": int(START.timestamp()),
                    "status": {"short": phase, "elapsed": minute, "extra": extra}},
        "league": {"id": 39, "season": 2026},
        "teams": {"home": {"id": 7, "name": "Heim"}, "away": {"id": 8, "name": "Gast"}},
        "goals": dict(zip(("home", "away"), score)),
        "events": [],
        "statistics": [
            {"team": {"id": tid}, "statistics": [
                {"type": label, "value": value}
                for label, value in zip(("Total Shots", "Shots on Goal", "Corner Kicks"), counters)
            ] + [{"type": "Red Cards", "value": 0}]}
            for tid, counters in zip((8, 7), reversed(stats))
        ],
    }


class Source:
    def __init__(self, row):
        self.row, self.calls = row, []

    def discover(self):
        self.calls.append("discover")
        return [self.row] if self.row["fixture"]["status"]["short"] != "FT" else []

    def details(self, ids):
        self.calls.append(tuple(ids))
        return [self.row]


def _at(minutes):
    return START + timedelta(minutes=minutes)


def _select(path, sql):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(sql).fetchall()


def test_xg_extension_keeps_zero_null_identity_and_first_clock_separate(tmp_path):
    from live_stat_archive import record_live_batch

    path = tmp_path / "archive.db"
    row = packet()
    for team, value in zip(row["statistics"], ("0.45", 0)):
        team["statistics"].append({"type": "expected_goals", "value": value})
    assert record_live_batch([row], received_at=_at(75), db_path=path) == 1
    row["statistics"][0]["statistics"][-1]["value"] = "0.65"
    record_live_batch([row], received_at=_at(75.5), db_path=path)
    row["fixture"]["status"]["elapsed"] = 60
    row["statistics"][1]["statistics"][-1]["value"] = "nan"
    record_live_batch([row], received_at=_at(76), db_path=path)
    assert _select(path, """SELECT fixture_id, minute, home_xg, away_xg, observed_at, xg_revised_at, revised
                        FROM live_samples JOIN live_xg_v1 USING(fixture_id,phase,minute,extra)
                        ORDER BY minute""") == [
        (501, 59, 0., .45, _at(75).isoformat(timespec="microseconds"),
         _at(75.5).isoformat(timespec="microseconds"), 0),
        (501, 60, None, .65, _at(76).isoformat(timespec="microseconds"), None, 0)]


def test_xg_extension_never_reconstructs_past_measurements(tmp_path):
    from live_stat_archive import record_live_batch

    path = tmp_path / "archive.db"
    record_live_batch([packet()], received_at=_at(75), db_path=path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("DROP TABLE IF EXISTS live_xg_v1")
    record_live_batch([packet()], received_at=_at(75.5), db_path=path)
    record_live_batch([packet(60)], received_at=_at(76), db_path=path)
    assert _select(path, "SELECT minute FROM live_xg_v1") == [(60,)]


def test_missing_statistics_have_a_safe_provider_or_validation_reason(tmp_path, caplog):
    from live_stat_archive import record_live_batch

    for i, (payload, issue) in enumerate((
        ([], "provider_empty"),
        (None, "provider_missing"),
        ([{"team": {"id": 999, "name": "private"}, "statistics": []}], "identity_mismatch"),
        ([packet()["statistics"][0]] * 2, "duplicate_team"),
        (packet(stats=(("8", "4", "1"), (7, 3, 1)))["statistics"], "invalid_counter"),
        (packet(stats=((2, 3, 1), (7, 3, 1)))["statistics"], "inconsistent_shots"),
        (packet(stats=((None, None, None), (7, 3, 1)))["statistics"], "provider_incomplete"),
    )):
        caplog.clear()
        row = packet(60 + i)
        row["statistics"] = payload
        assert record_live_batch([row], received_at=_at(80+i), db_path=tmp_path / "live.db") == 1
        assert f"fixture=501 reason={issue}" in caplog.text
        assert "private" not in caplog.text
    caplog.clear()
    assert record_live_batch([packet(68)], received_at=_at(88), db_path=tmp_path / "live.db") == 1
    assert not caplog.records


def test_normal_ticker_records_team_counters_and_ft_without_a_tip_or_extra_request(tmp_path):
    from live_stat_archive import record_live_batch

    path = tmp_path / "data.db"
    source = Source(packet(88))
    ticker = LiveFootballFeed(monotonic=lambda: 0, observation_sink=partial(record_live_batch, db_path=path))
    assert 501 in ticker.tick(source, now=_at(105))
    assert 501 in ticker.tick(source, now=_at(105) + timedelta(seconds=15))
    source.row = packet(89, stats=((8, 3, 1), (5, 1, None)))
    assert 501 in ticker.tick(source, now=_at(106))
    source.row = packet(90, "FT", score=(1, 0), stats=((12, 6, 5), (5, 1, 2)))
    assert ticker.tick(source, now=_at(107)) == {}
    assert source.calls == ["discover", (501,), (501,), (501,)]
    assert _select(path, "SELECT phase,minute,home_shots,away_shots,home_target,away_target,"
                   "home_corners,away_corners FROM live_samples ORDER BY minute") == [
        ("2H", 88, 7, 4, 3, 0, 1, 0), ("2H", 89, 8, 5, 3, 1, 1, None)]
    assert _select(path, "SELECT final_home,final_away,final_home_corners,final_away_corners FROM fixtures") == [
        (1, 0, 5, 2)]


def test_load_only_missing_terminal_corners_and_quarantine_conflicting_evidence(tmp_path):
    from live_stat_archive import record_live_batch, record_terminal_fixture

    path = tmp_path / "data.db"
    ft = packet(90, "FT", score=(2, 1))
    assert not record_terminal_fixture(ft, _at(120), db_path=path)
    assert not path.exists()
    record_live_batch([packet()], received_at=_at(75), db_path=path)
    inline = ft.pop("statistics")
    assert record_terminal_fixture(ft, _at(120), db_path=path)
    wrong_sides = {**ft, "teams": {"home": ft["teams"]["away"], "away": ft["teams"]["home"]}}
    assert not record_terminal_fixture(wrong_sides, _at(121), statistics=inline, db_path=path)
    assert record_terminal_fixture(ft, _at(122), statistics=inline, db_path=path)
    assert _select(path, "SELECT final_home,final_away,final_home_corners,"
                   "final_away_corners,result_conflict,corner_conflict FROM fixtures") == [(2, 1, 1, 0, 0, 0)]
    disagreement = packet(90, "FT", score=(2, 1), stats=((7, 3, 2), (4, 0, 0)))["statistics"]
    assert record_terminal_fixture(ft, _at(123), statistics=disagreement, db_path=path)
    assert _select(path, "SELECT final_home_corners,corner_conflict,result_conflict FROM fixtures") == [(1, 1, 0)]
    assert record_terminal_fixture({**ft, "goals": {"home": 3, "away": 1}}, _at(124), db_path=path)
    assert _select(path, "SELECT final_home,result_conflict FROM fixtures") == [(2, 1)]
    assert _select(path, "SELECT result_conflict_at,corner_conflict_at FROM fixtures") == [
        (_at(124).isoformat(timespec="microseconds"), _at(123).isoformat(timespec="microseconds"))]


def test_replays_do_not_replace_first_counters_and_invalid_values_are_unknown(tmp_path):
    from live_stat_archive import record_live_batch

    path = tmp_path / "data.db"
    invalid = packet(45, "1H", extra=2, stats=((3, 4, True), (0, 0, 0)))
    record_live_batch([invalid], received_at=_at(47), db_path=path)
    record_live_batch([invalid], received_at=_at(47.5), db_path=path)
    record_live_batch([packet(45, "1H", extra=2)], received_at=_at(48), db_path=path)
    record_live_batch([packet(46)], received_at=_at(63), db_path=path)
    assert _select(path, "SELECT phase,minute,extra,home_shots,home_target,home_corners,"
                   "away_corners,revised FROM live_samples ORDER BY observed_at") == [
        ("1H", 45, 2, None, None, None, 0, 1), ("2H", 46, 0, 7, 3, 1, 0, 0)]
    assert _select(path, "SELECT revised_at FROM live_samples ORDER BY observed_at") == [
        (_at(48).isoformat(timespec="microseconds"),), (None,)]


def test_bad_detail_or_failed_storage_does_not_change_scoreboard_or_schedule(tmp_path, caplog):
    from live_stat_archive import record_live_batch

    path = tmp_path / "data.db"
    original = packet()
    wrong = {**original, "teams": {"home": original["teams"]["away"], "away": original["teams"]["home"]}}
    source = Source(original)
    source.details = lambda ids: source.calls.append(tuple(ids)) or [wrong]
    ticker = LiveFootballFeed(monotonic=lambda: 0, observation_sink=partial(record_live_batch, db_path=path))
    assert ticker.tick(source, now=_at(75))[501]["detailed_at"] is None
    assert not path.exists()

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    source = Source(original)
    ticker = LiveFootballFeed(monotonic=lambda: 0, observation_sink=broken)
    view = ticker.tick_view(source, now=_at(75))
    assert view.issue is None and view.rows[501]["fixture"] == original
    assert source.calls == ["discover", (501,)]
    assert "Live archive: write_failed (OperationalError)" in caplog.text
    assert "database is locked" not in caplog.text


def test_reopen_after_idle_archives_per_minute_without_background_requests(tmp_path):
    from live_stat_archive import record_live_batch

    path = tmp_path / "data.db"
    source = Source(packet())
    ticker = LiveFootballFeed(monotonic=lambda: 0, retain_detail_history=True,
                              observation_sink=partial(record_live_batch, db_path=path))
    for ago in (9, 1):
        ticker.tick(source, now=_at(75) - timedelta(days=ago), viewer_active=lambda: False)
    assert not path.exists() and source.calls == []
    ticker.tick(source, now=_at(75))
    source.row = packet(60)
    ticker.tick(source, now=_at(76), viewer_active=lambda: False)
    ticker.tick(source, now=_at(77))
    assert source.calls == ["discover", (501,), (501,)]
    assert _select(path, "SELECT minute FROM live_samples ORDER BY minute") == [(59,), (60,)]


def test_full_time_with_extra_time_fields_is_not_a_regulation_corner_label(tmp_path):
    from live_stat_archive import record_live_batch, record_terminal_fixture

    path = tmp_path / "data.db"
    record_live_batch([packet()], received_at=_at(75), db_path=path)
    ft = packet(90, "FT", score=(1, 0))
    ft["score"] = {"fulltime": {"home": 1, "away": 0}, "extratime": {"home": 2, "away": 0}}
    assert not record_terminal_fixture(ft, _at(130), db_path=path)
    assert _select(path, "SELECT result_at,corners_at FROM fixtures") == [(None, None)]


def test_native_season_and_terminal_clock_cannot_contradict_observed_match(tmp_path):
    from live_stat_archive import record_live_batch, record_terminal_fixture

    path = tmp_path / "data.db"
    without_season = packet()
    del without_season["league"]["season"]
    record_live_batch([without_season], received_at=_at(75), db_path=path)
    record_live_batch([packet(60)], received_at=_at(76), db_path=path)
    wrong_season = packet(90, "FT")
    wrong_season["league"]["season"] = 2025
    assert not record_terminal_fixture(wrong_season, _at(120), db_path=path)
    assert not record_terminal_fixture(packet(5, "FT"), _at(120), db_path=path)
    assert record_terminal_fixture(packet(90, "FT"), _at(121), db_path=path)
    assert not record_terminal_fixture(packet(90, "FT", score=(1, 0)), _at(120), db_path=path)
    assert _select(path, "SELECT season,final_home,result_conflict FROM fixtures") == [(2026, 0, 0)]
