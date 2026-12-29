"""Offline: the English CSV name join must not borrow another row's fixture."""

import pytest

import xg_backfill as xg


DATE = "2026-09-20T13:00:00+00:00"


def fixture(fixture_id, name, league=39, season=2026, team_id=-64):
    return {
        "fixture": {"id": fixture_id, "date": DATE},
        "league": {"id": league, "season": season},
        "teams": {"home": {"id": team_id, "name": name}, "away": {"id": 42, "name": "Arsenal"}},
        "challenge_stats": {},
    }


def annotate(monkeypatch, rows, league=39):
    index = [
        dict(id=1001, date=DATE, home_id=64, away_id=42, home_name="Hull City", away_name="Arsenal"),
        dict(id=1002, date=DATE, home_id=42, away_id=64, home_name="Arsenal", away_name="Hull City"),
    ]
    cached = {1001: {"xg": (0.72, 2.13)}, 1002: {"xg": (1.09, 0.31)}, 1003: {"xg": (1.12, 0.56)}}
    monkeypatch.setattr(xg, "season_fixture_index", lambda *args: index)
    monkeypatch.setattr(xg, "cached_stats", lambda path: cached)
    seen = set()

    def observe(entries, *args, **kwargs):
        assert kwargs["max_calls"] == 0
        seen.update(item["id"] for item in entries)
        return {"fetched": 0, "unavailable": 0}

    monkeypatch.setattr(xg, "fetch_missing_xg", observe)
    xg.annotate_history(rows, league, 2026, lambda *args: pytest.fail("Unexpected API access"), max_new_calls=0)
    return seen


@pytest.mark.parametrize("with_metadata", [True, False])
def test_csv_short_name_resolves_ordered_native_match_despite_api_tail(monkeypatch, with_metadata):
    row = fixture(-7, "Hull")
    if not with_metadata:
        row.pop("league")
    tail = fixture(1003, "Hull City", team_id=64)
    tail["fixture"]["date"] = "2026-09-27T13:00:00+00:00"
    assert annotate(monkeypatch, [row, tail]) == {1001, 1003}
    assert row["challenge_stats"] == {"xg_home": 0.72, "xg_away": 2.13}
    assert tail["challenge_stats"] == {"xg_home": 1.12, "xg_away": 0.56}
    assert row["fixture"]["id"] == -7


def test_english_alias_does_not_apply_in_other_leagues(monkeypatch):
    row = fixture(-8, "Hull", league=78)
    assert not annotate(monkeypatch, [row], league=78)
    assert row["challenge_stats"] == {}


def test_other_league_or_season_cannot_supply_or_receive_english_mapping(monkeypatch):
    target = fixture(-1, "Hull")
    foreign = fixture(-2, "Hull City", league=78)
    previous = fixture(-3, "Hull", season=2025)
    assert annotate(monkeypatch, [target, foreign, previous]) == {1001}
    assert target["challenge_stats"] == {"xg_home": 0.72, "xg_away": 2.13}
    assert not foreign["challenge_stats"] and not previous["challenge_stats"]


def test_away_alias_preserves_ordered_team_ids_and_existing_stats(monkeypatch):
    row = fixture(-8, "Hull", team_id=64)
    teams = row["teams"]
    teams["home"], teams["away"] = teams["away"], teams["home"]
    row["challenge_stats"]["corners_home"] = 7
    assert annotate(monkeypatch, [row]) == {1002}
    assert row["challenge_stats"] == {"xg_home": 1.09, "xg_away": 0.31, "corners_home": 7}


@pytest.mark.parametrize("bad_id", [922, True, "64", 0])
def test_known_conflicting_team_id_cannot_be_overridden_by_alias(monkeypatch, bad_id):
    row = fixture(-8, "Hull", team_id=bad_id)
    assert not annotate(monkeypatch, [row])
    assert not row["challenge_stats"]


def test_two_competing_csv_club_names_never_claim_same_game(monkeypatch):
    first, second = fixture(-1, "Hull"), fixture(-2, "Hull City")
    assert not annotate(monkeypatch, [first, second])
    assert not first["challenge_stats"] and not second["challenge_stats"]
