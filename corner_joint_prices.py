"""Read standalone joint selections from complete pre-match pages only.

No API-Football ID is established for either combination. A descriptive,
unambiguous contract and explicit regulation period are both mandatory.
"""

from datetime import timedelta
import re

from betting_math import BettingMathError, validate_decimal_odds
from market_consensus import (
    EXCLUDED_BOOKMAKERS,
    _COMPOUND_FULL_TIME,
    _compound_available,
    _compound_candidate_binding,
    _compound_native_binding,
    _football_odds_entry_has_shape,
    _normalize,
    _parse_utc,
)


# Known incompatible pre-match IDs in the saved 17 October inventories.
# In particular 55 is Corners 1x2, NOT a SpinBetter group number.
_OTHER_BETS = {1, 24, 25, 45, 55, 56, 57, 58, 77, 85, 125, 126, 127, 130, 131,
               132, 133, 134, 135, 239, 247, 249, 295, 297, 338, 339}
_MARKETS = {
    "match winner & total corners": "GOALS",
    "match result & total corners": "GOALS",
    "match outcome & total corners": "GOALS",
    "spielausgang & gesamtzahl ecken": "GOALS",
    "corners 1x2 & total corners": "CORNERS",
    "corners result & total corners": "CORNERS",
    "corner winner & total corners": "CORNERS",
    "corners winner & total corners": "CORNERS",
    "most corners & total corners": "CORNERS",
    "1, ergebnis & gesamtzahl. eckstösse": "CORNERS",
    "2, ergebnis & gesamtzahl. eckstösse": "CORNERS",
}
_PICK = re.compile(
    r"(home|away|[ws]?[12])(?:\s*[&+/]\s*| (?:and|und) )"
    r"(over|under|über|unter|gü|gu) (9|10)[.,]5(?: corners| ecken)?(?: - (?:yes|ja))?"
)


def _label(name):
    """Only market headings, never selection values, URLs, tokens or raw JSON."""
    if not isinstance(name, str) or not name.isprintable():
        return None
    title = " ".join(name.split())
    if not re.fullmatch(r"[A-Za-zäöüÄÖÜß0-9 ,.+&/()–-]{1,96}", title):
        return None
    text = title.casefold()
    if re.search(r"\d{5}|[a-z0-9]{18}|token|secret|password|api.?key|https?", text):
        return None
    if not re.search(r"corner|ecken|eckstösse", text):
        return None
    if re.search(r"result|winner|outcome|ergebnis|spielausgang|1x2|most corners", text):
        return title if re.search(r"total|gesamt|[&+]| and | und ", text) else None
    return None


def _family(name, bet):
    text = name.casefold()
    for scope in _COMPOUND_FULL_TIME:
        if text.startswith(scope + " "):
            text = text[len(scope) + 1:]
            break
        if text.endswith(f" ({scope})"):
            text = text[:-(len(scope) + 3)]
            break
    else:
        if _normalize(bet.get("period")) not in _COMPOUND_FULL_TIME:
            return None
    return _MARKETS.get(re.sub(r"\s*[&+]\s*| (?:and|und) ", " & ", text))


def _price(levels, bet, value):
    if "id" in bet and (type(bet["id"]) is not int or bet["id"] <= 0 or bet["id"] in _OTHER_BETS):
        return None
    for item in (*levels, bet, value):
        if not _compound_available(item):
            return None
        if any(item.get(k) is not None for k in ("line", "handicap", "total", "spread", "half")):
            return None
        if any(_normalize(item[k]) not in _COMPOUND_FULL_TIME for k in ("scope", "time_period") if k in item):
            return None
        if any(item.get(k, False) is not False for k in (
            "live", "inplay", "extra_time", "include_overtime", "alternate", "alternative",
        )):
            return None
    try:
        price = validate_decimal_odds(value.get("odd"))
    except (BettingMathError, OverflowError):
        return None
    return price if price <= 1000 else None


def _selections(entry, book, headings):
    for bet in book["bets"]:
        title = _label(bet.get("name"))
        if not title:
            continue
        if len(headings) < 16:
            headings.setdefault(title.casefold(), title)
        family = _family(title, bet)
        if not family:
            continue
        for value in bet["values"]:
            match = _PICK.fullmatch(_normalize(value.get("value")))
            if not match:
                continue
            team, direction, line = match.groups()
            side = "HOME" if team == "home" or team.endswith("1") else "AWAY"
            if ("1, " in title and side != "HOME") or ("2, " in title and side != "AWAY"):
                continue
            action = "OVER" if direction in ("over", "über", "gü") else "UNDER"
            key = f"{family}_{side}_{action}_{line}_5"
            yield key, _price((entry, entry["fixture"], book), bet, value)


def capture(entries, receipts, candidates, *, fetched_at, anchors=()):
    """One price per book and exact contract, no merging of component markets."""
    binding = _compound_candidate_binding(candidates, anchors)
    if binding is None:
        return None
    fixture, kickoff, home, away = binding
    fetched = _parse_utc(fetched_at)
    batch = dict(fixture=fixture, home=home, away=away, kickoff=kickoff,
                 fetched=fetched.isoformat() if fetched else None, books=[], candidates=[])
    if not fetched or fetched >= _parse_utc(kickoff) or len(entries) != len(receipts):
        return batch
    headings, latest, names, quotes = {}, {}, {}, {}
    for entry, received in zip(entries, receipts, strict=True):
        if (not _football_odds_entry_has_shape(entry) or entry["fixture"]["id"] != fixture
                or not _compound_native_binding(entry, binding)):
            return batch
        stamp, received = _parse_utc(entry.get("update")), _parse_utc(received)
        if not stamp or not received or not stamp <= received <= fetched:
            return batch
        if received - stamp > timedelta(hours=24):
            continue
        for book in entry["bookmakers"]:
            identifier = book.get("id")
            if type(identifier) is not int or identifier <= 0:
                continue
            name = book.get("name")
            names.setdefault(identifier, set()).add(_normalize(name) if isinstance(name, str) else "")
            latest[identifier] = max(stamp, latest.get(identifier, stamp))
            for key, price in _selections(entry, book, headings):
                token = identifier, key, stamp
                old = quotes.get(token)
                if old:
                    price = price if old[1] == price else None
                quotes[token] = (max(received, old[0]) if old else received, price)
    batch["candidates"] = list(headings.values())
    for (book, market, stamp), (receipt, price) in sorted(quotes.items()):
        if price is None or stamp != latest[book] or len(names[book]) != 1 or names[book] & EXCLUDED_BOOKMAKERS:
            continue
        batch["books"].append((book, market, stamp.isoformat(), receipt.isoformat(), price))
    return batch
