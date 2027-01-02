from datetime import timedelta
import pytest
import chain_prices as prices
import chain_trial as trial
import daily_accumulator_receipts as ledger
from test_daily_accumulators import NOW


def leg(i, sport, book, name, **offer):
    point = dict(odds=1.2, clock="provider", observed_at=NOW.isoformat(), fetched_at=NOW.isoformat(), bookmaker=name)
    point.update(offer)
    return dict(sport=sport, forecast_id=f"{i:064x}", event_key=f"{sport}:{i}", model_version="v", signal_key=str(i),
                event_label=str(i), starts_at=(NOW+timedelta(hours=2)).isoformat(), modeled_at=NOW.isoformat(),
                participants=[f"{sport}:{i}a", f"{sport}:{i}b"], aliases=[], participant_names=[],
                probability=.9-.03*i, market_key="H2H", selection="Home", offers={book: point})


def mixed():
    return [leg(1, "football", "api-football:8", "Bet365"),
            leg(2, "basketball", "api-sports-basketball:4", "Bet365", clock="retrieval"),
            leg(3, "ice_hockey", "api-sports-ice_hockey:3", "bet365"),
            leg(4, "handball", "api-handball:Bet365", "Bet365"),
            leg(5, "volleyball", "api-sports-volleyball:15", "Bet365")]


def test_mixed_quartet_keeps_native_identity_and_original_rank(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    pool = prices.cluster(mixed()[::-1], NOW)
    selected, = ledger.capture_day(tmp_path / trial.DB_NAME, day=NOW.date(), as_of=NOW,
        pool=pool, select=trial._select, policy=trial.POLICY, arm=trial.ARM, on_insert=trial._seal)
    assert selected["bookmaker_id"] == "book:bet365"
    assert [l["offers"]["book:bet365"]["bookmaker_id"] for l in selected["legs"]] == [
        "api-football:8", "api-sports-basketball:4", "api-sports-ice_hockey:3", "api-handball:Bet365"]
    assert selected["price_status"] == "historical"
    assert trial.report(tmp_path, as_of=NOW)["pending"] == 1


@pytest.mark.parametrize("sport,book,name", [
    ("tennis", "odds-api:pinnacle", "Pinnacle"), ("esports", "oddspapi:pinnacle", "Pinnacle"),
    ("football", "api-football:4", "Pinnacle"), ("basketball","api-sports-basketball:12","Pinnacle")])
def test_allow_exact_pinnacle(sport, book, name):
    assert "book:pinnacle" in prices.cluster([leg(1, sport, book, name)], NOW)[0]["offers"]


@pytest.mark.parametrize("other", [
    leg(1,"football","api-football:3","Betfair"), leg(1,"football","api-football:8","Bet365 US"),
    leg(1,"football","api-football:11","Bet365"), leg(1,"football","api-football:8","Bet365",odds=1.19),
    leg(1,"football","api-football:8","Bet365",fetched_at=(NOW+timedelta(seconds=1)).isoformat()),
    leg(1,"football","api-football:8","Bet365",fetched_at=(NOW-timedelta(seconds=1)).isoformat()),
    leg(1,"football","api-sports-ice_hockey:3","Bet365")])
def test_no_false_identity_or_bad_clock(other):
    assert not trial._select(prices.cluster([other, *mixed()[1:4]], NOW), frozen=[])


def test_multiple_ids_for_one_brand_in_one_feed_cannot_be_combined():
    pool = prices.cluster([*mixed(), leg(6, "volleyball", "api-sports-volleyball:16", "Bet365")], NOW)
    assert not any("book:bet365" in l["offers"] for l in pool if l["sport"] == "volleyball")


def test_esports_uses_exact_selected_side_never_a_future_update():
    from test_esports_prices import NOW as at, event, quote

    raw = event()
    changed = raw["bookmakerOdds"]["1xbet"]["markets"]["171"]["outcomes"]["171"]["players"]["0"]
    changed["changedAt"] = (at+timedelta(seconds=30)).isoformat()
    offers = prices.exact_offers(quote(e=raw), at)
    assert list(offers) == ["oddspapi:pinnacle"]
    assert offers["oddspapi:pinnacle"]["clock"] == "provider"


def test_basketball_keeps_real_price_without_inventing_source_time():
    from test_team_sport_prices import NOW as at, row, game, odds
    from team_sport_prices import parse_game_quotes

    q, = parse_game_quotes(odds(), [row()], game(), fetched_at=at).values()
    offers = prices.exact_offers(q, at)
    assert len(offers) == 3
    assert all(o["clock"] == "retrieval" and o["odds"] == 1.75 for o in offers.values())


def test_native_tennis_timestamp_kept():
    from test_daily_accumulator_prices import _gea_zhang_quote_fixture, parse_h2h_event_consensus
    from datetime import datetime, timezone

    at = datetime(2030, 9, 30, 8, tzinfo=timezone.utc)
    c, payload = _gea_zhang_quote_fixture(at-timedelta(minutes=1))
    q = parse_h2h_event_consensus(payload, [c], fetched_at=at)[c["candidate_id"]]
    assert prices.exact_offers(q, at)["odds-api:pinnacle"]["observed_at"] == (at-timedelta(minutes=1)).isoformat()


def test_new_policy_cannot_overwrite_old_seal(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    path = tmp_path / trial.DB_NAME
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE chain_seals(day TEXT PRIMARY KEY, digest BLOB NOT NULL)")
        db.execute("INSERT INTO chain_seals VALUES(?,?)", (NOW.date().isoformat(), b"original"))
    assert ledger.capture_day(path, day=NOW.date(), as_of=NOW, pool=prices.cluster(mixed(), NOW),
        select=trial._select, policy=trial.POLICY, arm=trial.ARM, on_insert=trial._seal)
    assert trial.report(tmp_path, as_of=NOW)["pending"] == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT digest FROM chain_seals").fetchone()[0] == b"original"
