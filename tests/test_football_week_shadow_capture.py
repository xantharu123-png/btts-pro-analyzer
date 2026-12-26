"""Existing shadow reads only; genuine isolated receipts, no external provider."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import runtime_paths
import shadow_clv_automation as shadow
from context_models.dataset import _reader
from context_observations import _SELECT, _decode_receipt
from context_training_helpers import NOW, detail


def _capture(tmp_path, monkeypatch, rows, *, status=200, pages=1):
    path = tmp_path / "context_models.db"
    monkeypatch.setattr(runtime_paths, "CONTEXT_MODEL_DB_PATH", path)
    payload = dict(
        response=rows, errors=[], results=len(rows), paging=dict(current=1, total=pages)
    )
    calls = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            assert calls, "running clock must not be taken before the response"
            return NOW

    def fake(url, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            status_code=status, json=lambda: payload, raise_for_status=lambda: None
        )

    monkeypatch.setattr(shadow, "api_football_get", fake)
    monkeypatch.setattr(shadow, "datetime", Clock)
    monkeypatch.setattr(shadow.time, "sleep", lambda *_: None)
    provider = shadow.ShadowProvider("", None)
    provider.collect_week = True
    return provider, path, calls


def _read(path):
    with _reader(path) as db:
        return [_decode_receipt(row) for row in db.execute(_SELECT)]


@pytest.mark.parametrize(
    "managed,forced,switch,enabled",
    [
        (True, False, None, True),
        (True, False, "0", False),
        (True, False, "invalid", False),
        (True, True, "1", False),
        (False, False, "1", False),
    ],
)
def test_shadow_run_respects_week_capture_switch(
    monkeypatch, managed, forced, switch, enabled
):
    monkeypatch.setenv("INVOCATION_ID", "managed" if managed else "")
    if switch is None:
        monkeypatch.delenv("BETBOY_FOOTBALL_WEEK_CAPTURE", raising=False)
    else:
        monkeypatch.setenv("BETBOY_FOOTBALL_WEEK_CAPTURE", switch)
    provider = shadow.ShadowProvider("", None)
    monkeypatch.setattr(shadow, "ShadowProvider", lambda *_: provider)
    monkeypatch.setattr(shadow, "_extract_input", lambda _: {"force_schedule": forced})
    monkeypatch.setattr(shadow, "errors", [])
    monkeypatch.setattr(
        shadow,
        "load_app_config",
        lambda **_: SimpleNamespace(api_football_key="test", weather_key=None),
    )

    class StopBeforeTracker(Exception):
        pass

    def stop(**_):
        raise StopBeforeTracker

    monkeypatch.setattr(shadow, "CLVTracker", stop)
    with pytest.raises(StopBeforeTracker):
        shadow.run(None)
    assert provider.collect_week is enabled


@pytest.mark.parametrize("empty", [False, True])
def test_single_fixture_records_only_existing_prematch_lineup_and_withdrawal(
    tmp_path, monkeypatch, empty
):
    row = detail(12, NOW + timedelta(minutes=45), terminal="NS")
    if empty:
        row["lineups"] = []
    provider, path, calls = _capture(tmp_path, monkeypatch, [row])
    assert provider.fixture_details(12) is row
    assert len(calls) == 1 and calls[0]["allow_redirects"] is False
    receipts = _read(path)
    assert all(datetime.fromisoformat(r["observed_at"]) == NOW for r in receipts)
    assert len([r for r in receipts if r["kind"] == "base_fixture"]) == 1
    assert len([r for r in receipts if r["kind"] == "confirmed_lineup"]) == (
        2 if empty else 22
    )
    assert not any(r["kind"] == "appearance" for r in receipts)


def test_settlement_batch_keeps_player_minutes_without_extra_calls(
    tmp_path, monkeypatch
):
    rows = [detail(i, NOW - timedelta(hours=5), minutes=65) for i in (1, 2)]
    rows[1]["fixture"]["status"]["short"] = "AET"
    provider, path, calls = _capture(tmp_path, monkeypatch, rows)
    assert provider.fixtures_by_ids([1, 2]) == rows
    assert len(calls) == 1
    receipts = _read(path)
    assert sorted(
        r["payload"]["minutes"]
        for r in receipts
        if r["kind"] == "appearance" and r["subject_id"] == "api-football:player:1"
    ) == [65, 65]
    assert [r["event_key"] for r in receipts if r["kind"] == "match_outcome"] == [
        "api-football:football:1"
    ]


@pytest.mark.parametrize(
    "issue",
    ["wrong", "partial", "duplicate", "late", "status", "pages", "disabled", "odds"],
)
def test_do_not_capture_unbound_or_non_production_details(tmp_path, monkeypatch, issue):
    row = detail(
        12, NOW + timedelta(minutes=45) if issue != "late" else NOW, terminal="NS"
    )
    rows = [row] * (2 if issue == "duplicate" else 1)
    provider, path, calls = _capture(
        tmp_path,
        monkeypatch,
        rows,
        status=302 if issue == "status" else 200,
        pages=2 if issue == "pages" else 1,
    )
    provider.collect_week = issue != "disabled"
    if issue == "odds":
        provider.odds(12)
    elif issue == "partial":
        provider.fixtures_by_ids([12, 19])
    else:
        provider.fixture_details(13 if issue == "wrong" else 12)
    assert len(calls) == 1 and not path.exists()


def test_capture_failure_cannot_change_or_retry_shadow_response(tmp_path, monkeypatch):
    from context_sources import football_capture

    row = detail(12, NOW + timedelta(minutes=45), terminal="NS")
    provider, path, calls = _capture(tmp_path, monkeypatch, [row])

    def fail(*args):
        raise OSError("unavailable")

    monkeypatch.setattr(football_capture, "append_observation_batch", fail)
    before = list(shadow.errors)
    assert provider.fixture_details(12) is row
    assert len(calls) == 1 and not path.exists()
    assert shadow.errors == before and provider.week_capture["failed"] == 1
    assert provider._context_capture is None
