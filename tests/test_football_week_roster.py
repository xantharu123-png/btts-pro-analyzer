"""No source requests: native fixtures from the existing context test factory."""

from datetime import timedelta

import pytest

from context_training_helpers import NOW, detail
from football_week_roster import roster_features


def _matches():
    target = detail(3, NOW, terminal="NS")
    latest = detail(2, NOW - timedelta(days=3), minutes=110)
    latest["fixture"]["status"]["short"] = "AET"
    latest["league"]["id"] = 2
    first = detail(1, NOW - timedelta(days=7), minutes=45)
    # Today's starter 1 was on the bench in the latest fixture.
    lineup = latest["lineups"][0]
    lineup["substitutes"].append(lineup["startXI"][0])
    lineup["startXI"][0] = {"player": {"id": 40}}
    latest["players"][0]["players"][0]["statistics"][0]["games"]["substitute"] = True
    return [latest, first], target


def test_observed_minutes_and_distinct_starting_elevens_across_competitions():
    recent, current = _matches()
    assert roster_features(1, recent, current) == {
        "minutes": pytest.approx((110 + 45 + 10 * 160) / 11),
        "changes": 1,
        "previous_changes": 1,
    }
    assert roster_features(2, recent, current) == {
        "minutes": 160,
        "changes": 0,
        "previous_changes": 0,
    }


def test_rotation_keeps_history_separate_from_unconfirmed_teamsheet():
    recent, current = _matches()
    for unconfirmed in (None, {**current, "lineups": []}):
        assert roster_features(1, recent, unconfirmed) == {
            "minutes": None,
            "changes": None,
            "previous_changes": 1,
        }
    assert roster_features(1, [], current) == dict.fromkeys(
        ("minutes", "changes", "previous_changes")
    )


@pytest.mark.parametrize("value", [None, False, -1, 91, float("nan"), "45"])
def test_incomplete_or_invalid_minutes_never_imply_rest(value):
    recent, current = _matches()
    recent[1]["players"][0]["players"][0]["statistics"][0]["games"]["minutes"] = value
    assert roster_features(1, recent, current)["minutes"] is None


def test_absent_player_is_not_a_zero_but_reported_zero_counts():
    recent, current = _matches()
    players = recent[0]["players"][0]["players"]
    players[0]["statistics"][0]["games"]["minutes"] = 0
    assert roster_features(1, recent, current)["minutes"] == pytest.approx(
        (45 + 1600) / 11
    )
    players.pop(0)
    assert roster_features(1, recent, current)["minutes"] is None


@pytest.mark.parametrize(
    "bad",
    [
        "match",
        "order",
        "late",
        "opponent",
        "repeat",
        "wrong_team",
        "bad_id",
        "unfinished",
    ],
)
def test_reject_ambiguous_or_post_kickoff_evidence(bad):
    recent, current = _matches()
    if bad == "match":
        recent.append(recent[0])
    elif bad == "order":
        recent.reverse()
    elif bad == "late":
        current["fixture"]["status"]["short"] = "FT"
    elif bad == "opponent":
        current["lineups"][0]["startXI"][0]["player"]["id"] = 12
    elif bad == "repeat":
        current["lineups"][0]["startXI"][0]["player"]["id"] = 2
    elif bad == "wrong_team":
        recent[1]["teams"]["home"]["id"] = 3
    elif bad == "bad_id":
        current["fixture"]["id"] = True
    else:
        recent[0]["fixture"]["status"]["short"] = "PST"
    assert all(v is None for v in roster_features(1, recent, current).values())


def test_statistics_cannot_cross_teams_or_duplicate_a_player():
    recent, current = _matches()
    rows = recent[0]["players"][0]["players"]
    recent[0]["players"][1]["players"].append(rows[0])
    assert roster_features(1, recent, current)["minutes"] is None
    recent[0]["players"][1]["players"].pop()
    rows.append(rows[0])
    assert roster_features(1, recent, current)["minutes"] is None


def test_do_not_skip_the_latest_fixture_when_its_lineup_is_missing():
    recent, current = _matches()
    recent[0]["lineups"] = []
    assert roster_features(1, recent, current) == {
        "minutes": pytest.approx(1755 / 11),
        "changes": None,
        "previous_changes": None,
    }


def test_outside_week_rejected_even_if_all_lineups_match():
    recent, current = _matches()
    recent[1]["fixture"]["date"] = (NOW - timedelta(days=7, seconds=1)).isoformat()
    assert all(v is None for v in roster_features(2, recent, current).values())
