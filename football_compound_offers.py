"""API-Football pre-match combinations. Observation only; never used in selection."""

from contextlib import closing
from datetime import timedelta
import json
import logging
from statistics import median

import football_compound_publication as projection
from football_form_comparison import _open, _path


DB = "football_compound_offers.db"
_APP = 0x4242434F
_DDL = """CREATE TABLE offers (
    fixture_id INTEGER NOT NULL, kickoff TEXT NOT NULL, market TEXT NOT NULL,
    league_id INTEGER NOT NULL, home_id INTEGER NOT NULL, away_id INTEGER NOT NULL,
    version TEXT NOT NULL, scope TEXT NOT NULL, modeled_at TEXT NOT NULL,
    probability REAL NOT NULL, recorded_at TEXT NOT NULL, books TEXT NOT NULL,
    PRIMARY KEY(fixture_id, kickoff, market, modeled_at)
) WITHOUT ROWID"""


def _schema(conn, create=False):
    app = conn.execute("PRAGMA application_id").fetchone()[0]
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    ddl = conn.execute("SELECT sql FROM sqlite_master LIMIT 2").fetchall()
    if create and (app, version) == (0, 0) and not ddl:
        conn.execute(_DDL)
        conn.execute(f"PRAGMA application_id={_APP}")
        conn.execute("PRAGMA user_version=1")
    elif (app, version) != (_APP, 1) or ddl != [(_DDL,)]:
        raise ValueError("unexpected compound offers schema")


def _valid_books(books, modeled, now):
    seen = set()
    if not 1 <= len(books) <= 128:
        return False
    for book, stamp, fetched, price in books:
        observed, receipt = projection._clock(stamp), projection._clock(fetched)
        if (
            not projection._positive(book)
            or book in seen
            or type(price) not in (int, float)
            or not 1 < price <= 1000
            or observed is None
            or receipt is None
            or not modeled <= receipt <= now
            or not now - timedelta(hours=24) < observed <= receipt
        ):
            return False
        seen.add(book)
    return True


def _offer_rows(quotes, now):
    for identifier, books in quotes.books.items():
        offer = quotes[identifier]
        model = quotes.models.get(projection.compound_fixture_identity(offer))
        if not model or not projection._observed_quote(offer, model, now=now):
            continue
        kickoff = model["scheduled_start"]
        if (
            now >= projection._clock(kickoff)
            or not _valid_books(books, projection._clock(model["modeled_at"]), now)
            or median(b[3] for b in books) != offer["odds"]
        ):
            continue
        market = offer["market_key"]
        yield (
            model["fixture_id"],
            kickoff,
            market,
            model["league_id"],
            model["home_id"],
            model["away_id"],
            model["model_version"],
            model["model_scope"],
            model["modeled_at"],
            model["probabilities"][market],
            now.isoformat(),
            json.dumps(books, separators=(",", ":"), allow_nan=False),
        )


def record_offers(folder, quotes, *, now):
    """First complete set per fixture, revision and line; include below-floor prices."""
    rows = list(_offer_rows(quotes, now))
    if not rows:
        return
    with (
        closing(_open(_path(folder / DB, create=True), "rwc", timeout=0.5)) as conn,
        conn,
    ):
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        conn.execute(f"PRAGMA max_page_count={256 * 1024 * 1024 // page_size}")
        conn.execute("BEGIN IMMEDIATE")
        _schema(conn, create=True)
        conn.executemany(
            """INSERT INTO offers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(fixture_id, kickoff, market, modeled_at) DO NOTHING""",
            rows,
        )
        inserted = conn.total_changes
    logging.getLogger(__name__).info(
        "football_compound_offers inserted=%d eligible=%d rejected=%d",
        inserted,
        len(rows),
        len(quotes.books) - len(rows),
    )


HOME = "RESULT_TOTAL_1X_UNDER_4_5"
AWAY = "RESULT_TOTAL_X2_UNDER_4_5"


def _direction(active, season):
    for side, key in ((0, HOME), (2, AWAY)):
        if all(v[side] > max(v[1], v[2 - side]) for v in (active, season)):
            return key
    return None


def _entry(conn, row, key, *, revision=None, as_of=None):
    from decimal import Decimal
    from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS
    from market_consensus import WETTFINDER_FETCH_MAX_AGE, WETTFINDER_QUOTE_MAX_AGE

    if conn is None:
        return "missing", None
    captured, start = map(projection._clock, (row[5], row[4]))
    # The fixture can already have quotes from yesterday's preview. Never
    # use one retrieved before the two model variants had been calculated.
    records = conn.execute(
        """SELECT modeled_at, recorded_at, books, probability FROM offers
           WHERE fixture_id=? AND kickoff=? AND market=? AND league_id=? AND home_id=? AND away_id=?
             AND version=? AND scope=? ORDER BY recorded_at""",
        (row[0], start.isoformat(), key, *row[1:4], *row[6:8]),
    )
    for modeled_at, recorded_at, raw, probability in records:
        if revision is not None and (modeled_at, probability) != revision:
            continue
        modeled, at = map(projection._clock, (modeled_at, recorded_at))
        if at is None or modeled is None or not modeled <= at < start:
            raise ValueError("invalid offer clocks")
        if as_of is not None and at > as_of:
            continue
        books = json.loads(raw)
        if not _valid_books(books, modeled, at):
            raise ValueError("invalid stored book receipts")
        if min(projection._clock(b[2]) for b in books) < captured:
            continue
        _, source, receipt, price = min(
            books,
            key=lambda b: (
                -projection._clock(b[1]).timestamp(),
                -projection._clock(b[2]).timestamp(),
                b[0],
            ),
        )
        floor = Decimal(str(MINIMUM_RECOMMENDED_DECIMAL_ODDS))
        if (
            median(Decimal(str(b[3])) for b in books) < floor
            or Decimal(str(price)) < floor
        ):
            return "floor", None
        fresh = (
            at - projection._clock(source) <= WETTFINDER_QUOTE_MAX_AGE
            and at - projection._clock(receipt) <= WETTFINDER_FETCH_MAX_AGE
        )
        return ("fresh" if fresh else "older"), price
    return "missing", None


def review_under45(folder, *, since):
    """Read only, fixed population, one unit per quoted match. No promotion."""
    from contextlib import ExitStack
    import football_form_comparison as forms
    from challenge_engine import (
        market_outcome,
        market_spec_for_projection,
        CHALLENGE_PREDICTION_VERSION,
    )

    result = {key: dict(selected=0) for key in (HOME, AWAY)}
    with ExitStack() as stack:
        path = _path(folder / "football_form_comparison.db")
        if not path:
            raise FileNotFoundError("missing pre-match pairs")
        splits = stack.enter_context(closing(_open(path, "ro")))
        forms._check_schema(splits)
        pairs = splits.execute(
            """SELECT p.* FROM form_pairs p WHERE p.captured_at>=? AND p.model_scope='same_competition'
               AND p.model_version=? AND NOT EXISTS (
                   SELECT 1 FROM form_pairs other
                   WHERE other.fixture_id=p.fixture_id AND other.kickoff<>p.kickoff
               ) ORDER BY p.fixture_id,p.kickoff""",
            (forms._clock(since), CHALLENGE_PREDICTION_VERSION),
        )
        plans = []
        for row in pairs:
            forms._verify_stored_row(row)
            key = _direction(row[8:11], row[11:14])
            if key:
                plans.append((key, row))
        db = _path(folder / DB)
        offers = stack.enter_context(closing(_open(db, "ro"))) if db else None
        if offers:
            _schema(offers)
        for key, row in plans:
            out = result[key]
            out["selected"] += 1
            status, price = _entry(offers, row, key)
            if price is not None and row[17] is None:
                status, price = "open", None
            if price is None:
                out[status] = out.get(status, 0) + 1
                continue
            won = market_outcome(market_spec_for_projection(key), row[15], row[16])
            group = out.setdefault(status, dict(n=0, hits=0, net=0.0))
            group["n"] += 1
            group["hits"] += int(won)
            group["net"] = round(group["net"] + (price if won else 0) - 1, 8)
    return result
