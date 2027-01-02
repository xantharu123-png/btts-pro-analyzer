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


@pytest.mark.parametrize("problem", ["low", "missing", "wrong_event", "split_books", "unbound", "old_fetch"])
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
    when = NOW + timedelta(minutes=36 if problem == "old_fetch" else 0)
    info = run(prices=True, when=when)["chain_trial"]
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
