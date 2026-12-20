"""Tennis shadow store — the same discipline as the football shadow bets.

Every daily prediction lands here BEFORE the match, with model
probabilities, gate results and (once entered) N1Bet prices.  After
the match we settle: result, RET flag, and CLV once the closing price
is known. Model outputs stay frozen; factual schedule metadata and
timestamped prices are appended to preserve the audit trail.

Settlement of retirements follows a configurable rule
(``RETIREMENT_RULE``): bookmakers differ ('ball served', '1 set',
'match completed').  We store the RET flag and settle under the
configured rule; the N1Bet T&Cs must be confirmed before real money.
"""

from __future__ import annotations

import json
import math
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .prediction_revisions import (
    REVISION_SCHEMA, append_revision, freeze_legacy_baseline, read_latest_predictions, utc_epoch,
)
from .settlement_policy import RETIREMENT_RULE, match_winner_status, unit_return

from price_ledger import (
    PriceLedger,
    PriceLedgerError,
    PriceLedgerIntegrityError,
    PriceQuote,
)

DB_PATH = Path(__file__).resolve().parent / "data" / "tennis_shadow.db"

# ASSUMPTION — verify against N1Bet T&Cs before real-money bets.
# Options: 'ball_served' | 'one_set' | 'match_completed'
CLOSING_WINDOW_SECONDS = 60 * 60
TENNIS_MODEL_VERSION = "elo-serve-platt-v3"
TENNIS_POLICY_VERSION = "risk-ev-haircut-min-odds-v4"


class FixtureNotRefreshable(ValueError):
    """The latest observed fixture state forbids a model append."""


class FixtureIdentityConflict(ValueError):
    """A provider event now names a different pair; never rewrite its history."""


_EXPECTED_UNSET = object()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_utc REAL NOT NULL,
    match_date TEXT NOT NULL,
    provider_event_id TEXT,
    scheduled_start_utc TEXT,
    fixture_source TEXT,
    tour TEXT NOT NULL,
    tournament TEXT,
    surface TEXT,
    best_of INTEGER,
    player_a TEXT NOT NULL,
    player_b TEXT NOT NULL,
    p_raw REAL,
    p_cal REAL,
    markets_json TEXT,
    gates_json TEXT,
    verdict TEXT,
    recommended_side TEXT,
    recommended_edge REAL,
    odds_a REAL,
    odds_b REAL,
    price_checked_utc REAL,
    entry_quote_id_a INTEGER,
    entry_quote_id_b INTEGER,
    settled INTEGER DEFAULT 0,
    actual_winner TEXT,
    ret_flag INTEGER DEFAULT 0,
    ret_set INTEGER,
    termination TEXT,
    result_observed_at TEXT,
    player_a_sets INTEGER,
    player_b_sets INTEGER,
    closing_odds_a REAL,
    closing_odds_b REAL,
    closing_checked_utc REAL,
    closing_quote_id_a INTEGER,
    closing_quote_id_b INTEGER,
    pnl REAL,
    model_version TEXT,
    policy_version TEXT
);
CREATE TABLE IF NOT EXISTS side_bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_utc REAL NOT NULL,
    prediction_id INTEGER NOT NULL,
    market TEXT NOT NULL,          -- over_2_5_sets | under_2_5_sets | set_a_2_0 | set_b_2_0
    model_p REAL NOT NULL,
    odds REAL NOT NULL,
    edge REAL NOT NULL,
    entry_quote_id INTEGER,
    closing_odds REAL,
    closing_checked_utc REAL,
    closing_quote_id INTEGER,
    settled INTEGER DEFAULT 0,
    result TEXT,                   -- '2:0' | '2:1' | '1:2' | '0:2' | 'ret'
    won INTEGER,
    pnl REAL,
    policy_version TEXT
);
CREATE TABLE IF NOT EXISTS fixture_status_observations (
    fixture_source TEXT NOT NULL,
    provider_event_id TEXT NOT NULL,
    observed_utc REAL NOT NULL,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY(fixture_source, provider_event_id, observed_utc)
);
CREATE INDEX IF NOT EXISTS tennis_fixture_status_latest
    ON fixture_status_observations(
        fixture_source, provider_event_id, observed_utc DESC
    );
CREATE TRIGGER IF NOT EXISTS tennis_fixture_status_append_only_update
BEFORE UPDATE ON fixture_status_observations
BEGIN
    SELECT RAISE(ABORT, 'fixture status observations are append-only');
END;
CREATE TRIGGER IF NOT EXISTS tennis_fixture_status_append_only_delete
BEFORE DELETE ON fixture_status_observations
BEGIN
    SELECT RAISE(ABORT, 'fixture status observations are append-only');
END;
"""

_CLOSING_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS tennis_closing_prices_frozen
BEFORE UPDATE OF closing_odds_a, closing_odds_b, closing_checked_utc,
                 closing_quote_id_a, closing_quote_id_b
ON predictions
WHEN OLD.closing_quote_id_a IS NOT NULL OR OLD.closing_quote_id_b IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'tennis closing prices are frozen');
END;
CREATE TRIGGER IF NOT EXISTS tennis_side_closing_price_frozen
BEFORE UPDATE OF closing_odds, closing_checked_utc, closing_quote_id
ON side_bets
WHEN OLD.closing_quote_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'tennis side closing price is frozen');
END;
"""

_PREDICTION_MIGRATIONS = {
    "provider_event_id": "TEXT",
    "scheduled_start_utc": "TEXT",
    "fixture_source": "TEXT",
    "price_checked_utc": "REAL",
    "entry_quote_id_a": "INTEGER",
    "entry_quote_id_b": "INTEGER",
    "closing_checked_utc": "REAL",
    "closing_quote_id_a": "INTEGER",
    "closing_quote_id_b": "INTEGER",
    "termination": "TEXT",
    "result_observed_at": "TEXT",
    "player_a_sets": "INTEGER",
    "player_b_sets": "INTEGER",
    "model_version": "TEXT",
    "policy_version": "TEXT",
    "match_duration_minutes": "INTEGER",
    "settlement_status": "TEXT",
}
_SIDE_BET_MIGRATIONS = {
    "closing_odds": "REAL",
    "closing_checked_utc": "REAL",
    "entry_quote_id": "INTEGER",
    "closing_quote_id": "INTEGER",
    "policy_version": "TEXT",
}

# set markets offered in the UI; distributions calibration-tested on
# 9.6k ATP matches (RMS 3.7-4.7% in the betting region).  Game totals
# and game handicaps are NOT offered: the calibration test shows a
# systematic 5-10pp bias that bookmaker lines exploit.
SIDE_MARKETS = {
    "over_2_5_sets": {
        "label": "Über 2,5 Sätze",
        "wins_on": ("2:1", "1:2"),
    },
    "under_2_5_sets": {
        "label": "Unter 2,5 Sätze",
        "wins_on": ("2:0", "0:2"),
    },
    "set_a_2_0": {
        "label": "Satz-Handicap A −1,5 (2:0)",
        "wins_on": ("2:0",),
    },
    "set_b_2_0": {
        "label": "Satz-Handicap B −1,5 (0:2)",
        "wins_on": ("0:2",),
    },
}
_SIDE_SET_RESULTS = ("2:0", "2:1", "1:2", "0:2", "ret")


def _capture_datetime(value: Optional[float]) -> datetime:
    captured = time.time() if value is None else float(value)
    if not math.isfinite(captured):
        raise ValueError("price capture time must be finite")
    return datetime.fromtimestamp(captured, timezone.utc)


def _prediction_price_context(
    prediction_id: int,
) -> dict[str, str]:
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT provider_event_id, scheduled_start_utc, fixture_source,
                   tour, tournament, player_a, player_b, settled
            FROM predictions WHERE id=?
            """,
            (prediction_id,),
        ).fetchone()
    if row is None:
        raise KeyError(f"prediction {prediction_id} not found")
    if row["settled"]:
        raise ValueError("settled prediction cannot receive a price")
    if not row["scheduled_start_utc"]:
        raise ValueError("verified scheduled start is required for price evidence")
    return {
        "event_id": str(
            row["provider_event_id"] or f"tennis-prediction-{prediction_id}"
        ),
        "event_name": f"{row['player_a']} vs {row['player_b']}",
        "scheduled_start": str(row["scheduled_start_utc"]),
        "tour": str(row["tour"] or ""),
        "tournament": str(row["tournament"] or ""),
        "fixture_source": str(row["fixture_source"] or ""),
        "player_a": str(row["player_a"]),
        "player_b": str(row["player_b"]),
    }


def _append_price_quotes(
    quotes: list[PriceQuote],
    *,
    recorded_at: datetime,
) -> list[int]:
    try:
        observations = PriceLedger(DB_PATH).append_many(
            quotes,
            now=recorded_at,
        )
    except (PriceLedgerError, PriceLedgerIntegrityError) as exc:
        raise ValueError(str(exc)) from exc
    return [observation.id for observation in observations]


def record_entry_prices(
    prediction_id: int,
    odds_a: float,
    odds_b: float,
    *,
    captured_utc: Optional[float] = None,
) -> tuple[int, int]:
    """Append both N1Bet match-winner prices before updating the current pointer."""
    if (
        not math.isfinite(odds_a)
        or not math.isfinite(odds_b)
        or odds_a <= 1.0
        or odds_b <= 1.0
    ):
        raise ValueError("entry odds must be greater than 1.0")
    captured = _capture_datetime(captured_utc)
    context = _prediction_price_context(prediction_id)
    start = _scheduled_start_epoch(context["scheduled_start"])
    if captured.timestamp() > start:
        raise ValueError("entry price cannot be captured after scheduled start")
    common = {
        "sport": "TENNIS",
        "event_id": context["event_id"],
        "event_name": context["event_name"],
        "scheduled_start": context["scheduled_start"],
        "market_key": "MATCH_WINNER",
        "market_name": "Match winner",
        "phase": "ENTRY",
        "source": "MANUAL",
        "captured_at": captured,
        "model_ref": TENNIS_POLICY_VERSION,
        "metadata": {
            "prediction_id": prediction_id,
            "tour": context["tour"],
            "tournament": context["tournament"],
            "fixture_source": context["fixture_source"],
        },
    }
    observation_ids = _append_price_quotes(
        [
            PriceQuote(
                **common,
                selection_key="A",
                selection_name=context["player_a"],
                decimal_odds=odds_a,
            ),
            PriceQuote(
                **common,
                selection_key="B",
                selection_name=context["player_b"],
                decimal_odds=odds_b,
            ),
        ],
        recorded_at=datetime.now(timezone.utc),
    )
    with _connect() as conn:
        conn.execute(
            """
            UPDATE predictions
            SET odds_a=?, odds_b=?, price_checked_utc=?,
                entry_quote_id_a=?, entry_quote_id_b=?
            WHERE id=?
            """,
            (
                odds_a,
                odds_b,
                captured.timestamp(),
                observation_ids[0],
                observation_ids[1],
                prediction_id,
            ),
        )
    return observation_ids[0], observation_ids[1]


def store_side_bet(prediction_id: int, market: str, model_p: float,
                   odds: float, edge: float) -> int:
    """Track one side-market bet (price checked in the UI)."""
    if market not in SIDE_MARKETS:
        raise ValueError(f"unknown side market {market!r}")
    if not math.isfinite(odds) or odds <= 1.0:
        raise ValueError("entry odds must be greater than 1.0")
    captured = datetime.now(timezone.utc)
    context = _prediction_price_context(prediction_id)
    observation_id = _append_price_quotes(
        [
            PriceQuote(
                sport="TENNIS",
                event_id=context["event_id"],
                event_name=context["event_name"],
                scheduled_start=context["scheduled_start"],
                market_key=market,
                market_name=SIDE_MARKETS[market]["label"],
                selection_key=market,
                selection_name=SIDE_MARKETS[market]["label"],
                decimal_odds=odds,
                phase="ENTRY",
                source="MANUAL",
                captured_at=captured,
                model_ref=TENNIS_POLICY_VERSION,
                metadata={
                    "prediction_id": prediction_id,
                    "tour": context["tour"],
                    "tournament": context["tournament"],
                },
            )
        ],
        recorded_at=captured,
    )[0]
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO side_bets (created_utc, prediction_id, market, model_p, "
            "odds, edge, entry_quote_id, policy_version) VALUES (?,?,?,?,?,?,?,?)",
            (
                captured.timestamp(),
                prediction_id,
                market,
                model_p,
                odds,
                edge,
                observation_id,
                TENNIS_POLICY_VERSION,
            ),
        )
        return int(cur.lastrowid)


def side_bets_for(prediction_ids: List[int]) -> List[Dict]:
    if not prediction_ids:
        return []
    marks = ",".join("?" * len(prediction_ids))
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"SELECT * FROM side_bets WHERE prediction_id IN ({marks}) "
            "AND policy_version=? ORDER BY id",
            [*prediction_ids, TENNIS_POLICY_VERSION],
        ).fetchall()
    return [dict(r) for r in rows]


def open_side_bets() -> List[Dict]:
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT s.*, p.player_a, p.player_b, p.match_date, p.tournament, p.tour
            FROM side_bets s JOIN predictions p ON p.id = s.prediction_id
            WHERE s.settled = 0
            ORDER BY p.match_date
            """
        ).fetchall()
    return [dict(r) for r in rows]


def settle_side_bet(
    bet_id: int,
    result: str,
    closing_odds: Optional[float] = None,
) -> None:
    """Settle from the set score ('2:0'/'2:1'/'1:2'/'0:2') or 'ret'.

    Conservative rule: ANY retirement voids set markets (bookmaker rules
    differ; void can never cost us a fake win or a fake loss).
    """
    if result not in _SIDE_SET_RESULTS:
        raise ValueError("settlement requires a completed Best-of-3 set score or retirement")
    if closing_odds is not None:
        raise ValueError("record closing odds before settlement with record_side_closing_price")
    with _connect() as conn:
        row = conn.execute(
            "SELECT s.market, s.odds, s.settled, s.result, p.best_of FROM side_bets s "
            "JOIN predictions p ON p.id=s.prediction_id WHERE s.id=?", (bet_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"side bet {bet_id} not found")
        market, odds, settled, previous, best_of = row
        if settled:
            if previous == result:
                return  # duplicate delivery of the same terminal fact
            raise ValueError("side bet is already settled")
        if type(best_of) is not int or best_of != 3:
            raise ValueError("side bet requires a stored Best-of-3 prediction")
        if not _write_side_settlement(conn, bet_id, market, odds, result):
            raise ValueError("side bet is already settled")


def _write_side_settlement(conn, bet_id, market, odds, result):
    if market not in SIDE_MARKETS or result not in _SIDE_SET_RESULTS:
        raise ValueError("unsupported tennis set market or result")
    if type(odds) not in (int, float) or not math.isfinite(odds) or odds <= 1.0:
        raise ValueError("invalid stored set market odds")
    if result == "ret":
        won, pnl = None, 0.0
    else:
        won = int(result in SIDE_MARKETS[market]["wins_on"])
        pnl = odds - 1.0 if won else -1.0
    return conn.execute(
        "UPDATE side_bets SET settled=1, result=?, won=?, pnl=? WHERE id=? AND settled=0",
        (result, won, pnl, bet_id),
    ).rowcount


def _read_set_result_from_parent(row, *, as_of):
    """Repair only a genuinely joined and time-bound terminal observation."""
    source, native_id = row['fixture_source'], row['provider_event_id']
    if (not isinstance(source, str) or source.strip().lower() not in {'espn', 'sofascore', 'sportstatsapi'}
            or not isinstance(native_id, str) or not native_id.strip() or row['best_of'] != 3
            or not row['scheduled_start_utc'] or not row['result_observed_at']
            or not row['player_a'] or not row['player_b'] or row['player_a'] == row['player_b']):
        return None
    try:
        observed = datetime.fromisoformat(_result_observation_iso(row['result_observed_at']))
        start = datetime.fromisoformat(_result_observation_iso(row['scheduled_start_utc']))
        modeled, tracked = row['created_utc'], row['side_created_utc']
        if (any(type(value) not in (int, float) or not math.isfinite(value) for value in (modeled, tracked))
                or not modeled <= tracked < start.timestamp() or not start <= observed <= as_of):
            return None
        ended = row['termination']
        winner = row['actual_winner']
        a, b = row['player_a_sets'], row['player_b_sets']
        players = row['player_a'], row['player_b']
        if (ended == 'walkover' and row['ret_flag'] == 0 and row['ret_set'] is None
                and winner is None and a is None and b is None):
            return 'ret'
        if ended == 'retirement' and row['ret_flag'] == 1 and (winner is None or winner in players):
            _validated_set_score(a, b, best_of=3, player_a=players[0], player_b=players[1],
                                 actual_winner=winner, retired=True)
            completed = row['ret_set']
            if (completed is not None and (type(completed) is not int or not 0 <= completed < 3)):
                return None
            if a is not None and (completed != a+b or max(a, b) >= 2):
                return None
            return 'ret'
        if (ended == 'normal' and row['ret_flag'] == 0 and row['ret_set'] is None
                and winner in players and a is not None and b is not None):
            _validated_set_score(a, b, best_of=3, player_a=players[0], player_b=players[1],
                                 actual_winner=winner, retired=False)
            return f'{a}:{b}'
    except (TypeError, ValueError, OverflowError):
        pass  # malformed terminal metadata is not evidence for any payout
    return None


def recover_open_side_settlements() -> int:
    """Recover old half-written shadow settlements without a second API request."""
    if not Path(DB_PATH).is_file():
        return 0
    from .fixture_successions import superseded_prediction_ids
    from .forecast_retirements import prediction_is_retired
    now = datetime.now(timezone.utc)
    with closing(_connect()) as conn, conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute('''SELECT p.id, p.fixture_source, p.provider_event_id, p.tour, p.created_utc,
            p.scheduled_start_utc, p.result_observed_at, p.best_of, p.player_a, p.player_b, p.ret_flag,
            p.termination, p.actual_winner, p.player_a_sets, p.player_b_sets, p.ret_set,
            s.id AS side_id, s.created_utc AS side_created_utc, s.market, s.odds
            FROM side_bets s JOIN predictions p ON p.id=s.prediction_id
            WHERE s.settled=0 AND p.settled=1 AND p.best_of=3 AND s.policy_version=?
            AND p.result_observed_at IS NOT NULL AND p.provider_event_id IS NOT NULL
            ORDER BY p.id,s.id''', (TENNIS_POLICY_VERSION,)).fetchall()
        if not rows:
            return 0
        superseded = superseded_prediction_ids(conn, as_of=now)
        recovered = 0
        for row in rows:
            if row['id'] in superseded or prediction_is_retired(dict(row), as_of=now.timestamp()):
                continue
            result = _read_set_result_from_parent(row, as_of=now)
            if result is not None and row['market'] in SIDE_MARKETS:
                recovered += _write_side_settlement(conn, row['side_id'], row['market'], row['odds'], result)
        return recovered


def _scheduled_start_epoch(value: Optional[str]) -> float:
    if not value:
        raise ValueError("scheduled start is missing")
    try:
        start = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("scheduled start is invalid") from exc
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start.astimezone(timezone.utc).timestamp()


def _validate_closing_capture(
    scheduled_start_utc: Optional[str],
    captured_utc: float,
) -> None:
    if not math.isfinite(captured_utc):
        raise ValueError("closing capture time must be finite")
    lead = _scheduled_start_epoch(scheduled_start_utc) - captured_utc
    if lead < 0:
        raise ValueError("closing price cannot be captured after scheduled start")
    if lead > CLOSING_WINDOW_SECONDS:
        raise ValueError("closing price may only be captured in the final 60 minutes")


def record_closing_prices(
    prediction_id: int,
    closing_a: float,
    closing_b: float,
    *,
    captured_utc: Optional[float] = None,
) -> None:
    """Freeze both N1Bet reference prices shortly before scheduled start."""
    if (
        not math.isfinite(closing_a)
        or not math.isfinite(closing_b)
        or closing_a <= 1.0
        or closing_b <= 1.0
    ):
        raise ValueError("closing odds must be greater than 1.0")
    captured_dt = _capture_datetime(captured_utc)
    captured = captured_dt.timestamp()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT scheduled_start_utc, settled, recommended_side,
                   closing_quote_id_a, closing_quote_id_b
            FROM predictions WHERE id=?
            """,
            (prediction_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"prediction {prediction_id} not found")
        scheduled, settled, side, quote_id_a, quote_id_b = row
        if settled:
            raise ValueError("settled prediction cannot receive a closing price")
        if side not in ("A", "B"):
            raise ValueError("closing price requires a released shadow bet")
        if quote_id_a is not None or quote_id_b is not None:
            raise ValueError("closing prices are already frozen")
        _validate_closing_capture(scheduled, captured)
    context = _prediction_price_context(prediction_id)
    common = {
        "sport": "TENNIS",
        "event_id": context["event_id"],
        "event_name": context["event_name"],
        "scheduled_start": context["scheduled_start"],
        "market_key": "MATCH_WINNER",
        "market_name": "Match winner",
        "phase": "CLOSING",
        "source": "MANUAL",
        "captured_at": captured_dt,
        "model_ref": TENNIS_POLICY_VERSION,
        "metadata": {
            "prediction_id": prediction_id,
            "tour": context["tour"],
            "tournament": context["tournament"],
        },
    }
    observation_ids = _append_price_quotes(
        [
            PriceQuote(
                **common,
                selection_key="A",
                selection_name=context["player_a"],
                decimal_odds=closing_a,
            ),
            PriceQuote(
                **common,
                selection_key="B",
                selection_name=context["player_b"],
                decimal_odds=closing_b,
            ),
        ],
        recorded_at=datetime.now(timezone.utc),
    )
    try:
        with _connect() as conn:
            cursor = conn.execute(
                """
                UPDATE predictions SET
                    closing_odds_a=?, closing_odds_b=?, closing_checked_utc=?,
                    closing_quote_id_a=?, closing_quote_id_b=?
                WHERE id=?
                  AND closing_quote_id_a IS NULL
                  AND closing_quote_id_b IS NULL
                """,
                (
                    closing_a,
                    closing_b,
                    captured,
                    observation_ids[0],
                    observation_ids[1],
                    prediction_id,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("closing prices are already frozen")
    except sqlite3.IntegrityError as exc:
        raise ValueError("closing prices are already frozen") from exc


def record_side_closing_price(
    bet_id: int,
    closing_odds: float,
    *,
    captured_utc: Optional[float] = None,
) -> None:
    """Freeze one side-market reference price shortly before start."""
    if not math.isfinite(closing_odds) or closing_odds <= 1.0:
        raise ValueError("closing odds must be greater than 1.0")
    captured_dt = _capture_datetime(captured_utc)
    captured = captured_dt.timestamp()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT p.scheduled_start_utc, s.settled, s.prediction_id,
                   s.market, s.closing_quote_id
            FROM side_bets s
            JOIN predictions p ON p.id=s.prediction_id
            WHERE s.id=?
            """,
            (bet_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"side bet {bet_id} not found")
        scheduled, settled, prediction_id, market, quote_id = row
        if settled:
            raise ValueError("settled side bet cannot receive a closing price")
        if quote_id is not None:
            raise ValueError("closing price is already frozen")
        _validate_closing_capture(scheduled, captured)
    context = _prediction_price_context(prediction_id)
    observation_id = _append_price_quotes(
        [
            PriceQuote(
                sport="TENNIS",
                event_id=context["event_id"],
                event_name=context["event_name"],
                scheduled_start=context["scheduled_start"],
                market_key=market,
                market_name=SIDE_MARKETS[market]["label"],
                selection_key=market,
                selection_name=SIDE_MARKETS[market]["label"],
                decimal_odds=closing_odds,
                phase="CLOSING",
                source="MANUAL",
                captured_at=captured_dt,
                model_ref=TENNIS_POLICY_VERSION,
                metadata={
                    "prediction_id": prediction_id,
                    "side_bet_id": bet_id,
                    "tour": context["tour"],
                    "tournament": context["tournament"],
                },
            )
        ],
        recorded_at=datetime.now(timezone.utc),
    )[0]
    try:
        with _connect() as conn:
            cursor = conn.execute(
                """
                UPDATE side_bets
                SET closing_odds=?, closing_checked_utc=?, closing_quote_id=?
                WHERE id=? AND closing_quote_id IS NULL
                """,
                (closing_odds, captured, observation_id, bet_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("closing price is already frozen")
    except sqlite3.IntegrityError as exc:
        raise ValueError("closing price is already frozen") from exc


def side_bet_summary() -> Dict:
    with _connect() as conn:
        total, settled = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(s.settled),0) FROM side_bets s "
            "JOIN predictions p ON p.id=s.prediction_id "
            "WHERE s.policy_version=? AND p.model_version=?",
            (TENNIS_POLICY_VERSION, TENNIS_MODEL_VERSION),
        ).fetchone()
        row = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(s.pnl),0), AVG(s.pnl) "
            "FROM side_bets s JOIN predictions p ON p.id=s.prediction_id "
            "WHERE s.settled=1 AND s.won IS NOT NULL "
            "AND s.entry_quote_id IS NOT NULL "
            "AND s.policy_version=? AND p.model_version=?",
            (TENNIS_POLICY_VERSION, TENNIS_MODEL_VERSION),
        ).fetchone()
        clv = conn.execute(
            "SELECT COUNT(*), AVG(s.odds / s.closing_odds - 1.0) "
            "FROM side_bets s JOIN predictions p ON p.id=s.prediction_id "
            "WHERE s.settled=1 AND s.odds>1.0 AND s.closing_odds>1.0 "
            "AND s.entry_quote_id IS NOT NULL AND s.closing_quote_id IS NOT NULL "
            "AND s.closing_checked_utc IS NOT NULL "
            "AND s.policy_version=? AND p.model_version=?",
            (TENNIS_POLICY_VERSION, TENNIS_MODEL_VERSION),
        ).fetchone()
    return {
        "side_bets": total,
        "open": total - settled,
        "settled": row[0],
        "units": round(row[1] or 0.0, 2),
        "roi": round(row[2] or 0.0, 4) if row[0] else None,
        "clv_samples": clv[0],
        "clv": round(clv[1], 4) if clv[0] else None,
        "policy_version": TENNIS_POLICY_VERSION,
        "model_version": TENNIS_MODEL_VERSION,
    }


def _connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path if db_path is not None else DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(_SCHEMA)
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(predictions)").fetchall()
    }
    for name, sql_type in _PREDICTION_MIGRATIONS.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE predictions ADD COLUMN {name} {sql_type}")
    side_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(side_bets)").fetchall()
    }
    for name, sql_type in _SIDE_BET_MIGRATIONS.items():
        if name not in side_columns:
            conn.execute(f"ALTER TABLE side_bets ADD COLUMN {name} {sql_type}")
    conn.executescript(_CLOSING_TRIGGERS + REVISION_SCHEMA)
    return conn


def ensure_schema() -> None:
    """Create or migrate the shadow schema before direct read/write access."""
    with _connect():
        pass


_FIXTURE_STATUSES = {"scheduled", "started", "cancelled"}


def _fixture_identity(fixture_source: str, provider_event_id: str) -> tuple[str, str]:
    source = str(fixture_source or "").strip()
    event_id = str(provider_event_id or "").strip()
    if not source or not event_id:
        raise ValueError("fixture status requires native source and event identity")
    return source, event_id


def _fixture_observation_time(observed_at: datetime) -> tuple[float, str]:
    if (
        not isinstance(observed_at, datetime)
        or observed_at.tzinfo is None
        or observed_at.utcoffset() is None
    ):
        raise ValueError("fixture status observation time must be timezone-aware")
    moment = observed_at.astimezone(timezone.utc)
    return moment.timestamp(), moment.isoformat()


def _latest_fixture_status_in_connection(
    conn: sqlite3.Connection,
    fixture_source: str,
    provider_event_id: str,
) -> dict | None:
    row = conn.execute(
        """
        SELECT status, observed_at
        FROM fixture_status_observations
        WHERE fixture_source=? AND provider_event_id=?
        ORDER BY observed_utc DESC
        LIMIT 1
        """,
        (fixture_source, provider_event_id),
    ).fetchone()
    return None if row is None else {"status": row[0], "observed_at": row[1]}


def record_fixture_status(
    *,
    fixture_source: str,
    provider_event_id: str,
    status: str,
    observed_at: datetime,
    db_path: str | Path | None = None,
) -> None:
    """Append one actually received native fixture-status observation."""
    source, event_id = _fixture_identity(fixture_source, provider_event_id)
    if status not in _FIXTURE_STATUSES:
        raise ValueError("fixture status must be scheduled, started, or cancelled")
    observed_utc, observed_text = _fixture_observation_time(observed_at)
    with closing(_connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        same_time = conn.execute(
            """
            SELECT status, observed_at FROM fixture_status_observations
            WHERE fixture_source=? AND provider_event_id=? AND observed_utc=?
            """,
            (source, event_id, observed_utc),
        ).fetchone()
        if same_time is not None and same_time != (status, observed_text):
            raise ValueError("ambiguous equal-time fixture status observations")
        conn.execute(
            """
            INSERT OR IGNORE INTO fixture_status_observations(
                fixture_source, provider_event_id, observed_utc, observed_at, status
            ) VALUES (?,?,?,?,?)
            """,
            (source, event_id, observed_utc, observed_text, status),
        )


def latest_fixture_status(
    *,
    fixture_source: str,
    provider_event_id: str,
    db_path: str | Path | None = None,
) -> dict | None:
    """Read the newest native observation; absence remains unknown."""
    source, event_id = _fixture_identity(fixture_source, provider_event_id)
    path = Path(db_path if db_path is not None else DB_PATH)
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "fixture_status_observations" not in tables:
            return None
        return _latest_fixture_status_in_connection(conn, source, event_id)


def _guard_fixture_refreshable(
    conn: sqlite3.Connection,
    *,
    fixture_source: str | None,
    provider_event_id: str | None,
    scheduled_start_utc: str | None,
    modeled_utc: float,
    appended_utc: float,
    settled: bool,
) -> None:
    if settled:
        raise FixtureNotRefreshable("cannot append a model revision after settlement")
    if scheduled_start_utc and modeled_utc >= utc_epoch(scheduled_start_utc):
        raise FixtureNotRefreshable("tennis model revision must precede match start")
    if scheduled_start_utc and appended_utc >= utc_epoch(scheduled_start_utc):
        raise FixtureNotRefreshable("tennis prediction append must precede match start")
    if fixture_source and provider_event_id:
        observed = _latest_fixture_status_in_connection(
            conn, fixture_source, provider_event_id
        )
        if observed is not None and observed["status"] in {"started", "cancelled"}:
            raise FixtureNotRefreshable(
                f"{observed['status']} fixture cannot receive a model revision"
            )


def _prediction_append_time(value: datetime | None) -> tuple[float, str]:
    moment = (
        datetime.fromtimestamp(time.time(), timezone.utc)
        if value is None
        else value
    )
    return _fixture_observation_time(moment)


def _guard_context_publication_append(published_at: str, appended_at: str) -> None:
    from context_models.contracts import ContextIntegrityError, canonical_timestamp
    if canonical_timestamp(appended_at) < published_at:
        raise ContextIntegrityError("Shadow append precedes the actual original publication")


def _guard_expected_fixture_snapshot(
    conn: sqlite3.Connection,
    prediction_id: int,
    *,
    stored_match_date: str,
    stored_scheduled_start_utc: str | None,
    expected_model_revision_id,
    expected_match_date,
    expected_scheduled_start_utc,
) -> None:
    if (
        expected_model_revision_id is _EXPECTED_UNSET
        and expected_match_date is _EXPECTED_UNSET
        and expected_scheduled_start_utc is _EXPECTED_UNSET
    ):
        return
    latest = conn.execute(
        """
        SELECT revision_id FROM prediction_revisions
        WHERE prediction_id=?
        ORDER BY modeled_utc DESC, revision_id
        LIMIT 1
        """,
        (prediction_id,),
    ).fetchone()
    actual_revision_id = None if latest is None else latest[0]
    if (
        (expected_model_revision_id is not _EXPECTED_UNSET
         and expected_model_revision_id != actual_revision_id)
        or (expected_match_date is not _EXPECTED_UNSET
            and expected_match_date != stored_match_date)
        or (expected_scheduled_start_utc is not _EXPECTED_UNSET
            and expected_scheduled_start_utc != stored_scheduled_start_utc)
    ):
        raise FixtureNotRefreshable(
            "fixture metadata changed during model calculation"
        )


def already_stored(match_date: str, player_a: str, player_b: str) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM predictions "
            "WHERE match_date=? AND player_a=? AND player_b=? "
            "AND model_version=? AND policy_version=?",
            (
                match_date,
                player_a,
                player_b,
                TENNIS_MODEL_VERSION,
                TENNIS_POLICY_VERSION,
            ),
        ).fetchone()
    return row is not None


def _original_sportstats_pair(conn, prediction_id):
    from .prediction_revisions import _decode_stored_revision, _revision_digest
    from .sportstats import validated_players
    first = conn.execute(
        "SELECT revision_id,payload_json FROM prediction_revisions WHERE prediction_id=? "
        "ORDER BY modeled_utc LIMIT 1", (prediction_id,),
    ).fetchone()
    if first is None or _revision_digest(prediction_id, first[1]) != first[0]:
        return None
    try:
        original = _decode_stored_revision(first[1])
        return validated_players(json.loads(original["context_json"])["sportstats_players_v1"])
    except (KeyError, ValueError, TypeError):
        return None


def store_prediction(
    match_date: str,
    tour: str,
    tournament: Optional[str],
    prediction,
    odds_a: Optional[float] = None,
    odds_b: Optional[float] = None,
    *,
    provider_event_id: Optional[str] = None,
    scheduled_start_utc: Optional[str] = None,
    fixture_source: Optional[str] = None,
    modeled_at: datetime | str | float | None = None,
    append_observed_at: datetime | None = None,
    expected_model_revision_id=_EXPECTED_UNSET,
    expected_match_date=_EXPECTED_UNSET,
    expected_scheduled_start_utc=_EXPECTED_UNSET,
    db_path: str | Path | None = None,
    context_model: dict | None = None,
    context_original: dict | None = None,
    context_original_published_at: str | None = None,
) -> int:
    """Freeze the initial prediction and append every later model observation.

    The original id/return convention is preserved for ledger callers: a
    subsequent observation returns -1, but is available via latest_predictions.
    ``modeled_at`` is the forecast cutoff. ``append_observed_at`` is a distinct,
    aware test/replay receipt clock; omitting it retains the actual final write
    clock after acquiring the immediate transaction.
    A linked context also requires its owning worker's actual persisted original
    publication time. Its preflight does not replace the final transaction clock.
    """
    gates = {g.name: {"passed": g.passed, "detail": g.detail} for g in prediction.gates}
    observed = utc_epoch(
        modeled_at if modeled_at is not None
        else getattr(prediction, "modeled_at", None) or time.time()
    )
    context = getattr(prediction, "context_evidence", {})
    if fixture_source == "SportStatsAPI":
        from .sportstats import validated_players
        participant_ids = validated_players(context.get("sportstats_players_v1"))
    if "context_model" in context:
        raise ValueError("a previous context link cannot be inherited by a new prediction")
    if context_model is not None or context_original is not None or context_original_published_at is not None:
        from copy import deepcopy
        from context_models.contracts import ContextIntegrityError, canonical_timestamp, digest
        from context_models.tennis_live import (ORIGINAL_ARTIFACT_KIND, original_base,
            validate_context_model)
        from model_artifacts import canonical_bytes
        if (type(context_original_published_at) is not str
                or canonical_timestamp(context_original_published_at) != context_original_published_at):
            raise ContextIntegrityError("context original publication requires a canonical UTC timestamp")
        linked = validate_context_model(context_model)
        original = original_base(context_original)
        native = linked["event"]
        inputs, values = context_original["inputs"], context_original["values"]
        publication_hash = digest({"kind": ORIGINAL_ARTIFACT_KIND,
            "payload": {"schema": 1, "origin": context_original}})
        model_inputs = context.get("model_inputs", {})
        expected_inputs = {"player_a": prediction.player_a, "player_b": prediction.player_b,
            "surface": prediction.surface if prediction.surface in ("Hard", "Clay", "Grass", "Carpet") else None,
            "best_of": prediction.best_of, "tour": tour, "indoor": model_inputs.get("indoor")}
        if (fixture_source != "ESPN" or native["event_key"] != f"espn:tennis:{tour}:match:{provider_event_id}"
                or canonical_timestamp(scheduled_start_utc) != native["scheduled_start"]
                or canonical_timestamp(datetime.fromtimestamp(observed, timezone.utc)) != linked["cutoff"]
                or original["cutoff"] != linked["cutoff"]
                or context_original_published_at < original["cutoff"]
                or canonical_bytes(context_original["event"]) != canonical_bytes(native)
                or linked["original_artifact_hash"] != publication_hash
                or model_inputs.get("model_artifact_hash") != original["model_hash"]
                or any(canonical_bytes(inputs[name]) != canonical_bytes(value) for name, value in expected_inputs.items())
                or any(canonical_bytes(round(values[name], 4)) != canonical_bytes(value)
                    for name, value in (("p_a_raw", prediction.p_a_raw), ("p_a_cal", prediction.p_a_cal),
                                        ("p_b_cal", prediction.p_b_cal)))):
            raise ContextIntegrityError("context original does not belong to this exact Shadow model revision")
        context = deepcopy(context)
        context["context_model"] = linked
        # Reject a known backward clock before even creating a Shadow database.
        # Re-read and recheck after BEGIN IMMEDIATE; never move a clock forward.
        _guard_context_publication_append(context_original_published_at,
            _prediction_append_time(append_observed_at)[1])
    revision = {
        "created_utc": observed,
        "match_date": match_date,
        "provider_event_id": provider_event_id,
        "scheduled_start_utc": scheduled_start_utc,
        "fixture_source": fixture_source,
        "tour": tour,
        "tournament": tournament,
        "surface": prediction.surface,
        "best_of": prediction.best_of,
        "player_a": prediction.player_a,
        "player_b": prediction.player_b,
        "p_raw": prediction.p_a_raw,
        "p_cal": prediction.p_a_cal,
        "markets_json": json.dumps(prediction.market_summary(), allow_nan=False),
        "gates_json": json.dumps(gates, ensure_ascii=False, allow_nan=False),
        "context_json": json.dumps(context, ensure_ascii=False, allow_nan=False),
        "verdict": prediction.verdict,
        "recommended_side": prediction.recommended_side,
        "recommended_edge": prediction.recommended_edge,
        "model_version": TENNIS_MODEL_VERSION,
        "policy_version": TENNIS_POLICY_VERSION,
    }
    with closing(_connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = None
        if provider_event_id:
            existing = conn.execute(
                """
                SELECT id FROM predictions
                WHERE provider_event_id=?
                  AND (fixture_source=? OR fixture_source IS NULL)
                  AND model_version=? AND policy_version=?
                ORDER BY created_utc DESC,id DESC
                """,
                (
                    provider_event_id,
                    fixture_source,
                    TENNIS_MODEL_VERSION,
                    TENNIS_POLICY_VERSION,
                ),
            ).fetchone()
        if existing is None:
            # Pair/date matching only upgrades compatible legacy identities.
            # A known native event must not absorb another event's forecast,
            # even when the same players meet on the same calendar day.
            existing = conn.execute(
                "SELECT id FROM predictions "
                "WHERE match_date=? AND player_a=? AND player_b=? "
                "AND model_version=? AND policy_version=? "
                "AND (provider_event_id IS NULL OR fixture_source IS NULL) "
                "AND (provider_event_id IS NULL OR provider_event_id=?) "
                "AND (fixture_source IS NULL OR fixture_source=?)",
                (
                    match_date,
                    prediction.player_a,
                    prediction.player_b,
                    TENNIS_MODEL_VERSION,
                    TENNIS_POLICY_VERSION,
                    provider_event_id,
                    fixture_source,
                ),
            ).fetchone()
        if existing:
            if fixture_source == "SportStatsAPI" and _original_sportstats_pair(conn, existing[0]) != participant_ids:
                raise FixtureIdentityConflict("changed SportStatsAPI participants")
            if context_model is not None:
                stored_tour = conn.execute("SELECT tour FROM predictions WHERE id=?", (existing[0],)).fetchone()[0]
                if stored_tour != tour:
                    raise ContextIntegrityError("native Shadow identifier belongs to a different tour")
                from .prediction_revisions import _decode_stored_revision, _revision_digest
                for prior_id, prior_time, serialized in conn.execute(
                    "SELECT revision_id,modeled_utc,payload_json FROM prediction_revisions WHERE prediction_id=?",
                    (existing[0],),
                ):
                    try:
                        prior = _decode_stored_revision(serialized)
                        if (_revision_digest(existing[0], serialized) != prior_id
                                or utc_epoch(prior["created_utc"]) != utc_epoch(prior_time)
                                or prior.get("tour") != tour):
                            raise ContextIntegrityError("earlier Shadow revision has conflicting or unverified tour identity")
                    except (ValueError, TypeError, KeyError) as exc:
                        raise ContextIntegrityError("earlier Shadow revision has conflicting or unverified tour identity") from exc
            stored = conn.execute(
                """
                SELECT player_a,player_b,settled,provider_event_id,
                       fixture_source,scheduled_start_utc,match_date
                FROM predictions WHERE id=?
                """,
                (existing[0],),
            ).fetchone()
            replaced = False
            if context_model is not None:
                from .fixture_successions import has_replaced_native_players, replacement_marker
                replaced = has_replaced_native_players(conn, int(existing[0]), revision)
            if replaced:
                _guard_expected_fixture_snapshot(
                    conn, int(existing[0]), stored_match_date=stored[6],
                    stored_scheduled_start_utc=stored[5],
                    expected_model_revision_id=expected_model_revision_id,
                    expected_match_date=expected_match_date,
                    expected_scheduled_start_utc=expected_scheduled_start_utc,
                )
                # A changed native pair starts its own price/result identity.
                # A -> B -> A also appends a third parent, never revives A.
                revision["fixture_successor"] = replacement_marker(conn, int(existing[0]), revision)
                existing = None
            elif tuple(stored[:2]) != (prediction.player_a, prediction.player_b):
                raise FixtureIdentityConflict("tennis revision cannot change player identity or orientation")
        if existing:
            _guard_expected_fixture_snapshot(
                conn,
                int(existing[0]),
                stored_match_date=stored[6],
                stored_scheduled_start_utc=stored[5],
                expected_model_revision_id=expected_model_revision_id,
                expected_match_date=expected_match_date,
                expected_scheduled_start_utc=expected_scheduled_start_utc,
            )
            appended_utc, appended_at = _prediction_append_time(
                append_observed_at
            )
            if context_original_published_at is not None:
                _guard_context_publication_append(context_original_published_at, appended_at)
            revision["append_observed_at"] = appended_at
            _guard_fixture_refreshable(
                conn,
                fixture_source=stored[4] or fixture_source,
                provider_event_id=stored[3] or provider_event_id,
                scheduled_start_utc=scheduled_start_utc or stored[5],
                modeled_utc=observed,
                appended_utc=appended_utc,
                settled=bool(stored[2]),
            )
            freeze_legacy_baseline(conn, int(existing[0]))
            # Schedules can move after the first scan. Model outputs stay frozen,
            # while factual fixture metadata may be refreshed.
            conn.execute(
                """
                UPDATE predictions
                SET match_date=?,
                    provider_event_id=COALESCE(provider_event_id, ?),
                    scheduled_start_utc=COALESCE(?, scheduled_start_utc),
                    fixture_source=COALESCE(fixture_source, ?)
                WHERE id=?
                """,
                (
                    match_date,
                    provider_event_id,
                    scheduled_start_utc,
                    fixture_source,
                    existing[0],
                ),
            )
            identity = conn.execute(
                "SELECT provider_event_id,fixture_source,scheduled_start_utc FROM predictions WHERE id=?",
                (existing[0],),
            ).fetchone()
            revision.update(zip(("provider_event_id", "fixture_source", "scheduled_start_utc"), identity))
            append_revision(conn, int(existing[0]), revision)
            return -1
        appended_utc, appended_at = _prediction_append_time(append_observed_at)
        if context_original_published_at is not None:
            _guard_context_publication_append(context_original_published_at, appended_at)
        revision["append_observed_at"] = appended_at
        _guard_fixture_refreshable(
            conn,
            fixture_source=fixture_source,
            provider_event_id=provider_event_id,
            scheduled_start_utc=scheduled_start_utc,
            modeled_utc=observed,
            appended_utc=appended_utc,
            settled=False,
        )
        cur = conn.execute(
            """
            INSERT INTO predictions (
                created_utc, match_date, provider_event_id, scheduled_start_utc,
                fixture_source, tour, tournament, surface, best_of,
                player_a, player_b, p_raw, p_cal, markets_json, gates_json,
                verdict, recommended_side, recommended_edge, odds_a, odds_b,
                model_version, policy_version
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                observed,
                match_date,
                provider_event_id,
                scheduled_start_utc,
                fixture_source,
                tour,
                tournament,
                prediction.surface,
                prediction.best_of,
                prediction.player_a,
                prediction.player_b,
                prediction.p_a_raw,
                prediction.p_a_cal,
                json.dumps(prediction.market_summary()),
                json.dumps(gates, ensure_ascii=False),
                prediction.verdict,
                prediction.recommended_side,
                prediction.recommended_edge,
                odds_a,
                odds_b,
                TENNIS_MODEL_VERSION,
                TENNIS_POLICY_VERSION,
            ),
        )
        append_revision(conn, int(cur.lastrowid), revision)
        return int(cur.lastrowid)


def latest_predictions(
    db_path: str | Path | None = None, *, pending_only: bool = True,
    as_of: datetime | str | float | None = None,
) -> List[Dict]:
    """Read current immutable model observations; original rows remain auditable."""
    return read_latest_predictions(
        db_path if db_path is not None else DB_PATH,
        pending_only=pending_only, as_of=as_of,
    )


def workload_history(db_path: str | Path | None = None) -> List[Dict]:
    """Read observed completed facts without model/price fields or DB writes."""
    path = Path(db_path if db_path is not None else DB_PATH)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        columns = {row[1] for row in conn.execute("PRAGMA table_info(predictions)")}
        required = {"settled", "player_a", "player_b", "provider_event_id", "fixture_source", "scheduled_start_utc", "result_observed_at", "termination", "player_a_sets", "player_b_sets"}
        if not required.issubset(columns):
            return []
        selected = sorted(required | ({"match_duration_minutes", "surface", "tour", "best_of"} & columns))
        return [dict(row) for row in conn.execute(
            f"SELECT {','.join(selected)} FROM predictions WHERE settled=1 AND result_observed_at IS NOT NULL"
        )]


def pending_predictions() -> List[Dict]:
    from tennis.forecast_retirements import prediction_is_retired
    from tennis.fixture_successions import superseded_prediction_ids
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        superseded = superseded_prediction_ids(conn, as_of=time.time())
        rows = conn.execute(
            "SELECT * FROM predictions WHERE settled=0 ORDER BY match_date"
        ).fetchall()
        pending = [row for r in rows if not prediction_is_retired(row := dict(r)) and row["id"] not in superseded]
        for row in pending:
            if row.get("fixture_source") == "SportStatsAPI":
                row["sportstats_players_v1"] = _original_sportstats_pair(conn, row["id"])
        return pending


def _result_observation_iso(value: datetime | str | None) -> str:
    """Return one timezone-aware observation timestamp in canonical UTC ISO form."""
    if value is None:
        observed = datetime.now(timezone.utc)
    elif isinstance(value, datetime):
        observed = value
    elif isinstance(value, str) and value.strip():
        try:
            observed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("result_observed_at must be a valid ISO timestamp") from exc
    else:
        raise TypeError("result_observed_at must be a datetime or ISO timestamp")
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("result_observed_at must include a timezone")
    return observed.astimezone(timezone.utc).isoformat()


def _validated_set_score(
    player_a_sets: Optional[int],
    player_b_sets: Optional[int],
    *,
    best_of: object,
    player_a: str,
    player_b: str,
    actual_winner: Optional[str],
    retired: bool,
) -> tuple[Optional[int], Optional[int]]:
    if player_a_sets is None and player_b_sets is None:
        return None, None
    if player_a_sets is None or player_b_sets is None:
        raise ValueError("player_a_sets and player_b_sets must be provided together")
    for field, value in (
        ("player_a_sets", player_a_sets),
        ("player_b_sets", player_b_sets),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field} must be a non-negative integer")
    if isinstance(best_of, bool) or not isinstance(best_of, int) or best_of not in (3, 5):
        raise ValueError("best_of must be 3 or 5 when a set score is recorded")
    sets_to_win = best_of // 2 + 1
    if player_a_sets > sets_to_win or player_b_sets > sets_to_win:
        raise ValueError("set score exceeds the stored best-of format")
    if not retired:
        winner_sets = player_a_sets if actual_winner == player_a else player_b_sets
        loser_sets = player_b_sets if actual_winner == player_a else player_a_sets
        if winner_sets != sets_to_win or loser_sets >= sets_to_win:
            raise ValueError("set score does not prove the stored winner")
    return player_a_sets, player_b_sets


def settle(prediction_id: int, actual_winner: Optional[str], ret: bool = False,
           ret_set: Optional[int] = None,
           closing_a: Optional[float] = None, closing_b: Optional[float] = None,
           *, termination: Optional[str] = None,
           result_observed_at: datetime | str | None = None,
           player_a_sets: Optional[int] = None,
           player_b_sets: Optional[int] = None,
           match_duration_minutes: Optional[int] = None,
           settle_set_markets: bool = False) -> None:
    """Settle one prediction and persist auditable result evidence.

    Existing callers remain valid: when no observation time is supplied, the
    current UTC instant is recorded.  Set scores are optional, but must be a
    complete, winner-consistent A/B pair when supplied for a normal final.
    Newly supplied ``ret_set`` is the OBSERVED number of completed sets, not
    the number of the partial set being played. Unknown retirement evidence
    is recorded non_evaluable with no payout. Old settled rows are untouched.
    """
    if closing_a is not None or closing_b is not None:
        raise ValueError(
            "record closing odds before settlement with record_closing_prices"
        )
    if not isinstance(ret, bool):
        raise TypeError("ret must be a boolean")
    if termination is None:
        clean_termination = "retirement" if ret else "normal"
    elif isinstance(termination, str) and termination in {
        "normal",
        "retirement",
        "walkover",
    }:
        clean_termination = termination
    else:
        raise ValueError("termination must be normal, retirement, or walkover")
    if ret and clean_termination != "retirement":
        raise ValueError("ret=True requires retirement termination")
    retired = clean_termination == "retirement"
    if ret_set is not None and (
        isinstance(ret_set, bool) or not isinstance(ret_set, int) or ret_set < 0
    ):
        raise ValueError("ret_set must be a non-negative integer")
    if not retired and ret_set is not None:
        raise ValueError("ret_set requires retirement termination")
    if clean_termination == "walkover" and (
        actual_winner is not None
        or player_a_sets is not None
        or player_b_sets is not None
    ):
        raise ValueError("walkover cannot include a winner or set score")
    observed_iso = _result_observation_iso(result_observed_at)
    if match_duration_minutes is not None and (
        isinstance(match_duration_minutes, bool)
        or not isinstance(match_duration_minutes, int)
        or not 1 <= match_duration_minutes <= 1500
        or clean_termination == "walkover"
    ):
        raise ValueError("match duration must be observed playing minutes for a played match")
    with _connect() as conn:
        row = conn.execute(
            "SELECT player_a, player_b, recommended_side, odds_a, odds_b, "
            "best_of, settled FROM predictions WHERE id=?",
            (prediction_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"prediction {prediction_id} not found")
        player_a, player_b, side, odds_a, odds_b, best_of, settled = row
        if settled:
            raise ValueError("prediction is already settled")
        if actual_winner is not None and actual_winner not in (player_a, player_b):
            raise ValueError("actual_winner must match one of the stored players")
        if clean_termination == "normal" and actual_winner is None:
            raise ValueError("normal settlement requires an actual_winner")
        player_a_sets, player_b_sets = _validated_set_score(
            player_a_sets,
            player_b_sets,
            best_of=best_of,
            player_a=player_a,
            player_b=player_b,
            actual_winner=actual_winner,
            retired=retired,
        )
        if retired and player_a_sets is not None:
            completed_sets = player_a_sets + player_b_sets
            if ret_set is not None and ret_set != completed_sets:
                raise ValueError("ret_set disagrees with observed completed sets")
            ret_set = completed_sets
        if retired and ret_set is not None and (best_of not in (3, 5) or ret_set >= best_of):
            raise ValueError("retirement completed sets exceed the stored match format")
        status = match_winner_status(clean_termination, actual_winner, ret_set,
                                     rule=RETIREMENT_RULE)
        pnl: Optional[float] = None
        if side:
            odds = odds_a if side == "A" else odds_b
            won = (side == "A" and actual_winner == player_a) or (
                side == "B" and actual_winner == player_b
            )
            pnl = unit_return(status, won, odds)

        cursor = conn.execute(
            """
            UPDATE predictions
            SET settled=1, actual_winner=?, ret_flag=?, ret_set=?,
                termination=?, result_observed_at=?,
                player_a_sets=?, player_b_sets=?, pnl=?, match_duration_minutes=?,
                settlement_status=?
            WHERE id=? AND settled=0
            """,
            (
                actual_winner,
                1 if retired else 0,
                ret_set,
                clean_termination,
                observed_iso,
                player_a_sets,
                player_b_sets,
                pnl,
                match_duration_minutes,
                status,
                prediction_id,
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("prediction is already settled")
        if settle_set_markets and best_of == 3:
            result = 'ret' if clean_termination != 'normal' else (
                f'{player_a_sets}:{player_b_sets}' if player_a_sets is not None and player_b_sets is not None else None)
            if result is not None:
                for bet_id, market, odds in conn.execute(
                    'SELECT id,market,odds FROM side_bets WHERE prediction_id=? AND settled=0', (prediction_id,),
                ).fetchall():
                    _write_side_settlement(conn, bet_id, market, odds, result)


def summary() -> Dict:
    with _connect() as conn:
        total, settled = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(settled),0) FROM predictions "
            "WHERE model_version=?",
            (TENNIS_MODEL_VERSION,),
        ).fetchone()
        recommended_total = conn.execute(
            "SELECT COUNT(*) FROM predictions "
            "WHERE recommended_side IN ('A', 'B') "
            "AND entry_quote_id_a IS NOT NULL AND entry_quote_id_b IS NOT NULL "
            "AND model_version=? AND policy_version=?",
            (TENNIS_MODEL_VERSION, TENNIS_POLICY_VERSION),
        ).fetchone()[0]
        reco = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(pnl),0), AVG(pnl) FROM predictions "
            "WHERE settled=1 AND recommended_side IS NOT NULL AND pnl IS NOT NULL "
            "AND entry_quote_id_a IS NOT NULL AND entry_quote_id_b IS NOT NULL "
            "AND model_version=? AND policy_version=?",
            (TENNIS_MODEL_VERSION, TENNIS_POLICY_VERSION),
        ).fetchone()
        clv = conn.execute(
            """
            SELECT COUNT(*), AVG(
                CASE recommended_side
                    WHEN 'A' THEN odds_a / closing_odds_a - 1.0
                    WHEN 'B' THEN odds_b / closing_odds_b - 1.0
                END
            )
            FROM predictions
            WHERE settled=1
              AND recommended_side IN ('A', 'B')
              AND model_version=? AND policy_version=?
              AND closing_checked_utc IS NOT NULL
              AND entry_quote_id_a IS NOT NULL
              AND entry_quote_id_b IS NOT NULL
              AND closing_quote_id_a IS NOT NULL
              AND closing_quote_id_b IS NOT NULL
              AND (
                  (recommended_side='A' AND odds_a>1.0 AND closing_odds_a>1.0)
                  OR
                  (recommended_side='B' AND odds_b>1.0 AND closing_odds_b>1.0)
              )
            """,
            (TENNIS_MODEL_VERSION, TENNIS_POLICY_VERSION),
        ).fetchone()
        brier = conn.execute(
            """
            SELECT COUNT(*), AVG(
                (p_cal - CASE WHEN actual_winner=player_a THEN 1.0 ELSE 0.0 END)
                * (p_cal - CASE WHEN actual_winner=player_a THEN 1.0 ELSE 0.0 END)
            )
            FROM predictions
            WHERE settled=1 AND actual_winner IN (player_a, player_b)
              AND COALESCE(ret_flag,0)=0
              AND (termination IS NULL OR termination='normal')
              AND model_version=?
            """,
            (TENNIS_MODEL_VERSION,),
        ).fetchone()
        benchmark = conn.execute(
            """
            SELECT COUNT(*),
                   AVG(
                       (p_cal - CASE WHEN actual_winner=player_a THEN 1.0 ELSE 0.0 END)
                       * (p_cal - CASE WHEN actual_winner=player_a THEN 1.0 ELSE 0.0 END)
                   ),
                   AVG(
                       (
                           closing_odds_b / (closing_odds_a + closing_odds_b)
                           - CASE WHEN actual_winner=player_a THEN 1.0 ELSE 0.0 END
                       )
                       * (
                           closing_odds_b / (closing_odds_a + closing_odds_b)
                           - CASE WHEN actual_winner=player_a THEN 1.0 ELSE 0.0 END
                       )
                   )
            FROM predictions
            WHERE settled=1
              AND actual_winner IN (player_a, player_b)
              AND COALESCE(ret_flag,0)=0
              AND (termination IS NULL OR termination='normal')
              AND closing_odds_a>1.0
              AND closing_odds_b>1.0
              AND closing_checked_utc IS NOT NULL
              AND entry_quote_id_a IS NOT NULL
              AND entry_quote_id_b IS NOT NULL
              AND closing_quote_id_a IS NOT NULL
              AND closing_quote_id_b IS NOT NULL
              AND model_version=?
            """,
            (TENNIS_MODEL_VERSION,),
        ).fetchone()
    return {
        "predictions": total,
        "settled": settled,
        "open": total - settled,
        "recommended_bets": recommended_total,
        "units": round(reco[1] or 0.0, 2),
        "roi": round(reco[2] or 0.0, 4) if reco[0] else None,
        "clv_samples": clv[0],
        "clv": round(clv[1], 4) if clv[0] else None,
        "brier_samples": brier[0],
        "brier": round(brier[1], 4) if brier[0] else None,
        "benchmark_samples": benchmark[0],
        "benchmark_model_brier": (
            round(benchmark[1], 4) if benchmark[0] else None
        ),
        "benchmark_market_brier": (
            round(benchmark[2], 4) if benchmark[0] else None
        ),
        "policy_version": TENNIS_POLICY_VERSION,
        "model_version": TENNIS_MODEL_VERSION,
    }
