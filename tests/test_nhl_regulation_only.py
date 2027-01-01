"""Separate 60-minute NHL projections without a usable match-winner model."""
from types import SimpleNamespace

import pytest

from riskobet_candidates import adapt_research_matchwinner
from team_sport_forecasts import team_sport_forecast_rows
from test_sports_prematch import NOW, event, history


def target(neutral=True, *, swap=False, no_ot=False, empty=False, start=None):
    games = history("ice_hockey") if not empty else []
    if no_ot:
        games = [g for g in games if g["last_period_type"] == "REG"]
    game = event("ice_hockey", provider_event_id="2026020647", neutral_site=neutral,
                 source_observed_at=NOW.isoformat())
    if start:
        game["starts_at"] = start.isoformat()
    if swap:
        for key in ("team", "team_id"):
            a, b = "home_" + key, "away_" + key
            game[a], game[b] = game[b], game[a]
    return adapt_research_matchwinner("ice_hockey", game, games, modeled_at=NOW).snapshot


def test_neutral_venue_removes_only_venue_coefficient():
    from nhl_markets import rates

    def means(f):
        assert f.p_home_regulation is not None and f.p_draw_regulation is not None
        return rates(f.p_home_regulation, f.p_draw_regulation)

    neutral = target().team_sport_forecast
    assert neutral.p_home is neutral.p_away is None
    h, a = means(neutral)
    assert means(target(swap=True).team_sport_forecast) == pytest.approx((a, h))
    home, away = means(target(False).team_sport_forecast)
    assert home != pytest.approx(h)
    assert home * away == pytest.approx(h * a)


@pytest.mark.parametrize("neutral", [True, False])
def test_no_ot_sample_has_team_goals_without_a_winner(neutral):
    sample = target(neutral, no_ot=True)
    fit = sample.team_sport_forecast
    assert fit.p_home is fit.p_away is None
    assert fit.p_home_regulation is not None and fit.p_draw_regulation is not None
    assert not team_sport_forecast_rows(SimpleNamespace(snapshots=[sample]), now=NOW, target_date=NOW.date())


def test_no_training_means_no_regulation_guess():
    fit = target(empty=True).team_sport_forecast
    assert fit.p_home is fit.p_home_regulation is fit.p_draw_regulation is None


@pytest.mark.parametrize("overnight", [False, True])
def test_isolated_goal_model_survives_publication_and_settlement(tmp_path, monkeypatch, overnight):
    from datetime import timedelta
    import forecast_evidence
    import nhl_market_review as study
    from config_loader import AppConfig
    from ev_signal_sources import automated_wettfinder_snapshot
    from riskobet_automation import RiskSourceBatch, run_riskobet
    from wettfinder_automation import run_wettfinder

    sample = target(start=NOW + timedelta(hours=13) if overnight else None)
    batch = RiskSourceBatch(sport="ice_hockey", snapshots=(sample,), candidates=())
    run = run_riskobet(ice_hockey_source=lambda: batch, now=NOW,
                       db_path=tmp_path/"risk.db", latest_path=tmp_path/"risk.json")
    monkeypatch.setattr(forecast_evidence, "_now", lambda: NOW)
    path = tmp_path/"daily.json"
    doc = run_wettfinder(now=NOW, state_path=path, config=AppConfig(),
                         tennis_loader=lambda **kw: [], esports_loader=lambda **kw: [],
                         riskobet_runner=lambda **kw: run, evidence_db_path=tmp_path/"evidence.db")
    assert not doc["model_candidates"] and not doc["candidates"]
    assert doc["nhl_regulation_v1"] == [sample.to_dict()]
    loaded = automated_wettfinder_snapshot(path, now=NOW)
    assert not loaded.forecasts and not loaded.signals
    model, = loaded.nhl_regulation
    if overnight:
        night = automated_wettfinder_snapshot(path, now=sample.starts_at - timedelta(minutes=5))
        assert night.status is None and not night.signals and night.nhl_regulation == (model,)
    assert model.home_win is None
    lines = {line.key: line for line in model.markets()}
    assert {f"{team}:{i}.5" for team in ("home", "away") for i in (1, 2, 3)} <= lines.keys()
    assert not {"winner", "double", "handicap:-1.5", "handicap:+1.5"} & lines.keys()
    assert study.capture(tmp_path, [model], NOW) == 1
    assert study.capture(tmp_path, [model], NOW) == 0
    later = sample.starts_at.replace(hour=23)
    final = dict(provider="NHL", sport="ice_hockey", competition="NHL", status="completed",
                 result_scope="including_overtime_shootout", event_id=model.event,
                 home_team_id=model.home_id, away_team_id=model.away_id,
                 home_team=model.home, away_team=model.away, start_time=model.start.isoformat(),
                 result_observed_at=later.isoformat(), home_score=3, away_score=2,
                 last_period_type="SO", winner_side="home")
    monkeypatch.setattr(study, "_finals", lambda *_: {model.event: final})
    assert not lines["home:2.5"].occurred(model.score(final))
    result = study.report(tmp_path, later)
    assert result["settled"] == 1 and "winner" not in result["coverage"]
    assert result["coverage"]["team"]["n"] == 6 and not result["coverage"]["team"]["paired"]
    assert not any(name.startswith(("other:", "pick:")) for name in result["by_pick"])
    assert not automated_wettfinder_snapshot(path, now=sample.starts_at).nhl_regulation


def test_regulation_only_never_invents_or_revives_a_market():
    from nhl_markets import regulation_models

    sample = target()
    raw = sample.to_dict()
    assert len(regulation_models([raw], NOW)) == 1
    assert not regulation_models([raw, raw], NOW)
    assert not regulation_models([raw], sample.starts_at)
    assert not regulation_models([target(False).to_dict()], NOW)
    assert not regulation_models([target(empty=True).to_dict()], NOW)
    assert not regulation_models([dict(raw, snapshot_id="x")], NOW)
    raw["team_sport_forecast"]["p_home_regulation"] = .1
    assert not regulation_models([raw], NOW)


@pytest.mark.price_policy("floor")
def test_goal_only_card_needs_no_h2h_pair_and_keeps_line_floor(tmp_path, monkeypatch):
    import nhl_market_review as study
    from nhl_markets import regulation_models
    from wettfinder_surface import build_nhl_line_cards

    model, = regulation_models([target().to_dict()], NOW)
    monkeypatch.setattr(study, "floors", lambda *_: {model.identity: {"home:1.5"}})
    cards = build_nhl_line_cards([], tmp_path, now=NOW, regulation=(model,))
    assert all(c.display_only and not c.confirmed_tip and not c.nhl_underdog for c in cards)
    assert len([c for c in cards if c.market_key == "NHL_HOME"]) == 2
    assert len([c for c in cards if c.market_key == "NHL_AWAY"]) == 3
    assert not any(c.key.endswith("home:1.5") for c in cards)
