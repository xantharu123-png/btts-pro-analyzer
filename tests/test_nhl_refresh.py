"""The evening-before forecast must not miss a game played in between."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest

from scanners.completed_history import CompletedHistoryStore
from team_sport_forecasts import team_sport_forecast_rows, valid_research_row
from test_nhl_overnight_window import NOW, OVERNIGHT, TARGET, daily_batch
from test_sports_prematch import history

SEEN = NOW + timedelta(hours=6)
DECISION = SEEN + timedelta(seconds=1)


def schedule():
    previous = dict(id=2026020000, startTimeUTC=(NOW+timedelta(minutes=5)).isoformat(),
                    season=20262027, gameState="OFF", gameType=2, neutralSite=False,
                    gameOutcome={"lastPeriodType": "REG"},
                    homeTeam=dict(id=2, abbrev="BUF", score=5), awayTeam=dict(id=1, abbrev="NJD", score=2))
    target = dict(id=2026020001, startTimeUTC=OVERNIGHT.isoformat(), season=20262027,
                  gameState="FUT", gameType=2, neutralSite=False,
                  homeTeam=dict(id=1, abbrev="NJD"), awayTeam=dict(id=8, abbrev="MTL"))
    return {"gameWeek": [{"games": [previous, target]}]}


@pytest.fixture
def slate(tmp_path, monkeypatch):
    batch = daily_batch(monkeypatch, [OVERNIGHT])[0]
    rows = team_sport_forecast_rows(batch, now=NOW, target_date=TARGET)
    for row in rows:
        row["status"] = "MODEL_SELECTION"
    path = tmp_path / "sports_completed_history.db"
    store = CompletedHistoryStore(path, clock=lambda: NOW-timedelta(seconds=1))
    # Emulate a complete base archive already known at the first decision.
    store.record("NHL", "fixture", [dict(r, event_id=r["provider_event_id"]) for r in history("ice_hockey")])
    return rows, path


def test_finished_previous_game_updates_both_sides_only_once(slate):
    import nhl_refresh
    rows, path = slate
    before = deepcopy(rows)
    changed = nhl_refresh.update(rows, [(SEEN, schedule())], path, now=DECISION)
    assert changed == 1
    assert {r["selection"] for r in rows} == {"NJD", "MTL"}
    for row in rows:
        assert valid_research_row(row, now=DECISION)
        assert row["modeled_at"] == DECISION.isoformat()
        forecast = row["team_sport_snapshot"]["team_sport_forecast"]
        assert forecast["training_games"] == 85
        assert forecast["home_games"] == 22
    assert sum(r["probability"] for r in rows) == pytest.approx(1)
    assert rows[0]["probability"] < before[0]["probability"]
    revised = deepcopy(rows)
    assert nhl_refresh.update(rows, [(DECISION, schedule())], path, now=DECISION+timedelta(hours=3)) == 0
    assert rows == revised


def test_worker_reuses_one_week_page_and_publishes_only_the_fresh_pair(slate, tmp_path, monkeypatch):
    from config_loader import AppConfig
    from ev_signal_sources import automated_wettfinder_forecasts
    import forecast_evidence
    from riskobet_automation import run_riskobet
    from test_team_sport_prices import Governor
    import team_sport_prices as prices
    from wettfinder_automation import run_wettfinder, refresh_prices_only

    batch = daily_batch(monkeypatch, [OVERNIGHT])[0]
    run = run_riskobet(ice_hockey_source=lambda: batch, now=NOW,
        db_path=tmp_path/"risk.db", latest_path=tmp_path/"risk.json")
    path = tmp_path/"state.json"
    monkeypatch.setattr(forecast_evidence, "_now", lambda: NOW)
    run_wettfinder(now=NOW, state_path=path, config=AppConfig(), tennis_loader=lambda **kw: [],
        esports_loader=lambda **kw: [], riskobet_runner=lambda **kw: run, evidence_db_path=tmp_path/"evidence.db")
    before = {f.selection: f.probability for f in automated_wettfinder_forecasts(path, now=NOW)}
    calls = []

    def transport(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=200, headers={}, json=schedule)

    real = prices.refresh_team_sport_prices
    # Model clock is after the transport receipt, never simultaneous.
    monkeypatch.setattr(prices, "refresh_team_sport_prices",
        lambda rows, **kwargs: real(rows, get=transport, governor=Governor(), **dict(kwargs, now=SEEN)))
    summary = refresh_prices_only(state_path=path, quote_sport="all", config=AppConfig(api_football_key="fake"), now=DECISION)
    after = {f.selection: f.probability for f in automated_wettfinder_forecasts(path, now=DECISION)}
    assert after.keys() == before.keys() == {"NJD", "MTL"}
    assert after["NJD"] < before["NJD"]
    assert len(calls) == 1 and "/schedule/" in calls[0]
    assert calls[0].split("/")[-1] <= "2026-10-15"
    comparison = summary["sources"]["team_sports"]["nhl_comparison"]["2026020001"]
    assert comparison["facts"]["home"]["starts_72h"] == 1
    assert not comparison["used_for_tips"]


@pytest.mark.parametrize("change", ["started", "different", "ambiguous", "late", "live", "withdrawn", "invalid_period"])
def test_no_new_decision_without_strict_native_evidence(slate, change):
    import nhl_refresh
    rows, path = slate
    original = deepcopy(rows)
    page = schedule()
    previous, target = page["gameWeek"][0]["games"]
    if change == "started":
        target["gameState"] = "LIVE"
    if change == "different":
        target["homeTeam"]["id"] = 19
    if change == "ambiguous":
        page["gameWeek"][0]["games"].append(dict(target, gameState="PST"))
    if change == "live":
        previous["gameState"] = "CRIT"
    if change == "invalid_period":
        previous["gameOutcome"]["lastPeriodType"] = "UNKNOWN"
    if change == "withdrawn":
        target["gameScheduleState"] = "PPD"
    assert not nhl_refresh.update(rows, [(SEEN, page)], path, now=SEEN if change == "late" else DECISION)
    assert rows == original


def test_daily_result_received_during_history_used_before_later_model_time(monkeypatch):
    from test_nhl_overnight_window import source_fixture
    from wettfinder_automation import _default_ice_hockey_risk_source
    scanner, _, _ = source_fixture(monkeypatch, [NOW + timedelta(hours=12)])
    late = history("ice_hockey")
    late[-1]["result_observed_at"] = SEEN.isoformat()
    scanner.nhl.get_completed_nhl_games = lambda *a, as_of: [
        r for r in late if as_of is None or r["result_observed_at"] <= as_of.isoformat()]
    clocks = iter([NOW, NOW, DECISION])
    batch = _default_ice_hockey_risk_source(TARGET, NOW, clock=lambda: next(clocks),
                                           include_overnight_nhl=True)
    assert batch.snapshots[0].team_sport_forecast.training_games == 84
    assert batch.snapshots[0].team_sport_forecast.latest_result_observed_at == SEEN
    replay = _default_ice_hockey_risk_source(TARGET, NOW, clock=lambda: NOW)
    assert replay.snapshots[0].team_sport_forecast.training_games == 83
