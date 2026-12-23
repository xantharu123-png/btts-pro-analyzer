from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import forecast_evidence_settlement as settlement
from scanners import completed_history as history


NOW = datetime(2026, 12, 23, 8, 15, tzinfo=timezone.utc)
START = NOW - timedelta(hours=6)
ROWS = [dict(forecast_id="forecast", candidate_id="card", starts_at=START.isoformat())]


def identity(key="2026020601", when=START):
    return ("ice_hockey", "nhl", key, when, "PHI", "CBJ", "4", "29")


def game(key=2026020601, **changes):
    return dict({"id": key, "startTimeUTC": START.isoformat(), "gameType": 2,
                 "gameState": "OFF", "gameOutcome": {"lastPeriodType": "OT"},
                 "homeTeam": {"id": 4, "abbrev": "PHI", "score": 3},
                 "awayTeam": {"id": 29, "abbrev": "CBJ", "score": 4}}, **changes)


def test_regular_settlement_without_upcoming_nhl(tmp_path, monkeypatch):
    calls = []
    store = history.CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    def get(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=200, json=lambda: {"gameWeek": [{"games": [
            game(), game(2026020602), game(2026020603, gameState="LIVE")]}]})
    monkeypatch.setattr(history.requests, "get", get)
    items = [(identity(), ROWS), (identity("2026020603"), ROWS)]
    for _ in range(2):
        settlement.refresh_pending_nhl(items, store, NOW)
    assert len(calls) == 1
    found = store.read(("NHL",), START.date(), NOW.date(), as_of=NOW)
    assert [(r["event_id"], r["last_period_type"]) for r in found] == [("2026020601", "OT")]
    assert settlement._cached_team_result(identity(), ROWS, store.path, NOW)
    assert not settlement._cached_team_result(identity(), ROWS, store.path, NOW-timedelta(seconds=1))


@pytest.mark.parametrize("games", [
    [game(gameState="LIVE")], [game(gameScheduleState="PPD")], [game(gameOutcome={})],
    [game(startTimeUTC=(START+timedelta(minutes=1)).isoformat())],
    [game(homeTeam=dict(id=999, abbrev="PHI", score=3))], [game(), game()],
    [game(), game(key="2026020601")],
])
def test_uncertain_nhl_final_stays_open(tmp_path, monkeypatch, games):
    store = history.CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    monkeypatch.setattr(history.requests, "get", lambda *a, **kw: SimpleNamespace(
        status_code=200, json=lambda: {"gameWeek": [{"games": games}]}))
    settlement.refresh_pending_nhl([(identity(), ROWS)], store, NOW)
    assert not store.read(("NHL",), START.date(), NOW.date(), as_of=NOW)


def test_no_fetch_for_out_of_scope_games(tmp_path, monkeypatch):
    store = history.CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    monkeypatch.setattr(history.requests, "get", lambda *a, **kw: pytest.fail("no scan"))
    other = ("ice_hockey", "api-hockey", *identity()[2:])
    items = [(other, ROWS), (identity(when=NOW-timedelta(hours=1)), ROWS),
             (identity(when=NOW-timedelta(days=4)), ROWS)]
    assert settlement.refresh_pending_nhl(items, store, NOW) is None


def test_only_regular_workers_collect_nhl_and_relay_counts(tmp_path, monkeypatch):
    import wettfinder_automation as worker
    flags = []
    def settle(**kwargs):
        flags.append(kwargs["collect_nhl"])
        return {"superseded_esports": 2, "nhl_finals": {"pending": 3}}
    monkeypatch.setattr(settlement, "run_forecast_evidence_settlements", settle)
    monkeypatch.setattr(worker, "_worker_football_provider", lambda *args: None)
    args = dict(config=SimpleNamespace(api_football_key="", weather_key=""), runner=None, production=True)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    worker._quotes_run_settlement(tmp_path/"test.db", now=None, **args)
    monkeypatch.setenv("INVOCATION_ID", "offline")
    worker._quotes_run_settlement(tmp_path/"test.db", now=NOW, **args)
    result = worker._quotes_run_settlement(tmp_path/"test.db", now=None, **args)
    assert flags == [False, False, True]
    assert result["superseded_esports"] == 2
    assert result["nhl_finals"]["pending"] == 3
