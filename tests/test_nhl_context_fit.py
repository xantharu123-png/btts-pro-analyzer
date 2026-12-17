"""NHL context v4: strict as-of form, matched factor sets and immutable pairs."""
from datetime import timedelta

import pytest

from test_sports_prematch import NOW, event, history


def test_form_accounts_for_prior_opponent_no_lookahead_or_missing_offsets():
    from nhl_context_fit import recent
    past = [(NOW - timedelta(days=i), NOW - timedelta(days=i, hours=-3), .2)
            for i in range(6, 0, -1)]
    past[0] = (*past[0][:2], -.9)
    # Facts are signed win minus expected win from that game's pre-week fit.
    assert recent(past, NOW, NOW) == pytest.approx(
        dict(form5=.2, starts_72h=3, back_to_back=1))
    assert recent(past[:-1], NOW, NOW)["form5"] == pytest.approx(-.02)
    assert recent(past[-4:], NOW, NOW) is None
    for replacement in [(past[-1][0], NOW, .2), (*past[-1][:2], None), past[-2]]:
        assert recent(past[:-1]+[replacement], NOW, NOW) is None


def _cases():
    return [(.55, int(i % 3 != 0), {
        "home": dict(form5=(i%5-2)*.1, starts_72h=1+(i//2)%2, back_to_back=i%2,
                     starter_save_rate=.8+.05*(i%3), starter_seconds_72h=1800*(i%4),
                     espn_out_count=3-(i//3)%3),
        "away": dict(form5=0., starts_72h=2, back_to_back=0, starter_save_rate=.91,
                     starter_seconds_72h=1200, espn_out_count=1)})
        for i in range(80)]


def test_complete_fit_moves_real_probability_and_records_all_groups():
    from nhl_context_fit import variants
    cases = _cases()
    report = variants(.55, cases, cases[1][2])
    groups = {frozenset(r["log_odds_changes"]): r for r in report}
    all_factors = frozenset(cases[1][2]["home"])
    full = groups[all_factors]
    assert len(groups) == 4
    assert full["training_games"] == 80
    assert full["p_home"] != pytest.approx(.55)
    assert full["p_home"] + full["p_away"] == pytest.approx(1)
    assert all(abs(v) > 1e-8 for v in full["log_odds_changes"].values())


def test_absence_not_confused_with_zero_or_suppressed_by_scarce_starter_pairs():
    from nhl_context_fit import variants
    cases = _cases()
    target = cases[1][2]
    for _, _, row in cases[39:]:
        row["away"]["starter_save_rate"] = None
    fits = variants(.6, cases, target)
    assert len(fits) == 2
    assert any("espn_out_count" in trial["log_odds_changes"] for trial in fits)
    assert all("starter_save_rate" not in trial["log_odds_changes"] for trial in fits)
    target["away"]["espn_out_count"] = None
    assert len(variants(.6, cases, target)) == 1
    target["home"]["form5"] = None
    assert not variants(.6, cases, target)


def test_nightly_trials_never_pool_injuries_across_sources():
    from nhl_context_fit import variants, valid
    examples = _cases()
    target = examples[0][2]
    for _, _, row in examples[:39]:
        for side in row.values():
            side["nightly_out_count"] = side.pop("espn_out_count")
    assert not any("nightly_out_count" in v["log_odds_changes"] for v in variants(.55, examples, target))
    for _, _, row in examples[39:]:
        for side in row.values():
            side["nightly_out_count"] = side.pop("espn_out_count")
    assert any("nightly_out_count" in v["log_odds_changes"] for v in variants(.55, examples, target))
    assert not any(valid("nightly_out_count", v) for v in (True, None, .5, -1, 61))


def test_daily_and_late_replay_get_causal_form_without_new_request(tmp_path):
    from nhl_comparison import recorder
    from sports_prematch import predict_prematch
    now = NOW - timedelta(days=16) + timedelta(hours=5)
    rows = [dict(r, provider_event_id=str(2026020001+i), season="20262027")
            for i, r in enumerate(history("ice_hockey"))]
    target = event("ice_hockey", provider_event_id="2026020999", season=20262027,
                   start_time=(now+timedelta(hours=1)).isoformat(),
                   starts_at=(now+timedelta(hours=1)).isoformat())
    for decision in [now, now+timedelta(minutes=4)]:
        report = {}
        predict_prematch("ice_hockey", target, rows, now,
                         original_capture=recorder(tmp_path/"empty.db", report, context_at=decision))
        record = report["2026020999"]
        assert record["context_v4"]["facts"]["home"]["form5"] is not None
        assert record["context_v4"]["facts"]["away"]["back_to_back"] == 1
        assert record["decision_at"] == decision.isoformat()


def test_real_starter_returning_after_three_backup_games_no_guess_across_gap():
    from nhl_comparison import _side
    from context_sources.nhl_reports import GOALIE, INJURY

    team = "nhl:ice_hockey:team:15"
    current = {GOALIE: {team: 44}}

    def game(days, seconds, saves, shots):
        goalie = dict(player_id="nhl:ice_hockey:player:44", role="goalie", total_seconds=seconds,
                      stats=dict(saves=saves, shots_against=shots))
        box = dict(players=[goalie], missing_groups=[])
        return NOW-timedelta(days=days), {"payload": {"data": {"teams": {team: box}}}}

    past = [game(10, 3600, 19, 20), game(8, 3300, 36, 40), game(6, 0, None, None),
            game(4, 0, 0, 0), game(1, 0, 0, 0)]

    def calculate(games, known=current):
        personnel = {}
        old = _side("15", games, known, NOW, personnel=personnel)
        assert old["starter_save_rate"] is None
        return personnel

    assert calculate(past) == pytest.approx(dict(starter_save_rate=55/60, starter_seconds_72h=0))
    assert not calculate(past, {})
    assert not calculate(past, {**current, INJURY: {team: [44]}})
    assert not calculate([*past[:2], (past[2][0], None), *past[3:]])
    assert not calculate([*past[:-1], game(1, 900, None, None)])
    assert not calculate([*past[:-1], game(1, 0, 5, 5)])
    assert not calculate([*past[:-1], game(1, None, None, None)])
