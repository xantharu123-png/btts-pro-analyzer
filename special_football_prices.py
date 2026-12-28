"""Optional prices for four football specials; never part of model selection.

Only explicit regulation-worded contracts on existing, complete fixture
pages. No provider-specific bet number is inferred. A missing book or line
is not an estimate; the ordinary quote workflow is independent of this file.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
import json
from statistics import median

from betting_math import BettingMathError, validate_decimal_odds
from market_consensus import (
    EXCLUDED_BOOKMAKERS,
    WETTFINDER_FETCH_MAX_AGE,
    WETTFINDER_QUOTE_MAX_AGE,
    _COMPOUND_FULL_TIME,
    _compound_available,
    _compound_candidate_binding,
    _compound_native_binding,
    _normalize,
    _parse_utc,
)
from runtime_paths import RUNTIME_STATE_DIR, atomic_write_text

FILENAME = "special_football_prices_v1.json"
_LIMIT = 4 * 1024 * 1024
_BET = {
    "race to 2 goals": "RACE2",
    "race to two goals": "RACE2",
    "first team to score 2 goals": "RACE2",
    "first team to score two goals": "RACE2",
    "most total shots": "SHOTS",
    "total shots 1x2": "SHOTS",
    "total shots - 1x2": "SHOTS",
    "1x2 total shots": "SHOTS",
    "1x2 - total shots": "SHOTS",
}
_THREE_WAY = {
    "RACE2": {"home": "RACE2_HOME", "away": "RACE2_AWAY", "neither": "RACE2_NONE"},
    "SHOTS": {"home": "SHOTS_HOME", "draw": "SHOTS_DRAW", "away": "SHOTS_AWAY"},
}
for _side in ("home", "away"):
    _BET[_side + " team to win at least one half"] = "HALF_WIN_" + _side.upper()
    _BET[_side + " team wins at least one half"] = "HALF_WIN_" + _side.upper()
    _BET[_side + " team to score at least 2 consecutive goals"] = "STREAK2_" + _side.upper()
    _BET[_side + " team to score at least two consecutive goals"] = "STREAK2_" + _side.upper()


def _contract(bet):
    label = _normalize(bet.get("name"))
    for scope in _COMPOUND_FULL_TIME:
        if label.endswith(f" ({scope})"):
            return _BET.get(label[: -(len(scope) + 3)])
        if label.startswith(scope + " "):
            return _BET.get(label[len(scope) + 1 :])
    if _normalize(bet.get("period")) in _COMPOUND_FULL_TIME:
        return _BET.get(label)
    return None


def _positive(v):
    return type(v) is int and v > 0


def _selections(key):
    return tuple(_THREE_WAY[key]) if key in _THREE_WAY else ("yes", "no")


def _unmodified(item):
    # A number supplied separately may describe a handicap or a different line.
    return _compound_available(item) and all(
        item.get(field) is None for field in ("handicap", "line", "total", "spread")
    )


def _offers(key, entry, bookmaker, bet):
    values = {}
    if not all(_compound_available(level) for level in (entry, entry["fixture"], bookmaker)) or not _unmodified(bet):
        return None
    for value in bet["values"]:
        side = _normalize(value.get("value"))
        if key == "SHOTS":
            side = {"1": "home", "x": "draw", "2": "away"}.get(side, side)
        if key == "RACE2" and side == "no team":
            side = "neither"
        if not _unmodified(value) or side in values or side not in _selections(key):
            return None
        try:
            values[side] = validate_decimal_odds(value.get("odd"))
            if values[side] > 1000:
                return None
        except BettingMathError:
            return None
    if set(values) == set(_selections(key)):
        return values
    return None


def capture(entries, receipts, candidates, *, fetched_at, anchors=()):
    """Return the current fixture batch, including empty complete replacements."""
    binding = _compound_candidate_binding(candidates, anchors)
    if binding is None:
        return None
    fixture, kickoff, home, away = binding
    game = dict(
        fixture=fixture, kickoff=kickoff, home=home, away=away, fetched=fetched_at.isoformat(), books=[]
    )
    latest = {}
    book_clocks = {}
    for entry, receipt in zip(entries, receipts, strict=True):
        if entry["fixture"]["id"] != fixture or not _compound_native_binding(entry, binding):
            return game
        stamp = _parse_utc(entry.get("update"))
        if stamp is None or not stamp <= receipt <= fetched_at < _parse_utc(kickoff):
            return game
        if fetched_at - stamp > WETTFINDER_QUOTE_MAX_AGE:
            continue
        for bookmaker in entry["bookmakers"]:
            book = bookmaker.get("id")
            name = _normalize(bookmaker.get("name"))
            if not _positive(book):
                continue
            book_clocks[book] = max(stamp, book_clocks.get(book, stamp))
            if not name or name in EXCLUDED_BOOKMAKERS:
                continue
            for bet in bookmaker["bets"]:
                market = _contract(bet)
                if market is None:
                    continue
                prices = _offers(market, entry, bookmaker, bet)
                old = latest.get((book, market))
                if old is None or stamp > old[0]:
                    latest[book, market] = stamp, receipt, prices
                elif stamp == old[0] and old[2] != prices:
                    latest[book, market] = stamp, receipt, None
    for (book, market), (stamp, receipt, prices) in sorted(latest.items()):
        if prices and stamp == book_clocks[book]:
            game["books"].append([book, market, stamp.isoformat(), receipt.isoformat(), prices])
    return game


def _validate(game):
    if type(game) is not dict or set(game) != {"fixture", "kickoff", "home", "away", "fetched", "books"}:
        raise ValueError("invalid game schema")
    fetched, start = _parse_utc(game["fetched"]), _parse_utc(game["kickoff"])
    if (
        not all(_positive(game[k]) for k in ("fixture", "home", "away"))
        or game["home"] == game["away"]
        or not fetched
        or not start
        or fetched >= start
        or not isinstance(game["books"], list)
        or len(game["books"]) > 512
    ):
        raise ValueError("invalid fixture or clock")
    seen = set()
    for book, market, stamp, receipt, prices in game["books"]:
        observed, received = _parse_utc(stamp), _parse_utc(receipt)
        if (
            not _positive(book)
            or market not in _BET.values()
            or (book, market) in seen
            or not observed
            or not received
            or not observed <= received <= fetched
            or fetched - observed > WETTFINDER_QUOTE_MAX_AGE
            or type(prices) is not dict
            or set(prices) != set(_selections(market))
            or any(type(p) not in (int, float) or not 1 < p <= 1000 for p in prices.values())
        ):
            raise ValueError("invalid book receipt")
        seen.add((book, market))
    return game


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate field")
    return data


@lru_cache(maxsize=2)
def _load(path, fingerprint):
    with path.open("rb") as f:
        raw = f.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        return {}
    doc = json.loads(raw, object_pairs_hook=_unique)
    if (
        type(doc) is not dict
        or set(doc) != {"version", "games"}
        or type(doc["version"]) is not int
        or doc["version"] != 1
        or not isinstance(doc["games"], list)
        or len(doc["games"]) > 1000
    ):
        return {}
    games = {}
    for row in doc["games"]:
        game = _validate(row)
        if game["fixture"] in games:
            return {}
        games[game["fixture"]] = game
    return games


def _read(path):
    try:
        if not path.is_file() or path.is_symlink():
            return {}
        st = path.stat()
        return _load(path, (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size))
    except (OSError, TypeError, ValueError, OverflowError, RecursionError):
        return {}


def publish(folder, batches, *, now):
    path = folder / FILENAME
    records = dict(_read(path))
    for game in batches:
        _validate(game)
        if _parse_utc(game["fetched"]) > now:
            raise ValueError("future special price")
        records[game["fixture"]] = game
    active = [
        game
        for game in records.values()
        if game["books"]
        and _parse_utc(game["fetched"]) <= now < _parse_utc(game["kickoff"])
        and now - _parse_utc(game["fetched"]) <= WETTFINDER_FETCH_MAX_AGE
    ]
    raw = json.dumps({"version": 1, "games": active}, separators=(",", ":"), allow_nan=False)
    if len(active) > 1000 or len(raw) > _LIMIT:
        raise ValueError("special price file too large")
    if active or path.exists():
        atomic_write_text(path, raw)


def _active(game, now):
    start = _parse_utc(game["kickoff"])
    if not _parse_utc(game["fetched"]) <= now < start:
        return
    for _, key, stamp, receipt, prices in game["books"]:
        observed, fetched = _parse_utc(stamp), _parse_utc(receipt)
        remaining = min(
            WETTFINDER_QUOTE_MAX_AGE - (now - observed), WETTFINDER_FETCH_MAX_AGE - (now - fetched)
        )
        if remaining >= timedelta(0):
            # Existing freshness gates include the exact boundary.
            until = min(start - now, max(remaining, timedelta(microseconds=1)))
            yield key, prices, now + until


def next_expiry(*, now: datetime) -> datetime | None:
    """Soonest page invalidation, even when the floor hides every market."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        return None
    games = _read(RUNTIME_STATE_DIR / FILENAME)
    return min((expires for game in games.values() for _, _, expires in _active(game, now)), default=None)


def prices_for(
    fixture_id: int, home_id: int, away_id: int, kickoff: datetime, *, now: datetime
) -> dict[str, float]:
    if (
        not all(_positive(k) for k in (fixture_id, home_id, away_id))
        or any(not isinstance(t, datetime) or t.tzinfo is None for t in (kickoff, now))
        or now >= kickoff
    ):
        return {}
    game = _read(RUNTIME_STATE_DIR / FILENAME).get(fixture_id)
    if (
        not game
        or (game["home"], game["away"]) != (home_id, away_id)
        or _parse_utc(game["kickoff"]) != kickoff
        or _parse_utc(game["fetched"]) > now
    ):
        return {}
    groups = {}
    for key, prices, _ in _active(game, now):
        if key in _THREE_WAY:
            for side, name in _THREE_WAY[key].items():
                groups.setdefault(name, []).append(Decimal(str(prices[side])))
        else:
            groups.setdefault(key, []).append(Decimal(str(prices["yes"])))
    return {key: float(median(points)) for key, points in groups.items()}
