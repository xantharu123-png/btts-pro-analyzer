"""Closed-tab predictions must use the real UI policy, never its display ledger."""
from contextlib import closing
from datetime import timedelta
import sqlite3

import pytest

from test_live_background import START, packet, sim  # noqa: F401
from scripts import run_live_stats as job


def observation(minute, *, strong=False):
    row = packet(status="2H")
    row["fixture"]["status"].update(elapsed=minute, extra=None)
    row["score"] = {"halftime": {"home": 1, "away": 0}}
    row["goals"]["home"] = 1
    row["events"] = [goal(31)]
    for group, values in zip(row["statistics"], (
        (11, 5, 4, 0, 1.30) if strong else (5, 2, 1, 0, .32),
        (7, 2, 2, 0, .37) if strong else (5, 2, 2, 0, .35),
    )):
        for field, value in zip(group["statistics"], values):
            field["value"] = value
    return row


def goal(minute, team=7):
    return {"type": "Goal", "detail": "Normal Goal", "time": {"elapsed": minute}, "team": {"id": team}}


def feed(sim, *, fault=None):
    # The timer starts a new process every two minutes. No in-memory history.
    rows = []
    for i, minute in enumerate((54, 56, 58, 60)):
        row = observation(minute, strong=minute == 60)
        if fault:
            fault(row, i)
        rows.append(row)
        sim.now = START + timedelta(minutes=69 + i * 2, seconds=i)
        sim.rows = [row]
        report = sim.run()
    return report, rows


def tips(sim):
    with closing(sqlite3.connect(sim.db)) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute("SELECT * FROM live_automatic_tips_v1")]


def finished():
    ft = packet(status="FT")
    ft["goals"]["home"] = ft["score"]["fulltime"]["home"] = 2
    ft["events"] = [goal(31), goal(82)]
    return ft


def test_first_unattended_pick_matches_tab_and_settles_without_new_requests(sim, monkeypatch):
    import app
    import live_tip_ledger
    from live_recent_pressure import assess_recent_pressure

    def forbidden(*args, **kwargs):
        pytest.fail("a calculation is not a display, nor a new provider request")

    monkeypatch.setattr(live_tip_ledger, "record_displayed_live_tip", forbidden)
    monkeypatch.setattr(live_tip_ledger, "_response", forbidden)
    report, rows = feed(sim)
    window, status = assess_recent_pressure(rows[-1], rows[:-1])
    assert status == "ready"
    (candidate, item, _), _ = app._assess_live_fixture(
        rows[-1], *app._analyze_ticker_fixture(rows[-1], None), age=0, freemode=False, recent_window=window)
    assert report["automatic_new"] == 1
    tip, = tips(sim)
    assert tip["status"] == "open" and tip["minute"] == 60
    assert tip["model_version"] == item["model_version"]
    assert tip["probability"] == pytest.approx(candidate.model_probability / 100)
    assert (tip["market"], tip["side"]) == tuple(item["live_comparison"][k] for k in ("market", "side"))
    assert tip["selection"] == candidate.selection
    sim.now += timedelta(minutes=2)
    sim.rows = [observation(62, strong=True)]
    sim.run()
    assert tips(sim) == [tip]
    sim.now = START + timedelta(minutes=110)
    sim.rows = [finished()]
    assert sim.run()["automatic_settled"] == 1
    result, = tips(sim)
    assert result["status"] == "won" and result["result_home"] == 2
    assert result["computed_at"] == tip["computed_at"]
    sim.run()
    assert len(sim.calls) == 6 and all(c == ("live-ticker:background", {"ids": "501"}) for c in sim.calls)
    assert not (sim.db.parent / "live_displayed_tips.db").exists()


@pytest.mark.parametrize("defect", [
    "empty", "no-xg", "no-corners", "reversal", "revision", "goal", "gap", "fast-clock",
    "foreign", "swap", "half", "no-pressure", "stale", "red-card",
])
def test_no_pick_when_recent_evidence_is_not_proved(sim, defect):
    for i, minute in enumerate((54, 56, 58, 60)):
        row = observation(minute, strong=i == 3 and defect != "no-pressure")
        sim.now = START + timedelta(minutes=minute + 15)
        if i == 1:
            if defect == "empty":
                row["statistics"] = []
            if defect == "no-xg":
                row["statistics"][0]["statistics"].pop()
            if defect == "no-corners":
                row["statistics"][1]["statistics"][2]["value"] = None
            if defect == "reversal":
                row["statistics"][0]["statistics"][-1]["value"] = 1.25
            if defect == "goal":
                row["events"][0]["time"]["elapsed"] = 30
            if defect == "red-card":
                row["events"].append({"type": "Card", "team": {"id": 8}, "detail": "Red Card",
                                      "time": {"elapsed": 54}, "player": {"id": 5}})
                row["statistics"][1]["statistics"][3]["value"] = 1
            if defect == "gap":
                continue
            if defect == "fast-clock":
                sim.now -= timedelta(seconds=70)
            if defect == "revision":
                sim.rows = [row]
                sim.run()
                sim.now += timedelta(seconds=5)
                row["statistics"][1]["statistics"][-1]["value"] = .348
        if i == 3:
            if defect == "foreign":
                row["league"]["season"] -= 1
            if defect == "swap":
                row["teams"]["home"]["id"], row["teams"]["away"]["id"] = 8, 7
            if defect == "half":
                row["fixture"]["status"]["short"] = "HT"
        sim.rows = [row]
        if defect == "stale" and i == 3:
            job.archive.record_live_batch([row], received_at=sim.now, db_path=sim.db,
                                          automatic_clock=lambda: sim.now + timedelta(seconds=121))
        else:
            sim.run()
    assert not tips(sim)


def test_terminal_from_forecast_or_tab_settles_once_and_conflicts_do_not_count(sim):
    feed(sim)
    now = START + timedelta(minutes=108)
    ft = finished()
    ft["goals"]["home"] = ft["score"]["fulltime"]["home"] = 1
    ft.pop("events")
    job.archive.record_terminal_fixture(ft, now, db_path=sim.db)
    assert tips(sim)[0]["status"] == "lost"
    before = tips(sim)
    job.archive.record_live_batch([ft], received_at=now + timedelta(seconds=10), db_path=sim.db)
    assert tips(sim) == before
    job.archive.record_terminal_fixture(finished(), now + timedelta(minutes=1), db_path=sim.db)
    assert tips(sim)[0]["status"] == "conflict"
    assert len(sim.calls) == 4


@pytest.mark.parametrize("phase", ["FT", "AET", "PEN"])
def test_late_result_reuses_forecast_batch_even_after_ticker_window(sim, monkeypatch, phase):
    import live_stat_archive
    import test_forecast_evidence_settlement as regular

    # Bind both jobs to the same fixture, with the forecast run AFTER the match.
    db = sim.db.parent / "forecasts.db"
    monkeypatch.setattr(live_stat_archive, "DB_PATH", sim.db)
    monkeypatch.setattr(regular, "START", START)
    monkeypatch.setattr(regular, "DECISION", START - timedelta(hours=2))
    monkeypatch.setattr(regular, "NOW", START + timedelta(hours=3))
    forecast = regular.football_row(501)
    forecast.update(home_id=7, away_id=8, home_team="Home", away_team="Away")
    regular.record(db, monkeypatch, [forecast])
    feed(sim)

    class Results(regular.FootballProvider):
        def details_by_fixture(self, ids):
            self.calls.append(("details", tuple(ids)))
            row = finished()
            if phase != "FT":
                row["fixture"]["status"].update(short=phase, elapsed=120)
                row["score"]["fulltime"] = {"home": 1, "away": 1}
                row["goals"]["away"] = 1
            return {501: row}

    provider = Results()
    assert regular.run(db, football_provider=provider)["terminal_results"] == 1
    assert provider.calls == [("details", (501,))]
    assert tips(sim)[0]["status"] == ("won" if phase == "FT" else "lost")
    with closing(sqlite3.connect(sim.db)) as conn:
        assert conn.execute("SELECT final_home FROM fixtures").fetchone() == ((2,) if phase == "FT" else (None,))


@pytest.mark.parametrize("status", ["CANC", "ABD", "AWD", "WO"])
def test_cancelled_is_not_a_loss(sim, status):
    feed(sim)
    job.archive.record_terminal_fixture(packet(status=status), sim.now + timedelta(minutes=3), db_path=sim.db)
    assert tips(sim)[0]["status"] == "void"


@pytest.mark.parametrize("fault", ["absent", "wrong_fixture", "missing_goal", "score_mismatch", "early"])
def test_next_scorer_needs_complete_native_timeline_and_counts_added_time(sim, monkeypatch, fault):
    import live_market_comparison as comparison

    def next_home(ordinary, window, *, league):
        return [comparison.LiveMarketPick("next_scorer", "home", "Nächstes Tor: Home", .65, .45)]

    monkeypatch.setattr(comparison, "compare_public_anchor", next_home)
    feed(sim)
    assert tips(sim)[0]["market"] == "next_scorer"
    now = START + timedelta(minutes=110)
    row = finished()
    if fault == "absent":
        row.pop("events")
    elif fault == "wrong_fixture":
        row["events"][-1]["fixture_id"] = 999
    elif fault == "missing_goal":
        row["events"].pop()
    elif fault == "score_mismatch":
        row["score"]["fulltime"]["away"] = 1
    elif fault == "early":
        row["fixture"]["status"]["elapsed"] = 86
    job.archive.record_terminal_fixture(row, now, db_path=sim.db)
    assert tips(sim)[0]["status"] == "open"
    ft = finished()
    ft["events"][-1]["time"].update(elapsed=90, extra=4)
    job.archive.record_live_batch([ft], received_at=now + timedelta(seconds=30), db_path=sim.db)
    receipt, = tips(sim)
    assert receipt["status"] == "won" and receipt["result_next"] == "home" and receipt["result_minute"] == 94
    assert len(sim.calls) == 4


@pytest.mark.parametrize("phase", ["AET", "PEN"])
def test_never_use_extra_time_score_to_settle_regulation(sim, phase):
    feed(sim)
    ft = finished()
    ft["fixture"]["status"].update(short=phase, elapsed=120)
    ft["score"].pop("fulltime")
    now = START + timedelta(minutes=140)
    job.archive.record_live_batch([ft], received_at=now, db_path=sim.db)
    assert tips(sim)[0]["status"] == "open"
    ft["score"]["fulltime"] = dict(home=1, away=1)
    ft["goals"]["away"] = 1
    job.archive.record_live_batch([ft], received_at=now + timedelta(seconds=3), db_path=sim.db)
    assert tips(sim)[0]["status"] == "lost"
