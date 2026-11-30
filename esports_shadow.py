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

    def log_predictions(self, matches: List[Dict[str, Any]]) -> int:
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
                    or match_id <= 0
                ):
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
                if cursor.rowcount == 1 and last_five is not None:
                    connection.execute(
                        "INSERT INTO esports_shadow_form VALUES (?, ?, ?, ?, ?)",
                        (match_id, now, last_five[2], last_five[0], last_five[1]),
                    )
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
            self.settlement_diagnostics['identity_unverifiable'] = connection.execute(
                f'SELECT COUNT(*) FROM esports_shadow_predictions WHERE settled=0 AND NOT ({_SETTLEMENT_IDENTITY_SQL})'
            ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT match_id, selected_team_id, series_type, score1, score2,
                       team1_id, team2_id, logged_at, last_checked_at,
                       check_attempts
                FROM esports_shadow_predictions
                WHERE settled = 0
                    AND julianday(scheduled_at) <= julianday(?)
                    AND ({_SETTLEMENT_IDENTITY_SQL})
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
                result_team1_id = result.get("team1_id")
                result_team2_id = result.get("team2_id")
                frozen_team1_id = row["team1_id"]
                frozen_team2_id = row["team2_id"]
                valid_identity = (
                    isinstance(frozen_team1_id, int)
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
                            """
                            UPDATE esports_shadow_predictions
                            SET settled = 1, winner_team_id = ?, hit = NULL,
                                settled_at = ?, termination = ?,
                                final_score1 = NULL, final_score2 = NULL
                            WHERE match_id = ? AND settled = 0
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
                        """
                        UPDATE esports_shadow_predictions
                        SET last_checked_at = ?,
                            check_attempts = check_attempts + 1
                        WHERE match_id = ? AND settled = 0
                        """,
                        (observed_at.isoformat(), int(row["match_id"])),
                    )
                    connection.commit()
                    continue
                hit = 1 if winner_id == int(row["selected_team_id"]) else 0
                cursor = connection.execute(
                    """
                    UPDATE esports_shadow_predictions
                    SET settled = 1, winner_team_id = ?, hit = ?, settled_at = ?,
                        termination = 'normal', final_score1 = ?, final_score2 = ?
                    WHERE match_id = ? AND settled = 0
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
    logged = log.log_predictions(matches)
    settled = log.settle_open(
        _pandascore_result_fetcher(scanner),
        max_calls=max_settle_calls,
    )
    summary = log.summary()
    summary.update(
        {
            "run_at": datetime.now(timezone.utc).isoformat(),
            "scanned_matches": len(matches),
            "logged_new": logged,
            "settled_new": settled,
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
