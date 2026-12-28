"""Special set markets consume native forecasts, never odds or UI-time lookups."""
from copy import deepcopy
import csv
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product
import json
from math import exp, log
import os
from types import SimpleNamespace

import pytest

from volleyball_daily import VolleyballCard
from volleyball_model import Forecast, Game, calibrate_sets, scorelines, set_markets

NOW = datetime(2029, 2, 2, 6, tzinfo=UTC)


def _card(p=.60, *, calibrated=False):
    game = Game(712, 66, 2028, NOW + timedelta(hours=2), 17, 28, "Berlin", "Hannover", week="12")
    fit = Forecast(p, .55, log(p / .55 * .45 / (1 - p)), 21, 19, 3, 2,
                   NOW.date() - timedelta(days=3), scorelines(p), set_markets(p))
    if calibrated:
        fit = calibrate_sets(fit)
    return VolleyballCard(game, fit, fit.markets, NOW)


@pytest.mark.parametrize("p", [.02, .31, .5, .60, .75, .96])
def test_both_streaks_match_enumerated_stopped_sequences(p):
    from special_sets import volleyball
    card = _card(p)
    result = volleyball([{"volleyball_card": card}])
    assert set(result) == {"SET_STREAK2_HOME", "SET_STREAK2_AWAY", "WIN_DROP_SET_HOME", "WIN_DROP_SET_AWAY"}
    for side, own in (("HOME", True), ("AWAY", False)):
        run = drop = 0.
        for n in range(3, 6):
            for seq in product([True, False], repeat=n):
                if seq.count(seq[-1]) != 3:
                    continue
                w = p**sum(seq) * (1-p)**(n-sum(seq))
                if any(a == b == own for a, b in zip(seq, seq[1:])):
                    run += w
                if seq[-1] == own and n > 3:
                    drop += w
        assert result[f"SET_STREAK2_{side}"] == pytest.approx(run)
        assert result[f"WIN_DROP_SET_{side}"] == pytest.approx(drop)


def test_uses_actual_v2_score_distribution_even_when_prices_hide_some_markets():
    from special_sets import volleyball
    card = _card(calibrated=True)
    scores = card.forecast.scorelines
    prob = volleyball([{"volleyball_card": card}])
    assert prob["SET_STREAK2_HOME"] == pytest.approx(
        scores[3, 0] + scores[3, 1] + 5/6*scores[3, 2] + .5*scores[2, 3])
    assert prob["WIN_DROP_SET_AWAY"] == pytest.approx(scores[1, 3] + scores[2, 3])
    assert prob == volleyball([{"volleyball_card": replace(card, markets=card.markets[:1])}])
    assert prob != volleyball([{"volleyball_card": _card()}])


@pytest.mark.parametrize("p", [.31, .50, .73])
def test_hybrid_streaks_by_complement_and_win_with_set_lost(p):
    from special_sets import volleyball
    from volleyball_quality import HYBRID_PARAMS, rebuild_hybrid

    card = _card(p)
    fit = rebuild_hybrid(card.forecast, .67)
    result = volleyball([{"volleyball_card": replace(card, forecast=fit, markets=fit.markets[:1])}])
    prior = _card(.67, calibrated=True).forecast.scorelines
    for side, home in (("HOME", True), ("AWAY", False)):
        def orient(scores):
            return scores if home else {(a, h): v for (h, a), v in scores.items()}

        old, scores = orient(prior), orient(fit.scorelines)
        fifth = old[3, 2] / (old[3, 2] + old[2, 3])
        # From tied sets, WL and LW return to a tie. Conditional on a one-set
        # lead, multiply the leader's baseline odds by the state factor.
        q = p if home else 1 - p
        factor = exp(HYBRID_PARAMS.normal[5])
        wl = q * (1 - q) / (1 - q + q * factor)
        lw = (1 - q) * q / (q + (1 - q) * factor)
        # No WW: 0:3, 1:3, WLWL followed by either outcome, WLLWL or LWLWL.
        no_pair = scores[0, 3] + scores[1, 3] + wl**2 + (wl * lw + lw**2) * (1 - fifth)
        assert result[f"SET_STREAK2_{side}"] == pytest.approx(1 - no_pair)
        assert result[f"WIN_DROP_SET_{side}"] == pytest.approx(scores[3, 1] + scores[3, 2])


def test_hybrid_rejects_mixed_or_missing_evidence_without_legacy_fallback():
    from special_sets import volleyball
    from volleyball_quality import rebuild_hybrid

    card = _card()
    fit = rebuild_hybrid(card.forecast, .67)
    for bad in (replace(fit, prior_home_set_probability=float("nan")),
                replace(fit, prior_home_set_probability=.45),
                replace(fit, markets=card.forecast.markets),
                replace(fit, scorelines=card.forecast.scorelines),
                replace(fit, scorelines=card.forecast.scorelines, markets=card.forecast.markets)):
        assert volleyball([{"volleyball_card": replace(card, forecast=bad)}]) == {}


def test_volleyball_rejects_broken_or_mixed_evidence():
    from special_sets import volleyball
    card = _card()
    mixed = replace(card, forecast=replace(card.forecast, scorelines=scorelines(.61)))
    row = {"volleyball_card": card}
    for rows in ([], [{}], [row, row], [{"volleyball_card": mixed}], [{"volleyball_card": None}]):
        assert volleyball(rows) == {}
    assert volleyball([{"volleyball_card": replace(card, observed_at=card.game.kickoff)}]) == {}


def _tennis_prediction():
    from tennis.workload import observed_workload_context
    names = ("Andy Hero", "Bob Grinder")
    context = observed_workload_context(*names, (), as_of=NOW)
    context["model_inputs"] = dict(surface="Hard", surface_in_model=True, model_tour_scope="ATP")
    return SimpleNamespace(player_a=names[0], player_b=names[1], surface="Hard", best_of=3,
                           modeled_at=NOW, context_evidence=context)


def _feed(tmp_path, monkeypatch, *, change=None, late=False):
    from tennis import double_faults
    monkeypatch.setattr(double_faults, "TENNIS_TRAINING_DATA_DIR", tmp_path)
    tables = {
        "atp_tournaments.csv": [
            dict(id=str(i), year="2028", surface=s, start_dtm="20280601", finish_dtm="20280607")
            for i, s in enumerate(("Hard", "Clay"))],
        "atp_matches_2028.csv": [],
    }
    # 8 Hard matches for A with 6 hits, 8 Clay for B with 2. Four additional
    # Hard misses and four Clay hits leave both base rates at 1/2.
    matches = tables["atp_matches_2028.csv"]
    for i in range(24):
        name = "Andy Hero" if i < 8 else "Bob Grinder" if i < 16 else "Casey Smith"
        hit = i < 6 or 8 <= i < 10 or i >= 20
        matches.append(dict(id=str(i), tournament_id=str(int(8 <= i < 16 or i >= 20)), match_ret="",
                            winner_name=name, winner_code=name[0], loser_name="David Other", loser_code="D",
                            winner_sets_won=2, loser_sets_won=0, winner_games_won=12, loser_games_won=5,
                            match_score="62 63", win_double_faults=2, los_double_faults=3 if hit else 1))
    if change:
        change(tables)
    stamp = NOW.timestamp() + (10 if late else -10)
    for name, rows in tables.items():
        path = tmp_path / name
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        os.utime(path, (stamp, stamp))


def _model_row(pred, monkeypatch):
    import ev_signal_sources as sources
    from wettfinder_automation import _signal_record
    stored = dict(id=18, player_a=pred.player_a, player_b=pred.player_b, p_cal=.7,
                  created_utc=NOW.timestamp(), scheduled_start_utc=(NOW+timedelta(hours=1)).isoformat(),
                  tour="ATP", tournament="Alpha", match_date=NOW.date().isoformat(),
                  fixture_source="ESPN", provider_event_id="4153",
                  gates_json=json.dumps({"Belag": {"passed": True}}),
                  context_json=json.dumps(pred.context_evidence))
    monkeypatch.setattr(sources, "_latest_tennis_rows", lambda *a: [stored])
    monkeypatch.setattr(sources, "load_tennis_winner_context", lambda row: None)
    signals = sources.tennis_model_signals(now=NOW)
    assert len(signals) == 1
    return json.loads(json.dumps(_signal_record(signals[0])))


def test_tennis_uses_frozen_profile_from_regular_producer_and_real_candidate(tmp_path, monkeypatch):
    from tennis.customer_facts import attach_customer_statistics
    from special_sets import tennis
    _feed(tmp_path, monkeypatch, change=lambda t: t["atp_matches_2028.csv"][7].update(los_double_faults=2))
    pred = _tennis_prediction()
    attach_customer_statistics(pred, (), tour="ATP")
    row = _model_row(pred, monkeypatch)
    # Hard base 7/12, A observed 7/8, B observed 2/8 vs Clay base 6/12.
    expected_odds = (7 + 20*7/12)/(1 + 20*5/12) * (2+10)/(6+10)
    expected = {"BOTH_DOUBLE_FAULTS_2": pytest.approx(expected_odds/(1+expected_odds))}
    assert tennis([row]) == expected
    assert tennis([dict(row, source="automated_wettfinder_forecast", minimum_odds=999)]) == expected
    from ev_signal_sources import automated_wettfinder_forecasts
    doc = dict(target_search_date=NOW.date().isoformat(), model_candidates=[row])
    loaded = automated_wettfinder_forecasts(path=tmp_path/"wettfinder_latest.json",
                                            now=NOW, _loaded=(doc, NOW, []))
    assert len(loaded) == 1 and tennis([vars(loaded[0])]) == expected
    from special_markets import build_games
    monkeypatch.setattr("tennis.double_faults._profiles", lambda *a: pytest.fail("no cache on display"))
    tennis_game, volley_game = build_games(loaded, now=NOW, volleyball=(_card(calibrated=True),))
    assert {p.key: p.probability for p in tennis_game.picks} == expected
    assert volley_game.sport == "Volleyball" and len(volley_game.picks) == 4
    assert tennis([row, row]) == {}
    for bad in (dict(competitor_b="Wrong Name"), dict(source="football_challenge"), dict(competition="WTA Z"),
                dict(scheduled_start=row["modeled_at"]), dict(input_cutoff_at=None), dict(context_evidence={})):
        assert tennis([dict(row, **bad)]) == {}
    for field, invalid in (("schema", "v0"), ("best_of", 5), ("surface", "Clay"), ("year", 2027)):
        bad = deepcopy(row)
        bad["context_evidence"]["double_faults_v1"][field] = invalid
        assert tennis([bad]) == {}


@pytest.mark.parametrize("case", [
    "retired", "unknown", "duplicate", "ambiguous", "bad_score", "late", "no_finish", "format", "tour",
    "same_initial",
])
def test_tennis_no_imputation_or_unsupported_matches(tmp_path, monkeypatch, case):
    from tennis.customer_facts import attach_customer_statistics
    def change(tables):
        rows = tables["atp_matches_2028.csv"]
        if case == "no_finish":
            tables["atp_tournaments.csv"][0]["finish_dtm"] = ""
        if case == "same_initial":
            for row in rows[:8]:
                row["winner_name"] = "Adam Hero"
        if case in ("retired", "unknown", "duplicate", "ambiguous", "bad_score"):
            rows[0].update({"retired": {"match_ret": "RET"}, "unknown": {"win_double_faults": ""},
                            "duplicate": {"id": "1"}, "ambiguous": {"winner_code": "ZZ"},
                            "bad_score": {"match_score": "62 76"}}[case])
    _feed(tmp_path, monkeypatch, change=change, late=case == "late")
    pred = _tennis_prediction()
    if case == "format":
        pred.best_of = 5
    attach_customer_statistics(pred, (), tour="WTA" if case == "tour" else "ATP")
    assert "double_faults_v1" not in pred.context_evidence


@pytest.mark.parametrize("score,games,sets", [
    ("75 76(2)", (14, 11), 0), ("57 75 64", (18, 16), 1),
])
def test_full_tennis_set_scores_with_or_without_tiebreak(score, games, sets):
    from tennis.double_faults import _joint_hit
    assert _joint_hit(dict(match_ret="", winner_sets_won="2", loser_sets_won=str(sets),
                           winner_games_won=str(games[0]), loser_games_won=str(games[1]), match_score=score,
                           win_double_faults="3", los_double_faults="2")) == 1
