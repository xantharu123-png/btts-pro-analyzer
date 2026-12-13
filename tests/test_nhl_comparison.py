"""Real NHL receipt contracts and an offline numerical context comparison."""
from datetime import timedelta

import pytest

from test_nhl_capture import NOW, body, event
from test_sports_prematch import history


def test_workload_and_recent_netminder_are_measured_without_inventing_a_starter(tmp_path):
    from context_sources.nhl import append_nhl_boxscore_batch
    import nhl_comparison as trial
    path = tmp_path/"context.db"
    past, future = body(33, completed=True), body(45)
    append_nhl_boxscore_batch(path, ((past, past["id"], NOW-timedelta(minutes=2)),),
                              max_new_payload_bytes=1_000_000)
    rows = [event(past, completed=True)]
    target = event(future)
    observed = trial.measure(path, target, rows, NOW)
    for team in ("home", "away"):
        facts = observed[team]
        assert facts["starts_72h"] == 1
        assert facts["save_rate"] == (pytest.approx(34/37) if team == "away" else None)
        assert facts["starter_save_rate"] is None
        assert facts["out_share"] is None
    # Neither another game's goalie nor a boxscore received late may stand in.
    assert trial.measure(path, target, rows, NOW-timedelta(minutes=3))["home"]["save_rate"] is None


@pytest.mark.parametrize(("factor", "weak", "strong"), [
    ("save_rate", .85, .95), ("starts_72h", 2., 1.),
    ("starter_save_rate", .84, .94), ("out_share", .25, .02)])
def test_only_temporally_trainable_context_moves_the_trial_not_the_original(factor, weak, strong):
    from nhl_comparison import estimate
    examples = []
    for i, result in enumerate(history("ice_hockey")):
        won = result["winner_side"] == "home"
        better = won if i % 5 else not won
        examples.append((.5, int(won), {"home": {factor: strong if better else weak},
                                        "away": {factor: weak if better else strong}}))
    target = {"home": {factor: strong}, "away": {factor: weak}}
    revised = estimate(.5, examples, target)
    assert .5 < revised["p_home"] < 1.
    assert revised["p_home"] + revised["p_away"] == pytest.approx(1.)
    assert revised["base"] == .5
    assert revised["training_games"] == 84
    assert estimate(.5, examples, {"home": {factor: None}, "away": {factor: weak}}) is None
    assert estimate(.5, examples[:2], target) is None


def test_day_owner_calculates_a_separate_pre_match_comparison_with_real_inputs(tmp_path):
    from nhl_comparison import recorder
    from riskobet_candidates import adapt_ice_hockey_research
    from test_sports_prematch import event as sample, NOW as start
    rows = [dict(r, provider_event_id=str(2026020001+i), season="20262027")
            for i, r in enumerate(history("ice_hockey"))]
    # An earlier season supplies a team-strength fit before the first
    # held-out week. No target week is used to construct its own offset.
    from datetime import datetime
    rows += [dict(r, provider_event_id=str(2025020001+i), season="20252026",
                  start_time=(datetime.fromisoformat(r["start_time"])-timedelta(days=120)).isoformat(),
                  result_observed_at=(datetime.fromisoformat(r["result_observed_at"])-timedelta(days=120)).isoformat())
             for i, r in enumerate(history("ice_hockey"))]
    target = sample("ice_hockey", provider_event_id="2026020999", season=20262027,
                    start_time=(start+timedelta(hours=6)).isoformat(), source_observed_at=start.isoformat())
    report = {}
    expected = adapt_ice_hockey_research(target, rows, modeled_at=start)
    observed = adapt_ice_hockey_research(target, rows, modeled_at=start,
                                        original_capture=recorder(tmp_path/"context.db", report))
    assert observed.snapshot == expected.snapshot
    entry = report["2026020999"]
    assert entry["base"] == observed.snapshot.team_sport_forecast.p_home
    assert entry["input_hash"] == observed.snapshot.team_sport_forecast.model_input_hash
    assert set(entry["log_odds_changes"]) == {"starts_72h"}
    assert entry["used_for_tips"] is False


def test_daily_owner_records_trial_and_receipt_coverage_without_more_http(tmp_path, monkeypatch):
    from test_nhl_overnight_window import source_fixture, NOW as clock, OVERNIGHT, TARGET
    from wettfinder_automation import _riskobet_default_sources
    import context_sources.nhl_capture as intake
    scanner, calls, _ = source_fixture(monkeypatch, [OVERNIGHT])
    monkeypatch.setattr(intake, "collect_nhl_context", lambda **kw: {"status": "reused"})
    report = {}
    sources, _ = _riskobet_default_sources({}, now=clock, target_date=TARGET, research_due=True,
                     nhl_capture_path=tmp_path/"context.db", nhl_capture_report=report, clock=lambda: clock)
    base = sources["ice_hockey"]().snapshots[0].team_sport_forecast
    assert base.p_home > .5
    entry = report["comparison"]["2026020001"]
    assert entry["status"] == "insufficient_history"
    assert entry["facts"]["home"]["starter_save_rate"] is None
    assert len(calls) == 1


@pytest.mark.parametrize("state", ["confirmed", "unconfirmed", "wrong_schedule", "late", "conflicting"])
def test_goalie_and_unavailable_minutes_require_exact_pregame_reports(tmp_path, state):
    from context_sources.nhl import append_nhl_boxscore_batch, normalize_nhl_boxscore
    from context_sources.ice_hockey import normalize_ice_hockey_context
    from context_observations import append_observation_batch
    from context_models.contracts import canonical_timestamp
    from test_ice_hockey_sources import raw
    from nhl_comparison import measure
    path = tmp_path/"context.db"
    past, target = body(33, completed=True), body(45)
    target["startTimeUTC"] = (NOW+timedelta(minutes=30)).isoformat()
    time = NOW+timedelta(seconds=1) if state == "late" else NOW-timedelta(minutes=1)
    append_nhl_boxscore_batch(path, ((past, past["id"], NOW-timedelta(minutes=2)),),
                              max_new_payload_bytes=1_000_000)
    future = normalize_nhl_boxscore(target, requested_game_id=target["id"], observed_at=time)
    ev = future["payload"]["event"]
    if state == "wrong_schedule":
        ev["schedule_revision"] = "other"
    starter, out = raw("starter", ev=ev), raw("availability", ev=ev)
    starter["data"]["teams"][ev["away_id"]] = dict(status="unconfirmed" if state=="unconfirmed" else "confirmed",
                                                   player_id="nhl:ice_hockey:player:8481519")
    out["data"]["teams"][ev["away_id"]]["players"] = [
        dict(player_id="nhl:ice_hockey:player:8477987", status="out"),
        dict(player_id="nhl:ice_hockey:player:8476473", status="available")]
    if state == "conflicting":
        out["data"]["teams"][ev["away_id"]].update(complete=False, players=[
            dict(player_id="nhl:ice_hockey:player:8481519", status="out")])
    for r in (starter, out):
        r["scope"].update(season=20262027, rule_version="nhl-2026-27-rule84")
        r["valid_from"] = canonical_timestamp(time)
    records = normalize_ice_hockey_context(ev, (starter, out), observed_at=time)
    append_observation_batch(path, tuple((r, time) for r in records))
    away = measure(path, event(target), [event(past, completed=True)], NOW)["away"]
    assert away["starter_save_rate"] == (pytest.approx(34/37) if state=="confirmed" else None)
    assert away["out_share"] == (pytest.approx(960/2073) if state in {"confirmed", "unconfirmed"} else None)
