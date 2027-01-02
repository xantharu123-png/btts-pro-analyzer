from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
import json
import sqlite3
from types import SimpleNamespace

import pytest

import chain_trial as trial
import consumer_tip_history as history
import daily_accumulator_receipts as ledger
import ev_signal_sources
import forecast_evidence as evidence
import tip_publication as publication
from test_daily_accumulators import NOW, model
from test_selection_performance import result


def slip():
    return dict(bookmaker_id="A", legs=[
        dict(event_key=str(i), probability=p, starts_at=f"2027-01-02T{hour}:00:00+00:00",
             offers={"A": {"odds": price}})
        for i, (hour, p, price) in enumerate([(14, .85, 1.5), (12, .8, 1.8), (14, .75, 2), (11, .7, 3)])
    ])


def test_first_three_only_then_order_by_kickoff_and_four_by_model():
    # A loss first stops the 3. On the 4, the 0.5 left after step 2
    # earns 1.0 then 3.0. Singles use 1/3 or 1/4 of the same one unit.
    assert trial.returns_for_day(slip(), ["WIN", "LOSS", "WIN", "WIN"]) == {
        "chain3_kickoff": -1, "chain4_model": 2, "singles3": Decimal(".5") / 3,
        "singles4": Decimal(".625"), "accumulator4": -1,
    }


def test_tied_kickoff_uses_model_order_and_fixed_maximum_stake():
    got = trial.returns_for_day(slip(), ["LOSS", "WIN", "WIN", "WIN"])
    assert got["chain4_model"] == -1
    assert got["chain3_kickoff"] == Decimal(".6")
    wins = trial.returns_for_day(slip(), ["WIN"] * 4)
    assert wins["chain4_model"] == Decimal("4.3")
    assert wins["accumulator4"] == Decimal("15.2")
    assert wins["chain3_kickoff"] == Decimal("2.3")


@pytest.mark.parametrize("outcome", ["VOID", "UNRESOLVED", None])
def test_no_partial_day_even_if_an_early_loss_decides_the_chain(outcome):
    with pytest.raises(ValueError):
        trial.returns_for_day(slip(), ["LOSS", "WIN", "WIN", outcome])


def test_loss_runs_use_net_not_missed_legs_and_zero_breaks_sequence():
    assert trial.summarize([])["roi"] is None
    stats = trial.summarize([Decimal(x) for x in ("-1", "-0.5", "0", "-0.2", "1", "-0.2")])
    assert stats["n"] == 6 and stats["loss_days"] == 4
    assert stats["current_loss_streak"] == 1 and stats["max_loss_streak"] == 2
    assert stats["wipeouts"] == 1
    assert stats["roi"] == -.15 and stats["net_units"] == -.9
    assert stats["max_drawdown_units"] == 1.7


@pytest.fixture
def worker(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "_now", lambda: NOW)
    monkeypatch.setattr(history, "_now", lambda: NOW)
    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    signals = [model(i, p=.85-.025*i, odds=1.2 if i == 1 else 1.6) for i in range(1, 6)]
    snap = SimpleNamespace(status=SimpleNamespace(generated_at=NOW), forecasts=signals)
    monkeypatch.setattr(ev_signal_sources, "automated_wettfinder_snapshot", lambda *a, **kw: snap)
    rows = [dict(publication.compact_signal_row(s), event_identity=f"football:{s.fixture_id}",
                 home_id=s.home_team_id, away_id=s.away_team_id, source="football_challenge") for s in signals]
    db = tmp_path / "forecast_evidence.db"
    stored = evidence.record_forecast_run(dict(generated_at=NOW.isoformat(), selection_policy_version="test-v1",
        model_candidates=rows), db, "test-model-v1")
    assert stored["recorded"] == 5

    def run(*, prices=False, when=NOW):
        monkeypatch.setattr(history, "_now", lambda: when)
        monkeypatch.setattr(ledger, "_now", lambda: when)
        entry = publication.record_default_lead_publication if prices else publication.record_automatic_publication
        return entry(tmp_path/"existing.json", as_of=when, db_path=tmp_path/"history.db", forecast_db_path=db)

    return snap, db, rows, run


def saved(directory):
    return ledger.load_day(directory/trial.DB_NAME, day=NOW.date(), policy=trial.POLICY, arm=trial.ARM)


def nhl_offer(row, fetched, *, age=15, price="1.20", book=1, book_name=None):
    from team_sport_prices import parse_game_quotes
    from test_team_sport_prices import game, odds

    native = dict(game("ice_hockey"), id=int(row["provider_event_id"]), date=row["scheduled_start"],
                  teams={"home": {"name": row["competitor_a"]}, "away": {"name": row["competitor_b"]}})
    packet = odds(native, home=price, away=price)
    packet[0]["bookmakers"] = [b for b in packet[0]["bookmakers"] if b["id"] == book]
    if book_name:
        packet[0]["bookmakers"][0]["name"] = book_name
    if age is not None:
        packet[0]["update"] = (fetched - timedelta(minutes=age)).isoformat()
    return parse_game_quotes(packet, [row], native, fetched_at=fetched)[row["candidate_id"]].to_dict()


@pytest.fixture
def nhl_worker(tmp_path, monkeypatch, request):
    from riskobet_candidates import adapt_research_matchwinner
    from team_sport_forecasts import team_sport_forecast_rows
    from test_sports_prematch import NOW as clock, event, history as games

    monkeypatch.setattr(evidence, "_now", lambda: clock)
    snapshots = []
    n_games = getattr(request, "param", 4)
    for index in range(1, n_games + 1):
        start = clock + timedelta(hours=12, minutes=30*index)
        game = event("ice_hockey", provider_event_id=str(2030010000+index), starts_at=start.isoformat(),
                     source_observed_at=clock.isoformat(), home_team_id=str(index), away_team_id=str(9-index),
                     home_team=f"Team {index}", away_team=f"Team {9-index}")
        snapshots.append(adapt_research_matchwinner("ice_hockey", game, games("ice_hockey"), modeled_at=clock).snapshot)
    rows = team_sport_forecast_rows(SimpleNamespace(snapshots=snapshots), now=clock, target_date=clock.date())
    db = tmp_path/"forecast_evidence.db"
    entry = evidence.record_forecast_run(dict(generated_at=clock.isoformat(), selection_policy_version="test-v1",
        model_candidates=rows), db, "test-model-v1")
    assert entry["recorded"] == 2 * n_games
    snap = SimpleNamespace(status=SimpleNamespace(generated_at=clock))
    monkeypatch.setattr(ev_signal_sources, "automated_wettfinder_snapshot", lambda *a, **kw: snap)

    def run(*, at=clock, fetched=None, **last):
        monkeypatch.setattr(history, "_now", lambda: at)
        monkeypatch.setattr(ledger, "_now", lambda: at)
        snap.overnight = at.astimezone(trial.ZURICH).date() != clock.date()
        if snap.overnight:
            snap.status = None
        snap.forecasts = []
        for row in rows:
            args = {k: v for k, v in row.items() if k in ev_signal_sources.ModelSignal.__dataclass_fields__}
            quote = nhl_offer(row, fetched or at, **(last if row["provider_event_id"] == "2030010004" else {}))
            snap.forecasts.append(ev_signal_sources.ModelSignal(**args, event_label=row["event"], reference_quote=quote))
        return publication.record_default_lead_publication(tmp_path/"state.json", as_of=at,
            db_path=tmp_path/"history.db", forecast_db_path=db)
    return clock, db, rows, run


def test_native_nhl_night_is_frozen_and_settled_on_its_original_day(nhl_worker, tmp_path, monkeypatch):
    clock, db, rows, run = nhl_worker
    receipt = run(age=45)
    assert receipt["chain_trial"]["status"] == "frozen", receipt
    group, = ledger.load_day(tmp_path/trial.DB_NAME, day=clock.date(), policy=trial.POLICY, arm=trial.ARM)
    assert group["bookmaker_id"] == "api-sports-ice_hockey:1"
    assert len(group["legs"]) == 4
    last = next(leg for leg in group["legs"] if "ice_hockey:id:NHL:4" in leg["participants"])
    assert last["offers"][group["bookmaker_id"]]["observed_at"] == (clock-timedelta(minutes=45)).isoformat()
    for leg in group["legs"]:
        row = next(row for row in rows if row["candidate_id"] == leg["signal_key"])
        result(db, monkeypatch, dict(row, fixture_id=None), "WIN")
    data = trial.report(tmp_path, as_of=clock+timedelta(days=1))
    assert (data["settled"], data["rejected"]) == (1, 0)
    assert data["strategies"]["singles4"]["roi"] == .2


@pytest.mark.parametrize("age,kind", [(None, "retrieval"), (46, "provider")])
def test_paper_price_keeps_the_original_clock_even_if_old_or_fetch_only(nhl_worker, tmp_path, age, kind):
    clock, _, _, run = nhl_worker
    data = run(age=age)["chain_trial"]
    assert data["status"] == "frozen" and data["pending"] == 1
    group, = ledger.load_day(tmp_path/trial.DB_NAME, day=clock.date(), policy=trial.POLICY, arm=trial.ARM)
    point = group["legs"][-1]["offers"][group["bookmaker_id"]]
    assert point["clock"] == kind
    assert point["observed_at"] == (clock - timedelta(minutes=age or 0)).isoformat()
    assert data["fresh_only"]["singles4"]["n"] == 0
    if age is None:
        assert data["candidates"]["nhl_missing_provider_time"] == 1
        assert data["candidates"]["nhl_night"] == 4


@pytest.mark.parametrize("last", [dict(age=-1), dict(book=2),
                                  dict(price="1.19"), dict(book_name="Different sportsbook")])
def test_overnight_never_substitutes_a_fetch_clock_another_book_or_low_price(nhl_worker, tmp_path, last):
    _, _, _, run = nhl_worker
    data = run(**last)["chain_trial"]
    assert data["status"] == "waiting"
    if last == {"age": -1}:
        assert data["candidates"]["eligible"] == 3
    if last == {"book": 2}:
        assert data["candidates"]["eligible"] == 4
        assert data["candidates"]["max_at_one_book"] == 3
    assert not (tmp_path / trial.DB_NAME).exists() or trial.report(tmp_path)["pending"] == 0


def test_nhl_midnight_refresh_can_only_complete_the_previous_days_existing_leads(nhl_worker, tmp_path):
    clock, _, _, run = nhl_worker
    after = clock + timedelta(hours=10, minutes=15)  # 00:15 Zurich
    assert run(book=2)["chain_trial"]["status"] == "waiting"
    assert run(at=after, price="1.19")["chain_trial"]["status"] == "waiting"
    receipt = run(at=after)
    assert receipt["status"] == "overnight"
    assert receipt["chain_trial"]["status"] == "frozen"
    assert receipt["chain_trial"]["pending"] == 1
    assert receipt["chain_trial"]["day"] == "2026-09-05"
    group, = ledger.load_day(tmp_path/trial.DB_NAME, day=clock.date(), policy=trial.POLICY, arm=trial.ARM)
    assert group["captured_at"] == after.isoformat()
    assert not ledger.load_day(tmp_path/trial.DB_NAME, day="2026-09-06", policy=trial.POLICY, arm=trial.ARM)
    assert len(history.read_tip_publications(tmp_path/"history.db", surface=history.ALL_PAGE_LEADS)) == 4


@pytest.mark.parametrize("nhl_worker", [5], indirect=True)
def test_midnight_cannot_revive_a_partial_publication(nhl_worker, tmp_path, monkeypatch):
    import wettfinder_surface

    clock, _, _, run = nhl_worker
    monkeypatch.setattr(wettfinder_surface, "WETTFINDER_GAMES_PER_PAGE", 4)
    original = history.record_tip_publication

    def fail_last_page(path, *, surface, rows, **kwargs):
        if surface == history.ALL_PAGES and len(rows) == 1:
            raise sqlite3.OperationalError("test: second page locked")
        return original(path, surface=surface, rows=rows, **kwargs)

    monkeypatch.setattr(history, "record_tip_publication", fail_last_page)
    assert run()["chain_trial"]["status"] == "incomplete_leads"
    assert len(history.read_tip_publications(tmp_path/"history.db", surface=history.ALL_PAGE_LEADS)) == 4
    night = run(at=clock + timedelta(hours=10, minutes=15))["chain_trial"]
    assert night["status"] == "incomplete_leads"
    assert not ledger.load_day(tmp_path/trial.DB_NAME, day=clock.date(), policy=trial.POLICY, arm=trial.ARM)


def test_incomplete_refresh_cannot_expand_a_previous_complete_night_cohort(nhl_worker, tmp_path, monkeypatch):
    clock, _, rows, run = nhl_worker
    fourth = [r for r in rows if r["provider_event_id"] == "2030010004"]
    rows[:] = [r for r in rows if r not in fourth]
    assert run()["chain_trial"]["candidates"]["leads"] == 3
    rows.extend(fourth)
    original = history.record_tip_publication

    def fail_default(path, *, surface, rows, **kwargs):
        if surface == "wettfinder_default_inventory":
            raise sqlite3.OperationalError("test: default receipt unavailable")
        return original(path, surface=surface, rows=rows, **kwargs)

    monkeypatch.setattr(history, "record_tip_publication", fail_default)
    assert run(at=clock+timedelta(minutes=1))["chain_trial"]["status"] == "incomplete_leads"
    assert len(history.read_tip_publications(tmp_path/"history.db", surface=history.ALL_PAGE_LEADS)) == 4
    night = run(at=clock+timedelta(hours=10, minutes=15))["chain_trial"]
    assert night["status"] == "waiting"
    assert night["candidates"]["eligible"] == 3


def test_price_worker_keeps_diagnostic_when_a_page_was_not_captured(tmp_path, monkeypatch):
    import wettfinder_automation

    receipt = dict(status="partial", price_followup={"status": "stored"},
                   chain_trial={"status": "incomplete_leads"})
    monkeypatch.setattr(publication, "record_default_lead_publication", lambda *a, **kw: receipt)
    assert wettfinder_automation._record_visible_default_leads(tmp_path/"day.json", now=NOW) == dict(
        receipt, status="unavailable")


def test_overnight_without_earlier_leads_cannot_start_a_comparison(nhl_worker, tmp_path):
    clock, _, _, run = nhl_worker
    assert run(at=clock+timedelta(hours=11))["chain_trial"]["status"] == "waiting"
    assert not (tmp_path / "history.db").exists()
    assert not (tmp_path / trial.DB_NAME).exists()


def test_night_exception_does_not_extend_public_combos(nhl_worker, tmp_path):
    from math import prod

    clock, _, _, run = nhl_worker
    run()
    group, = ledger.load_day(tmp_path/trial.DB_NAME, day=clock.date(), policy=trial.POLICY, arm=trial.ARM)
    def three(legs, *, frozen):
        return [dict(size=3, legs=legs, bookmaker_id=group["bookmaker_id"], price_status="confirmed",
                     reference_probability=prod(leg["probability"] for leg in legs))]

    def public(legs):
        return ledger.capture_day(tmp_path/"public.db", day=clock.date(), as_of=clock, pool=legs,
                                  select=three, arm=ledger.PUBLIC_ARM)

    assert not public(group["legs"][:3])
    assert public([dict(leg, starts_at=(clock+timedelta(hours=2)).isoformat()) for leg in group["legs"][:3]])


@pytest.mark.parametrize("prices", [False, True])
def test_failed_later_page_cannot_freeze_a_partial_field(worker, tmp_path, monkeypatch, prices):
    from test_daily3_selection import football
    from test_publication_odds_floor import priced

    snap, _, _, run = worker
    snap.forecasts.extend(priced(football(i, start_hours=5), (1.6,)*3) for i in range(20, 40))
    original = history.record_tip_publication

    def fail_last_page(path, *, surface, rows, **kwargs):
        if surface == history.ALL_PAGES and len(rows) == 5:
            raise sqlite3.OperationalError("test: second page locked")
        return original(path, surface=surface, rows=rows, **kwargs)

    monkeypatch.setattr(history, "record_tip_publication", fail_last_page)
    info = run(prices=prices)
    assert info["status"] == "partial"
    assert info["chain_trial"]["status"] == "incomplete_leads"
    assert not saved(tmp_path)


@pytest.mark.parametrize("prices", [False, True])
def test_real_third_page_can_supply_quartet_without_changing_first_page_study(worker, tmp_path, prices):
    from test_daily3_selection import football
    from test_publication_odds_floor import priced

    snap, _, _, run = worker
    # Forty earlier, visible games without an evidence ID. The five eligible
    # originals are on page three, not in the default first-page cohort.
    snap.forecasts.extend(priced(football(i, start_hours=1), (1.6,)*3) for i in range(20, 60))
    info = run(prices=prices)
    first = history.read_tip_publications(tmp_path/"history.db", surface="wettfinder_default_event_leads")
    assert len(first) == 20
    assert all(tip["fixture_id"] >= 20 for pub in first for tip in pub["tips"])
    assert info["chain_trial"]["status"] == "frozen"
    assert info["chain_trial"]["candidates"]["leads"] == 45
    assert info["chain_trial"]["candidates"]["eligible"] == 5
    group, = saved(tmp_path)
    assert [leg["fixture_id"] for leg in group["legs"]] == [1, 2, 3, 4]


@pytest.mark.parametrize("prices", [True, False])
def test_worker_freezes_first_matching_quartet_not_the_highest_price(worker, tmp_path, prices):
    snap, _, _, run = worker
    snap.forecasts.reverse()
    capture = run(prices=prices)["chain_trial"]
    assert capture["status"] == "frozen" and capture["pending"] == 1
    first, = saved(tmp_path)
    assert [leg["fixture_id"] for leg in first["legs"]] == [1, 2, 3, 4]
    assert first["bookmaker_id"] == "api-football:1"
    assert first["legs"][0]["offers"][first["bookmaker_id"]]["odds"] == 1.2
    snap.forecasts.pop()
    assert run(prices=True)["chain_trial"]["status"] == "frozen"
    assert saved(tmp_path) == [first]


def test_old_prices_are_prospective_paper_only(worker, tmp_path):
    *_, run = worker
    assert run(when=NOW + timedelta(minutes=36))["chain_trial"]["status"] == "frozen"
    group, = saved(tmp_path)
    assert group["price_status"] == "historical"
    assert group["legs"][0]["offers"][group["bookmaker_id"]]["fetched_at"] == NOW.isoformat()


def test_deferred_lead_can_match_one_native_book_even_when_later_median_is_low(worker, tmp_path):
    from market_consensus import parse_fixture_consensus
    snap, _, _, run = worker
    snap.forecasts.pop()
    with publication.defer_chain_trial():
        assert run()["chain_trial"]["status"] == "deferred"
    signal = snap.forecasts[0]
    books = [dict(id=n, name=f"Book {n}", bets=[dict(name="Match Winner", values=[
        dict(value=value, odd=odd) for value, odd in [("Home", value), ("Draw","4.4"), ("Away","4.9")]])])
        for n, value in enumerate(("1.25","1.10","1.15"), 1)]
    when = NOW + timedelta(minutes=1)
    packet = dict(fixture=dict(id=1, date=signal.scheduled_start), update=when.isoformat(), bookmakers=books)
    q = parse_fixture_consensus(dict(response=[packet]), [signal], fetched_at=when)[signal.candidate_id]
    snap.forecasts[0] = replace(signal, reference_quote=q.to_dict())
    assert run(when=when, prices=True)["chain_trial"]["status"] == "frozen"
    group, = saved(tmp_path)
    assert group["legs"][0]["offers"][group["bookmaker_id"]]["odds"] == 1.25


def test_mixed_report_waits_for_all_four_sports_results(worker, tmp_path, monkeypatch):
    from test_chain_prices import leg
    import chain_handball
    import chain_volleyball
    snap, db, rows, run = worker
    snap.forecasts[2:] = []
    for sig in snap.forecasts:
        from market_consensus import parse_fixture_consensus
        packet = dict(fixture=dict(id=sig.fixture_id, date=sig.scheduled_start), update=NOW.isoformat(),
                      bookmakers=[dict(id=8, name="Bet365", bets=[dict(name="Match Winner", values=[
                          dict(value=k, odd=v) for k,v in (("Home","1.6"), ("Draw","4.4"), ("Away","4.9"))])])])
        q = parse_fixture_consensus(dict(response=[packet]), [sig], fetched_at=NOW)[sig.candidate_id]
        snap.forecasts[snap.forecasts.index(sig)] = replace(sig, reference_quote=q.to_dict())
    for module, pick in [(chain_handball, leg(7, "handball", "api-handball:Bet365", "Bet365")),
                         (chain_volleyball, leg(8, "volleyball", "api-sports-volleyball:5", "Bet365"))]:
        monkeypatch.setattr(module, "legs", lambda *a, pick=pick: [pick])
        monkeypatch.setattr(module, "outcome", lambda *args: "UNRESOLVED")
    assert run()["chain_trial"]["status"] == "frozen"
    group, = saved(tmp_path)
    assert [l["sport"] for l in group["legs"]] == ["football", "football", "handball", "volleyball"]
    for row in rows[:2]:
        result(db, monkeypatch, row, "WIN")
    at = NOW + timedelta(days=1)
    monkeypatch.setattr(chain_handball, "outcome", lambda *a: "LOSS")
    assert trial.report(tmp_path, as_of=at)["pending"] == 1
    monkeypatch.setattr(chain_volleyball, "outcome", lambda *a: "WIN")
    report = trial.report(tmp_path, as_of=at)
    assert report["settled"] == 1
    assert report["fresh_only"]["singles4"]["roi"] == pytest.approx(.1)


@pytest.mark.parametrize("disappears", [True, False])
def test_keep_first_eligible_price_per_exact_original_across_refreshes(worker, tmp_path, disappears):
    snap, _, _, run = worker
    fourth = snap.forecasts[3]
    snap.forecasts[3:] = [replace(fourth, reference_quote=None)]
    assert run()["chain_trial"]["status"] == "waiting"
    snap.forecasts[0] = (replace(snap.forecasts[0], reference_quote=None) if disappears else
                         model(1, p=snap.forecasts[0].probability, odds=1.19))
    snap.forecasts[3] = fourth
    assert run(when=NOW + timedelta(minutes=36), prices=True)["chain_trial"]["status"] == "frozen"
    group, = saved(tmp_path)
    assert group["legs"][0]["offers"][group["bookmaker_id"]]["odds"] == 1.2


@pytest.mark.parametrize("problem", ["low", "missing", "wrong_event", "split_books", "unbound"])
def test_no_incomplete_or_unpriced_quartet(worker, tmp_path, problem):
    snap, _, _, run = worker
    snap.forecasts.pop()
    item = snap.forecasts[-1]
    if problem == "low":
        item = model(4, p=item.probability, odds=1.19)
    if problem == "missing":
        item = replace(item, reference_quote=None)
    if problem == "wrong_event":
        item = replace(item, reference_quote=model(8).reference_quote)
    if problem == "unbound":
        item = model(4, p=.7)
    if problem == "split_books":
        for point in item.reference_quote["points"]:
            point["bookmaker_id"] += "-other"
        item.reference_quote.pop("executable_quote", None)
    snap.forecasts[-1] = item
    info = run(prices=True, when=NOW)["chain_trial"]
    assert info["status"] == "waiting" and info["settled"] == 0
    assert all(s["roi"] is None for s in info["strategies"].values())
    assert saved(tmp_path) == []


def test_only_confirmed_results_from_the_bound_games_enter_all_arms_together(worker, tmp_path, monkeypatch):
    _, db, rows, run = worker
    run()
    at = NOW + timedelta(days=1)
    for row, outcome in zip(rows, ["LOSS", "WIN", "WIN"]):
        result(db, monkeypatch, row, outcome)
    info = trial.report(tmp_path, as_of=at)
    assert (info["pending"], info["settled"]) == (1, 0)
    result(db, monkeypatch, rows[3], "WIN")
    report = trial.report(tmp_path, as_of=at)
    assert report["settled"] == 1 and report["pending"] == 0
    arms = report["strategies"]
    assert {s["n"] for s in arms.values()} == {1}
    assert arms["singles4"]["roi"] == .2 and arms["singles3"]["roi"] == pytest.approx(.2/3)
    assert arms["chain3_kickoff"]["max_loss_streak"] == 1
    assert arms["chain4_model"]["roi"] == arms["accumulator4"]["roi"] == -1
    assert trial.report(tmp_path, as_of=NOW)["settled"] == 0


def test_void_keeps_entire_day_out_of_both_streaks_and_roi(worker, tmp_path, monkeypatch):
    _, db, rows, run = worker
    run()
    for row, outcome in zip(rows, ["LOSS", "WIN", "WIN", "VOID"]):
        result(db, monkeypatch, row, outcome)
    info = trial.report(tmp_path, as_of=NOW+timedelta(days=1))
    assert (info["settled"], info["void"], info["pending"]) == (0, 1, 0)
    assert all(s["max_loss_streak"] == 0 for s in info["strategies"].values())


def test_bad_ledger_does_not_block_regular_publication(worker, tmp_path):
    *_, run = worker
    with sqlite3.connect(tmp_path/trial.DB_NAME) as db:
        db.execute("create table daily_accumulator_receipts (unrelated text)")
    data = run()
    assert data["status"] == "completed"
    assert data["chain_trial"]["status"] == "unavailable"


def test_later_price_can_complete_first_lead_but_not_a_substitute(worker, tmp_path):
    snap, _, _, run = worker
    fourth, = snap.forecasts[3:4]
    snap.forecasts[3:] = [model(4, p=.68, key="TOTAL_UNDER_2_5")]
    assert run()["chain_trial"]["status"] == "waiting"
    snap.forecasts[3] = fourth
    assert run(prices=True)["chain_trial"]["status"] == "waiting"
    snap.forecasts[3] = model(5, p=.725, odds=1.6)
    assert run(prices=True)["chain_trial"]["status"] == "frozen"
    original, = saved(tmp_path)
    assert {leg["fixture_id"] for leg in original["legs"]} == {1, 2, 3, 5}


def test_changed_time_or_missing_book_in_stored_receipt_is_rejected(worker, tmp_path):
    *_, run = worker
    run()
    item, = saved(tmp_path)
    offer = item["legs"][0]["offers"][item["bookmaker_id"]]
    offer["observed_at"] = (NOW - timedelta(minutes=46)).isoformat()
    with sqlite3.connect(tmp_path/trial.DB_NAME) as db:
        db.execute("UPDATE daily_accumulator_receipts SET payload_json=?", (json.dumps(item),))
    report = trial.report(tmp_path, as_of=NOW+timedelta(days=1))
    assert report["rejected"] == 1
    assert report["settled"] == report["pending"] == 0


def test_rescheduled_match_cannot_change_the_kickoff_sequence_after_freeze(worker, tmp_path, monkeypatch):
    _, db, rows, run = worker
    run()
    result(db, monkeypatch, rows[0], "WIN", actual_start=NOW+timedelta(hours=4))
    for row in rows[1:4]:
        result(db, monkeypatch, row, "WIN")
    data = trial.report(tmp_path, as_of=NOW+timedelta(days=1))
    assert data["void"] == 1 and data["settled"] == 0


def test_same_participant_excluded_even_with_distinct_events(worker, tmp_path):
    *_, run = worker
    run()
    item, = saved(tmp_path)
    first, second = item["legs"][:2]
    second["participants"][1] = first["participants"][0]
    assert trial._select(item["legs"], frozen=[]) == []


def test_otherwise_plausible_price_edit_does_not_rewrite_returns(worker, tmp_path, monkeypatch):
    _, db, rows, run = worker
    run()
    for row in rows[:4]:
        result(db, monkeypatch, row, "WIN")
    at = NOW + timedelta(days=1)
    assert trial.report(tmp_path, as_of=at)["settled"] == 1
    item, = saved(tmp_path)
    item["legs"][0]["offers"][item["bookmaker_id"]]["odds"] = 1.8
    with sqlite3.connect(tmp_path/trial.DB_NAME) as connection:
        connection.execute("UPDATE daily_accumulator_receipts SET payload_json=?", (
            json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")),))
    data = trial.report(tmp_path, as_of=at)
    assert data["rejected"] == 1 and data["settled"] == 0
    assert all(value["roi"] is None for value in data["strategies"].values())


def test_ci_runs_chain_tests_in_one_folded_pytest_command():
    from pathlib import Path
    workflow = (Path(__file__).parents[1]/".github/workflows/tests.yml").read_text(encoding="utf8")
    block = workflow.split("  price-policy:", 1)[1].split("  full-a:", 1)[0]
    start = block.index("          python -m pytest")
    tests = [line for line in block[start:].splitlines() if line.strip().startswith("tests/")]
    assert "          tests/test_chain_trial.py" in tests
    assert all(len(line) - len(line.lstrip()) == 10 for line in tests)
