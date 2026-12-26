"""Replay the unattended job against a closed network and isolated evidence."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import sqlite3
from contextlib import closing

import pytest

import api_budget
import live_football_readiness
from scripts import run_live_stats as job

START = datetime(2026, 12, 25, 23, 40, tzinfo=timezone.utc)


def fixture(fid=501, start=START):
    return SimpleNamespace(fixture_id=fid, kickoff=start, league_id=39,
                           home_id=None, away_id=None, home_team="Home", away_team="Away")


def packet(fid=501, status="1H"):
    return {
        "fixture": {"id": fid, "date": START.isoformat(),
                    "status": {"short": status, "elapsed": 90 if status == "FT" else 31}},
        "league": {"id": 39, "season": 2026},
        "teams": {"home": {"id": 7, "name": "Home"}, "away": {"id": 8, "name": "Away"}},
        "goals": {"home": 0, "away": 0}, "score": {"fulltime": {"home": 0, "away": 0}},
        "events": [], "statistics": [
            {"team": {"id": team}, "statistics": [
                {"type": name, "value": value}
                for name, value in zip(("Total Shots", "Shots on Goal", "Corner Kicks",
                                        "Red Cards", "expected_goals"), (7, 3, 2, 0, "0.65"))
            ]} for team in (7, 8)],
    }


@pytest.fixture
def sim(tmp_path, monkeypatch):
    s = SimpleNamespace(now=START + timedelta(minutes=31), games=[fixture()], spent=0,
                        foreground=None, ready=True, calls=[], rows=[packet()], code=200)
    s.db = tmp_path / "archive.db"
    s.state = tmp_path / "wait.json"
    monkeypatch.setattr(job, "scheduled_fixtures", lambda now: s.games)
    monkeypatch.setattr(job, "load_app_config", lambda: SimpleNamespace(api_football_key="offline"))
    monkeypatch.setattr(api_budget, "live_ticker_activity", lambda now: (s.spent, s.foreground))
    monkeypatch.setattr(live_football_readiness, "jobs_idle", lambda: s.ready)

    def receive(url, **kw):
        s.calls.append((kw["label"], kw["params"]))
        assert url.endswith("/fixtures") and kw["allow_redirects"] is False
        return SimpleNamespace(status_code=s.code, json=lambda: dict(
            get="fixtures", errors=[], parameters=kw["params"], response=s.rows,
            results=len(s.rows), paging=dict(current=1, total=1)))
    monkeypatch.setattr(api_budget, "api_football_get", receive)
    s.run = lambda: job.collect(clock=lambda: s.now, archive_path=s.db, state_path=s.state)
    return s


def test_closed_tab_records_only_real_statistics_and_ft_without_any_discovery(sim):
    assert sim.run()["written"] == 1
    assert sim.calls == [("live-ticker:background", {"ids": "501"})]
    sim.now = START + timedelta(minutes=112)
    sim.rows = [packet(status="FT")]
    assert sim.run()["written"] == 1
    sim.now += timedelta(minutes=2)
    sim.run()
    assert len(sim.calls) == 2
    with closing(sqlite3.connect(sim.db)) as db:
        assert db.execute("""SELECT minute,home_shots,away_target,home_corners,away_xg
            FROM live_samples JOIN live_xg_v1 USING(fixture_id,phase,minute,extra)""").fetchall() == [
                (31, 7, 3, 2, .65)]
        assert db.execute("SELECT final_home,final_away,final_home_corners FROM fixtures").fetchone() == (0, 0, 2)
        assert db.execute("SELECT count(*) FROM live_phase_pairs_v2").fetchone()[0] == 0


def test_no_games_outside_window_active_tab_worker_and_cap_never_call(sim):
    sim.games = [fixture(500, sim.now + timedelta(seconds=1)), fixture(501, sim.now - timedelta(hours=3))]
    sim.run()
    sim.games = [fixture()]
    sim.foreground = sim.now - timedelta(seconds=65)
    sim.run()
    sim.foreground = None
    sim.ready = False
    sim.run()
    sim.ready = True
    sim.spent = 500
    sim.run()
    assert sim.calls == [] and not sim.db.exists()


def test_43_known_games_batch_by_twenty_and_stop_on_remaining_budget(sim):
    sim.games = [fixture(i) for i in range(501, 544)]
    sim.spent = 498
    sim.run()
    assert [len(params["ids"].split("-")) for _, params in sim.calls] == [20, 20]
    assert all(label == "live-ticker:background" for label, _ in sim.calls)


def test_no_leak_from_wrong_league_teams_kickoff_or_unrequested_siblings(sim):
    sim.games = [fixture(i) for i in range(501, 505)]
    sim.rows = [packet(i) for i in range(501, 506)]
    sim.rows[1]["league"]["id"] = 78
    sim.rows[2]["teams"]["home"]["name"] = "Other"
    sim.rows[3]["fixture"]["date"] = (START - timedelta(minutes=1)).isoformat()
    assert sim.run()["written"] == 1
    with closing(sqlite3.connect(sim.db)) as db:
        assert db.execute("SELECT id FROM fixtures").fetchall() == [(501,)]


@pytest.mark.parametrize("status", ["NS", "HT", "PST", "CANC", "FT"])
def test_no_samples_or_repeated_queries_for_breaks_and_non_games(sim, status):
    sim.rows = [packet(status=status)]
    sim.run()
    sim.now += timedelta(minutes=2)
    sim.run()
    assert len(sim.calls) == 1 and not sim.db.exists()
    sim.now += timedelta(minutes=6)
    sim.run()
    assert len(sim.calls) == (2 if status in {"NS", "HT"} else 1)


def test_provider_error_stops_the_cycle_and_never_fabricates_samples(sim):
    sim.code = 429
    sim.games = [fixture(i) for i in range(501, 544)]
    assert sim.run()["status"] == "provider_error"
    assert len(sim.calls) == 1 and not sim.db.exists()


def test_malformed_phase_and_missing_packets_back_off_instead_of_flooding(sim):
    sim.games = [fixture(501), fixture(502), fixture(503)]
    sim.rows = [packet(501), packet(503)]
    sim.rows[0]["fixture"]["status"] = "broken"
    assert sim.run()["written"] == 1
    sim.now += timedelta(minutes=2)
    sim.run()
    assert sim.calls[-1] == ("live-ticker:background", {"ids": "503"})


def test_viewer_takes_over_between_batches_then_releases_the_collector(sim, monkeypatch):
    sim.games = [fixture(i) for i in range(501, 544)]
    monkeypatch.setattr(api_budget, "live_ticker_activity",
                        lambda now: (1, sim.now if sim.calls else None))
    assert sim.run()["status"] == "viewer" and len(sim.calls) == 1
    monkeypatch.setattr(api_budget, "live_ticker_activity",
                        lambda now: (1, sim.now - timedelta(seconds=91)))
    sim.rows = []
    assert sim.run()["status"] == "ok" and len(sim.calls) > 1


def test_respect_existing_archive_results_even_without_private_wait_file(sim):
    sim.run()
    sim.now = START + timedelta(minutes=111)
    job.archive.record_terminal_fixture(packet(status="FT"), sim.now, db_path=sim.db)
    sim.now += timedelta(minutes=2)
    sim.run()
    assert len(sim.calls) == 1


def test_corrupt_schedule_does_not_leak_details_or_attempt_http(sim, monkeypatch, capsys):
    def broken(now):
        raise sqlite3.OperationalError("private detail")
    monkeypatch.setattr(job, "scheduled_fixtures", broken)
    assert job.main() == 1 and not sim.calls
    assert "private detail" not in capsys.readouterr().out
