from datetime import timedelta
import hashlib
import json
import sqlite3

import pytest

from daily_accumulator_performance import build_public_combo_performance
from daily_accumulator_receipts import DEFAULT_POLICY, PUBLIC_ARM, _TABLE
from tests.test_selection_performance import AS_OF, NOW, candidate, record, result


def _leg(row, identifier):
    return dict(forecast_id=identifier, event_key=row["event_identity"], sport="football",
                market_key=row["market_key"], selection="Beide treffen", evidence_selection=row["selection"],
                model_version="m1", starts_at=row["scheduled_start"], probability=row["probability"],
                event_label=f"Home {row['fixture_id']} vs Away {row['fixture_id']}", aliases=[])


def _save(path, slips, *, capture=NOW, arm=PUBLIC_ARM):
    with sqlite3.connect(path) as conn:
        conn.execute(_TABLE)
        for legs in slips:
            slip = dict(day=NOW.date().isoformat(), size=len(legs), arm=arm, policy=DEFAULT_POLICY,
                        decision_at=NOW.isoformat(), captured_at=capture.isoformat(), legs=legs)
            conn.execute("INSERT INTO daily_accumulator_receipts VALUES(?,?,?,?,?,?)",
                         (slip["day"], DEFAULT_POLICY, arm, len(legs), capture.isoformat(), json.dumps(slip)))


def _fixtures(path, monkeypatch, outcomes):
    import forecast_evidence as evidence
    monkeypatch.setattr(evidence, "_now", lambda: NOW)
    pairs = []
    for index, outcome in enumerate(outcomes, 1):
        row = candidate(fixture=index)
        identifier, = record(path, [row])["forecast_ids"]
        pairs.append((row, _leg(row, identifier), outcome))
    for row, _, outcome in pairs:
        if outcome:
            result(path, monkeypatch, row, outcome)
    return [leg for _, leg, _ in pairs]


def test_public_originals_count_legs_exactly_one_loss_and_overlap(tmp_path, monkeypatch):
    ev, combos = tmp_path / "forecast.db", tmp_path / "combos.db"
    a, b, c, d, e, f, g, h, i = _fixtures(ev, monkeypatch,
        ["WIN", "WIN", "WIN", "LOSS", "LOSS", "VOID", None, "WIN", "WIN"])
    _save(combos, [[a, b, c], [a, b, c, d], [a, b, c, d, e], [a, d, e, f, g, h]])
    _save(combos, [[a, b, i]], arm="reference")
    hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (ev, combos)]
    report = build_public_combo_performance(combos, ev, day=NOW.date(), as_of=AS_OF)
    assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in (ev, combos)] == hashes
    assert report["summary"] == dict(slips=4, all_correct_slips=1, exactly_one_loss_slips=1,
        multiple_losses_slips=1, incomplete_or_void_slips=1, leg_occurrences=18,
        wins=11, losses=5, voids=1, unresolved=1, distinct_games=8, shared_games=5)
    assert [s["status"] for s in report["slips"]] == [
        "ALL_CORRECT", "EXACTLY_ONE_LOSS", "MULTIPLE_LOSSES", "INCOMPLETE_OR_VOID"]
    assert [leg["outcome"] for leg in report["slips"][3]["legs"]] == [
        "WIN", "LOSS", "LOSS", "VOID", "UNRESOLVED", "WIN"]
    shared = {item["event_key"]: item["sizes"] for item in report["shared_games"]}
    assert shared == {"football:1": [3, 4, 5, 6], "football:2": [3, 4, 5], "football:3": [3, 4, 5],
                      "football:4": [4, 5, 6], "football:5": [5, 6]}


def test_missing_binding_is_not_one_loss(tmp_path, monkeypatch):
    ev, combos = tmp_path / "forecast.db", tmp_path / "combos.db"
    a, b, c = _fixtures(ev, monkeypatch, ["WIN", "LOSS", "WIN"])
    c["evidence_selection"] = "Other Selection"
    _save(combos, [[a, b, c]])
    got = build_public_combo_performance(combos, ev, day=NOW.date(), as_of=AS_OF)
    assert got["summary"]["exactly_one_loss_slips"] == 0
    assert got["slips"][0]["legs"][2]["outcome"] == "UNRESOLVED"
    with pytest.raises(ValueError, match="completed"):
        build_public_combo_performance(combos, ev, day=NOW.date(), as_of=NOW+timedelta(hours=1))


def test_rescheduled_and_void_never_turn_two_wins_into_full_slip(tmp_path, monkeypatch):
    ev, combos = tmp_path / "forecast.db", tmp_path / "combos.db"
    a, b, c = _fixtures(ev, monkeypatch, ["WIN", "WIN", None])
    kickoff = NOW + timedelta(days=1)
    result(ev, monkeypatch, candidate(fixture=3), "WIN", actual_start=kickoff,
           observed=kickoff + timedelta(hours=2))
    _save(combos, [[a, b, c]])
    opened = build_public_combo_performance(combos, ev, day=NOW.date(), as_of=AS_OF)
    assert opened["summary"]["unresolved"] == 1
    settled = build_public_combo_performance(combos, ev, day=NOW.date(), as_of=AS_OF+timedelta(days=1))
    assert settled["summary"]["all_correct_slips"] == settled["summary"]["exactly_one_loss_slips"] == 0
    assert settled["slips"][0]["legs"][2]["reason"] == "rescheduled_over_12_hours"
    assert settled["summary"]["voids"] == 1


def test_conflicting_terminal_records_stay_unresolved(tmp_path, monkeypatch):
    ev, combos = tmp_path / "forecast.db", tmp_path / "combos.db"
    a, b, c = _fixtures(ev, monkeypatch, ["WIN", "WIN", "LOSS"])
    from selection_performance import _hash, _json
    with sqlite3.connect(ev) as db:
        copied = json.loads(db.execute(
            "SELECT payload_json FROM forecast_results WHERE event_key=?", (c["event_key"],)).fetchone()[0])
        copied.update(outcome="WIN", observed_at=(NOW+timedelta(hours=5)).isoformat())
        db.execute("INSERT INTO forecast_results VALUES(?,?,?,?,?,?,?)", (
            _hash(copied), copied["event_key"], copied["market_key"], copied["selection"],
            copied["outcome"], copied["observed_at"], _json(copied)))
    _save(combos, [[a, b, c]])
    got = build_public_combo_performance(combos, ev, day=NOW.date(), as_of=AS_OF)
    assert got["summary"]["exactly_one_loss_slips"] == 0
    assert got["slips"][0]["legs"][2]["reason"] == "conflicting_result_evidence"


def test_missing_receipts_is_distinct_and_does_not_create_a_database(tmp_path):
    path = tmp_path / "missing"
    report = build_public_combo_performance(path, path, day=NOW.date(), as_of=AS_OF)
    assert not report["receipt_database_present"]
    assert report["slips"] == []
    assert not path.exists()


def test_matchday_can_request_public_combos_separately(tmp_path, capsys):
    from scripts.selection_performance_report import main

    path = str(tmp_path / "missing")
    options = ["--db", path, "--history-db", path, "--as-of", AS_OF.isoformat()]
    assert main(options + ["--matchday", NOW.date().isoformat(), "--public-combos-db", path]) == 0
    report = json.loads(capsys.readouterr().out)
    assert not report["public_combos"]["receipt_database_present"] and "matchday" in report
    with pytest.raises(SystemExit) as error:
        main(options + ["--from-day", NOW.date().isoformat(), "--through-day", NOW.date().isoformat(),
                        "--public-combos-db", path])
    assert error.value.code == 2
