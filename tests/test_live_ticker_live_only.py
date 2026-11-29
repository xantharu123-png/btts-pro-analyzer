from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

import app
from test_live_football_source import native


def uefa_at_46():
    fixture = native()
    fixture["league"].update(id=3, name="Europa League")
    fixture["fixture"]["status"].update(elapsed=46, extra=None)
    fixture["goals"].update(home=4, away=0)
    fixture["score"]["halftime"] = dict(fixture["goals"])
    fixture["events"] = [
        {"time": {"elapsed": minute}, "team": {"id": 1}, "type": "Goal", "detail": "Normal Goal"}
        for minute in (8, 17, 28, 40)
    ]
    for team_stats in fixture["statistics"]:
        home = team_stats["team"]["id"] == 1
        values = {"expected_goals": .84 if home else .28, "Red Cards": 0,
                  "Total Shots": 8 if home else 9, "Shots on Goal": 6 if home else 2}
        team_stats["statistics"] = [{"type": key, "value": val} for key, val in values.items()]
    return fixture


def analyse(fixture, *, age=1):
    ordinary, separate = app._analyze_ticker_fixture(fixture, object())
    return ordinary, app._assess_live_fixture(fixture, ordinary, separate, age=age, freemode=False)


def test_uefa_can_publish_from_verified_live_data_without_any_prior_or_http(monkeypatch):
    import live_football_priors
    import requests
    from scanners.ultra_live_scanner_v3 import UltraLiveScanner

    def forbidden(*_a, **_kw):
        pytest.fail("an automatic live tip must not read a prior or start another request")

    monkeypatch.setattr(live_football_priors, "stored_goal_priors", forbidden)
    monkeypatch.setattr(UltraLiveScanner, "_get_prematch_goal_priors", forbidden)
    monkeypatch.setattr(requests.sessions.Session, "request", forbidden)
    fixture = uefa_at_46()
    ordinary, (best, reason) = analyse(fixture)
    assert ordinary["model_version"] == "live-restspiel-xg-neutral-split-v1"
    assert best is not None and reason == "Live-Tipp"
    candidate, row, _ = best
    assert not candidate.model_ready
    assert row["live_comparison"]["market"] not in {"next_goal", "ft_total"}
    assert "6:2 Schüsse aufs Tor" in row["live_comparison"]["reason"]
    assert "gleich verteilten Torchancen" in row["live_comparison"]["reason"]


@pytest.mark.parametrize("fault", ["equal", "missing-xg", "goal-log", "red-log", "old"])
def test_score_alone_or_unsupported_snapshot_is_not_a_tip(fault):
    fixture = deepcopy(uefa_at_46())
    if fault == "equal":
        fixture["statistics"][0]["statistics"][0]["value"] = .84
    elif fault == "missing-xg":
        fixture["statistics"][0]["statistics"].pop(0)
    elif fault == "goal-log":
        fixture["events"].pop()
    elif fault == "red-log":
        fixture["statistics"][0]["statistics"][1]["value"] = 1
    _, (best, status) = analyse(fixture, age=121 if fault == "old" else 1)
    assert best is None and "Vorabprognose" not in status
    if fault == "equal":
        assert status == "Geprüft – kein Tipp"


@pytest.mark.parametrize("minutes_ago", [2, 240, 22 * 60])
def test_fresh_receipt_cannot_make_a_contradictory_kickoff_current(minutes_ago):
    fixture = uefa_at_46()
    fixture["fixture"]["date"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    _, (best, status) = analyse(fixture)
    assert best is None
    assert status == "Spielzeit und Anpfiff passen nicht zusammen"


def test_pressure_preview_builds_one_open_market_from_current_and_prior_native_stats(monkeypatch, tmp_path):
    import sqlite3

    import requests
    import live_tip_ledger
    from live_tip_surface import record_visible_analysis
    from live_market_comparison import LIVE_PRESSURE_MODEL_VERSION, compare_live_markets

    monkeypatch.setattr(requests.sessions.Session, "request", lambda *a, **k: pytest.fail("unexpected network"))
    fixture = native()
    fixture["events"].pop()  # 11 v 11
    previous = deepcopy(fixture)
    previous["fixture"]["status"]["elapsed"] = 53
    for row, xg, count in ((fixture, "1.40", 10), (previous, "0.70", 7)):
        for team in row["statistics"]:
            team["statistics"] = [{"type": name, "value": value} for name, value in {
                "expected_goals": xg, "Total Shots": count, "Shots on Goal": count - 5,
                "Corner Kicks": count - 6, "Red Cards": 0,
            }.items()]
    baseline, separate = app._analyze_ticker_fixture(fixture, object())
    assert app._assess_live_fixture(fixture, baseline, separate, age=0, freemode=False)[0] is None
    updated = app._ticker_pressure_analysis(fixture, baseline, (previous,))
    assert updated["model_version"] == LIVE_PRESSURE_MODEL_VERSION
    best, status = app._assess_live_fixture(fixture, updated, separate, age=0, freemode=False)
    assert status == "Live-Tipp" and best[0].forecast_available and not best[0].model_ready
    assert "Letzte 7 Spielminuten" in best[1]["live_comparison"]["reason"]
    leader = compare_live_markets(updated)[0]
    assert (best[1]["live_comparison"]["market"], best[1]["live_comparison"]["side"]) == (leader.market, leader.side)
    assert app._ticker_pressure_analysis(fixture, baseline, ()) is None

    db = tmp_path / "displayed.db"
    write_receipt = live_tip_ledger.record_displayed_live_tip
    monkeypatch.setattr(live_tip_ledger, "record_displayed_live_tip", lambda **kw: write_receipt(**kw, db_path=db))
    candidate, model_row, red = best
    record_visible_analysis(candidate, model_row, snapshot_at=datetime.now(timezone.utc), age_seconds=0, red=red)
    with sqlite3.connect(db) as connection:
        evidence, = connection.execute("SELECT model_version,policy_version,market,side FROM live_tips").fetchall()
    assert evidence == (LIVE_PRESSURE_MODEL_VERSION, "first-displayed-live-market-recent-pressure-regulation-v2",
                        leader.market, leader.side)
