"""One optional calendar projection from the normal football discovery call."""

from datetime import date, datetime, timezone
from unittest.mock import Mock

import pytest
import requests

import challenge_15k as challenge
from context_sources.football_capture import capture_football_worker


NOW = datetime(2026, 12, 25, 20, tzinfo=timezone.utc)
DAY = date(2026, 12, 26)


def game(fid, when):
    return {
        "fixture": {"id": fid, "date": when, "status": {"short": "NS"}},
        "teams": {
            "home": {"id": fid, "name": "Home"},
            "away": {"id": 99, "name": "Away"},
        },
        "league": {"id": 78, "season": 2026},
        "goals": {"home": None, "away": None},
    }


def provider(monkeypatch, rows):
    reply = Mock(status_code=200)
    reply.json.return_value = {
        "errors": [],
        "response": rows,
        "results": len(rows),
        "paging": {"current": 1, "total": 1},
    }
    get = Mock(return_value=reply)
    monkeypatch.setattr(challenge, "api_football_get", get)
    p = challenge.ChallengeDataProvider("", None)
    p._rate_limit = lambda: None
    p._context_received_at = Mock(return_value=NOW)
    return p, get


def test_week_opt_in_uses_one_ns_request_and_keeps_native_context_scope(
    monkeypatch, tmp_path
):
    today = game(11, "2026-12-25T23:05:00+00:00")
    later = game(12, "2026-12-26T23:04:00+00:00")
    last = game(13, "2027-01-02T22:59:00+00:00")
    rows = [today, later, last]
    p, get = provider(monkeypatch, rows)
    p.week_calendar_sink = Mock()
    with capture_football_worker(p, path=tmp_path / "context.db") as capture:
        assert p.upcoming_fixtures(78, 2026, DAY) == [today]
        assert not capture.wanted
        assert len(capture.receipts) == 1
    assert capture.report()["status"] == "no_receipts"
    assert get.call_count == p._context_received_at.call_count == 1
    assert get.call_args.kwargs["params"] == {
        "from": "2026-12-26",
        "to": "2027-01-02",
        "league": 78,
        "season": 2026,
        "timezone": "Europe/Zurich",
        "status": "NS",
    }
    p.week_calendar_sink.assert_called_once_with(rows, NOW)
    p.week_calendar_sink.call_args.args[0][0]["fixture"]["id"] = 999
    assert today["fixture"]["id"] == 11


def test_plain_call_unchanged_and_week_does_not_cross_provider_season(monkeypatch):
    p, get = provider(monkeypatch, [])
    assert p.week_calendar_sink is None
    p.upcoming_fixtures(78, 2026, DAY)
    assert get.call_args.kwargs["params"]["date"] == DAY.isoformat()
    p.week_calendar_sink = Mock()
    p.upcoming_fixtures(78, 2026, date(2027, 6, 27))
    assert get.call_count == 2
    assert get.call_args.kwargs["params"]["to"] == "2027-06-30"
    p.week_calendar_sink.assert_called_once_with([], NOW)


@pytest.mark.parametrize(
    "bad",
    [
        "duplicate",
        "pagination",
        "score",
        "status",
        "wrong_time",
        "wrong_season",
        "wrong_league",
        "outside",
        "fractional_season",
    ],
)
def test_invalid_week_never_enters_study_or_adds_calls(monkeypatch, bad):
    today = game(11, "2026-12-26T15:00:00+00:00")
    future = game(12, "2026-12-27T15:00:00+00:00")
    p, get = provider(monkeypatch, [today, future])
    p.week_calendar_sink = Mock()
    if bad == "duplicate":
        future["fixture"]["id"] = 11
    elif bad == "pagination":
        get.return_value.json.return_value["paging"]["total"] = 2
    elif bad == "score":
        future["goals"]["home"] = 0
    elif bad == "status":
        future["fixture"]["status"]["short"] = "TBD"
    elif bad == "wrong_time":
        future["fixture"]["timestamp"] = 1
    elif bad == "wrong_league":
        future["league"]["id"] = 2
    elif bad == "outside":
        future["fixture"]["date"] = "2027-01-02T23:00:00+00:00"
    elif bad == "fractional_season":
        future["league"]["season"] = 2026.0
    else:
        future["league"]["season"] = 2025
    assert p.upcoming_fixtures(78, 2026, DAY) == [today]
    p.week_calendar_sink.assert_not_called()
    assert get.call_count == 1


def test_sink_failure_does_not_change_daily_scope_or_retry(monkeypatch):
    today = game(11, "2026-12-26T15:00:00+00:00")
    p, get = provider(monkeypatch, [today])
    p.week_calendar_sink = Mock(side_effect=OSError)
    assert p.upcoming_fixtures(78, 2026, DAY) == [today]
    assert get.call_count == p.week_calendar_sink.call_count == 1
    get.return_value.raise_for_status.side_effect = requests.HTTPError("failed")
    assert p.upcoming_fixtures(78, 2026, DAY) is None
    assert get.call_count == 2 and p.week_calendar_sink.call_count == 1


def test_only_normal_rate_limit_retry_and_no_calendar_fallback(monkeypatch):
    later = game(12, "2026-12-27T19:00:00+00:00")
    p, get = provider(monkeypatch, [later])
    p.week_calendar_sink = Mock()
    p.enable_rate_limit_retry()
    delay = Mock()
    monkeypatch.setattr(challenge.time, "sleep", delay)
    busy = Mock(status_code=429)
    busy.raise_for_status.side_effect = requests.HTTPError("busy")
    get.side_effect = [busy, get.return_value, busy]
    assert p.upcoming_fixtures(78, 2026, DAY) == []
    assert p.upcoming_fixtures(78, 2026, DAY) is None
    assert get.call_count == 3
    delay.assert_called_once_with(challenge.RATE_LIMIT_RETRY_DELAY_SECONDS)
    p.week_calendar_sink.assert_called_once_with([later], NOW)


@pytest.mark.parametrize(
    "enabled,normal",
    [(False, True), (True, False), (True, True), (None, True), (None, False)],
)
def test_only_day_worker_can_retain_calendar_without_extra_calls(
    monkeypatch, tmp_path, enabled, normal
):
    from types import SimpleNamespace
    import wettfinder_automation as worker
    from scripts.football_week_report import load_calendar

    path = tmp_path / "facts.db"
    today = game(11, "2026-12-26T16:00:00+00:00")
    later = game(12, "2026-12-30T16:00:00+00:00")
    p, get = provider(
        monkeypatch, [today, later] if enabled is not False and normal else [today]
    )
    if enabled is None:
        monkeypatch.delenv("BETBOY_FOOTBALL_WEEK_CAPTURE", raising=False)
    else:
        monkeypatch.setenv("BETBOY_FOOTBALL_WEEK_CAPTURE", "1" if enabled else "0")
    monkeypatch.setattr("runtime_paths.CONTEXT_MODEL_DB_PATH", path)
    monkeypatch.setattr(worker, "_worker_football_provider", lambda *_: p)

    def scan(provider, *args, **kwargs):
        assert provider.upcoming_fixtures(78, 2026, DAY) == [today]
        return {}

    monkeypatch.setattr(worker, "scan_daily_challenge", scan)
    worker._default_football_scan(
        DAY,
        SimpleNamespace(api_football_key="fake", weather_key=None),
        form_comparison_capture=[].append if normal else None,
    )
    assert get.call_count == 1
    if enabled is not False and normal:
        cal = load_calendar(path, NOW, datetime(2027, 1, 1, tzinfo=timezone.utc))
        assert set(cal.revisions) == {11, 12}
    else:
        assert "date" in get.call_args.kwargs["params"] and not path.exists()
