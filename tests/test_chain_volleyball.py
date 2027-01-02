"""Offline: use the regular publication and native volleyball result, never an API."""
from datetime import timedelta
import json
import re

import pytest

from tests.test_volleyball_daily import NOW, START, Provider, fixture, offer, price, schedule
from volleyball_daily import publish
from volleyball_history import capture
from volleyball_model import Forecast, parse_game, scorelines, set_markets
from volleyball_quality import rebuild_hybrid


DAY = NOW.date()
FINAL = NOW + timedelta(days=1)


def _publish(directory, row):
    provider = Provider(directory)
    schedule(provider)
    if row:
        provider.responses["odds", 97, 2026] = [row]
    report = publish(provider.client(), path=directory / "volleyball_latest.json",
                     history_path=directory / "volleyball_offers.json")
    assert [c for c in provider.calls if c[0] == "odds"] == [("odds", 97, 2026)]
    return report


def test_primary_before_any_render_individual_old_prices_and_no_refresh(tmp_path):
    import chain_volleyball as chain

    earlier = (NOW - timedelta(days=3)).isoformat()
    row = price(offer(5, "Home -2.5", "1.20"), offer(2, "Home -2.5", "1.10"),
                offer(8, "Home -2.5", "1.15"), offer(1, "Away -2.5", "8.00"))
    report = _publish(tmp_path, dict(row, update=earlier))
    assert report["set_handicap_prices"]["offered"]["missing"] == 1
    leg, = chain.legs(tmp_path, DAY, NOW + timedelta(hours=8))
    assert leg["signal_key"] == "volleyball:9710:set_handicap:home:-2.5"
    assert leg["market_key"] == "VOLLEYBALL_SET_HANDICAP"
    assert leg["model_version"] == "volleyball-daily-v3"
    assert leg["modeled_at"] == NOW.isoformat()
    assert re.fullmatch("[a-f0-9]{64}", leg["forecast_id"])
    assert leg["offers"] == {
        "api-sports-volleyball:5": dict(bookmaker="Book 5", clock="provider", odds=1.20,
                                       observed_at=earlier, fetched_at=NOW.isoformat())}
    assert not chain.legs(tmp_path, DAY, START)
    assert not chain.legs(tmp_path, DAY, NOW - timedelta(seconds=1))
    assert not chain.legs(tmp_path, DAY + timedelta(days=1), NOW)
    _publish(tmp_path, price(offer(5, "Home -2.5", "4.5")))
    assert chain.legs(tmp_path, DAY, NOW) == [leg]


@pytest.mark.parametrize("p, market, selection, expected", [
    (.50, "Total Sets", "Over 3.5", "LOSS"), (.6, "Match Winner", "Home", "WIN"),
])
def test_other_actual_leads_keep_their_own_prices(tmp_path, monkeypatch, p, market, selection, expected):
    import chain_volleyball as chain

    fit = Forecast(p, p, 0., 10, 12, 1, 1, DAY - timedelta(days=3), scorelines(p), set_markets(p))
    monkeypatch.setattr("volleyball_daily.hybrid_forecast", lambda *a, **kw: rebuild_hybrid(fit, p))
    row = price(offer(1, selection, "1.85", market), offer(2, "Home -2.5", "7.5"))
    assert _publish(tmp_path, row)["chain_capture"] == dict(status="completed", new=1, priced=1)
    leg, = chain.legs(tmp_path, DAY, NOW)
    assert list(leg["offers"]) == ["api-sports-volleyball:1"]
    assert leg["offers"]["api-sports-volleyball:1"]["odds"] == 1.85
    capture(tmp_path / "volleyball_offers.json", [], [parse_game(fixture(9710, START, finished=True))], FINAL)
    assert chain.outcome(tmp_path, leg, NOW, FINAL) == expected


def test_side_capture_failure_never_blocks_publication_or_backfills(tmp_path, monkeypatch):
    import chain_volleyball as chain

    def failed(*a):
        raise RuntimeError("sensitive detail")

    row = price(offer(3, "Home -2.5", "1.70"))
    with monkeypatch.context() as patch:
        patch.setattr(chain, "capture_publication", failed)
        report = _publish(tmp_path, row)
    assert report["chain_capture"] == {"status": "unavailable", "error_type": "RuntimeError"}
    assert report["set_handicap_prices"]["offered"]["quoted"] == 1
    _publish(tmp_path, row)
    assert not chain.legs(tmp_path, DAY, NOW)


def test_damaged_price_cannot_erase_a_bound_model_or_create_a_new_price(tmp_path):
    import chain_volleyball as chain

    _publish(tmp_path, price(offer(3, "Home -2.5", "1.70")))
    original, = chain.legs(tmp_path, DAY, NOW)
    path = tmp_path / "volleyball_offers.chain.json"
    data = json.loads(path.read_bytes())
    for value in (3.5, float("nan")):
        data["rows"]["9710"]["offers"]["api-sports-volleyball:3"]["odds"] = value
        path.write_text(json.dumps(data), encoding="utf-8")
        assert chain.legs(tmp_path, DAY, NOW) == [dict(original, offers={})]
    data["rows"]["9710"]["model"]["fit_id"] = "0"*64
    path.write_text(json.dumps(data), encoding="utf-8")
    assert not chain.legs(tmp_path, DAY, NOW)


def test_regular_publication_through_shared_chain_ledger_and_report(tmp_path, monkeypatch):
    import chain_trial
    import daily_accumulator_receipts as ledger

    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    fit = Forecast(.6, .6, 0., 10, 12, 1, 1, DAY - timedelta(days=3), scorelines(.6), set_markets(.6))
    monkeypatch.setattr("volleyball_daily.hybrid_forecast", lambda *a, **kw: rebuild_hybrid(fit, .6))
    source = Provider(tmp_path)
    games, quotes, finals = [], [], []
    for n in range(4):
        teams = dict(home=2*n + 1, away=2*n + 2)
        game = fixture(9710+n, START, **teams)
        games.append(game)
        finals.append(parse_game(fixture(9710+n, START, **teams, finished=True)))
        quotes.append(dict(game_id=game["id"], league=game["league"],
                           update=(NOW - timedelta(hours=50)).isoformat(),
                           bookmakers=[dict(offer(5, "Home", "1.50", "Match Winner"), name="Bet365")]))
    source.responses["games", 97, 2026] = games
    source.responses["odds", 97, 2026] = quotes
    path = tmp_path / "volleyball_offers.json"
    publish(source.client(), path=tmp_path / "volleyball_latest.json", history_path=path)
    status = chain_trial.record_trial([], as_of=NOW, history_path=tmp_path / "history.db",
                                      evidence_path=tmp_path / "forecast_evidence.db")
    assert status["status"] == "frozen" and status["pending"] == 1
    capture(path, [], finals, FINAL)
    report = chain_trial.report(tmp_path, as_of=FINAL)
    assert report["settled"] == 1
    assert report["strategies"]["singles4"]["net_units"] == .5
    assert report["fresh_only"]["singles4"]["n"] == 0


@pytest.mark.parametrize("fault", ["missing", "wrong_line", "future", "duplicate_book",
                                    "duplicate_price", "partial", "invalid_odd"])
def test_exact_or_model_only(tmp_path, fault):
    import chain_volleyball as chain

    book = offer(3, "Home -2.5", "1.70")
    row = price(book)
    if fault == "missing":
        row = None
    elif fault == "wrong_line":
        row = price(offer(3, "Home -1.5", "1.70"))
    elif fault == "future":
        row["update"] = (NOW + timedelta(seconds=1)).isoformat()
    elif fault == "duplicate_book":
        row["bookmakers"].append(book)
    elif fault == "duplicate_price":
        book["bets"] *= 2
    elif fault == "partial":
        del row["game"]["teams"]
    else:
        row = price(offer(3, "Home -2.5", "NaN"))
    _publish(tmp_path, row)
    leg, = chain.legs(tmp_path, DAY, NOW)
    assert not leg["offers"]


@pytest.mark.parametrize("winner", [True, False])
def test_only_bound_original_and_complete_later_result(tmp_path, winner):
    import chain_volleyball as chain

    _publish(tmp_path, price(offer(7, "Home -2.5", "1.60")))
    leg, = chain.legs(tmp_path, DAY, NOW)
    history = tmp_path / "volleyball_offers.json"
    assert chain.outcome(tmp_path, leg, NOW, FINAL) == "UNRESOLVED"
    result = fixture(9710, START, finished=True)
    if not winner:
        result["scores"] = {"home": 0, "away": 3}
        for key in ("first", "second", "third"):
            result["periods"][key] = {"home": 19, "away": 25}
    capture(history, [], [parse_game(result)], FINAL)
    assert chain.outcome(tmp_path, leg, NOW, FINAL) == ("WIN" if winner else "LOSS")
    assert chain.outcome(tmp_path, leg, NOW, FINAL - timedelta(seconds=1)) == "UNRESOLVED"
    assert chain.outcome(tmp_path, leg, START, FINAL) == "UNRESOLVED"
    for key, changed in [("model_version", "other"), ("selection", "other"), ("probability", .51),
                         ("forecast_id", "0"*64), ("participants", []), ("signal_key", "other")]:
        assert chain.outcome(tmp_path, dict(leg, **{key: changed}), NOW, FINAL) == "UNRESOLVED"
    data = json.loads(history.read_bytes())
    data["rows"]["9710"]["fixture"][1] = 66
    history.write_text(json.dumps(data), encoding="utf-8")
    assert chain.outcome(tmp_path, leg, NOW, FINAL) == "UNRESOLVED"
