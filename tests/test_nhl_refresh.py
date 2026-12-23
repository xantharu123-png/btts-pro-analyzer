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
    previous = dict(id=2026020102, startTimeUTC=(NOW+timedelta(minutes=5)).isoformat(),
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


def test_pending_nhl_results_settled_without_future_fixture(slate, tmp_path, monkeypatch):
    import forecast_evidence as evidence
    from forecast_evidence_settlement import run_forecast_evidence_settlements
    rows, path = slate
    db = tmp_path/"evidence.db"
    monkeypatch.setattr(evidence, "_now", lambda: NOW)
    assert evidence.record_forecast_run(dict(generated_at=NOW.isoformat(), model_candidates=rows,
        selection_policy_version="nightly"), db, "nightly")["recorded"] == 2
    receipt = OVERNIGHT + timedelta(hours=4)
    monkeypatch.setattr(evidence, "_now", lambda: receipt)
    page = schedule()
    final = page["gameWeek"][0]["games"][1]
    final.update(gameState="FINAL", gameOutcome={"lastPeriodType": "SO"})
    final["homeTeam"]["score"], final["awayTeam"]["score"] = 2, 3
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=200, json=lambda: page)
    monkeypatch.setattr("scanners.completed_history.requests.get", get)
    args = dict(db_path=db, team_history_path=path, now=receipt)
    assert run_forecast_evidence_settlements(**args)["terminal_results"] == 0
    assert not calls
    assert run_forecast_evidence_settlements(**args, collect_nhl=True)["terminal_results"] == 2
    assert run_forecast_evidence_settlements(**args, collect_nhl=True)["terminal_results"] == 0
    assert len(calls) == 1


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


@pytest.mark.parametrize("closing", [False, True])
def test_worker_reuses_one_week_page_and_publishes_only_the_fresh_pair(slate, tmp_path, monkeypatch, closing):
    import sqlite3
    from config_loader import AppConfig
    from ev_signal_sources import automated_wettfinder_forecasts
    import forecast_evidence
    from riskobet_automation import run_riskobet
    from test_team_sport_prices import Governor, odds
    import team_sport_prices as prices
    from wettfinder_automation import run_wettfinder, refresh_prices_only

    start = NOW+timedelta(hours=18) if closing else OVERNIGHT
    batch = daily_batch(monkeypatch, [start])[0]
    run = run_riskobet(ice_hockey_source=lambda: batch, now=NOW,
        db_path=tmp_path/"risk.db", latest_path=tmp_path/"risk.json")
    path = tmp_path/"state.json"
    monkeypatch.setattr(forecast_evidence, "_now", lambda: NOW)
    run_wettfinder(now=NOW, state_path=path, config=AppConfig(), tennis_loader=lambda **kw: [],
        esports_loader=lambda **kw: [], riskobet_runner=lambda **kw: run, evidence_db_path=tmp_path/"evidence.db")
    before = {f.selection: f.probability for f in automated_wettfinder_forecasts(path, now=NOW)}
    calls = []
    seen = start-timedelta(minutes=20) if closing else SEEN
    decision = seen+timedelta(seconds=1)
    monkeypatch.setattr(forecast_evidence, "_now", lambda: decision)
    page = schedule()
    native = dict(id=81, date=start.isoformat(), league={"name": "NHL"}, status={"short": "NS"},
                  teams={"home": {"name": "New Jersey Devils"}, "away": {"name": "Montreal Canadiens"}})
    if closing:
        target = page["gameWeek"][0]["games"][1]
        target["startTimeUTC"] = start.isoformat()
        target["homeTeam"].update(placeName={"default": "New Jersey"}, commonName={"default": "Devils"})
        target["awayTeam"].update(placeName={"default": "Montreal"}, commonName={"default": "Canadiens"})

    def transport(url, **kwargs):
        calls.append(url)
        data = page if "/schedule/" in url else {"errors": [], "response": [native] if url.endswith("/games") else odds(native)}
        return SimpleNamespace(status_code=200, headers={}, json=lambda: data)

    real = prices.refresh_team_sport_prices
    # Model clock is after the transport receipt, never simultaneous.
    monkeypatch.setattr(prices, "refresh_team_sport_prices",
        lambda rows, **kwargs: real(rows, get=transport, governor=Governor(), **dict(kwargs, now=seen)))
    summary = refresh_prices_only(state_path=path, quote_sport="all", config=AppConfig(api_football_key="fake"),
                                  now=decision, evidence_db_path=tmp_path/"evidence.db")
    after = {f.selection: f.probability for f in automated_wettfinder_forecasts(path, now=decision)}
    assert after.keys() == before.keys() == {"NJD", "MTL"}
    assert after["NJD"] < before["NJD"]
    assert len(calls) == (3 if closing else 1) and "/schedule/" in calls[0]
    assert calls[0].split("/")[-1] <= "2026-10-15"
    if closing:
        assert summary["sources"]["team_sports"]["quotes"] == 2
        assert summary["closing_evidence"] == {"status": "completed", "recorded": 6, "rejected": 0}
        with sqlite3.connect(tmp_path/"evidence.db") as conn:
            assert conn.execute("SELECT count(*) FROM forecast_rows WHERE decision_at=?", (NOW.isoformat(),)).fetchone() == (2,)
    # The nightly decision remains immutable. Only a real new decision adds
    # another pair, with exactly the probabilities subsequently published.
    import json
    from tip_publication import bind_forecast_ids, compact_signal_row
    with sqlite3.connect(tmp_path/"evidence.db") as conn:
        stored = conn.execute("SELECT forecast_id,decision_at,selection,payload_json FROM forecast_rows").fetchall()
        assert len(stored) == 4
        for clock, expected in ((NOW, before), (decision, after)):
            assert {s: json.loads(p)["probability"] for _, d, s, p in stored if d == clock.isoformat()} == expected
        revisions = {i for i, d, _, _ in stored if d == decision.isoformat()}
        assert not any(i in revisions for i, in conn.execute("SELECT forecast_id FROM forecast_quotes"))
    cards = [compact_signal_row(r) for r in json.loads(path.read_bytes())["model_candidates"]
             if r.get("fixture_source") == "NHL"]
    bound = bind_forecast_ids(cards, as_of=decision, db_path=tmp_path/"evidence.db")
    assert {b["forecast_id"] for b in bound} == revisions
    # A subsequent ordinary price tick cannot mint yet another decision.
    later = decision+timedelta(minutes=1)
    monkeypatch.setattr(forecast_evidence, "_now", lambda: later)
    again = refresh_prices_only(state_path=path, quote_sport="all", config=AppConfig(api_football_key="fake"),
                                now=later, evidence_db_path=tmp_path/"evidence.db")
    assert not again.get("nhl_revision_rows")
    with sqlite3.connect(tmp_path/"evidence.db") as conn:
        assert {i for i, in conn.execute("SELECT forecast_id FROM forecast_rows")} == {r[0] for r in stored}
    comparison = summary["sources"]["team_sports"]["nhl_comparison"]["2026020001"]
    assert comparison["facts"]["home"]["starts_72h"] == 1
    assert not comparison["used_for_tips"]
    if not closing:
        from ev_signal_sources import automated_wettfinder_snapshot
        late = automated_wettfinder_snapshot(path, now=start-timedelta(minutes=20))
        assert {f.selection: f.probability for f in late.forecasts} == after
        assert not late.signals and not late.tennis_previews and late.status is None
        assert not automated_wettfinder_snapshot(path, now=start).forecasts


@pytest.mark.parametrize("case", ["home", "away", "roles", "time", "clock", "hint", "provider",
                                  "wrong_side", "conflict", "missing", "same_snapshot", "cutoff"])
def test_revised_visible_nhl_receipt_can_prove_result_not_an_original_forecast(slate, tmp_path, monkeypatch, case):
    import consumer_tip_history as history
    import forecast_evidence as evidence
    import nhl_refresh
    from consumer_tip_performance import build_consumer_tip_performance_report
    from tip_publication import compact_signal_row

    rows, path = slate
    db, tips = tmp_path/"evidence.db", tmp_path/"tips.db"
    monkeypatch.setattr(evidence, "_now", lambda: NOW)
    original = evidence.record_forecast_run(dict(generated_at=NOW.isoformat(), model_candidates=rows,
        selection_policy_version="nightly"), db, "nightly")
    assert original["recorded"] == 2
    old = compact_signal_row(rows[0])
    assert nhl_refresh.update(rows, [(SEEN, schedule())], path, now=DECISION) == 1
    card = compact_signal_row(rows[case == "away"])
    if case == "roles":
        card["competitor_a_id"], card["competitor_b_id"] = card["competitor_b_id"], card["competitor_a_id"]
    if case == "wrong_side":
        card["candidate_id"] = rows[1]["candidate_id"]
    if case == "same_snapshot":
        card.update(candidate_id=old["candidate_id"], snapshot_id=old["snapshot_id"])
    if case == "hint":
        card["forecast_id"] = original["forecast_ids"][0]
    if case == "clock":
        card["input_cutoff_at"] = NOW.isoformat()
    if case == "time":
        card["scheduled_start"] = (OVERNIGHT+timedelta(minutes=1)).isoformat()
    if case == "provider":
        card["provider_event_id"] = "2026020002"
    monkeypatch.setattr(history, "_now", lambda: DECISION)
    history.record_tip_publication(tips, surface="wettfinder_default_inventory",
        event_lead_candidates=[card["candidate_id"]], rows=[card], as_of=DECISION)
    end = OVERNIGHT+timedelta(hours=25 if case == "cutoff" else 3)
    monkeypatch.setattr(evidence, "_now", lambda: end)
    proof = dict(provider="nhl", provider_event_id="2026020001", source_record_id="nhl:event:2026020001:final",
                 settlement_rule="riskobet-settlement-v1", payload_sha256="a"*64,
                 actual_starts_at=OVERNIGHT.isoformat())
    for team, outcome in [("NJD", "WIN"), ("MTL", "WIN" if case == "conflict" else "LOSS")]:
        if case == "missing" and team == "NJD":
            continue
        evidence.append_result(card["event_key"], "H2H", team, outcome, observed_at=end, provenance=proof, db_path=db)
    before = (db.read_bytes(), tips.read_bytes())
    day = OVERNIGHT.date().isoformat()
    result = build_consumer_tip_performance_report(tips, db, from_day=day, through_day=day,
        as_of=OVERNIGHT+timedelta(days=1), surface="wettfinder_default_event_leads")
    lead, = result["first_visible_cards"]
    assert lead["status"] == {"home": "WIN", "away": "LOSS"}.get(case, "UNMATCHED")
    assert lead["forecast_id"] is None and lead["probability"] == card["probability"]
    assert result["linkage_gap_count"] == int(case not in ("home", "away"))
    if case in ("home", "away"):
        scored, = result["selections"]
        assert scored["result_binding"] == "nhl_display_receipt"
        assert scored["hypothetical_return_units"] is None
        inventory = build_consumer_tip_performance_report(tips, db, from_day=day, through_day=day,
            as_of=OVERNIGHT+timedelta(days=1), surface="wettfinder_default_inventory")
        assert inventory["matchday"]["first_main_card"]["rows"] == [lead]
        # Neither the unverified inventory nor an older model decision gets credit.
        assert inventory["selections"] == []
    assert before == (db.read_bytes(), tips.read_bytes())


def test_daily_scanner_skips_postponed_games(monkeypatch):
    from scanners.basketball_scanner import BasketballScanner
    page = schedule()
    page["gameWeek"][0]["games"][1]["gameScheduleState"] = "PPD"
    monkeypatch.setattr("scanners.basketball_scanner.requests.get",
                        lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: page))
    assert BasketballScanner().get_upcoming_nhl_games(TARGET, OVERNIGHT.date()) == []


def test_retraction_of_a_previous_final_moved_to_a_later_date(slate):
    import nhl_refresh
    rows, path = slate
    first = {r["selection"]: r["probability"] for r in rows}
    page = schedule()
    nhl_refresh.update(rows, [(SEEN, page)], path, now=DECISION)
    old = page["gameWeek"][0]["games"][0]
    old.update(gameState="FUT", startTimeUTC=(OVERNIGHT+timedelta(days=2)).isoformat())
    at = DECISION+timedelta(minutes=30)
    nhl_refresh.update(rows, [(DECISION, page)], path, now=at)
    store = CompletedHistoryStore(path, clock=lambda: at)
    assert len(store.read(("NHL",), TARGET, TARGET, as_of=SEEN)) == 1
    assert not store.read(("NHL",), TARGET, TARGET, as_of=at)
    assert {r["selection"]: r["probability"] for r in rows} == pytest.approx(first)


def test_update_during_repeated_zurich_hour_preserves_native_instant(monkeypatch, tmp_path):
    from nhl_refresh import update
    from zoneinfo import ZoneInfo
    now = NOW.replace(day=24)
    zone = ZoneInfo("Europe/Zurich")
    seen = now.replace(day=25, hour=0, minute=30)
    start = seen + timedelta(hours=1)
    assert seen.astimezone(zone).hour == start.astimezone(zone).hour == 2
    batch = daily_batch(monkeypatch, [start], now=now, target=now.date())[0]
    rows = team_sport_forecast_rows(batch, now=now, target_date=now.date())
    path = tmp_path / "sports_completed_history.db"
    store = CompletedHistoryStore(path, clock=lambda: now-timedelta(seconds=1))
    store.record("NHL", "fixture", [dict(r, event_id=r["provider_event_id"]) for r in history("ice_hockey")])
    page = schedule()
    previous, target = page["gameWeek"][0]["games"]
    previous["startTimeUTC"] = (seen-timedelta(hours=4)).isoformat()
    target["startTimeUTC"] = start.isoformat()
    decision = seen + timedelta(seconds=1)
    assert update(rows, [(seen, page)], path, now=decision) == 1
    assert {r["modeled_at"] for r in rows} == {decision.isoformat()}


@pytest.mark.parametrize("change", ["started", "different", "ambiguous", "late", "live", "withdrawn",
                                    "invalid_period", "invalid_final"])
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
    if change == "invalid_final":
        previous["gameScheduleState"] = "PPD"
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


def test_tomorrow_preview_uses_finals_received_during_the_same_request(monkeypatch):
    from test_nhl_overnight_window import source_fixture
    from wettfinder_automation import _next_day_ice_hockey_source
    scanner, calls, _ = source_fixture(monkeypatch, [NOW + timedelta(hours=36)])
    late = history("ice_hockey")
    late[-1]["result_observed_at"] = SEEN.isoformat()
    scanner.nhl.get_completed_nhl_games = lambda *a, as_of: [
        r for r in late if as_of is None or r["result_observed_at"] <= as_of.isoformat()]
    clocks = iter([NOW, DECISION])
    batch = _next_day_ice_hockey_source(TARGET, NOW, clock=lambda: next(clocks))
    assert len(calls) == 1
    assert batch.snapshots[0].team_sport_forecast.latest_result_observed_at == SEEN
    assert batch.snapshots[0].team_sport_forecast.training_games == 84
