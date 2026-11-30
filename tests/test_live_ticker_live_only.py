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


def test_study_uses_exact_current_detail_without_replacing_published_choice(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    fixture = uefa_at_46()
    now = datetime.now(timezone.utc)
    fixture['fixture']['date'] = (now - timedelta(minutes=46)).isoformat()
    if 'timestamp' in fixture['fixture']:
        fixture['fixture']['timestamp'] = int((now - timedelta(minutes=46)).timestamp())
    ordinary, (best, _) = analyse(fixture)
    assert best is not None
    game = SimpleNamespace(id=ordinary['fixture_id'], fixture=fixture, detailed_at=now-timedelta(seconds=2))
    matches = [("ft_result", "home", .71, .69)]
    monkeypatch.setattr('live_recent_pressure.recent_pressure', lambda cur, history: {'proved': True})
    monkeypatch.setattr('live_market_comparison.paired_live_market_probabilities', lambda row, window: matches)
    recorded = []
    def writer(**kwargs):
        recorded.append(kwargs)
    feed = SimpleNamespace(current_detail=lambda *a: nullcontext(True))
    app._record_ticker_pressure_study(feed, game, ordinary, ({'earlier': True},), received_at=now, now=now,
                                      viewer_active=lambda: True, writer=writer)
    assert len(recorded) == 1 and recorded[0]['pairs'] == matches
    assert recorded[0]['fixture_id'] == game.id and recorded[0]['snapshot_at'] == now
    assert ordinary['model_version'] == best[1]['model_version'] == 'live-restspiel-xg-neutral-split-v1'
    for current, active in ((False, True), (True, False)):
        feed.current_detail = lambda *a: nullcontext(current)
        app._record_ticker_pressure_study(feed, game, ordinary, ({'earlier': True},), received_at=now, now=now,
                                          viewer_active=lambda: active, writer=writer)
    assert len(recorded) == 1


def test_verified_recent_ticker_details_create_a_research_window_only(tmp_path):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from live_pressure_study import live_pressure_study_report, record_live_pressure_pair
    from live_tip_ledger import live_tip_stats
    from test_live_recent_pressure import _detail

    fixture = _detail(60, home=(1.8, 5, 11, 4))
    prior = _detail(55)
    instant = datetime.now(timezone.utc)
    kickoff = instant - timedelta(minutes=75)
    fixture['fixture']['date'] = prior['fixture']['date'] = kickoff.isoformat()
    ordinary, _ = app._analyze_ticker_fixture(fixture, object())
    assert ordinary['model_version'] == 'live-restspiel-xg-neutral-split-v1'
    feed = SimpleNamespace(current_detail=lambda *a: nullcontext(True))
    game = SimpleNamespace(id=ordinary['fixture_id'], fixture=fixture, detailed_at=instant)
    ledger = tmp_path / 'live.db'
    app._record_ticker_pressure_study(feed, game, ordinary, (prior,), received_at=instant, now=instant,
        viewer_active=lambda: True, writer=lambda **kw: record_live_pressure_pair(**kw, db_path=ledger))
    report = live_pressure_study_report(db_path=ledger, as_of=instant)
    assert report['overall']['windows'] == 1
    assert report['overall']['decided'] == 0 and report['overall']['open'] > 1
    assert all(not any(counts.values()) for counts in live_tip_stats(ledger).values())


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
