"""E-sports shadow log: model predictions tracked against real results.

Every scan logs the Subgraph-ELO candidate for each UPCOMING match with
enough history (first observation per match counts). A later pass settles
open entries against the finished PandaScore result. The summary measures
what matters before real money: hit rate vs. average model probability
(calibration) and the Brier score.

Two disciplines keep the metric honest:

- PRE-MATCH ONLY.  A match first seen live is skipped: its logged
  probability would be conditioned on the current series score, a
  different product.  Mixing near-certain live records (2:0 in a Bo3)
  into the summary inflates hit rate and Brier with records nobody
  could have bet pre-match — the first 30-row batch carried 33 % of
  those (E1 audit finding).
- EXPLICIT SETTLEMENT ONLY. Provider gaps remain open and rotate through the
  retry queue. Only a provider-confirmed cancellation is voided.
"""

from __future__ import annotations

import sqlite3
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from config_loader import load_app_config
from esports_elo import subgraph_ratings
from esports_pair_capture import PAIR_SCHEMA, record_pair
from multi_sport_recommendations import (
    ESPORTS_MODEL_VERSION,
    esports_history_window,
    esports_match_winner_candidate,
)
from scanners.esports_scanner import EsportsScanner
from team_customer_facts import esports_recent_facts

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "esports_shadow.db"
MAX_SETTLE_CALLS_PER_RUN = 15
STALE_AFTER_DAYS = 30
ESPORTS_RELEASE_MIN_SETTLED = 300
ESPORTS_RELEASE_MAX_CALIBRATION_GAP = 0.08
ESPORTS_RELEASE_MAX_BRIER = 0.25

# Historical rows without frozen participant IDs cannot be made causal by
# copying today's provider participants into them. Keep them untouched, but
# do not spend the bounded result budget on an unresolvable identity.
_SETTLEMENT_IDENTITY_SQL = """
    typeof(team1_id) = 'integer' AND team1_id > 0
    AND typeof(team2_id) = 'integer' AND team2_id > 0
    AND team1_id != team2_id
    AND typeof(selected_team_id) = 'integer'
    AND selected_team_id IN (team1_id, team2_id)
"""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_predictions (
    match_id INTEGER PRIMARY KEY,
    logged_at TEXT NOT NULL,
    game TEXT NOT NULL,
    team1 TEXT NOT NULL,
    team2 TEXT NOT NULL,
    team1_id INTEGER,
    team2_id INTEGER,
    selected_team_id INTEGER NOT NULL,
    selection TEXT NOT NULL,
    status TEXT NOT NULL,
    series_type INTEGER NOT NULL,
    score1 INTEGER NOT NULL,
    score2 INTEGER NOT NULL,
    elo1 REAL NOT NULL,
    elo2 REAL NOT NULL,
    model_probability REAL NOT NULL,
    risk_adjusted_probability REAL NOT NULL,
    minimum_odds REAL NOT NULL,
    settled INTEGER NOT NULL DEFAULT 0,
    winner_team_id INTEGER,
    hit INTEGER,
    settled_at TEXT,
    termination TEXT,
    final_score1 INTEGER,
    final_score2 INTEGER,
    scheduled_at TEXT,
    model_version TEXT,
    last_checked_at TEXT,
    check_attempts INTEGER NOT NULL DEFAULT 0
)
"""

_FORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_form (
    match_id INTEGER PRIMARY KEY,
    logged_at TEXT NOT NULL,
    source_input_hash TEXT NOT NULL,
    team1_last5_wins INTEGER NOT NULL CHECK (team1_last5_wins BETWEEN 0 AND 5),
    team2_last5_wins INTEGER NOT NULL CHECK (team2_last5_wins BETWEEN 0 AND 5)
)
"""

_CUSTOMER_FACTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_customer_facts (
    match_id INTEGER PRIMARY KEY,
    logged_at TEXT NOT NULL,
    source_input_hash TEXT NOT NULL,
    facts_json TEXT NOT NULL
)
"""


_INVALIDATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_fixture_invalidations (
    match_id INTEGER PRIMARY KEY,
    observed_at TEXT NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN ('kickoff', 'participants', 'series_format'))
)
"""
_ANNOUNCED_KICKOFF_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_announced_kickoffs (
    match_id INTEGER PRIMARY KEY,
    provider_scheduled_at TEXT NOT NULL
)
"""
_CLOCK_RECEIPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_clock_receipts (
    match_id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL,
    old_plan TEXT, new_plan TEXT, actual_start TEXT, actual_end TEXT,
    source TEXT NOT NULL CHECK (source IN ('terminal', 'revision', 'upcoming'))
)"""
_NOT_SUPERSEDED = """NOT EXISTS (
    SELECT 1 FROM esports_shadow_fixture_invalidations i
    WHERE i.match_id = esports_shadow_predictions.match_id
)"""


def _pandascore_id(value):
    if isinstance(value, str) and 0 < len(value) <= 19 and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and 0 < value < 2**63 else None


def invalidated_esports_matches(match_ids, *, db_path=DEFAULT_DB_PATH):
    """Read the verified contradictions for just the requested PandaScore IDs."""
    ids = {ident for value in match_ids if (ident := _pandascore_id(value)) is not None}
    path = Path(db_path)
    if not ids or not path.is_file():
        return set()
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                  "AND name='esports_shadow_fixture_invalidations'").fetchone() is None:
                return set()  # pre-migration observation ledger
            found = set()
            requested = sorted(ids)
            for offset in range(0, len(requested), 500):
                chunk = requested[offset:offset + 500]
                placeholders = ','.join('?' for _ in chunk)
                found.update(row[0] for row in connection.execute(
                    'SELECT match_id FROM esports_shadow_fixture_invalidations '
                    f'WHERE match_id IN ({placeholders})', chunk))
            return found
    except (OSError, sqlite3.Error):
        return ids  # don't display these rows if their active truth cannot be checked


def observed_invalidations(match_ids, *, db_path, as_of):
    """Only proven revisions by this cutoff; a missing ledger is not a cancellation."""
    path = Path(db_path)
    ids = sorted({i for key in match_ids if (i := _pandascore_id(key)) is not None})
    if not ids or not path.is_file():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND "
                            "name='esports_shadow_fixture_invalidations'").fetchone():
            return {}
        found = {}
        for offset in range(0, len(ids), 500):
            chunk = ids[offset:offset + 500]
            marks = ','.join('?' for _ in chunk)
            for ident, stamp, reason in conn.execute(
                    f"SELECT match_id,observed_at,reason FROM esports_shadow_fixture_invalidations "
                    f"WHERE match_id IN ({marks})", chunk):
                if (reason in ('kickoff', 'participants', 'series_format')
                        and (seen := _aware_start(stamp)) is not None and seen <= as_of):
                    found[str(ident)] = reason
        return found


def _aware_start(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        clock = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return clock.astimezone(timezone.utc) if clock.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _fixture_revision_reason(frozen, observed, *, settlement=False):
    current_teams = {_pandascore_id(observed.get(k)) for k in ('team1_id', 'team2_id')}
    previous_teams = {_pandascore_id(frozen[k]) for k in ('team1_id', 'team2_id')}
    if None in current_teams or None in previous_teams or len(current_teams) != 2 or len(previous_teams) != 2:
        return None
    if current_teams != previous_teams:
        return 'participants'
    series = observed.get('series_type')
    if type(series) is int and 0 < series <= 99 and series != frozen['series_type']:
        return 'series_format'
    # The announced kickoff and evolving begin_at are distinct. Compare each
    # only against its own frozen field, never against the actual start.
    prior = _aware_start(frozen['provider_scheduled_at' if settlement else 'scheduled_at'])
    next_ = _aware_start(observed.get('scheduled_at' if settlement else 'begin_at'))
    if prior is not None and next_ is not None and next_ != prior:
        return 'kickoff'
    return None


def _clock_receipt(db, mid, stamp, old, new, source, actual=None):
    def iso(value):
        parsed = _aware_start(value)
        return parsed.isoformat() if parsed is not None else None

    db.execute(_CLOCK_RECEIPT_SCHEMA)
    db.execute("INSERT INTO esports_shadow_clock_receipts VALUES (?,?,?,?,?,?,?)",
               (mid, stamp.isoformat(), iso(old), iso(new), iso((actual or {}).get("begin_at")),
                iso((actual or {}).get("end_at")), source))


def _verified_delay(row, result, observed_at):
    """All original clocks are upper bounds on publication, never move them forward."""
    planned = _aware_start(row['scheduled_at'])
    new = _aware_start(result.get('scheduled_at'))
    begin = _aware_start(result.get('begin_at'))
    finish = _aware_start(result.get('end_at'))
    logged = _aware_start(row['logged_at'])
    return (type(result.get("match_id")) is int and result["match_id"] == row["match_id"]
            and type(result.get("series_type")) is int and result["series_type"] == row["series_type"]
            and result.get("termination") == "normal" and row["status"] == "upcoming"
            and all((planned, new, begin, finish, logged))
            and logged < planned <= begin < finish <= observed_at and new < finish)


def _consistent_terminal(row, result, observed_at):
    """Reject contradictory evidence, even when the announced time never changed."""
    if "match_id" in result and (type(result["match_id"]) is not int
                                 or result["match_id"] != row["match_id"]):
        return False
    start = _aware_start(result.get("begin_at"))
    finish = _aware_start(result.get("end_at"))
    planned = _aware_start(row["scheduled_at"])
    if result.get("begin_at") is not None and not start:
        return False
    if result.get("end_at") is not None and not finish:
        return False
    if start and (not planned or start < planned or start >= observed_at):
        return False
    return not finish or (planned is not None and (start or planned) < finish <= observed_at)


def _record_fixture_invalidation(connection, match_id, observed_at, reason):
    changed = connection.execute(
        'INSERT OR IGNORE INTO esports_shadow_fixture_invalidations '
        '(match_id, observed_at, reason) SELECT match_id, ?, ? FROM esports_shadow_predictions '
        'WHERE match_id = ? AND settled = 0', (observed_at.isoformat(), reason, match_id))
    return changed.rowcount


def _check_existing_fixture(connection, match, match_id, observed_at):
    existing = connection.execute(
        'SELECT team1_id, team2_id, series_type, scheduled_at, settled '
        'FROM esports_shadow_predictions WHERE match_id = ?', (match_id,),
    ).fetchone()
    if existing is None:
        return False
    if not existing['settled'] and (reason := _fixture_revision_reason(existing, match)):
        if _record_fixture_invalidation(connection, match_id, observed_at, reason):
            _clock_receipt(connection, match_id, observed_at, existing['scheduled_at'],
                           match.get('begin_at'), "upcoming")
    return True


def _last_five_from_original(match: Dict[str, Any], original: dict) -> Optional[tuple[int, int, str]]:
    """Use the exact raw history positions consumed by this same model call."""
    consumed = original.get("consumed")
    if not isinstance(consumed, dict):
        return None
    positions = consumed.get("history_indices")
    source_hash = original.get("inputs_hash")
    if not isinstance(positions, dict) or not isinstance(source_hash, str) or len(source_hash) != 64:
        return None
    wins = []
    for side in ("team1", "team2"):
        history = match.get(f"{side}_history")
        selected = positions.get(side)
        if not isinstance(history, list) or not isinstance(selected, list) or len(selected) < 5:
            return None
        values = []
        for index in selected[:5]:
            if type(index) is not int or not 0 <= index < len(history):
                return None
            row = history[index]
            if not isinstance(row, dict) or type(row.get("won")) is not bool:
                return None
            values.append(row["won"])
        wins.append(sum(values))
    return wins[0], wins[1], source_hash


class EsportsShadowLog:
    def __init__(self, db_path: Any = DEFAULT_DB_PATH):
        self._db_path = Path(db_path)
        with closing(self._connect()) as connection:
            connection.execute(_SCHEMA)
            existing = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(esports_shadow_predictions)"
                )
            }
            additions = {
                "team1_id": "INTEGER",
                "team2_id": "INTEGER",
                "termination": "TEXT",
                "final_score1": "INTEGER",
                "final_score2": "INTEGER",
                "scheduled_at": "TEXT",
                "model_version": "TEXT",
                "last_checked_at": "TEXT",
                "check_attempts": "INTEGER NOT NULL DEFAULT 0",
            }
            for column, column_type in additions.items():
                if column not in existing:
                    connection.execute(
                        f"ALTER TABLE esports_shadow_predictions "
                        f"ADD COLUMN {column} {column_type}"
                    )
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def log_predictions(self, matches: List[Dict[str, Any]], *, fixture_observations=()) -> int:
        """Log model candidates for matches; first observation per match wins.

        Pre-match discipline: only matches the provider reports as
        ``upcoming`` (score verified 0:0, not started) are logged.  A
        match first seen live would record a score-conditioned
        probability — a different product that corrupts calibration.
        """
        observed_at = datetime.now(timezone.utc)
        now = observed_at.isoformat()
        logged = 0
        with closing(self._connect()) as connection:
            connection.execute(_FORM_SCHEMA)
            connection.execute(_CUSTOMER_FACTS_SCHEMA)
            connection.execute(PAIR_SCHEMA)
            connection.execute(_INVALIDATION_SCHEMA)
            connection.execute(_ANNOUNCED_KICKOFF_SCHEMA)
            for fixture in fixture_observations:
                if (isinstance(fixture, dict) and fixture.get('status') == 'upcoming'
                        and (match_id := _pandascore_id(fixture.get('id'))) is not None):
                    _check_existing_fixture(connection, fixture, match_id, observed_at)
            for match in matches or []:
                if not isinstance(match, dict):
                    continue
                if match.get("status") != "upcoming":
                    continue
                score1 = match.get("team1_score")
                score2 = match.get("team2_score")
                if (
                    isinstance(score1, bool)
                    or isinstance(score2, bool)
                    or not isinstance(score1, int)
                    or not isinstance(score2, int)
                    or score1 != 0
                    or score2 != 0
                ):
                    continue
                match_id = match.get("id")
                if (
                    not isinstance(match_id, int)
                    or isinstance(match_id, bool)
                    or not 0 < match_id < 2**63
                ):
                    continue
                if _check_existing_fixture(connection, match, match_id, observed_at):
                    continue
                captured = esports_match_winner_candidate(match, now=observed_at, capture_original=True)
                candidate = captured["candidate"]
                if not candidate.model_ready:
                    continue
                team1_id = match.get("team1_id")
                team2_id = match.get("team2_id")
                if (
                    not isinstance(team1_id, int)
                    or isinstance(team1_id, bool)
                    or team1_id <= 0
                    or not isinstance(team2_id, int)
                    or isinstance(team2_id, bool)
                    or team2_id <= 0
                    or team1_id == team2_id
                ):
                    continue
                if candidate.selection == match.get("team1"):
                    selected_team_id = team1_id
                elif candidate.selection == match.get("team2"):
                    selected_team_id = team2_id
                else:
                    continue
                if not isinstance(selected_team_id, int) or selected_team_id <= 0:
                    continue
                original = captured["original"].to_dict()
                original_values = original["outputs"]
                elo1, elo2 = original_values["elo1"], original_values["elo2"]
                last_five = _last_five_from_original(match, original)
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO esports_shadow_predictions (
                        match_id, logged_at, game, team1, team2,
                        team1_id, team2_id, selected_team_id, selection,
                        status, series_type,
                        score1, score2, elo1, elo2, model_probability,
                        risk_adjusted_probability, minimum_odds,
                        scheduled_at, model_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        match_id,
                        now,
                        str(match.get("game") or ""),
                        str(match.get("team1") or ""),
                        str(match.get("team2") or ""),
                        team1_id,
                        team2_id,
                        selected_team_id,
                        str(candidate.selection or ""),
                        str(match.get("status") or "live"),
                        int(match.get("series_type") or 0),
                        score1,
                        score2,
                        float(elo1),
                        float(elo2),
                        float(candidate.model_probability),
                        float(candidate.risk_adjusted_probability),
                        float(candidate.minimum_odds),
                        str(match.get("begin_at") or "").strip() or None,
                        ESPORTS_MODEL_VERSION,
                    ),
                )
                if cursor.rowcount == 1 and (clock := _aware_start(match.get('provider_scheduled_at'))) is not None:
                    connection.execute('INSERT INTO esports_shadow_announced_kickoffs VALUES (?, ?)',
                                       (match_id, clock.isoformat()))
                if cursor.rowcount == 1 and last_five is not None:
                    connection.execute(
                        "INSERT INTO esports_shadow_form VALUES (?, ?, ?, ?, ?)",
                        (match_id, now, last_five[2], last_five[0], last_five[1]),
                    )
                    record_pair(connection, match_id=match_id, logged_at=now,
                                selected_probability=float(candidate.model_probability) / 100,
                                source_input_hash=last_five[2], original=captured["original"])
                    recent = esports_recent_facts(match, original)
                    if recent is not None:
                        connection.execute(
                            "INSERT OR IGNORE INTO esports_shadow_customer_facts VALUES (?, ?, ?, ?)",
                            (match_id, now, last_five[2], json.dumps(recent, ensure_ascii=False)),
                        )
                logged += cursor.rowcount
            connection.commit()
        return logged

    def settle_open(
        self,
        result_fetcher: Callable[[int], Optional[Dict[str, Any]]],
        *,
        max_calls: int = MAX_SETTLE_CALLS_PER_RUN,
        stale_after_days: int = STALE_AFTER_DAYS,
        now: datetime | None = None,
    ) -> int:
        """Settle open predictions against finished match results.

        Only started events are due. Retry age, not NULL priority, determines
        order: newly discovered games cannot starve previously checked games.
        Missing results stay open and rotate to the back of the queue. A row
        is voided only when the provider explicitly reports a canceled match;
        time or a transient API failure is not settlement evidence.
        """
        if type(max_calls) is not int or not 0 <= max_calls <= 500:
            raise ValueError("settlement budget must be an integer from 0 to 500")
        fixed_clock = now is not None
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("settlement clock must be timezone-aware")
        now = now.astimezone(timezone.utc)
        self.settlement_diagnostics = {"checked": 0, "fetch_errors": 0, "pending": 0}
        with closing(self._connect()) as connection:
            connection.execute(_INVALIDATION_SCHEMA)
            connection.execute(_ANNOUNCED_KICKOFF_SCHEMA)
            self.settlement_diagnostics['identity_unverifiable'] = connection.execute(
                f'SELECT COUNT(*) FROM esports_shadow_predictions WHERE settled=0 AND NOT ({_SETTLEMENT_IDENTITY_SQL})'
            ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT match_id, selected_team_id, series_type, score1, score2, status, scheduled_at,
                       team1_id, team2_id, logged_at, last_checked_at,
                       check_attempts, (SELECT k.provider_scheduled_at FROM esports_shadow_announced_kickoffs k
                           WHERE k.match_id=esports_shadow_predictions.match_id) AS provider_scheduled_at
                FROM esports_shadow_predictions
                WHERE settled = 0
                    AND julianday(scheduled_at) <= julianday(?)
                    AND ({_SETTLEMENT_IDENTITY_SQL})
                    AND {_NOT_SUPERSEDED}
                ORDER BY
                    julianday(COALESCE(last_checked_at, logged_at)) ASC,
                    match_id ASC
                LIMIT ?
                """,
                (now.isoformat(), max_calls),
            ).fetchall()
        settled = 0
        del stale_after_days
        with closing(self._connect()) as connection:
            for row in rows:
                self.settlement_diagnostics["checked"] += 1
                try:
                    result = result_fetcher(int(row["match_id"]))
                except Exception:
                    self.settlement_diagnostics["fetch_errors"] += 1
                    result = None
                observed_at = now if fixed_clock else datetime.now(timezone.utc)
                if not isinstance(result, dict):
                    result = {}
                winner_id = result.get("winner_team_id")
                termination = str(result.get("termination") or "").strip().casefold()
                reason = _fixture_revision_reason(row, result, settlement=True)
                delay = reason == 'kickoff' and _verified_delay(row, result, observed_at)
                if termination in {'normal', 'cancelled', 'forfeit'} and reason and not delay:
                    marked = _record_fixture_invalidation(connection, row['match_id'], observed_at, reason)
                    if marked:
                        _clock_receipt(connection, row["match_id"], observed_at, row["provider_scheduled_at"],
                                       result.get("scheduled_at"), "revision", result)
                    self.settlement_diagnostics['superseded'] = (
                        self.settlement_diagnostics.get('superseded', 0) + marked)
                    connection.commit()
                    continue
                result_team1_id = result.get("team1_id")
                result_team2_id = result.get("team2_id")
                frozen_team1_id = row["team1_id"]
                frozen_team2_id = row["team2_id"]
                valid_identity = (
                    _consistent_terminal(row, result, observed_at)
                    and isinstance(frozen_team1_id, int)
                    and not isinstance(frozen_team1_id, bool)
                    and frozen_team1_id > 0
                    and isinstance(frozen_team2_id, int)
                    and not isinstance(frozen_team2_id, bool)
                    and frozen_team2_id > 0
                    and frozen_team1_id != frozen_team2_id
                    and isinstance(result_team1_id, int)
                    and not isinstance(result_team1_id, bool)
                    and isinstance(result_team2_id, int)
                    and not isinstance(result_team2_id, bool)
                    and {result_team1_id, result_team2_id}
                    == {frozen_team1_id, frozen_team2_id}
                )
                if valid_identity and termination in {"cancelled", "forfeit"}:
                    valid_void = result.get("void") is True
                    if termination == "forfeit":
                        valid_void = valid_void and (
                            isinstance(winner_id, int)
                            and not isinstance(winner_id, bool)
                            and winner_id in {frozen_team1_id, frozen_team2_id}
                        )
                    if valid_void:
                        cursor = connection.execute(
                            f"""
                            UPDATE esports_shadow_predictions
                            SET settled = 1, winner_team_id = ?, hit = NULL,
                                settled_at = ?, termination = ?,
                                final_score1 = NULL, final_score2 = NULL
                            WHERE match_id = ? AND settled = 0 AND {_NOT_SUPERSEDED}
                            """,
                            (
                                winner_id if termination == "forfeit" else None,
                                observed_at.isoformat(),
                                termination,
                                int(row["match_id"]),
                            ),
                        )
                        settled += cursor.rowcount
                        connection.commit()
                        continue
                score1 = result.get("score1")
                score2 = result.get("score2")
                valid_scores = (
                    valid_identity
                    and termination == "normal"
                    and isinstance(winner_id, int)
                    and not isinstance(winner_id, bool)
                    and winner_id in {frozen_team1_id, frozen_team2_id}
                    and isinstance(score1, int)
                    and not isinstance(score1, bool)
                    and score1 >= 0
                    and isinstance(score2, int)
                    and not isinstance(score2, bool)
                    and score2 >= 0
                )
                if valid_scores:
                    score_by_team = {
                        result_team1_id: score1,
                        result_team2_id: score2,
                    }
                    frozen_score1 = score_by_team[frozen_team1_id]
                    frozen_score2 = score_by_team[frozen_team2_id]
                    series_type = row["series_type"]
                    target = series_type // 2 + 1
                    valid_scores = (
                        isinstance(series_type, int)
                        and not isinstance(series_type, bool)
                        and series_type > 0
                        and series_type % 2 == 1
                        and frozen_score1 + frozen_score2 <= series_type
                        and (
                            (
                                winner_id == frozen_team1_id
                                and frozen_score1 == target
                                and frozen_score2 < target
                            )
                            or (
                                winner_id == frozen_team2_id
                                and frozen_score2 == target
                                and frozen_score1 < target
                            )
                        )
                    )
                if not valid_scores:
                    self.settlement_diagnostics["pending"] += 1
                    connection.execute(
                        f"""
                        UPDATE esports_shadow_predictions
                        SET last_checked_at = ?,
                            check_attempts = check_attempts + 1
                        WHERE match_id = ? AND settled = 0 AND {_NOT_SUPERSEDED}
                        """,
                        (observed_at.isoformat(), int(row["match_id"])),
                    )
                    connection.commit()
                    continue
                hit = 1 if winner_id == int(row["selected_team_id"]) else 0
                cursor = connection.execute(
                    f"""
                    UPDATE esports_shadow_predictions
                    SET settled = 1, winner_team_id = ?, hit = ?, settled_at = ?,
                        termination = 'normal', final_score1 = ?, final_score2 = ?
                    WHERE match_id = ? AND settled = 0 AND {_NOT_SUPERSEDED}
                    """,
                    (
                        winner_id,
                        hit,
                        observed_at.isoformat(),
                        frozen_score1,
                        frozen_score2,
                        int(row["match_id"]),
                    ),
                )
                settled += cursor.rowcount
                if delay and cursor.rowcount:
                    _clock_receipt(connection, row["match_id"], observed_at, row["provider_scheduled_at"],
                                   result["scheduled_at"], "terminal", result)
                # End this row's atomic write before the next network request.
                connection.commit()
        return settled

    def summary(self, model_version: str = ESPORTS_MODEL_VERSION) -> Dict[str, Any]:
        """Pre-match calibration numbers.

        The measured population is status = 'upcoming' rows only (E1);
        live records stay in the table for transparency but never enter
        the rates. Voided rows (hit NULL) are excluded from scoring, and
        calibration never mixes model generations.
        """
        version = str(model_version or "").strip()
        if not version:
            raise ValueError("model_version is required")
        with closing(self._connect()) as connection:
            totals = connection.execute(
                """
                SELECT COUNT(*) AS n,
                       SUM(CASE WHEN settled = 1 AND hit IS NOT NULL
                           THEN 1 ELSE 0 END) AS scored_n,
                       SUM(CASE WHEN settled = 1 AND hit IS NOT NULL
                           THEN hit ELSE 0 END) AS hits,
                       SUM(CASE WHEN settled = 1 AND hit IS NULL
                           THEN 1 ELSE 0 END) AS voided_n,
                       AVG(CASE WHEN settled = 1 AND hit IS NOT NULL
                           THEN model_probability END) AS avg_prob,
                       AVG(CASE WHEN settled = 1 AND hit IS NOT NULL
                           THEN risk_adjusted_probability END) AS avg_risk_prob,
                       AVG(CASE WHEN settled = 1 AND hit IS NOT NULL
                           THEN (model_probability / 100.0 - hit)
                                * (model_probability / 100.0 - hit)
                           END) AS brier,
                       AVG(CASE WHEN settled = 1 AND hit IS NOT NULL
                           THEN (risk_adjusted_probability / 100.0 - hit)
                                * (risk_adjusted_probability / 100.0 - hit)
                           END) AS risk_brier
                FROM esports_shadow_predictions
                WHERE status = 'upcoming' AND model_version = ?
                """,
                (version,),
            ).fetchone()
            live_n = connection.execute(
                """
                SELECT COUNT(*) AS n FROM esports_shadow_predictions
                WHERE status != 'upcoming'
                """
            ).fetchone()["n"]
        total = int(totals["n"] or 0)
        scored_n = int(totals["scored_n"] or 0)
        hits = int(totals["hits"] or 0)
        voided_n = int(totals["voided_n"] or 0)
        return {
            "predictions": total,
            "settled": scored_n,
            "hits": hits,
            "hit_rate": round(hits / scored_n * 100.0, 1) if scored_n else None,
            "avg_model_probability": (
                round(float(totals["avg_prob"]), 1)
                if totals["avg_prob"] is not None
                else None
            ),
            "avg_risk_adjusted_probability": (
                round(float(totals["avg_risk_prob"]), 1)
                if totals["avg_risk_prob"] is not None
                else None
            ),
            "brier_score": (
                round(float(totals["brier"]), 4)
                if totals["brier"] is not None
                else None
            ),
            "risk_adjusted_brier_score": (
                round(float(totals["risk_brier"]), 4)
                if totals["risk_brier"] is not None
                else None
            ),
            "open": total - scored_n - voided_n,
            "voided": voided_n,
            "live_records": int(live_n or 0),
            "model_version": version,
        }

    def superseded_fixture_count(self, model_version=ESPORTS_MODEL_VERSION):
        """Operational count, separate from frozen prediction/calibration rows."""
        with closing(self._connect()) as connection:
            if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                      "AND name='esports_shadow_fixture_invalidations'").fetchone():
                return 0
            return connection.execute(
                'SELECT COUNT(*) FROM esports_shadow_fixture_invalidations i '
                'JOIN esports_shadow_predictions p ON p.match_id=i.match_id '
                "WHERE p.status='upcoming' AND p.settled=0 AND p.model_version=?", (model_version,)
            ).fetchone()[0]

    def release_status(self) -> Dict[str, Any]:
        summary = self.summary()
        settled = int(summary["settled"])
        hit_rate = summary.get("hit_rate")
        average = summary.get("avg_risk_adjusted_probability")
        brier = summary.get("risk_adjusted_brier_score")
        gap = (
            abs(float(hit_rate) - float(average)) / 100.0
            if hit_rate is not None and average is not None
            else None
        )
        calibration_ready = bool(
            settled >= ESPORTS_RELEASE_MIN_SETTLED
            and gap is not None
            and gap <= ESPORTS_RELEASE_MAX_CALIBRATION_GAP
            and brier is not None
            and brier <= ESPORTS_RELEASE_MAX_BRIER
        )
        # This ledger currently stores probabilities and results, but no
        # timestamped offered/closing prices. Calibration can therefore mature,
        # while a real-money release cannot: CLV and return uncertainty are
        # still unmeasurable.
        price_evidence_ready = False
        return {
            "ready": calibration_ready and price_evidence_ready,
            "calibration_ready": calibration_ready,
            "price_evidence_ready": price_evidence_ready,
            "settled": settled,
            "required": ESPORTS_RELEASE_MIN_SETTLED,
            "calibration_gap": gap,
            "brier_score": brier,
            "blockers": (
                "Timestamped opening and closing prices, CLV, and a return "
                "confidence interval are not available.",
            ),
        }


def _pandascore_result_fetcher(scanner: EsportsScanner) -> Callable[[int], Optional[Dict[str, Any]]]:
    def fetch(match_id: int) -> Optional[Dict[str, Any]]:
        return scanner.get_match_result(match_id)

    return fetch


def run_shadow_scan(
    db_path: Any = DEFAULT_DB_PATH,
    *,
    scanner: Optional[EsportsScanner] = None,
    max_settle_calls: int = MAX_SETTLE_CALLS_PER_RUN,
) -> Dict[str, Any]:
    """One shadow run: log current candidates, settle finished ones."""
    scanner = scanner or EsportsScanner()
    log = EsportsShadowLog(db_path)
    # Live results are ineligible for this pre-match calibration log. Use the
    # regular discovery budget for upcoming fixtures on both Wettfinder days.
    matches = scanner.get_wettfinder_matches("all") if scanner.api_key else []
    logged = log.log_predictions(matches, fixture_observations=getattr(scanner, 'wettfinder_fixture_observations', ()))
    settled = log.settle_open(
        _pandascore_result_fetcher(scanner),
        max_calls=max_settle_calls,
    )
    summary = log.summary()
    superseded = log.superseded_fixture_count()
    summary.update(
        {
            "run_at": datetime.now(timezone.utc).isoformat(),
            "scanned_matches": len(matches),
            "logged_new": logged,
            "settled_new": settled,
            "superseded": superseded,
            "open_eligible": max(0, summary['open'] - superseded),
            "settlement": dict(log.settlement_diagnostics),
            "errors": dict(scanner.errors),
        }
    )
    return summary


def settle_due_predictions(db_path=DEFAULT_DB_PATH, *, scanner=None, now=None):
    """Bounded result-only pass for the existing half-hourly worker.

    No discovery, model recalculation or bookmaker-price requests. Keeping
    results independent of discovery prevents a daily backlog from growing.
    """
    if not Path(db_path).is_file():
        return {"status": "no_database", "checked": 0, "settled": 0}
    scanner = scanner or EsportsScanner()
    if not scanner.api_key:
        return {"status": "missing_api_key", "checked": 0, "settled": 0}
    log = EsportsShadowLog(db_path)
    settled = log.settle_open(_pandascore_result_fetcher(scanner), now=now)
    diagnostics = dict(log.settlement_diagnostics)
    provider_errors = bool(scanner.errors) or diagnostics['fetch_errors'] > 0
    return {"status": "partial" if provider_errors else "completed", "settled": settled,
            **diagnostics, "provider_error_count": len(scanner.errors)}
