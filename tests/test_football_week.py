"""Calendars are observed, not omniscient. All times below are UTC."""

from copy import deepcopy
from datetime import timedelta

import pytest

from context_training_helpers import NOW, detail
from football_week import Calendar, inputs, phase


def game(fid, diff, league=78, opponent=2, stage="Regular Season - 15"):
    row = detail(fid, NOW + timedelta(hours=diff), terminal="FT" if diff < 0 else "NS")
    row["teams"]["away"]["id"] = opponent
    row["league"].update(id=league, round=stage)
    if opponent != 2:
        row.pop("players", None)
        row.pop("lineups", None)
    return row


def target():
    return dict(
        fixture_id=100,
        home_id=1,
        away_id=2,
        league_id=78,
        kickoff=NOW,
        captured_at=NOW - timedelta(hours=2),
    )


def test_champions_bundesliga_cup_in_both_directions_and_cutoffs():
    c = Calendar()
    at = target()["captured_at"]
    c.add(game(90, -72, 2, 4, "League Stage - 1"), at)
    c.add(game(91, -168, 78, 7), at)
    c.add(game(92, -169, 78, 7), at)
    c.add(game(101, 168, 81, 3, "Semi-finals"), at)
    c.add(game(102, 169, 81, 3), at)
    c.add(game(103, 72, 2, 6), at + timedelta(seconds=1))
    h, a = c.sides(target())
    assert h["past"] == 2 and h["future"] == 1
    assert h["last_hours"] == 72 and h["next_hours"] == 168
    assert h["prior_switch"] and h["next_switch"] and h["next_decider"]
    assert a["last_hours"] is None and a["minutes"] is None
    assert all(x is None for x in inputs(h, a))


def test_lineups_match_binding_no_double_count_or_future_actual_lineup():
    c = Calendar()
    at = target()["captured_at"]
    older = game(90, -78, 2)
    c.add(older, at - timedelta(hours=2))
    plain = deepcopy(older)
    plain.pop("lineups")
    plain.pop("players")
    c.add(plain, at)
    c.add(game(100, 0), at + timedelta(seconds=1))
    assert c.sides(target())[0]["changes"] is None
    c.add(game(100, 0), at)
    h, a = c.sides(target())
    assert (
        a["changes"] == 0 and h["minutes"] == pytest.approx(860 / 11) and h["past"] == 1
    )
    assert inputs(h, a)[0] == 0
    assert inputs(h, a)[4] == pytest.approx(-inputs(a, h)[4])


def test_postponed_or_ambiguous_follow_up_is_not_a_date():
    c = Calendar()
    at = target()["captured_at"]
    row = game(99, 48)
    c.add(row, at - timedelta(hours=3))
    changed = deepcopy(row)
    changed["fixture"]["status"]["short"] = "PST"
    c.add(changed, at)
    c.add(game(80, 75), at)
    c.add(game(80, 95), at)
    assert c.sides(target())[0]["next_hours"] is None


def test_target_must_have_matching_id_time_teams_and_competition():
    c = Calendar()
    c.add(game(100, 1, 78), target()["captured_at"])
    with pytest.raises(ValueError):
        c.sides(target())


def test_importance_is_evidence_not_inferred_from_brand():
    assert phase("Quarter-finals") and phase("Relegation Round")
    assert phase("League Stage - 5") is False
    assert phase(None) is None and phase("Friendly") is None


def test_same_minute_roster_contradictions_and_late_reschedule():
    c = Calendar()
    row = game(90, -30)
    first = target()["captured_at"] - timedelta(minutes=15)
    c.add(row, first)
    alt = deepcopy(row)
    alt["players"][0]["players"][0]["statistics"][0]["games"]["minutes"] = 16
    c.add(alt, first)
    c.add(game(100, 0), first)
    assert c.sides(target())[0]["minutes"] is None


def test_conflicting_nearest_fixture_never_promotes_older_or_later_game():
    c = Calendar()
    at = target()["captured_at"]
    for fid, hours in [(90, -72), (91, -48), (91, -45), (98, 72), (97, 48), (97, 45)]:
        c.add(game(fid, hours), at)
    h, _ = c.sides(target())
    assert h["last_hours"] is h["next_hours"] is None


def test_game_before_kickoff_but_still_upcoming_does_not_invent_rest_or_rotation():
    c = Calendar()
    at = NOW - timedelta(days=3)
    c.add(game(70, -108), at)
    pending = game(80, -48)
    pending["fixture"]["status"]["short"] = "NS"
    pending["goals"] = {"home": None, "away": None}
    pending.pop("players")
    c.add(pending, at)
    c.add(game(100, 0), at)
    h, _ = c.sides({**target(), "captured_at": at})
    assert h["last_hours"] is None and h["changes"] is None


def test_yesterdays_schedule_might_have_disappeared_from_current_day():
    c = Calendar()
    c.add(game(4, 45, 2), NOW - timedelta(days=1))
    assert c.sides(target())[0]["next_hours"] is None
