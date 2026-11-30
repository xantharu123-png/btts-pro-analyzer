from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

import consumer_tip_history as history
import football_form_comparison as form
import forecast_evidence as evidence
from football_double_chance_audit import build_report


NOW = datetime(2030, 1, 1, 10, tzinfo=timezone.utc)
START = NOW + timedelta(hours=4)
FINAL = START + timedelta(hours=2)
AS_OF = NOW + timedelta(days=1)


def _market(fixture, suffix, p=.75):
    key = f"DC_{suffix}"
    return dict(sport="football", event_identity=f"football:{fixture}", fixture_id=fixture,
                home_id=101, away_id=102, candidate_id=f"{fixture}:{key}",
                market_key=key, selection=suffix, probability=p,
                scheduled_start=START.isoformat(), modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
                input_cutoff_at=(NOW-timedelta(minutes=8)).isoformat(), model_version="m", policy_version="p")


def _pair(fixture, *, league=8, home=101, away=102, version="m", recorded=NOW):
    return dict(fixture_id=fixture, league_id=league, home_id=home, away_id=away,
                kickoff=START.isoformat(), captured_at=recorded.isoformat(),
                model_version=version, model_scope="same_competition",
                with_form=(.5, .2, .3), without_form=(.4, .3, .3))


def _populate(tmp_path, monkeypatch, tips, results):
    c, f, d = (tmp_path / name for name in ("tips.db", "forecasts.db", "pairs.db"))
    monkeypatch.setattr(history, "_now", lambda: NOW)
    monkeypatch.setattr(evidence, "_now", lambda: NOW)
    assert evidence.record_forecast_run(dict(generated_at=NOW, model_candidates=tips,
        selection_policy_version="p"), f, "m")["rejected"] == []
    assert history.record_tip_publication(c, surface="wettfinder_default_inventory",
        rows=tips, as_of=NOW)["status"] == "recorded"
    monkeypatch.setattr(evidence, "_now", lambda: AS_OF)
    for row, outcome in zip(tips, results):
        if outcome is None:
            continue
        evidence.append_result(row["event_identity"], row["market_key"], row["selection"], outcome,
            observed_at=FINAL, provenance=dict(provider="api-football", provider_event_id=str(row["fixture_id"]),
                source_record_id=f"fixture:{row['fixture_id']}", payload_sha256="a"*64,
                settlement_rule="football-fulltime-v1"), db_path=f)
    return c, f, d


def _report(paths):
    return build_report(*paths, from_day="2030-01-01", through_day="2030-01-01", as_of=AS_OF)


def test_excluded_outcome_from_exact_public_receipt_not_from_form_arm(tmp_path, monkeypatch):
    tips = [_market(1, "1X", .82), _market(2, "X2", .76), _market(3, "12", .72), _market(4, "12")]
    paths = _populate(tmp_path, monkeypatch, tips, ["LOSS", "LOSS", "LOSS", "WIN"])
    form.append_pairs(paths[2], [_pair(i) for i in (1, 2, 3, 4)], recorded_at=NOW)
    before = [path.read_bytes() for path in paths]

    report = _report(paths)
    assert [path.read_bytes() for path in paths] == before
    assert report["coverage"] == {"archived": 4, "settled": 4, "settled_league_bound": 4,
                                  "open": 0, "void": 0, "unmatched": 0}
    assert report["league_gaps"] == {}
    groups = {r["market"]: r for r in report["by_league_market"]}
    assert {m: r["excluded_outcome"] for m, r in groups.items()} == {"1X": "away", "X2": "home", "12": "draw"}
    assert {m: r["observed_excluded"] for m, r in groups.items()} == {"1X": 1, "X2": 1, "12": 1}
    assert groups["12"]["expected_excluded"] == pytest.approx(.28+.25)
    assert groups["12"]["expected_excluded_rate"] == pytest.approx((.28+.25)/2)
    assert groups["12"]["observed_excluded_wilson95"] == pytest.approx((.094531206, .905468794))


def test_unverified_league_mismatch_is_not_a_model_miss(tmp_path, monkeypatch):
    tips = [_market(1, "1X"), _market(2, "X2"), _market(3, "12"), _market(4, "12")]
    paths = _populate(tmp_path, monkeypatch, tips, ["LOSS", "WIN", None, "VOID"])
    form.append_pairs(paths[2], [_pair(1, away=999), _pair(2, league=8), _pair(3), _pair(4)], recorded_at=NOW)
    # Simulate legacy/external conflicting league metadata: the current writer rejects this.
    with sqlite3.connect(paths[2]) as connection:
        connection.execute("INSERT INTO form_pairs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)",
                           form._pair(_pair(2, league=9, version="other"), form._clock(NOW)))
    report = _report(paths)

    assert report["coverage"] == {"archived": 4, "settled": 2, "settled_league_bound": 0,
                                  "open": 1, "void": 1, "unmatched": 0}
    assert report["league_gaps"] == {"no_exact_league_binding": 1, "conflicting_league_bindings": 1}
    assert report["by_league_market"] == []
    assert [(r["market"], r["wins"], r["losses"]) for r in report["by_market"]] == [
        ("1X", 0, 1), ("X2", 1, 0)]


def test_later_form_receipt_cannot_guess_the_league_at_publication(tmp_path, monkeypatch):
    paths = _populate(tmp_path, monkeypatch, [_market(1, "1X")], ["LOSS"])
    late = NOW+timedelta(minutes=10)
    form.append_pairs(paths[2], [_pair(1, recorded=late)], recorded_at=late)
    report = _report(paths)
    assert report["league_gaps"] == {"no_exact_league_binding": 1}
    assert report["coverage"]["settled_league_bound"] == 0
