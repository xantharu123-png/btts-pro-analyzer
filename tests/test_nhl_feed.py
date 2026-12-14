"""Offline contract for the two regular systemd owners only."""
from datetime import timedelta
import json
from time import monotonic

import pytest
import requests

from context_sources.nhl import append_nhl_boxscore_batch
from test_nhl_capture import body, Response
from test_nhl_overnight_window import OVERNIGHT
from test_nhl_refresh import slate as _slate  # noqa: F401
from test_nhl_reports import reports, NOW

FANTASY = "https://nhlfantasydata.com/mcp"
PUCK = "https://mcp.puckapi.com/v1/get_injuries"


@pytest.fixture
def owner(tmp_path, monkeypatch, _slate):
    import nhl_feed
    rows, _ = _slate
    publication = tmp_path/"wettfinder_latest.json"
    publication.write_text(json.dumps({"model_candidates": rows}), encoding="utf-8")
    future = dict(body(1, home=1, away=8), startTimeUTC=OVERNIGHT.isoformat())
    append_nhl_boxscore_batch(tmp_path/"context_models.db", ((future, future["id"], NOW-timedelta(hours=1)),),
                              max_new_payload_bytes=50000)
    monkeypatch.setenv("PUCKAPI_KEY", "fixture-only")
    monkeypatch.setattr(nhl_feed, "_now", lambda: NOW)
    return publication


def transport(monkeypatch, *, error=None):
    _, goalies, injuries = reports()
    game = goalies["games"][0]
    game.update(nhl_game_id=2026020001, start_time=OVERNIGHT.isoformat(), home_team="NJD", away_team="MTL")
    injuries["injuries"][0].update(team="MTL")
    calls = []

    def send(url, **kw):
        calls.append(url)
        assert kw["stream"] and kw["allow_redirects"] is False
        if url == error:
            raise requests.Timeout("private response must not be journaled")
        if url == FANTASY:
            assert "x-api-key" not in kw["headers"]
            request = kw["json"]
            if request["method"] == "initialize":
                return Response(url, {"jsonrpc": "2.0", "id": request["id"],
                                      "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}}})
            if request["method"] == "notifications/initialized":
                return Response(url, {}, status=202)
            assert request["method"] == "tools/call"
            assert request["params"] == {"name": "get_starting_goalies", "arguments": {"date": "2026-10-16"}}
            return Response(url, {"jsonrpc": "2.0", "id": request["id"],
                                  "result": {"structuredContent": goalies, "content": []}})
        assert url == PUCK and kw["headers"]["x-api-key"] == "fixture-only"
        assert kw["json"] == {"date": "2026-10-16"}
        return Response(url, {"data": injuries})

    monkeypatch.setattr(requests, "post", send)
    return calls


def test_cached_day_pair_not_rescanned_or_duplicated(owner, monkeypatch):
    import nhl_feed
    from nhl_comparison import _receipts
    before = owner.read_bytes()
    calls = transport(monkeypatch)
    report = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert report["keepers"] == 1 and report["listed"] == 1
    assert sorted(calls) == [PUCK] + [FANTASY]*3
    nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert len(calls) == 4
    ledger = _receipts(owner.parent/"context_models.db", ["2026020001"], NOW+timedelta(minutes=1))
    assert {r["source"] for r in ledger["2026020001"]} == {"nhl", "nhl-fantasy-data", "puckapi"}
    assert owner.read_bytes() == before


def test_failures_consume_both_daily_budgets_and_reset_at_utc_midnight(owner, monkeypatch):
    import nhl_feed
    from context_sources.nhl_reports import GOALIE, INJURY

    attempts = []

    def outage(source, day, key, deadline):
        attempts.append((source, day))
        raise requests.Timeout()

    monkeypatch.setattr(nhl_feed, "_fetch", outage)
    midnight = OVERNIGHT - timedelta(hours=1)  # Still 16 October in New York.

    def tick(at):
        monkeypatch.setattr(nhl_feed, "_now", lambda: at)
        return nhl_feed.scheduled(owner.parent, monotonic()+120)["issues"]

    # Nine attempts spaced beyond the 30-minute retry delay. Each tick opens
    # the same persistent ledger again, just as separate service runs do.
    for i in range(9):
        tick(midnight - timedelta(minutes=31*(9-i)))
    assert attempts.count((INJURY, "2026-10-16")) == 2
    assert attempts.count((GOALIE, "2026-10-16")) == 8
    assert tick(midnight - timedelta(seconds=1)) == {}
    assert len(attempts) == 10
    assert tick(midnight) == {GOALIE: "Timeout"}
    assert attempts[10:] == [(GOALIE, "2026-10-16")]
    assert tick(midnight + timedelta(minutes=1)) == {}
    assert len(attempts) == 11


@pytest.mark.parametrize("error", [FANTASY, PUCK, "missing"])
def test_independent_provider_outage_never_leaks_details(owner, monkeypatch, error):
    import nhl_feed
    calls = transport(monkeypatch, error=error)
    if error == "missing":
        monkeypatch.delenv("PUCKAPI_KEY")
        def offline(*args, **kwargs):
            raise requests.Timeout("private")
        monkeypatch.setattr(requests, "get", offline)
    report = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert report["keepers"] == (0 if error == FANTASY else 1)
    assert report["listed"] == (1 if error == FANTASY else 0)
    assert ("puckapi" in report["issues"]) == (error == PUCK)
    if error == "missing":
        assert report["issues"] == {"playerwon": "Timeout"}
    assert len(calls) == {FANTASY: 2, PUCK: 4, "missing": 3}[error]
    assert "private" not in str(report) and "fixture-only" not in str(report)


def test_no_key_uses_one_day_csv_without_posting_identity_or_scanning(owner, monkeypatch):
    import nhl_feed
    from nhl_comparison import _receipts
    from test_nhl_reports import availability
    import csv
    import io

    monkeypatch.delenv("PUCKAPI_KEY")
    calls = transport(monkeypatch)
    stream = io.StringIO()
    rows = availability("2026020001", "1", "8")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    gets = []

    def send(url, **kw):
        gets.append(url)
        assert url == "https://www.playerwon.ca/data/nhl/availability/"
        assert kw["params"] == dict(dataset="players", season="20262027", start="2026-10-16",
                                     end="2026-10-16", capture_type="live", download="csv")
        assert kw["stream"] and not kw["allow_redirects"] and "fixture-only" not in str(kw)
        return Response(url, {}, chunks=[stream.getvalue().encode()])

    monkeypatch.setattr(requests, "get", send)
    result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert result["keepers"] == 1 and result["listed"] == 2
    assert result["received"]["playerwon"] == 1
    nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert len(gets) == 1 and calls == [FANTASY]*3
    items = _receipts(owner.parent/"context_models.db", ["2026020001"], NOW+timedelta(minutes=1))
    assert any(r["source"] == "playerwon" for r in items["2026020001"])


def test_slow_injury_body_cannot_block_goalies(owner, monkeypatch):
    import nhl_feed
    from threading import Event
    calls = transport(monkeypatch)
    send = requests.post
    release, blocked = Event(), Event()

    def slow(url, **kw):
        response = send(url, **kw)
        if url == PUCK:
            stream = response.iter_content

            def trickle(**params):
                blocked.set()
                release.wait(timeout=1.5)
                yield from stream(**params)

            response.iter_content = trickle
        return response

    monkeypatch.setattr(requests, "post", slow)
    monkeypatch.setattr(nhl_feed, "FETCH_SECONDS", .25, raising=False)
    try:
        report = nhl_feed.scheduled(owner.parent, monotonic()+120)
        assert blocked.is_set()
        assert report["issues"].get("puckapi") == "TimeoutError"
        assert report["keepers"] == 1 and report["listed"] == 0
        assert calls.count(FANTASY) == 3
    finally:
        release.set()


@pytest.mark.parametrize("problem", ["partial", "started", "altered", "deadline", "empty"])
def test_no_transport_without_time_and_bound_sides(owner, monkeypatch, problem):
    import nhl_feed
    entries = json.loads(owner.read_bytes())
    if problem == "partial":
        entries["model_candidates"].pop()
    elif problem == "started":
        monkeypatch.setattr(nhl_feed, "_now", lambda: OVERNIGHT)
    elif problem == "altered":
        entries["model_candidates"][0]["competitor_a"] = "OTHER"
    elif problem == "empty":
        entries["model_candidates"] = []
    owner.write_text(json.dumps(entries), encoding="utf-8")
    calls = transport(monkeypatch)
    nhl_feed.scheduled(owner.parent, monotonic()+(0 if problem == "deadline" else 120))
    assert not calls


def test_only_regular_service_modes(monkeypatch, tmp_path):
    import wettfinder_automation as app
    import nhl_feed
    import sys
    monkeypatch.setattr(app, "STATE_PATH", tmp_path/"wettfinder_latest.json")
    monkeypatch.setenv("INVOCATION_ID", "a"*32)
    monkeypatch.delenv("BETBOY_HANDBALL_PILOT", raising=False)
    monkeypatch.setattr(app, "refresh_prices_only", lambda **kw: {"errors": 0})
    monkeypatch.setattr(app, "_report_disk_headroom", lambda: False)
    monkeypatch.setattr(app, "run_wettfinder", lambda **kw: dict(generated_at=NOW.isoformat(), candidates=[],
        model_candidates=[], sources={"football": dict(status="ok", due_reason="", context_status="ok",
        discovery_scope="all")}, bookmaker_data_used=False))
    calls = []
    monkeypatch.setattr(nhl_feed, "scheduled", lambda root, deadline: calls.append(root) or {})
    for argv in ([], ["--quotes-only", "--quote-sport", "all"], ["--force-football"], ["--quotes-only"]):
        monkeypatch.setattr(sys, "argv", ["wettfinder_automation.py", *argv])
        assert app.main() == 0
    monkeypatch.delenv("INVOCATION_ID")
    assert app.main([]) == 0
    assert calls == [tmp_path, tmp_path]
