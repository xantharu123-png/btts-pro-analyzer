"""Offline contract examples, not evidence of provider coverage."""

from datetime import datetime, timedelta

import pytest

from corner_joint_prices import capture
from tests.test_football_quote_pagination import NOW, START, candidate, entry


GOALS = "Match Result & Total Corners (90 Minutes)"
CORNERS = "Corners 1X2 + Total Corners"


def quote(label=GOALS, value="Home/Under 9.5", odd="1.19", **fields):
    return dict(name=label, values=[dict(value=value, odd=odd)], **fields)


def row(*bets, **fields):
    data = entry(**fields)
    data["bookmakers"][0]["bets"].extend(bets)
    return data


def read(*rows, receipts=None, at=NOW):
    if receipts is None:
        receipts = [at] * len(rows)
    return capture(rows, receipts, [candidate()], fetched_at=at)


def test_exact_joint_prices_keep_venue_type_line_book_and_pre_floor_value():
    previous = NOW - timedelta(hours=24)
    result = read(
        row(quote(), updated=previous),
        row(quote(CORNERS, "Away and Over 10,5", "2.35", period="Full Time"), book=2),
    )
    assert result["fixture"] == 42 and (result["home"], result["away"]) == (421, 422)
    assert result["kickoff"] == START and result["fetched"] == NOW.isoformat()
    assert result["books"] == [
        (1, "GOALS_HOME_UNDER_9_5", previous.isoformat(), NOW.isoformat(), 1.19),
        (2, "CORNERS_AWAY_OVER_10_5", NOW.isoformat(), NOW.isoformat(), 2.35),
    ]


def test_slash_joint_titles_preserve_two_distinct_contracts_and_conflicts():
    goals = quote("Match Result/Total Corners (90 Minutes)", odd="2.05")
    corners = quote("Corners 1X2/Total Corners", "Away+Over 10.5", "2.30", period="Full Time")
    result = read(row(goals, corners))
    assert {key: price for _, key, _, _, price in result["books"]} == {
        "GOALS_HOME_UNDER_9_5": 2.05, "CORNERS_AWAY_OVER_10_5": 2.30,
    }
    assert not read(row(quote(), goals))["books"]
    assert not read(row(dict(corners, period="First Half")))["books"]


@pytest.mark.parametrize("wrong_id", [8, 12, 24, 25, 45, 55, 186, 223])
def test_known_individual_and_unrelated_ids_cannot_be_relabelled_as_corner_combos(wrong_id):
    assert not read(row(
        quote("Match Result/Total Corners (90 Minutes)", id=wrong_id),
        quote("Full Time Corners 1X2/Total Corners", id=wrong_id),
    ))["books"]


def test_single_markets_and_ambiguous_results_never_form_joint_price():
    data = row(
        quote("Match Winner", "Home", id=1),
        quote("Corners 1x2", "Home", id=55),
        quote("Corners Over Under", "Over 10.5", id=45),
        quote("Result/Total Goals", id=25),
        quote("Result + Total Corners (90 Minutes)"),
        quote(CORNERS),
        quote("First Half Match Result & Total Corners"),
    )
    result = read(data)
    assert not result["books"] and CORNERS in result["candidates"]
    assert "Corners Over Under" not in result["candidates"]


def test_recorded_german_headings_are_distinct_and_require_explicit_scope():
    # Fulham against Arsenal, 28 December. Label examples, NOT API IDs.
    goal = "Spielausgang + Gesamtzahl Ecken"
    home = "1, Ergebnis + Gesamtzahl. Eckstöße"
    away = "2, Ergebnis + Gesamtzahl. Eckstöße"
    bets = [
        quote(goal, "S1 Und GU 9.5 - Ja", "13"),
        quote(home, "S1 Und GU 9.5 - Ja", "6.2"),
        quote(away, "S2 Und GÜ 9.5 - Ja", "2.6"),
        quote(home, "S1 Und GU 9.5 - Nein", "1.09"),
        quote(away, "S1 Und GÜ 9.5 - Ja", "2.9"),
    ]
    assert not read(row(*bets))["books"]
    assert not read(row(quote("Full Time " + away, "S1 Und GÜ 9.5 - Ja")))["books"]
    result = read(row(*(dict(b, period="Full Time") for b in bets)))
    assert {key: price for _, key, _, _, price in result["books"]} == {
        "GOALS_HOME_UNDER_9_5": 13.0,
        "CORNERS_HOME_UNDER_9_5": 6.2,
        "CORNERS_AWAY_OVER_9_5": 2.6,
    }


@pytest.mark.parametrize("value", [
    "Away/Over 8.5", "Draw/Over 9.5", "X2 + Under 9.5", "Home/Under 9.5 goals",
    "Away or Over 10.5", "Home/Under 9.5 - No", "Home/Under 9.5 (First Half)",
])
def test_exact_selection_only(value):
    assert not read(row(quote(value=value)))["books"]


@pytest.mark.parametrize("level,field,value", [
    ("entry", "period", "First Half"), ("fixture", "date", NOW.isoformat()),
    ("book", "id", True), ("book", "blocked", True), ("book", "name", "N/A"),
    ("bet", "period", "2nd half"), ("bet", "handicap", 0),
    ("bet", "alternate", True), ("value", "include_overtime", True),
    ("value", "scope", "first half"),
    ("bet", "id", 45), ("value", "line", 10.5), ("value", "period", "Extra Time"),
    ("value", "odd", "nan"), ("value", "odd", "1.00"), ("value", "suspended", True),
])
def test_ambiguous_or_invalid(level, field, value):
    market = quote()
    raw = row(market)
    parts = dict(entry=raw, fixture=raw["fixture"], book=raw["bookmakers"][0],
                 bet=market, value=market["values"][0])
    parts[level][field] = value
    assert not read(raw)["books"]


def test_no_cross_fixture_price_or_receipt_repair():
    raw = row(quote())
    assert capture([raw], [NOW], [], fetched_at=NOW) is None
    assert not read(raw, row(quote(), fixture=43))["books"]
    assert not read(raw, receipts=[])["books"]
    assert not read(raw, receipts=[NOW - timedelta(seconds=1)])["books"]
    assert not read(raw, at=datetime.fromisoformat(START))["books"]
    assert not read(raw, at=NOW.replace(tzinfo=None))["books"]
    assert not read(row(quote(), updated=NOW - timedelta(hours=24, seconds=1)))["books"]
    raw["teams"] = dict(home=dict(id=422), away=dict(id=421))
    assert not read(raw)["books"]
    assert not read(row(quote()), dict(fixture=raw["fixture"], update=NOW.isoformat()))["books"]


def test_same_clock_conflict_invalidates_only_affected_book_market():
    good = row(quote(), book=2)
    first = row(quote())
    assert read(first, row(quote(odd="1.20")), good)["books"] == read(good)["books"]
    assert read(first, row(quote(), name="Other"), good)["books"] == read(good)["books"]
    assert read(first, first)["books"] == read(first)["books"]
    assert not read(row(quote(), updated=NOW - timedelta(minutes=1)), row())["books"]


def test_only_bounded_unique_safe_market_names_in_diagnostics():
    bets = [quote("Match Result & Corners / secret@example.com"), quote(CORNERS), quote(CORNERS)]
    bets.extend(quote(f"Match Winner & Total Corners Variant {i}") for i in range(25))
    result = read(row(*bets))
    assert not result["books"]
    assert len(set(result["candidates"])) == len(result["candidates"]) == 16
    assert all("secret" not in name and "1.19" not in name for name in result["candidates"])
