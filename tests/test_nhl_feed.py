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


def test_goalie_last_slot_is_used_near_start_not_at_dinner(owner, monkeypatch):
    from scanners.completed_history import CompletedHistoryStore
    import nhl_feed
    from context_sources.nhl_reports import GOALIE

    ledger = CompletedHistoryStore(owner.parent/"sports_completed_history.db",
                                   clock=lambda: NOW.replace(hour=1))
    for i in range(7):
        assert ledger.reserve(GOALIE, f"prior-{i}", ttl=timedelta(hours=2), daily_limit=8)
    calls = transport(monkeypatch)
    for hour, expected in ((19, 0), (22, 3), (23, 3)):
        # Existing regular slots; UTC reset comes before the 01:00 UTC start.
        monkeypatch.setattr(nhl_feed, "_now", lambda h=hour: NOW.replace(hour=h, minute=15))
        nhl_feed.scheduled(owner.parent, monotonic()+120)
        assert calls.count(FANTASY) == expected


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


def _csv(people):
    import csv
    import io
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(people[0]))
    writer.writeheader()
    writer.writerows(people)
    return stream.getvalue().encode("utf-8-sig")


@pytest.mark.parametrize(("problem", "reason"), [
    ("review", "review_required"), ("late", "capture_clock"), ("unresolved", "player_identity"),
    ("other", "game_missing"), ("one_team", "team_missing"), ("missing", "no_rows"),
    ("not_eligible", "not_pregame"), ("blocked", "http_403"), ("html", "not_csv"),
    ("header", "csv_header"), ("bad_shape", "csv_shape"),
])
def test_rejected_reports_have_safe_reasons_and_leave_goalies_intact(owner, monkeypatch, problem, reason):
    import nhl_feed
    from scanners.completed_history import CompletedHistoryStore
    from test_nhl_reports import availability

    monkeypatch.delenv("PUCKAPI_KEY")
    transport(monkeypatch)
    people = availability("2026020999" if problem == "other" else "2026020001", "1", "8")
    if problem == "review":
        people[0]["review_required"] = "True"
    if problem == "late":
        people[0]["captured_at"] = (NOW+timedelta(minutes=3)).isoformat()
    if problem == "unresolved":
        people[0]["player_id_resolved"] = "False"
    if problem == "not_eligible":
        people[0]["eligible_pregame"] = "0"
    if problem == "one_team":
        people = people[2:]
    raw = _csv(people)
    content = {"html": b"<!DOCTYPE html><body>Private</body>", "header": b"game_id,Private\n",
               "missing": raw.splitlines(keepends=True)[0], "bad_shape": raw+b"2026020001,Private\n"}.get(problem, raw)
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        return Response(url, {}, status=403 if problem == "blocked" else 200, chunks=[content])

    monkeypatch.setattr(requests, "get", get)
    result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert result["issues"] == {"playerwon": reason}
    assert result["keepers"] == 1 and "playerwon" not in result["received"]
    assert len(calls) == 1 and "Private" not in str(result) and "Diagnosis" not in str(result)
    store = CompletedHistoryStore(owner.parent/"sports_completed_history.db", clock=lambda: NOW)
    assert store.request_error("playerwon", "2026-10-16") == reason


def test_csv_valid_game_survives_unrelated_malformed_game_and_token_padding(owner, monkeypatch):
    import nhl_feed
    from test_nhl_reports import availability
    monkeypatch.delenv("PUCKAPI_KEY")
    transport(monkeypatch)
    people = availability("2026020001", "1", "8")
    for p in people:
        p.update(game_id=" 2026020001 ", team_id=" "+p["team_id"], capture_type="Live",
                 eligible_pregame=" Yes ", review_required=" No ", player_id_resolved=" True ")
    content = _csv(people) + b"2026020999,incomplete\r\n"
    monkeypatch.setattr(requests, "get", lambda url, **kw: Response(url, {}, chunks=[content]))
    result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert result["keepers"] == 1 and result["listed"] == 2
    assert result["received"]["playerwon"] == 1


@pytest.mark.parametrize("previous_night", [True, False])
def test_last_playerwon_slot_is_kept_for_late_regular_update(owner, monkeypatch, previous_night):
    import nhl_feed
    from scanners.completed_history import CompletedHistoryStore
    from test_nhl_reports import availability

    monkeypatch.delenv("PUCKAPI_KEY")
    calls = []
    if previous_night:
        store = CompletedHistoryStore(owner.parent/"sports_completed_history.db",
                                      clock=lambda: NOW.replace(hour=1))
        assert store.reserve("playerwon", "2026-10-15", ttl=timedelta(hours=2), daily_limit=2)

    def fetch(source, day, key, deadline):
        if source != "playerwon":
            raise requests.Timeout()
        at = nhl_feed._now()
        calls.append(at.hour)
        return None, availability("2026020001", "1", "8") if at.hour == 22 else []

    monkeypatch.setattr(nhl_feed, "_fetch", fetch)
    # 18:15, 21:15, 00:15 Zurich in October, puck drop at 01:00 UTC.
    for hour in (16, 19, 22):
        monkeypatch.setattr(nhl_feed, "_now", lambda h=hour: NOW.replace(hour=h, minute=15))
        result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert calls == ([22] if previous_night else [16, 22])
    assert result["received"]["playerwon"] == 1 and result["listed"] == 2


def test_earlier_puck_drop_keeps_last_slot_before_game(owner, monkeypatch):
    import nhl_feed
    from test_nhl_reports import availability

    monkeypatch.delenv("PUCKAPI_KEY")
    rows, day = nhl_feed._slate(owner.parent, NOW)
    rows[0]["scheduled_start"] = NOW.replace(hour=21).isoformat()
    monkeypatch.setattr(nhl_feed, "_slate", lambda root, now: (rows, day))
    monkeypatch.setattr(nhl_feed, "_fetch", lambda *args: (None, availability("2026020001", "1", "8")))
    monkeypatch.setattr(nhl_feed, "_now", lambda: NOW.replace(hour=16))
    nhl_feed.scheduled(owner.parent, monotonic()+120)
    monkeypatch.setattr(nhl_feed, "_now", lambda: NOW)
    assert nhl_feed.scheduled(owner.parent, monotonic()+120)["received"]["playerwon"] == 1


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


def espn_injuries():
    def team(team_id, name, status, person):
        return dict(id=str(team_id), displayName=name, injuries=[dict(
            status=status, date=(NOW-timedelta(days=1)).isoformat(), athlete=dict(id=str(person)),
            longComment="Private", details=dict(type="History"))])
    return {"injuries": [team(11, "New Jersey Devils", "Out", 17),
                          team(10, "Montreal Canadiens", "Day-To-Day", 18)]}


def test_denial_switches_only_at_next_regular_slot_and_preserves_budget(owner, monkeypatch):
    import nhl_feed
    from nhl_comparison import _receipts, _side
    from context_sources.nhl_reports import selected
    from scanners.completed_history import CompletedHistoryStore
    from email.utils import format_datetime
    monkeypatch.delenv("PUCKAPI_KEY")
    calls = transport(monkeypatch)
    gets = []
    first = NOW.replace(hour=16, minute=15)
    monkeypatch.setattr(nhl_feed, "_now", lambda: first)

    def send(url, **kw):
        gets.append(url)
        if len(gets) == 1:
            return Response(url, {}, status=403)
        assert url == "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries"
        assert len(gets) == 2 and kw["stream"] and kw["allow_redirects"] is False
        response = Response(url, espn_injuries())
        response.headers = {"Date": format_datetime(nhl_feed._now(), usegmt=True)}
        return response

    monkeypatch.setattr(requests, "get", send)
    assert nhl_feed.scheduled(owner.parent, monotonic()+120)["issues"]["playerwon"] == "http_403"
    assert len(gets) == 1
    for hour in (19, 22):
        monkeypatch.setattr(nhl_feed, "_now", lambda: NOW.replace(hour=hour, minute=15))
        result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert len(gets) == 2 and len(calls) == 9
    assert result["received"]["espn-nhl"] == 1 and result["listed"] == 1
    at = nhl_feed._now()
    store = CompletedHistoryStore(owner.parent/"sports_completed_history.db", clock=lambda: at)
    assert not store.reserve("playerwon", "x", ttl=timedelta(hours=2), daily_limit=2)
    rows = _receipts(owner.parent/"context_models.db", ["2026020001"], at+timedelta(minutes=1))["2026020001"]
    assert "Private" not in str(rows) and "History" not in str(rows)
    target = dict(provider_event_id="2026020001", home_team_id="1", away_team_id="8")
    assert "espn-nhl" not in selected(rows, target, at, OVERNIGHT)
    cur = selected(rows, target, at+timedelta(minutes=1), OVERNIGHT)
    assert _side("1", [], cur, OVERNIGHT)["espn_out_count"] == 1
    assert _side("8", [], cur, OVERNIGHT)["espn_out_count"] == 0
    assert _side("1", [], cur, OVERNIGHT)["listed_out_share"] is None


@pytest.mark.parametrize("problem", ["absent", "other", "empty", "status", "duplicate", "future",
                                    "old", "blocked", "no_clock", "cache", "future_clock"])
def test_espn_unusable_never_means_no_injuries(owner, monkeypatch, problem):
    import nhl_feed
    from scanners.completed_history import CompletedHistoryStore
    from email.utils import format_datetime
    monkeypatch.delenv("PUCKAPI_KEY")
    transport(monkeypatch)
    store = CompletedHistoryStore(owner.parent/"sports_completed_history.db", clock=lambda: NOW-timedelta(days=1))
    store.reserve("playerwon", "2026-10-15", ttl=timedelta(hours=2), daily_limit=2)
    store.record("playerwon", "2026-10-15", (), error="http_403")
    doc = espn_injuries()
    a, b = doc["injuries"]
    if problem == "absent":
        doc["injuries"].pop()
    if problem == "other":
        a["displayName"] = "Ottawa Senators"
    if problem == "empty":
        a["injuries"] = []
    if problem == "status":
        a["injuries"][0]["status"] = "Private"
    if problem == "duplicate":
        b["injuries"][0]["athlete"]["id"] = "17"
    if problem == "future":
        a["injuries"][0]["date"] = (NOW+timedelta(days=1)).isoformat()
    seen = []

    def get(url, **kw):
        seen.append(url)
        resp = Response(url, doc, status=403 if problem == "blocked" else 200)
        date = NOW-timedelta(days=1) if problem == "old" else NOW
        if problem == "future_clock":
            date = NOW+timedelta(hours=1)
        resp.headers = {} if problem == "no_clock" else {"Date": format_datetime(date, usegmt=True)}
        if problem == "cache":
            resp.headers["Age"] = "86400"
        return resp

    monkeypatch.setattr(requests, "get", get)
    result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert len(seen) == 1 and result["keepers"] == 1 and "espn-nhl" in result["issues"]
    assert "espn-nhl" not in result["received"] and "Private" not in str(result)


def nightly_html():
    from context_sources.nhl_reports import _CLUBS
    parts = ["<html><body>All 32 teams · checked Oct 16, 3:45 PM ET",
             "<h1>NHL injury report</h1><p>3 players on the report right now.</p>",
             "<h2>On and off</h2><div>Off report</div><span>IR</span><h2>Atlantic</h2>"]
    for code, (_, name) in _CLUBS.items():
        parts.append("<h2><a>"+name.replace("Montreal", "Montréal")+"</a></h2>")
        if code == "NJD":
            parts.append("<div>3 out · <a>lines</a></div>")
            for i, status in enumerate(("Out", "IR", "Day-to-day")):
                parts.append(f"<div><a>Private player {i}</a><span>{status}</span></div>"
                             "<div>Defense · Undisclosed</div><p>Latest note · Oct 14</p>")
        else:
            parts.append("<div>healthy · <a>lines</a></div>")
    return "".join(parts)+"<h2>Quick answers</h2><script>Out</script></body></html>"


def test_nightly_replaces_denied_sources_without_new_budget(owner, monkeypatch):
    import nhl_feed
    from context_sources.nhl_reports import selected
    from nhl_comparison import _receipts, _side
    from scanners.completed_history import CompletedHistoryStore
    from email.utils import format_datetime
    monkeypatch.delenv("PUCKAPI_KEY")
    transport(monkeypatch)
    now = NOW.replace(hour=22)
    monkeypatch.setattr(nhl_feed, "_now", lambda: now)
    store = CompletedHistoryStore(owner.parent/"sports_completed_history.db", clock=lambda: NOW)
    for source in ("playerwon", "espn-nhl"):
        store.reserve(source, "2026-10-15", ttl=timedelta(hours=2), daily_limit=2)
        store.record(source, "2026-10-15", (), error="http_403")
    gets = []

    def get(url, **kw):
        gets.append(url)
        assert kw["stream"] and not kw["allow_redirects"] and "params" not in kw
        response = Response(url, {}, chunks=[nightly_html().encode()])
        response.headers = {"Date": format_datetime(now, usegmt=True), "Content-Type": "text/html"}
        return response

    monkeypatch.setattr(requests, "get", get)
    result = nhl_feed.scheduled(owner.parent, monotonic()+120)
    nhl_feed.scheduled(owner.parent, monotonic()+120)
    assert gets == ["https://pucknightly.com/injuries"]
    assert result["received"]["puck-nightly"] == 1
    assert result["listed"] == 2 and result["keepers"] == 1
    assert not store.reserve("playerwon", "next", ttl=timedelta(hours=2), daily_limit=2)
    after = now+timedelta(minutes=1)
    rows = _receipts(owner.parent/"context_models.db", ["2026020001"], after)["2026020001"]
    assert "Private" not in str(rows) and "Undisclosed" not in str(rows)
    target = dict(provider_event_id="2026020001", home_team_id="1", away_team_id="8")
    cur = selected(rows, target, after, OVERNIGHT)
    assert _side("1", [], cur, OVERNIGHT)["nightly_out_count"] == 2
    assert _side("8", [], cur, OVERNIGHT)["nightly_out_count"] == 0
    assert _side("1", [], cur, OVERNIGHT)["espn_out_count"] is None
    assert "puck-nightly" not in selected(rows, target, NOW+timedelta(hours=3), OVERNIGHT)


@pytest.mark.parametrize("old,new", [
    ("Oct 16", "Oct 15"), ("3:45 PM", "1:04 PM"), ("3:45 PM", "4:05 PM"),
    ("3 out", "2 out"), ("3 players", "4 players"), (">IR<", ">Unknown<"),
    ("New Jersey Devils", "Canadiens"), ("Boston Bruins", "New Jersey Devils"),
    ("Private player 1", "Private player 0"), ("healthy ·", "unknown ·"),
    ("NHL injury report", "unavailable"), ("3 out", "healthy"),
])
def test_nightly_inconsistent_is_never_treated_as_healthy(old, new):
    from context_sources.nhl_reports import PlayerWONError
    from nhl_feed import _nightly_rows
    with pytest.raises(PlayerWONError):
        _nightly_rows(nightly_html().replace(old, new), NOW)


@pytest.mark.parametrize("fault", ["redirect", "blocked", "cache", "time_order", "partial", "bad_mime", "large"])
def test_nightly_transport_never_uses_untrusted_bulletin(fault, monkeypatch):
    import nhl_feed
    from email.utils import format_datetime
    monkeypatch.setattr(nhl_feed, "_now", lambda: NOW)
    calls = []

    def get(url, **kw):
        calls.append(url)
        html = nightly_html().encode()
        if fault == "partial":
            html = html[:len(html)//2]
        if fault == "large":
            html += b" " * 2097152
        reply = Response(url, {}, chunks=[html], status=403 if fault == "blocked" else 200,
                         final_url=url+"/wrong" if fault == "redirect" else None)
        issued = NOW-timedelta(minutes=30 if fault == "time_order" else 0)
        reply.headers = {"Date": format_datetime(issued, usegmt=True), "Age": "10800" if fault == "cache" else "0",
                         "Content-Type": "application/json" if fault == "bad_mime" else "text/html; charset=utf-8"}
        return reply

    monkeypatch.setattr(requests, "get", get)
    with pytest.raises(nhl_feed.PlayerWONError):
        nhl_feed._public_report("puck-nightly", monotonic()+10)
    assert calls == ["https://pucknightly.com/injuries"]
