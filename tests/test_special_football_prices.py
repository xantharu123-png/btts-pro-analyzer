"""Complete pre-match pages only; prices are never model inputs."""

from datetime import datetime, timedelta
import json

import pytest

import special_football_prices as sp
from tests.test_football_compound_offers import fetch, projection, STATE
from tests.test_football_quote_pagination import NOW, START, entry, page
from wettfinder_automation import _publish_football_compounds


START_TIME = datetime.fromisoformat(START)
HALF = "Away Team To Win At Least One Half (90 Minutes)"
RACE = "Race To 2 Goals (90 Minutes)"
STREAK = "Home Team To Score At Least 2 Consecutive Goals (90 Minutes)"


def bet(name, **values):
    return dict(name=name, values=[dict(value=k, odd=str(v)) for k, v in values.items()])


def fixture(*bets, **kwargs):
    raw = entry(market="btts", **kwargs)
    raw["bookmakers"][0]["bets"].extend(bets)
    return raw


def read(at=NOW):
    return sp.prices_for(42, 421, 422, START_TIME, now=at)


def publish(tmp_path, monkeypatch, pages, at=NOW):
    monkeypatch.setattr(sp, "RUNTIME_STATE_DIR", tmp_path)
    quotes = fetch(monkeypatch, pages, at=at)
    assert not quotes  # No existing compound selection, still capture specials.
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], quotes, now=at)
    return quotes


def test_price_only_median_no_extra_requests_and_time_boundaries(tmp_path, monkeypatch):
    race = bet(RACE, Home=2.15, Away=3.25, Neither=3.10)
    streak = bet(STREAK, Yes=2.3, No=1.65)
    pages = {
        1: page(1, 2, fixture(bet(HALF, Yes=1.10, No=6), race, updated=NOW - timedelta(minutes=10))),
        2: page(2, 2, fixture(bet(HALF, Yes=1.29, No=4), streak, book=2)),
    }
    publish(tmp_path, monkeypatch, pages)
    expected = {
        "HALF_WIN_AWAY": 1.195,
        "STREAK2_HOME": 2.3,
        "RACE2_HOME": 2.15,
        "RACE2_AWAY": 3.25,
        "RACE2_NONE": 3.1,
    }
    assert read() == expected
    assert read(NOW + timedelta(minutes=35)) == expected
    assert not read(NOW + timedelta(minutes=35, seconds=1))
    assert not read(NOW - timedelta(seconds=1))
    assert not sp.prices_for(42, 422, 421, START_TIME, now=NOW)
    assert not sp.prices_for(42, 421, 422, START_TIME + timedelta(seconds=1), now=NOW)
    assert not sp.prices_for(42, 421, 422, START_TIME.replace(tzinfo=None), now=NOW)
    assert not sp.prices_for(42, 421, 422, START_TIME, now=START_TIME)


@pytest.mark.parametrize(
    "change",
    [
        "partial",
        "identity",
        "late",
        "future",
        "other_line",
        "blocked",
        "scope",
        "old",
        "wrong_selection",
        "conflict",
        "ambiguous",
        "no_neither",
    ],
)
def test_never_price_bad_or_ambiguous_page(tmp_path, monkeypatch, change):
    market = bet(HALF, Yes=1.9, No=1.95)
    raw = fixture(market)
    if change == "identity":
        raw["teams"] = {"home": {"id": 422}, "away": {"id": 421}}
    if change == "late":
        raw["fixture"]["date"] = (START_TIME + timedelta(minutes=1)).isoformat()
    if change == "future":
        raw["update"] = (NOW + timedelta(minutes=1)).isoformat()
    if change == "old":
        raw["update"] = (NOW - timedelta(minutes=46)).isoformat()
    if change == "other_line":
        market["name"] = "Race To 3 Goals (90 Minutes)"
    if change == "scope":
        market["period"] = "1st half"
    if change == "blocked":
        market["values"][0]["suspended"] = True
    if change == "wrong_selection":
        market["values"][0]["value"] = "Either"
    if change == "ambiguous":
        market["name"] = "Away To Win Either Half or Game"
    if change == "conflict":
        raw["bookmakers"][0]["bets"].append(bet(HALF, Yes=2.2, No=1.7))
    if change == "no_neither":
        market.update(bet(RACE, Home=1.9, Away=2.2))
    responses = {1: page(1, 1, raw)}
    if change == "partial":
        responses = {1: page(1, 2, raw), 2: page(1, 2, raw)}
    publish(tmp_path, monkeypatch, responses)
    assert read() == {}


def test_newer_complete_empty_page_removes_old_prices(tmp_path, monkeypatch):
    publish(tmp_path, monkeypatch, {1: page(1, 1, fixture(bet(HALF, Yes=1.9, No=1.95)))})
    assert read() == {"HALF_WIN_AWAY": 1.9}
    later = NOW + timedelta(minutes=4)
    publish(tmp_path, monkeypatch, {1: page(1, 1, fixture(updated=later))}, at=later)
    assert not read(later)


def test_bad_schema_or_duplicate_book_never_reused(tmp_path, monkeypatch):
    from runtime_paths import atomic_write_text

    publish(tmp_path, monkeypatch, {1: page(1, 1, fixture(bet(HALF, Yes=1.9, No=1.95)))})
    assert read()
    path = tmp_path / sp.FILENAME
    d = json.loads(path.read_text(encoding="utf-8"))
    atomic_write_text(path, json.dumps({**d, "version": 99}))
    assert not read()
    d["games"][0]["books"].append(d["games"][0]["books"][0])
    atomic_write_text(path, json.dumps(d))
    assert not read()


def test_newer_disappearance_and_oversized_odds_never_revive_old_market(tmp_path, monkeypatch):
    old = fixture(bet(HALF, Yes=1.6, No=1.7), updated=NOW - timedelta(minutes=2))
    newer = fixture()
    publish(tmp_path, monkeypatch, {1: page(1, 1, old, newer)})
    assert not read()
    wrong = fixture(bet(HALF, Yes=1001.0, No=1.6))
    other = fixture(bet(HALF, Yes=1.27, No=2.9), book=2)
    publish(tmp_path, monkeypatch, {1: page(1, 1, wrong, other)})
    assert read() == {"HALF_WIN_AWAY": 1.27}


def test_expiry_includes_below_floor_and_skips_stale_receipts(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "RUNTIME_STATE_DIR", tmp_path)
    assert sp.next_expiry(now=NOW) is None
    old = fixture(bet(HALF, Yes=1.11, No=7), updated=NOW - timedelta(minutes=35))
    new = fixture(bet(STREAK, Yes=1.23, No=4), book=2)
    publish(tmp_path, monkeypatch, {1: page(1, 1, old, new)})
    assert sp.next_expiry(now=NOW) == NOW + timedelta(minutes=10)
    assert sp.next_expiry(now=NOW + timedelta(minutes=11)) == NOW + timedelta(minutes=35)
    assert sp.next_expiry(now=NOW + timedelta(minutes=36)) is None
    assert sp.next_expiry(now=NOW.replace(tzinfo=None)) is None
    assert sp.next_expiry(now=NOW - timedelta(seconds=1)) is None


def test_kickoff_cuts_short_the_freshness_window(tmp_path, monkeypatch):
    before = START_TIME - timedelta(minutes=3)
    book = fixture(bet(HALF, Yes=1.12, No=5.1), updated=before)
    publish(tmp_path, monkeypatch, {1: page(1, 1, book)}, at=before)
    assert sp.next_expiry(now=before) == START_TIME
    assert sp.next_expiry(now=START_TIME) is None
    assert not read(START_TIME)


def test_total_shots_complete_market_medians_and_aliases(tmp_path, monkeypatch):
    first = bet("Most Total Shots (90 Minutes)", Home=1.15, Draw=13.5, Away=5.1)
    second = bet("Total Shots 1X2", **{"1": 1.21, "X": 12.5, "2": 4.9})
    second["period"] = "Full Time"
    wrong_stat = bet("Most Shots on Target (90 Minutes)", Home=1.8, Draw=8, Away=2.2)
    pages = {
        1: page(1, 2, fixture(first, wrong_stat)),
        2: page(2, 2, fixture(second, book=2)),
    }
    publish(tmp_path, monkeypatch, pages)
    # Keep the real below-floor price for the downstream filter, not a made-up 1.20.
    assert read() == {"SHOTS_HOME": 1.18, "SHOTS_DRAW": 13.0, "SHOTS_AWAY": 5.0}
    assert not read(NOW + timedelta(minutes=36))


def test_distinct_specials_on_same_page(tmp_path, monkeypatch):
    offers = fixture(
        bet("Full Time 1X2 - Total Shots", Home=2.1, Draw=12, Away=1.8),
        bet("Away Team Wins At Least One Half (Full Time)", Yes=1.61, No=2.1),
        bet("Home Team To Score At Least Two Consecutive Goals (Full Time)", Yes=2.61, No=1.4),
        bet("First Team To Score Two Goals (Full Time)", Home=2.9, Away=2.7, **{"No Team": 2.6}),
    )
    publish(tmp_path, monkeypatch, {1: page(1, 1, offers)})
    assert read() == {
        "SHOTS_HOME": 2.1, "SHOTS_DRAW": 12.0, "SHOTS_AWAY": 1.8,
        "HALF_WIN_AWAY": 1.61, "STREAK2_HOME": 2.61,
        "RACE2_HOME": 2.9, "RACE2_AWAY": 2.7, "RACE2_NONE": 2.6,
    }


def test_mismatched_shot_or_goal_contracts_never_leak(tmp_path, monkeypatch):
    other = (
        "1X2", "Most Shots", "Shots on Goal 1X2", "Total Shots on Target 1X2",
        "Team Total Shots", "Total Shots", "First Team to 3 Shots", "Most Total Shots Handicap",
        "Total Shots 1X2 First Half", "Total Shots 1X2 Including Extra Time",
        "Second Goal", "Home Team To Win Both Halves", "Home Team To Score Exactly 2 Consecutive Goals",
    )
    bets = [bet(f"{n} (90 Minutes)", Home=1.6, Draw=7.0, Away=2.7) for n in other]
    bets.extend(bet(f"{n} (90 Minutes)", Yes=2.0, No=1.8) for n in other)
    bets.append(bet("Most Total Shots", Home=1.7, Draw=8, Away=2.9))
    publish(tmp_path, monkeypatch, {1: page(1, 1, fixture(*bets))})
    assert not read()


@pytest.mark.parametrize("change", ["partial", "no_team", "duplicate", "suspended", "period", "handicap", "line"])
def test_shots_must_be_a_complete_unmodified_three_way_selection(tmp_path, monkeypatch, change):
    market = bet("Most Total Shots (90 Minutes)", Home=1.3, Draw=11.0, Away=3.1)
    outcomes = market["values"]
    if change == "partial":
        outcomes.pop(1)
    if change == "no_team":
        outcomes[1]["value"] = "Neither"
    if change == "duplicate":
        outcomes.append(dict(value="1", odd="1.30"))
    if change == "suspended":
        outcomes[1]["suspended"] = True
    if change == "period":
        market["period"] = "1st Half"
    if change == "handicap":
        outcomes[0]["handicap"] = "-1"
    if change == "line":
        market["line"] = "2"
    publish(tmp_path, monkeypatch, {1: page(1, 1, fixture(market))})
    assert not read()
