"""Only genuinely prospective paired NHL decisions can be counted."""
from copy import deepcopy
from datetime import timedelta
import math

import pytest

from scanners.completed_history import CompletedHistoryStore, parse_nhl_results
from test_nhl_overnight_window import NOW, OVERNIGHT
from test_nhl_refresh import schedule, slate as _slate  # noqa: F401


@pytest.fixture
def document(_slate):
    from nhl_comparison import VERSION
    rows, _ = _slate
    forecast = rows[0]["team_sport_snapshot"]["team_sport_forecast"]
    record = dict(base=forecast["p_home"], p_home=.6, p_away=.4, training_games=50,
                  version=VERSION, used_for_tips=False, input_hash=forecast["model_input_hash"],
                  decision_at=NOW.isoformat(), scheduled_start=OVERNIGHT.isoformat(),
                  log_odds_changes={"starts_72h": math.log(1.5*(1-forecast["p_home"])/forecast["p_home"])},
                  facts={"home": {"starts_72h": 2}, "away": {"starts_72h": 1}})
    return {"model_candidates": rows, "nhl_context_capture": {"comparison": {"2026020001": record}}}


def finish(root, *, shift=0, swap=False):
    page = schedule()
    target = page["gameWeek"][0]["games"][1]
    target.update(gameState="OFF", gameOutcome={"lastPeriodType": "REG"},
                  startTimeUTC=(OVERNIGHT+timedelta(minutes=shift)).isoformat())
    target["homeTeam"]["score"], target["awayTeam"]["score"] = 3, 2
    if swap:
        target["homeTeam"], target["awayTeam"] = target["awayTeam"], target["homeTeam"]
    now = OVERNIGHT + timedelta(hours=4)
    store = CompletedHistoryStore(root / "sports_completed_history.db", clock=lambda: now)
    store.record("NHL", "game", parse_nhl_results(page))
    return now


def test_first_pair_survives_repetition_and_latest_result_revision_wins(document, tmp_path):
    from nhl_trial_log import capture, coverage
    assert capture(document, tmp_path, NOW)["recorded"] == 1
    report = document.pop("nhl_context_capture")["comparison"]
    document["price_only_refresh"] = {"sources": {"team_sports": {"nhl_comparison": report}}}
    assert capture(document, tmp_path, NOW+timedelta(minutes=1))["recorded"] == 0
    assert coverage(tmp_path, NOW)["paired"] == 0
    when = finish(tmp_path)
    result = coverage(tmp_path, when)
    assert result["paired"] == 1
    assert result["groups"] == {"starts_72h": {"recorded": 1, "paired": 1}}
    assert set(result) == {"recorded", "paired", "groups"}
    later = when+timedelta(hours=1)
    store = CompletedHistoryStore(tmp_path/"sports_completed_history.db", clock=lambda: later)
    store.record("NHL", "correction", [dict(provider="NHL", event_id="2026020001",
                                          status="retracted", retraction_reason="moved")])
    assert coverage(tmp_path, later)["paired"] == 0
    assert coverage(tmp_path, when)["paired"] == 1


@pytest.mark.parametrize("wrong", ["hash", "equal_start", "late", "wrong_base", "bad_side",
                                   "missing", "duplicate", "bad_time", "no_delta", "unknown"])
def test_reject_unbound_pairs(document, tmp_path, wrong):
    from nhl_trial_log import capture
    r = document["nhl_context_capture"]["comparison"]["2026020001"]
    rows = document["model_candidates"]
    if wrong == "hash":
        r["input_hash"] = "e"*64
    if wrong == "bad_time":
        r["decision_at"] = (NOW+timedelta(seconds=10)).isoformat()
    if wrong == "wrong_base":
        r["base"] = .09
    if wrong == "bad_side":
        rows[1]["probability"] = .10
    if wrong == "missing":
        rows.pop()
    if wrong == "duplicate":
        rows[1] = deepcopy(rows[0])
    if wrong == "no_delta":
        r.pop("log_odds_changes")
    if wrong == "unknown":
        r["log_odds_changes"] = {"untrusted": .2}
    now = {"late": OVERNIGHT+timedelta(seconds=1), "equal_start": OVERNIGHT}.get(wrong, NOW)
    assert capture(document, tmp_path, now)["recorded"] == 0


@pytest.mark.parametrize("change", [{"shift": 5}, {"swap": True}])
def test_no_credit_for_changed_fixture(document, tmp_path, change):
    from nhl_trial_log import capture, coverage
    document["price_only_refresh"] = {"sources": {"team_sports": {
        "nhl_comparison": document.pop("nhl_context_capture")["comparison"]}}}
    assert capture(document, tmp_path, NOW)["recorded"] == 1
    assert coverage(tmp_path, finish(tmp_path, **change))["paired"] == 0


def test_only_owner_publication_records_trials_and_db_failure_preserves_publication(document, tmp_path, monkeypatch):
    import json
    import wettfinder_automation as app
    import nhl_trial_log as trial
    path = tmp_path/"wettfinder_latest.json"
    monkeypatch.setattr(app, "STATE_PATH", path)
    monkeypatch.setattr(trial, "_now", lambda: NOW)
    app.write_state(document, tmp_path/"unrelated.json")
    assert trial.coverage(tmp_path, NOW)["recorded"] == 0
    app.write_state(document, path)
    assert trial.coverage(tmp_path, NOW)["recorded"] == 1
    blocked = tmp_path/"blocked"
    blocked.mkdir()
    (blocked/trial.FILENAME).mkdir()
    monkeypatch.setattr(app, "STATE_PATH", blocked/path.name)
    app.write_state(document, blocked/path.name)
    assert json.loads((blocked/path.name).read_text(encoding="utf8")) == document


@pytest.mark.parametrize("neutral,auto", [(None, False), (False, False), (None, True), (False, True)])
def test_confirmation_after_daily_fit_reuses_exact_original_without_new_games(tmp_path, monkeypatch, neutral, auto):
    import json
    from datetime import datetime
    from types import SimpleNamespace
    from context_sources.nhl import append_nhl_boxscore_batch
    from nhl_personnel import ingest
    from nhl_trial_log import reconsider, coverage
    from riskobet_candidates import adapt_ice_hockey_research
    from team_sport_forecasts import team_sport_forecast_rows
    from test_sports_prematch import history
    from test_nhl_capture import body
    from test_nhl_comparison import full_box
    from scanners.completed_history import utc_time
    existing = tmp_path/"sports_completed_history.db"
    tipoff = NOW + timedelta(hours=4)
    history_rows = []
    for offset, year in ((120, 2025), (0, 2026)):
        for i, r in enumerate(history("ice_hockey")):
            key = str(year*1000000 + 20001+i)
            observed = datetime.fromisoformat(r["result_observed_at"])-timedelta(days=offset)
            row = dict(r, event_id=key, provider_event_id=key, season=str(year*10000+year+1), league="NHL",
                       start_time=(utc_time(r["start_time"])-timedelta(days=offset)).isoformat(),
                       result_observed_at=observed.isoformat())
            history_rows.append(row)
            CompletedHistoryStore(existing, clock=lambda: observed).record("NHL", "day", [row])
    from test_nhl_capture import event
    path = tmp_path/"context_models.db"
    last = full_box(201, 1)
    last["homeTeam"]["id"], last["awayTeam"]["id"] = 1, 8
    last["startTimeUTC"] = (NOW-timedelta(days=1)).isoformat()
    prior = dict(event(last, completed=True), winner_side="home" if last["homeTeam"]["score"] >
                 last["awayTeam"]["score"] else "away", result_scope="including_overtime_shootout",
                 home_team="NJD", away_team="MTL", neutral_site=False,
                 result_observed_at=(NOW-timedelta(hours=20)).isoformat())
    prior.pop("source_observed_at")
    history_rows.append(prior)
    CompletedHistoryStore(existing, clock=lambda: NOW-timedelta(hours=20)).record("NHL", "last", [prior])
    future = body(999, home=1, away=8)
    future.update(startTimeUTC=tipoff.isoformat(), neutralSite=neutral)
    append_nhl_boxscore_batch(path, tuple((r, r["id"], NOW-timedelta(minutes=1))
                              for r in (last, future)), max_new_payload_bytes=1_000_000)
    target = dict(event(future), source_observed_at=NOW.isoformat(), home_team="NJD", away_team="MTL")
    base = adapt_ice_hockey_research(target, history_rows, modeled_at=NOW)
    rows = team_sport_forecast_rows(SimpleNamespace(snapshots=(base.snapshot,)), now=NOW, target_date=NOW.date())
    assert len(rows) == 2
    filename = tmp_path/"wettfinder_latest.json"
    filename.write_text(json.dumps({"model_candidates": rows}), encoding="utf-8")
    old = filename.read_bytes()
    notice = dict(game_id=future["id"], start=future["startTimeUTC"], neutral_site=False,
                  official_url="https://www.nhl.com/news/test-fixture", verified=True,
                  home=dict(team_id=1, confirmed_goalie=None, available=None, out=[]),
                  away=dict(team_id=8, confirmed_goalie=900, available=list(range(1, 18)), out=[18]))
    if auto:
        from test_nhl_reports import reports
        from context_sources.nhl_reports import receipts
        from context_observations import append_bounded_observation_batch
        _, board, injury = reports()
        seen = tipoff-timedelta(minutes=5)
        board.update(generated_at=seen.isoformat())
        board["games"][0].update(nhl_game_id=future["id"], home_team="NJD", away_team="MTL",
                                 start_time=tipoff.isoformat())
        injury.update(captured_at=seen.isoformat())
        injury["injuries"][0].update(team="MTL", player_id=18)
        append_bounded_observation_batch(path, receipts(rows[:1], board, injury, seen),
                                         max_new_payload_bytes=100000)
    else:
        ingest(path, notice, tipoff-timedelta(minutes=5))
    clock = tipoff-timedelta(minutes=4)
    import nhl_trial_log
    monkeypatch.setattr(nhl_trial_log, "_now", lambda: clock)
    status = reconsider(tmp_path, future["id"], clock)
    assert status["recorded"] == 1
    assert status["recorded_v4"] == 1
    if auto:
        assert status["facts"]["away"]["listed_out_share"] == pytest.approx(1/18)
        assert status["facts"]["away"]["out_share"] is None
    else:
        assert status["facts"]["away"]["out_share"] == pytest.approx(1/18)
    assert status["facts"]["away"]["starter_save_rate"] == .9
    assert coverage(tmp_path, clock)["recorded"] == 1
    # A late score/retraction after the published fit cannot be silently
    # skipped when the next roster arrives. Only the owner refreshes both sides.
    change = dict(prior, event_id="2026020202", provider_event_id="2026020202",
                  start_time=(NOW-timedelta(hours=2)).isoformat())
    CompletedHistoryStore(existing, clock=lambda: NOW+timedelta(hours=1)).record("NHL", "intervening", [change])
    assert reconsider(tmp_path, future["id"], clock) == {"recorded": 0, "reason": "new_team_result"}
    assert reconsider(tmp_path, future["id"], tipoff)["recorded"] == 0
    assert filename.read_bytes() == old


def test_impossible_ot_correction_suspends_credit_until_next_valid_revision(tmp_path, document):
    from nhl_trial_log import capture, coverage
    assert capture(document, tmp_path, NOW)["recorded"] == 1
    when = finish(tmp_path)
    assert coverage(tmp_path, when)["paired"] == 1
    page = schedule()
    target = page["gameWeek"][0]["games"][1]
    target.update(gameState="OFF", gameOutcome={"lastPeriodType": "OT"})
    target["awayTeam"]["score"] = 2
    for score, expected in [(5, 0), (3, 1)]:
        when += timedelta(minutes=1)
        target["homeTeam"]["score"] = score
        store = CompletedHistoryStore(tmp_path/"sports_completed_history.db", clock=lambda: when)
        store.record("NHL", "corrected", parse_nhl_results(page))
        assert coverage(tmp_path, when)["paired"] == expected


@pytest.mark.parametrize("damage", ["none", "bad_form", "bad_starter", "partial", "bad_version", "wrong_base"])
def test_v4_pairs_stay_separate_and_validate_fitted_feature_contract(tmp_path, document, damage):
    from nhl_context_fit import VERSION, CORE, KEEPER
    from nhl_trial_log import capture, coverage
    entry = document["nhl_context_capture"]["comparison"]["2026020001"]
    home = dict(form5=-.2, starts_72h=2, back_to_back=1,
                starter_save_rate=.85, starter_seconds_72h=3000)
    away = dict(form5=.1, starts_72h=1, back_to_back=0,
                starter_save_rate=.92, starter_seconds_72h=0)
    fit = {k: deepcopy(entry[k]) for k in ("base", "p_home", "p_away", "training_games", "log_odds_changes")}
    fit["log_odds_changes"] = {k: fit["log_odds_changes"].get(k, .0) for k in CORE+KEEPER}
    v4 = entry["context_v4"] = {"version": VERSION, "used_for_tips": False,
                                "facts": dict(home=home, away=away), "fits": [fit]}
    if damage == "bad_form":
        home["form5"] = -1.1
    elif damage == "bad_starter":
        away["starter_save_rate"] = None
    elif damage == "partial":
        fit["log_odds_changes"].pop("starter_save_rate")
    elif damage == "bad_version":
        v4["version"] = entry["version"]
    elif damage == "wrong_base":
        fit["base"] = .1
    capture(document, tmp_path, NOW)
    when = finish(tmp_path)
    assert coverage(tmp_path, when)["paired"] == 1
    assert coverage(tmp_path, when, version=VERSION)["paired"] == int(damage == "none")
    assert capture(document, tmp_path, NOW)["recorded"] == 0
