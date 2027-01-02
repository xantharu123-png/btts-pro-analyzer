"""Exact, once-observed prices for paper chains only. Never a live execution quote."""
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
import json
import sqlite3

import daily_accumulator_receipts as ledger

# v3 identities. Never infer equivalence from similar labels, numbers, or regional variants.
_FEEDS = dict(football="api-football", basketball="api-sports-basketball", ice_hockey="api-sports-ice_hockey",
              handball="api-handball", volleyball="api-sports-volleyball", esports="oddspapi", tennis="odds-api")
# ID and exact label verified per API-Sports feed; the numbers are NOT global.
_REGISTER = {
    "football": {"8":"bet365", "11":"1xbet", "4":"pinnacle", "7":"williamhill", "32":"betano",
                 "36":"betvictor", "5":"sbo", "3":"betfair", "2":"marathonbet"},
    "basketball": {"4":"bet365", "3":"1xbet", "12":"pinnacle", "26":"williamhill", "31":"betano",
                   "34":"betvictor", "13":"sbo", "9":"betfair", "2":"marathonbet"},
    "ice_hockey": {"3":"bet365", "8":"1xbet", "7":"pinnacle", "22":"williamhill", "26":"betano",
                   "29":"betvictor", "15":"sbo", "5":"betfair", "20":"marathonbet"},
}
_BRANDS = set(_REGISTER["football"].values())
_ALIASES = {"william hill":"williamhill", "marathon bet":"marathonbet"}


def _brand(sport, raw, label):
    feed, _, key = raw.partition(":")
    if not key.strip() or feed != _FEEDS.get(sport) or not label.strip():
        return None
    name = label.strip().casefold()
    brand = _ALIASES.get(name, name)
    if sport == "ice_hockey":
        brand = {"pncl":"pinnacle", "marathon":"marathonbet"}.get(name, brand)
    if sport == "handball":
        if key != label:
            return None
    elif sport in {"esports", "tennis"}:
        if key != brand:
            return raw
    elif not key.isdecimal() or int(key) < 1:
        return None
    elif sport in _REGISTER and _REGISTER[sport].get(key) != brand:
        return raw
    return "book:" + brand if brand in _BRANDS else raw


def valid_price(leg, book, point, decision):
    try:
        seen, fetched = ledger._clock(point["observed_at"]), ledger._clock(point["fetched_at"])
        return (point["clock"] in ("provider", "retrieval")
                and (point["clock"] != "retrieval" or seen == fetched)
                and _brand(leg["sport"], point["bookmaker_id"], point["bookmaker"]) == book
                and ledger._number(point["odds"]) and point["odds"] >= 1.20
                and seen <= fetched <= decision < ledger._clock(leg["starts_at"])
                and ledger._clock(leg["modeled_at"]) <= fetched)
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
        return False


def cluster(legs, now):
    """Match exact provider identities; ambiguous cross-feed mappings never qualify."""
    names, ids, candidates = defaultdict(set), defaultdict(set), []
    for leg in legs:
        for raw, offer in leg["offers"].items():
            name = offer["bookmaker"]
            names[raw].add(name.strip().casefold())
            book = _brand(leg["sport"], raw, name)
            if book:
                ids[leg["sport"], book].add(raw)
                point = dict(offer, bookmaker_id=raw)
                if valid_price(leg, book, point, now):
                    candidates.append((leg, book, raw, point))
    pool = {}
    for leg, book, raw, point in candidates:
        if len(names[raw]) == 1 and len(ids[leg["sport"], book]) == 1:
            row = pool.setdefault(leg["forecast_id"], dict(leg, offers={}))
            row["offers"][book] = point
    return list(pool.values())


def exact_offers(quote, now):
    """Only original, side-specific prices. Ignore synthetic medians or derived lines."""
    from daily_accumulator_prices import point_fetch
    from market_consensus import ESPORTS_PRICE_SOURCE, OBSERVATION_SOURCES, esports_provider_update_at

    if not quote or ledger._clock(quote.fetched_at) > now:
        return {}
    parts = {part["bookmaker_id"]: part for part in quote.native_market_partitions}
    offers = {}
    for point in quote.points:
        book = point.bookmaker_id
        if not book or not point.bookmaker:
            continue
        if quote.source in OBSERVATION_SOURCES:
            part = parts.get(book)
            if not part or part.get("invalid_update"):
                continue
            fetched = part["fetched_at"]
            observed = part.get("provider_updated_at") or esports_provider_update_at(quote, point)
            if quote.source == ESPORTS_PRICE_SOURCE and not observed:
                continue  # OddsPapi mandates a side-specific, nonfuture change time.
        else:
            fetched = point_fetch(quote, point)
            observed = point.observed_at
            if not fetched or not observed:
                continue
        offers[book] = dict(odds=point.odds, bookmaker=point.bookmaker, observed_at=observed or fetched,
                            fetched_at=fetched, clock="provider" if observed else "retrieval")
    return offers


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()).hexdigest()





def retain(path, day, now, legs):
    """Keep the first eligible point per *exact* model and native book, before kickoff.

    A later lower price cannot replace it. A new decision, opponent, market,
    start or model cannot inherit it. No odds are attached to public signals.
    """
    if not legs:
        return
    wall = ledger._now()
    if now > wall or not ledger._capture_day_matches(day, ledger.CHAIN_POLICY, ledger.CHAIN_ARM, now, wall):
        raise ValueError("nonprospective price collection")
    with closing(sqlite3.connect(path, timeout=.5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(ledger._TABLE)
        db.execute("""CREATE TABLE IF NOT EXISTS chain_first_prices(
            day TEXT, policy TEXT, identity TEXT, book TEXT, payload TEXT, digest TEXT,
            PRIMARY KEY(day,policy,identity,book)) WITHOUT ROWID""")
        for leg in legs:
            if ledger._clock(leg["starts_at"]) <= wall:
                continue
            key = (day.isoformat(), ledger.CHAIN_POLICY, _digest(ledger._bound_leg(leg)))
            for raw, offer in leg["offers"].items():
                canonical = _brand(leg["sport"], raw, offer["bookmaker"])
                if canonical and valid_price(leg, canonical, dict(offer, bookmaker_id=raw), now):
                    payload = json.dumps(offer, sort_keys=True, allow_nan=False)
                    digest = _digest((*key, raw, payload))
                    db.execute("INSERT OR IGNORE INTO chain_first_prices VALUES(?,?,?,?,?,?)",
                               (*key, raw, payload, digest))
            current = leg["offers"]
            for raw, payload, digest in db.execute(
                    "SELECT book,payload,digest FROM chain_first_prices WHERE day=? AND policy=? AND identity=?", key):
                if digest != _digest((*key, raw, payload)):
                    current.pop(raw, None)
                    continue
                offer = json.loads(payload)
                if raw in current and current[raw]["bookmaker"].casefold() != offer["bookmaker"].casefold():
                    current.pop(raw)
                    continue
                current[raw] = offer
