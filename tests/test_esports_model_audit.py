from datetime import UTC, datetime, timedelta
import sqlite3

import pytest

from esports_model_audit import audit
from esports_elo import ELO_K_FACTOR, expected_score, subgraph_ratings
from esports_recency import RECENCY_VERSION, recency_probability
from esports_shadow import _FORM_SCHEMA, _SCHEMA
from multi_sport_recommendations import esports_match_winner_candidate


_REPORT_TIME = datetime(2026, 12, 1, 9, tzinfo=UTC)


def _pick(db, match_id, start, p, hit, *, title="CS2", length=3, settlement=None, **overrides):
    start = datetime.fromisoformat(start)
    row = {
        "match_id": match_id, "game": title, "series_type": length, "team1": "A", "team2": "B",
        "team1_id": 11, "team2_id": 12, "selection": "A", "selected_team_id": 11,
        "status": "upcoming", "score1": 0, "score2": 0, "elo1": 1550, "elo2": 1450,
        "model_probability": p, "risk_adjusted_probability": 40, "minimum_odds": 2.6,
        "scheduled_at": start.isoformat(), "logged_at": (start - timedelta(hours=8)).isoformat(),
        "settled": 1, "termination": "normal", "hit": hit, "winner_team_id": 11 if hit else 12,
        "settled_at": settlement or (start + timedelta(hours=2)).isoformat(),
        "model_version": "subgraph-elo-v3",
    }
    row.update(overrides)
    db.execute(f"INSERT INTO esports_shadow_predictions ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
               tuple(row.values()))


def test_audit_fixes_fit_before_holdout_and_counts_voids_or_missing_separately(tmp_path):
    file = tmp_path / "ledger.db"
    with sqlite3.connect(file) as db:
        db.executescript(_SCHEMA)
        _pick(db, 1, "2026-09-01T00:01:00+02:00", 90, 1)
        _pick(db, 2, "2026-10-31T20:00:00+01:00", 70, 0)
        _pick(db, 3, "2026-10-31T23:55:00+01:00", 99, 0)
        _pick(db, 4, "2026-10-31T23:05:00+00:00", 70, 1)
        _pick(db, 5, "2026-11-28T12:30:00+01:00", 69, 0, title="LOL", length=5)
        _pick(db, 6, "2026-11-28T12:30:00+01:00", 82, None, termination="cancelled")
        _pick(db, 7, "2026-11-28T12:30:00+01:00", 99, None, settled=0)
        _pick(db, 8, "2026-11-28T12:30:00+01:00", 67, 0, winner_team_id=11)
        _pick(db, 9, "2026-11-28T12:30:00+01:00", 71, 1, status="live")
        _pick(db, 10, "2026-11-28T12:30:00+01:00", 71, 1, model_version="legacy")

    saved = file.read_bytes()
    report = audit(file, as_of=_REPORT_TIME)
    assert report["fit"] == pytest.approx({"n": 2, "earlier_hit_rate": 0.5, "shrink_alpha": 0.5})
    assert report["exclusions_and_counts"] == {
        "train": {"scored": 2, "not_yet_settled_at_cutoff": 1},
        "holdout": {"scored": 2, "void": 1, "open": 1, "invalid_result": 1},
        "unassignable": {},
    }
    assert report["holdout"]["n"] == 2
    assert report["holdout"]["hits"] == 1
    assert report["holdout"]["hit_rate_wilson95"][0] < 0.5 < report["holdout"]["hit_rate_wilson95"][1]
    models = report["holdout"]["models"]
    assert models["raw_elo"]["brier"] == pytest.approx(0.28305)
    assert models["chance_50"]["brier"] == pytest.approx(0.25)
    assert models["earlier_fit_shrink_to_50"]["brier"] == pytest.approx(0.2570125)
    assert report["holdout_by_title"]["LoL"]["n"] == report["holdout_by_format"]["BO5"]["n"] == 1
    assert report["holdout_raw_70_plus"]["n"] == report["holdout_raw_70_plus_by_title"]["CS2"]["n"] == 1
    assert report["prospective_pairs_in_holdout"] == {"status": "not_recorded", "variants": {}}
    assert file.read_bytes() == saved


def test_empty_training_does_not_invent_a_fitted_strategy(tmp_path):
    file = tmp_path / "ledger.db"
    with sqlite3.connect(file) as db:
        db.executescript(_SCHEMA)
        _pick(db, 1, "2026-11-05T00:05:00+01:00", 78, 1)
    result = audit(file, as_of=_REPORT_TIME)
    assert result["fit"] == {"n": 0, "earlier_hit_rate": None, "shrink_alpha": None}
    assert set(result["holdout"]["models"]) == {"raw_elo", "chance_50"}


def test_first_team_benchmark_is_scored_on_same_held_out_games(tmp_path):
    file = tmp_path / "ledger.db"
    with sqlite3.connect(file) as db:
        db.executescript(_SCHEMA)
        _pick(db, 1, "2026-09-01T18:00:00+02:00", 80, 1)
        _pick(db, 2, "2026-11-05T00:05:00+01:00", 78, 1)
        _pick(db, 3, "2026-11-06T00:05:00+01:00", 63, 0,
              selected_team_id=12, winner_team_id=11, selection="B", title="LoL")
    r = audit(file, as_of=_REPORT_TIME)
    assert r["holdout"]["first_team_wins"] == 2
    assert r["holdout"]["hits"] == 1
    assert r["holdout_by_position"]["team2"]["hits"] == 0
    assert r["holdout_by_title"]["LoL"]["first_team_wins"] == 1
    assert r["holdout_by_position"]["team1"]["n"] == 1


def test_pairs_match_the_exact_published_clock_and_only_score_normal_settlements(tmp_path):
    from esports_pair_capture import CALIBRATION_VERSION
    file = tmp_path / "ledger.db"
    with sqlite3.connect(file) as db:
        db.executescript(_SCHEMA)
        db.executescript(_FORM_SCHEMA)
        db.execute("CREATE TABLE esports_shadow_pairs (match_id INTEGER, logged_at TEXT, source_input_hash TEXT, "
                   "variant TEXT, probability REAL, PRIMARY KEY(match_id, variant))")
        starts = "2026-11-05T12:05:00+01:00"
        observed = "2026-11-05T04:05:00+01:00"
        _pick(db, 1, starts, 74, 0)
        _pick(db, 2, starts, 74, 0)
        _pick(db, 3, starts, 60, None, termination="cancelled")
        _pick(db, 4, starts, 74, 1)
        db.executemany("INSERT INTO esports_shadow_form VALUES (?,?,?,?,?)", [
            (i, observed, "a"*64, 4, 2) for i in (1, 2, 3, 4)
        ])
        db.executemany("INSERT INTO esports_shadow_pairs VALUES (?,?,?,?,?)", [
            (1, observed, "a"*64, RECENCY_VERSION, 0.40),
            (2, "2026-11-05T04:04:00+01:00", "a"*64, RECENCY_VERSION, 0.40),
            (3, observed, "a"*64, RECENCY_VERSION, 0.40),
            (4, observed, "b"*64, RECENCY_VERSION, 0.99),
            (1, observed, "a"*64, CALIBRATION_VERSION, .33),
        ])
    pair_report = audit(file, as_of=_REPORT_TIME)["prospective_pairs_in_holdout"]
    assert pair_report["status"] == "scored"
    assert pair_report["invalid_holdout_rows"] == 3
    assert CALIBRATION_VERSION not in pair_report["variants"]
    result = pair_report["variants"][RECENCY_VERSION]
    stats = result["same_matches"]
    assert stats["n"] == result["by_title"]["CS2"]["n"] == result["by_format"]["BO3"]["n"] == 1
    assert stats["brier_raw"] == pytest.approx(0.74**2)
    assert stats["brier_comparison"] == pytest.approx(0.40**2)
    assert stats["comparison_picks_other_side"] == 1
    assert result["by_position"]["team1"] == result["by_title_position"]["CS2 team1"] == stats
    assert stats["first_team_wins"] == 0
    assert stats["raw_mean"] == .74
    assert stats["comparison_mean"] == .40


def test_legacy_optional_pairs_table_without_contract_is_not_scored(tmp_path):
    file = tmp_path / "ledger.db"
    with sqlite3.connect(file) as db:
        db.executescript(_SCHEMA)
        db.execute("CREATE TABLE esports_shadow_pairs (match_id INTEGER, probability REAL)")
    assert audit(file, as_of=_REPORT_TIME)["prospective_pairs_in_holdout"] == {
        "status": "invalid_schema", "variants": {},
    }


def _recency_case():
    def history(offset, timeline, won):
        result = []
        for i, (age, hit) in enumerate(zip(timeline, won)):
            start = _REPORT_TIME - timedelta(days=age, hours=2)
            result.append({"match_id": offset + i, "begin_at": start.isoformat(),
                           "end_at": (start + timedelta(hours=1)).isoformat(),
                           "opponent_id": offset + 100 + i, "won": hit, "number_of_games": 3})
        return result

    match = {
        "team1": "A", "team2": "B", "team1_id": 11, "team2_id": 12, "team1_score": 0, "team2_score": 0,
        "status": "upcoming", "series_type": 3, "begin_at": (_REPORT_TIME + timedelta(hours=1)).isoformat(),
        "team1_stats": {}, "team2_stats": {},
        "team1_history": history(100, list(range(330, 345)) + list(range(1, 6)), [True]*15 + [False]*5),
        "team2_history": history(500, list(range(360, 380)), [True, False]*10),
    }
    return match


def test_recency_candidate_keeps_original_side_even_when_new_favorite_differs():
    match = _recency_case()
    current = esports_match_winner_candidate(match, now=_REPORT_TIME, capture_original=True)
    assert current["candidate"].selection == "A"
    assert current["candidate"].model_probability > 50
    assert 0 < recency_probability(current["original"]) < 0.50
    # Audit data never alters the public/shared base calculation.
    assert current["candidate"] == esports_match_winner_candidate(match, now=_REPORT_TIME)
    with pytest.raises(TypeError, match="same-call"):
        recency_probability(current["original"].to_dict())


def test_at_sixty_days_recency_is_exactly_the_unweighted_elo_with_half_k():
    match = _recency_case()
    end = _REPORT_TIME - timedelta(days=60)
    for row in match["team1_history"] + match["team2_history"]:
        row["end_at"] = end.isoformat()
        row["begin_at"] = (end - timedelta(hours=1)).isoformat()
    current = esports_match_winner_candidate(match, now=_REPORT_TIME, capture_original=True)
    a, b, _ = subgraph_ratings(match["team1_history"], match["team2_history"],
                               match["team1_id"], match["team2_id"], k_factor=ELO_K_FACTOR / 2)
    p_a = expected_score(a, b)
    assert recency_probability(current["original"]) == pytest.approx(
        p_a if current["candidate"].selection == "A" else 1 - p_a,
    )
