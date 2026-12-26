"""As-of team histories and stage pressure use only bound native receipts."""

from copy import deepcopy
from datetime import timedelta

import pytest

from context_training_helpers import NOW
from football_week import Calendar
from test_football_week import game, target


AT = target()["captured_at"]
EARLIER = AT - timedelta(minutes=30)


def test_pressure_counts_the_entire_week_not_just_nearest_game():
    c = Calendar()
    for fid, day, stage in (
        (1, -2, "Regular Season - 5"),
        (2, -5, "Quarter-finals"),
        (3, 2, "League Stage - 2"),
        (4, 5, "Semi-finals"),
        (5, 7, "Final"),
        (6, 8, "Final"),
    ):
        c.add(game(fid, day * 24, league=fid, opponent=3, stage=stage), AT)
    h, a = c.sides(target())
    assert h["prior_decider_tempo"] == pytest.approx(1 / 6)
    assert h["next_decider_tempo"] == pytest.approx(1 / 6 + 1 / 8)
    assert a["prior_decider_tempo"] is a["next_decider_tempo"] is None
    assert "history" not in h


def test_unknown_round_blocks_only_that_weeks_decider_score():
    c = Calendar()
    c.add(game(1, -48), AT)
    c.add(game(2, 48, stage="Final"), AT)
    c.add(game(3, 144, stage=None), AT)
    h, _ = c.sides(target())
    assert h["prior_decider_tempo"] == 0
    assert h["next_decider_tempo"] is None
    assert h["next_decider"] and h["next_tempo"] > 0


@pytest.mark.parametrize("field,value", [("round", "Final"), ("season", 2027)])
def test_revision_cannot_inherit_an_earlier_xi_and_stale_phase(field, value):
    c = Calendar()
    initial = game(100, 0)
    revision = deepcopy(initial)
    revision["league"][field] = value
    revision.pop("lineups")
    c.add(initial, EARLIER)
    c.add(revision, AT)
    c.add(game(1, -48), AT)
    h, _ = c.sides(target())
    assert h["changes"] is None
    assert h["decider"] == (field == "round")
    c.add(initial, AT)
    with pytest.raises(ValueError, match="conflicting calendar revision"):
        c.sides(target())


def test_explicit_lineup_withdrawal_is_not_a_missing_field():
    c = Calendar()
    initial = game(100, 0)
    c.add(game(1, -48), AT)
    c.add(initial, EARLIER)
    c.add({**initial, "lineups": []}, AT)
    c.add(initial, AT + timedelta(seconds=1))
    assert c.sides(target())[0]["changes"] is None
    c.add(initial, AT)
    with pytest.raises(ValueError, match="conflicting starting XI"):
        c.sides(target())


def test_history_is_team_specific_includes_missing_xi_and_has_both_bounds():
    c = Calendar()
    c.add(game(100, 0), AT)
    for day in (72, 70, 63, 56, 49, 42, 35, 28, 21, 14, 7):
        c.add(game(day, -day * 24), AT)
    missing = game(8, -8 * 24, league=2, opponent=5)
    c.add(missing, AT)
    c.add(game(3, -3 * 24), AT + timedelta(seconds=1))
    c.add(game(4, 48), AT)
    h, a = c.sides(target(), squad=True)
    regular = [7, 14, 21, 28, 35, 42, 49, 56, 63, 70]
    assert [d["fixture"]["id"] for d in h["history"]] == [7, 8, *regular[1:-1]]
    assert h["history"][1] == missing and "lineups" not in missing
    assert [d["fixture"]["id"] for d in a["history"]] == regular
    assert h["past"] == a["past"] == 1


@pytest.mark.parametrize("issue", ["pending", "conflict", "simultaneous"])
def test_no_skipping_uncertain_game_in_history(issue):
    c = Calendar()
    for day in (4, 10, 20):
        c.add(game(day, -day * 24), AT)
    disputed = game(13, -13 * 24)
    if issue == "pending":
        disputed["fixture"]["status"]["short"] = "NS"
        disputed["goals"] = dict(home=None, away=None)
    elif issue == "conflict":
        c.add(game(13, -14 * 24), AT)
    else:
        c.add(game(15, -13 * 24), AT)
    c.add(disputed, AT)
    h, _ = c.sides(target(), squad=True)
    assert [d["fixture"]["id"] for d in h["history"]] == [4, 10]
    assert h["last_hours"] == 96


def test_interrupted_week_exposes_only_more_recent_confirmed_starts():
    c = Calendar()
    c.add(game(1, -48), AT)
    c.add(game(2, -96), AT)
    c.add(game(2, -98), AT)
    c.add(game(3, -144), AT)
    h, _ = c.sides(target(), squad=True)
    assert h["prior_decider_tempo"] is h["last_hours"] is None
    assert [d["fixture"]["id"] for d in h["history"]] == [1]
