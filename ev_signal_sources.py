"""Signalquellen für den Wett-Check: persistierte Modell-Wahrscheinlichkeiten.

Liest die bereits gespeicherten Modell-Ausgaben (Tennis-Shadow-DB,
E-Sport-Shadow-DB) und formt sie zu wählbaren Signalen für den
Erwartungswert-Check.  Kein Scan, keine API — nur lokale DB-Lektüre,
fail-safe bei fehlenden oder kaputten Dateien.

Ehrlichkeit: Die Signale kommen aus Shadow-Modellen. Sie liefern die
Wahrscheinlichkeit für eine zusätzliche Preisprüfung. Ein bestandener
Preis-Check ist noch keine Echtgeld-Freigabe; dafür braucht das jeweilige
Modell unabhängige ROI- und CLV-Evidenz.
"""

from __future__ import annotations

from collections import Counter
import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Mapping, Optional, Union
from zoneinfo import ZoneInfo

from betting_math import BETTING_POLICY_VERSION, minimum_recommendation_odds
from context_links import ContextReference
from forecast_analysis import read_football_analysis
from forecast_selection import validated_selection_rank
from challenge_engine import MARKET_SPECS
from team_sport_forecasts import SOURCE as TEAM_RESEARCH_SOURCE, POLICY as TEAM_RESEARCH_POLICY, valid_research_row, research_signal_row, freeze_research_snapshot
from market_consensus import (
    MarketConsensus,
    quote_matches_candidate,
    valid_football_range_price_bound,
    valid_price_bound,
    wettfinder_reference_price_status,
)
from scan_jobs import JOBS_DIR, load_persisted
from tennis.predict import WINNER_PROBABILITY_HAIRCUT
from tennis.context_consumer import load_tennis_winner_context
from tennis.shadow import TENNIS_MODEL_VERSION, TENNIS_POLICY_VERSION, latest_predictions
from context_models.contracts import ContextContractError

TENNIS_DB = Path(__file__).resolve().parent / "tennis" / "data" / "tennis_shadow.db"
# Owner question 05.11.2026 (docs/audits/2026-11-05-tennis-tipps-ab-60.md): below a 60 % winner
# chance the tennis pick hit like a coin flip, in the hypothesis months August/September and again
# in the separate test period October/November, on both tours; from 60 % it hit as promised.
# A tennis winner tip is therefore published only from this chance on; forecasts stay unchanged.
TENNIS_WINNER_MIN_PROBABILITY = 0.60
TENNIS_NEXT_DAY_PREVIEW_SOURCE = "tennis_next_day_preview"
TENNIS_NEXT_DAY_PREVIEW_VERSION = 1
ESPORTS_DB = Path(__file__).resolve().parent / "esports_shadow.db"
AUTOMATED_WETTFINDER_PATH = (
    Path(__file__).resolve().parent
    / "runtime_state"
    / "wettfinder_latest.json"
)
ZURICH_TZ = ZoneInfo("Europe/Zurich")
AUTOMATED_WETTFINDER_VERSION = 19
AUTOMATED_SELECTION_POLICY_VERSION = "complete-selection-catalog-v15"
AUTOMATED_FOOTBALL_RELEASE_CONTRACT = "football-hac-fdr-context-price-v1"
# Resource envelopes, not presentation quotas: 1,200 football fixtures x 90
# configured definitions. Top cards and pagination never truncate this pool.
MAX_AUTOMATED_FOOTBALL_CANDIDATES = 108_000
# Owner decision 03.11.2026 (docs/audits/2026-11-03-15k-liste-5.md): the 15K page shows at most
# five games and proposes one ticket of one to three legs; the priced ticket pool follows.
MAX_AUTOMATED_CHALLENGE_RELEASE_CANDIDATES = 5
MAX_AUTOMATED_OTHER_CANDIDATES_PER_SPORT = 1_200
MAX_AUTOMATED_MODEL_CANDIDATES = 112_800
MAX_AUTOMATED_RECOMMENDATIONS = 3
# Owner decision 02.11.2026 (docs/audits/2026-11-02-wettfinder-folgetag.md), always since
# 10.11.2026 (docs/audits/2026-11-10-folgetag-immer.md): the daily run also lists the next
# Zurich day's football model selections. They never become a tip, a 15K row, a Daily3
# choice or an evidence forecast.
AUTOMATED_WETTFINDER_MAX_AGE = timedelta(hours=2, minutes=30)
AUTOMATED_MODEL_MAX_AGE = timedelta(hours=24)
AUTOMATED_VALIDATION_MARKET_HYPOTHESES = len(MARKET_SPECS)
AUTOMATED_VALIDATION_FDR_ALPHA = 0.05

# Maximales Signal-Alter je Fußball-Quelle: Prematch-Spiele liegen in der
# Zukunft (24 h tragbar); Live- und Platzverweis-Märkte sind nach Spielende
# wertlos — nach wenigen Stunden ist das Spiel sicher vorbei.
FOOTBALL_SIGNAL_MAX_AGE_HOURS = {
    "prematch": 24.0,
    "red_cards": 6.0,
    "live": 2.0,
}


# Owner 16.11.2026 „Beides“ (block now, repair the model): in senior national games against a small nation the
# model gives the favourite far too few goals (pre-registered check, 197 games: „favourite at most 2 goals“ 58.4 %
# observed vs 78.1 % modelled; docs/audits/2026-11-16-laenderspiele-kleinstaaten-ergebnis.md). Until the repaired
# model is validated, the consumer surfaces show no under-goal tip there. Forecast evidence keeps every row.
SMALL_NATIONS = frozenset({
    "San Marino", "Liechtenstein", "Gibraltar", "Andorra", "Malta", "Moldova", "Faroe Islands", "Luxembourg",
    "Kazakhstan", "Latvia", "Lithuania", "Estonia", "Armenia", "Azerbaijan", "Cyprus",
})


def small_nation_under_blocked(signal: object) -> bool:
    """Under-goal market of a senior national game against exactly one small nation (favourite or total goals)."""
    if getattr(signal, "model_scope", None) != "senior_national_pooled":
        return False
    home, away = getattr(signal, "home_team", None), getattr(signal, "away_team", None)
    if (home in SMALL_NATIONS) == (away in SMALL_NATIONS):
        return False
    key = str(getattr(signal, "market_key", None) or "")
    if key.startswith("TOTAL_UNDER_") or (key.startswith("RESULT_TOTAL_") and "_UNDER_" in key):
        return True
    favourite = "AWAY" if home in SMALL_NATIONS else "HOME"
    return key.startswith(f"{favourite}_UNDER_")


def without_small_nation_unders(forecasts: List["ModelSignal"]) -> List["ModelSignal"]:
    kept = [signal for signal in forecasts if not small_nation_under_blocked(signal)]
    if len(kept) != len(forecasts):
        import logging
        logging.getLogger(__name__).info(
            "automated wettfinder document: %d under-goal row(s) against a small nation withheld",
            len(forecasts) - len(kept))
    return kept


def row_competition(row: Mapping[str, object]) -> Optional[str]:
    """Visible league of a stored forecast row (owner 15.11.2026: Wettfinder head like RisikoBet).

    Team sports and e-sport rows carry ``competition``. Football rows carry only ``league_id``; its catalog
    label is used for display, the same label the app shows elsewhere (``Country: Name``, world cups by name).
    """
    text = str(row.get("competition") or "").strip()
    if text:
        return text
    league_id = row.get("league_id")
    if isinstance(league_id, bool) or not isinstance(league_id, int):
        return None
    from league_catalog import LEAGUE_BY_ID
    league = LEAGUE_BY_ID.get(league_id)
    if league is None:
        return None
    return league.name if league.country == "World" else f"{league.country}: {league.name}"


@dataclass(frozen=True)
class ModelSignal:
    key: str            # stabiler, eindeutiger Schlüssel
    label: str          # Anzeige in der Auswahl
    probability: float  # 0..1
    probability_haircut: Optional[float]  # None only for snapshot-bound research
    evidence_stage: str
    policy_version: str
    detail: str         # Quelle/Kontext für die Transparenz-Zeile
    scheduled_start: Optional[str] = None
    minimum_odds: Optional[float] = None
    source: str = "persisted_model"
    sport: Optional[str] = None
    event_label: Optional[str] = None
    market: Optional[str] = None
    selection: Optional[str] = None
    market_key: Optional[str] = None
    candidate_id: Optional[str] = None
    fixture_id: Optional[int] = None
    home_team: Optional[str] = None
    away_team: Optional[str] = None
    quote_provider_event_id: Optional[str] = None
    reference_quote: Optional[dict] = None
    context_summary: Optional[str] = None
    context_complete: Optional[bool] = None
    competitor_a: Optional[str] = None
    competitor_b: Optional[str] = None
    selected_competitor: Optional[str] = None
    competition: Optional[str] = None
    statistical_release_passed: Optional[bool] = None
    modeled_at: Optional[str] = None
    input_cutoff_at: Optional[str] = None
    model_version: Optional[str] = None
    fixture_source: Optional[str] = None
    provider_event_id: Optional[str] = None
    competitor_a_id: Optional[str] = None
    competitor_b_id: Optional[str] = None
    context_evidence: Optional[dict] = None
    # Optional exact-bound public-analysis facts, not a model/release input.
    analysis_evidence: Optional[dict] = None
    home_team_id: Optional[int] = None
    away_team_id: Optional[int] = None
    model_scope: Optional[str] = None
    context_ref: Optional[ContextReference] = None
    team_sport_snapshot: Optional[Mapping[str, object]] = None
    # Original exact-key attempt time, not a quote/price or model ranking input.
    price_checked_at: Optional[str] = None
    # Presentation-only transport of the producer's unchanged quote-free rank.
    selection_rank: Optional[tuple[float, ...]] = None
    # Stage 2 of the floor price check (25.10.2026): derived range price bound.
    reference_price_bound: Optional[dict] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, 'selection_rank', validated_selection_rank(self.selection_rank))
        if self.team_sport_snapshot is not None:
            object.__setattr__(self, 'team_sport_snapshot', freeze_research_snapshot(self.team_sport_snapshot))
        if self.context_ref is not None and not isinstance(self.context_ref, ContextReference):
            raise ValueError("Model signal context reference must be immutable")
        if not _valid_probability(self.probability):
            raise ValueError("Model signal probability must be between 0 and 1")
        if self.source == TEAM_RESEARCH_SOURCE or self.probability_haircut is None:
            if not valid_research_row(research_signal_row(self)):
                raise ValueError('Invalid snapshot-bound research signal')
        elif not _valid_haircut(self.probability_haircut, self.probability):
            raise ValueError("Model signal haircut is invalid")
        if self.evidence_stage not in {"RESEARCH", "SHADOW", "RELEASED"}:
            raise ValueError("Model signal evidence stage is invalid")
        if not str(self.policy_version).strip():
            raise ValueError("Model signal policy version is required")
        if self.scheduled_start is not None:
            scheduled = _parse_iso(self.scheduled_start)
            if scheduled is None or scheduled.tzinfo is None:
                raise ValueError("Model signal scheduled start is invalid")
        if self.minimum_odds is not None and (
            isinstance(self.minimum_odds, bool)
            or not isinstance(self.minimum_odds, (int, float))
            or self.minimum_odds != self.minimum_odds
            or not 1.0 < float(self.minimum_odds) < 1000.0
        ):
            raise ValueError("Model signal minimum odds are invalid")
        if not str(self.source).strip():
            raise ValueError("Model signal source is required")
        if self.fixture_id is not None and (
            isinstance(self.fixture_id, bool)
            or not isinstance(self.fixture_id, int)
            or self.fixture_id <= 0
        ):
            raise ValueError("Model signal fixture identity is invalid")
        if (
            self.reference_quote is not None
            and MarketConsensus.from_dict(self.reference_quote) is None
        ):
            raise ValueError("Model signal reference quote is invalid")
        if (
            self.reference_price_bound is not None
            and valid_price_bound(self.reference_price_bound, self.market_key) is None
        ):
            raise ValueError("Model signal price bound is invalid")
        if self.context_summary is not None and (
            not isinstance(self.context_summary, str)
            or not self.context_summary.strip()
            or len(self.context_summary) > 300
        ):
            raise ValueError("Model signal context summary is invalid")
        if self.context_complete is not None and not isinstance(
            self.context_complete,
            bool,
        ):
            raise ValueError("Model signal context completeness is invalid")
        if (
            self.statistical_release_passed is not None
            and not isinstance(self.statistical_release_passed, bool)
        ):
            raise ValueError("Model signal statistical release state is invalid")
        for value in (
            self.candidate_id,
            self.home_team,
            self.away_team,
            self.quote_provider_event_id,
            self.competitor_a,
            self.competitor_b,
            self.selected_competitor,
            self.competition,
        ):
            if value is not None and (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 200
            ):
                raise ValueError("Model signal competitor identity is invalid")


@dataclass(frozen=True)
class AutomatedWettfinderStatus:
    """Validated scan facts shown next to the automated recommendations."""

    generated_at: datetime
    target_search_date: Optional[str]
    football_search_date: Optional[str]
    last_discovery_at: Optional[datetime]
    football_status: str
    discovery_scope: int
    fixtures_found: int
    fixtures_modeled: int
    base_candidates: int
    base_fixture_count: int
    context_fixtures: int
    context_verified_fixtures: int
    context_data_incomplete_fixtures: int
    context_unchecked_fixtures: int
    deferred_context_fixtures: int
    context_scope_complete: bool
    context_accounting_available: bool
    operational_error_count: int
    approved_candidates: int
    candidate_count: int
    model_candidate_count: int
    bookmaker_data_used: bool
    price_checked_count: int
    reference_quote_count: int
    price_status_counts: tuple[tuple[str, int], ...]
    football_operational_error_count: int = 0
    # Rows withheld by the loader for an inconsistent price status (25.10.2026).
    price_inconsistent_rows: int = 0
    # Team-sport research coverage does not control the core worker exit code.
    partial_team_sport_days: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class AutomatedWettfinderSnapshot:
    """One validated artifact view shared by status, forecasts and releases."""

    status: Optional[AutomatedWettfinderStatus]
    forecasts: tuple[ModelSignal, ...]
    signals: tuple[ModelSignal, ...]
    tennis_previews: tuple[ModelSignal, ...] = ()
    nhl_regulation: tuple = ()


def _valid_probability(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and value == value  # NaN-Wache
        and 0.0 < value < 1.0
    )


def _normalized_probability(value: object) -> Optional[float]:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value != value
    ):
        return None
    normalized = float(value) / 100.0 if value > 1.0 else float(value)
    return normalized if _valid_probability(normalized) else None


def _valid_haircut(value: object, probability: float) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and value == value
        and 0.0 <= float(value) < 1.0
        and float(value) <= probability
    )


def _minimum_odds(probability: float, haircut: float) -> Optional[float]:
    try:
        return minimum_recommendation_odds(
            probability * 100.0,
            probability_haircut=haircut * 100.0,
        )
    except (TypeError, ValueError):
        return None


def _current_automated_policies() -> set[str]:
    policies = {BETTING_POLICY_VERSION, TENNIS_POLICY_VERSION, TEAM_RESEARCH_POLICY}
    try:
        from esports_shadow import ESPORTS_MODEL_VERSION

        policies.add(f"{BETTING_POLICY_VERSION}:{ESPORTS_MODEL_VERSION}")
    except (ImportError, OSError):
        pass
    return policies


_AUTOMATED_STRICT_SOURCES = frozenset(
    {"football_challenge", "tennis_shadow"}
)


def _supported_automated_strict_source(row: object) -> bool:
    return (
        isinstance(row, dict)
        and str(row.get("source") or "").strip()
        in _AUTOMATED_STRICT_SOURCES
    )


def _read_rows(db_path: Union[str, Path], query: str, params: tuple = ()) -> list:
    path = Path(db_path)
    if not path.exists():
        return []
    try:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(query, params).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def _latest_tennis_rows(db_path, today, current):
    try:
        rows = latest_predictions(db_path, pending_only=True, as_of=current)
    except (OSError, sqlite3.Error, ValueError):
        return []
    eligible = [row for row in rows if (
        row.get("match_date") == today
        and row.get("model_version") == TENNIS_MODEL_VERSION
        and row.get("policy_version") == TENNIS_POLICY_VERSION
    )]
    from tennis.fixture_availability import current_native_forecasts
    return current_native_forecasts(eligible, as_of=current)


def _tennis_context_summary(row, data):
    players = data.get("players")
    facts = []
    for side, name in (("a", row.get("player_a")), ("b", row.get("player_b"))):
        player = players.get(side) if isinstance(players, dict) else None
        player_facts = player.get("facts") if isinstance(player, dict) else None
        for fact in player_facts if isinstance(player_facts, list) else ():
            if isinstance(fact, str):
                facts.append(f"{name}: {fact}")
    return " · ".join([*facts[:2], "Belag modelliert; akute Fitness-/Belastungseffekte noch nicht numerisch validiert."])


def _tennis_model_clock(row):
    value = row.get("created_utc")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    return None


def tennis_signals(
    db_path: Union[str, Path] = TENNIS_DB,
    today: Optional[str] = None,
    now: Optional[datetime] = None,
) -> List[ModelSignal]:
    """Return open tennis Shadow signals from the current price policy."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    today = today or current.astimezone(ZURICH_TZ).date().isoformat()
    rows = [row for row in _latest_tennis_rows(db_path, today, current)
            if row.get("verdict") == "WETTE" and row.get("recommended_side") in {"A", "B"}]
    signals: List[ModelSignal] = []
    for row in rows:
        scheduled = _parse_iso(row["scheduled_start_utc"])
        if scheduled is None:
            continue
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)
        if scheduled.astimezone(timezone.utc) <= current:
            continue
        if not _valid_probability(row["p_cal"]):
            continue
        try:
            shared = load_tennis_winner_context(row)
            context_evidence = json.loads(row.get("context_json") or "{}")
        except (ContextContractError, OSError, sqlite3.Error, RecursionError):
            continue  # A broken reference cannot fall back to the rounded model.
        p_a = shared["probabilities"]["A"] if shared is not None else float(row["p_cal"])
        detail = (
            f"Tennis-Shadow · {row['tour']} · {row['tournament']} · "
            f"{row['match_date']} · Policy {TENNIS_POLICY_VERSION}"
        )
        side = row["recommended_side"]
        player = row["player_a"] if side == "A" else row["player_b"]
        probability = (shared["probabilities"][side] if shared is not None
                       else p_a if side == "A" else 1.0 - p_a)
        minimum_odds = _minimum_odds(
            probability,
            WINNER_PROBABILITY_HAIRCUT,
        )
        if minimum_odds is None:
            continue
        signals.append(
            ModelSignal(
                key=f"tennis-{row['id']}-{side}",
                label=(
                    f"🎾 {row['player_a']} vs {row['player_b']} · "
                    f"Sieg {player}"
                ),
                probability=probability,
                probability_haircut=WINNER_PROBABILITY_HAIRCUT,
                evidence_stage="SHADOW",
                policy_version=TENNIS_POLICY_VERSION,
                detail=detail,
                scheduled_start=scheduled.astimezone(timezone.utc).isoformat(),
                minimum_odds=minimum_odds,
                source="tennis_shadow",
                fixture_source=row.get("fixture_source"),
                provider_event_id=row.get("provider_event_id"),
                context_evidence=context_evidence,
                modeled_at=_tennis_model_clock(row),
                input_cutoff_at=_tennis_model_clock(row),
                model_version=TENNIS_MODEL_VERSION,
                context_summary=shared["summaries"][side] if shared is not None else _tennis_context_summary(row, context_evidence),
                context_ref=shared["context_ref"] if shared is not None else None,
                sport="Tennis",
                event_label=f"{row['player_a']} vs {row['player_b']}",
                market="Match Winner",
                selection=f"Sieg {player}",
                market_key="H2H",
                competitor_a=str(row["player_a"]),
                competitor_b=str(row["player_b"]),
                selected_competitor=str(player),
                competition=f"{row['tour']} {row['tournament']}",
            )
        )
    return signals


def tennis_model_signals(
    db_path: Union[str, Path] = TENNIS_DB,
    today: Optional[str] = None,
    now: Optional[datetime] = None,
    diagnostics: Optional[dict] = None,
) -> List[ModelSignal]:
    """Return one local match day's tennis candidates with all model gates green."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    today = today or current.astimezone(ZURICH_TZ).date().isoformat()
    rows = _latest_tennis_rows(db_path, today, current)
    counts = Counter(saved_model_rows=len(rows))
    failed_checks = Counter()
    signals: List[ModelSignal] = []
    for row in rows:
        scheduled = _parse_iso(row["scheduled_start_utc"])
        if scheduled is None or scheduled.tzinfo is None:
            counts['invalid_model_rows'] += 1
            continue
        scheduled = scheduled.astimezone(timezone.utc)
        if scheduled <= current:
            counts['already_started'] += 1
            continue
        if not _valid_probability(row['p_cal']):
            counts['invalid_model_rows'] += 1
            continue
        try:
            gates = json.loads(row["gates_json"])
        except (TypeError, ValueError):
            counts['invalid_model_rows'] += 1
            continue
        if not isinstance(gates, dict) or not gates:
            counts['invalid_model_rows'] += 1
            continue
        model_gates = {
            name: gate
            for name, gate in gates.items()
            if name != "Quote/Risiko-EV"
        }
        if not model_gates:
            counts['invalid_model_rows'] += 1
            continue
        rejected = [name for name, gate in model_gates.items()
                    if not isinstance(gate, dict) or gate.get('passed') is not True]
        if rejected:
            counts['blocked_model_checks'] += 1
            known = {'WTA-Freigabe', 'Belag', 'Erfahrung', 'Aufschlag-Daten', 'Spieler-Zuordnung'}
            failed_checks.update({name if name in known else 'Andere Modellprüfung' for name in rejected})
            continue
        try:
            shared = load_tennis_winner_context(row)
            context_evidence = json.loads(row.get("context_json") or "{}")
        except (ContextContractError, OSError, sqlite3.Error, RecursionError):
            counts['invalid_context_rows'] += 1
            counts['invalid_model_rows'] += 1
            continue  # Quarantine only this row and preserve the other games.
        p_a = shared["probabilities"]["A"] if shared is not None else float(row["p_cal"])
        side = "A" if p_a > 0.5 else "B" if p_a < 0.5 else None
        if side is None:
            counts['below_minimum_probability'] += 1
            continue
        player = row["player_a"] if side == "A" else row["player_b"]
        probability = (shared["probabilities"][side] if shared is not None
                       else p_a if side == "A" else 1.0 - p_a)
        if probability < TENNIS_WINNER_MIN_PROBABILITY:
            counts['below_minimum_probability'] += 1
            continue
        minimum_odds = _minimum_odds(
            probability,
            WINNER_PROBABILITY_HAIRCUT,
        )
        if minimum_odds is None:
            counts['invalid_model_rows'] += 1
            continue
        signals.append(
            ModelSignal(
                key=f"tennis-model-{row['id']}-{side}",
                label=(
                    f"🎾 {row['player_a']} vs {row['player_b']} · "
                    f"Sieg {player}"
                ),
                probability=probability,
                probability_haircut=WINNER_PROBABILITY_HAIRCUT,
                evidence_stage="SHADOW",
                policy_version=TENNIS_POLICY_VERSION,
                detail=(
                    f"Tennis-Modell quotenfrei · {row['tour']} · "
                    f"{row['tournament']} · {row['match_date']}"
                ),
                scheduled_start=scheduled.isoformat(),
                minimum_odds=minimum_odds,
                source="tennis_model",
                fixture_source=row.get("fixture_source"),
                provider_event_id=row.get("provider_event_id"),
                context_evidence=context_evidence,
                modeled_at=_tennis_model_clock(row),
                input_cutoff_at=_tennis_model_clock(row),
                model_version=TENNIS_MODEL_VERSION,
                context_summary=shared["summaries"][side] if shared is not None else _tennis_context_summary(row, context_evidence),
                context_ref=shared["context_ref"] if shared is not None else None,
                sport="Tennis",
                event_label=f"{row['player_a']} vs {row['player_b']}",
                market="Match Winner",
                selection=f"Sieg {player}",
                market_key="H2H",
                competitor_a=str(row["player_a"]),
                competitor_b=str(row["player_b"]),
                selected_competitor=str(player),
                competition=f"{row['tour']} {row['tournament']}",
            )
        )
    if diagnostics is not None:
        diagnostics.update({name: counts[name] for name in (
            'saved_model_rows', 'already_started', 'invalid_model_rows', 'invalid_context_rows', 'blocked_model_checks',
            'below_minimum_probability')}, failed_model_checks=dict(sorted(failed_checks.items())))
    return signals


def esports_signals(
    db_path: Union[str, Path] = ESPORTS_DB,
    *,
    require_released: bool = True,
    now: Optional[datetime] = None,
) -> List[ModelSignal]:
    """Pre-Match-E-Sport-Predictions (Status 'upcoming').

    model_probability liegt in Prozent vor (55.27 = 55,27 %); Bruchwerte
    (0.55) werden der Robustheit halber auch akzeptiert.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    try:
        from esports_shadow import ESPORTS_MODEL_VERSION, invalidated_esports_matches
    except (ImportError, OSError):
        return []

    released = False
    if require_released:
        try:
            from esports_shadow import EsportsShadowLog

            if not EsportsShadowLog(db_path).release_status()["ready"]:
                return []
            released = True
        except (OSError, sqlite3.Error, ValueError):
            return []
    rows = _read_rows(
        db_path,
        """SELECT *
           FROM esports_shadow_predictions
           WHERE status = 'upcoming' AND settled = 0
           ORDER BY logged_at DESC""",
    )
    superseded = invalidated_esports_matches((row['match_id'] for row in rows), db_path=db_path)
    # Optional same-call display sidecar. Legacy rows stay unchanged; no
    # current provider history is substituted for the frozen observation.
    recent_by_identity = {}
    recent_rows = _read_rows(db_path, """
        SELECT c.match_id, c.logged_at, c.source_input_hash, c.facts_json
        FROM esports_shadow_customer_facts c
        JOIN esports_shadow_form f ON f.match_id = c.match_id
          AND f.logged_at = c.logged_at AND f.source_input_hash = c.source_input_hash
        JOIN esports_shadow_predictions p ON p.match_id = c.match_id
          AND p.logged_at = c.logged_at
    """)
    for recent_row in recent_rows:
        raw = recent_row['facts_json']
        if not isinstance(raw, str) or len(raw) > 8000:
            continue
        try:
            facts = json.loads(raw)
        except (TypeError, ValueError):
            continue
        source_hash = recent_row['source_input_hash']
        if (not isinstance(facts, dict) or facts.get('schema') != 'esports-recent-results-v1'
                or not isinstance(source_hash, str) or len(source_hash) != 64
                or any(c not in '0123456789abcdef' for c in source_hash)
                or facts.get('source_input_hash') != source_hash
                or facts.get('provider_event_id') != str(recent_row['match_id'])
                or any(not isinstance(facts.get(field), list) or not 5 <= len(facts[field]) <= 10
                       or any(type(value) is not bool for value in facts[field])
                       for field in ('a_results', 'b_results'))):
            continue
        recent_by_identity[(str(recent_row['match_id']), recent_row['logged_at'])] = facts
    signals: List[ModelSignal] = []
    for row in rows:
        row = dict(row)
        if row['match_id'] in superseded:
            continue
        scheduled = _parse_iso(row["scheduled_at"])
        if scheduled is None or scheduled.tzinfo is None:
            continue
        scheduled = scheduled.astimezone(timezone.utc)
        if scheduled <= current or row["model_version"] != ESPORTS_MODEL_VERSION:
            continue
        probability = _normalized_probability(row["model_probability"])
        risk_probability = _normalized_probability(
            row["risk_adjusted_probability"]
        )
        if probability is None or risk_probability is None:
            continue
        haircut = probability - risk_probability
        if haircut < -1e-9 or not _valid_haircut(max(0.0, haircut), probability):
            continue
        minimum_odds = _minimum_odds(probability, max(0.0, haircut))
        if minimum_odds is None:
            continue
        card_context = {
            "schema": "esports-card-basis-v1", "provider_event_id": str(row["match_id"]),
            "modeled_at": row["logged_at"], "competitor_a": str(row["team1"]),
            "competitor_b": str(row["team2"]), "elo_a": row.get("elo1"),
            "elo_b": row.get("elo2"), "series_type": row.get("series_type"),
        }
        recent = recent_by_identity.get((str(row['match_id']), row['logged_at']))
        if (recent is not None and recent.get('competitor_a') == card_context['competitor_a']
                and recent.get('competitor_b') == card_context['competitor_b']):
            card_context['recent_results'] = recent
            card_context['source_input_hash'] = recent['source_input_hash']
        signals.append(
            ModelSignal(
                key=f"esports-{row['match_id']}",
                label=(
                    f"🎮 {row['game']} · {row['team1']} vs {row['team2']} · "
                    f"Sieg {row['selection']}"
                ),
                probability=probability,
                probability_haircut=max(0.0, haircut),
                evidence_stage="RELEASED" if released else "SHADOW",
                policy_version=(
                    f"{BETTING_POLICY_VERSION}:{ESPORTS_MODEL_VERSION}"
                ),
                detail=(
                    "E-Sport-Pre-Match-Modell · "
                    f"{'Modell geprüft' if released else 'Modell im Test'}"
                ),
                scheduled_start=scheduled.isoformat(),
                minimum_odds=minimum_odds,
                source="esports_shadow",
                sport="E-Sport",
                event_label=f"{row['game']} · {row['team1']} vs {row['team2']}",
                market="Match Winner",
                selection=f"Sieg {row['selection']}",
                market_key="H2H",
                competitor_a=str(row["team1"]),
                competitor_b=str(row["team2"]),
                selected_competitor=str(row["selection"]),
                competition=str(row["game"]),
                modeled_at=row["logged_at"],
                input_cutoff_at=row["logged_at"],
                model_version=ESPORTS_MODEL_VERSION,
                fixture_source="pandascore",
                provider_event_id=str(row["match_id"]),
                competitor_a_id=str(row["team1_id"]) if row.get("team1_id") else None,
                competitor_b_id=str(row["team2_id"]) if row.get("team2_id") else None,
                context_evidence=card_context,
            )
        )
    return signals


def _parse_iso(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def football_signals(
    jobs_dir: Union[str, Path] = JOBS_DIR,
    now: Optional[datetime] = None,
    max_age_hours: Optional[float] = None,
    scope: Optional[str] = None,
) -> List[ModelSignal]:
    """Letzte Fußball-Scans (BTTS Prematch, Platzverweis, Live) als Signale.

    Liest die von den Hintergrund-Scans persistierten Verdichtungen
    (scan_jobs/<name>.json) — nur frisch genug (Freshness je Quelle, per
    max_age_hours global überschreibbar) und nur mit gültigen
    Wahrscheinlichkeiten.
    """
    now = now or datetime.now().astimezone()
    signals: List[ModelSignal] = []
    for name, source in (
        ("prematch", "Fußball-Scan · BTTS"),
        ("red_cards", "Fußball-Scan · Platzverweis"),
        ("live", "Fußball-Scan · Live"),
    ):
        document = load_persisted(name, jobs_dir=jobs_dir, scope=scope)
        if not document:
            continue
        finished = _parse_iso(document.get("finished_at"))
        if finished is None:
            continue
        max_age = (
            max_age_hours
            if max_age_hours is not None
            else FOOTBALL_SIGNAL_MAX_AGE_HOURS[name]
        )
        age_hours = (now - finished).total_seconds() / 3600.0
        if age_hours < 0 or age_hours > max_age:
            continue
        for row in document.get("signals") or []:
            if not isinstance(row, dict):
                continue
            probability = row.get("p")
            if not _valid_probability(probability):
                continue
            haircut = row.get("haircut")
            if not _valid_haircut(haircut, float(probability)):
                continue
            evidence_stage = str(row.get("evidence_stage") or "").upper()
            if evidence_stage not in {"RESEARCH", "SHADOW", "RELEASED"}:
                continue
            if row.get("policy_version") != BETTING_POLICY_VERSION:
                continue
            home, away, market = row.get("home"), row.get("away"), row.get("market")
            if not home or not away or not market:
                continue
            signals.append(
                ModelSignal(
                    key=f"football-{name}-{len(signals)}",
                    label=f"⚽ {home} vs {away} · {market}",
                    probability=float(probability),
                    probability_haircut=float(haircut),
                    evidence_stage=evidence_stage,
                    policy_version=BETTING_POLICY_VERSION,
                    detail=(
                        f"{source} · {evidence_stage} · Stand "
                        f"{finished.strftime('%d.%m. %H:%M')}"
                    ),
                    minimum_odds=_minimum_odds(
                        float(probability),
                        float(haircut),
                    ),
                    source=f"football_{name}",
                )
            )
    return signals


def _non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return number if number >= 0 else 0


_CONTEXT_FIXTURE_STATUSES = frozenset(
    {"verified", "data_incomplete", "unchecked", "deferred"}
)


def automated_next_day(document: object, target: date) -> Optional[date]:
    """Return the next Zurich day whose football rows this document lists, else None."""
    if not isinstance(document, dict):
        return None
    next_day = target + timedelta(days=1)
    state = document.get("football_next_day")
    if (
        document.get("next_day_search_date") != next_day.isoformat()
        or not isinstance(state, dict)
        or state.get("search_date") != next_day.isoformat()
    ):
        return None
    return next_day


# Owner "heute und morgen", step 3a (11.11.2026): besides football these sports list
# the next Zurich day as model selections, each declared by its own source summary.
NEXT_DAY_SOURCE_BY_SPORT = {"basketball": "basketball", "eishockey": "ice_hockey", "e-sport": "esports"}


def automated_next_day_sports(document: object, target: date) -> frozenset[str]:
    """Normalized sports whose next-day model rows this document lists (Folgetag).

    Every sport needs the document marker ``next_day_search_date``. Football also
    needs its own next-day state (``automated_next_day``); basketball, ice hockey
    and e-sport need ``sources[<source>]["next_day"]`` listed for that day. A
    sport's next day therefore never depends on football's.
    """
    if not isinstance(document, dict):
        return frozenset()
    next_day = (target + timedelta(days=1)).isoformat()
    if document.get("next_day_search_date") != next_day:
        return frozenset()
    sports = {"fussball"} if automated_next_day(document, target) is not None else set()
    sources = document.get("sources")
    sources = sources if isinstance(sources, dict) else {}
    for sport, name in NEXT_DAY_SOURCE_BY_SPORT.items():
        source = sources.get(name)
        summary = source.get("next_day") if isinstance(source, dict) else None
        if (
            isinstance(summary, dict)
            and summary.get("search_date") == next_day
            and summary.get("status") == "listed"
        ):
            sports.add(sport)
    return frozenset(sports)


def listed_next_day_signal(
    signal: "ModelSignal", *, now: datetime, decided_at: Optional[datetime] = None,
) -> bool:
    """True for a listed next-day selection (Folgetag), shown but never archived as published.

    Since 11.11.2026 every listed sport counts (football, basketball, ice hockey,
    e-sport). A native NHL game within the run's overnight horizon (``decided_at``, else
    ``now``; 24 h, at least up to 06:00 Zurich the next day) belongs to the match day
    (team_sport_forecasts.automatic_team_sport_day, NHL_NIGHT_UNTIL).
    """
    scheduled = _parse_iso(signal.scheduled_start)
    if (
        scheduled is None
        or scheduled.tzinfo is None
        or scheduled.astimezone(ZURICH_TZ).date() <= now.astimezone(ZURICH_TZ).date()
    ):
        return False
    if signal.source != TEAM_RESEARCH_SOURCE:
        return True
    from team_sport_forecasts import automatic_team_sport_day
    decision = decided_at or now
    snapshot = signal.team_sport_snapshot
    try:
        return not automatic_team_sport_day(
            starts_at=scheduled, now=decision, target_date=decision.astimezone(ZURICH_TZ).date(),
            sport=snapshot.get("sport") if isinstance(snapshot, Mapping) else None,
            provider=signal.fixture_source,
        )
    except ValueError:
        return True


def tennis_next_day_preview(signal: ModelSignal, *, now: datetime) -> bool:
    """Whether a saved Tennis signal is the explicitly model-only preview."""
    if (not isinstance(signal, ModelSignal) or signal.source != TENNIS_NEXT_DAY_PREVIEW_SOURCE
            or signal.sport != 'Tennis' or signal.evidence_stage != 'SHADOW' or signal.market_key != 'H2H'
            or now.utcoffset() is None or signal.reference_quote is not None
            or signal.price_checked_at is not None or signal.reference_price_bound is not None):
        return False
    start = _parse_iso(signal.scheduled_start)
    return bool(start is not None and start.tzinfo is not None and start > now
                and start.astimezone(ZURICH_TZ).date() == now.astimezone(ZURICH_TZ).date() + timedelta(days=1))


def _validated_football_context_statuses(
    football: object,
) -> Optional[dict[str, str]]:
    """Validate the persisted per-fixture accounting before publication."""

    if not isinstance(football, dict) or (
        football.get("context_accounting_available") is not True
    ):
        return None
    raw = football.get("context_fixture_statuses")
    if not isinstance(raw, dict):
        return None
    statuses: dict[str, str] = {}
    for raw_fixture_id, raw_status in raw.items():
        fixture_id = str(raw_fixture_id)
        if (
            not fixture_id.isdigit()
            or int(fixture_id) <= 0
            or raw_status not in _CONTEXT_FIXTURE_STATUSES
        ):
            return None
        statuses[fixture_id] = str(raw_status)
    if len(statuses) != len(raw):
        return None
    expected_counts = {
        "base_fixture_count": len(statuses),
        "context_verified_fixtures": sum(
            status == "verified" for status in statuses.values()
        ),
        "context_data_incomplete_fixtures": sum(
            status == "data_incomplete" for status in statuses.values()
        ),
        "context_unchecked_fixtures": sum(
            status == "unchecked" for status in statuses.values()
        ),
        "deferred_context_fixtures": sum(
            status == "deferred" for status in statuses.values()
        ),
    }
    if any(
        _non_negative_int(football.get(field)) != expected
        for field, expected in expected_counts.items()
    ):
        return None
    if _non_negative_int(football.get("context_fixtures")) != (
        expected_counts["context_verified_fixtures"]
        + expected_counts["context_data_incomplete_fixtures"]
    ):
        return None
    expected_complete = all(
        status == "verified" for status in statuses.values()
    )
    if football.get("context_scope_complete") is not expected_complete:
        return None
    return statuses


_AUTOMATED_PRICE_STATUS_CODES = frozenset(
    {
        "PLAYABLE",
        "BORDERLINE",
        "TOO_LOW",
        "UNAVAILABLE",
        "THIN",
        "STALE",
        "INVALID_MINIMUM",
    }
)

_REFERENCE_EXECUTION_FIELDS = (
    "reference_quote_source",
    "reference_quote_executable_odds",
    "reference_quote_bookmaker",
    "reference_quote_bookmaker_id",
    "reference_quote_observed_at",
)


def _valid_tennis_next_day_record(row, *, publication: datetime, day: date) -> bool:
    """Close the preview namespace to today's/ticket/price data and invalid native rows."""
    if not isinstance(row, dict):
        return False
    source, native_id = row.get('fixture_source'), row.get('provider_event_id')
    from tennis.fixture_availability import source_visible
    if not source_visible(row):
        return False
    if (source not in ('ESPN', 'SofaScore', 'SportStatsAPI') or not isinstance(native_id, str)
            or not native_id.isascii() or not 1 <= len(native_id) <= 19):
        return False
    native_code = (source == 'SportStatsAPI' and native_id.startswith('m')
                   and native_id[1:].isalnum() and native_id == native_id.lower())
    if not native_code and (not native_id.isdecimal() or native_id.startswith('0')):
        return False
    from riskobet_domain import stable_event_key
    start, modeled, cutoff = (_parse_iso(row.get(name)) for name in (
        'scheduled_start', 'modeled_at', 'input_cutoff_at'))
    values = [row.get(name) for name in ('competitor_a', 'competitor_b', 'selected_competitor',
                                        'key', 'label', 'detail', 'event', 'market', 'selection', 'competition')]
    if not all(isinstance(value, str) and 0 < len(value) <= 1000 and value == value.strip() for value in values):
        return False
    a, b, selected, key, _, _, _, _, selection, _ = values
    number, _, side = key.removeprefix('tennis-model-').partition('-')
    if (not key.startswith('tennis-model-') or not number.isascii() or not number.isdecimal()
            or number.startswith('0') or len(number) > 19 or a.casefold() == b.casefold()
            or {'A': a, 'B': b}.get(side) != selected or selection != f'Sieg {selected}'):
        return False
    probability, haircut, minimum = (row.get(name) for name in ('probability', 'probability_haircut', 'minimum_odds'))
    return (
        row.get('sport') == 'Tennis' and row.get('source') == 'tennis_shadow'
        and row.get('market_key') == 'H2H' and row.get('status') == 'MODEL_SELECTION'
        and row.get('candidate_id') == key and row.get('selection_key') == selected
        and row.get('event_identity') == stable_event_key('tennis', source.casefold(), native_id)
        and row.get('model_version') == TENNIS_MODEL_VERSION and row.get('policy_version') == TENNIS_POLICY_VERSION
        and row.get('evidence_stage') == 'SHADOW' and row.get('reference_price_status') == 'UNAVAILABLE'
        and not any(name in row for name in (*_REFERENCE_EXECUTION_FIELDS, 'reference_quote',
            'reference_price_bound', 'reference_price_evaluated_at', 'release_contract',
            'offered_odds', 'bookmaker_odds', 'n1bet_odds', 'price_checked_at'))
        and all(clock is not None and clock.tzinfo is not None for clock in (start, modeled, cutoff))
        and cutoff <= modeled <= publication < start and start.astimezone(ZURICH_TZ).date() == day
        and _valid_probability(probability) and probability >= TENNIS_WINNER_MIN_PROBABILITY
        and _valid_haircut(haircut, probability) and type(minimum) in (int, float)
        and (expected := _minimum_odds(probability, haircut)) is not None
        and abs(minimum - expected) <= .011
    )


def _tennis_next_day_previews(document: dict, *, generated: datetime, now: datetime) -> list[ModelSignal]:
    """Read only the isolated optional sidecar; a bad preview never invalidates today."""
    day = now.astimezone(ZURICH_TZ).date() + timedelta(days=1)
    block = document.get('tennis_next_day')
    if (not isinstance(block, dict) or type(block.get('version')) is not int
            or block['version'] != TENNIS_NEXT_DAY_PREVIEW_VERSION
            or block.get('search_date') != day.isoformat() or document.get('next_day_search_date') != day.isoformat()
            or not isinstance(rows := block.get('candidates'), list)
            or len(rows) > MAX_AUTOMATED_OTHER_CANDIDATES_PER_SPORT):
        return []
    keys = Counter(row.get('key') for row in rows if isinstance(row, dict) and isinstance(row.get('key'), str))
    events = Counter(row.get('event_identity') for row in rows if isinstance(row, dict) and isinstance(row.get('event_identity'), str))
    previews = []
    for row in rows:
        if not _valid_tennis_next_day_record(row, publication=generated, day=day):
            continue
        if keys[row['key']] != 1 or events[row['event_identity']] != 1:
            continue
        try:
            previews.append(ModelSignal(
                key=row['key'], label=row['label'], probability=row['probability'],
                probability_haircut=row['probability_haircut'], evidence_stage='SHADOW',
                policy_version=row['policy_version'], detail=row['detail'],
                scheduled_start=row['scheduled_start'], minimum_odds=row['minimum_odds'],
                source=TENNIS_NEXT_DAY_PREVIEW_SOURCE, sport='Tennis', event_label=row['event'],
                market=row['market'], market_key='H2H', selection=row['selection'],
                candidate_id=row['candidate_id'], competitor_a=row['competitor_a'], competitor_b=row['competitor_b'],
                selected_competitor=row['selected_competitor'], competition=row['competition'],
                fixture_source=row['fixture_source'], provider_event_id=row['provider_event_id'],
                modeled_at=row['modeled_at'], input_cutoff_at=row['input_cutoff_at'], model_version=row['model_version'],
                context_summary=row.get('context_summary'),
                context_evidence=row.get('context_evidence') if isinstance(row.get('context_evidence'), dict) else None,
                context_ref=ContextReference.from_dict(row['context_ref']) if 'context_ref' in row else None,
            ))
        except (TypeError, ValueError):
            continue
    return previews


def _reference_execution_matches_row(
    row: dict,
    quote: MarketConsensus,
    status,
) -> bool:
    """Bind persisted execution provenance to the real usable offer."""

    if status.code != "PLAYABLE":
        return not any(field in row for field in _REFERENCE_EXECUTION_FIELDS)
    odds = row.get("reference_quote_executable_odds")
    if (
        status.usable_odds is None
        or isinstance(odds, bool)
        or not isinstance(odds, (int, float))
        or not math.isfinite(float(odds))
        or not math.isclose(
            float(odds),
            status.usable_odds,
            rel_tol=0.0,
            abs_tol=1e-9,
        )
        or row.get("reference_quote_source") != quote.source
        or row.get("reference_quote_bookmaker") != status.bookmaker
        or row.get("reference_quote_bookmaker_id") != status.bookmaker_id
    ):
        return False
    recorded_at = _parse_iso(row.get("reference_quote_observed_at"))
    expected_at = _parse_iso(status.observed_at)
    return (
        recorded_at is not None
        and expected_at is not None
        and recorded_at.astimezone(timezone.utc)
        == expected_at.astimezone(timezone.utc)
    )


def _legacy_observation_row_accepted(row: dict, status) -> bool:
    """Accept an observation-only model row under the floor policy.

    Producers before 25.10.2026 stored the gate codes ``OBSERVED`` (E-sport
    attach) or ``UNAVAILABLE`` with a retained quote (price refresh without a
    fresh match) for display-only observations. Under ``floor`` those codes
    cannot be reproduced; such a row stays display evidence without execution
    fields, so it must carry none and its quote must classify as a floor code.
    ``PLAYABLE`` without execution fields stays invalid.
    """
    from market_consensus import floor_only_pricing
    return (
        floor_only_pricing()
        and row.get("reference_price_status") in {"OBSERVED", "UNAVAILABLE"}
        and status.code in {"PLAYABLE", "UNPRICED", "BELOW_FLOOR"}
        and not any(field in row for field in _REFERENCE_EXECUTION_FIELDS)
    )


def _price_status_counts(value: object) -> tuple[tuple[str, int], ...]:
    if not isinstance(value, dict):
        return ()
    normalized = []
    for raw_code, raw_count in value.items():
        code = str(raw_code or "").strip().upper()
        count = _non_negative_int(raw_count)
        if code in _AUTOMATED_PRICE_STATUS_CODES and count > 0:
            normalized.append((code, count))
    return tuple(sorted(normalized))


def _load_automated_wettfinder_document(
    path: Union[str, Path] = AUTOMATED_WETTFINDER_PATH,
    *,
    now: Optional[datetime] = None,
    max_age: timedelta = AUTOMATED_WETTFINDER_MAX_AGE,
    allow_nhl_night: bool = False,
) -> Optional[tuple[dict, datetime, list]]:
    """Load one fresh artifact and project naturally expired live rows."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if (
        not isinstance(document, dict)
        or document.get("version") != AUTOMATED_WETTFINDER_VERSION
        or document.get("betting_policy_version") != BETTING_POLICY_VERSION
        or document.get("selection_policy_version")
        != AUTOMATED_SELECTION_POLICY_VERSION
        or not isinstance(document.get("bookmaker_data_used"), bool)
        or document.get("quote_required") is not True
        or document.get("run_status") not in {"completed", "degraded"}
        or isinstance(document.get("operational_error_count"), bool)
        or not isinstance(document.get("operational_error_count"), int)
        or document.get("operational_error_count") < 0
        or (
            document.get("run_status") == "completed"
            and document.get("operational_error_count") != 0
        )
        or (
            document.get("run_status") == "degraded"
            and document.get("operational_error_count") < 1
        )
    ):
        return None
    generated = _parse_iso(document.get("generated_at"))
    if generated is None or generated.tzinfo is None:
        return None
    generated = generated.astimezone(timezone.utc)
    age = current - generated
    if age.total_seconds() < 0 or age > max_age:
        return None
    candidates = document.get("candidates")
    if (
        not isinstance(candidates, list)
        or len(candidates) > MAX_AUTOMATED_RECOMMENDATIONS
    ):
        return None
    sources = document.get("sources")
    if not isinstance(sources, dict):
        return None
    challenge_release_candidates = document.get(
        "challenge_release_candidates"
    )
    if (
        not isinstance(challenge_release_candidates, list)
        or len(challenge_release_candidates)
        > MAX_AUTOMATED_CHALLENGE_RELEASE_CANDIDATES
    ):
        return None
    source_for_row = {
        "football_challenge": "football",
        "tennis_shadow": "tennis",
        "esports_shadow": "esports",
    }
    for row in candidates:
        if not isinstance(row, dict):
            return None
        source_name = source_for_row.get(str(row.get("source") or ""))
        source_status = sources.get(source_name) if source_name else None
        operational_errors = (
            source_status.get("operational_error_count")
            if isinstance(source_status, dict)
            else None
        )
        if (
            source_name is None
            or isinstance(operational_errors, bool)
            or not isinstance(operational_errors, int)
            or operational_errors != 0
        ):
            return None
    football_source = sources.get("football")
    football_operational_errors = (
        football_source.get("operational_error_count")
        if isinstance(football_source, dict)
        else None
    )
    if challenge_release_candidates and (
        isinstance(football_operational_errors, bool)
        or not isinstance(football_operational_errors, int)
        or football_operational_errors != 0
    ):
        return None
    model_candidates = document.get("model_candidates")
    if (
        not isinstance(model_candidates, list)
        or len(model_candidates) > MAX_AUTOMATED_MODEL_CANDIDATES
    ):
        return None
    # Validate optional provenance before Python equality can conflate JSON
    # schema 1 with true/1.0 across model and price/challenge overlays. Invalid
    # identity retains the existing whole-document integrity failure; a
    # genuinely absent legacy field or missing/low quote is not such a failure.
    for collection in (model_candidates, candidates, challenge_release_candidates):
        for row in collection:
            if not isinstance(row, dict):
                return None
            try:
                _automated_model_version(row)
            except ValueError:
                return None
            if "context_ref" in row:
                try:
                    ContextReference.from_dict(row["context_ref"])
                except ValueError:
                    return None
    sport_counts: dict[str, int] = {}
    scheduled_by_key: dict[str, datetime] = {}
    for row in model_candidates:
        if not isinstance(row, dict):
            return None
        sport = str(row.get("sport") or "").strip()
        if not sport:
            return None
        normalized = sport.casefold().replace("ß", "ss")
        # Enlarging the catalog is not permission to publish an unimplemented
        # sport/model contract. Team sports use only the exact snapshot-bound
        # research contract; Cricket and other unsupported sports stay excluded.
        expected_source = {
            "fussball": "football_challenge",
            "tennis": "tennis_shadow",
            "e-sport": "esports_shadow",
            "basketball": TEAM_RESEARCH_SOURCE,
            "eishockey": TEAM_RESEARCH_SOURCE,
        }.get(normalized)
        if expected_source is None or row.get("source") != expected_source:
            return None
        sport_counts[normalized] = sport_counts.get(normalized, 0) + 1
    if sport_counts.get("fussball", 0) > MAX_AUTOMATED_FOOTBALL_CANDIDATES:
        return None
    if any(
        count > MAX_AUTOMATED_OTHER_CANDIDATES_PER_SPORT
        for sport, count in sport_counts.items()
        if sport != "fussball"
    ):
        return None
    model_keys = [
        str(row.get("key") or "").strip()
        for row in model_candidates
        if isinstance(row, dict)
    ]
    strict_keys = [
        str(row.get("key") or "").strip()
        for row in candidates
        if isinstance(row, dict)
    ]
    challenge_release_keys = [
        str(row.get("key") or "").strip()
        for row in challenge_release_candidates
        if isinstance(row, dict)
    ]
    if (
        len(model_keys) != len(model_candidates)
        or len(strict_keys) != len(candidates)
        or any(not key for key in [*model_keys, *strict_keys])
        or len(set(model_keys)) != len(model_keys)
        or len(set(strict_keys)) != len(strict_keys)
        or len(challenge_release_keys) != len(challenge_release_candidates)
        or any(not key for key in challenge_release_keys)
        or len(set(challenge_release_keys)) != len(challenge_release_keys)
        or any(key not in model_keys for key in strict_keys)
        or any(key not in model_keys for key in challenge_release_keys)
        or [key for key in model_keys if key in set(strict_keys)] != strict_keys
        or [
            key for key in model_keys if key in set(challenge_release_keys)
        ]
        != challenge_release_keys
    ):
        return None
    model_by_key = {
        str(row.get("key") or "").strip(): row
        for row in model_candidates
    }
    for strict_row in candidates:
        model_row = model_by_key[str(strict_row.get("key") or "").strip()]
        overlay_fields = {"status", "evidence_stage", "release_contract"}
        strict_decision = {
            key: value
            for key, value in strict_row.items()
            if key not in overlay_fields
        }
        model_decision = {
            key: value
            for key, value in model_row.items()
            if key not in overlay_fields
        }
        if strict_decision != model_decision:
            return None
        if strict_row.get("source") == "football_challenge":
            if (
                strict_row.get("evidence_stage") != "RELEASED"
                or strict_row.get("release_contract")
                != AUTOMATED_FOOTBALL_RELEASE_CONTRACT
                or model_row.get("evidence_stage") != "SHADOW"
                or "release_contract" in model_row
            ):
                return None
        elif (
            strict_row.get("evidence_stage") != model_row.get("evidence_stage")
            or strict_row.get("release_contract")
            != model_row.get("release_contract")
        ):
            return None
    for strict_row in challenge_release_candidates:
        if strict_row.get("source") != "football_challenge":
            return None
        model_row = model_by_key[
            str(strict_row.get("key") or "").strip()
        ]
        overlay_fields = {"status", "evidence_stage", "release_contract"}
        strict_decision = {
            key: value
            for key, value in strict_row.items()
            if key not in overlay_fields
        }
        model_decision = {
            key: value
            for key, value in model_row.items()
            if key not in overlay_fields
        }
        if (
            strict_decision != model_decision
            or strict_row.get("status") != "RECOMMENDED"
            or strict_row.get("evidence_stage") != "RELEASED"
            or strict_row.get("release_contract")
            != AUTOMATED_FOOTBALL_RELEASE_CONTRACT
            or model_row.get("evidence_stage") != "SHADOW"
            or "release_contract" in model_row
            or not _football_recommendation_release_eligible(strict_row)
        ):
            return None
    try:
        target = date.fromisoformat(str(document.get("target_search_date")))
    except (TypeError, ValueError):
        return None
    local = current.astimezone(ZURICH_TZ)
    expected_target = local.date()
    night = (allow_nhl_night and target + timedelta(days=1) == expected_target
             and generated.astimezone(ZURICH_TZ).date() == target)
    if target != expected_target and not night:
        return None
    next_day_sports = automated_next_day_sports(document, target)
    next_day = target + timedelta(days=1)
    # Tips and the 15K list stay on the match day; only model rows may list the next day.
    for strict_row in (*candidates, *challenge_release_candidates):
        strict_start = _parse_iso(strict_row.get("scheduled_start"))
        if (
            strict_start is not None
            and strict_start.tzinfo is not None
            and strict_start.astimezone(ZURICH_TZ).date() != target
        ):
            return None
    from market_consensus import floor_only_pricing
    floor_policy = floor_only_pricing()
    # Price evidence may reject every model candidate. Under the old contract a
    # published candidate still requires bookmaker data, but zero candidates
    # does not imply that no bookmaker price was observed. Under the floor an
    # unpriced tip stays visible, also on a run without any observed quote.
    if (
        not floor_policy
        and (candidates or challenge_release_candidates)
        and document["bookmaker_data_used"] is not True
    ):
        return None
    # Owner decision 23.10.2026 (docs/audits/2026-10-23-preisregel-1-20.md): a
    # public tip without any observed quote stays visible ("UNPRICED"); only a
    # quote below 1.20 withholds it. The old contract needs an executable price.
    accepted_price_status = (
        {"PLAYABLE", "UNPRICED", "UNAVAILABLE"} if floor_policy else {"PLAYABLE"})
    # Owner decision 25.10.2026 (Gesamtaudit, Massnahme 1): under the floor
    # policy a price or status inconsistency withholds that row and its strict
    # copies, never the whole document; structural and identity defects still
    # fail closed for the document. The old contract keeps the whole-document
    # rule.
    dropped_strict_keys: set[str] = set()
    inconsistent_model_keys: set[str] = set()
    withheld_next_day_keys: set[str] = set()

    def listed_next_day_row(row: dict) -> bool:
        """A model row on the declared next day of its sport (Folgetag).

        Such a row is shown only in the model list and can never be a tip or a
        15K row (strict rows must be on the match day, checked above). An
        invalid one is therefore withheld alone instead of failing today's
        document (owner rule "Ein Fehler dort lässt heute unverändert").
        Structure, identity and the next-day declaration stay document-wide.
        """
        sport = str(row.get("sport") or "").strip().casefold().replace("ß", "ss")
        scheduled = _parse_iso(row.get("scheduled_start"))
        if (
            sport not in next_day_sports
            or scheduled is None
            or scheduled.tzinfo is None
            or scheduled.astimezone(timezone.utc) <= generated
            or scheduled.astimezone(ZURICH_TZ).date() != next_day
        ):
            return False
        if row.get("source") != TEAM_RESEARCH_SOURCE:
            return True
        # Native NHL within the run's overnight horizon belongs to the match day.
        from team_sport_forecasts import automatic_team_sport_day
        snapshot = row.get("team_sport_snapshot")
        return not automatic_team_sport_day(
            starts_at=scheduled, now=generated, target_date=target,
            sport=snapshot.get("sport") if isinstance(snapshot, dict) else None,
            provider=row.get("fixture_source"),
        )

    for row in [*candidates, *challenge_release_candidates]:
        if (
            not isinstance(row, dict)
            or row.get("status") != "RECOMMENDED"
            or not _supported_automated_strict_source(row)
        ):
            return None
        key = str(row.get("key") or "").strip()
        inconsistent = row.get("reference_price_status") not in accepted_price_status
        quote = MarketConsensus.from_dict(row.get("reference_quote"))
        # A public tip republished by a price refresh (25.10.2026) carries the
        # refresh's evaluation clock; its quote was observed after the scan, so
        # the scan clock would classify it UNPRICED.
        price_evaluated_at = generated
        if not inconsistent and "reference_price_evaluated_at" in row:
            evaluated = _parse_iso(row["reference_price_evaluated_at"])
            if evaluated is None or evaluated.tzinfo is None or row.get("reference_quote") is None:
                inconsistent = True
            else:
                price_evaluated_at = evaluated.astimezone(timezone.utc)
                if not generated <= price_evaluated_at <= current:
                    inconsistent = True
        if not inconsistent:
            status = wettfinder_reference_price_status(
                quote,
                row.get("minimum_odds"),
                candidate=row,
                now=price_evaluated_at,
            )
            if row.get("reference_price_status") != "PLAYABLE":
                # Unpriced under the floor policy: no execution fields, no quote
                # below the floor, and any stored quote bound to this candidate.
                inconsistent = (
                    status.code == "BELOW_FLOOR"
                    or any(field in row for field in _REFERENCE_EXECUTION_FIELDS)
                    or (quote is not None and not quote_matches_candidate(quote, row))
                )
            else:
                inconsistent = (
                    not quote_matches_candidate(quote, row)
                    or status.code != "PLAYABLE"
                    or not _reference_execution_matches_row(row, quote, status)
                )
        if inconsistent:
            if not floor_policy:
                return None
            dropped_strict_keys.add(key)
    for row in model_candidates:
        key = str(row.get("key") or "").strip()
        listed_next = listed_next_day_row(row)
        if (
            not isinstance(row, dict)
            or row.get("status") != "MODEL_SELECTION"
            or any(
                field in row
                for field in ("offered_odds", "bookmaker_odds", "n1bet_odds")
            )
        ):
            if listed_next:
                withheld_next_day_keys.add(key)
                continue
            return None
        if row.get('source') == TEAM_RESEARCH_SOURCE:
            from team_sport_forecasts import research_revision_clock
            revision_clock = research_revision_clock(row, document, generated=generated, current=current)
            if not valid_research_row(row, now=revision_clock):
                if listed_next:
                    withheld_next_day_keys.add(key)
                    continue
                return None
            from team_sport_forecasts import automatic_team_sport_day
            if not listed_next and not automatic_team_sport_day(
                    starts_at=_parse_iso(row['scheduled_start']), now=generated,
                    target_date=target, sport=row['team_sport_snapshot']['sport'], provider=row['fixture_source']):
                return None
            scheduled_by_key[row['key']] = _parse_iso(row['scheduled_start'])
            continue
        probability = row.get("probability")
        haircut = row.get("probability_haircut")
        if not _valid_probability(probability) or not _valid_haircut(
            haircut,
            float(probability),
        ):
            if listed_next:
                withheld_next_day_keys.add(key)
                continue
            return None
        expected_minimum = _minimum_odds(float(probability), float(haircut))
        supplied_minimum = row.get("minimum_odds")
        if (
            expected_minimum is None
            or isinstance(supplied_minimum, bool)
            or not isinstance(supplied_minimum, (int, float))
            or abs(float(supplied_minimum) - expected_minimum) > 0.011
        ):
            if listed_next:
                withheld_next_day_keys.add(key)
                continue
            return None
        scheduled = _parse_iso(row.get("scheduled_start"))
        if (
            scheduled is None
            or scheduled.tzinfo is None
            or scheduled.astimezone(timezone.utc) <= generated
            or not (scheduled.astimezone(ZURICH_TZ).date() == target or listed_next)
        ):
            return None
        quote_payload = row.get("reference_quote")
        price_evaluated_at = generated
        inconsistent = False
        if "reference_price_evaluated_at" in row:
            evaluated = _parse_iso(row["reference_price_evaluated_at"])
            if evaluated is None or evaluated.tzinfo is None or quote_payload is None:
                inconsistent = True
            else:
                price_evaluated_at = evaluated.astimezone(timezone.utc)
                # A display-only refresh has its own clock; it must not backdate a
                # price decision or claim a future observation as already evaluated.
                if not generated <= price_evaluated_at <= current:
                    inconsistent = True
        if not inconsistent and quote_payload is not None:
            quote = MarketConsensus.from_dict(quote_payload)
            if not quote_matches_candidate(quote, row):
                inconsistent = True
            else:
                status = wettfinder_reference_price_status(
                    quote,
                    supplied_minimum,
                    candidate=row,
                    now=price_evaluated_at,
                )
                if (
                    row.get("reference_price_status") != status.code
                    or not _reference_execution_matches_row(row, quote, status)
                ) and not _legacy_observation_row_accepted(row, status):
                    inconsistent = True
        elif not inconsistent and (
            row.get("reference_price_status") != "UNAVAILABLE"
            or any(field in row for field in _REFERENCE_EXECUTION_FIELDS)
        ):
            inconsistent = True
        if inconsistent:
            if not floor_policy and not listed_next:
                return None
            inconsistent_model_keys.add(key)
            continue
        scheduled_by_key[key] = scheduled.astimezone(timezone.utc)

    active_model_keys = {
        key for key, scheduled in scheduled_by_key.items()
        if scheduled > current
    }
    projected_document = dict(document)
    projected_document["model_candidates"] = [
        row for row in model_candidates
        if str(row.get("key") or "").strip() in active_model_keys
    ]
    if night:
        # Only fixtures originally owned by the NHL overnight run survive
        # midnight. Never revive yesterday's tips, previews or ticket pool.
        from team_sport_forecasts import automatic_team_sport_day
        pending = [r for r in projected_document["model_candidates"]
                   if r.get("source") == TEAM_RESEARCH_SOURCE and r.get("fixture_source") == "NHL"
                   and automatic_team_sport_day(starts_at=_parse_iso(r["scheduled_start"]), now=generated,
                                               target_date=target, sport="ice_hockey", provider="NHL")]
        from nhl_markets import regulation_models
        goals = tuple(m for m in regulation_models(document.get("nhl_regulation_v1", ()), current)
                      if m.modeled <= generated and automatic_team_sport_day(
                          starts_at=m.start, now=generated, target_date=target, sport="ice_hockey", provider="NHL"))
        if not pending and not goals:
            return None
        return {"target_search_date": target.isoformat(), "model_candidates": pending,
                "nhl_overnight_goals": goals}, generated, []
    projected_candidates = [
        row for row in candidates
        if str(row.get("key") or "").strip() in active_model_keys
        and str(row.get("key") or "").strip() not in dropped_strict_keys
    ]
    projected_document["candidates"] = projected_candidates
    projected_document["challenge_release_candidates"] = [
        row for row in challenge_release_candidates
        if str(row.get("key") or "").strip() in active_model_keys
        and str(row.get("key") or "").strip() not in dropped_strict_keys
    ]
    withheld = len(inconsistent_model_keys | dropped_strict_keys)
    projected_document["price_inconsistent_rows"] = withheld
    if withheld or withheld_next_day_keys:
        import logging
        logger = logging.getLogger(__name__)
        if withheld:
            logger.warning(
                "automated wettfinder document: %d row(s) withheld for an inconsistent price status",
                withheld,
            )
        if withheld_next_day_keys:
            logger.warning(
                "automated wettfinder document: %d invalid next-day row(s) withheld",
                len(withheld_next_day_keys),
            )
    return projected_document, generated, projected_candidates


def automated_wettfinder_status(
    path: Union[str, Path] = AUTOMATED_WETTFINDER_PATH,
    *,
    now: Optional[datetime] = None,
    max_age: timedelta = AUTOMATED_WETTFINDER_MAX_AGE,
    _loaded: Optional[tuple[dict, datetime, list]] = None,
) -> Optional[AutomatedWettfinderStatus]:
    """Return validated scan facts even when no market passed every gate."""
    loaded = (
        _loaded
        if _loaded is not None
        else _load_automated_wettfinder_document(
            path,
            now=now,
            max_age=max_age,
        )
    )
    if loaded is None:
        return None
    document, generated, candidates = loaded
    football = document.get("football")
    if not isinstance(football, dict):
        football = {}
    sources = document.get("sources")
    football_source = sources.get("football") if isinstance(sources, dict) else {}
    if not isinstance(football_source, dict):
        football_source = {}
    last_discovery = _parse_iso(football.get("last_discovery_at"))
    if last_discovery is not None:
        if last_discovery.tzinfo is None:
            last_discovery = None
        else:
            last_discovery = last_discovery.astimezone(timezone.utc)
    base_candidates = _non_negative_int(football.get("base_candidates"))
    context_scope_value = football.get("context_scope_complete")
    context_statuses = _validated_football_context_statuses(football)
    context_accounting_available = context_statuses is not None
    context_scope_complete = (
        context_scope_value is True
        if isinstance(context_scope_value, bool)
        else base_candidates == 0
    )
    partial_team_sport_days = []
    if isinstance(sources, dict):
        for sport, label in (("basketball", "Basketball"), ("ice_hockey", "Eishockey")):
            source = sources.get(sport)
            if not isinstance(source, dict):
                continue
            next_day = source.get("next_day")
            current_partial = _non_negative_int(source.get("operational_error_count")) > 0
            preview_partial = (isinstance(next_day, dict)
                               and _non_negative_int(next_day.get("partial_errors")) > 0)
            if current_partial or preview_partial:
                scope = ("Tageslauf und Vorschau" if current_partial and preview_partial
                         else "Tageslauf" if current_partial else "Vorschau")
                partial_team_sport_days.append((label, scope))
    return AutomatedWettfinderStatus(
        generated_at=generated,
        target_search_date=(
            str(document.get("target_search_date"))
            if document.get("target_search_date")
            else None
        ),
        football_search_date=(
            str(football.get("search_date"))
            if football.get("search_date")
            else None
        ),
        last_discovery_at=last_discovery,
        football_status=str(football.get("status") or "unknown"),
        discovery_scope=_non_negative_int(
            football_source.get("discovery_scope")
        ),
        fixtures_found=_non_negative_int(football.get("fixtures_found")),
        fixtures_modeled=_non_negative_int(football.get("fixtures_modeled")),
        base_candidates=base_candidates,
        base_fixture_count=_non_negative_int(football.get("base_fixture_count")),
        context_fixtures=_non_negative_int(football.get("context_fixtures")),
        context_verified_fixtures=_non_negative_int(
            football.get("context_verified_fixtures")
        ),
        context_data_incomplete_fixtures=_non_negative_int(
            football.get("context_data_incomplete_fixtures")
        ),
        context_unchecked_fixtures=_non_negative_int(
            football.get("context_unchecked_fixtures")
        ),
        deferred_context_fixtures=_non_negative_int(
            football.get("deferred_context_fixtures")
        ),
        context_scope_complete=context_scope_complete,
        context_accounting_available=context_accounting_available,
        operational_error_count=_non_negative_int(
            document.get("operational_error_count")
        ),
        approved_candidates=_non_negative_int(
            football.get("approved_candidates")
        ),
        candidate_count=len(candidates),
        model_candidate_count=len(document.get("model_candidates") or []),
        bookmaker_data_used=document["bookmaker_data_used"],
        price_checked_count=_non_negative_int(
            football_source.get("price_checked_count")
        ),
        reference_quote_count=_non_negative_int(
            football_source.get("reference_quote_count")
        ),
        price_status_counts=_price_status_counts(
            football_source.get("price_status_counts")
        ),
        football_operational_error_count=_non_negative_int(
            football_source.get("operational_error_count")
        ),
        price_inconsistent_rows=_non_negative_int(
            document.get("price_inconsistent_rows")
        ),
        partial_team_sport_days=tuple(partial_team_sport_days),
    )


def _model_row_context_complete(row: dict) -> Optional[bool]:
    direct = row.get("context_complete")
    if isinstance(direct, bool):
        return direct
    context = row.get("context")
    if not isinstance(context, dict):
        return None
    value = context.get("release_context_complete")
    return value if isinstance(value, bool) else None


def _football_recommendation_release_eligible(row: dict) -> bool:
    from challenge_engine import CHALLENGE_PREDICTION_VERSION
    if (row.get("prediction_version") != CHALLENGE_PREDICTION_VERSION
            or row.get("validation_prediction_version") != CHALLENGE_PREDICTION_VERSION):
        return False
    context = row.get("context")
    evidence_values = tuple(
        row.get(field)
        for field in (
            "paired_loss_mean",
            "paired_loss_hac_standard_error",
            "paired_loss_lower_confidence_bound",
            "paired_loss_p_value",
            "fdr_q_value",
        )
    )
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        for value in evidence_values
    ):
        return False
    mean_advantage, standard_error, lower_bound, p_value, q_value = (
        float(value) for value in evidence_values
    )
    from challenge_engine import context_release_eligible, hypothesis_count_is_catalog_multiple
    return (
        isinstance(context, dict)
        and context_release_eligible(context)
        and row.get("model_scope") == "same_competition"
        and row.get("context_stale") is False
        and row.get("statistical_release_passed") is True
        and (
            str(row.get("evidence_stage") or "").upper() != "RELEASED"
            or row.get("release_contract")
            == AUTOMATED_FOOTBALL_RELEASE_CONTRACT
        )
        and hypothesis_count_is_catalog_multiple(row.get("tested_hypotheses"))
        and -1.0 <= mean_advantage <= 1.0
        and 0.0 <= standard_error <= 1.0
        and 0.0 < lower_bound <= mean_advantage + 1e-9
        and 0.0 <= p_value <= q_value + 1e-9
        and q_value <= AUTOMATED_VALIDATION_FDR_ALPHA
    )


def _automated_model_version(row: dict) -> Optional[str]:
    """Retain the actual producer identity; absent legacy metadata stays unknown."""
    model = row.get('model_version')
    if row.get('source') != 'football_challenge':
        return model
    prediction = row.get('prediction_version')
    if any(value is not None and (not isinstance(value, str) or not value.strip())
           for value in (model, prediction)):
        raise ValueError('Invalid football model identity')
    if model is not None and prediction is not None and model != prediction:
        raise ValueError('Conflicting football model identities')
    return model if model is not None else prediction


def _saved_football_history_lookup(state, *, search_date: date):
    """Reuse this document's per-fixture display data, never current provider history."""
    if not isinstance(state, dict) or state.get('search_date') != search_date.isoformat():
        return None
    results = state.get('football_recent_results')
    if not isinstance(results, dict) or not results:
        return None
    cache = {}

    def lookup(identity):
        from football_customer_facts import validated_football_recent_results
        # Many markets use the same fixture and model cutoff; validate and
        # copy the bounded list once per identity in this document read.
        key = tuple(identity.get(field) for field in (
            'fixture_id', 'home_id', 'away_id', 'scheduled_start', 'model_scope', 'input_cutoff_at',
        ))
        if key not in cache:
            cache[key] = validated_football_recent_results(results.get(str(key[0])), identity=identity)
        return cache[key]

    return lookup


def _automated_analysis_fields(row: dict, *, now: datetime, saved_football_history=None) -> dict:
    """Optional presentation metadata never changes model/release eligibility."""
    analysis = read_football_analysis(row, now=now)
    if (analysis is not None and row.get('source') == 'football_challenge'
            and saved_football_history is not None and 'customer_recent_results' not in analysis['basis']):
        recent = saved_football_history(analysis['identity'])
        if recent is not None:
            analysis['basis']['customer_recent_results'] = recent
    return {
        "analysis_evidence": analysis,
        "home_team_id": row.get("home_id"),
        "away_team_id": row.get("away_id"),
        "model_scope": row.get("model_scope"),
        "modeled_at": row.get("modeled_at"),
        "input_cutoff_at": row.get("input_cutoff_at"),
        "model_version": _automated_model_version(row),
        "fixture_source": row.get("fixture_source"),
        "provider_event_id": row.get("provider_event_id"),
        "competitor_a_id": row.get("competitor_a_id"),
        "competitor_b_id": row.get("competitor_b_id"),
        "context_evidence": row.get("context_evidence") if isinstance(row.get("context_evidence"), dict) else None,
        "selection_rank": validated_selection_rank(row.get("selection_rank")),
    }


def _saved_football_price_bound(row: dict, published: dict, *, now: datetime) -> Optional[dict]:
    """Retain the ledger's price proof only on its original candidate revision."""
    bound = valid_football_range_price_bound(published.get('reference_price_bound'), row, now=now)
    if bound is None:
        return None
    if any(type(published.get(field)) is not int for field in ('fixture_id', 'home_id', 'away_id')):
        return None
    identity = (
        'source', 'event_identity', 'candidate_id', 'fixture_id', 'home_id', 'away_id', 'home_team', 'away_team',
        'market_key', 'selection', 'model_version', 'prediction_version', 'policy_version', 'model_scope', 'evidence_stage',
        'probability', 'probability_haircut',
    )
    clocks = ('scheduled_start', 'modeled_at', 'input_cutoff_at')
    if (any(row.get(field) != published.get(field) for field in identity)
            or any(_parse_iso(row.get(field)) != _parse_iso(published.get(field)) for field in clocks)):
        return None
    return bound


def _complete_saved_football_view(document: dict, rows: list, *, now: datetime) -> list:
    """Re-select saved producer rows, never recalculate or rewrite predictions.

    Older writers persisted a lossy cross-market probability filter. The raw
    producer pool is optional; malformed/legacy state keeps the validated
    ledger unchanged. Prices are overlaid only after price-blind selection.
    """
    from challenge_engine import MARKET_BY_KEY
    from wettfinder_automation import (
        _football_record_selection_rank, _persisted_football_records, select_catalog_candidates,
    )

    state = document.get('football')
    target = now.astimezone(ZURICH_TZ).date()
    if (not isinstance(state, dict) or state.get('status') not in {'completed', 'degraded'}
            or state.get('search_date') != target.isoformat()):
        return rows
    statuses = _validated_football_context_statuses(state)
    producer = state.get('discovery_model_version')
    raw = state.get('candidates')
    if (statuses is None or not isinstance(producer, str) or not producer.strip()
            or not isinstance(raw, list) or not raw or len(raw) > MAX_AUTOMATED_FOOTBALL_CANDIDATES):
        return rows
    complete = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        identifiers = tuple(row.get(field) for field in ('fixture_id', 'home_id', 'away_id'))
        if (any(type(value) is not int or value <= 0 for value in identifiers)
                or identifiers[1] == identifiers[2]
                or statuses.get(str(identifiers[0])) != 'verified'
                or row.get('source') != 'football_challenge'
                or row.get('status') != 'PRICE_REQUIRED'
                or row.get('evidence_stage') != 'SHADOW'
                or row.get('policy_version') != BETTING_POLICY_VERSION
                or row.get('market_key') not in MARKET_BY_KEY
                or row.get('event_identity') != f'football:{identifiers[0]}'
                or not isinstance(row.get('key'), str) or not row['key'].strip()
                or _football_record_selection_rank(row) is None):
            continue
        try:
            if _automated_model_version(row) != producer:
                continue
            if 'context_ref' in row:
                ContextReference.from_dict(row['context_ref'])
        except ValueError:
            continue
        modeled, cutoff = (_parse_iso(row.get(field)) for field in ('modeled_at', 'input_cutoff_at'))
        if (modeled is None or cutoff is None or modeled.tzinfo is None or cutoff.tzinfo is None
                or not cutoff <= modeled <= now or read_football_analysis(row, now=now) is None):
            continue
        probability, haircut, minimum = (row.get(field) for field in (
            'probability', 'probability_haircut', 'minimum_odds'))
        if (not _valid_probability(probability) or not _valid_haircut(haircut, probability)
                or type(minimum) not in (int, float) or not 1. < minimum < 1000.):
            continue
        expected = _minimum_odds(probability, haircut)
        if expected is None or abs(minimum - expected) > .011:
            continue
        complete.append(row)
    keys = [row['key'] for row in complete]
    previous = [row for row in rows if row.get('source') == 'football_challenge']
    # Do not replace an intact ledger with a partial or ambiguous raw copy.
    if (not complete or len(set(keys)) != len(keys)
            or not {row.get('key') for row in previous} <= set(keys)):
        return rows
    persisted = _persisted_football_records(
        {**state, 'candidates': complete}, field_name='candidates', now=now,
        target_date=target, limit=None, basic_only=False,
    )
    if not {row.get('key') for row in previous} <= {row['key'] for row in persisted}:
        return rows
    selected = select_catalog_candidates(persisted, now=now, target_date=target, preserve_order=True)
    from quote_publication import latest_reference_quotes
    shared = document.get('riskobet_price_observations')
    shared = shared if isinstance(shared, list) and len(shared) <= MAX_AUTOMATED_MODEL_CANDIDATES else []
    quotes = latest_reference_quotes(selected, {}, shared_rows=[*rows, *complete, *shared], now=now)
    published_by_key = {row['key']: row for row in previous}
    restored = []
    for row in selected:
        quote = quotes.get(row.get('candidate_id'))
        row = {**row, 'reference_quote': quote.to_dict() if quote is not None else None}
        # Raw model rows are not the authority for stage-2 market evidence.
        row.pop('reference_price_bound', None)
        bound = _saved_football_price_bound(row, published_by_key.get(row['key'], {}), now=now)
        if bound is not None:
            row['reference_price_bound'] = bound
        restored.append(row)
    return [*restored, *(row for row in rows if row.get('source') != 'football_challenge')]


def automated_wettfinder_forecasts(
    path: Union[str, Path] = AUTOMATED_WETTFINDER_PATH,
    *,
    now: Optional[datetime] = None,
    max_age: timedelta = AUTOMATED_MODEL_MAX_AGE,
    _loaded: Optional[tuple[dict, datetime, list]] = None,
) -> List[ModelSignal]:
    """Read the calculated model catalog independently of bookmaker price.

    These rows are deliberately separate from ``automated_wettfinder_signals``:
    a missing or too-low bookmaker quote must never erase a model forecast.
    Football rows require a verified, candidate-specific context record even
    when another league in the broad scan was incomplete. The evidence stage
    remains authoritative, so a Shadow/Research selection cannot become an
    Echtgeld tip through this API.
    """

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    loaded = (
        _loaded
        if _loaded is not None
        else _load_automated_wettfinder_document(
            path,
            now=current,
            max_age=max_age,
        )
    )
    if loaded is None:
        return []
    document, _generated, _priced_candidates = loaded
    from forecast_price_checks import valid_price_check_time
    price_attempts = document.get("price_check_attempts")
    price_attempts = price_attempts if isinstance(price_attempts, dict) else {}
    rows = document.get("model_candidates")
    if not isinstance(rows, list):
        return []
    # The snapshot is immutable, but the source may have verified a fixture
    # change since publication. Do not surface or reprice its superseded row.
    from esports_shadow import invalidated_esports_matches
    superseded = {str(ident) for ident in invalidated_esports_matches(
        (row.get('provider_event_id') for row in rows if isinstance(row, dict)
         and row.get('source') == 'esports_shadow' and row.get('fixture_source') == 'pandascore'),
        db_path=ESPORTS_DB,
    )}
    if superseded:
        rows = [row for row in rows if not (isinstance(row, dict)
                and row.get('source') == 'esports_shadow' and row.get('fixture_source') == 'pandascore'
                and str(row.get('provider_event_id')) in superseded)]
    # Read-only reuse for the downstream 1.20 display floor, not model ranking.
    # Missing caches are optional; this path never refreshes provider prices.
    from team_sport_prices import attach_cached_team_prices
    rows = attach_cached_team_prices(rows, now=current, path=Path(path).parent / 'team_sport_quotes.json')
    from esports_prices import attach_cached_esports_prices
    rows = attach_cached_esports_prices(rows, now=current, path=Path(path).parent / 'esports_quotes.json')
    football = document.get("football")
    football = football if isinstance(football, dict) else {}
    football_statuses = _validated_football_context_statuses(football)
    football_context_available = football_statuses is not None
    try:
        target = date.fromisoformat(str(document.get("target_search_date")))
    except (TypeError, ValueError):
        return []
    next_day = automated_next_day(document, target)
    next_statuses = (
        _validated_football_context_statuses(document.get("football_next_day"))
        if next_day is not None
        else None
    )
    saved_history = _saved_football_history_lookup(football, search_date=target)
    next_history = (_saved_football_history_lookup(document.get("football_next_day"), search_date=next_day)
                    if next_day is not None else None)

    def next_day_row(row: object) -> bool:
        scheduled = _parse_iso(row.get("scheduled_start")) if isinstance(row, dict) else None
        return (
            next_day is not None
            and row.get("source") == "football_challenge"
            and scheduled is not None
            and scheduled.tzinfo is not None
            and scheduled.astimezone(ZURICH_TZ).date() == next_day
        )

    next_rows = [row for row in rows if next_day_row(row)]
    rows = [
        *_complete_saved_football_view(
            document, [row for row in rows if not next_day_row(row)], now=current,
        ),
        *next_rows,
    ]
    policies = _current_automated_policies()
    forecasts: List[ModelSignal] = []
    from tennis.fixture_availability import source_visible
    for row in rows:
        if not isinstance(row, dict) or not source_visible(row):
            continue
        if row.get('source') == TEAM_RESEARCH_SOURCE:
            if valid_research_row(row, now=current):
                names = ModelSignal.__dataclass_fields__
                payload = {key: value for key, value in row.items() if key in names}
                payload['event_label'] = row['event']
                checked_at = price_attempts.get(row.get("key"))
                payload["price_checked_at"] = checked_at if valid_price_check_time(
                    checked_at, row.get("modeled_at"), now=current) else None
                # Origin/start/side-bound observations never release this model.
                quote = MarketConsensus.from_dict(row.get('reference_quote'))
                payload['reference_quote'] = quote.to_dict() if quote_matches_candidate(quote, row) else None
                try:
                    forecasts.append(ModelSignal(**payload))
                except ValueError:
                    pass
            continue
        normalized_sport = (
            str(row.get("sport") or "").strip().casefold().replace("ß", "ss")
        )
        is_football = (
            row.get("source") == "football_challenge"
            or normalized_sport == "fussball"
        )
        fixture_id = row.get("fixture_id")
        is_next_day = next_day_row(row)
        row_statuses = next_statuses if is_next_day else football_statuses
        if is_football and (
            not football_context_available
            or row_statuses is None
            or isinstance(fixture_id, bool)
            or not isinstance(fixture_id, int)
            or row_statuses.get(str(fixture_id)) != "verified"
        ):
            continue
        probability = row.get("probability")
        haircut = row.get("probability_haircut")
        minimum_odds = row.get("minimum_odds")
        if (
            not _valid_probability(probability)
            or not _valid_haircut(haircut, float(probability))
            or isinstance(minimum_odds, bool)
            or not isinstance(minimum_odds, (int, float))
        ):
            continue
        stage = str(row.get("evidence_stage") or "").upper()
        policy = str(row.get("policy_version") or "").strip()
        key = str(row.get("key") or "").strip()
        label = str(row.get("label") or "").strip()
        detail = str(row.get("detail") or "").strip()
        scheduled = _parse_iso(row.get("scheduled_start"))
        if (
            stage not in {"RESEARCH", "SHADOW", "RELEASED"}
            or policy not in policies
            or not all((key, label, detail))
            or scheduled is None
        ):
            continue
        quote = MarketConsensus.from_dict(row.get("reference_quote"))
        if not quote_matches_candidate(quote, row):
            quote = None
        try:
            forecasts.append(
                ModelSignal(
                    key=key,
                    label=label,
                    probability=float(probability),
                    probability_haircut=float(haircut),
                    evidence_stage=stage,
                    policy_version=policy,
                    detail=detail,
                    scheduled_start=scheduled.astimezone(timezone.utc).isoformat(),
                    minimum_odds=float(minimum_odds),
                    source="automated_wettfinder_forecast",
                    context_ref=ContextReference.from_dict(row["context_ref"]) if "context_ref" in row else None,
                    sport=str(row.get("sport") or "").strip() or None,
                    event_label=str(row.get("event") or "").strip() or label,
                    market=str(row.get("market") or "").strip() or "Auswahl",
                    selection=str(row.get("selection") or "").strip() or label,
                    market_key=str(row.get("market_key") or "").strip() or None,
                    candidate_id=(
                        str(row.get("candidate_id") or "").strip() or key
                    ),
                    fixture_id=(
                        fixture_id
                        if isinstance(fixture_id, int)
                        and not isinstance(fixture_id, bool)
                        and fixture_id > 0
                        else None
                    ),
                    home_team=(
                        str(row.get("home_team") or "").strip() or None
                    ),
                    away_team=(
                        str(row.get("away_team") or "").strip() or None
                    ),
                    quote_provider_event_id=(
                        str(row.get("quote_provider_event_id") or "").strip()
                        or None
                    ),
                    competitor_a=(
                        str(row.get("competitor_a") or "").strip() or None
                    ),
                    competitor_b=(
                        str(row.get("competitor_b") or "").strip() or None
                    ),
                    selected_competitor=(
                        str(row.get("selected_competitor") or "").strip()
                        or None
                    ),
                    competition=row_competition(row),
                    reference_quote=quote.to_dict() if quote is not None else None,
                    reference_price_bound=valid_price_bound(row.get("reference_price_bound"), row.get("market_key")),
                    price_checked_at=(price_attempts.get(key) if valid_price_check_time(
                        price_attempts.get(key), row.get("modeled_at"), now=current) else None),
                    context_summary=(
                        str(row.get("context_summary")).strip()
                        if isinstance(row.get("context_summary"), str)
                        and str(row.get("context_summary")).strip()
                        else None
                    ),
                    context_complete=_model_row_context_complete(row),
                    **_automated_analysis_fields(row, now=current,
                                                 saved_football_history=next_history if is_next_day else saved_history),
                    statistical_release_passed=(
                        row.get("statistical_release_passed")
                        if isinstance(
                            row.get("statistical_release_passed"),
                            bool,
                        )
                        else None
                    ),
                )
            )
        except ValueError:
            continue
    return without_small_nation_unders(forecasts)


def _strict_signal_max_age() -> timedelta:
    """Age limit of the strict public tips.

    Under the old contract a public tip was an executable price decision and
    expired 150 minutes after the scan. Under the floor policy (owner decision
    25.10.2026, docs/audits/2026-10-25-tipp-nachruecken.md) it is a model
    release of the day: it lives as long as the model document, and each row's
    kick-off and target-day checks keep it current.
    """
    from market_consensus import floor_only_pricing
    return AUTOMATED_MODEL_MAX_AGE if floor_only_pricing() else AUTOMATED_WETTFINDER_MAX_AGE


def automated_wettfinder_signals(
    path: Union[str, Path] = AUTOMATED_WETTFINDER_PATH,
    *,
    now: Optional[datetime] = None,
    max_age: Optional[timedelta] = None,
    _loaded: Optional[tuple[dict, datetime, list]] = None,
) -> List[ModelSignal]:
    """Read the strict maximum-three artifact produced by systemd."""
    from market_consensus import floor_only_pricing
    floor_policy = floor_only_pricing()
    max_age = max_age or _strict_signal_max_age()
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    loaded = (
        _loaded
        if _loaded is not None
        else _load_automated_wettfinder_document(
            path,
            now=current,
            max_age=max_age,
        )
    )
    if loaded is None:
        return []
    document, _generated, candidates = loaded
    target_date = date.fromisoformat(str(document["target_search_date"]))
    football_state = document.get("football")
    football_state = football_state if isinstance(football_state, dict) else {}
    saved_history = _saved_football_history_lookup(football_state, search_date=target_date)
    football_context_statuses = _validated_football_context_statuses(
        football_state
    )
    football_publishable = (
        football_state.get("status") == "completed"
        and _non_negative_int(football_state.get("operational_error_count")) == 0
        and football_context_statuses is not None
    )

    signals: List[ModelSignal] = []
    current_policies = _current_automated_policies()
    from tennis.fixture_availability import source_visible
    for row in candidates:
        if not source_visible(row):
            continue
        row_sport = str(row.get("sport") or "").strip().casefold().replace("ß", "ss")
        row_is_football = (
            row.get("source") == "football_challenge" or row_sport == "fussball"
        )
        row_is_esports = (
            row.get("source") == "esports_shadow"
            or row_sport.replace("-", "").replace(" ", "")
            in {"esport", "esports"}
        )
        row_fixture_id = row.get("fixture_id")
        football_fixture_verified = (
            isinstance(row_fixture_id, int)
            and not isinstance(row_fixture_id, bool)
            and football_context_statuses is not None
            and football_context_statuses.get(str(row_fixture_id)) == "verified"
        )
        if (
            not isinstance(row, dict)
            or row.get("status") != "RECOMMENDED"
            or not _supported_automated_strict_source(row)
            # E-sport prices are retrieval observations, not execution proof.
            # Keep those model forecasts visible, but fail closed
            # if an inconsistent or manipulated artifact invents a strict row.
            or row_is_esports
            or (
                row_is_football
                and (
                    not football_publishable
                    or not football_fixture_verified
                    or not _football_recommendation_release_eligible(row)
                )
            )
            or any(
                field in row
                for field in ("offered_odds", "bookmaker_odds", "n1bet_odds")
            )
        ):
            continue
        probability = row.get("probability")
        haircut = row.get("probability_haircut")
        if not _valid_probability(probability):
            continue
        if not _valid_haircut(haircut, float(probability)):
            continue
        expected_minimum = _minimum_odds(float(probability), float(haircut))
        supplied_minimum = row.get("minimum_odds")
        if (
            expected_minimum is None
            or isinstance(supplied_minimum, bool)
            or not isinstance(supplied_minimum, (int, float))
            or abs(float(supplied_minimum) - expected_minimum) > 0.011
        ):
            continue
        scheduled_value = row.get("scheduled_start")
        scheduled = _parse_iso(scheduled_value)
        if (
            scheduled_value is None
            or scheduled is None
            or scheduled.tzinfo is None
            or scheduled.astimezone(timezone.utc) <= current
            or scheduled.astimezone(ZURICH_TZ).date() != target_date
        ):
            continue
        key = str(row.get("key") or "").strip()
        label = str(row.get("label") or "").strip()
        detail = str(row.get("detail") or "").strip()
        sport = str(row.get("sport") or "").strip() or None
        event_label = str(row.get("event") or "").strip() or label
        market = str(row.get("market") or "").strip() or "Auswahl"
        selection = str(row.get("selection") or "").strip() or label
        reference_quote = MarketConsensus.from_dict(row.get("reference_quote"))
        if reference_quote is not None and not quote_matches_candidate(reference_quote, row):
            continue
        if reference_quote is None and not floor_policy:
            continue
        status = wettfinder_reference_price_status(
            reference_quote,
            float(supplied_minimum),
            candidate=row,
            now=current,
        )
        if floor_policy:
            # Owner decision 23./25.10.2026: a public tip stays a tip without an
            # observed quote (UNPRICED); only a market quote below 1.20 or an
            # inconsistent execution record withholds it.
            if status.code == "BELOW_FLOOR" or not _reference_execution_matches_row(
                row, reference_quote, status,
            ):
                continue
        elif (
            status.code != "PLAYABLE"
            or not _reference_execution_matches_row(
                row,
                reference_quote,
                status,
            )
        ):
            continue
        stage = str(row.get("evidence_stage") or "").upper()
        policy = str(row.get("policy_version") or "").strip()
        if (
            not all((key, label, detail, policy))
            or policy not in current_policies
        ):
            continue
        try:
            signals.append(
                ModelSignal(
                    key=key,
                    label=label,
                    probability=float(probability),
                    probability_haircut=float(haircut),
                    evidence_stage=stage,
                    policy_version=policy,
                    detail=detail,
                    scheduled_start=(
                        scheduled.astimezone(timezone.utc).isoformat()
                        if scheduled is not None
                        else None
                    ),
                    minimum_odds=float(supplied_minimum),
                    source="automated_wettfinder",
                    context_ref=ContextReference.from_dict(row["context_ref"]) if "context_ref" in row else None,
                    sport=sport,
                    event_label=event_label,
                    market=market,
                    selection=selection,
                    market_key=str(row.get("market_key") or "").strip() or None,
                    candidate_id=(
                        str(row.get("candidate_id") or "").strip() or key
                    ),
                    fixture_id=(
                        row_fixture_id
                        if isinstance(row_fixture_id, int)
                        and not isinstance(row_fixture_id, bool)
                        and row_fixture_id > 0
                        else None
                    ),
                    home_team=(
                        str(row.get("home_team") or "").strip() or None
                    ),
                    away_team=(
                        str(row.get("away_team") or "").strip() or None
                    ),
                    quote_provider_event_id=(
                        str(row.get("quote_provider_event_id") or "").strip()
                        or None
                    ),
                    competitor_a=(
                        str(row.get("competitor_a") or "").strip() or None
                    ),
                    competitor_b=(
                        str(row.get("competitor_b") or "").strip() or None
                    ),
                    selected_competitor=(
                        str(row.get("selected_competitor") or "").strip()
                        or None
                    ),
                    competition=row_competition(row),
                    reference_quote=(
                        reference_quote.to_dict() if reference_quote is not None else None
                    ),
                    reference_price_bound=valid_price_bound(row.get("reference_price_bound"), row.get("market_key")),
                    context_summary=(
                        str(row.get("context_summary")).strip()
                        if isinstance(row.get("context_summary"), str)
                        and str(row.get("context_summary")).strip()
                        else None
                    ),
                    context_complete=_model_row_context_complete(row),
                    **_automated_analysis_fields(row, now=current, saved_football_history=saved_history),
                    statistical_release_passed=(
                        True if row_is_football else None
                    ),
                )
            )
        except ValueError:
            continue
    return signals


def automated_wettfinder_snapshot(
    path: Union[str, Path] = AUTOMATED_WETTFINDER_PATH,
    *,
    now: Optional[datetime] = None,
    max_age: timedelta = AUTOMATED_MODEL_MAX_AGE,
) -> AutomatedWettfinderSnapshot:
    """Load and derive every automatic surface collection from one document."""

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    loaded = _load_automated_wettfinder_document(
        path,
        now=current,
        max_age=max_age,
        allow_nhl_night=True,
    )
    if loaded is None:
        return AutomatedWettfinderSnapshot(None, (), ())
    if loaded[0]["target_search_date"] != current.astimezone(ZURICH_TZ).date().isoformat():
        return AutomatedWettfinderSnapshot(None, tuple(automated_wettfinder_forecasts(
            path, now=current, max_age=max_age, _loaded=loaded)), (),
            nhl_regulation=loaded[0].get("nhl_overnight_goals", ()))
    from nhl_markets import regulation_models
    today = current.astimezone(ZURICH_TZ).date()
    goals = tuple(m for m in regulation_models(loaded[0].get("nhl_regulation_v1", ()), current)
                  if m.modeled <= loaded[1] and m.start.astimezone(ZURICH_TZ).date() <= today + timedelta(days=1))
    return AutomatedWettfinderSnapshot(
        status=automated_wettfinder_status(
            path,
            now=current,
            max_age=max_age,
            _loaded=loaded,
        ),
        forecasts=tuple(
            automated_wettfinder_forecasts(
                path,
                now=current,
                max_age=max_age,
                _loaded=loaded,
            )
        ),
        # Under the old contract the strict priced ticket artifact keeps its
        # 150-minute limit and quote checks; under the floor policy the public
        # tips live as long as the model document (_strict_signal_max_age).
        signals=(tuple(
            automated_wettfinder_signals(
                path,
                now=current,
                max_age=_strict_signal_max_age(),
                _loaded=loaded,
            )
        ) if current - loaded[1] <= _strict_signal_max_age() else ()),
        tennis_previews=tuple(_tennis_next_day_previews(loaded[0], generated=loaded[1], now=current)),
        nhl_regulation=goals,
    )


def list_signals(
    tennis_db: Union[str, Path] = TENNIS_DB,
    esports_db: Union[str, Path] = ESPORTS_DB,
    jobs_dir: Union[str, Path] = JOBS_DIR,
    today: Optional[str] = None,
    scope: Optional[str] = None,
    require_esports_release: bool = True,
    automated_path: Union[str, Path] = AUTOMATED_WETTFINDER_PATH,
    now: Optional[datetime] = None,
) -> List[ModelSignal]:
    """Alle verfügbaren Modell-Signale (Fußball, Tennis, E-Sport)."""
    automatic = automated_wettfinder_signals(
        path=automated_path,
        now=now,
    )
    interactive_football = football_signals(
        jobs_dir=jobs_dir,
        scope=scope,
        now=now,
    )
    if automatic:
        candidates = automatic + interactive_football
    else:
        candidates = (
            interactive_football
            + tennis_signals(db_path=tennis_db, today=today, now=now)
            + esports_signals(
                db_path=esports_db,
                require_released=require_esports_release,
                now=now,
            )
        )
    unique: List[ModelSignal] = []
    seen: set[str] = set()
    for signal in candidates:
        if signal.key in seen:
            continue
        seen.add(signal.key)
        unique.append(signal)
    return unique
