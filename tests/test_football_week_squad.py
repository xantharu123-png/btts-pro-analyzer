from copy import deepcopy
from datetime import timedelta

import pytest

from context_training_helpers import NOW, detail
from football_week_squad import profile, contrasts, NAMES
from league_catalog import LEAGUES


class Evidence:
    def team(self, fid, start, league, team, cutoff):
        return None

    def bound_team(self, *args):
        return self.team(*args)

    def other_minutes(
        self, player, team, start, cutoff, *, weighted, exclude_club_games
    ):
        assert exclude_club_games in ({1, 2}, set())
        return 0


def games():
    rows = [
        detail(i, NOW - timedelta(days=d), minutes=90)
        for i, d in enumerate((2, 6, 11, 15), 1)
    ]
    for r in rows:
        for team in r["players"]:
            for p in team["players"]:
                p["statistics"][0]["games"].update(minutes=90, rating="7.0")
    return rows


def calc(rows, current=None, evidence=None):
    return profile(
        1, rows, current, NOW, NOW - timedelta(hours=2), evidence or Evidence()
    )


def change(row):
    row["lineups"][0]["startXI"][0]["player"]["id"] = 99
    if row["players"]:
        player = row["players"][0]["players"][0]
        player["player"]["id"] = 99
        player["statistics"][0]["games"]["rating"] = "6.0"


def test_equal_rest_but_different_squad_use_and_observed_substitute_quality():
    rows = games()
    stable = calc(rows)
    assert stable["concentration"] == pytest.approx(1)
    assert stable["depth_gap"] is None
    assert stable["core_load"] == pytest.approx(1 / 3 + 1 / 7)
    assert stable["lineup_loss"] is None
    change(rows[-1])
    mixed = calc(rows)
    assert mixed["concentration"] < stable["concentration"]
    assert mixed["depth_gap"] == pytest.approx(1)
    today = detail(42, NOW, terminal="NS")
    change(today)
    rotated = calc(rows, today)
    assert rotated["lineup_loss"] == pytest.approx((3 / 4 - 1 / 4) / 11)
    assert rotated["changes"] == 1
    assert rotated["starter_load"] is None  # 99 has no reported week minutes


def test_fresh_elf_and_international_minutes_are_not_assumed_at_night():
    today = detail(42, NOW, terminal="NS")
    source = Evidence()
    source.other_minutes = lambda player, *a, **kwargs: 90 if player == 1 else 0
    baseline = calc(games(), today)
    extra = calc(games(), today, source)
    assert extra["starter_load"] == pytest.approx(2 + 1 / 11)
    assert extra["core_load"] > baseline["core_load"]
    assert calc(games())["starter_load"] is None
    source.other_minutes = lambda player, *a, **kwargs: None if player == 1 else 0
    assert calc(games(), today, source)["starter_load"] is None
    assert calc(games(), today, source)["core_load"] is None


def test_partial_minutes_only_measure_fully_observed_players_not_strict_load():
    rows = games()
    today = detail(42, NOW, terminal="NS")
    rows[0]["players"][0]["players"][0]["statistics"][0]["games"]["minutes"] = None
    rows[1]["players"][0]["players"][1]["statistics"][0]["games"]["minutes"] = 0
    source = Evidence()
    source.other_minutes = lambda p, *a, **kw: None if p == 3 else 0
    p = calc(rows, today, source)
    assert p["core_size"] == 11
    assert p["core_load"] is p["starter_load"] is None
    assert p["core_observed"] == p["starter_observed"] == p["previous_xi_observed"] == 9
    assert p["starter_observed_load"] == pytest.approx(1 + 8 / 9)
    assert p["core_observed_load"] == pytest.approx(1 / 3 + 8 / (7 * 9))
    assert p["previous_xi_load"] == p["core_observed_load"]
    assert not set(NAMES).intersection(
        {
            "rotation_since_last",
            "previous_xi_load",
            "starter_observed_load",
            "core_observed_load",
        }
    )


def test_last_xi_load_needs_one_recent_xi_not_a_core_or_a_target_lineup():
    source = Evidence()
    source.other_minutes = lambda p, *a, **kw: 0
    p = calc(games()[:1], evidence=source)
    assert p["core_size"] is None and p["core_load"] is None
    assert p["starter_observed"] == p["core_observed"] == 0
    assert p["starter_observed_load"] is p["core_observed_load"] is None
    assert p["previous_xi_observed"] == 11
    assert p["previous_xi_load"] == pytest.approx(1 / 3)


def test_rotation_after_a_long_break_is_not_a_week_change_or_workload():
    today = detail(42, NOW, terminal="NS")
    change(today)
    rows = games()[2:]
    p = calc(rows, today)
    assert p["rotation_since_last"] == 1
    assert p["changes"] is p["previous_xi_load"] is None
    assert p["previous_xi_observed"] == 0
    rows[0].pop("lineups")
    rows[0].pop("players")
    assert calc(rows, today)["rotation_since_last"] is None
    assert calc([], today)["rotation_since_last"] is None


@pytest.mark.parametrize("bad", ["nan", "11", True, "-1", None])
def test_unknown_or_impossible_rating_is_not_a_zero(bad):
    rows = games()
    change(rows[-1])
    rows[-1]["players"][0]["players"][0]["statistics"][0]["games"]["rating"] = bad
    p = calc(rows)
    assert p["depth_gap"] is None and p["concentration"] is not None


def test_different_position_and_low_sample_are_not_comparable():
    rows = games()
    change(rows[-1])
    rows[-1]["players"][0]["players"][0]["statistics"][0]["games"]["position"] = "G"
    assert calc(rows)["depth_gap"] is None
    assert calc(rows[:2])["concentration"] is None


def test_national_team_week_without_club_game_never_invents_rest():
    history = games()
    for row in history:
        day = row["fixture"]["id"] + 9
        row["fixture"]["date"] = (NOW - timedelta(days=day)).isoformat()
    source = Evidence()
    source.other_minutes = lambda player, *a, **kw: 90
    assert calc(history, evidence=source)["core_load"] == pytest.approx(1)
    source.other_minutes = lambda player, *a, **kw: 90 if player != 9 else 0
    assert calc(history, evidence=source)["core_load"] is None


def test_role_history_never_uses_a_later_teamsheet_or_an_old_prior_week():
    rows = games()
    assert calc(rows[2:])["core_load"] is None
    with pytest.raises(ValueError):
        calc([rows[0], *rows])
    with pytest.raises(ValueError):
        calc([detail(7, NOW), *rows])
    with pytest.raises(ValueError):
        calc(rows, detail(42, NOW))
    with pytest.raises(ValueError):
        calc(rows, detail(42, NOW + timedelta(hours=1), terminal="NS"))


def test_missing_appearance_can_be_supplemented_not_contradicted():
    rows = games()
    for r in rows:
        r.pop("players")
        r.pop("lineups")
    source = Evidence()
    source.team = lambda *a: {i: (True, 90) for i in range(1, 12)}
    assert calc(rows, evidence=source)["concentration"] == pytest.approx(1)
    assert calc(rows, evidence=source)["core_load"] == pytest.approx(1 / 3 + 1 / 7)
    source.team = lambda *a: {i: (True, 89) for i in range(1, 12)}
    assert calc(games(), evidence=source)["core_load"] is None


@pytest.mark.parametrize("replacement", [{}, {i: (True, 90) for i in range(2, 12)}])
def test_retracted_or_removed_players_do_not_reappear_from_older_details(replacement):
    source = Evidence()
    source.team = lambda *args: replacement
    rows = games()
    change(rows[-1])
    out = calc(rows, evidence=source)
    assert out["core_load"] is None
    assert out["depth_gap"] is None


def test_opponent_matters_and_spurious_missing_evidence_has_no_effect():
    h, a = calc(games()), calc(games())
    a["core_load"] /= 2
    for side in (h, a):
        side.update(
            decider=True,
            prior_tempo=0.7,
            prior_decider_tempo=0.1,
            next_decider_tempo=0.3,
        )
    values = dict(zip(NAMES, contrasts(h, a), strict=True))
    assert values["core_load"] > 0
    assert values["decision_pressure"] > 0
    assert values["depth_gap"] is None
    assert contrasts(h, a) == tuple(
        -x if x is not None else None for x in contrasts(a, h)
    )
    empty = deepcopy(a)
    empty["core_load"] = None
    assert contrasts(h, empty)[NAMES.index("core_load")] is None


@pytest.mark.parametrize("league", [entry.league_id for entry in LEAGUES])
def test_same_pre_match_rules_in_every_catalog_competition(league):
    from football_week import Calendar
    from scripts.football_week_report import SQUAD_FEATURES, squad_inputs

    calendar = Calendar()
    calendar.exposure = Evidence()
    cutoff = NOW - timedelta(hours=2)
    target = dict(
        fixture_id=100,
        league_id=league,
        home_id=1,
        away_id=2,
        kickoff=NOW,
        captured_at=cutoff,
    )
    today = detail(100, NOW, terminal="NS")
    today["league"].update(id=league, round="Regular Season - 8")
    calendar.add(today, cutoff)
    rows = games()
    change(rows[-1])
    for row in rows:
        row["league"].update(id=2 if league != 2 else 3, round="Quarter-finals")
        calendar.add(row, cutoff)
    # Neither a change after the cut nor the target result can affect this vector.
    later = deepcopy(today)
    change(later)
    calendar.add(later, cutoff + timedelta(minutes=1))
    calendar.add(detail(100, NOW), NOW + timedelta(hours=2))
    sides = calendar.sides(target, squad=True)
    vector = squad_inputs(calendar, target, sides)
    result = dict(zip(SQUAD_FEATURES, vector, strict=True))
    assert result["concentration"] < 0
    assert result["depth_gap"] is None
    assert result["changes"] == 0
    assert result["core_load"] == 0
    assert all(
        side["prior_switch"] and side["prior_decider_tempo"] > 0 for side in sides
    )
