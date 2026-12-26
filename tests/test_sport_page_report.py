from datetime import datetime, timezone

import pytest


NOW = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
START = "2026-12-21T01:00:00+00:00"


def test_no_receipts_never_mean_a_loss_or_backfill(tmp_path):
    from sport_page_report import report
    r = report(tmp_path, "2026-12-20", "2026-12-20", NOW)
    assert set(r["offered"]) == {"football", "basketball", "ice_hockey", "tennis", "esports",
                                  "cricket", "handball", "volleyball"}
    assert not any(row["games"] for row in r["offered"].values())
    assert r["rendered"]["football"]["games"] == 0
    assert r["rendered"]["volleyball"] is None
    assert not list(tmp_path.iterdir())


def test_quality_uses_first_cards_not_just_hits_and_keeps_volley_lines_separate():
    import math
    from sport_page_report import probability_quality

    cards = [dict(sport='football', market_key='RESULT_HOME', probability=p, status=s)
             for p, s in [(.80, 'LOSS'), (.79, 'WIN'), (.98, 'UNRESOLVED')]]
    cards.append(dict(sport='basketball', market_key='H2H', probability=.95, status='WIN'))
    volleyball = [dict(market=['handicap', side, line], probability=p, result=result)
                  for side, line, p, result in [('home', 1.5, .9, 'win'), ('away', -1.5, .6, 'loss'),
                                                ('away', 1.5, .7, 'open')]]
    quality = probability_quality(cards, volleyball)
    high = quality['football_80_plus']
    assert high['settled'] == 1 and high['hits'] == 0 and high['gap_pp'] == pytest.approx(80)
    assert high['brier'] == pytest.approx(.64) and high['log_loss'] == pytest.approx(-math.log(.2))
    assert quality['football']['settled'] == 2
    assert quality['football_by_market']['RESULT_HOME'] == quality['football']
    assert len(quality['volleyball_by_market']) == 2
    assert quality['volleyball_by_market']['handicap:1.5']['settled'] == 1
    assert quality['volleyball_by_market']['handicap:-1.5']['hits'] == 0
    assert probability_quality([], [])['football']['log_loss'] is None


def _tip():
    return dict(provider_event_id="123", competitor_a="AAA", competitor_b="BBB", competitor_a_id="11",
                competitor_b_id="12", starts_at=START, selection="BBB", probability=.60,
                modeled_at="2026-12-20T16:00:00+00:00", fixture_source="NHL")


def _snapshot(t):
    return dict(team_sport_forecast=dict(home="AAA", away="BBB", p_away=.6, modeled_at=t["modeled_at"],
        factors=["Erwartete Tore in regulärer Spielzeit: 2.00/4.00.",
                 "Gemeinsamer Stärkenvergleich Heim–Gast (Log-Torverhältnis): Angriff -0.200000; "
                 "Defensive -0.500000; Spielort 0.006853."]))


def test_strength_must_belong_to_the_same_freeze_and_chosen_side():
    from sport_page_report import _both
    t = _tip()
    s = _snapshot(t)
    assert _both(t, s) is True
    assert _both(t, {}) is None
    assert _both(dict(t, probability=.62), s) is None
    assert _both(dict(t, modeled_at=START), s) is None
    s["team_sport_forecast"]["p_home"] = .4
    assert _both(dict(t, probability=.4, selection="AAA"), s) is False


@pytest.mark.parametrize("mode", ["OT", "SO", "REG"])
def test_only_native_exact_winner_can_identify_overtime(mode):
    from sport_page_report import _period
    t = _tip()
    final = dict(event_id="123", provider="NHL", provider_event_id="123", status="completed",
                 home_team="AAA", away_team="BBB", home_team_id="11", away_team_id="12",
                 result_scope="including_overtime_shootout", winner_side="away", home_score=3, away_score=4,
                 last_period_type=mode, start_time=START)
    assert _period(t, final, "WIN") == mode
    assert _period(t, final, "LOSS") is None
    for bad in (dict(event_id="9"), dict(home_team_id="121"), dict(status="retracted"),
                dict(home_score=5), dict(last_period_type=""), dict(start_time="2026-12-21T01:10:00Z")):
        assert _period(t, dict(final, **bad), "WIN") is None


def test_all_nhl_and_both_rules_have_separate_denominators():
    from sport_page_report import nhl_summary
    r = nhl_summary([("WIN", .59999, True, "REG"), ("LOSS", .60, False, "REG"),
                     ("WIN", .61, True, "OT"), ("UNRESOLVED", .65, True, None), ("WIN", .7, None, "SO")])
    assert r["all"]["wins"] == 3 and r["all"]["decided"] == 4
    assert r["A"]["decided"] == 3 and r["A"]["won_by_period"]["SO"] == 1
    assert r["B"]["decided"] == 1 and r["B"]["open"] == 1 and r["B"]["won_by_period"]["OT"] == 1
    assert r["unknown_strength"] == 1 and r["excluded_by_strength"]["losses"] == 1


def test_a_replay_must_match_original_probability_and_exclude_late_inputs():
    import sqlite3
    from sport_page_report import _prior, _verified_components
    import json
    db = sqlite3.connect(":memory:")
    db.execute("create table history_result_revisions(provider,event_id,observed_at,payload)")
    for n, when in enumerate(["2026-12-18T00:00:00+00:00", "2026-12-21T04:00:00+00:00"]):
        db.execute("insert into history_result_revisions values ('NHL','9',?,?)", (when, json.dumps(
            dict(status="completed", start_time="2026-12-17T01:00:00+00:00", event_id="9", revision=n))))
    assert [r["revision"] for r in _prior(db, datetime.fromisoformat(_tip()["modeled_at"]))] == [0]
    assert _verified_components(_tip(), .40, -.1, -.2) is True
    assert _verified_components(_tip(), .41, -.1, -.2) is None
    assert _verified_components(_tip(), .40, .1, -.2) is False
    import numpy as np
    assert _verified_components(_tip(), .40, np.float64(-.1), np.float64(-.2)) is True
