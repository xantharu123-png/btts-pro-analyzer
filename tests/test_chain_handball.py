"""Prospective Handball 1X2 legs use the model, never the median publication."""
from datetime import datetime, timedelta, timezone
import json
import re

import pytest

from chain_handball import legs, outcome


NOW = datetime(2027, 1, 2, 15, tzinfo=timezone.utc)
DAY = NOW.date()
START = NOW + timedelta(hours=3)
DECIDED = NOW - timedelta(hours=15)
FETCH = DECIDED + timedelta(minutes=2)
SOURCE = DECIDED - timedelta(hours=5)
FINAL = START + timedelta(hours=2)


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BETBOY_HANDBALL_PILOT", "1")
    fixture = [39, 2026, 11, 12, START.isoformat()]
    prediction = dict(fixture=fixture, decided_at=DECIDED.isoformat(),
                      p=dict(home=.18, draw=.1, away=.72),
                      odds={"Book A": [5., 9., 1.2], "B": [5., 9., 1.1], "C": [5., 9., 1.09]},
                      price_source_at=SOURCE.isoformat(), price_observed_at=FETCH.isoformat())
    receipt = dict(fixture=fixture.copy(), observed_at=DECIDED.isoformat(), home="TSV 1", away="HC 2")
    data = dict(version=3, forecasts={"92": prediction}, run={},
                model_publication=dict(version=1, league_code="DE", league_id=39, season=2026, rows={"92": receipt}),
                publication=dict(league_code="DE", league_id=39, rows={}))

    def save():
        (tmp_path / "handball_pilot_2026.json").write_text(json.dumps(data), encoding="utf-8")

    save()
    return data, prediction, save


def test_model_side_before_price_old_exact_individual_even_below_median_floor(tmp_path, state):
    data, row, save = state
    leg, = legs(tmp_path, DAY, NOW)
    assert leg["sport"] == "handball" and leg["event_key"] == "handball:DE:39:2026:92"
    assert leg["participants"] == ["handball:id:api-handball:11", "handball:id:api-handball:12"]
    assert leg["participant_names"] == ["handball:name:tsv 1", "handball:name:hc 2"]
    assert leg["selection"] == "away" and leg["probability"] == .72
    assert leg["market_key"] == "HANDBALL_1X2" and re.fullmatch("[0-9a-f]{64}", leg["forecast_id"])
    assert leg["offers"] == {"api-handball:Book A": dict(
        odds=1.2, observed_at=SOURCE.isoformat(), fetched_at=FETCH.isoformat(),
        bookmaker="Book A", clock="provider")}
    del row["odds"]
    data["publication"]["rows"]["92"] = dict(data["model_publication"]["rows"]["92"],
        side="away", median=1.82, source_at=SOURCE.isoformat())
    save()
    assert legs(tmp_path, DAY, NOW) == [dict(leg, offers={})]
    del data["model_publication"]
    save()
    assert legs(tmp_path, DAY, NOW) == []


@pytest.mark.parametrize("defect", ["future", "before_decision", "pre_revision", "missing_source", "nan",
                                    "short", "ambiguous", "invalid_other_side", "string", "naive"])
def test_invalid_price_never_changes_model(tmp_path, state, defect):
    _, row, save = state
    if defect == "future":
        row["price_observed_at"] = START.isoformat()
    elif defect == "before_decision":
        row["price_observed_at"] = (DECIDED - timedelta(seconds=1)).isoformat()
    elif defect == "pre_revision":
        row["revision_confirmed_at"] = DECIDED.isoformat()
    elif defect == "missing_source":
        del row["price_source_at"]
    elif defect == "naive":
        row["price_source_at"] = SOURCE.replace(tzinfo=None).isoformat()
    else:
        row["odds"] = {
            "nan": {"Book": [1.1, 9., float("nan")]}, "short": {"Book": [2., 2.]},
            "ambiguous": {"Book": [5., 9., 1.2], "BOOK": [5., 9., 1.6]},
            "invalid_other_side": {"Book": [True, 9., 1.2]}, "string": {"Book": [5., 9., "1.2"]},
        }[defect]
    save()
    leg, = legs(tmp_path, DAY, NOW)
    assert leg["offers"] == {} and leg["selection"] == "away"


def test_only_published_current_zurich_day_before_start(tmp_path, state, monkeypatch):
    data, _, save = state
    assert not legs(tmp_path, DAY, START)
    assert not legs(tmp_path, DAY + timedelta(days=1), NOW)
    monkeypatch.delenv("BETBOY_HANDBALL_PILOT")
    assert not legs(tmp_path, DAY, NOW)
    monkeypatch.setenv("BETBOY_HANDBALL_PILOT", "1")
    data["model_publication"]["rows"]["92"]["fixture"][2] = 13
    save()
    assert not legs(tmp_path, DAY, NOW)


@pytest.mark.parametrize("defect,expected", [
    ("win", "WIN"), ("draw", "LOSS"), ("home", "LOSS"), ("no_score", "UNRESOLVED"),
    ("different_vector", "UNRESOLVED"), ("different_revision", "UNRESOLVED"),
    ("moved", "UNRESOLVED"), ("different_team", "UNRESOLVED"), ("forged_score", "UNRESOLVED"),
    ("duplicate", "UNRESOLVED"), ("invalid_score", "UNRESOLVED"), ("wrong_leg", "UNRESOLVED"),
    ("wrong_id", "UNRESOLVED"), ("wrong_clock", "UNRESOLVED"),
])
def test_bound_later_regulation_result(tmp_path, state, defect, expected):
    data, row, save = state
    leg, = legs(tmp_path, DAY, NOW)
    assert outcome(tmp_path, leg, NOW, FINAL) == "UNRESOLVED"
    data["model_publication"]["rows"].clear()
    row.pop("odds")
    row["result"] = {"draw": "draw", "home": "home"}.get(defect, "away")
    score = [92, START.isoformat(), 11, 12, 27, {"draw": 27, "home": 25}.get(defect, 28)]
    data["study_input"] = dict(version=1, observed_at=FINAL.isoformat(), games=[score])
    if defect == "no_score":
        data["study_input"]["games"].clear()
    elif defect == "different_vector":
        row["p"].update(home=.19, draw=.09)
    elif defect == "different_revision":
        row["revision_confirmed_at"] = DECIDED.isoformat()
    elif defect == "moved":
        score[1] = (START + timedelta(seconds=1)).isoformat()
    elif defect == "different_team":
        score[2] = 17
    elif defect == "forged_score":
        row["result"] = "home"
    elif defect == "duplicate":
        data["study_input"]["games"].append(score)
    elif defect == "invalid_score":
        score[-1] = 1000
    elif defect == "wrong_leg":
        leg["market_key"] = "HANDBALL_HANDICAP"
    elif defect == "wrong_id":
        leg["forecast_id"] = "a" * 64
    elif defect == "wrong_clock":
        row["decided_at"] = FETCH.isoformat()
    save()
    assert outcome(tmp_path, leg, NOW, FINAL) == expected
    assert outcome(tmp_path, leg, NOW, FINAL - timedelta(seconds=1)) == "UNRESOLVED"
    assert outcome(tmp_path, leg, START, FINAL) == "UNRESOLVED"


@pytest.mark.parametrize("retry", [False, True])
def test_later_regular_prices_keep_first_eligible_book_without_mutating_forecast(tmp_path, state, monkeypatch, retry):
    from handball_pilot import run_pilot, refresh_europe_prices
    from scanners.api_handball import HANDBALL_LEAGUES, HandballGame, HandballMarket

    data, row, save = state
    monkeypatch.setenv("INVOCATION_ID", "regular")
    profile = next(p for p in HANDBALL_LEAGUES if p.code == "DE")
    game = HandballGame(92, 39, 2026, START, 11, 12, "TSV 1", "HC 2", "NS", None, None)
    market = HandballMarket(NOW, {"Book A": (4., 9., 2.4), "B": (4., 9., 1.24), "New": (4., 9., 1.25)})

    class Feed:
        def league_games(self, *args):
            return [game]

        def league_prices(self, *args, **kwargs):
            return {92: market}

        def confirm_price_game(self, *args, **kwargs):
            return game, None

        def price_with_diagnostic(self, *args, **kwargs):
            return market, None

    path = tmp_path / "handball_pilot_2026.json"
    if retry:
        data["price_checks"] = dict(version=1, cases={"92": dict(
            reason="provider_omitted_fixture", checked_at=FETCH.isoformat())})
        save()
        refresh_europe_prices(Feed(), directory=tmp_path, clock=lambda: NOW)
    else:
        run_pilot(Feed(), path=path, league=profile, clock=lambda: NOW)
    assert json.loads(path.read_text(encoding="utf-8"))["forecasts"]["92"] == row
    leg, = legs(tmp_path, DAY, NOW)
    assert {key: val["odds"] for key, val in leg["offers"].items()} == {
        "api-handball:Book A": 1.2, "api-handball:B": 1.24, "api-handball:New": 1.25}
    row["p"].update(home=.19, draw=.09)
    save()
    changed, = legs(tmp_path, DAY, NOW)
    assert changed["forecast_id"] != leg["forecast_id"]
    assert set(changed["offers"]) == {"api-handball:Book A"}


@pytest.mark.parametrize("defect", ["broken_digest", "arbitrary_fields", "wrong_shape", "no_fetch"])
def test_bad_sidecar_cannot_override_model_or_lose_a_known_book(tmp_path, state, defect):
    from chain_handball import retain_prices
    from consumer_tip_history import _hash
    from scanners.api_handball import HANDBALL_LEAGUES, HandballMarket

    data, _, _ = state
    profile = next(p for p in HANDBALL_LEAGUES if p.code == "DE")
    original, = legs(tmp_path, DAY, NOW)
    retain_prices(tmp_path, profile, data, {92: HandballMarket(NOW, {"New": (4., 9., 1.25)})}, NOW)
    assert set(tmp_path.glob("*.json")) == {tmp_path / "handball_pilot_2026.json"}
    path = tmp_path / "chain_handball" / "de.json"
    cache = json.loads(path.read_text(encoding="utf-8"))
    key, = cache["packets"]
    packet, = cache["packets"][key]
    if defect == "arbitrary_fields":
        packet["revision_confirmed_at"] = SOURCE.isoformat()
    elif defect == "wrong_shape":
        cache["packets"][key] = 42
    elif defect == "no_fetch":
        del packet["price_observed_at"]
        packet["price_source_at"] = SOURCE.isoformat()
    cache["digest"] = "wrong" if defect == "broken_digest" else _hash(cache["packets"])
    path.write_text(json.dumps(cache), encoding="utf-8")
    assert legs(tmp_path, DAY, NOW) == [original]
