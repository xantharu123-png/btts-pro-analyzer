"""Pair API-Football clubs with the right Football-Data history, not a fuzzy neighbour."""

from copy import deepcopy
from datetime import datetime, timezone

import pytest

import football_data_history as fd

PAIRS = [
    (39, "Hull", "Hull City"),
    (40, "Stoke", "Stoke City"),
    (40, "Sheffield United", "Sheffield Utd"),
    (41, "Sheffield Weds", "Sheffield Wednesday"),
    (41, "Peterboro", "Peterborough"),
    (41, "Stockport", "Stockport County"),
    (41, "Oxford", "Oxford United"),
    (41, "Cambridge", "Cambridge United"),
    (41, "Burton", "Burton Albion"),
    (41, "Mansfield", "Mansfield Town"),
    (42, "Salford", "Salford City"),
    (42, "Swindon", "Swindon Town"),
    (42, "Bristol Rvs", "Bristol Rovers"),
    (42, "Exeter", "Exeter City"),
    (42, "Accrington", "Accrington ST"),
]
NOW = datetime(2025, 9, 6, 12, tzinfo=timezone.utc)


def game(league, name, team=17, day=3):
    return {
        "league": {"id": league, "season": 2025},
        "fixture": {
            "date": f"2025-09-{day:02}T18:00:00+00:00",
            "status": {"short": "FT"},
            "id": 800 + day,
        },
        "goals": {"home": 2, "away": 1},
        "teams": {
            "home": {"id": team, "name": name},
            "away": {"id": 23, "name": "Rival"},
        },
    }


def csv(league, short, fixtures, extra=""):
    data = f"Date,HomeTeam,AwayTeam,FTHG,FTAG,HC,AC\n03/09/2025,{short},Rival,2,1,7,3\n{extra}"
    return fd.parse_history_csv(data.encode(), league, 2025, fixtures)


@pytest.mark.parametrize("league,short,full", PAIRS)
def test_verified_names_are_local_and_keep_original_row(league, short, full):
    native = game(league, full)
    before = deepcopy(native)
    rows = csv(league, short, [native])
    assert rows[0]["teams"]["home"] == {"id": 17, "name": short}
    assert rows[0]["fixture"]["id"] < 0
    assert fd.merge_api_tail(rows, [native], now=NOW) == rows
    assert rows[0]["challenge_stats"]["corners_home"] == 7
    assert native == before
    assert csv(78, short, [game(78, full)])[0]["teams"]["home"]["id"] < 0
    assert csv(league, short, [game(78, full)])[0]["teams"]["home"]["id"] < 0
    assert csv(league, short, [])[0]["teams"]["home"]["id"] == fd._pseudo_team_id(
        fd._normalized_team_name(short)
    )


def test_ambiguous_names_or_ids_are_not_bound():
    one = game(39, "Hull City")
    clash = [one, game(39, "Hull City", 81)]
    for fixtures in (clash, clash[::-1], [one, game(39, "Other club", 17)]):
        assert csv(39, "Hull", fixtures)[0]["teams"]["home"]["id"] < 0
    rows = csv(39, "Hull", [one], "04/09/2025,Hull City,Rival,2,0,8,2\n")
    assert rows[0]["teams"]["home"]["id"] < 0
    assert rows[0]["teams"]["home"]["id"] != rows[1]["teams"]["home"]["id"]


def test_tail_keeps_positive_identity_if_raw_negative_name_differs():
    prior = csv(39, "Hull", [])
    native = game(39, "Hull City", day=4)
    tail = fd.merge_api_tail(prior, [native], now=NOW)
    assert tail[-1]["teams"]["home"] == native["teams"]["home"]
    assert tail[-1]["teams"]["away"]["id"] == prior[0]["teams"]["away"]["id"]


def test_cache_does_not_overwrite_foreign_or_fabricated_team_ids():
    for wrong in (-1234, 82):
        prior = csv(39, "Hull", [])
        prior[0]["teams"]["home"]["id"] = wrong
        prior.append(csv(39, "Hull", [])[0])
        before = deepcopy(prior)
        bound = fd.bind_cached_history(prior, 39, game(39, "Hull City"))
        assert prior == before
        assert all(g["teams"]["home"]["id"] != 17 for g in bound)


def test_cache_rejects_id_already_owned_by_another_club_and_wrong_seasons():
    prior = csv(39, "Hull", [game(39, "Rival", 17)])
    prior[0]["teams"]["away"]["id"] = 17
    assert fd.bind_cached_history(prior, 39, game(39, "Hull City")) == prior
    prior = csv(39, "Hull", [])
    other = game(39, "Hull City")
    other["league"]["season"] = 2024
    assert fd.bind_cached_history(prior, 39, other) == prior


def test_no_cross_sheffield_join_or_city_suffix_rule():
    assert (
        csv(41, "Sheffield Weds", [game(41, "Sheffield Utd")])[0]["teams"]["home"]["id"]
        < 0
    )
    assert (
        csv(40, "Bristol City", [game(40, "Bristol Rovers")])[0]["teams"]["home"]["id"]
        < 0
    )
    assert csv(39, "Hull", [game(39, "Hull United")])[0]["teams"]["home"]["id"] < 0


def test_old_warm_cache_deduplicates_aliased_ft_tail_and_binds_retained_prior_season():
    recent = csv(39, "Hull", [])
    previous = fd.parse_history_csv(
        b"Date,HomeTeam,AwayTeam,FTHG,FTAG,HC,AC\n03/09/2024,Hull,Rival,1,1,5,5\n",
        39, 2024, [],
    )
    tail = dict(game(39, "Hull City"), challenge_source="api-football-ft-tail")
    cached = previous + recent + [tail]
    frozen = deepcopy(cached)
    now = game(39, "Hull City", day=6)
    rebound = fd.bind_cached_history(cached, 39, now)
    assert len(rebound) == 2 and cached == frozen
    assert all(g["teams"]["home"]["id"] == 17 for g in rebound)
    assert rebound[-1]["challenge_stats"]["corners_home"] == 7
    tail["goals"]["home"] = 0
    assert len(fd.bind_cached_history(cached, 39, now)) == 1
