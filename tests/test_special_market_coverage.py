"""Regression contract: the five additional model comparisons, not betting slips."""
from datetime import datetime, timezone
from types import SimpleNamespace

from special_markets import build_games


NOW = datetime(2026, 12, 28, 17, tzinfo=timezone.utc)


def football():
    return [SimpleNamespace(
        source="automated_wettfinder_forecast", sport="Fußball", fixture_id=339, home_team_id=123,
        away_team_id=321, home_team="Heim", away_team="Gast", scheduled_start="2026-12-28T21:30:00+00:00",
        model_scope="same_competition", model_version="challenge-engine:legacy-form-strength-joint-calibration-v1",
        modeled_at="2026-12-28T14:00:00+00:00", input_cutoff_at="2026-12-28T13:30:00+00:00",
        market_key=side + "_OVER_0_5", probability=p,
    ) for side, p in (("HOME", 0.81), ("AWAY", 0.65))]


def test_four_football_markets_do_not_depend_on_which_offers_are_available():
    game, = build_games(football(), now=NOW, price_lookup=lambda *a, **kw: {})
    picks = {p.key: p for p in game.picks}
    assert set(picks) == {"SHOTS_HOME", "SHOTS_AWAY", "SHOTS_DRAW", "HALF_WIN_HOME", "HALF_WIN_AWAY",
                          "STREAK2_HOME", "STREAK2_AWAY", "RACE2_HOME", "RACE2_AWAY", "RACE2_NONE"}
    assert picks["SHOTS_HOME"].family == "Schussmehrheit"
    assert "Heim" in picks["SHOTS_HOME"].title and "Gast" in picks["SHOTS_AWAY"].title
    assert "gleich" in picks["SHOTS_DRAW"].title.lower()
    priced, = build_games(football(), now=NOW, price_lookup=lambda *a, **kw: {"SHOTS_HOME": 1.19, "SHOTS_AWAY": 1.20})
    assert [(p.key, p.probability) for p in priced.picks] == [
        (p.key, p.probability) for p in game.picks if p.key != "SHOTS_HOME"]
    assert {p.key for p in priced.picks if p.priced} == {"SHOTS_AWAY"}


def test_displayed_basis_matches_selected_football_market():
    from special_markets_ui import _selected_basis

    game, = build_games(football(), now=NOW, price_lookup=lambda *a, **kw: {})
    picks = {p.key: p for p in game.picks}
    for key, phrase in (("SHOTS_HOME", "alle Schüsse"), ("RACE2_NONE", "zwei Tore"),
                        ("STREAK2_AWAY", "Gegentor"), ("HALF_WIN_HOME", "zweite Halbzeit")):
        detail = _selected_basis(game, picks[key]).lower()
        assert phrase.lower() in detail
    assert "torrennen" not in _selected_basis(game, picks["SHOTS_HOME"]).lower()


def nhl_signal():
    return SimpleNamespace(
        source="team_sport_research", evidence_stage="RESEARCH", provider_event_id="2026020042", sport="Eishockey", fixture_source="NHL",
        competition="NHL", scheduled_start="2026-12-28T21:30:00+00:00",
        model_version="nhl-research", modeled_at="2026-12-28T14:00:00+00:00",
        competitor_a="Minnesota Wild", competitor_b="Vegas Golden Knights",
        competitor_a_id="30", competitor_b_id="54", key="model-nhl-42", reference_quote={"odds": 1.01},
    )


def test_nhl_scorer_details_and_order_are_distinct_from_the_moneyline(monkeypatch):
    from special_markets_ui import _selected_basis
    from special_nhl import PlayerPoint

    s = nhl_signal()
    points = (
        PlayerPoint(player_id=42, name="Max Muster", side="HOME", role="Sturm", minutes=15.3, probability=0.41),
        PlayerPoint(player_id=43, name="Alex Beispiel", side="AWAY", role="Sturm", minutes=19.7, probability=0.58),
    )
    monkeypatch.setattr("special_nhl.player_points", lambda signals, *, now: {s.key: points})
    games = build_games(iter([s, *football()]), now=NOW, price_lookup=lambda *a, **kw: {})
    match, = [game for game in games if game.sport == "Eishockey"]
    first, second = match.picks
    assert "Alex Beispiel" in first.title and "Vegas Golden Knights" in first.title
    assert "Max Muster" in second.title and "Minnesota Wild" in second.title
    assert [first.probability, second.probability] == [0.58, 0.41]
    assert not first.priced and not second.priced
    assert "19,7" in _selected_basis(match, first)
    assert "15,3" in _selected_basis(match, second)
    assert "Penaltyschießen" in _selected_basis(match, first)
    assert "Eiszeitgruppe" in _selected_basis(match, first)
    assert "Eiszeitgruppe" in _selected_basis(match, second)
    s.scheduled_start = NOW.isoformat()
    assert not build_games([s], now=NOW)


def test_regular_nhl_forecasts_and_native_boxscores_reach_one_player_card(tmp_path, monkeypatch):
    from datetime import timedelta
    from context_sources.nhl import append_nhl_boxscore_batch
    from ev_signal_sources import ModelSignal
    from team_sport_forecasts import team_sport_forecast_rows
    from test_nhl_capture import body
    from test_nhl_overnight_window import NOW as clock, OVERNIGHT, TARGET, daily_batch

    batch, *_ = daily_batch(monkeypatch, [OVERNIGHT])
    rows = team_sport_forecast_rows(batch, now=clock, target_date=TARGET)
    signals = [
        ModelSignal(event_label=row["event"], **{k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__})
        for row in rows
    ]
    assert len(signals) == 2
    db = tmp_path / "context.db"
    monkeypatch.setattr("special_nhl.CONTEXT_MODEL_DB_PATH", db)
    assert not build_games(signals, now=clock)
    assert not db.exists()
    batch = []
    for i in range(1, 6):
        raw = body(number=110+i, completed=True, home=1, away=8)
        start = clock - timedelta(days=2*i)
        raw["startTimeUTC"] = start.isoformat()
        for side in ("homeTeam", "awayTeam"):
            for group in raw["playerByGameStats"][side].values():
                for p in group:
                    p.pop("name", None)
                    if "teamId" in p:
                        p["teamId"] = raw[side]["id"]
        forward = raw["playerByGameStats"]["homeTeam"]["forwards"][0]
        forward["toi"] = "19:30"
        if i == 1:
            forward["name"] = {"default": "A. Beispiel"}
        batch.append((raw, raw["id"], start + timedelta(hours=4)))
    append_nhl_boxscore_batch(db, tuple(batch), max_new_payload_bytes=500_000)
    game, = build_games(signals, now=clock)
    player, = game.picks
    assert player.family == "NHL-Spielerpunkte" and "A. Beispiel" in player.title
    assert "New Jersey Devils" in player.title and "19,5" in player.detail
    assert player.probability == 695 / 1183
    assert not player.priced
