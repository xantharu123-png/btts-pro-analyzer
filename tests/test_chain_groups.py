"""Prospective disjoint groups, separate from the immutable first quartet."""
from datetime import timedelta
import sqlite3

import pytest

import chain_prices
import chain_trial as trial
import daily_accumulator_receipts as ledger
from test_chain_prices import leg
from test_chain_trial import worker as worker
from test_daily_accumulators import NOW


def candidates(count):
    raw = []
    for i in range(1, count + 1):
        feed = ("ice_hockey", "api-sports-ice_hockey:3") if i % 2 == 0 else ("football", "api-football:8")
        item = leg(i, *feed, "Bet365", odds=1.20 if i <= 16 else 3.00)
        item["probability"] = .85 - .02 * i
        raw.append(item)
    return chain_prices.cluster(raw[::-1], NOW)


@pytest.fixture
def capture(tmp_path, monkeypatch):
    def run(pool, when=NOW):
        monkeypatch.setattr(ledger, "_now", lambda: when)
        monkeypatch.setattr(trial, "_pool", lambda *a, **k: (pool, {"eligible": len(pool)}))
        return trial.record_trial([], as_of=when, history_path=tmp_path/"history.db",
                                  evidence_path=tmp_path/"forecast_evidence.db")
    return run


def test_sixteen_distinct_leads_in_four_ranked_groups_without_sport_or_odds_bias(tmp_path, capture):
    report = capture(candidates(20))
    groups = trial.groups_for_day(tmp_path, as_of=NOW)
    assert [n for n, _ in groups] == [1, 2, 3, 4]
    assert [int(l["signal_key"]) for _, s in groups for l in s["legs"]] == list(range(1, 17))
    assert all(s["bookmaker_id"] == "book:bet365" for _, s in groups)
    assert report["group_count"] == 4
    assert report["pending"] == 1  # original comparison remains a day, not four observations
    assert all(report["by_group"][str(n)]["pending"] == 1 for n in range(1, 5))
    assert len(ledger.load_day(tmp_path/trial.DB_NAME, day=NOW.date(),
                               policy=trial.POLICY, arm=trial.ARM)) == 1


def test_frozen_groups_are_never_replaced_or_reused_on_later_refresh(tmp_path, capture):
    capture(candidates(9))
    first = trial.groups_for_day(tmp_path, as_of=NOW)
    assert len(first) == 2
    expanded = candidates(16)
    expanded[0]["probability"] = .99
    later = NOW + timedelta(minutes=47)
    capture(expanded, later)
    groups = trial.groups_for_day(tmp_path, as_of=later)
    assert len(groups) == 4 and groups[:2] == first
    assert groups[2][1]["legs"][0]["signal_key"] == "16"
    assert groups[2][1]["price_status"] == "historical"
    assert len({l["event_key"] for _, s in groups for l in s["legs"]}) == 16
    assert trial.groups_for_day(tmp_path, as_of=NOW) == first
    assert trial.groups_for_day(tmp_path, as_of=NOW + timedelta(days=1)) == []


@pytest.mark.parametrize("field", ["participants", "participant_names", "aliases"])
def test_no_cross_group_identity_reuse(field, tmp_path, capture):
    pool = candidates(8)
    pool[0][field] = [pool[-1]["event_key"]]
    capture(pool)
    assert len(trial.groups_for_day(tmp_path, as_of=NOW)) == 1


def test_group_needs_common_book_but_can_use_another_than_original(tmp_path, capture):
    pool = candidates(8)
    more = chain_prices.cluster([leg(i, "football", "api-football:11", "1xBet") for i in range(9, 13)], NOW)
    capture(pool[1:] + more[:3])
    assert len(trial.groups_for_day(tmp_path, as_of=NOW)) == 1
    capture(pool[1:] + more)
    assert [s["bookmaker_id"] for _, s in trial.groups_for_day(tmp_path, as_of=NOW)] == [
        "book:bet365", "book:1xbet"]


def test_additional_group_tamper_rejected_and_gap_cannot_be_refilled(tmp_path, capture):
    capture(candidates(12))
    with sqlite3.connect(tmp_path/trial.DB_NAME) as db:
        db.execute("UPDATE chain_additional_groups SET payload='{}' WHERE slot=2")
    assert len(trial.groups_for_day(tmp_path, as_of=NOW)) == 1
    assert trial.report(tmp_path, as_of=NOW)["rejected"] >= 1
    capture(candidates(20))
    assert len(trial.groups_for_day(tmp_path, as_of=NOW)) == 1


def test_group_results_never_leak_into_original_or_other_positions(tmp_path, capture, monkeypatch):
    capture(candidates(16))
    def outcome(db, leg, *args, **kwargs):
        return {"outcome": ["WIN", "LOSS", "UNRESOLVED", "VOID"][(int(leg["signal_key"])-1)//4]}
    monkeypatch.setattr("daily_accumulator_performance._leg_result", outcome)
    report = trial.report(tmp_path, as_of=NOW+timedelta(days=1))
    assert report["settled"] == 1 and report["strategies"]["singles4"]["roi"] == pytest.approx(.2)
    by_group = report["by_group"]
    assert by_group["1"]["strategies"] == report["strategies"]
    assert all(s["roi"] == -1 for s in by_group["2"]["strategies"].values())
    assert by_group["2"]["fresh_only"]["chain4_model"]["n"] == 1
    assert by_group["3"]["pending"] == by_group["4"]["void"] == 1
    assert by_group["3"]["settled"] == by_group["4"]["settled"] == 0


def test_only_unstarted_night_groups_can_cross_zurich_midnight(tmp_path, capture):
    pool = candidates(8)
    for item in pool:
        n = int(item["signal_key"])
        if n <= 4:
            continue
        item["sport"] = "ice_hockey"
        item["market_key"] = "H2H"
        item["starts_at"] = (NOW + timedelta(hours=18)).isoformat()
        item["participants"] = [f"ice_hockey:id:NHL:{n}", f"ice_hockey:id:NHL:{n+100}"]
        item["offers"]["book:bet365"]["bookmaker_id"] = "api-sports-ice_hockey:3"
    capture(pool)
    assert [i for i, _ in trial.groups_for_day(tmp_path, as_of=NOW + timedelta(hours=17))] == [2]
    assert not trial.groups_for_day(tmp_path, as_of=NOW + timedelta(hours=18))


def test_rail_deadline_and_entitlement(monkeypatch):
    import app
    from test_workflow_integrity import _RecordingStreamlit

    monkeypatch.setattr(app, "st", _RecordingStreamlit())
    calls = []
    monkeypatch.setattr("daily_accumulator_surface.render_daily_accumulators",
                        lambda *args, **kw: NOW + timedelta(hours=2))
    monkeypatch.setattr("chain_surface.render_chain_groups",
                        lambda *args, **kw: calls.append(kw["as_of"]) or NOW+timedelta(minutes=15))
    for enabled in (True, False):
        result = app._render_editorial_rail((), (), daily3_allowed=enabled, target_label="Heute", as_of=NOW)
        assert result == (NOW + timedelta(minutes=15) if enabled else None)
    assert calls == [NOW]


def test_normal_publication_adds_new_leads_only_on_followup(worker, tmp_path):
    import forecast_evidence
    import tip_publication
    from test_daily_accumulators import model

    snap, db, _, run = worker
    assert run()["chain_trial"]["group_count"] == 1
    later = NOW + timedelta(minutes=45)
    extra = [model(i, p=.62, odds=1.2) for i in range(6, 9)]
    rows = [dict(tip_publication.compact_signal_row(s), event_identity=f"football:{s.fixture_id}",
                 home_id=s.home_team_id, away_id=s.away_team_id, source="football_challenge") for s in extra]
    evidence = forecast_evidence.record_forecast_run(dict(generated_at=NOW.isoformat(),
        selection_policy_version="test-v1", model_candidates=rows), db, "test-model-v1")
    assert evidence["recorded"] == 3
    snap.forecasts.extend(extra)
    result = run(prices=True, when=later)["chain_trial"]
    assert result["group_count"] == 2
    first, second = trial.groups_for_day(tmp_path, as_of=later)
    assert [entry["fixture_id"] for entry in first[1]["legs"]] == [1, 2, 3, 4]
    assert [entry["fixture_id"] for entry in second[1]["legs"]] == [5, 6, 7, 8]
    assert second[1]["price_status"] == "historical"
