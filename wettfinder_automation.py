"""Daily discovery plus fixture-only context refresh for BetBoy.

One broad football discovery scans every configured league once per target
date. Later timer wake-ups never repeat that league scan: they refresh only
persisted candidate fixtures inside the pre-match context window. Tennis and
E-sport reuse their own daily persisted model runs as internal evidence. The
public artifact keeps a bounded model catalog for exactly one local match day
independently of price. The first three remain the compact featured block;
additional model selections stay available below it. Bookmaker prices do not
drive the consumer catalog. The separate 15K real-money ticket path retains
its exact-price and settlement evidence until that product rule changes.
"""

from __future__ import annotations

from collections import Counter

import argparse
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta, timezone
import json
import logging
import math
import os
from pathlib import Path
import sys
from time import monotonic, perf_counter
import traceback
from typing import Any, Callable, Iterable, Mapping, Optional
import unicodedata
from zoneinfo import ZoneInfo

from betting_math import BETTING_POLICY_VERSION, minimum_recommendation_odds
from challenge_15k import (
    CHALLENGE_PREDICTION_VERSION,
    CHALLENGE_SNAPSHOT_VERSION,
    MAX_SCAN_FIXTURES,
    ChallengeDataProvider,
    challenge_leg_odds,
    refresh_discovered_candidates,
    scan_daily_challenge,
)
from challenge_engine import (
    CHALLENGE_MARKET_CATALOG_SIGNATURE,
    MARKET_BY_KEY,
    MARKET_SPECS,
    MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED,
    MODEL_SCOPE_SAME_COMPETITION,
    UNVALIDATED_TRANSFER_REASON,
    VALIDATION_FDR_ALPHA,
    ChallengeCandidate,
    ValidationMetrics,
    candidate_context_summary,
    candidate_is_forecast_credible,
    candidate_is_15k_model_eligible,
    candidate_is_credible,
    candidate_selection_rank,
    markets_mutually_exclusive,
    market_is_basic_forecast,
    select_wettfinder_catalog,
)
from config_loader import AppConfig, load_app_config
from context_sources.football_capture import capture_report_fields, capture_football_worker
from context_models.football_original_publication import original_capture_report_fields
from football_joint_worker import joint_comparison_report_fields
from football_context_decisions import decision_report_fields
from football_live_publication import capture_section, check_write_deadlines, confirm_write, previous_section, publish_live_bases
from forecast_analysis import _clock as _analysis_clock, project_football_analysis, validated_double_chance_probabilities
from selection_coherence import select_coherent_forecasts
from football_model_refresh import MODEL_REFRESH_VERSION, refresh_fixture_models
from ev_signal_sources import (
    AUTOMATED_FOOTBALL_RELEASE_CONTRACT,
    AUTOMATED_SELECTION_POLICY_VERSION,
    AUTOMATED_WETTFINDER_VERSION,
    MAX_AUTOMATED_CHALLENGE_RELEASE_CANDIDATES,
    MAX_AUTOMATED_FOOTBALL_CANDIDATES,
    MAX_AUTOMATED_MODEL_CANDIDATES,
    MAX_AUTOMATED_OTHER_CANDIDATES_PER_SPORT,
    MAX_AUTOMATED_RECOMMENDATIONS,
    ESPORTS_DB,
    ModelSignal,
    TENNIS_DB,
    _reference_execution_matches_row,
    _validated_football_context_statuses,
    automated_next_day,
    esports_signals,
    tennis_model_signals,
)
from league_catalog import ALTERNATIVE_MARKET_LEAGUES
from api_budget import APIBudgetError
from market_consensus import (
    SCHEDULED_PRICE_MIN_GAP,
    CompoundQuotes,
    MarketConsensus,
    derive_range_price_bound,
    football_range_fixture_binding,
    exact_market_target,
    fetch_football_consensus,
    fetch_tennis_h2h_consensus,
    floor_only_pricing,
    floor_price_status,
    football_team_range_price_key,
    merge_tennis_price_observations,
    quote_matches_candidate,
    valid_football_team_range_price_bound,
    wettfinder_consensus,
    wettfinder_reference_price_status,
)
from riskobet_automation import RiskSourceBatch, run_from_dict, run_riskobet
from riskobet_candidates import (
    adapt_basketball_research,
    adapt_cricket_research,
    adapt_esports_shadow,
    adapt_football_candidates,
    adapt_ice_hockey_research,
    adapt_tennis_shadow,
)
from riskobet_domain import RiskRunSnapshot, stable_event_key
from riskobet_settlement_automation import run_riskobet_settlements
from riskobet_store import DEFAULT_DB_PATH as RISKOBET_DB_PATH
from riskobet_store import DEFAULT_LATEST_PATH as RISKOBET_LATEST_PATH
from riskobet_store import FrozenRevisionError


ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "runtime_state" / "wettfinder_latest.json"
ZURICH_TZ = ZoneInfo("Europe/Zurich")
AUTOMATION_VERSION = AUTOMATED_WETTFINDER_VERSION
SELECTION_POLICY_VERSION = AUTOMATED_SELECTION_POLICY_VERSION
MAX_AUTOMATIC_FOOTBALL_CANDIDATES = MAX_AUTOMATED_FOOTBALL_CANDIDATES
MAX_AUTOMATIC_OTHER_CANDIDATES_PER_SPORT = (
    MAX_AUTOMATED_OTHER_CANDIDATES_PER_SPORT
)
MAX_AUTOMATIC_CANDIDATES = MAX_AUTOMATED_MODEL_CANDIDATES
MAX_AUTOMATIC_RECOMMENDATIONS = MAX_AUTOMATED_RECOMMENDATIONS
MAX_AUTOMATIC_PRICE_FIXTURES = 10
MAX_AUTOMATIC_MARKETS_PER_FIXTURE = 8
TENNIS_PRICE_MIN_GAP = timedelta(minutes=30)
# Owner decision 25.10.2026 (docs/audits/2026-10-25-quotenlauf-toleranz.md,
# Gesamtaudit D2): the quotes timer fires every three hours and the attempt
# stamp is written when the sport's refresh starts, some 30 seconds after the
# timer; a row is therefore due again when the nominal gap minus this
# tolerance has passed, otherwise every second run found nothing due.
SCHEDULED_PRICE_DUE_TOLERANCE = timedelta(minutes=15)
SCHEDULED_PRICE_DUE_GAP = SCHEDULED_PRICE_MIN_GAP - SCHEDULED_PRICE_DUE_TOLERANCE
MAX_AUTOMATIC_BASIC_FORECASTS = 4
MAX_AUTOMATIC_BASIC_PER_MARKET_KEY = 2
# The persisted artifact represents the currently active Zurich match day.
# Switching to tomorrow before midnight used to discard still-upcoming late
# fixtures.  A new local day is picked up naturally after midnight.
ERROR_RETRY = timedelta(minutes=25)
FOOTBALL_CONTEXT_WINDOW = timedelta(hours=2)
FOOTBALL_CONTEXT_MIN_GAP = timedelta(minutes=25)
FOOTBALL_CONTEXT_MAX_AGE = timedelta(minutes=75)
FOOTBALL_CONTEXT_BATCH_SIZE = 20
FOOTBALL_CONTEXT_MAX_BATCHES_PER_RUN = 3


def _logged_stage(stage, callback, *args, **kwargs):
    """Internal worker timing only; preserve callback results and failures.

    Entry is flushed before the work so a killed worker leaves its last stage.
    Completion means the callback returned, not that its domain status is OK.
    Neither arguments, provider messages nor returned payloads enter the log.
    """
    started = perf_counter()

    def emit(phase, *, elapsed=None):
        row = {'diagnostic': 'wettfinder_stage', 'stage': stage, 'phase': phase}
        if elapsed is not None:
            row['elapsed_seconds'] = round(elapsed, 3)
        try:
            print(json.dumps(row), file=sys.stderr, flush=True)
        except Exception:
            # Broken/closed diagnostics must not alter publication or hide the
            # original work exception. There is deliberately no log fallback.
            pass

    emit('started')
    try:
        result = callback(*args, **kwargs)
    except BaseException:
        emit('failed', elapsed=perf_counter() - started)
        raise
    emit('completed', elapsed=perf_counter() - started)
    return result


def _log_held_receipts_failure(exc, phase):
    """Name the tip-receipts step in the journal when its error is held or raised late.

    The error is raised only after the last write, far below its own stage line; the
    alarm quotes just the last journal lines. Type only, never the message.
    """
    try:
        print(json.dumps({'diagnostic': 'wettfinder_stage', 'stage': 'tip_receipts', 'phase': phase,
                          'error_type': type(exc).__name__}), file=sys.stderr, flush=True)
    except Exception:
        pass


@dataclass(frozen=True)
class FootballDueDecision:
    due: bool
    reason: str
    next_kickoff: Optional[datetime] = None
    minimum_gap: Optional[timedelta] = None


def _utc(value: Optional[datetime] = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _parse_iso(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _event_identity_name(value: object) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join(
        "".join(
            character
            if character.isalnum() and not unicodedata.combining(character)
            else " "
            for character in decomposed
        ).split()
    )


def _signal_event_identity(
    sport: str,
    signal_key: str,
    competitor_a: Optional[str],
    competitor_b: Optional[str],
    scheduled: Optional[datetime],
    *,
    fixture_source: Optional[str] = None,
    provider_event_id: Optional[str] = None,
) -> str:
    """Stable real-event identity for persisted tennis model variants."""

    normalized_sport = _event_identity_name(sport)
    native_sport = {"tennis": "tennis", "e sport": "esports", "esports": "esports"}.get(normalized_sport)
    provider = str(fixture_source or "").strip().casefold()
    native_id = str(provider_event_id or "").strip()
    allowed = {"tennis": {"espn", "sofascore", "sportstatsapi"}, "esports": {"pandascore"}}
    if native_id and provider in allowed.get(native_sport, set()):
        return stable_event_key(native_sport, provider, native_id)
    participants = sorted(
        _event_identity_name(value)
        for value in (competitor_a, competitor_b)
        if _event_identity_name(value)
    )
    if (
        normalized_sport == "tennis"
        and scheduled is not None
        and len(participants) == 2
        and participants[0] != participants[1]
    ):
        match_day = scheduled.astimezone(ZURICH_TZ).date().isoformat()
        return (
            f"tennis:{participants[0]}|{participants[1]}:"
            f"{match_day}"
        )
    return f"{str(sport or '').lower()}:{signal_key}"


def target_search_date(now: Optional[datetime] = None) -> date:
    """Return the active Zurich match day without dropping late fixtures."""
    local = _utc(now).astimezone(ZURICH_TZ)
    return local.date()


def football_due(
    previous: object,
    *,
    now: Optional[datetime] = None,
    search_date: Optional[date] = None,
    initial_compound_publication: bool = False,
) -> FootballDueDecision:
    """Decide whether the once-per-target-date league discovery is due."""
    current = _utc(now)
    target = search_date or target_search_date(current)
    if not isinstance(previous, dict):
        return FootballDueDecision(True, "no_previous_scan")
    if previous.get("search_date") != target.isoformat():
        return FootballDueDecision(True, "new_search_date")

    attempted = _parse_iso(
        previous.get("last_attempt_at") or previous.get("last_success_at")
    )
    if attempted is None:
        return FootballDueDecision(True, "invalid_previous_timestamp")
    age = current - attempted
    if age.total_seconds() < 0:
        return FootballDueDecision(True, "future_previous_timestamp")

    status = str(previous.get("status") or "")
    if status != "completed":
        if (_parse_iso(previous.get("last_discovery_at")) is not None
                and previous.get("discovery_operational_error_count") == 0):
            # A failed fixture refresh must retry that bounded pool, not turn
            # a successfully discovered day into another full-league discovery.
            return FootballDueDecision(False, "daily_discovery_current")
        return FootballDueDecision(
            age >= ERROR_RETRY,
            "retry_degraded_scan" if age >= ERROR_RETRY else "degraded_backoff",
            minimum_gap=ERROR_RETRY,
        )

    # A completed daily scan only covers the leagues configured when it ran.
    # Releasing a new league later that day must not reuse the old result.
    # Legacy states have no scope marker and get one fresh discovery.
    if previous.get("discovery_league_ids") != sorted(ALTERNATIVE_MARKET_LEAGUES):
        return FootballDueDecision(True, "league_scope_changed")
    # A same-day code deploy must not keep a discovery calculated by an older
    # prediction model, even when the league list itself is unchanged.
    if previous.get("discovery_model_version") != CHALLENGE_PREDICTION_VERSION:
        return FootballDueDecision(True, "model_version_changed")
    if previous.get("discovery_market_catalog_signature") != CHALLENGE_MARKET_CATALOG_SIGNATURE:
        return FootballDueDecision(True, "market_catalog_changed")
    if initial_compound_publication:
        return FootballDueDecision(True, "initial_compound_publication")

    return FootballDueDecision(
        False,
        "daily_discovery_current",
    )


def _value(candidate: object, name: str, default: Any = None) -> Any:
    if isinstance(candidate, dict):
        return candidate.get(name, default)
    return getattr(candidate, name, default)


def _finite_probability(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or not 0.0 < number < 1.0:
        return None
    return number


def _minimum_price(probability: float, haircut: float) -> Optional[float]:
    try:
        return minimum_recommendation_odds(
            probability * 100.0,
            probability_haircut=haircut * 100.0,
        )
    except (TypeError, ValueError):
        return None


_CHALLENGE_CANDIDATE_FIELDS = {
    field.name for field in fields(ChallengeCandidate)
}
_VALIDATION_FIELDS = {field.name for field in fields(ValidationMetrics)}


def _challenge_candidate_payload(
    candidate: object,
    *,
    keep_context: bool = False,
    require_base_eligible: bool = True,
) -> Optional[dict[str, Any]]:
    """Serialize a model candidate without trusting derived properties."""
    if not isinstance(candidate, ChallengeCandidate) or (
        require_base_eligible and not candidate.base_eligible
    ):
        return None
    payload = candidate.to_dict()
    payload.pop("base_eligible", None)
    payload.pop("eligible", None)
    payload.pop("forecast_eligible", None)
    if not keep_context:
        payload["context"] = {}
    return payload


def _challenge_candidate_from_payload(
    payload: object,
    *,
    keep_context: bool = False,
    require_base_eligible: bool = True,
) -> Optional[ChallengeCandidate]:
    """Strictly rebuild a persisted daily candidate for a fresh context pass."""
    if not isinstance(payload, dict):
        return None
    raw = {
        name: payload.get(name)
        for name in _CHALLENGE_CANDIDATE_FIELDS
    }
    validation_payload = raw.get("validation")
    if not isinstance(validation_payload, dict):
        return None
    if set(validation_payload) - _VALIDATION_FIELDS:
        return None
    try:
        raw["validation"] = ValidationMetrics(**validation_payload)
        raw["venue_samples"] = tuple(raw.get("venue_samples") or ())
        raw["form_samples"] = tuple(raw.get("form_samples") or ())
        raw["national_samples"] = tuple(raw.get("national_samples") or (0, 0))
        raw["reasons"] = list(raw.get("reasons") or [])
        raw["blocked_reasons"] = list(raw.get("blocked_reasons") or [])
        raw["context"] = (
            dict(raw.get("context") or {})
            if keep_context and isinstance(raw.get("context"), dict)
            else {}
        )
        candidate = ChallengeCandidate(**raw)
    except (TypeError, ValueError):
        return None
    if require_base_eligible and not candidate.base_eligible:
        return None
    return candidate


def _discovery_result_basis(payload, row, *, checked_at):
    """Recover the 1X2 vector for the exact deferred forecast, never a different revision."""
    fields = ('candidate_id', 'market_key', 'home_team', 'away_team', 'model_scope', 'probability')
    roles = (('fixture_id', 'fixture_id'), ('home_team_id', 'home_id'), ('away_team_id', 'away_id'))
    if (checked_at is None or not all(payload.get(key) == row.get(key) for key in fields)
            or any(type(payload.get(key)) is not int or type(row.get(alias)) is not int
                   or payload[key] <= 0 or payload[key] != row[alias] for key, alias in roles)
            or payload.get('prediction_version') != row.get('model_version')
            or (start := _analysis_clock(row.get('scheduled_start'))) is None
            or _analysis_clock(payload.get('kickoff')) != start):
        return {}
    packet = payload.get('wettfinder_result_basis')
    if not isinstance(packet, dict):
        return {}
    modeled, cutoff = (_analysis_clock(packet.get(k)) for k in ('modeled_at', 'input_cutoff_at'))
    vector = validated_double_chance_probabilities(row.get('market_key'), row.get('probability'), packet.get('vector'))
    if (vector is None or modeled is None or cutoff is None or not cutoff <= modeled <= checked_at
            or modeled >= start or packet.get('model_version') != row.get('model_version')):
        return {}
    return {'vector': list(vector), 'model_version': row['model_version'],
            'modeled_at': modeled.isoformat(), 'input_cutoff_at': cutoff.isoformat()}


def _wettfinder_discovery_payload(candidate, *, keep_context=False, model_clocks=None, previous=None):
    payload = _challenge_candidate_payload(candidate, keep_context=keep_context)
    if payload is None or payload.get('market_key') not in ('DC_1X', 'DC_X2', 'DC_12'):
        return payload
    row = {**payload, 'home_id': payload.get('home_team_id'), 'away_id': payload.get('away_team_id'),
           'scheduled_start': payload['kickoff'], 'model_version': payload.get('prediction_version')}
    if model_clocks is not None:
        modeled, cutoff = model_clocks
        seed = {**payload, 'wettfinder_result_basis': {
            'vector': getattr(candidate, 'result_probabilities', None), 'model_version': row['model_version'],
            'modeled_at': modeled, 'input_cutoff_at': cutoff,
        }}
        packet = _discovery_result_basis(seed, row, checked_at=_parse_iso(modeled)) if row['model_version'] else {}
    else:
        # Context changes do not create a model. Retain the old clock and exact identity.
        packet = _discovery_result_basis(previous, row, checked_at=_parse_iso(payload['kickoff'])) if previous else {}
    if packet:
        payload['wettfinder_result_basis'] = packet
    return payload


def _football_candidate_record(
    candidate: object,
    *,
    context_checked_at: Optional[datetime] = None,
    allow_basic: bool = False,
    customer_recent_results=None,
) -> Optional[dict[str, Any]]:
    if not isinstance(candidate, ChallengeCandidate):
        return None
    if not candidate_is_forecast_credible(candidate):
        return None
    is_basic_forecast = market_is_basic_forecast(candidate.market_key)
    # ``allow_basic`` remains in the call contract for older persisted
    # snapshots. The normal Wettfinder never excludes a credible forecast by
    # market name; usefulness is decided later by ranking and presentation.
    del allow_basic
    probability = _finite_probability(_value(candidate, "probability"))
    conservative = _finite_probability(
        _value(candidate, "conservative_probability")
    )
    if probability is None or conservative is None or conservative > probability:
        return None
    haircut = probability - conservative
    minimum_odds = _minimum_price(probability, haircut)
    kickoff = _parse_iso(_value(candidate, "kickoff"))
    candidate_id = str(_value(candidate, "candidate_id") or "").strip()
    home = str(_value(candidate, "home_team") or "").strip()
    away = str(_value(candidate, "away_team") or "").strip()
    market = str(_value(candidate, "market") or "").strip()
    selection = str(_value(candidate, "selection") or "").strip()
    if (
        minimum_odds is None
        or kickoff is None
        or not candidate_id
        or not all((home, away, market, selection))
    ):
        return None
    event = f"{home} vs {away}"
    league = str(_value(candidate, "league_name") or "Liga").strip()
    evidence_score = _value(candidate, "evidence_score")
    spread = _value(candidate, "model_spread_pp")
    detail_parts = ["Fußball-Marktmodell", league]
    if isinstance(evidence_score, (int, float)) and math.isfinite(
        float(evidence_score)
    ):
        detail_parts.append(f"Evidenz {float(evidence_score):.0f}/100")
    if isinstance(spread, (int, float)) and math.isfinite(float(spread)):
        detail_parts.append(f"Modellstreuung {float(spread):.1f} PP")
    model_scope = str(_value(candidate, "model_scope") or "")
    if model_scope == "cross_competition_provisional_forecast":
        detail_parts.append("UEFA-Heimatliga-Modell in Transfer-Prüfphase")
    market_spec = MARKET_BY_KEY.get(str(_value(candidate, "market_key") or ""))
    validation = candidate.validation
    record = {
        "key": f"wettfinder-football-{candidate_id}",
        "candidate_id": candidate_id,
        "fixture_id": _value(candidate, "fixture_id"),
        "league_id": _value(candidate, "league_id"),
        "home_team": home,
        "away_team": away,
        "home_id": _value(candidate, "home_team_id"),
        "away_id": _value(candidate, "away_team_id"),
        "market_key": _value(candidate, "market_key"),
        "sport": "Fußball",
        "event": event,
        "event_identity": f"football:{_value(candidate, 'fixture_id')}",
        "label": f"Fußball - {event} - {market}: {selection}",
        "market": market,
        "selection": selection,
        "probability": probability,
        "probability_haircut": haircut,
        "conservative_probability": conservative,
        "minimum_odds": minimum_odds,
        "evidence_stage": "SHADOW",
        "policy_version": BETTING_POLICY_VERSION,
        "prediction_version": candidate.prediction_version,
        "model_version": candidate.prediction_version,
        "validation_prediction_version": validation.prediction_version,
        "modeled_at": _utc(context_checked_at).isoformat() if context_checked_at is not None else None,
        "input_cutoff_at": _utc(context_checked_at).isoformat() if context_checked_at is not None else None,
        "scheduled_start": kickoff.isoformat(),
        "status": "PRICE_REQUIRED",
        "source": "football_challenge",
        "detail": " - ".join(detail_parts),
        "model_scope": model_scope,
        "market_kind": market_spec.kind if market_spec is not None else "other",
        "is_basic_forecast": is_basic_forecast,
        "selection_rank": list(candidate_selection_rank(candidate)),
        "statistical_release_passed": (
            validation.statistical_release_passed is True
        ),
        "paired_loss_mean": validation.paired_loss_mean,
        "paired_loss_hac_standard_error": (
            validation.paired_loss_hac_standard_error
        ),
        "paired_loss_lower_confidence_bound": (
            validation.paired_loss_lower_confidence_bound
        ),
        "paired_loss_p_value": validation.paired_loss_p_value,
        "fdr_q_value": validation.fdr_q_value,
        "tested_hypotheses": validation.tested_hypotheses,
        "context_summary": candidate_context_summary(candidate),
        "context": dict(candidate.context),
        "context_checked_at": (
            _utc(context_checked_at).isoformat()
            if context_checked_at is not None
            else None
        ),
    }
    record["analysis_evidence"] = project_football_analysis(
        record, model_basis={**vars(candidate), "customer_recent_results": customer_recent_results,
                             "modeled_at": record["modeled_at"], "input_cutoff_at": record["input_cutoff_at"]},
    )
    return record


def _first_present_candidate_list(
    payload: object,
    *field_names: str,
) -> list:
    """Use the first present schema field; an explicit empty list is final."""

    if not isinstance(payload, dict):
        return []
    for field_name in field_names:
        if field_name not in payload:
            continue
        value = payload.get(field_name)
        return list(value) if isinstance(value, (list, tuple)) else []
    return []


def _merged_candidate_lists(
    payload: object,
    *field_names: str,
) -> list:
    """Merge compatible candidate pools without losing later alternatives.

    The engine exposes a compact forecast shortlist as well as a richer price
    pool.  Persisting only the first field made other credible markets from
    the same fixture disappear before the quote provider could inspect them.
    """

    if not isinstance(payload, dict):
        return []
    merged: list = []
    seen: set[str] = set()
    for field_name in field_names:
        values = payload.get(field_name)
        if not isinstance(values, (list, tuple)):
            continue
        for candidate in values:
            identity = str(
                _value(candidate, "candidate_id")
                or _value(candidate, "key")
                or ""
            ).strip()
            if not identity or identity in seen:
                continue
            seen.add(identity)
            merged.append(candidate)
    return merged


def _wettfinder_candidates_from_snapshot(payload: object) -> list[ChallengeCandidate]:
    """Recover the richest normal-Wettfinder pool from scan schemas."""

    raw_candidates = _merged_candidate_lists(
        payload,
        "wettfinder_candidates",
        "candidates",
        "forecast_shortlist",
        "model_shortlist",
        "basis_forecasts",
        "price_candidates",
        "shortlist",
        "base_shortlist",
    )
    return select_wettfinder_catalog(
        (
            candidate
            for candidate in raw_candidates
            if isinstance(candidate, ChallengeCandidate)
        ),
        max_candidates=None,
        # Preserve the complete model/quote pool; only user-facing catalogs
        # suppress mutually impossible selections from the same match.
        avoid_conflicts=False,
    )


def _football_record_selection_rank(row: object) -> Optional[tuple[float, ...]]:
    if not isinstance(row, dict):
        return None
    raw = row.get("selection_rank")
    if not isinstance(raw, (list, tuple)) or len(raw) != 6:
        return None
    values: list[float] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            number = float(value)
        except OverflowError:
            return None
        if not math.isfinite(number):
            return None
        values.append(number)
    return tuple(values)


def _ordered_football_record_pool(
    rows: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep the complete credible pool in deterministic model order."""

    records = [dict(row) for row in rows if isinstance(row, dict)]
    if not records:
        return []
    ranked_rows = [
        (rank, row)
        for row in records
        if (rank := _football_record_selection_rank(row)) is not None
    ]
    if len(ranked_rows) == len(records):
        ranked_rows.sort(
            key=lambda item: (
                *(-value for value in item[0]),
                str(item[1].get("key") or ""),
            )
        )
        ordered = [row for _rank, row in ranked_rows]
    else:
        # Old persisted rows cannot be safely re-ranked. Preserve their order
        # instead of mixing two ranking schemas.
        ordered = records
    result: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for row in ordered:
        key = str(row.get("key") or "").strip()
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        result.append(row)
    return result


def _select_football_record_catalog(
    rows: Iterable[dict[str, Any]],
    *,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Keep each credible row; market variety belongs to featured selection."""
    ranked = _ordered_football_record_pool(rows)
    return ranked if limit is None else ranked[:limit]


def _signal_record(signal: ModelSignal) -> Optional[dict[str, Any]]:
    probability = _finite_probability(signal.probability)
    if probability is None:
        return None
    haircut = float(signal.probability_haircut)
    conservative = probability - haircut
    if conservative <= 0.0:
        return None
    minimum_odds = _minimum_price(probability, haircut)
    if minimum_odds is None:
        return None
    if signal.sport:
        sport = signal.sport
    elif signal.key.startswith("tennis-"):
        sport = "Tennis"
    elif signal.key.startswith("esports-"):
        sport = "E-Sport"
    else:
        sport = "Modell"
    event_label = signal.event_label or signal.label
    market = signal.market or "Match Winner"
    selection = signal.selection or signal.label
    scheduled = _parse_iso(signal.scheduled_start)
    if signal.scheduled_start is not None and scheduled is None:
        return None
    competitor_a = str(
        getattr(signal, "competitor_a", None) or ""
    ).strip() or None
    competitor_b = str(
        getattr(signal, "competitor_b", None) or ""
    ).strip() or None
    selected_competitor = str(
        getattr(signal, "selected_competitor", None) or ""
    ).strip() or None
    competition = str(
        getattr(signal, "competition", None) or ""
    ).strip() or None
    return {
        "key": signal.key,
        "candidate_id": signal.key,
        "sport": sport,
        "event": event_label,
        "event_identity": _signal_event_identity(
            sport,
            signal.key,
            competitor_a,
            competitor_b,
            scheduled,
            fixture_source=signal.fixture_source,
            provider_event_id=signal.provider_event_id,
        ),
        "label": signal.label,
        "market": market,
        "market_key": signal.market_key or (
            "H2H"
            if all((competitor_a, competitor_b, selected_competitor))
            else None
        ),
        "selection": selection,
        "competitor_a": competitor_a,
        "competitor_b": competitor_b,
        "selected_competitor": selected_competitor,
        "selection_key": selected_competitor or selection,
        "competition": competition,
        "probability": probability,
        "probability_haircut": haircut,
        "conservative_probability": conservative,
        "minimum_odds": minimum_odds,
        "evidence_stage": signal.evidence_stage,
        "policy_version": signal.policy_version,
        "modeled_at": signal.modeled_at,
        "input_cutoff_at": signal.input_cutoff_at,
        "model_version": signal.model_version,
        "fixture_source": signal.fixture_source,
        "provider_event_id": signal.provider_event_id,
        "competitor_a_id": signal.competitor_a_id,
        "competitor_b_id": signal.competitor_b_id,
        "context_evidence": signal.context_evidence,
        "scheduled_start": scheduled.isoformat() if scheduled else None,
        "status": "PRICE_REQUIRED",
        "reference_price_status": "UNAVAILABLE",
        "source": "tennis_shadow" if sport == "Tennis" else "esports_shadow",
        "detail": signal.detail,
        "context_summary": signal.context_summary,
        **({"context_ref": signal.context_ref.to_dict()} if signal.context_ref is not None else {}),
    }


def _ranked_candidates(
    candidates: Iterable[dict[str, Any]],
    *,
    now: Optional[datetime] = None,
    target_date: Optional[date] = None,
    preserve_order: bool = False,
) -> list[dict[str, Any]]:
    """Validate and rank candidates for exactly one Zurich match day."""
    from team_sport_forecasts import SOURCE as TEAM_SOURCE, automatic_team_sport_day, valid_research_row
    current = _utc(now)
    target = target_date or target_search_date(current)
    stage_rank = {"RELEASED": 2, "SHADOW": 1, "RESEARCH": 0}
    valid: list[dict[str, Any]] = []
    for row in candidates:
        if not isinstance(row, dict) or row.get("status") != "PRICE_REQUIRED":
            continue
        if row.get('source') == TEAM_SOURCE:
            if valid_research_row(row, now=current) and automatic_team_sport_day(
                    starts_at=_parse_iso(row['scheduled_start']), now=current, target_date=target,
                    sport=row['team_sport_snapshot']['sport'], provider=row['fixture_source']):
                valid.append(dict(row))
            continue
        evidence_stage = str(row.get("evidence_stage") or "")
        if evidence_stage not in stage_rank:
            continue
        probability = _finite_probability(row.get("probability"))
        conservative = _finite_probability(row.get("conservative_probability"))
        haircut = row.get("probability_haircut")
        if (
            probability is None
            or conservative is None
            or conservative > probability
            or isinstance(haircut, bool)
            or not isinstance(haircut, (int, float))
            or not math.isfinite(float(haircut))
            or abs((probability - conservative) - float(haircut)) > 1e-8
        ):
            continue
        kickoff = _parse_iso(row.get("scheduled_start"))
        if row.get("scheduled_start") is not None and kickoff is None:
            continue
        if (
            kickoff is None
            or kickoff <= current
            or kickoff.astimezone(ZURICH_TZ).date() != target
        ):
            continue
        valid.append(dict(row))

    if not preserve_order:
        valid.sort(
            key=lambda row: (
                -stage_rank.get(str(row.get("evidence_stage")), -1),
                row.get('source') == TEAM_SOURCE,
                (() if row.get('source') == TEAM_SOURCE else (-float(row['conservative_probability']), float(row['probability_haircut']))),
                str(row.get("key") or ""),
            )
        )
    return valid


def select_candidates(
    candidates: Iterable[dict[str, Any]],
    *,
    now: Optional[datetime] = None,
    target_date: Optional[date] = None,
    limit: int = MAX_AUTOMATIC_RECOMMENDATIONS,
    preserve_order: bool = False,
) -> list[dict[str, Any]]:
    """Select one validated market per event, optionally preserving order."""
    valid = _ranked_candidates(
        candidates,
        now=now,
        target_date=target_date,
        preserve_order=preserve_order,
    )
    selected: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    seen_events: set[str] = set()
    for row in valid:
        key = str(row.get("key") or "").strip()
        event = str(row.get("event_identity") or key).strip()
        if not key or key in seen_keys or event in seen_events:
            continue
        seen_keys.add(key)
        seen_events.add(event)
        selected.append(row)
        if len(selected) >= limit:
            break
    return selected


def select_catalog_candidates(
    candidates: Iterable[dict[str, Any]],
    *,
    now: Optional[datetime] = None,
    target_date: Optional[date] = None,
    limit: Optional[int] = None,
    preserve_order: bool = False,
) -> list[dict[str, Any]]:
    """Keep distinct, mutually compatible markets for the user-facing ledger.

    Variants that describe the exact same market and selection are collapsed,
    while another compatible market from the fixture may still appear.  Raw
    model rows stay separate and can all be checked against bookmaker prices.
    """

    valid = _ranked_candidates(
        candidates,
        now=now,
        target_date=target_date,
        preserve_order=preserve_order,
    )
    # Compare directions only inside one exact market line and revision. A
    # broad cover's larger marginal probability says nothing about its model
    # skill relative to a different market. Preserve the complete pool until
    # the quote-free statistical rank chooses a jointly coherent scenario.
    comparable_groups: dict[tuple[object, ...], list[dict[str, Any]]] = {}
    for row in valid:
        if row.get("source") != "football_challenge":
            continue
        if not str(row.get("key") or "").strip():
            continue
        if str(row.get("market_key") or "") not in MARKET_BY_KEY:
            continue
        identifiers = tuple(row.get(field) for field in ("fixture_id", "home_id", "away_id"))
        if any(type(value) is not int or value <= 0 for value in identifiers):
            continue
        if identifiers[1] == identifiers[2]:
            continue
        revision_fields = tuple(
            row.get(field) for field in (
                "event_identity", "model_version", "policy_version",
                "model_scope", "evidence_stage",
            )
        )
        if any(not isinstance(value, str) or not value.strip() for value in revision_fields):
            continue
        clocks = tuple(
            _parse_iso(row.get(field)) for field in (
                "scheduled_start", "modeled_at", "input_cutoff_at",
            )
        )
        if any(clock is None for clock in clocks):
            continue
        group = (
            *identifiers, *revision_fields, *clocks,
        )
        comparable_groups.setdefault(group, []).append(row)
    suppressed: set[int] = set()
    for group_rows in comparable_groups.values():
        directions: dict[tuple[object, ...], list[dict[str, Any]]] = {}
        for row in group_rows:
            spec = MARKET_BY_KEY[row["market_key"]]
            if spec.kind in {"result", "btts"}:
                axis = ""
            elif spec.kind in {"total", "team_total", "corner_total", "team_corners", "yellow_total", "team_yellow"}:
                axis = str(spec.side).rsplit("_", 1)[0] if "_" in str(spec.side) else ""
            else:
                continue
            directions.setdefault((spec.kind, spec.threshold, axis), []).append(row)
        direction_winners: set[int] = set()
        for direction_rows in directions.values():
            if len({row["market_key"] for row in direction_rows}) < 2:
                continue
            modal_probability = max(row["probability"] for row in direction_rows)
            modal_keys = {row["market_key"] for row in direction_rows
                          if row["probability"] == modal_probability}
            for row in direction_rows:
                if len(modal_keys) != 1 or row["market_key"] not in modal_keys:
                    # Withhold modal ties and all weaker directions: removing
                    # two tied leaders must not manufacture a third winner.
                    suppressed.add(id(row))
                else:
                    direction_winners.add(id(row))
        survivors = [row for row in group_rows if id(row) not in suppressed]

        def statistical_preference(row):
            rank = _football_record_selection_rank(row)
            if rank is not None:
                return (0, tuple(-value for value in rank), str(row["market_key"]), str(row["key"]))
            # Legacy rows have no comparable statistical rank. Retain their
            # input order, but don't let an unpaired line undo an explicitly
            # resolved exact direction (the historical chained-line contract).
            return (1, (0 if id(row) in direction_winners else 1,), "", "")

        ranked = sorted(survivors, key=statistical_preference)
        # Adapt producer role IDs for the shared, purely logical selector;
        # never modify persisted rows or inspect prices to choose a scenario.
        views = [{**row, "home_team_id": row["home_id"], "away_team_id": row["away_id"]}
                 for row in ranked]
        result_anchor = next((view for view in views
                              if MARKET_BY_KEY[view["market_key"]].kind == "result"), None)
        coherent = select_coherent_forecasts(
            views, preferred=[result_anchor] if result_anchor is not None else (),
        )
        accepted = {id(view) for view in coherent}
        suppressed.update(id(row) for row, view in zip(ranked, views) if id(view) not in accepted)
    selected: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    seen_markets: set[tuple[str, str, str]] = set()
    football_markets_by_event: dict[str, list[str]] = {}
    for row in valid:
        if id(row) in suppressed:
            continue
        key = str(row.get("key") or "").strip()
        event = str(row.get("event_identity") or key).strip()
        market = str(row.get("market_key") or row.get("market") or "").strip()
        selection = str(row.get("selection") or "").strip().casefold()
        market_identity = (event, market.casefold(), selection)
        if (
            not key
            or not event
            or key in seen_keys
            or market_identity in seen_markets
        ):
            continue
        football_market = (
            market if row.get("source") == "football_challenge" else ""
        )
        prior = football_markets_by_event.get(event, [])
        if football_market and any(
            markets_mutually_exclusive(football_market, prior_key)
            for prior_key in prior
        ):
            continue
        seen_keys.add(key)
        seen_markets.add(market_identity)
        if football_market:
            football_markets_by_event.setdefault(event, []).append(football_market)
        selected.append(row)
        if limit is not None and len(selected) >= limit:
            break
    return selected


def build_model_selection_ledger(
    strict_rows: Iterable[dict[str, Any]],
    forecast_rows: Iterable[dict[str, Any]],
    *,
    now: Optional[datetime] = None,
    target_date: Optional[date] = None,
    limit: int = MAX_AUTOMATIC_CANDIDATES,
) -> list[dict[str, Any]]:
    """Build the maximum-N display ledger independently of bookmaker price.

    Strict rows are accepted for the existing call contract, but cannot affect
    model ranking. A weaker PLAYABLE price must never hide a stronger forecast
    whose quote is missing or below the price threshold.
    """

    del strict_rows
    forecast_list = [
        dict(row) for row in forecast_rows if isinstance(row, dict)
    ]
    ledger = [
        dict(row)
        for row in select_catalog_candidates(
            forecast_list,
            now=now,
            target_date=target_date,
            limit=limit,
            preserve_order=True,
        )
    ]
    for row in ledger:
        row["status"] = "MODEL_SELECTION"
    return ledger


def build_daily_forecast_catalog(
    football_rows: Iterable[dict[str, Any]],
    other_rows: Iterable[dict[str, Any]],
    *,
    football_basis_rows: Iterable[dict[str, Any]] = (),
    now: Optional[datetime] = None,
    target_date: Optional[date] = None,
) -> list[dict[str, Any]]:
    """Keep the complete credible pool before UI diversity and pagination."""

    football_values = [
        dict(row) for row in football_rows if isinstance(row, dict)
    ]
    football_catalog = select_catalog_candidates(
        [*football_values, *football_basis_rows],
        now=now,
        target_date=target_date,
        limit=MAX_AUTOMATIC_FOOTBALL_CANDIDATES,
        preserve_order=True,
    )
    grouped_other: dict[str, list[dict[str, Any]]] = {}
    for row in other_rows:
        if not isinstance(row, dict):
            continue
        sport = str(row.get("sport") or "").strip()
        if not sport:
            continue
        grouped_other.setdefault(sport, []).append(row)
    other_catalog: list[dict[str, Any]] = []
    for rows in grouped_other.values():
        other_catalog.extend(
            select_catalog_candidates(
                rows,
                now=now,
                target_date=target_date,
                limit=MAX_AUTOMATIC_OTHER_CANDIDATES_PER_SPORT,
                preserve_order=True,
            )
        )
    return [*football_catalog, *other_catalog]


def select_price_check_candidates(
    candidates: Iterable[dict[str, Any]],
    *,
    now: Optional[datetime] = None,
    target_date: Optional[date] = None,
    max_fixtures: int = MAX_AUTOMATIC_PRICE_FIXTURES,
    max_markets_per_fixture: int = MAX_AUTOMATIC_MARKETS_PER_FIXTURE,
    preserve_order: bool = False,
    previous_checks: Optional[Mapping[str, object]] = None,
) -> list[dict[str, Any]]:
    """Keep several valid markets per fixture until exact prices are known."""
    for value, label in (
        (max_fixtures, "max_fixtures"),
        (max_markets_per_fixture, "max_markets_per_fixture"),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{label} must be a positive integer")

    valid = _ranked_candidates(
        candidates,
        now=now,
        target_date=target_date,
        preserve_order=preserve_order,
    )
    # Round-robin by last attempt, never by quote availability or price. Within
    # a fixture inspect its least recently checked markets. Thus the request
    # budget bounds one run, not the universe that can ever be inspected.
    if previous_checks:
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        fixture_checks: dict[str, datetime] = {}
        fixture_order: dict[str, int] = {}
        for index, row in enumerate(valid):
            event = str(row.get("event_identity") or row.get("key") or "")
            checked = _parse_iso(previous_checks.get(str(row.get("key") or "")))
            fixture_checks[event] = max(fixture_checks.get(event, epoch), checked or epoch)
            fixture_order.setdefault(event, index)
        valid.sort(key=lambda row: (
            fixture_checks[str(row.get("event_identity") or row.get("key") or "")],
            fixture_order[str(row.get("event_identity") or row.get("key") or "")],
            _parse_iso(previous_checks.get(str(row.get("key") or ""))) or epoch,
        ))
    selected: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    fixture_counts: dict[str, int] = {}
    for row in valid:
        key = str(row.get("key") or "").strip()
        fixture = str(row.get("event_identity") or key).strip()
        if not key or not fixture or key in seen_keys:
            continue
        if fixture not in fixture_counts:
            if len(fixture_counts) >= max_fixtures:
                continue
            fixture_counts[fixture] = 0
        if fixture_counts[fixture] >= max_markets_per_fixture:
            continue
        seen_keys.add(key)
        fixture_counts[fixture] += 1
        selected.append(row)
    return selected


def _tennis_price_check_candidates(rows, *, now, target_date, previous_checks,
                                   min_gap=TENNIS_PRICE_MIN_GAP):
    """Batch the bounded daily tennis catalog, not only its first ten events.

    H2H prices are requested together per provider sport key. Unlike the
    football fixture-by-fixture requests, additional events in that batch do
    not consume additional credits. The existing catalog and quota bounds
    still apply, as does the per-candidate cooldown.
    """
    checks = previous_checks or {}
    due = []
    for row in rows:
        if row.get("status") not in {"MODEL_SELECTION", "PRICE_REQUIRED"}:
            continue
        if row.get("market_key") != "H2H" or not all(
            str(row.get(field) or "").strip()
            for field in ("competitor_a", "competitor_b", "selected_competitor")
        ):
            continue
        checked = _parse_iso(checks.get(str(row.get("key") or "")))
        if checked is not None and now - checked < min_gap:
            continue
        due.append({**row, "status": "PRICE_REQUIRED"})
    return select_price_check_candidates(
        due, now=now, target_date=target_date, preserve_order=True,
        previous_checks=checks,
        max_fixtures=MAX_AUTOMATIC_OTHER_CANDIDATES_PER_SPORT,
        max_markets_per_fixture=1,
    )


def _fixture_kickoffs(snapshot: dict[str, Any]) -> list[str]:
    values: list[object] = list(snapshot.get("fixture_kickoffs") or [])
    if not values:
        values = [
            _value(candidate, "kickoff")
            for candidate in (snapshot.get("base_shortlist") or [])
        ]
    parsed = sorted(
        item
        for item in (_parse_iso(value) for value in values)
        if item is not None
    )
    return [item.isoformat() for item in parsed]


def _football_state_from_snapshot(
    snapshot: dict[str, Any],
    *,
    attempted_at: datetime,
    search_date: date,
) -> dict[str, Any]:
    scanned_at = _parse_iso(snapshot.get("scanned_at")) or attempted_at
    recent_results = snapshot.get('football_recent_results')
    recent_results = recent_results if isinstance(recent_results, dict) else {}
    discovery_values = _first_present_candidate_list(
        snapshot,
        "discovery_candidates",
        "base_shortlist",
    )
    discovery_payloads = [
        payload
        for payload in (
            _wettfinder_discovery_payload(candidate, model_clocks=(scanned_at.isoformat(), scanned_at.isoformat()))
            for candidate in discovery_values
        )
        if payload is not None
    ]
    riskobet_payloads = [
        payload
        for payload in (
            _challenge_candidate_payload(
                candidate,
                keep_context=True,
                require_base_eligible=False,
            )
            for candidate in _first_present_candidate_list(
                snapshot,
                "riskobet_source_candidates",
            )
        )
        if payload is not None
    ]
    from football_customer_facts import validated_football_recent_map
    recent_results = validated_football_recent_map(recent_results,
        (*riskobet_payloads, *_wettfinder_candidates_from_snapshot(snapshot),
         *_first_present_candidate_list(snapshot, 'basis_forecasts')), model_clock=scanned_at)
    records = [
        record
        for record in (
            _football_candidate_record(
                candidate,
                context_checked_at=scanned_at,
                customer_recent_results=recent_results.get(str(candidate.fixture_id)),
            )
            for candidate in _wettfinder_candidates_from_snapshot(snapshot)
        )
        if record is not None
    ]
    # Persist the complete credible pool. Display and quote budgets are applied
    # independently later so a 15-card UI cap cannot suppress price discovery.
    records = _ordered_football_record_pool(records)
    record_ids = {
        str(record.get("candidate_id") or "").strip()
        for record in records
        if str(record.get("candidate_id") or "").strip()
    }
    basis_records = [
        record
        for record in (
            _football_candidate_record(
                candidate,
                context_checked_at=scanned_at,
                allow_basic=True,
                customer_recent_results=recent_results.get(str(candidate.fixture_id)),
            )
            for candidate in _first_present_candidate_list(
                snapshot,
                "basis_forecasts",
            )
        )
        if record is not None
        and record.get("is_basic_forecast") is True
        and str(record.get("candidate_id") or "").strip() not in record_ids
    ]
    basis_records = _select_football_record_catalog(
        basis_records,
        limit=MAX_AUTOMATIC_BASIC_FORECASTS,
    )
    errors = [
        str(error)
        for error in (snapshot.get("errors") or [])
        if str(error).strip()
    ][:20]
    fixtures_found = int(snapshot.get("fixtures_found") or 0)
    operational_values = snapshot.get("operational_errors")
    if isinstance(operational_values, list):
        operational_errors = [
            str(error) for error in operational_values if str(error).strip()
        ]
    else:
        operational_errors = [
            error
            for error in errors
            if not (
                error.startswith("xG Liga ")
                and "Tormodell dominant" in error
            )
        ]
    degraded = bool(operational_errors) or (fixtures_found == 0 and bool(errors))
    context_fixture_statuses = snapshot.get("context_fixture_statuses")
    context_accounting_available = isinstance(
        context_fixture_statuses,
        dict,
    ) and all(
        key in snapshot
        for key in (
            "base_fixture_count",
            "context_verified_fixtures",
            "context_data_incomplete_fixtures",
            "context_unchecked_fixtures",
            "deferred_context_fixtures",
            "context_scope_complete",
        )
    )
    context_checked_at = (
        _parse_iso(snapshot.get("context_checked_at")) or scanned_at
    )
    # A discovery timestamp is not context evidence.  Only fixtures actually
    # queried for H2H, injuries, weather and lineups receive a check clock;
    # otherwise the timer would incorrectly suppress the unverified remainder
    # of a broad daily pool for another minimum-gap interval.
    context_checks = {
        str(fixture_id): context_checked_at.isoformat()
        for fixture_id, status in (
            context_fixture_statuses.items()
            if isinstance(context_fixture_statuses, dict)
            else ()
        )
        if str(fixture_id).isdigit()
        and status in {"verified", "data_incomplete"}
    }
    riskobet_checked_fixture_ids = sorted(
        {
            fixture_id
            for fixture_id in (snapshot.get(
                "riskobet_context_checked_fixture_ids",
                (),
            ) or ())
            if isinstance(fixture_id, int)
            and not isinstance(fixture_id, bool)
            and fixture_id > 0
        }
    )
    # The initial discovery already shares its bounded provider context batch
    # with RisikoBet.  Persist those exact fixture clocks so the context loop
    # below does not fetch the same H2H/injury/weather inputs again.
    if snapshot.get("context_checked_at") is not None:
        for fixture_id in riskobet_checked_fixture_ids:
            context_checks[str(fixture_id)] = context_checked_at.isoformat()
    return {
        "status": "degraded" if degraded else "completed",
        "search_date": search_date.isoformat(),
        "discovery_league_ids": sorted(ALTERNATIVE_MARKET_LEAGUES),
        "discovery_model_version": CHALLENGE_PREDICTION_VERSION,
        "discovery_market_catalog_signature": CHALLENGE_MARKET_CATALOG_SIGNATURE,
        **capture_section(snapshot),
        "last_attempt_at": attempted_at.isoformat(),
        "last_discovery_at": scanned_at.isoformat() if not degraded else None,
        "last_success_at": scanned_at.isoformat() if not degraded else None,
        "fixture_kickoffs": _fixture_kickoffs(snapshot),
        "fixtures_found": fixtures_found,
        "fixtures_modeled": int(snapshot.get("fixtures_modeled") or 0),
        "base_candidates": int(snapshot.get("base_candidates") or 0),
        "base_fixture_count": int(snapshot.get("base_fixture_count") or 0),
        "context_fixtures": int(snapshot.get("context_fixtures") or 0),
        "context_verified_fixtures": int(
            snapshot.get("context_verified_fixtures") or 0
        ),
        "context_data_incomplete_fixtures": int(
            snapshot.get("context_data_incomplete_fixtures") or 0
        ),
        "context_unchecked_fixtures": int(
            snapshot.get("context_unchecked_fixtures") or 0
        ),
        "deferred_context_fixtures": int(
            snapshot.get("deferred_context_fixtures") or 0
        ),
        "context_scope_complete": snapshot.get("context_scope_complete") is True,
        "context_fixture_statuses": (
            dict(context_fixture_statuses)
            if context_accounting_available
            else {}
        ),
        "context_accounting_available": context_accounting_available,
        "discovery_operational_error_count": len(operational_errors),
        "context_operational_error_count": 0,
        "operational_error_count": len(operational_errors),
        "blocked_counts": {
            str(reason): int(count)
            for reason, count in (snapshot.get("blocked_counts") or {}).items()
            if str(reason).strip()
            and isinstance(count, int)
            and not isinstance(count, bool)
            and count > 0
        },
        "continental_fixtures_found": int(
            snapshot.get("continental_fixtures_found") or 0
        ),
        "continental_fallback_modeled": int(
            snapshot.get("continental_fallback_modeled") or 0
        ),
        "continental_fallback_failed": int(
            snapshot.get("continental_fallback_failed") or 0
        ),
        "discovery_candidates": discovery_payloads,
        "discovery_candidate_count": len(discovery_payloads),
        "riskobet_source_candidates": riskobet_payloads,
        "football_recent_results": recent_results,
        "riskobet_source_candidate_count": len(riskobet_payloads),
        "riskobet_context_checked_fixture_ids": (
            riskobet_checked_fixture_ids
        ),
        "context_checks": context_checks,
        "approved_candidates": len(records),
        "candidates": records,
        "basis_candidates": basis_records,
        "errors": errors,
        **capture_report_fields(snapshot),
        **original_capture_report_fields(snapshot),
        **joint_comparison_report_fields(snapshot),
        **decision_report_fields(snapshot),
    }


def _failed_football_state(
    previous: object,
    *,
    attempted_at: datetime,
    search_date: date,
    error: str,
) -> dict[str, Any]:
    same_day = (
        isinstance(previous, dict)
        and previous.get("search_date") == search_date.isoformat()
    )
    state = dict(previous) if same_day else {}
    state.update(
        {
            "status": "degraded",
            "search_date": search_date.isoformat(),
            "last_attempt_at": attempted_at.isoformat(),
            "errors": [str(error)[:500]],
        }
    )
    discovery_error_count = max(
        int(state.get("discovery_operational_error_count") or 0),
        1,
    )
    context_error_count = int(state.get("context_operational_error_count") or 0)
    state["discovery_operational_error_count"] = discovery_error_count
    state["context_operational_error_count"] = context_error_count
    state["operational_error_count"] = discovery_error_count + context_error_count
    state.setdefault("fixture_kickoffs", [])
    state.setdefault("discovery_candidates", [])
    state.setdefault("discovery_candidate_count", 0)
    state.setdefault("riskobet_source_candidates", [])
    state.setdefault("riskobet_source_candidate_count", 0)
    state.setdefault("riskobet_context_checked_fixture_ids", [])
    state.setdefault("context_checks", {})
    state.setdefault("candidates", [])
    state.setdefault("basis_candidates", [])
    state.setdefault("fixtures_found", 0)
    state.setdefault("fixtures_modeled", 0)
    state.setdefault("base_candidates", 0)
    state.setdefault("base_fixture_count", 0)
    state.setdefault("context_fixtures", 0)
    state.setdefault("context_verified_fixtures", 0)
    state.setdefault("context_data_incomplete_fixtures", 0)
    state.setdefault("context_unchecked_fixtures", 0)
    state.setdefault("deferred_context_fixtures", 0)
    state.setdefault("context_scope_complete", False)
    state.setdefault("context_fixture_statuses", {})
    state.setdefault("context_accounting_available", False)
    state.setdefault("approved_candidates", 0)
    return state


def football_context_due_fixture_ids(
    state: object,
    *,
    now: Optional[datetime] = None,
) -> list[int]:
    """Return only persisted shortlist fixtures needing fresh pre-match context."""
    if not isinstance(state, dict):
        return []
    current = _utc(now)
    checks = state.get("context_checks")
    checks = checks if isinstance(checks, dict) else {}
    due_by_pool: list[dict[int, datetime]] = []
    for field_name in ("discovery_candidates", "riskobet_source_candidates"):
        due: dict[int, datetime] = {}
        for payload in state.get(field_name) or []:
            if not isinstance(payload, dict):
                continue
            # These pre-gate RisikoBet rows are intentionally stored without
            # validation. Match context cannot validate a cross-league model.
            # Keep malformed rows and all ordinary discovery checks fail-closed.
            if (
                field_name == "riskobet_source_candidates"
                and payload.get("model_scope") == MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED
                and "validation" in payload and payload["validation"] is None
                and isinstance(payload.get("blocked_reasons"), list)
                and UNVALIDATED_TRANSFER_REASON in payload["blocked_reasons"]
            ):
                continue
            fixture_id = payload.get("fixture_id")
            kickoff = _parse_iso(payload.get("kickoff"))
            if (
                isinstance(fixture_id, bool)
                or not isinstance(fixture_id, int)
                or fixture_id <= 0
                or kickoff is None
                or kickoff <= current
            ):
                continue
            last_check = _parse_iso(checks.get(str(fixture_id)))
            if (
                last_check is not None
                and timedelta(0)
                <= current - last_check
                < (
                    FOOTBALL_CONTEXT_MIN_GAP
                    if kickoff <= current + FOOTBALL_CONTEXT_WINDOW
                    else timedelta(minutes=60)
                )
            ):
                continue
            due[fixture_id] = kickoff
        due_by_pool.append(due)
    selected: list[int] = []
    selected_set: set[int] = set()
    # Normal Wettfinder discovery retains its exact priority and full batch
    # budget. RisikoBet consumes only remaining slots, de-duplicating shared
    # fixtures so the provider context is fetched once.
    for due in due_by_pool:
        for fixture_id, _kickoff in sorted(
            due.items(),
            key=lambda item: (item[1], item[0]),
        ):
            if fixture_id in selected_set:
                continue
            selected.append(fixture_id)
            selected_set.add(fixture_id)
            if len(selected) >= FOOTBALL_CONTEXT_BATCH_SIZE:
                return selected
    return selected


def _discovered_candidates_for_fixtures(
    state: object,
    fixture_ids: list[int],
) -> list[ChallengeCandidate]:
    if not isinstance(state, dict):
        return []
    allowed = set(fixture_ids)
    candidates: list[ChallengeCandidate] = []
    seen_candidate_ids: set[str] = set()
    for field_name, require_base_eligible in (
        ("discovery_candidates", True),
        ("riskobet_source_candidates", False),
    ):
        for payload in state.get(field_name) or []:
            if (
                not isinstance(payload, dict)
                or payload.get("fixture_id") not in allowed
            ):
                continue
            candidate = _challenge_candidate_from_payload(
                payload,
                require_base_eligible=require_base_eligible,
            )
            if candidate is None or candidate.candidate_id in seen_candidate_ids:
                continue
            candidates.append(candidate)
            seen_candidate_ids.add(candidate.candidate_id)
    return candidates


def football_models_due(state: dict[str, Any], fixture_ids: list[int], *, now: datetime) -> bool:
    """Refresh with margin before consumers' 150-minute freshness limit."""
    checks = state.get("model_checks")
    checks = checks if isinstance(checks, dict) else {}
    for fixture_id in fixture_ids:
        last = _parse_iso(checks.get(str(fixture_id)) or state.get("last_discovery_at"))
        if last is None or not timedelta(0) <= now - last < timedelta(minutes=90):
            return True
    return False


def _merge_context_refresh(
    state: dict[str, Any],
    result: dict[str, Any],
    *,
    fixture_ids: list[int],
    checked_at: datetime,
) -> dict[str, Any]:
    refreshed = dict(state)
    allowed = set(fixture_ids)
    model_refresh = result.get("model_refresh")
    recomputed: set[int] = set()
    if model_refresh is not None:
        if not isinstance(model_refresh, dict) or model_refresh.get("version") != MODEL_REFRESH_VERSION:
            raise ValueError("invalid fixture model refresh version")
        ids = model_refresh.get("fixture_ids")
        modeled = _parse_iso(model_refresh.get("modeled_at"))
        cutoff = _parse_iso(model_refresh.get("input_cutoff_at"))
        if (not isinstance(ids, list) or any(type(value) is not int for value in ids)
                or len(ids) != len(set(ids)) or not set(ids) <= allowed
                or modeled is None or cutoff is None or not cutoff <= modeled <= checked_at):
            raise ValueError("invalid fixture model refresh identity or clocks")
        recomputed = set(ids)
        checks = dict(state.get("model_checks") or {})
        checks.update({str(key): modeled.isoformat() for key in recomputed})
        refreshed["model_checks"] = checks
    invalidated = {
        value for value in result.get("invalidated_fixture_ids", ())
        if isinstance(value, int) and not isinstance(value, bool)
    }
    unmodeled: set[int] = set()
    if model_refresh is not None:
        raw_missing = result.get('unmodeled_fixture_ids', [])
        raw_invalidated = result.get('invalidated_fixture_ids', [])
        for ids in (raw_missing, raw_invalidated):
            if (not isinstance(ids, list) or any(type(n) is not int for n in ids)
                    or len(ids) != len(set(ids)) or not set(ids) <= allowed):
                raise ValueError('invalid partial model refresh accounting')
        unmodeled = set(raw_missing)
        if (recomputed & invalidated or recomputed & unmodeled or invalidated & unmodeled
                or recomputed | invalidated | unmodeled != allowed
                or (unmodeled and not result.get('operational_errors'))):
            raise ValueError('incomplete or overlapping model refresh accounting')
        for field in ('candidates', 'discovery_candidates', 'wettfinder_candidates',
                      'basis_forecasts', 'riskobet_source_candidates'):
            if any(not isinstance(c, ChallengeCandidate) or c.fixture_id not in recomputed
                   for c in result.get(field, ())):
                raise ValueError('candidate without a successful fixture model refresh')
        # Replacement scope excludes failed games. Their saved evidence and
        # clocks survive unchanged; only the attempt clock advances below.
        allowed = recomputed | invalidated
    else:
        allowed |= invalidated
    pending_model_failures = {
        n for n in state.get('model_refresh_failed_fixture_ids', ())
        if type(n) is int and n > 0
    } - recomputed - invalidated
    pending_model_failures |= unmodeled
    refreshed['model_refresh_failed_fixture_ids'] = sorted(pending_model_failures)
    updated_candidates = {
        candidate.candidate_id: candidate
        for candidate in result.get("candidates", ())
        if isinstance(candidate, ChallengeCandidate)
    }
    old_discoveries = {}
    for row in state.get('discovery_candidates') or ():
        if isinstance(row, dict) and isinstance(key := row.get('candidate_id'), str):
            old_discoveries[key] = {} if key in old_discoveries else row
    refreshed["discovery_candidates"] = [
        (
            _wettfinder_discovery_payload(updated_candidates[str(payload.get("candidate_id"))], keep_context=True,
                                          previous=payload)
            if str(payload.get("candidate_id")) in updated_candidates
            else payload
        )
        for payload in state.get("discovery_candidates", ())
        if isinstance(payload, dict) and payload.get("fixture_id") not in invalidated
    ]
    refreshed["discovery_candidates"] = [
        payload for payload in refreshed["discovery_candidates"] if payload is not None
    ]
    if recomputed:
        refreshed["discovery_candidates"] = [payload for payload in refreshed["discovery_candidates"]
            if payload.get("fixture_id") not in recomputed]
        refreshed["discovery_candidates"].extend(
            payload for candidate in updated_candidates.values()
            if candidate.fixture_id in recomputed and candidate.fixture_id not in invalidated
            and (payload := _wettfinder_discovery_payload(candidate, keep_context=True,
                       model_clocks=(model_refresh['modeled_at'], model_refresh['input_cutoff_at']))) is not None
        )
    refreshed["discovery_candidate_count"] = len(refreshed["discovery_candidates"])
    existing_risk_payloads = [
        payload
        for payload in (state.get("riskobet_source_candidates") or [])
        if isinstance(payload, dict)
    ]
    risk_refresh_available = "riskobet_source_candidates" in result
    new_risk_payloads = [
        payload
        for payload in (
            _challenge_candidate_payload(
                candidate,
                keep_context=True,
                require_base_eligible=False,
            )
            for candidate in _first_present_candidate_list(
                result,
                "riskobet_source_candidates",
            )
        )
        if payload is not None
    ]
    if risk_refresh_available:
        new_risk_by_fixture: dict[int, list[dict[str, Any]]] = {}
        for payload in new_risk_payloads:
            fixture_id = payload.get("fixture_id")
            if isinstance(fixture_id, int) and not isinstance(fixture_id, bool):
                new_risk_by_fixture.setdefault(fixture_id, []).append(payload)
        merged_risk_payloads = [
            payload
            for payload in existing_risk_payloads
            if payload.get("fixture_id") not in allowed
        ]
        for fixture_id in fixture_ids:
            merged_risk_payloads.extend(new_risk_by_fixture.get(fixture_id, []))
    else:
        # Older injected refreshers are still accepted, but they cannot erase
        # a persisted pre-gate pool they did not explicitly refresh.
        merged_risk_payloads = [p for p in existing_risk_payloads if p.get("fixture_id") not in invalidated]
    previous_risk_checked = {
        fixture_id
        for fixture_id in state.get("riskobet_context_checked_fixture_ids") or []
        if isinstance(fixture_id, int)
        and not isinstance(fixture_id, bool)
        and fixture_id > 0
    }
    result_risk_checked_raw = result.get(
        "riskobet_context_checked_fixture_ids"
    )
    if isinstance(result_risk_checked_raw, list):
        refreshed_risk_checked = {
            fixture_id
            for fixture_id in result_risk_checked_raw
            if isinstance(fixture_id, int)
            and not isinstance(fixture_id, bool)
            and fixture_id in allowed
        }
        merged_risk_checked = (
            previous_risk_checked - allowed
        ) | refreshed_risk_checked
    else:
        merged_risk_checked = previous_risk_checked
    existing_records = [
        row for row in (state.get("candidates") or []) if isinstance(row, dict)
    ]
    refreshed_candidates = _wettfinder_candidates_from_snapshot(result)
    recent_results = result.get('football_recent_results')
    recent_results = recent_results if isinstance(recent_results, dict) else {}
    if recomputed:
        from football_customer_facts import validated_football_recent_map
        updated_recent = validated_football_recent_map(recent_results,
            (*refreshed_candidates, *result.get('riskobet_source_candidates', ()),
             *result.get('basis_forecasts', ())), model_clock=model_refresh['input_cutoff_at'])
        prior_recent = state.get('football_recent_results')
        prior_recent = prior_recent if isinstance(prior_recent, dict) else {}
        refreshed['football_recent_results'] = {
            **{key: value for key, value in prior_recent.items() if str(key) not in {str(i) for i in allowed}},
            **{key: value for key, value in updated_recent.items() if key in {str(i) for i in recomputed}},
        }
    new_records = [
        record
        for record in (
            _football_candidate_record(
                candidate,
                context_checked_at=checked_at,
                customer_recent_results=recent_results.get(str(candidate.fixture_id)),
            )
            for candidate in refreshed_candidates
        )
        if record is not None
    ]
    existing_basis_records = [
        row
        for row in (state.get("basis_candidates") or [])
        if isinstance(row, dict)
    ]
    refreshed_basis_candidates = _first_present_candidate_list(
        result,
        "basis_forecasts",
    )
    new_basis_records = [
        record
        for record in (
            _football_candidate_record(
                candidate,
                context_checked_at=checked_at,
                allow_basic=True,
                customer_recent_results=recent_results.get(str(candidate.fixture_id)),
            )
            for candidate in refreshed_basis_candidates
        )
        if record is not None and record.get("is_basic_forecast") is True
    ]
    # Context alone is NOT a new prediction. Advance clocks only for the
    # explicitly recomputed fixture batch and re-bind its mathematical basis.
    for new_rows, previous_rows in (
        (new_records, existing_records),
        (new_basis_records, existing_basis_records),
    ):
        previous_records = {row.get("candidate_id"): row for row in previous_rows}
        for record in new_rows:
            previous_record = previous_records.get(record.get("candidate_id"), {})
            deferred = (_discovery_result_basis(old_discoveries.get(record['candidate_id'], {}), record, checked_at=checked_at)
                        if record.get('fixture_id') not in recomputed and not previous_record else {})
            for field in ("modeled_at", "input_cutoff_at"):
                record[field] = (model_refresh[field] if record.get("fixture_id") in recomputed
                                 else previous_record.get(field) or deferred.get(field) or state.get("last_discovery_at"))
            evidence = record.get("analysis_evidence")
            if evidence is not None:
                basis = evidence['basis']
                if record.get('fixture_id') not in recomputed:
                    from forecast_analysis import read_football_analysis
                    prior = read_football_analysis(previous_record)
                    basis = {**basis, 'customer_recent_results':
                             prior['basis'].get('customer_recent_results') if prior else None}
                    # A context-only refresh may not add or rebind a 1X2
                    # distribution: only carry the exact frozen model facts.
                    basis.pop('result_probabilities', None)
                    basis.pop('result_probabilities_version', None)
                    fields = ('fixture_id', 'home_id', 'away_id', 'home_team', 'away_team', 'market_key',
                              'probability', 'scheduled_start', 'modeled_at', 'input_cutoff_at',
                              'model_version', 'policy_version', 'model_scope')
                    if prior and all(record.get(k) == previous_record.get(k) for k in fields):
                        for key in ('result_probabilities', 'result_probabilities_version'):
                            if key in prior['basis']:
                                basis[key] = prior['basis'][key]
                    elif deferred:
                        basis['result_probabilities'] = deferred['vector']
                        basis['result_probabilities_version'] = deferred['model_version']
                record["analysis_evidence"] = project_football_analysis(
                    record, model_basis={**record, **basis},
                )
    new_by_fixture: dict[int, list[dict[str, Any]]] = {}
    for record in new_records:
        fixture_id = record.get("fixture_id")
        if isinstance(fixture_id, int) and not isinstance(fixture_id, bool):
            new_by_fixture.setdefault(fixture_id, []).append(record)
    merged_records: list[dict[str, Any]] = []
    replaced_fixtures: set[int] = set()
    for record in existing_records:
        fixture_id = record.get("fixture_id")
        if fixture_id not in allowed:
            merged_records.append(record)
            continue
        if (
            isinstance(fixture_id, int)
            and fixture_id not in replaced_fixtures
        ):
            merged_records.extend(new_by_fixture.get(fixture_id, []))
            replaced_fixtures.add(fixture_id)
    for fixture_id in fixture_ids:
        if fixture_id not in replaced_fixtures:
            merged_records.extend(new_by_fixture.get(fixture_id, []))
            replaced_fixtures.add(fixture_id)
    merged_records = _ordered_football_record_pool(merged_records)
    new_basis_by_fixture: dict[int, list[dict[str, Any]]] = {}
    for record in new_basis_records:
        fixture_id = record.get("fixture_id")
        if isinstance(fixture_id, int) and not isinstance(fixture_id, bool):
            new_basis_by_fixture.setdefault(fixture_id, []).append(record)
    merged_basis_records: list[dict[str, Any]] = []
    replaced_basis_fixtures: set[int] = set()
    for record in existing_basis_records:
        fixture_id = record.get("fixture_id")
        if fixture_id not in allowed:
            merged_basis_records.append(record)
            continue
        if (
            isinstance(fixture_id, int)
            and fixture_id not in replaced_basis_fixtures
        ):
            merged_basis_records.extend(
                new_basis_by_fixture.get(fixture_id, [])
            )
            replaced_basis_fixtures.add(fixture_id)
    for fixture_id in fixture_ids:
        if fixture_id not in replaced_basis_fixtures:
            merged_basis_records.extend(
                new_basis_by_fixture.get(fixture_id, [])
            )
            replaced_basis_fixtures.add(fixture_id)
    merged_basis_records = _select_football_record_catalog(
        merged_basis_records,
        limit=MAX_AUTOMATIC_BASIC_FORECASTS,
    )
    checks = dict(state.get("context_checks") or {})
    for fixture_id in fixture_ids:
        checks[str(fixture_id)] = checked_at.isoformat()
    errors = [
        str(error)
        for error in (
            list(state.get("errors") or [])
            + list(result.get("errors") or [])
        )
        if str(error).strip()
    ]
    previous_statuses = state.get("context_fixture_statuses")
    result_statuses = result.get("context_fixture_statuses")
    accounting_available = (
        state.get("context_accounting_available") is True
        and isinstance(previous_statuses, dict)
        and isinstance(result_statuses, dict)
    )
    if accounting_available:
        merged_statuses = dict(previous_statuses)
        merged_statuses.update(
            {
                str(fixture_id): status
                for fixture_id, status in result_statuses.items()
                if str(fixture_id).isdigit()
                and (model_refresh is None or int(fixture_id) in allowed)
                and status
                in {"verified", "data_incomplete", "unchecked", "deferred"}
            }
        )
        context_verified = sum(
            status == "verified" for status in merged_statuses.values()
        )
        context_incomplete = sum(
            status == "data_incomplete" for status in merged_statuses.values()
        )
        context_unchecked = sum(
            status == "unchecked" for status in merged_statuses.values()
        )
        context_deferred = sum(
            status == "deferred" for status in merged_statuses.values()
        )
        context_scope_complete = bool(merged_statuses) and all(
            status == "verified" for status in merged_statuses.values()
        )
    else:
        merged_statuses = {}
        context_verified = 0
        context_incomplete = 0
        context_unchecked = 0
        context_deferred = 0
        context_scope_complete = False

    refresh_operational_errors = result.get("operational_errors")
    refresh_operational_error_count = (
        len(refresh_operational_errors)
        if isinstance(refresh_operational_errors, list)
        else 0
    )
    # A later successful batch must not erase another game's outstanding
    # failed recomputation. The current missing games are already in errors.
    refresh_operational_error_count += len(pending_model_failures - unmodeled)
    previous_total_errors = int(state.get("operational_error_count") or 0)
    discovery_operational_error_count = int(
        state.get("discovery_operational_error_count")
        or (
            previous_total_errors
            if state.get("status") == "degraded"
            and not state.get("last_discovery_at")
            else 0
        )
    )
    total_operational_error_count = (
        discovery_operational_error_count + refresh_operational_error_count
    )
    refreshed.update(
        {
            "last_context_at": checked_at.isoformat(),
            **capture_report_fields(result),
            **original_capture_report_fields(result),
            **joint_comparison_report_fields(result),
            **decision_report_fields(result),
            "context_checks": checks,
            "candidates": merged_records,
            "basis_candidates": merged_basis_records,
            "riskobet_source_candidates": merged_risk_payloads,
            "riskobet_source_candidate_count": len(merged_risk_payloads),
            "riskobet_context_checked_fixture_ids": sorted(
                merged_risk_checked
            ),
            "approved_candidates": len(merged_records),
            "last_blocked_counts": dict(result.get("blocked_counts") or {}),
            "errors": list(dict.fromkeys(errors))[-20:],
            "base_fixture_count": len(merged_statuses),
            "context_fixtures": context_verified + context_incomplete,
            "context_verified_fixtures": context_verified,
            "context_data_incomplete_fixtures": context_incomplete,
            "context_unchecked_fixtures": context_unchecked,
            "deferred_context_fixtures": context_deferred,
            "context_scope_complete": context_scope_complete,
            "context_fixture_statuses": merged_statuses,
            "context_accounting_available": accounting_available,
            "discovery_operational_error_count": (
                discovery_operational_error_count
            ),
            "context_operational_error_count": refresh_operational_error_count,
            "operational_error_count": total_operational_error_count,
            "status": (
                "completed"
                if accounting_available
                and context_scope_complete
                and total_operational_error_count == 0
                else "degraded"
                if total_operational_error_count > 0
                else state.get("status", "completed")
            ),
        }
    )
    return refreshed


def _active_football_candidates(
    state: object,
    *,
    now: datetime,
    target_date: date,
) -> list[dict[str, Any]]:
    if not isinstance(state, dict):
        return []
    current = _utc(now)
    fresh = []
    for row in state.get("candidates") or []:
        if not isinstance(row, dict):
            continue
        checked = _parse_iso(row.get("context_checked_at"))
        if (
            checked is None
            or current - checked < timedelta(0)
            or current - checked > FOOTBALL_CONTEXT_MAX_AGE
        ):
            continue
        fresh.append(row)
    valid = _ranked_candidates(
        fresh,
        now=current,
        target_date=target_date,
        preserve_order=True,
    )
    return _ordered_football_record_pool(valid)


def _active_football_basis_candidates(
    state: object,
    *,
    now: datetime,
    target_date: date,
) -> list[dict[str, Any]]:
    if not isinstance(state, dict):
        return []
    current = _utc(now)
    fresh: list[dict[str, Any]] = []
    for row in state.get("basis_candidates") or []:
        if not isinstance(row, dict) or row.get("is_basic_forecast") is not True:
            continue
        checked = _parse_iso(row.get("context_checked_at"))
        if (
            checked is None
            or current - checked < timedelta(0)
            or current - checked > FOOTBALL_CONTEXT_MAX_AGE
        ):
            continue
        fresh.append(row)
    valid = _ranked_candidates(
        fresh,
        now=current,
        target_date=target_date,
        preserve_order=True,
    )
    return _select_football_record_catalog(
        valid,
        limit=MAX_AUTOMATIC_BASIC_FORECASTS,
    )


def _persisted_football_records(
    state: object,
    *,
    field_name: str,
    now: datetime,
    target_date: date,
    limit: Optional[int],
    basic_only: bool,
) -> list[dict[str, Any]]:
    """Keep valid future same-day models visible beyond the context TTL."""
    if (
        not isinstance(state, dict)
        or state.get("search_date") != target_date.isoformat()
    ):
        return []
    current = _utc(now)
    valid = _ranked_candidates(
        (
            row
            for row in (state.get(field_name) or [])
            if isinstance(row, dict)
            and (
                row.get("is_basic_forecast") is True
                if basic_only
                else True
            )
        ),
        now=current,
        target_date=target_date,
        preserve_order=True,
    )
    selected = (
        _ordered_football_record_pool(valid)
        if limit is None
        else _select_football_record_catalog(valid, limit=limit)
    )
    result: list[dict[str, Any]] = []
    for raw in selected:
        row = dict(raw)
        checked = _parse_iso(row.get("context_checked_at"))
        context_fresh = (
            checked is not None
            and timedelta(0) <= current - checked <= FOOTBALL_CONTEXT_MAX_AGE
        )
        context = row.get("context")
        context = context if isinstance(context, dict) else {}
        release_complete = context.get("release_context_complete")
        row["context_complete"] = context_fresh and (
            release_complete is True
            if isinstance(release_complete, bool)
            else True
        )
        row["context_stale"] = not context_fresh
        if not context_fresh:
            existing_summary = str(row.get("context_summary") or "").strip()
            stale_note = (
                "Kontextprüfung veraltet; vor einer Freigabe ist eine "
                "Aktualisierung nötig."
            )
            row["context_summary"] = " - ".join(
                part for part in (existing_summary, stale_note) if part
            )[:300]
        result.append(row)
    return result


def _football_record_release_eligible(row: object) -> bool:
    if not isinstance(row, dict):
        return False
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
        and row.get("model_scope") == MODEL_SCOPE_SAME_COMPETITION
        and row.get("context_stale") is not True
        and row.get("statistical_release_passed") is True
        # Cross-league FDR (20.10.2026) tests leagues x markets; the family is
        # then a whole multiple of the catalog, never a different catalog.
        and hypothesis_count_is_catalog_multiple(row.get("tested_hypotheses"))
        and -1.0 <= mean_advantage <= 1.0
        and 0.0 <= standard_error <= 1.0
        and 0.0 < lower_bound <= mean_advantage + 1e-9
        and 0.0 <= p_value <= q_value + 1e-9
        and q_value <= VALIDATION_FDR_ALPHA
    )


def load_state(path: str | Path = STATE_PATH) -> dict[str, Any]:
    state_path = Path(path)
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(payload, dict) or payload.get("version") != AUTOMATION_VERSION:
        return {}
    return payload


def _challenge_release_quote(
    strict_row: dict[str, Any], *, generated_at: datetime,
) -> Optional[MarketConsensus]:
    """Quote behind one published 15K row, or None when the row is not executable.

    Until 25.10.2026 the snapshot required a 45-minute consensus relative to
    the scan clock and failed as a whole; a list refilled by the price refresh
    (quotes observed after the scan) therefore never reached the 15K page.
    Under the floor policy the row is judged with its own evaluation clock and
    the floor status, and an inexecutable row is skipped, not the snapshot
    (owner 25.10.2026, Massnahme 1). The old contract is unchanged.
    """
    raw_quote = MarketConsensus.from_dict(strict_row.get("reference_quote"))
    if raw_quote is None:
        return None
    price_clock = generated_at
    if "reference_price_evaluated_at" in strict_row:
        evaluated = _parse_iso(strict_row["reference_price_evaluated_at"])
        if evaluated is None or _utc(evaluated) < _utc(generated_at):
            return None
        price_clock = evaluated
    quote = raw_quote if floor_only_pricing() else wettfinder_consensus(raw_quote, now=price_clock)
    if quote is None or not quote_matches_candidate(quote, strict_row):
        return None
    status = wettfinder_reference_price_status(
        quote,
        strict_row.get("minimum_odds"),
        candidate=strict_row,
        now=price_clock,
    )
    if status.code != "PLAYABLE" or not _reference_execution_matches_row(strict_row, quote, status):
        return None
    return quote


def build_scheduled_challenge_snapshot(
    document: object,
    *,
    scope: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Rebuild the automatic football result for the 15K consumer.

    The systemd timer already performs the expensive all-league discovery,
    context refresh and exact quote lookup.  Reusing that signed-by-schema
    artifact keeps the 15K page automatic and prevents a browser-local second
    scan.  Model forecasts remain visible on a degraded price/provider run;
    only the separate Echtgeld shortlist fails closed.
    """
    if (
        not isinstance(document, dict)
        or document.get("version") != AUTOMATION_VERSION
        or document.get("betting_policy_version") != BETTING_POLICY_VERSION
        or document.get("selection_policy_version")
        != SELECTION_POLICY_VERSION
    ):
        return None
    generated_at = _parse_iso(document.get("generated_at"))
    target_date = document.get("target_search_date")
    football = document.get("football")
    sources = document.get("sources")
    model_rows = document.get("model_candidates")
    challenge_release_rows = document.get("challenge_release_candidates")
    if (
        generated_at is None
        or not isinstance(target_date, str)
        or not isinstance(football, dict)
        or not isinstance(sources, dict)
        or not isinstance(model_rows, list)
        or not isinstance(challenge_release_rows, list)
        or len(challenge_release_rows)
        > MAX_AUTOMATED_CHALLENGE_RELEASE_CANDIDATES
    ):
        return None
    if isinstance(scope, dict):
        scope_date = str(scope.get("date") or "").strip()
        scope_leagues = scope.get("league_ids")
        scope_leagues_valid = (
            isinstance(scope_leagues, list)
            and all(
                isinstance(league_id, int) and not isinstance(league_id, bool)
                for league_id in scope_leagues
            )
        )
        if (
            scope_date != target_date
            or not scope_leagues_valid
            or sorted(scope_leagues or []) != sorted(ALTERNATIVE_MARKET_LEAGUES)
        ):
            return None

    payload_by_id: dict[str, dict[str, Any]] = {}
    for payload in football.get("discovery_candidates") or []:
        if not isinstance(payload, dict):
            continue
        candidate_id = str(payload.get("candidate_id") or "").strip()
        if candidate_id and candidate_id not in payload_by_id:
            payload_by_id[candidate_id] = payload
    record_by_id = {
        str(record.get("candidate_id") or "").strip(): record
        for record in (football.get("candidates") or [])
        if isinstance(record, dict)
        and str(record.get("candidate_id") or "").strip()
    }

    rebuilt: list[ChallengeCandidate] = []
    row_by_id: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    for row in model_rows:
        if not isinstance(row, dict) or row.get("source") != "football_challenge":
            continue
        candidate_id = str(row.get("candidate_id") or "").strip()
        if not candidate_id or candidate_id in seen_ids:
            continue
        payload = payload_by_id.get(candidate_id)
        record = record_by_id.get(candidate_id)
        candidate = _challenge_candidate_from_payload(payload)
        if candidate is None or not isinstance(record, dict):
            continue
        if (
            record.get("fixture_id") != candidate.fixture_id
            or record.get("market_key") != candidate.market_key
            or row.get("fixture_id") != candidate.fixture_id
            or row.get("market_key") != candidate.market_key
            or _parse_iso(row.get("scheduled_start"))
            != _parse_iso(candidate.kickoff)
        ):
            continue
        context = record.get("context")
        if not isinstance(context, dict):
            continue
        candidate.context = dict(context)
        rebuilt.append(candidate)
        row_by_id[candidate_id] = row
        seen_ids.add(candidate_id)

    forecast_candidates = [
        candidate
        for candidate in rebuilt
        if candidate_is_forecast_credible(candidate)
    ]
    model_by_key: dict[str, dict[str, Any]] = {}
    ambiguous_model_keys: set[str] = set()
    for model_row in model_rows:
        if not isinstance(model_row, dict):
            continue
        model_key = str(model_row.get("key") or "").strip()
        if not model_key:
            continue
        if model_key in model_by_key:
            ambiguous_model_keys.add(model_key)
            continue
        model_by_key[model_key] = model_row
    for model_key in ambiguous_model_keys:
        model_by_key.pop(model_key, None)
    challenge_release_keys: list[str] = []
    for strict_row in challenge_release_rows:
        if not isinstance(strict_row, dict):
            return None
        key = str(strict_row.get("key") or "").strip()
        if not key:
            return None
        challenge_release_keys.append(key)
    challenge_release_key_set = set(challenge_release_keys)
    model_keys_in_order = [
        str(model_row.get("key") or "").strip()
        for model_row in model_rows
        if isinstance(model_row, dict)
        and str(model_row.get("key") or "").strip()
    ]
    if (
        len(challenge_release_key_set) != len(challenge_release_keys)
        or any(key not in model_by_key for key in challenge_release_keys)
        or [
            key for key in model_keys_in_order if key in challenge_release_key_set
        ]
        != challenge_release_keys
    ):
        return None
    verified_release_quotes: dict[str, MarketConsensus] = {}
    overlay_fields = {"status", "evidence_stage", "release_contract"}
    # The normal consumer surface deliberately publishes no more than three
    # recommendations.  The challenge must optimize its own 2.00-3.00 ticket
    # over the complete strict football release pool instead of inheriting
    # that presentation cap.
    for strict_row in challenge_release_rows:
        key = str(strict_row.get("key") or "").strip()
        model_row = model_by_key.get(key)
        candidate_id = str(strict_row.get("candidate_id") or "").strip()
        if (
            not candidate_id
            or not isinstance(model_row, dict)
            or strict_row.get("source") != "football_challenge"
            or strict_row.get("status") != "RECOMMENDED"
            or strict_row.get("evidence_stage") != "RELEASED"
            or strict_row.get("release_contract")
            != AUTOMATED_FOOTBALL_RELEASE_CONTRACT
            or strict_row.get("reference_price_status") != "PLAYABLE"
            or not _football_record_release_eligible(strict_row)
            or model_row.get("evidence_stage") != "SHADOW"
            or "release_contract" in model_row
        ):
            return None
        strict_decision = {
            field: value
            for field, value in strict_row.items()
            if field not in overlay_fields
        }
        model_decision = {
            field: value
            for field, value in model_row.items()
            if field not in overlay_fields
        }
        if strict_decision != model_decision:
            return None
        quote = _challenge_release_quote(strict_row, generated_at=generated_at)
        if quote is None:
            if floor_only_pricing():
                continue  # this row is not executable; the list keeps the others
            return None
        if candidate_id in verified_release_quotes:
            return None
        verified_release_quotes[candidate_id] = quote

    release_candidates = [
        candidate
        for candidate in forecast_candidates
        if candidate_is_credible(candidate)
        and candidate.candidate_id in verified_release_quotes
        and quote_matches_candidate(
            verified_release_quotes[candidate.candidate_id],
            candidate,
        )
    ]
    football_source = sources.get("football")
    release_source_complete = (
        isinstance(football_source, dict)
        and int(football_source.get("operational_error_count") or 0) == 0
        and football.get("status") == "completed"
    )
    if not release_source_complete:
        release_candidates = []

    reference_quotes: dict[str, dict[str, Any]] = {}
    for candidate in forecast_candidates:
        row = row_by_id[candidate.candidate_id]
        quote = verified_release_quotes.get(candidate.candidate_id)
        if quote is None:
            quote = MarketConsensus.from_dict(row.get("reference_quote"))
        if quote is None or not quote_matches_candidate(quote, candidate):
            continue
        reference_quotes[candidate.candidate_id] = quote.to_dict()

    basis_forecasts = [
        candidate
        for candidate in forecast_candidates
        if market_is_basic_forecast(candidate.market_key)
    ]
    strict_forecasts = [
        candidate
        for candidate in forecast_candidates
        if not market_is_basic_forecast(candidate.market_key)
    ]
    return {
        "version": CHALLENGE_SNAPSHOT_VERSION,
        "automatic_source": "wettfinder_systemd_timer",
        "scanned_at": generated_at.isoformat(),
        "price_checked_at": generated_at.isoformat(),
        "scope": dict(scope) if isinstance(scope, dict) else None,
        "search_date": target_date,
        "search_end_date": target_date,
        "fixtures_found": int(football.get("fixtures_found") or 0),
        "fixtures_modeled": int(football.get("fixtures_modeled") or 0),
        "base_candidates": int(football.get("base_candidates") or 0),
        "base_fixture_count": int(football.get("base_fixture_count") or 0),
        "context_fixtures": int(football.get("context_fixtures") or 0),
        "context_verified_fixtures": int(
            football.get("context_verified_fixtures") or 0
        ),
        "context_data_incomplete_fixtures": int(
            football.get("context_data_incomplete_fixtures") or 0
        ),
        "context_unchecked_fixtures": int(
            football.get("context_unchecked_fixtures") or 0
        ),
        "deferred_context_fixtures": int(
            football.get("deferred_context_fixtures") or 0
        ),
        "context_scope_complete": football.get("context_scope_complete") is True,
        "context_fixture_statuses": dict(
            football.get("context_fixture_statuses") or {}
        ),
        "forecast_shortlist": strict_forecasts,
        "basis_forecasts": basis_forecasts,
        "shortlist": release_candidates,
        "price_candidates": release_candidates,
        "challenge_model_candidates": [
            candidate for candidate in forecast_candidates
            if candidate_is_15k_model_eligible(candidate)
        ],
        # Display-only saved rows keep evidence not carried by the rebuilt
        # ChallengeCandidate, without re-projecting or changing the artifact.
        "challenge_display_records": row_by_id,
        "base_shortlist": forecast_candidates,
        "reference_quotes": reference_quotes,
        "approved_candidates": len(release_candidates),
        "automatic_run_status": document.get("run_status"),
        "automatic_operational_error_count": int(
            document.get("operational_error_count") or 0
        ),
        "operational_errors": [],
        "errors": [],
    }


def build_next_day_challenge_preview(
    document: object,
    *,
    scope: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Read-only 15K preview of the listed next day (owner 11.11.2026, "heute und morgen").

    Rebuilt from the same artifact as the match day, with the next day's own
    football state and model rows and without any release pool: no ticket, tip,
    evidence or archive can follow. Only a validated next day of a current
    artifact qualifies; otherwise None (fail-closed, no provider scan).
    """
    if not isinstance(document, dict):
        return None
    try:
        target = date.fromisoformat(str(document.get("target_search_date")))
    except ValueError:
        return None
    next_day = automated_next_day(document, target)
    if next_day is None:
        return None
    snapshot = build_scheduled_challenge_snapshot(
        {
            **document,
            "football": document.get("football_next_day"),
            "target_search_date": next_day.isoformat(),
            "challenge_release_candidates": [],
        },
        scope=scope,
    )
    if snapshot is None:
        return None

    def next_day_only(candidates: list[ChallengeCandidate]) -> list[ChallengeCandidate]:
        kept = []
        for candidate in candidates:
            kickoff = _parse_iso(candidate.kickoff)
            if kickoff is not None and kickoff.tzinfo is not None and (
                kickoff.astimezone(ZURICH_TZ).date() == next_day
            ):
                kept.append(candidate)
        return kept

    for field in ("forecast_shortlist", "basis_forecasts", "challenge_model_candidates", "base_shortlist"):
        snapshot[field] = next_day_only(snapshot[field])
    kept_ids = {candidate.candidate_id for candidate in snapshot["base_shortlist"]}
    snapshot["reference_quotes"] = {
        key: value for key, value in snapshot["reference_quotes"].items() if key in kept_ids
    }
    snapshot["challenge_display_records"] = {
        key: value for key, value in snapshot["challenge_display_records"].items() if key in kept_ids
    }
    snapshot.update(shortlist=[], price_candidates=[], approved_candidates=0)
    return snapshot


def write_state(document: dict[str, Any], path: str | Path = STATE_PATH) -> None:
    """Atomically replace the public runtime artifact."""
    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_name(
        f".{state_path.name}.{os.getpid()}.tmp"
    )
    try:
        while True:
            serialized = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(serialized)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            if not check_write_deadlines(document, datetime.now(timezone.utc)):
                break
        os.replace(temporary, state_path)
        confirm_write(document)
        if _same_artifact_path(state_path, STATE_PATH) and (
                document.get("nhl_context_capture") or document.get("price_only_refresh")):
            try:
                from nhl_trial_log import after_publication
                after_publication(document, state_path.parent)
            except Exception as exc:
                logging.warning("NHL comparison capture failed: %s", type(exc).__name__)
            try:
                from nhl_markets import models, regulation_models
                from nhl_market_review import capture
                recorded = datetime.now(timezone.utc)
                plans = models(document.get("model_candidates", ()), recorded)
                goals = regulation_models(document.get("nhl_regulation_v1", ()), recorded)
                capture(state_path.parent, plans + goals, recorded)
            except Exception as exc:
                logging.warning("NHL line capture failed: %s", type(exc).__name__)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _finish_football_joint_capture(snapshot, capture, publication):
    """Use only committed prematch receipts at the actual later decision clock."""
    if capture is None or publication is None:
        return
    from football_joint_worker import publish_joint_capture_report
    current_decision = datetime.now(timezone.utc)
    # Freeze the actual post-capture clock now, but preserve later batches'
    # ORIGINAL priority. The shared finalizer publishes compact proofs only
    # after every owning batch has finished, using the same leftover envelope.
    publication._budget.defer_context_decisions(capture.path, publication.report(), decision_at=current_decision)
    snapshot["football_joint_comparison"] = publish_joint_capture_report(
        capture.path, publication.report(), decision_at=current_decision,
    )


def _worker_football_provider(api_key, weather_key):
    """The football provider of a background run: it waits once after a provider rate limit and asks again.

    Owner 18.11.2026 („Ja, reparieren“): on that night HTTP 429 answers of about 20 s cost the search for
    tomorrow 34 of 66 leagues (``challenge_15k.RATE_LIMIT_RETRY_DELAY_SECONDS``). App pages keep the plain
    provider and never wait. A test double without the switch is returned as it is.
    """
    provider = ChallengeDataProvider(api_key, weather_key)
    enable = getattr(provider, "enable_rate_limit_retry", None)
    if callable(enable):
        enable()
    return provider


def _default_football_scan(
    search_date: date,
    config: AppConfig,
    *,
    original_capture_limits=None,
    original_capture_budget=None,
    form_comparison_capture=None,
    one_x_capture=None,
    supplemental_capture=None,
    corner_joint_capture=None,
) -> dict[str, Any]:
    if not config.api_football_key:
        raise RuntimeError("API_FOOTBALL_KEY is not configured")
    provider = _worker_football_provider(
        config.api_football_key,
        config.weather_key,
    )
    from context_sources.football_capture import capture_football_worker
    with capture_football_worker(provider, baseline_enabled=original_capture_limits is not None) as capture:
        publication = None
        if original_capture_limits is not None:
            from context_models.football_original_publication import publication_for_worker
            publication = publication_for_worker(capture, original_capture_limits, shared_budget=original_capture_budget)
        snapshot = scan_daily_challenge(
            provider,
            list(ALTERNATIVE_MARKET_LEAGUES),
            search_date,
            MAX_SCAN_FIXTURES,
            allow_above_challenge_probability=True,
            candidate_profile="wettfinder",
            **({"original_publication": publication} if publication is not None else {}),
            **({"form_comparison_capture": form_comparison_capture} if form_comparison_capture is not None else {}),
            **({"one_x_capture": one_x_capture} if one_x_capture is not None else {}),
            **({"supplemental_capture": supplemental_capture} if supplemental_capture is not None else {}),
            **({"corner_joint_capture": corner_joint_capture} if corner_joint_capture is not None else {}),
        )
    if capture is not None:
        snapshot["context_capture"] = capture.report()
    _finish_football_joint_capture(snapshot, capture, publication)
    return snapshot


_FORM_COMPARISON_DB = "football_form_comparison.db"


def _compound_quote_options(packets, rows, quotes, *, now, model_anchors=()):
    study = isinstance(quotes, CompoundQuotes)
    if (not packets and not study) or quotes is None:
        return {}
    from football_compound_publication import compound_price_targets
    # Use frozen football rows only as identity proof for fixtures already
    # selected through the role-less RisikoBet price path. Do not append
    # anything to the ordinary request rows or advance their cooldown.
    direct, price_only = set(), set()
    for row in rows:
        fixture_id = row.get('fixture_id')
        if type(fixture_id) is not int or fixture_id <= 0:
            continue
        is_price_only = str(row.get('candidate_id') or '').startswith('price:')
        (price_only if is_price_only else direct).add(fixture_id)
    need_anchor = price_only - direct
    anchors = [row for row in model_anchors if row.get('source') == 'football_challenge'
               and row.get('fixture_id') in need_anchor]
    targets = compound_price_targets(packets, [*rows, *anchors], now=now,
                                     target_models=quotes.models if isinstance(quotes, CompoundQuotes) else None)
    if not targets and not study:
        return {}
    options = {'compound_targets': targets, 'compound_quotes': quotes}
    if anchors:
        options['compound_model_anchors'] = anchors
    return options


def _publish_special_football_prices(state_path, quotes, *, now):
    if isinstance(quotes, CompoundQuotes) and (quotes.corner_models or quotes.corner_batches):
        try:
            from corner_joint_review import save
            save(Path(state_path).parent, quotes.corner_models, quotes.corner_batches.values(), now=now)
            quotes.corner_models.clear()
            quotes.corner_batches.clear()
        except Exception as exc:
            logging.getLogger(__name__).warning("Corner study write failed (%s)", type(exc).__name__)
    if isinstance(quotes, CompoundQuotes) and quotes.special_football:
        try:
            from special_football_prices import publish
            publish(Path(state_path).parent, quotes.special_football.values(), now=now)
            quotes.special_football.clear()
        except Exception as exc:
            logging.getLogger(__name__).warning("Special football price write failed (%s)", type(exc).__name__)


def _publish_football_compounds(state_path, publication, packets, quotes, *, now, allow_empty=False):
    _publish_special_football_prices(state_path, quotes, now=now)
    if not packets and not allow_empty:
        return
    from football_compound_publication import FILENAME, write_football_compounds
    try:
        written = write_football_compounds(Path(state_path).with_name(FILENAME), publication, packets, quotes, now=now)
    except (OSError, TypeError, ValueError) as exc:
        logging.getLogger(__name__).warning('Compound-market publication failed (%s)', type(exc).__name__)
        return
    if written and isinstance(quotes, CompoundQuotes) and quotes.books:
        try:
            from football_compound_offers import record_offers
            record_offers(Path(state_path).parent, quotes, now=now)
            quotes.books.clear()
        except Exception as exc:
            logging.getLogger(__name__).warning('Compound offer evidence failed (%s)', type(exc).__name__)


def _publish_football_form_comparison(state_path, pairs, *, recorded_at):
    """Keep optional measurement behind public forecasts; never delay their first write."""
    path = Path(state_path).with_name(_FORM_COMPARISON_DB)
    try:
        if not pairs and not path.is_file():
            return
        from football_form_comparison import append_pairs, league_report
        from runtime_paths import atomic_write_text

        capture = append_pairs(path, pairs, recorded_at=recorded_at) if pairs else None
        report = league_report(path)
        report.update(generated_at=recorded_at.isoformat(), capture=capture)
        atomic_write_text(path.with_name("football_form_comparison_latest.json"),
                          json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    except Exception as exc:
        logging.getLogger(__name__).warning("Football form comparison unavailable: %s", type(exc).__name__)
    try:
        from riskobet_selection_comparison import report as compare_riskobet
        from runtime_paths import atomic_write_text

        if path.with_name("riskobet.db").is_file():
            atomic_write_text(path.with_name("riskobet_selection_latest.json"),
                              json.dumps(compare_riskobet(path.parent, recorded_at), allow_nan=False) + "\n")
    except Exception as exc:
        logging.getLogger(__name__).warning("RisikoBet selection comparison unavailable: %s", type(exc).__name__)


def _default_football_context_refresh(
    candidates: list[ChallengeCandidate],
    search_date: date,
    current: datetime,
    config: AppConfig,
    *,
    recompute_models: bool = False,
    original_capture_limits=None,
    original_capture_budget=None,
) -> dict[str, Any]:
    if not config.api_football_key:
        raise RuntimeError("API_FOOTBALL_KEY is not configured")
    provider = _worker_football_provider(
        config.api_football_key,
        config.weather_key,
    )
    from context_sources.football_capture import capture_football_worker
    publication = None
    with capture_football_worker(provider, baseline_enabled=recompute_models and original_capture_limits is not None) as capture:
        if recompute_models:
            if original_capture_limits is not None:
                from context_models.football_original_publication import publication_for_worker
                publication = publication_for_worker(capture, original_capture_limits, shared_budget=original_capture_budget)
            snapshot = refresh_fixture_models(provider, candidates, search_date, now=current,
                **({"original_publication": publication} if publication is not None else {}))
        else:
            snapshot = refresh_discovered_candidates(
                provider, candidates, search_date, now=current, max_candidates=15,
            )
    if capture is not None:
        snapshot["context_capture"] = capture.report()
    _finish_football_joint_capture(snapshot, capture, publication)
    return snapshot


def _live_only_football_state(state):
    if not isinstance(state, dict) or "live_goal_priors" not in state:
        return {}
    return {k: state[k] for k in ("search_date", "discovery_model_version", "live_goal_priors")}


def _football_next_day(
    previous_state: object,
    search_date: date,
    *,
    rescan: bool,
    scanner: Callable[[date], dict[str, Any]],
    refresher: Callable[[list[ChallengeCandidate], date, datetime], dict[str, Any]],
    max_batches: int,
    now: datetime,
    clock: Callable[[], datetime],
    stage: Callable[..., Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Discover and check the next Zurich day on its own state (Folgetag, 02.11.2026).

    Without a new daily discovery the persisted next-day state is reused. A
    failure drops the next day only; the match day keeps its own status. Like
    the match day, a partial scan (single provider errors) keeps every fixture
    whose own model and context record are complete (owner 05.11.2026).
    """
    summary: dict[str, Any] = {"search_date": search_date.isoformat()}
    state = (
        dict(previous_state)
        if isinstance(previous_state, dict)
        and previous_state.get("search_date") == search_date.isoformat()
        and "status" in previous_state
        else None
    )
    current = now
    context_fixture_ids: list[int] = []
    try:
        if state is None or rescan:
            snapshot = stage("football_discovery_next_day", scanner, search_date)
            if not isinstance(snapshot, dict):
                raise RuntimeError("football scanner returned no document")
            state = _football_state_from_snapshot(
                snapshot, attempted_at=current, search_date=search_date,
            )
            current = clock()
        for _batch_index in range(max(0, max_batches)):
            batch_fixture_ids = football_context_due_fixture_ids(state, now=current)
            if not batch_fixture_ids:
                break
            pool = _discovered_candidates_for_fixtures(state, batch_fixture_ids)
            if not pool:
                raise RuntimeError("next-day football pool is invalid")
            result = stage("football_context_next_day", refresher, pool, search_date, current)
            if not isinstance(result, dict):
                raise RuntimeError("football context refresher returned no document")
            current = clock()
            state = _merge_context_refresh(
                state, result, fixture_ids=batch_fixture_ids, checked_at=current,
            )
            context_fixture_ids.extend(batch_fixture_ids)
    except Exception as exc:
        # Provider messages can carry request details; the public summary keeps the type only.
        return _live_only_football_state(state), {**summary, "status": "failed", "failure_type": type(exc).__name__}
    summary["context_fixture_count"] = len(context_fixture_ids)
    if _validated_football_context_statuses(state) is None:
        return _live_only_football_state(state), {**summary, "status": "degraded"}
    partial_errors = int(state.get("operational_error_count") or 0)
    if state.get("status") != "completed" or partial_errors:
        return state, {**summary, "status": "scanned_partial", "partial_operational_errors": partial_errors}
    return state, {**summary, "status": "scanned"}


# Owner 13.11.2026 ("alles erledigen"): a football game that starts in the night after the
# match day was never settled. Its own match-day run records forecasts at about
# 03:45-04:10 Zurich, after kickoff, and a next-day row was never evidence. The run before
# therefore records next-day football rows that start before 04:30 Zurich as evidence only.
# They stay a next-day preview: never a tip, 15K row, Doublebet choice, shadow or archive.
NIGHT_GAME_KICKOFF_BEFORE = (4, 30)


def _night_game_cutoff(next_target: date) -> datetime:
    hour, minute = NIGHT_GAME_KICKOFF_BEFORE
    return datetime(next_target.year, next_target.month, next_target.day, hour, minute, tzinfo=ZURICH_TZ)


def _night_game_rows(rows: Iterable[Mapping[str, Any]], next_target: date) -> list:
    """Next-day football rows that start before the match-day run can record them."""
    from forecast_evidence import _SPORTS

    day_start = datetime(next_target.year, next_target.month, next_target.day, tzinfo=ZURICH_TZ)
    cutoff = _night_game_cutoff(next_target)
    kept = []
    for row in rows:
        if _SPORTS.get(str(row.get("sport") or "").casefold()) != "football":
            continue
        start = _parse_iso(row.get("scheduled_start") or row.get("starts_at"))
        if start is not None and day_start <= start < cutoff:
            kept.append(row)
    return kept


def _record_night_game_evidence(document: Mapping[str, Any], rows: list, evidence_path: Path, *,
                                next_target: date) -> dict[str, Any]:
    """Record night games with the run's own decision clock and policy, apart from today's run."""
    from forecast_evidence import record_forecast_run

    night_document = {key: document[key] for key in (
        "generated_at", "decision_at", "selection_policy_version", "betting_policy_version") if key in document}
    night_document["model_candidates"] = list(rows)
    summary: dict[str, Any] = {"kickoff_before": _night_game_cutoff(next_target).isoformat()}
    try:
        recorded = record_forecast_run(night_document, evidence_path, model_version=CHALLENGE_PREDICTION_VERSION)
    except Exception as exc:
        return {**summary, "status": "failed", "failure_type": type(exc).__name__}
    return {
        **summary,
        "run_id": recorded["run_id"],
        "recorded": recorded["recorded"],
        "rejected_count": len(recorded["rejected"]),
        "quote_rejected_count": len(recorded["quotes_rejected"]),
        "status": "completed" if not recorded["rejected"] else "partial",
    }


NEXT_DAY_TEAM_SPORTS = ("basketball", "ice_hockey")


def _team_sport_next_day(
    previous: Mapping[str, Any],
    sources: Optional[Mapping[str, object]],
    *,
    target: date,
    clock: Callable[[], datetime],
    stage: Callable[..., Any],
    regulation=None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Tomorrow's basketball and ice hockey research rows (owner step 3a, 11.11.2026).

    Without new research (``sources`` is None) the previous run's rows for the
    same next day are projected again from their own snapshots while still
    valid. A native NHL game within today's overnight horizon (24 h, at least up to
    06:00 Zurich tomorrow) stays a match-day row. A failure
    drops that sport's next day only, and RisikoBet never sees these snapshots.
    Rows are projected at a clock read after loading, never before a model clock.
    """
    from types import SimpleNamespace

    from riskobet_automation import snapshot_from_dict
    from team_sport_forecasts import (
        SOURCE as TEAM_SOURCE, SPORT_NAMES, automatic_team_sport_day, team_sport_forecast_rows,
        valid_research_row,
    )

    next_target = target + timedelta(days=1)

    def tomorrow_rows(snapshots) -> list[dict[str, Any]]:
        now = _utc(clock())
        kept = []
        if regulation is not None:
            from nhl_markets import regulation_snapshots
            regulation.extend(raw for raw in regulation_snapshots(snapshots, now, next_target)
                              if not automatic_team_sport_day(starts_at=_parse_iso(raw["starts_at"]),
                                 now=now, target_date=target, sport="ice_hockey", provider="NHL"))
        for row in team_sport_forecast_rows(SimpleNamespace(snapshots=tuple(snapshots)), now=now,
                                            target_date=next_target):
            start = _parse_iso(row["scheduled_start"])
            if (start.astimezone(ZURICH_TZ).date() == next_target and valid_research_row(row, now=now)
                    and not automatic_team_sport_day(starts_at=start, now=now, target_date=target,
                                                     sport=row["team_sport_snapshot"]["sport"],
                                                     provider=row["fixture_source"])):
                kept.append(row)
        return kept

    previous_rows = (
        previous.get("model_candidates") or ()
        if isinstance(previous, Mapping) and previous.get("next_day_search_date") == next_target.isoformat()
        else ()
    )
    rows: list[dict[str, Any]] = []
    summaries: dict[str, dict[str, Any]] = {}
    for sport in NEXT_DAY_TEAM_SPORTS:
        summary: dict[str, Any] = {"search_date": next_target.isoformat()}
        if sources is None:
            snapshots = {}
            for row in previous_rows:
                if not isinstance(row, dict) or row.get("source") != TEAM_SOURCE or row.get("sport") != SPORT_NAMES[sport]:
                    continue
                try:
                    snapshot = snapshot_from_dict(row.get("team_sport_snapshot"))
                except (KeyError, TypeError, ValueError):
                    continue
                snapshots[snapshot.snapshot_id] = snapshot
            sport_rows = tomorrow_rows(snapshots.values())
            summary["source"] = "reused"
        elif sport in sources:
            summary["source"] = "scanned"
            try:
                source = sources[sport]
                batch = stage(f"{sport}_next_day", source) if callable(source) else source
                if not isinstance(batch, RiskSourceBatch) or batch.sport != sport:
                    raise TypeError("next-day source returned no batch of its sport")
                sport_rows = tomorrow_rows(batch.snapshots)
            except Exception as exc:
                # Provider messages can carry request details; the summary keeps the type only.
                summaries[sport] = {**summary, "status": "failed", "failure_type": type(exc).__name__}
                continue
            if batch.errors:
                summary["partial_errors"] = len(batch.errors)
        else:
            continue
        rows.extend(sport_rows)
        summaries[sport] = summary
    return rows, summaries


def _normalized_sport(row: Mapping[str, Any]) -> str:
    return str(row.get("sport") or "").strip().casefold().replace("ß", "ss")


def _other_sports_next_day_ledger(
    existing_rows: Iterable[dict[str, Any]],
    rows: Iterable[dict[str, Any]],
    *,
    now: datetime,
    next_target: date,
) -> list[dict[str, Any]]:
    """Tomorrow's basketball, ice hockey and e-sport ledger (owner step 3a, 11.11.2026).

    It takes only what the reader's caps leave after today; a key or event already
    listed stays out. Football's next day is searched after today's publication
    (audit H5, 16.11.2026) and inserted in front of these rows. E-sport prices are classified
    again at the publication clock, as ``_revalidate_publication_price_overlays``
    does for today, so the reader reproduces each stored status.
    """
    existing = [row for row in existing_rows if isinstance(row, dict)]
    taken_keys = {str(row.get("key") or "").strip() for row in existing}
    taken_events = {str(row.get("event_identity") or "").strip() for row in existing} - {""}
    counts = Counter(_normalized_sport(row) for row in existing)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = str(row.get("key") or "").strip()
        event = str(row.get("event_identity") or "").strip()
        if not key or key in taken_keys or (event and event in taken_events):
            continue
        grouped.setdefault(_normalized_sport(row), []).append(row)
    ledger: list[dict[str, Any]] = []
    for sport, sport_rows in grouped.items():
        limit = min(MAX_AUTOMATIC_OTHER_CANDIDATES_PER_SPORT - counts[sport],
                    MAX_AUTOMATIC_CANDIDATES - len(existing) - len(ledger))
        if limit < 1:
            continue
        ledger.extend(build_model_selection_ledger((), sport_rows, now=now, target_date=next_target, limit=limit))
    esports = [row for row in ledger if row.get("source") == "esports_shadow"]
    priced = [dict(row) for row in esports if row.get("reference_quote") is not None]
    quotes = {
        str(row.get("candidate_id") or ""): MarketConsensus.from_dict(row["reference_quote"])
        for row in priced
    }
    _apply_reference_quotes(esports, priced, quotes, now=now, price_evaluated_at=now)
    return ledger


def _saved_tennis_next_day(tennis_loader, *, publication: datetime, next_target: date):
    """Project qualifying saved tennis predictions, never scan or price a preview."""
    from ev_signal_sources import (
        TENNIS_NEXT_DAY_PREVIEW_VERSION, _valid_tennis_next_day_record,
    )

    diagnostics: dict[str, Any] = {}
    summary = {"search_date": next_target.isoformat(), "source": "stored_model", "candidate_count": 0, "games": 0}
    try:
        rows = tennis_loader(now=publication, today=next_target.isoformat(), **(
            {"diagnostics": diagnostics} if tennis_loader is tennis_model_signals else {}))
        trusted = []
        supplied = 0
        for signal in rows:
            supplied += 1
            if (signal.source != 'tennis_model' or signal.reference_quote is not None
                    or signal.price_checked_at is not None or (row := _signal_record(signal)) is None):
                continue
            row['status'] = 'MODEL_SELECTION'
            if _valid_tennis_next_day_record(row, publication=publication, day=next_target):
                trusted.append(row)
    except Exception as exc:
        return None, {**summary, "status": "failed", "failure_type": type(exc).__name__}

    keys = Counter(row['key'] for row in trusted)
    events = Counter(row['event_identity'] for row in trusted)
    rows = [row for row in trusted if keys[row['key']] == 1 and events[row['event_identity']] == 1]
    if len(rows) > MAX_AUTOMATED_OTHER_CANDIDATES_PER_SPORT:
        rows = []
    summary.update(diagnostics, candidate_count=len(rows), games=len(rows), withheld_preview_binding=supplied-len(rows))
    if rows:
        summary['status'] = 'listed'
        return {"version": TENNIS_NEXT_DAY_PREVIEW_VERSION, "search_date": next_target.isoformat(),
                "candidates": rows}, summary
    summary['status'] = 'no_eligible_model' if supplied or diagnostics.get('saved_model_rows') else 'empty'
    return None, summary


def _challenge_leg_capable(row: dict[str, Any], *, now: datetime) -> bool:
    """A stored playable row whose fresh offer can price a 15K ticket leg."""
    quote = MarketConsensus.from_dict(row.get("reference_quote"))
    return challenge_leg_odds(quote, candidate=row, now=now) is not None


def _apply_reference_quotes(
    model_rows: list[dict[str, Any]],
    price_rows: list[dict[str, Any]],
    quotes: dict[str, MarketConsensus],
    *,
    now: datetime,
    previous_rows: Iterable[dict[str, Any]] = (),
    price_evaluated_at: Optional[datetime] = None,
    range_price_bounds: Optional[Mapping[tuple[int, str, str], dict]] = None,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Attach only freshly fetched exact prices without altering forecasts."""
    execution_fields = (
        "reference_quote_source",
        "reference_quote_executable_odds",
        "reference_quote_bookmaker",
        "reference_quote_bookmaker_id",
        "reference_quote_observed_at",
    )

    def clear_execution(target: dict[str, Any]) -> None:
        for field in execution_fields:
            target.pop(field, None)

    def direct_status(quote, row):
        if floor_only_pricing() and range_price_bounds is not None and football_team_range_price_key(row):
            # Only age/median of an actual bound quote can decide stage 1.
            # The previous/fresh range bound is considered once, below.
            return floor_price_status(quote, now=now)
        return wettfinder_reference_price_status(quote, row.get("minimum_odds"), candidate=row, now=now)

    def persist_execution(
        target: dict[str, Any],
        quote: MarketConsensus,
        status,
    ) -> None:
        target["reference_quote_source"] = quote.source
        target["reference_quote_executable_odds"] = status.usable_odds
        target["reference_quote_bookmaker"] = status.bookmaker
        target["reference_quote_bookmaker_id"] = status.bookmaker_id
        target["reference_quote_observed_at"] = status.observed_at

    model_by_id = {
        str(row.get("candidate_id") or "").strip(): row
        for row in model_rows
        if str(row.get("candidate_id") or "").strip()
    }
    # Preserve exact previous observations before clearing row fields. A
    # failed request does not prove that a previously known price vanished.
    # Conflicting previous observations cannot choose a convenient fallback.
    previous_quotes: dict[str, Optional[MarketConsensus]] = {}
    for previous in previous_rows:
        if not isinstance(previous, dict):
            continue
        candidate_id = str(previous.get("candidate_id") or "").strip()
        target = model_by_id.get(candidate_id)
        quote = MarketConsensus.from_dict(previous.get("reference_quote"))
        if (
            target is None
            or quote is None
            or not quote_matches_candidate(quote, previous)
            or not quote_matches_candidate(quote, target)
        ):
            continue
        if candidate_id in previous_quotes and previous_quotes[candidate_id] != quote:
            previous_quotes[candidate_id] = None
        else:
            previous_quotes[candidate_id] = quote
    for row in model_rows:
        row.pop("reference_quote", None)
        row.pop("quote_provider_event_id", None)
        row.pop("reference_price_evaluated_at", None)
        clear_execution(row)
        row["reference_price_status"] = "UNAVAILABLE"

    status_counts: dict[str, int] = {}
    playable: list[dict[str, Any]] = []
    quoted_ids: set[str] = set()
    for row in price_rows:
        clear_execution(row)
        row.pop("reference_price_evaluated_at", None)
        candidate_id = str(row.get("candidate_id") or "").strip()
        model_row = model_by_id.get(candidate_id)
        raw_quote = quotes.get(candidate_id)
        if not quote_matches_candidate(raw_quote, row):
            status_code = "UNAVAILABLE"
            row.pop("reference_quote", None)
        else:
            quoted_ids.add(candidate_id)
            quote = wettfinder_consensus(raw_quote, now=now) or raw_quote
            quotes[candidate_id] = quote
            row["reference_quote"] = quote.to_dict()
            if price_evaluated_at is not None:
                row["reference_price_evaluated_at"] = _utc(price_evaluated_at).isoformat()
            if quote.provider_event_id:
                row["quote_provider_event_id"] = quote.provider_event_id
            if model_row is not None:
                model_row["reference_quote"] = row["reference_quote"]
                if price_evaluated_at is not None:
                    model_row["reference_price_evaluated_at"] = row["reference_price_evaluated_at"]
                if quote.provider_event_id:
                    model_row["quote_provider_event_id"] = (
                        quote.provider_event_id
                    )
            status = direct_status(quote, row)
            status_code = status.code
            if status_code == "PLAYABLE":
                persist_execution(row, quote, status)
                if model_row is not None:
                    persist_execution(model_row, quote, status)
        row["reference_price_status"] = status_code
        if model_row is not None:
            model_row["reference_price_status"] = status_code
        status_counts[status_code] = status_counts.get(status_code, 0) + 1
        if status_code == "PLAYABLE":
            playable.append(row)
    # Rotation or an unsuccessful request must not erase an exact observation.
    # Never renew its quote clocks or count it as newly fetched. A failed
    # refresh keeps only display evidence, not execution fields or a release.
    checked_ids = {str(row.get("candidate_id") or "") for row in price_rows}
    for candidate_id, quote in previous_quotes.items():
        target = model_by_id.get(candidate_id)
        if target is None or candidate_id in quoted_ids:
            continue
        if quote is None or not quote_matches_candidate(quote, target):
            continue
        target["reference_quote"] = quote.to_dict()
        if quote.provider_event_id:
            target["quote_provider_event_id"] = quote.provider_event_id
        if candidate_id in checked_ids and not floor_only_pricing():
            # Old contract: a checked row without a fresh quote keeps the
            # observation as display evidence only. Under the floor policy the
            # retained observation is the floor evidence itself (owner
            # 25.10.2026, Massnahme 1): classify it with its evaluation clock,
            # so the app loader can rebind it instead of withholding the row.
            continue
        if price_evaluated_at is not None:
            target["reference_price_evaluated_at"] = _utc(price_evaluated_at).isoformat()
        status = direct_status(quote, target)
        target["reference_price_status"] = status.code
        if status.code == "PLAYABLE":
            persist_execution(target, quote, status)
            playable.append(target)
    _attach_floor_price_bounds(model_rows, now=now, range_price_bounds=range_price_bounds)
    return status_counts, playable


def _attach_floor_price_bounds(rows: Iterable[dict[str, Any]], *, now: datetime,
                               range_price_bounds: Optional[Mapping[tuple[int, str, str], dict]] = None) -> None:
    """Stage 2 of the floor price check (owner 25.10.2026).

    A football goal range without a direct quote gets a bound derived from the
    priced over/under lines of the exact fixture revision (``reference_price_bound``);
    the price status reads it wherever the floor is evaluated (card, loader,
    republication, signals). Rows keep their stored status; a row whose stale
    direct quote left it ``UNPRICED`` is reclassified with its new bound so the
    app loader reproduces the stored code. Docs: docs/audits/2026-10-25-preispruefung-dreistufig.md.
    """
    rows = [row for row in rows if isinstance(row, dict)]
    for row in rows:
        row.pop("reference_price_bound", None)
    if not floor_only_pricing():
        return
    siblings: dict[tuple[int, str, int, int], dict[str, dict[str, Any]]] = {}
    for row in rows:
        if row.get("source") == "football_challenge" and row.get("reference_quote") is not None:
            binding = football_range_fixture_binding(row)
            if binding is not None:
                siblings.setdefault(binding, {})[str(row.get("market_key") or "").strip().upper()] = row
    for row in rows:
        if row.get("source") != "football_challenge" or row.get("reference_price_status") in {"PLAYABLE", "BELOW_FLOOR"}:
            continue
        identity = football_team_range_price_key(row) if range_price_bounds is not None else None
        bound = (valid_football_team_range_price_bound(range_price_bounds.get(identity), row, now=now)
                 if identity is not None else None)
        if bound is None and (binding := football_range_fixture_binding(row)) in siblings:
            bound = derive_range_price_bound(row, siblings[binding], now=now)
        if bound is not None:
            row["reference_price_bound"] = bound
        if (bound is not None or identity is not None) and row.get("reference_quote") is not None and (
                row.get("reference_price_status") == "UNPRICED"):
            quote = MarketConsensus.from_dict(row["reference_quote"])
            row["reference_price_status"] = wettfinder_reference_price_status(
                quote, row.get("minimum_odds"), candidate=row, now=now).code


def _floor_withheld(row: dict[str, Any], *, now: Optional[datetime]) -> bool:
    """Floor verdict for a stored row (owner 23./25.10.2026).

    A stored ``BELOW_FLOOR`` (median quote under 1.20) withholds the row. A row
    without a direct quote is withheld when its derived range price is under
    1.20 or, without such evidence, when the model sees 65 % or more.
    """
    if row.get("reference_price_status") == "BELOW_FLOOR":
        return True
    if not floor_only_pricing() or row.get("reference_quote") is not None:
        return False
    status = wettfinder_reference_price_status(None, row.get("minimum_odds"), candidate=row,
                                               now=now or datetime.now(timezone.utc))
    return status.code == "BELOW_FLOOR"


def _floor_playable_rows(model_rows: Iterable[dict[str, Any]], *, now: Optional[datetime] = None
                         ) -> list[dict[str, Any]]:
    """Every model row the three-stage floor check does not withhold.

    Rows without any quote stay playable (``UNPRICED``) only when a derived
    range price reaches 1.20 or the model probability is below 65 %. Price
    never reorders a forecast.
    """
    return [
        {**row, "status": "PRICE_REQUIRED"}
        for row in model_rows
        if isinstance(row, dict) and not _floor_withheld(row, now=now)
    ]


def _revalidate_publication_price_overlays(document: dict[str, Any], *, now: datetime,
                                           range_price_bounds: Optional[Mapping[tuple[int, str, str], dict]] = None) -> None:
    """Recheck cached observations after slow research, without another request.

    Only the real evaluation clock advances. Price receipt clocks, model
    probabilities and catalog order are not renewed or recalculated here.
    """
    model_rows = document["model_candidates"]
    for source in ("football_challenge", "tennis_shadow", "esports_shadow"):
        group = [row for row in model_rows if row.get("source") == source]
        prices = [dict(row) for row in group if row.get("reference_quote") is not None]
        quotes = {
            str(row.get("candidate_id") or ""): MarketConsensus.from_dict(row["reference_quote"])
            for row in prices
        }
        _apply_reference_quotes(group, prices, quotes, now=now, price_evaluated_at=now,
                                range_price_bounds=range_price_bounds if source == "football_challenge" else None)

    by_key = {row["key"]: row for row in model_rows}
    for field in ("candidates", "challenge_release_candidates"):
        refreshed = []
        for previous in document[field]:
            model = by_key.get(previous.get("key"))
            if model is None:
                continue
            if floor_only_pricing():
                if _floor_withheld(model, now=now):
                    continue
            elif model.get("reference_price_status") != "PLAYABLE":
                continue
            overlay = {name: previous[name] for name in ("status", "evidence_stage", "release_contract")
                       if name in previous}
            refreshed.append({**model, **overlay})
        document[field] = refreshed

    for source, name in (("football_challenge", "football"), ("tennis_shadow", "tennis"),
                         ("esports_shadow", "esports")):
        status = document["sources"].get(name)
        if not isinstance(status, dict):
            continue
        status["published_recommendation_count"] = sum(
            row.get("source") == source for row in document["candidates"])
        status["published_model_selection_count"] = sum(row.get("source") == source for row in model_rows)
        if name == "football":
            status["challenge_release_candidate_count"] = len(document["challenge_release_candidates"])


def _safe_quote_loader_error(exc: Exception) -> list[str]:
    """Return a persistable provider error without exception details."""
    return [f"Quotenabruf fehlgeschlagen ({type(exc).__name__})"]


def _bind_received_quotes(quotes, candidates_by_id, diagnostics):
    """A parsed offer is not an exact-candidate success until binding passes."""
    bound = {}
    for candidate_id, quote in quotes.items():
        if quote_matches_candidate(quote, candidates_by_id.get(candidate_id)):
            bound[candidate_id] = quote
        elif candidate_id in candidates_by_id:
            detail = dict(diagnostics.get(candidate_id) or {})
            detail['reason_code'] = 'IDENTITY_MISMATCH'
            diagnostics[candidate_id] = detail
    return bound


def _persist_quote_diagnostics(rows, checked_rows, diagnostics, *, now, errors=()):
    """Replace the latest attempt with small, provider-secret-free facts."""
    checked = {row.get('candidate_id') for row in checked_rows}
    allowed = {'reason_code', 'fetched_at', 'checked_at', 'provider_updated_at',
               'bookmaker_count', 'error_type', 'http_status', 'pagination_complete',
               'pagination_pages_received', 'pagination_total_pages', 'pagination_failure'}
    for row in (*rows, *checked_rows):
        candidate_id = row.get('candidate_id')
        if candidate_id not in checked:
            continue
        raw = diagnostics.get(candidate_id)
        detail = {key: value for key, value in (raw.items() if isinstance(raw, dict) else ())
                  if key in allowed and isinstance(value, (str, int, float, bool))}
        if not detail.get('reason_code'):
            detail = dict(reason_code='REQUEST_FAILED' if errors else 'UNKNOWN_NOT_RECEIVED',
                          checked_at=_utc(now).isoformat())
        row['reference_price_diagnostic'] = detail


def _operational_quote_errors(errors: Iterable[object]) -> list[str]:
    """Separate provider failures from normal market/coverage absence."""

    unavailable_markers = (
        "keine aktive tennis-konkurrenz",
        "zu viele aktive tennis-konkurrenzen",
        "keine eindeutige turnierzuordnung",
        "keinem aktiven provider-sportkey eindeutig zugeordnet",
        "turnierzuordnung ueberschreitet das sichere requestlimit",
        "ereignis nicht eindeutig",
    )
    operational: list[str] = []
    for raw in errors:
        message = str(raw).strip()
        if not message:
            continue
        normalized = message.casefold()
        if normalized.rsplit(": ", 1)[-1] == "apibudgetexceeded":
            # Planned quota protection is missing price coverage, not a failed
            # sporting analysis or a reason to retry an otherwise healthy job.
            continue
        if any(marker in normalized for marker in unavailable_markers):
            continue
        operational.append(message)
    return list(dict.fromkeys(operational))


def _same_artifact_path(left: str | Path, right: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(os.fspath(left))) == os.path.normcase(
        os.path.abspath(os.fspath(right))
    )


def _riskobet_football_source(
    football_state: object,
    *,
    now: datetime,
    target_date: date,
) -> tuple:
    """Adapt the persisted pre-gate pool with stable input revision clocks."""

    if not isinstance(football_state, dict):
        return ()
    pools_by_fixture: dict[int, list[ChallengeCandidate]] = {}
    seen: set[str] = set()
    for payload in football_state.get("riskobet_source_candidates") or []:
        candidate = _challenge_candidate_from_payload(
            payload,
            keep_context=True,
            require_base_eligible=False,
        )
        if candidate is None or candidate.candidate_id in seen:
            continue
        kickoff = _parse_iso(candidate.kickoff)
        if (
            kickoff is None
            or kickoff <= now
            or kickoff.astimezone(ZURICH_TZ).date() != target_date
        ):
            continue
        pools_by_fixture.setdefault(candidate.fixture_id, []).append(candidate)
        seen.add(candidate.candidate_id)
    discovery_time = (
        _parse_iso(football_state.get("last_discovery_at"))
        or _parse_iso(football_state.get("last_success_at"))
    )
    context_checks = football_state.get("context_checks")
    context_checks = context_checks if isinstance(context_checks, dict) else {}
    results = []
    for fixture_id in sorted(pools_by_fixture):
        fixture_pool = pools_by_fixture[fixture_id]
        kickoff = _parse_iso(fixture_pool[0].kickoff)
        observed_times = [
            value
            for value in (
                _parse_iso(
                    candidate.context.get("checked_at")
                    if isinstance(candidate.context, dict)
                    else None
                )
                for candidate in fixture_pool
            )
            if value is not None
            and value <= now
            and (kickoff is None or value <= kickoff)
        ]
        persisted_check = _parse_iso(context_checks.get(str(fixture_id)))
        if (
            persisted_check is not None
            and persisted_check <= now
            and (kickoff is None or persisted_check <= kickoff)
        ):
            observed_times.append(persisted_check)
        if (
            discovery_time is not None
            and discovery_time <= now
            and (kickoff is None or discovery_time <= kickoff)
        ):
            observed_times.append(discovery_time)
        # Never substitute the recurring timer's current wall clock for a
        # missing input clock.  An unproven revision is omitted rather than
        # silently changing its immutable snapshot ID every wake-up.
        if not observed_times:
            continue
        source_time = max(observed_times)
        results.extend(
            adapt_football_candidates(
                fixture_pool,
                modeled_at=source_time,
                input_cutoff_at=source_time,
                recent_results_by_fixture=football_state.get('football_recent_results'),
            )
        )
    return tuple(results)


def _causal_completed_history(
    rows: Iterable[Mapping[str, object]],
    *,
    as_of: datetime,
) -> tuple[dict[str, object], ...]:
    """Preserve known revisions, including retractions, for the model to resolve.

    Completion validation belongs after latest-revision resolution. Dropping a
    cancellation here would resurrect an older completed result downstream.
    """
    timestamp_fields = (
        "result_observed_at",
        "result_recorded_at",
        "settled_at",
        "completed_at",
        "ended_at",
        "finished_at",
        "final_at",
    )
    accepted: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        observed = next(
            (
                parsed
                for parsed in (
                    _parse_iso(row.get(field))
                    for field in timestamp_fields
                )
                if parsed is not None
            ),
            None,
        )
        if observed is None or observed > as_of:
            continue
        accepted.append(dict(row))
    return tuple(accepted)


def _scanner_completed_history_loader(
    scanner: object,
    sport: str,
    *,
    target_date: date,
    basketball_league: str = "All",
) -> Optional[Callable[..., Iterable[Mapping[str, object]]]]:
    """Expose a real scanner history method when that scanner provides one.

    Today's Basketball/NHL/Cricket scanners expose upcoming/live data only.
    This narrow detection contract lets an installed scanner with a completed
    history interface supply real rows without inventing a database or making
    a second, undocumented provider call from the automation layer.
    """

    start_date = target_date - timedelta(days=365)
    method_specs: dict[str, tuple[str, tuple[object, ...]]] = {
        "basketball": (
            "get_completed_games",
            (basketball_league, start_date, target_date),
        ),
        "ice_hockey": (
            "get_completed_nhl_games",
            (start_date, target_date),
        ),
        "cricket": (
            "get_completed_matches",
            (start_date, target_date),
        ),
    }
    method_name, arguments = method_specs[sport]
    method = getattr(scanner, method_name, None)
    if not callable(method):
        return None

    def load_history(**kwargs: object) -> Iterable[Mapping[str, object]]:
        from inspect import Parameter, signature
        parameters = signature(method).parameters
        accepts_kwargs = any(p.kind == Parameter.VAR_KEYWORD for p in parameters.values())
        supported = {
            name: value for name, value in kwargs.items()
            if name in {"as_of", "events"} and (accepts_kwargs or name in parameters)
        }
        rows = tuple(method(*arguments, **supported))
        load_history.coverage = getattr(scanner, "history_coverage", {})
        return rows

    return load_history


def _riskobet_research_batch(
    sport: str,
    events: Iterable[Mapping[str, object]],
    adapter: Callable[..., object],
    *,
    now: datetime,
    source_errors: Iterable[object] = (),
    history_loader: Optional[
        Callable[..., Iterable[Mapping[str, object]]]
    ] = None,
    clock: Optional[Callable[[], datetime]] = None,
    event_day_filter=None,
    current_nhl=False,
) -> RiskSourceBatch:
    """Adapt scheduled research events independently and without invented p."""

    # Provider requests have already happened. Preserve their real receipt
    # clocks; never backdate a fresh schedule to the earlier daily-run start.
    source_time = _utc(clock() if clock is not None else now)
    prepared_events: list[dict[str, object]] = []
    errors = [str(error).strip() for error in source_errors if str(error).strip()]
    for event in events:
        if not isinstance(event, Mapping):
            errors.append("Ungültige Eventdaten")
            continue
        prepared = dict(event)
        start = _parse_iso(
            prepared.get("starts_at")
            or prepared.get("start_time")
            or prepared.get("scheduled_at")
        )
        if start is None or start <= source_time:
            continue
        if event_day_filter is not None and not event_day_filter(prepared, start, source_time):
            continue
        if (
            prepared.get("source_observed_at") in (None, "")
            and prepared.get("fetched_at") in (None, "")
        ):
            prepared["source_observed_at"] = source_time.isoformat()
        prepared_events.append(prepared)
    history: tuple[dict[str, object], ...] = ()
    if history_loader is not None and prepared_events:
        loaded_history = history_loader(
            sport=sport,
            events=tuple(prepared_events),
            as_of=source_time,
        )
        if loaded_history is None:
            raise TypeError("history loader returned no sequence")
        if not current_nhl:
            history = _causal_completed_history(loaded_history, as_of=source_time)
        coverage = getattr(history_loader, "coverage", {})
        if isinstance(coverage, Mapping) and coverage.get("status") not in (None, "complete"):
            errors.append("Ergebnishistorie noch unvollständig; Aktualisierung folgt")
        if isinstance(coverage, Mapping) and coverage.get("pending_observations"):
            errors.append("Neu erfasste Ergebnisse stehen ab dem nächsten Lauf zur Verfügung")
    results = []
    model_time = _utc(clock() if clock is not None else source_time)
    if model_time < source_time:
        raise ValueError("research clock moved backwards")
    if current_nhl and history_loader is not None and prepared_events:
        history = _causal_completed_history(loaded_history, as_of=model_time)
    for prepared in prepared_events:
        # A long history request must not produce a new pre-match prediction
        # for a game that has started in the meantime.
        start = _parse_iso(prepared.get("starts_at") or prepared.get("start_time")
                           or prepared.get("scheduled_at"))
        if start is None or start <= model_time:
            continue
        try:
            results.append(adapter(prepared, history, modeled_at=model_time))
        except Exception as exc:
            event_id = (
                prepared.get("provider_event_id")
                or prepared.get("event_id")
                or prepared.get("game_id")
                or prepared.get("match_id")
                or "unbekannt"
            )
            errors.append(f"Event {event_id}: {type(exc).__name__}")
    if errors and not results:
        raise RuntimeError("; ".join(dict.fromkeys(errors))[:450])
    snapshots = tuple(result.snapshot for result in results)
    candidates = tuple(
        candidate
        for result in results
        for candidate in result.candidates
    )
    return RiskSourceBatch(
        sport=sport,
        snapshots=snapshots,
        candidates=candidates,
        errors=tuple(dict.fromkeys(errors))[:10],
    )


def _default_basketball_risk_source(
    target_date: date,
    now: datetime,
    history_loader: Optional[
        Callable[..., Iterable[Mapping[str, object]]]
    ] = None,
    *,
    clock: Optional[Callable[[], datetime]] = None,
    next_day: bool = False,
    schedule_denials: Optional[dict[str, str]] = None,
    nba=None,
) -> RiskSourceBatch:
    """Share a scheduled NBA intake without moving its real receipt clock."""
    from scanners.basketball_scanner import BasketballScanner

    scanner = BasketballScanner()
    end = target_date + timedelta(days=1) if next_day else target_date
    blocked = (schedule_denials or {}).get("nba_schedule")
    events = scanner.get_upcoming_games("Euroleague" if blocked or nba is not None else "All", target_date, end)
    if nba is not None:
        events = [*events, *nba.upcoming(end)]
        for day, error in nba.schedule_errors(end):
            scanner.errors["nba_slate_"+day] = f"NBA-Slate {day}: {error}"
    if blocked:
        scanner.errors["nba_schedule"] = blocked
    # Only a definite refusal of the scoreboard, not a temporary transport
    # failure or a partial day response, may stop subsequent ESPN reads.
    denial = scanner.errors.get("nba_schedule")
    euro_only = denial in ("HTTP 401", "HTTP 403", "HTTP 429") and not any(
        event.get("source") == "ESPN" for event in events
    )
    if euro_only and schedule_denials is not None:
        schedule_denials["nba_schedule"] = denial
    resolved_history_loader = history_loader or _scanner_completed_history_loader(
        scanner,
        "basketball",
        target_date=target_date,
        basketball_league="Euroleague" if euro_only or nba is not None else "All",
    )
    if nba is not None:
        euro_history = resolved_history_loader

        def combined(**kwargs):
            history = ()
            if euro_history and any(e.get("source") == "EuroLeague" for e in kwargs["events"]):
                history = tuple(euro_history(**kwargs))
                combined.coverage = getattr(euro_history, "coverage", {})
            return history + nba.history(kwargs["as_of"])

        resolved_history_loader = combined
    return _riskobet_research_batch(
        "basketball",
        events,
        adapt_basketball_research,
        now=now,
        source_errors=scanner.errors.values(),
        history_loader=resolved_history_loader,
        clock=clock,
        event_day_filter=_next_day_team_event_filter(target_date, "basketball") if next_day else None,
    )


def _default_ice_hockey_risk_source(
    target_date: date,
    now: datetime,
    history_loader: Optional[
        Callable[..., Iterable[Mapping[str, object]]]
    ] = None,
    *, clock: Optional[Callable[[], datetime]] = None, context_collector=None,
    include_overnight_nhl: bool = False,
) -> RiskSourceBatch:
    from scanners.hockey_scanner import HockeyScanner, completed_hockey_loader

    scanner = HockeyScanner()
    event_day_filter = None
    schedule_kwargs = {}
    if include_overnight_nhl:
        from team_sport_forecasts import automatic_team_sport_day, _clock
        decision = _clock(clock() if clock is not None else now)
        if target_date == decision.astimezone(ZURICH_TZ).date():
            schedule_kwargs['nhl_end'] = (decision + timedelta(hours=24)).astimezone(ZURICH_TZ).date()

        def event_day_filter(event, start, source_time):
            provider = event.get('provider') or event.get('source')
            native = (provider == 'NHL' and event.get('source') in (None, 'NHL')
                      and event.get('sport') in (None, 'ice_hockey')
                      and event.get('source_contract') is None)
            return automatic_team_sport_day(starts_at=start, now=source_time, target_date=target_date,
                sport='ice_hockey', provider='NHL' if native else None)

    events = scanner.get_upcoming_games(target_date, target_date, **schedule_kwargs)
    current_nhl = include_overnight_nhl and clock is not None and history_loader is None
    resolved_history_loader = history_loader or completed_hockey_loader(
        scanner, target_date, collector=context_collector, current_nhl=current_nhl)
    adapter = adapt_ice_hockey_research
    if current_nhl and callable(getattr(context_collector, "observe_model", None)):
        from functools import partial
        adapter = partial(adapter, original_capture=context_collector.observe_model)
    return _riskobet_research_batch(
        "ice_hockey",
        events,
        adapter,
        now=now,
        source_errors=scanner.errors.values(),
        history_loader=resolved_history_loader,
        clock=clock,
        event_day_filter=event_day_filter,
        current_nhl=current_nhl,
    )


def _default_cricket_risk_source(
    target_date: date,
    now: datetime,
    history_loader: Optional[
        Callable[..., Iterable[Mapping[str, object]]]
    ] = None,
) -> RiskSourceBatch:
    from scanners.cricket_scanner import CricketScanner

    scanner = CricketScanner()
    events = scanner.get_upcoming_matches(target_date, target_date)
    if scanner.last_error == "Cricket API key missing":
        # An unconfigured optional source is explicit coverage, not a crashed
        # request. Keep it partial and empty; never synthesize cricket events.
        return RiskSourceBatch(sport="cricket", errors=("source is unconfigured",))
    resolved_history_loader = history_loader or _scanner_completed_history_loader(
        scanner,
        "cricket",
        target_date=target_date,
    )
    source_errors = (scanner.last_error,) if scanner.last_error else ()
    return _riskobet_research_batch(
        "cricket",
        events,
        adapt_cricket_research,
        now=now,
        source_errors=source_errors,
        history_loader=resolved_history_loader,
    )


def _next_day_team_event_filter(target_date: date, sport: str):
    """Keep events on the next Zurich day that today's research does not own."""
    next_target = target_date + timedelta(days=1)
    from team_sport_forecasts import automatic_team_sport_day

    def keep(event, start, source_time):
        if start.astimezone(ZURICH_TZ).date() != next_target:
            return False
        provider = event.get('provider') or event.get('source')
        native = (sport == 'ice_hockey' and provider == 'NHL' and event.get('source') in (None, 'NHL')
                  and event.get('sport') in (None, 'ice_hockey') and event.get('source_contract') is None)
        # A native NHL game within today's overnight horizon stays a match-day row of today's research.
        return not automatic_team_sport_day(starts_at=start, now=source_time, target_date=target_date,
                                            sport=sport, provider='NHL' if native else None)
    return keep


def _next_day_ice_hockey_source(
    target_date: date,
    now: datetime,
    history_loader: Optional[Callable[..., Iterable[Mapping[str, object]]]] = None,
    *, clock: Optional[Callable[[], datetime]] = None,
) -> RiskSourceBatch:
    """Tomorrow's ice hockey research (step 3a): one schedule window, no context capture."""
    from scanners.hockey_scanner import HockeyScanner, completed_hockey_loader

    scanner = HockeyScanner()
    # The NHL week from today also holds tonight's games under their North American date.
    events = scanner.get_upcoming_games(target_date, target_date + timedelta(days=1))
    # The preview often fetches the week's results before the main batch.
    # Use the same model-time cutoff, without collecting extra boxscores.
    current_nhl = clock is not None and history_loader is None
    return _riskobet_research_batch(
        "ice_hockey",
        events,
        adapt_ice_hockey_research,
        now=now,
        source_errors=scanner.errors.values(),
        history_loader=history_loader or completed_hockey_loader(scanner, target_date, current_nhl=current_nhl),
        clock=clock,
        event_day_filter=_next_day_team_event_filter(target_date, "ice_hockey"),
        current_nhl=current_nhl,
    )


def _riskobet_default_sources(
    football_state: object,
    *,
    now: datetime,
    target_date: date,
    research_due: bool,
    history_loaders: Optional[
        Mapping[str, Callable[..., Iterable[Mapping[str, object]]]]
    ] = None,
    clock: Optional[Callable[[], datetime]] = None,
    nhl_capture_path=None,
    nhl_capture_report=None,
    nba=None,
) -> tuple[dict[str, object], dict[str, bool]]:
    research_history_loaders = dict(history_loaders or {})
    nhl_collector = None
    if nhl_capture_path is not None and nhl_capture_report is not None:
        from context_sources.nhl_capture import daily_nhl_collector, empty_capture_report
        nhl_capture_report.clear()
        nhl_capture_report.update(empty_capture_report(
            "not_due" if not research_due else "custom_history_loader" if
            "ice_hockey" in research_history_loaders else "no_eligible_games"))
        if research_due and "ice_hockey" not in research_history_loaders:
            nhl_collector = daily_nhl_collector(path=nhl_capture_path,
                                               report=nhl_capture_report, clock=clock)
    next_day = target_date + timedelta(days=1)
    window_end = datetime.combine(
        next_day,
        datetime.min.time(),
        tzinfo=ZURICH_TZ,
    ).astimezone(timezone.utc)
    sources: dict[str, object] = {
        "football": lambda: _riskobet_football_source(
            football_state,
            now=now,
            target_date=target_date,
        ),
        "tennis": lambda: adapt_tennis_shadow(
            TENNIS_DB,
            as_of=now,
            window_end=window_end,
        ),
        "esports": lambda: adapt_esports_shadow(
            ESPORTS_DB,
            as_of=now,
            window_end=window_end,
        ),
    }
    due = {
        "football": True,
        "tennis": True,
        "esports": True,
        "basketball": research_due,
        "ice_hockey": research_due,
        "cricket": research_due,
    }
    if research_due:
        basketball_denials: dict[str, str] = {}
        sources.update(
            {
                "basketball": lambda: _default_basketball_risk_source(
                    target_date,
                    now,
                    research_history_loaders.get("basketball"),
                    clock=clock, schedule_denials=basketball_denials, nba=nba,
                ),
                "ice_hockey": lambda: _default_ice_hockey_risk_source(
                    target_date,
                    now,
                    research_history_loaders.get("ice_hockey"),
                    clock=clock,
                    context_collector=nhl_collector,
                    include_overnight_nhl=True,
                ),
                "cricket": lambda: _default_cricket_risk_source(
                    target_date,
                    now,
                    research_history_loaders.get("cricket"),
                ),
                # Owner step 3a (11.11.2026): tomorrow's Wettfinder model rows. The run
                # takes these out before RisikoBet, whose catalog stays on today.
                "next_day": {
                    "basketball": lambda: _default_basketball_risk_source(
                        target_date, now, research_history_loaders.get("basketball"),
                        clock=clock, next_day=True, schedule_denials=basketball_denials, nba=nba,
                    ),
                    "ice_hockey": lambda: _next_day_ice_hockey_source(
                        target_date, now, research_history_loaders.get("ice_hockey"), clock=clock,
                    ),
                },
            }
        )
    return sources, due


def _riskobet_summary(run: object) -> dict[str, Any]:
    def operational_count(errors, status):
        count = sum(
            str(error).partition(":")[2].strip().startswith(("source_failed:", "source_unavailable"))
            for error in errors
        )
        return max(count, int(str(status).casefold() == "failed"))

    if isinstance(run, RiskRunSnapshot):
        return {
            "status": run.status.value.lower(),
            "run_id": run.run_id,
            "candidate_count": len(run.candidates),
            "snapshot_count": len(run.snapshots),
            "error_count": len(run.errors),
            "operational_error_count": operational_count(run.errors, run.status.value),
        }
    if isinstance(run, Mapping):
        candidates = run.get("candidates")
        snapshots = run.get("snapshots")
        errors = run.get("errors")
        return {
            "status": str(run.get("status") or "completed").lower(),
            "run_id": run.get("run_id"),
            "candidate_count": len(candidates) if isinstance(candidates, list) else 0,
            "snapshot_count": len(snapshots) if isinstance(snapshots, list) else 0,
            "error_count": len(errors) if isinstance(errors, list) else 0,
            "operational_error_count": operational_count(errors if isinstance(errors, list) else (), run.get("status")),
        }
    raise TypeError("RiskBet runner returned no run snapshot")


def _riskobet_latest_is_current(
    latest_path: str | Path,
    *,
    target_date: date,
) -> bool:
    try:
        payload = json.loads(Path(latest_path).read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return False
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        return False
    try:
        run = run_from_dict(payload)
    except (KeyError, TypeError, ValueError):
        return False
    return bool(
        run.completed_at.astimezone(ZURICH_TZ).date() == target_date
        and run.status.value in {"COMPLETE", "PARTIAL"}
    )


def riskobet_research_refresh_due(
    previous_wettfinder: object,
    *,
    latest_path: str | Path,
    target_date: date,
    now: Optional[datetime] = None,
) -> bool:
    """Retry daily research after missing/corrupt state or a source failure."""

    if not _riskobet_latest_is_current(latest_path, target_date=target_date):
        return True
    if not isinstance(previous_wettfinder, dict):
        return True
    riskobet = previous_wettfinder.get("riskobet")
    attempts = (
        riskobet.get("research_source_attempts")
        if isinstance(riskobet, dict)
        else None
    )
    if not isinstance(attempts, dict):
        return True
    for sport in ("basketball", "ice_hockey", "cricket"):
        attempt = attempts.get(sport)
        if (
            not isinstance(attempt, dict)
            or attempt.get("date") != target_date.isoformat()
            or attempt.get("status") != "completed"
        ):
            return True
        checked = _parse_iso(attempt.get("checked_at"))
        if now is not None and (checked is None or not timedelta(0) <= _utc(now) - checked < timedelta(hours=6)):
            return True
    return False


def _research_attempt_summary(
    run: object,
    *,
    previous: object,
    source_due: Mapping[str, bool],
    target_date: date,
    checked_at: Optional[datetime] = None,
) -> dict[str, dict[str, str]]:
    previous_attempts: dict[str, object] = {}
    if isinstance(previous, dict):
        previous_riskobet = previous.get("riskobet")
        if isinstance(previous_riskobet, dict) and isinstance(
            previous_riskobet.get("research_source_attempts"),
            dict,
        ):
            previous_attempts = previous_riskobet["research_source_attempts"]
    run_errors = (
        tuple(run.errors)
        if isinstance(run, RiskRunSnapshot)
        else tuple(run.get("errors") or ())
        if isinstance(run, Mapping)
        else ()
    )
    failed_sports = {
        sport
        for sport in ("basketball", "ice_hockey", "cricket")
        if any(str(error).startswith(f"{sport}:") for error in run_errors)
    }
    run_status = (
        run.status.value
        if isinstance(run, RiskRunSnapshot)
        else str(run.get("status") or "").upper()
        if isinstance(run, Mapping)
        else "FAILED"
    )
    summary: dict[str, dict[str, str]] = {}
    for sport in ("basketball", "ice_hockey", "cricket"):
        if source_due.get(sport) is True:
            summary[sport] = {
                "date": target_date.isoformat(),
                "checked_at": _utc(checked_at).isoformat() if checked_at is not None else "",
                "status": (
                    "failed"
                    if sport in failed_sports or run_status == "FAILED"
                    else "completed"
                ),
            }
            continue
        previous_attempt = previous_attempts.get(sport)
        if isinstance(previous_attempt, dict):
            summary[sport] = {
                "date": str(previous_attempt.get("date") or ""),
                "checked_at": str(previous_attempt.get("checked_at") or ""),
                "status": str(previous_attempt.get("status") or "missing"),
            }
        else:
            summary[sport] = {
                "date": target_date.isoformat(),
                "status": "missing",
            }
    return summary


def _record_wettfinder_evidence(document, path, *, model_version, team_price_cache, nhl_entry_at):
    """Archive exact NHL retrievals from the existing nightly cache, not the UI.

    Team prices are retrieved after the normal document clock. Model/source
    clocks remain frozen; only a priced NHL evidence run gets the later real
    decision clock. Quote-only jobs never call this entry path.
    """
    from forecast_evidence import record_forecast_run
    from market_consensus import WETTFINDER_FETCH_MAX_AGE
    from sports_prematch import MODEL_VERSION as NHL_MODEL_VERSION
    from team_sport_forecasts import POLICY, SOURCE
    from team_sport_prices import _read as read_team_price_cache, load_cached_quote

    groups = {}
    original = document['model_candidates']
    for index, row in enumerate(original):
        if (row.get('source'), row.get('fixture_source'), row.get('market_key'),
                row.get('model_version'), row.get('policy_version')) != (SOURCE, 'NHL', 'H2H', NHL_MODEL_VERSION, POLICY):
            continue
        identity = row.get('event_identity')
        if isinstance(identity, str) and identity:
            groups.setdefault(identity, []).append((index, row))
    cache = read_team_price_cache(team_price_cache) if groups else {}
    priced = {}
    if cache:
        same = ('provider_event_id', 'scheduled_start', 'competitor_a', 'competitor_b',
                'competitor_a_id', 'competitor_b_id', 'modeled_at', 'input_cutoff_at')
        for group in groups.values():
            if len(group) != 2:
                continue
            (i, a), (j, b) = group
            if (any(a.get(key) != b.get(key) for key in same)
                    or {a.get('selected_competitor'), b.get('selected_competitor')} != {a.get('competitor_a'), a.get('competitor_b')}):
                continue
            first = load_cached_quote(a, now=nhl_entry_at, document=cache)
            second = load_cached_quote(b, now=nhl_entry_at, document=cache)
            if (first is None or second is None or not first.native_market_partitions
                    or first.native_market_partitions != second.native_market_partitions
                    or first.provider_event_id != second.provider_event_id
                    or first.fetched_at != second.fetched_at):
                continue
            fetched = _parse_iso(first.fetched_at)
            if fetched is None or not timedelta(0) <= nhl_entry_at - fetched <= WETTFINDER_FETCH_MAX_AGE:
                continue
            priced[i] = {**a, 'reference_quote': first}
            priced[j] = {**b, 'reference_quote': second}
    if not priced:
        return record_forecast_run(document, path, model_version=model_version)

    others = [row for index, row in enumerate(original) if index not in priced]
    priced_document = {**document, 'decision_at': nhl_entry_at.isoformat(), 'model_candidates': list(priced.values())}
    ordinary = (record_forecast_run({**document, 'model_candidates': others}, path, model_version=model_version)
                if others else None)
    try:
        nhl = record_forecast_run(priced_document, path, model_version=model_version)
    except Exception as exc:
        # Keep unrelated evidence and settlement intact. Do not retry with the
        # earlier clock: failure does not prove this recorder wrote nothing.
        return {**(ordinary if ordinary is not None else {
            'run_id': None, 'recorded': 0, 'forecast_ids': [], 'rejected': [],
            'quotes_rejected': [], 'closing_quotes_recorded': 0,
        }), 'nhl_entry': {'status': 'failed', 'failure_type': type(exc).__name__}}
    nhl_status = {
        'status': 'partial' if nhl['rejected'] or nhl['quotes_rejected'] else 'recorded',
        'run_id': nhl['run_id'], 'recorded': nhl['recorded'],
    }
    if ordinary is None:
        return {**nhl, 'nhl_entry': nhl_status}
    return {**ordinary, 'recorded': ordinary['recorded'] + nhl['recorded'],
            'forecast_ids': ordinary['forecast_ids'] + nhl['forecast_ids'],
            'rejected': ordinary['rejected'] + nhl['rejected'],
            'quotes_rejected': ordinary['quotes_rejected'] + nhl['quotes_rejected'],
            'closing_quotes_recorded': ordinary['closing_quotes_recorded'] + nhl['closing_quotes_recorded'],
            'nhl_entry': nhl_status}


def run_wettfinder(
    *,
    now: Optional[datetime] = None,
    state_path: str | Path = STATE_PATH,
    config: Optional[AppConfig] = None,
    football_scanner: Optional[Callable[[date], dict[str, Any]]] = None,
    football_context_refresher: Optional[
        Callable[
            [list[ChallengeCandidate], date, datetime],
            dict[str, Any],
        ]
    ] = None,
    football_quote_loader: Optional[
        Callable[
            [list[dict[str, Any]]],
            tuple[dict[str, MarketConsensus], list[str]],
        ]
    ] = None,
    tennis_quote_loader: Optional[
        Callable[
            [list[dict[str, Any]]],
            tuple[dict[str, MarketConsensus], list[str]],
        ]
    ] = None,
    tennis_loader: Callable[..., list[ModelSignal]] = tennis_model_signals,
    tennis_model_refresher: Optional[Callable[..., dict]] = None,
    esports_loader: Callable[..., list[ModelSignal]] = esports_signals,
    riskobet_enabled: Optional[bool] = None,
    riskobet_runner: Optional[Callable[..., object]] = None,
    riskobet_settlement_runner: Optional[Callable[..., object]] = None,
    riskobet_result_loaders: Optional[Mapping[str, Callable[..., object]]] = None,
    riskobet_sources: Optional[Mapping[str, object]] = None,
    riskobet_history_loaders: Optional[
        Mapping[
            str,
            Callable[..., Iterable[Mapping[str, object]]],
        ]
    ] = None,
    riskobet_db_path: Optional[str | Path] = None,
    riskobet_latest_path: Optional[str | Path] = None,
    force_football: bool = False,
    football_next_day: Optional[bool] = None,
    team_esports_next_day: Optional[bool] = None,
    next_day_team_sources: Optional[Mapping[str, object]] = None,
    evidence_db_path: Optional[str | Path] = None,
    evidence_settlement_runner: Optional[Callable[..., dict]] = None,
    esports_settlement_runner: Optional[Callable[..., dict]] = None,
    clock: Optional[Callable[[], datetime]] = None,
) -> dict[str, Any]:
    """Run daily discovery if due, then refresh only near candidate fixtures."""
    runtime_clock = clock or (lambda: datetime.now(timezone.utc))
    fixed_now = now is not None
    current = _utc(now if fixed_now else runtime_clock())
    target = target_search_date(current)
    if riskobet_enabled is not None and not isinstance(riskobet_enabled, bool):
        raise ValueError("riskobet_enabled must be a boolean or None")
    if riskobet_sources is not None and not isinstance(riskobet_sources, Mapping):
        raise ValueError("riskobet_sources must be a mapping or None")
    if riskobet_history_loaders is not None and not isinstance(
        riskobet_history_loaders,
        Mapping,
    ):
        raise ValueError("riskobet_history_loaders must be a mapping or None")
    if riskobet_result_loaders is not None and not isinstance(
        riskobet_result_loaders,
        Mapping,
    ):
        raise ValueError("riskobet_result_loaders must be a mapping or None")
    unknown_riskobet_sources = set(riskobet_sources or {}) - {
        "football",
        "tennis",
        "basketball",
        "ice_hockey",
        "cricket",
        "esports",
    }
    if unknown_riskobet_sources:
        raise ValueError(
            f"unsupported RisikoBet source: {sorted(unknown_riskobet_sources)[0]}"
        )
    unknown_history_loaders = set(riskobet_history_loaders or {}) - {
        "basketball",
        "ice_hockey",
        "cricket",
    }
    if unknown_history_loaders:
        raise ValueError(
            "unsupported RisikoBet history source: "
            f"{sorted(unknown_history_loaders)[0]}"
        )
    if any(
        not callable(loader)
        for loader in (riskobet_history_loaders or {}).values()
    ):
        raise TypeError("RisikoBet history loaders must be callable")
    unknown_result_loaders = set(riskobet_result_loaders or {}) - {
        "football",
        "tennis",
        "basketball",
        "ice_hockey",
        "cricket",
        "esports",
    }
    if unknown_result_loaders:
        raise ValueError(
            "unsupported RisikoBet result source: "
            f"{sorted(unknown_result_loaders)[0]}"
        )
    if any(not callable(loader) for loader in (riskobet_result_loaders or {}).values()):
        raise TypeError("RisikoBet result loaders must be callable")
    if next_day_team_sources is not None and (
        not isinstance(next_day_team_sources, Mapping)
        or set(next_day_team_sources) - set(NEXT_DAY_TEAM_SPORTS)
    ):
        raise ValueError("next-day team sources must map basketball/ice_hockey")
    production_state = _same_artifact_path(state_path, STATE_PATH)
    # Owner "heute und morgen", step 3a (11.11.2026): ice hockey, basketball and
    # e-sport also list tomorrow's model selections (football: ``football_next_day``).
    list_other_next_day = (
        production_state if team_esports_next_day is None else team_esports_next_day
    )

    def stage(name, callback, *args, **kwargs):
        if production_state:
            return _logged_stage(name, callback, *args, **kwargs)
        return callback(*args, **kwargs)

    original_collection_attempted = False
    original_collection_admission = None
    original_collection_budget = None

    def original_capture_options(app_config):
        # One permit per invocation; never start collection for injected/test
        # scanners or a tab load. Admission survives concurrent workers/crashes.
        nonlocal original_collection_attempted, original_collection_admission, original_collection_budget
        if not production_state or not app_config.api_football_key:
            return {}
        if not original_collection_attempted:
            original_collection_attempted = True
            from football_context_collection import reserve_metered_capture
            from runtime_paths import CONTEXT_MODEL_DB_PATH
            from context_models.football_original_publication import FootballOriginalBudget
            original_collection_admission = reserve_metered_capture(
                Path(state_path).with_name('football-original-committed-admission-v2.json'),
                model_path=CONTEXT_MODEL_DB_PATH,
                legacy_path=Path(state_path).with_name('football-original-admission.json'), now=current)
            limits = original_collection_admission['limits']
            if limits is not None:
                original_collection_budget = FootballOriginalBudget(
                    max_worker_payload_bytes=limits['max_worker_payload_bytes'],
                    max_source_payload_bytes=limits['max_source_payload_bytes'],
                    context_inventory_contract='football-native-context-inventory-v2')
        if original_collection_budget is None:
            return {}
        return {'original_capture_limits': original_collection_admission['limits'],
                'original_capture_budget': original_collection_budget}

    explicit_riskobet = (
        riskobet_enabled is True
        or riskobet_runner is not None
        or riskobet_settlement_runner is not None
        or riskobet_result_loaders is not None
        or riskobet_sources is not None
        or riskobet_history_loaders is not None
        or riskobet_db_path is not None
        or riskobet_latest_path is not None
    )
    enable_riskobet = (
        riskobet_enabled
        if riskobet_enabled is not None
        else production_state or explicit_riskobet
    )
    resolved_riskobet_db = Path(
        riskobet_db_path
        or (
            RISKOBET_DB_PATH
            if production_state
            else Path(state_path).with_name("riskobet.db")
        )
    )
    resolved_riskobet_latest = Path(
        riskobet_latest_path
        or (
            RISKOBET_LATEST_PATH
            if production_state
            else Path(state_path).with_name("riskobet_latest.json")
        )
    )
    previous = load_state(state_path)
    prior_price_checks = previous.get("price_check_attempts", {})
    prior_price_checks = prior_price_checks if isinstance(prior_price_checks, dict) else {}
    previous_football = previous.get("football")
    compound_capture_enabled = production_state and not force_football and football_scanner is None
    compound_path = None
    if compound_capture_enabled:
        from football_compound_publication import FILENAME
        compound_path = Path(state_path).with_name(FILENAME)
    # A manual start after the first deployment must not reuse a football pool
    # from before the separate compound catalogue existed. Existing timers and
    # degraded-discovery retry rules are unchanged.
    initial_compound_publication = (
        compound_path is not None and _parse_iso(previous.get('generated_at')) is not None
        and not compound_path.is_file()
    )
    due = football_due(previous_football, now=current, search_date=target,
                       initial_compound_publication=initial_compound_publication)
    if previous and (
        previous.get("version") != AUTOMATION_VERSION
        or previous.get("betting_policy_version") != BETTING_POLICY_VERSION
        or previous.get("selection_policy_version") != SELECTION_POLICY_VERSION
    ):
        due = FootballDueDecision(True, "recommendation_policy_changed")
    research_discovery_due = force_football or due.due
    if (
        enable_riskobet
        and production_state
        and riskobet_sources is None
        and riskobet_research_refresh_due(
            previous,
            latest_path=resolved_riskobet_latest,
            target_date=target,
            now=current,
        )
    ):
        research_discovery_due = True
    football_state = (
        dict(previous_football) if isinstance(previous_football, dict) else {}
    )
    form_comparison_pairs = []
    compound_packets, compound_quotes = [], CompoundQuotes() if compound_capture_enabled else {}
    compound_options = {}
    if compound_capture_enabled:
        from corner_tempo_review import Capture as CornerCapture
        compound_options = {
            'supplemental_capture': compound_packets.append,
            'corner_joint_capture': CornerCapture(Path(state_path).parent, compound_quotes.corner_models.append),
        }
    if compound_options and previous.get('generated_at'):
        from football_compound_publication import load_football_compounds
        compound_packets.extend(load_football_compounds(
            compound_path, previous['generated_at'], now=current
        ).values())
    form_comparison_options = (
        {"form_comparison_capture": form_comparison_pairs.append}
        if production_state and not force_football and football_scanner is None else {}
    )
    away_study = None
    one_x_study = None
    dc_study = None
    if form_comparison_options and due.due:
        try:
            from dc_btts_review import Collector as DCCollector
            dc_study = DCCollector(compound_packets)
        except Exception as exc:
            logging.getLogger(__name__).warning("DC BTTS study unavailable: %s", type(exc).__name__)
        try:
            from football_1x_review import Trace
            one_x_study = Trace()
            form_comparison_options["one_x_capture"] = one_x_study.capture
        except Exception as exc:
            logging.getLogger(__name__).warning("1X study unavailable: %s", type(exc).__name__)
        try:
            from football_away_shadow import Collector
            away_study = Collector(form_comparison_pairs)
            form_comparison_options["form_comparison_capture"] = away_study
        except Exception as exc:
            logging.getLogger(__name__).warning("Away study unavailable: %s", type(exc).__name__)

    if force_football or due.due:
        try:
            app_config = config or load_app_config()
            scanner = football_scanner or (
                lambda scan_date: _default_football_scan(scan_date, app_config,
                    **original_capture_options(app_config), **form_comparison_options,
                    **(compound_options | {"supplemental_capture": dc_study} if dc_study else compound_options))
            )
            snapshot = stage('football_discovery', scanner, target)
            if not isinstance(snapshot, dict):
                raise RuntimeError("football scanner returned no document")
            football_state = _football_state_from_snapshot(
                snapshot,
                attempted_at=current,
                search_date=target,
            )
        except Exception as exc:
            football_state = _failed_football_state(
                previous_football,
                attempted_at=current,
                search_date=target,
                error=f"{type(exc).__name__}: {exc}",
            )

    if not fixed_now:
        current = _utc(runtime_clock())

    context_fixture_ids: list[int] = []
    context_status = "not_due"
    context_batches_used = 0
    for _batch_index in range(FOOTBALL_CONTEXT_MAX_BATCHES_PER_RUN):
        batch_fixture_ids = football_context_due_fixture_ids(
            football_state,
            now=current,
        )
        if not batch_fixture_ids:
            break
        context_batches_used += 1
        context_fixture_ids.extend(batch_fixture_ids)
        context_candidates = _discovered_candidates_for_fixtures(
            football_state,
            batch_fixture_ids,
        )
        if not context_candidates:
            context_status = "invalid_daily_pool"
            football_state = dict(football_state)
            football_state["status"] = "degraded"
            discovery_error_count = int(
                football_state.get("discovery_operational_error_count") or 0
            )
            context_error_count = int(
                football_state.get("context_operational_error_count") or 0
            ) + 1
            football_state["discovery_operational_error_count"] = (
                discovery_error_count
            )
            football_state["context_operational_error_count"] = (
                context_error_count
            )
            football_state["operational_error_count"] = (
                discovery_error_count + context_error_count
            )
            football_state["errors"] = list(
                dict.fromkeys(
                    list(football_state.get("errors") or [])
                    + ["Persistierter Fußball-Tagespool ist ungültig"]
                )
            )[-20:]
            break
        else:
            try:
                app_config = config or load_app_config()
                refresher = football_context_refresher or (
                    lambda pool, scan_date, checked_at: (
                        _default_football_context_refresh(
                            pool,
                            scan_date,
                            checked_at,
                            app_config,
                            recompute_models=football_models_due(
                                football_state, batch_fixture_ids, now=checked_at,
                            ),
                            **(original_capture_options(app_config)
                               if production_state and football_models_due(
                                   football_state, batch_fixture_ids, now=checked_at) else {}),
                        )
                    )
                )
                refresh_result = stage('football_context', refresher,
                    context_candidates,
                    target,
                    current,
                )
                if not isinstance(refresh_result, dict):
                    raise RuntimeError("football context refresher returned no document")
                if not fixed_now:
                    current = _utc(runtime_clock())
                football_state = _merge_context_refresh(
                    football_state,
                    refresh_result,
                    fixture_ids=batch_fixture_ids,
                    checked_at=current,
                )
                context_status = "refreshed"
            except Exception as exc:
                context_status = "degraded"
                football_state = dict(football_state)
                football_state["status"] = "degraded"
                discovery_error_count = int(
                    football_state.get("discovery_operational_error_count") or 0
                )
                context_error_count = int(
                    football_state.get("context_operational_error_count") or 0
                ) + 1
                football_state["discovery_operational_error_count"] = (
                    discovery_error_count
                )
                football_state["context_operational_error_count"] = (
                    context_error_count
                )
                football_state["operational_error_count"] = (
                    discovery_error_count + context_error_count
                )
                football_state["errors"] = list(
                    dict.fromkeys(
                        list(football_state.get("errors") or [])
                        + [f"Context {type(exc).__name__}: {exc}"[:500]]
                    )
                )[-20:]
                break

    if not fixed_now:
        current = _utc(runtime_clock())

    active_football_rows: list[dict[str, Any]] = _active_football_candidates(
        football_state,
        now=current,
        target_date=target,
    )
    active_football_basis_rows = _active_football_basis_candidates(
        football_state,
        now=current,
        target_date=target,
    )
    persisted_football_rows = _persisted_football_records(
        football_state,
        field_name="candidates",
        now=current,
        target_date=target,
        limit=None,
        basic_only=False,
    )
    persisted_football_basis_rows = _persisted_football_records(
        football_state,
        field_name="basis_candidates",
        now=current,
        target_date=target,
        limit=MAX_AUTOMATIC_BASIC_FORECASTS,
        basic_only=True,
    )
    context_statuses = _validated_football_context_statuses(football_state)
    # A partial league scan must not erase a candidate whose own model and
    # context record are complete.  Such rows remain model selections only;
    # the strict priced-signal reader still blocks a degraded football run.
    football_forecast_rows = (
        []
        if context_statuses is None
        else [
            row
            for row in persisted_football_rows
            if context_statuses.get(str(row.get("fixture_id"))) == "verified"
        ]
    )
    football_basis_forecast_rows = (
        []
        if context_statuses is None
        else [
            row
            for row in persisted_football_basis_rows
            if context_statuses.get(str(row.get("fixture_id"))) == "verified"
        ]
    )
    # Owner decision 02.11.2026, always since 10.11.2026 ("heute und morgen"): the
    # daily run also lists the next day's games. That day has its own state and the
    # remaining context batches; it never changes today's football status, tips, 15K
    # list or evidence. Audit H5 (16.11.2026): it is searched only after today's
    # document is public (``publish_today`` below), so a slow or killed search for
    # tomorrow no longer costs today.
    next_target = target + timedelta(days=1)
    next_day_state: dict[str, Any] = {}
    next_day_rows: list[dict[str, Any]] = []
    today_games = len({
        row.get("fixture_id")
        for row in (*football_forecast_rows, *football_basis_forecast_rows)
    })
    next_day_summary: dict[str, Any] = {"status": "not_needed", "today_games": today_games}
    football_next_day_due = bool(
        (production_state if football_next_day is None else football_next_day)
        and football_state.get("status") == "completed"
        and context_statuses is not None
    )
    source_rows: list[dict[str, Any]] = [
        *football_forecast_rows,
        *football_basis_forecast_rows,
    ]
    source_status: dict[str, dict[str, Any]] = {
        "football": {
            "status": football_state.get("status", "idle"),
            "due_reason": "forced" if force_football else due.reason,
            "discovery_scope": len(ALTERNATIVE_MARKET_LEAGUES),
            "context_status": context_status,
            "context_fixture_count": len(context_fixture_ids),
            "candidate_count": (
                len(football_forecast_rows)
                + len(football_basis_forecast_rows)
            ),
            "basis_candidate_count": len(football_basis_forecast_rows),
            "stale_context_candidate_count": sum(
                row.get("context_stale") is True
                for row in (
                    *football_forecast_rows,
                    *football_basis_forecast_rows,
                )
            ),
            "search_date": target.isoformat(),
            "operational_error_count": int(
                football_state.get("operational_error_count") or 0
            ),
        }
    }

    tennis_refresh = None
    if production_state or tennis_model_refresher is not None:
        try:
            from scripts.tennis_daily import refresh_pending_predictions
            refresher = tennis_model_refresher or refresh_pending_predictions
            tennis_refresh = stage('tennis_refresh', refresher,
                db_path=TENNIS_DB, as_of=current if fixed_now else None)
        except Exception as exc:
            tennis_refresh = {"status": "failed", "failure_type": type(exc).__name__}
            # Keep diagnostic locations in the server log, not the public
            # document. Exception messages/locals can contain provider secrets.
            failure = exc
            locations = []
            for _ in range(3):
                frames = traceback.extract_tb(failure.__traceback__)[-8:]
                locations.append(type(failure).__name__ + ": " + " > ".join(
                    f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
                    for frame in frames
                ))
                failure = failure.__cause__
                if failure is None:
                    break
            logging.getLogger(__name__).error(
                "Tennis model refresh failed; locations=%s", " <- ".join(locations)
            )
        if not fixed_now:
            current = _utc(runtime_clock())
    for source_name, loader, kwargs in (
        (
            "tennis",
            tennis_loader,
            {"now": current, "today": target.isoformat()},
        ),
        (
            "esports",
            esports_loader,
            {"now": current, "require_released": False},
        ),
    ):
        try:
            filter_report: dict[str, Any] = {}
            if source_name == 'tennis' and loader is tennis_model_signals:
                kwargs = {**kwargs, 'diagnostics': filter_report}
            signals = loader(**kwargs)
            rows = [
                row
                for row in (_signal_record(signal) for signal in signals)
                if row is not None
            ]
            source_rows.extend(rows)
            source_status[source_name] = {
                "status": "reused_persisted_model" if rows else "no_eligible_forecasts",
                "candidate_count": len(rows),
                "operational_error_count": 0,
            }
            if filter_report:
                source_status[source_name]['model_filter'] = filter_report
        except Exception as exc:
            source_status[source_name] = {
                "status": "degraded",
                "candidate_count": 0,
                "operational_error_count": 1,
                "error": f"{type(exc).__name__}: {exc}"[:500],
            }

    if tennis_refresh is not None:
        source_status["tennis"]["model_refresh"] = tennis_refresh
        if tennis_refresh.get("errors") or tennis_refresh.get("status") in {"failed", "unavailable"}:
            if not source_status["tennis"]["candidate_count"]:
                source_status["tennis"]["status"] = "degraded"
            source_status["tennis"]["operational_error_count"] += 1
    source_status["basketball"] = {
        "status": "live_only_no_prematch_model",
        "candidate_count": 0,
        "operational_error_count": 0,
    }
    source_status["ice_hockey"] = {
        "status": "live_only_no_prematch_model",
        "candidate_count": 0,
        "operational_error_count": 0,
    }
    source_status["cricket"] = {
        "status": "blocked_no_validated_model",
        "candidate_count": 0,
        "operational_error_count": 0,
    }

    football_model_rows = [
        row
        for row in source_rows
        if row.get("source") == "football_challenge"
        and isinstance(row.get("fixture_id"), int)
        and not isinstance(row.get("fixture_id"), bool)
        and row["fixture_id"] > 0
        and str(row.get("market_key") or "").strip()
    ]
    # Observe prices only after modelling, for the user's 1.20 display floor.
    # Never enable network access implicitly for isolated replays/tests.
    observe_production_prices = production_state and football_quote_loader is None
    football_quote_diagnostics = {}
    football_range_price_bounds = {} if observe_production_prices and floor_only_pricing() else None
    if observe_production_prices:
        price_config = config or load_app_config()
        if price_config.api_football_key:
            football_quote_loader = lambda rows: fetch_football_consensus(
                price_config.api_football_key, rows,
                now=current if fixed_now else None, timeout=10,
                diagnostics=football_quote_diagnostics,
                **_compound_quote_options(compound_packets, rows, compound_quotes, now=current),
                **({"range_price_bounds": football_range_price_bounds}
                   if football_range_price_bounds is not None else {}),
            )
    football_price_rows = select_price_check_candidates(
        (
            ({**row, "status": "PRICE_REQUIRED"} if observe_production_prices else row)
            for row in football_model_rows
            if exact_market_target(row.get("market_key")) is not None
        ),
        now=current,
        target_date=target,
        preserve_order=True,
        previous_checks=prior_price_checks,
        max_fixtures=MAX_SCAN_FIXTURES,
        max_markets_per_fixture=100,
    ) if football_quote_loader is not None else []
    quote_errors: list[str] = []
    reference_quotes: dict[str, MarketConsensus] = {}
    if football_price_rows:
        try:
            if football_quote_loader is not None:
                reference_quotes, quote_errors = football_quote_loader(
                    football_price_rows
                )
        except Exception as exc:
            quote_errors = _safe_quote_loader_error(exc)
    if not fixed_now:
        current = _utc(runtime_clock())
    football_price_by_id = {
        str(row.get("candidate_id") or "").strip(): row
        for row in football_price_rows
        if str(row.get("candidate_id") or "").strip()
    }
    reference_quotes = _bind_received_quotes(
        reference_quotes, football_price_by_id, football_quote_diagnostics)
    football_price_status_counts, football_playable_rows = (
        _apply_reference_quotes(
            football_model_rows,
            football_price_rows,
            reference_quotes,
            now=current,
            previous_rows=previous.get("model_candidates") or (),
            range_price_bounds=football_range_price_bounds,
        )
    )
    _persist_quote_diagnostics(football_model_rows, football_price_rows, football_quote_diagnostics,
                               now=current, errors=quote_errors)
    if floor_only_pricing():
        # Owner decision 23.10.2026: price is not a release gate. Every model
        # row stays playable unless the last observed market quote is below 1.20.
        # The copies follow the diagnostics, so each strict row still equals its
        # model row (build_scheduled_challenge_snapshot compares them).
        football_playable_rows = _floor_playable_rows(football_model_rows, now=current)
    football_quote_error_count = len(_operational_quote_errors(quote_errors))

    tennis_model_rows = [
        row for row in source_rows if row.get("source") == "tennis_shadow"
    ]
    tennis_price_provider_status = "not_requested_for_isolated_run"
    tennis_price_observations: list[dict[str, Any]] = []
    tennis_quote_diagnostics = {}
    if production_state and tennis_quote_loader is None:
        price_config = config or load_app_config()
        tennis_price_provider_status = "missing_api_key"
        if price_config.odds_api_key:
            tennis_quote_loader = lambda rows: fetch_tennis_h2h_consensus(
                price_config.odds_api_key, rows, now=current if fixed_now else None,
                price_observations=tennis_price_observations,
                diagnostics=tennis_quote_diagnostics,
            )
    if tennis_quote_loader is not None:
        tennis_price_provider_status = "configured"
    tennis_price_rows = _tennis_price_check_candidates(
        tennis_model_rows, now=current, target_date=target,
        previous_checks=prior_price_checks,
    ) if tennis_quote_loader is not None else []
    tennis_quote_errors: list[str] = []
    tennis_reference_quotes: dict[str, MarketConsensus] = {}
    if tennis_price_rows:
        try:
            tennis_reference_quotes, tennis_quote_errors = (
                tennis_quote_loader(tennis_price_rows)
            )
        except Exception as exc:
            tennis_quote_errors = _safe_quote_loader_error(exc)
    if tennis_price_rows and not fixed_now:
        current = _utc(runtime_clock())
    tennis_price_by_id = {
        str(row.get("candidate_id") or "").strip(): row
        for row in tennis_price_rows
        if str(row.get("candidate_id") or "").strip()
    }
    tennis_reference_quotes = _bind_received_quotes(
        tennis_reference_quotes, tennis_price_by_id, tennis_quote_diagnostics)
    tennis_price_status_counts, tennis_playable_rows = (
        _apply_reference_quotes(
            tennis_model_rows,
            tennis_price_rows,
            tennis_reference_quotes,
            now=current,
            previous_rows=previous.get("model_candidates") or (),
        )
    )
    _persist_quote_diagnostics(tennis_model_rows, tennis_price_rows, tennis_quote_diagnostics,
                               now=current, errors=tennis_quote_errors)
    tennis_quote_error_count = len(_operational_quote_errors(tennis_quote_errors))

    esports_model_rows = [
        row for row in source_rows if row.get("source") == "esports_shadow"
    ]
    from esports_prices import attach_cached_esports_prices, refresh_esports_prices
    esports_price_path = Path(state_path).parent / 'esports_quotes.json'
    esports_price_key = getattr(config or load_app_config(), 'oddspapi_key', None) if production_state else None
    esports_price_provider_status = ('not_requested_for_isolated_run' if not production_state
                                    else 'configured' if esports_price_key else 'missing_api_key')
    esports_price_summary = {'status': ('not_requested_for_isolated_run' if not production_state
                                      else 'missing_key' if not esports_price_key else 'no_events')}
    if production_state and esports_price_key and esports_model_rows:
        try:
            esports_price_summary = refresh_esports_prices(
                api_key=esports_price_key, path=esports_price_path,
                now=current if fixed_now else None)
        except Exception as exc:
            esports_price_summary = {'status': 'failed', 'error_type': type(exc).__name__}
        if not fixed_now:
            current = _utc(runtime_clock())
    for row in esports_model_rows:
        row.pop("reference_quote", None)
        row["reference_price_status"] = "UNAVAILABLE"
    for row, priced in zip(esports_model_rows, attach_cached_esports_prices(
            esports_model_rows, now=current, path=esports_price_path)):
        if priced.get('reference_quote') is not None:
            # Status and execution fields come from the attach under the
            # active price policy (25.10.2026); OBSERVED was the gate-only code.
            row.update({key: value for key, value in priced.items()
                        if key in ('reference_quote', 'reference_price_status')
                        or key.startswith('reference_quote_')})

    # Preserve every model result independently of bookmaker price. A missing
    # football, tennis or E-sport quote only prevents strict playability; it
    # never removes or reorders the forecast.
    non_football_rows = [
        row
        for row in source_rows
        if row.get("source") != "football_challenge"
    ]
    football_run_publishable = (
        football_state.get("status") == "completed"
        and int(football_state.get("operational_error_count") or 0) == 0
        and football_quote_error_count == 0
        and context_statuses is not None
    )
    football_release_candidate_ids = {
        str(row.get("candidate_id") or "").strip()
        for row in active_football_rows
        if str(row.get("candidate_id") or "").strip()
        and context_statuses is not None
        and context_statuses.get(str(row.get("fixture_id"))) == "verified"
        and _football_record_release_eligible(row)
    }
    # The model catalog is independent of bookmaker price. The first three
    # remain the compact featured block; additional eligible forecasts stay
    # available instead of being discarded.
    football_primary_model_rows = [
        row
        for row in football_model_rows
        if row.get("is_basic_forecast") is not True
    ]
    football_basic_model_rows = [
        row
        for row in football_model_rows
        if row.get("is_basic_forecast") is True
    ]
    forecast_catalog = build_daily_forecast_catalog(
        football_primary_model_rows,
        non_football_rows,
        football_basis_rows=football_basic_model_rows,
        now=current,
        target_date=target,
    )
    playable_rows = [
        *(
            [
                row
                for row in football_playable_rows
                if str(row.get("candidate_id") or "").strip()
                in football_release_candidate_ids
            ]
            if football_run_publishable
            else []
        ),
        *(tennis_playable_rows if not tennis_quote_error_count else []),
    ]
    model_candidates = build_model_selection_ledger(
        playable_rows,
        forecast_catalog,
        now=current,
        target_date=target,
        limit=MAX_AUTOMATIC_CANDIDATES,
    )
    model_keys_in_order = [
        str(row.get("key") or "").strip()
        for row in model_candidates
        if str(row.get("key") or "").strip()
    ]
    challenge_playable_by_key = {
        str(row.get("key") or "").strip(): row
        for row in football_playable_rows
        if football_run_publishable
        and str(row.get("candidate_id") or "").strip()
        in football_release_candidate_ids
        and str(row.get("key") or "").strip()
    }
    challenge_release_candidates = [
        dict(challenge_playable_by_key[key])
        for key in model_keys_in_order
        if key in challenge_playable_by_key
        # The 15K ticket list keeps an observed price: a stake needs odds, and a
        # leg needs the ticket's minimum odds (owner decision 03.11.2026).
        and challenge_playable_by_key[key].get("reference_price_status") == "PLAYABLE"
        and _challenge_leg_capable(challenge_playable_by_key[key], now=current)
        and 0.58 - 1e-12 <= float(challenge_playable_by_key[key]["probability"]) <= 0.92 + 1e-12
        and float(challenge_playable_by_key[key]["conservative_probability"]) >= 0.55 - 1e-12
    ]
    challenge_release_candidates = challenge_release_candidates[:MAX_AUTOMATED_CHALLENGE_RELEASE_CANDIDATES]
    for row in challenge_release_candidates:
        row["status"] = "RECOMMENDED"
        row["evidence_stage"] = "RELEASED"
        row["release_contract"] = AUTOMATED_FOOTBALL_RELEASE_CONTRACT
    visible_keys = {
        str(row.get("key") or "").strip()
        for row in model_candidates
        if str(row.get("key") or "").strip()
    }
    # A strict signal may only annotate one of those visible forecasts. Price
    # can enable an action or stake, but never change the displayed catalog.
    playable_by_key = {
        str(row.get("key") or "").strip(): row
        for row in playable_rows
        if str(row.get("key") or "").strip()
    }
    candidates = select_candidates(
        (
            playable_by_key[key]
            for key in (
                str(row.get("key") or "").strip()
                for row in model_candidates
            )
            if key in visible_keys
            and key in playable_by_key
            and (
                playable_by_key[key].get("source") != "football_challenge"
                or football_run_publishable
            )
        ),
        now=current,
        target_date=target,
        limit=MAX_AUTOMATIC_RECOMMENDATIONS,
        preserve_order=True,
    )
    for row in candidates:
        row["status"] = "RECOMMENDED"
        # Football reaches Echtgeld status only in this strict overlay. The
        # source forecast stays SHADOW in ``model_candidates`` so price never
        # rewrites the model catalog. Membership here already proves the same
        # candidate ID passed HAC/BH-FDR, verified live context, complete source
        # status and an exact executable multi-bookmaker quote.
        if (
            row.get("source") == "football_challenge"
            and str(row.get("candidate_id") or "").strip()
            in football_release_candidate_ids
            and row.get("statistical_release_passed") is True
        ):
            row["evidence_stage"] = "RELEASED"
            row["release_contract"] = AUTOMATED_FOOTBALL_RELEASE_CONTRACT
    if isinstance(source_status.get("football"), dict):
        source_status["football"]["quote_operational_error_count"] = (
            football_quote_error_count
        )
        source_status["football"]["operational_error_count"] = int(
            source_status["football"].get("operational_error_count") or 0
        ) + football_quote_error_count
        source_status["football"]["reference_quote_count"] = len(
            reference_quotes
        )
        source_status["football"]["price_checked_count"] = len(
            football_price_rows
        )
        source_status["football"]["price_fixture_count"] = len(
            {row["fixture_id"] for row in football_price_rows}
        )
        source_status["football"]["price_status_counts"] = (
            football_price_status_counts
        )
        source_status["football"]["published_recommendation_count"] = len(
            [
                row
                for row in candidates
                if row.get("source") == "football_challenge"
            ]
        )
        source_status["football"]["published_model_selection_count"] = sum(
            row.get("source") == "football_challenge"
            for row in model_candidates
        )
        source_status["football"]["challenge_release_candidate_count"] = len(
            challenge_release_candidates
        )
        source_status["football"]["quote_errors"] = quote_errors[:10]
    if isinstance(source_status.get("tennis"), dict):
        source_status["tennis"]["price_provider_status"] = tennis_price_provider_status
        source_status["tennis"]["reference_quote_count"] = len(
            tennis_reference_quotes
        )
        source_status["tennis"]["price_checked_count"] = len(
            tennis_price_rows
        )
        source_status["tennis"]["price_status_counts"] = (
            tennis_price_status_counts
        )
        source_status["tennis"]["published_recommendation_count"] = sum(
            row.get("source") == "tennis_shadow" for row in candidates
        )
        source_status["tennis"]["quote_errors"] = tennis_quote_errors[:10]
        source_status["tennis"]["quote_operational_error_count"] = (
            tennis_quote_error_count
        )
        source_status["tennis"]["operational_error_count"] = int(
            source_status["tennis"].get("operational_error_count") or 0
        ) + tennis_quote_error_count
    if isinstance(source_status.get("esports"), dict):
        source_status["esports"]["price_provider_status"] = esports_price_provider_status
        source_status["esports"]["price_refresh"] = esports_price_summary
        source_status["esports"]["reference_quote_count"] = sum(bool(r.get('reference_quote')) for r in esports_model_rows)
        # Shared discovery has no per-native-model attempt ledger. Report its
        # real refresh separately; cached offers never prove a new row check.
        source_status["esports"]["price_checked_count"] = 0
        source_status["esports"]["price_status_counts"] = (
            dict(Counter(r['reference_price_status'] for r in esports_model_rows))
            if esports_model_rows
            else {}
        )
        source_status["esports"]["published_recommendation_count"] = 0
    operational_error_count = sum(
        int(source.get("operational_error_count") or 0)
        for source in source_status.values()
        if isinstance(source, dict)
    )
    failed_sources = {
        source_name
        for source_name, source in source_status.items()
        if isinstance(source, dict)
        and int(source.get("operational_error_count") or 0) > 0
    }
    source_for_row = {
        "football_challenge": "football",
        "tennis_shadow": "tennis",
        "esports_shadow": "esports",
    }
    if failed_sources:
        # Fail closed only for the affected provider/model. A Tennis timeout,
        # for example, must not erase an independently verified football tip.
        candidates = [
            row
            for row in candidates
            if source_for_row.get(str(row.get("source") or ""))
            not in failed_sources
        ]
        if isinstance(source_status.get("football"), dict):
            source_status["football"]["published_recommendation_count"] = sum(
                row.get("source") == "football_challenge" for row in candidates
            )
        if isinstance(source_status.get("tennis"), dict):
            source_status["tennis"]["published_recommendation_count"] = sum(
                row.get("source") == "tennis_shadow" for row in candidates
            )
    checked_price_keys = {row["key"] for row in [*football_price_rows, *tennis_price_rows] if row.get("key")}
    document = {
        "version": AUTOMATION_VERSION,
        "generated_at": current.isoformat(),
        "betting_policy_version": BETTING_POLICY_VERSION,
        "selection_policy_version": SELECTION_POLICY_VERSION,
        # A quote can be genuinely used to reject every candidate. Keep price
        # evidence separate from the number of published recommendations.
        "bookmaker_data_used": bool(
            reference_quotes or tennis_reference_quotes
            or any(row.get("reference_quote") for row in [
                *football_model_rows, *tennis_model_rows, *esports_model_rows])
        ),
        "quote_required": True,
        "run_status": (
            "completed" if operational_error_count == 0 else "degraded"
        ),
        "operational_error_count": operational_error_count,
        "target_search_date": target.isoformat(),
        "football": football_state,
        "sources": source_status,
        "model_candidates": model_candidates,
        "tennis_price_observations": merge_tennis_price_observations(
            previous.get("tennis_price_observations"), tennis_price_observations,
            tennis_price_rows, now=current,
        ),
        "candidates": candidates,
        "challenge_release_candidates": challenge_release_candidates,
        "price_check_attempts": {
            str(row["key"]): (
                current.isoformat()
                if row["key"] in checked_price_keys
                else prior_price_checks.get(str(row["key"]))
            )
            for row in [*football_model_rows, *tennis_model_rows]
            if row.get("key")
        },
    }
    team_next_rows: list[dict[str, Any]] = []
    nhl_next_regulation = []
    team_next_summaries: dict[str, dict[str, Any]] = {}
    if enable_riskobet:
        if production_state and riskobet_sources is None:
            from runtime_paths import CONTEXT_MODEL_DB_PATH
            from context_sources.nhl_capture import empty_capture_report
            document["nhl_context_capture"] = empty_capture_report()
            default_source_kwargs: dict[str, object] = {
                "now": current,
                "target_date": target,
                "research_due": research_discovery_due,
                "nhl_capture_path": CONTEXT_MODEL_DB_PATH,
                "nhl_capture_report": document["nhl_context_capture"],
            }
            if not fixed_now:
                default_source_kwargs["clock"] = runtime_clock
                if (research_discovery_due and not force_football and os.getenv("INVOCATION_ID")
                        and riskobet_history_loaders is None):
                    from scanners.nba_slate import ScheduledNBA, previous_fixtures
                    from scanners.completed_history import CompletedHistoryStore
                    default_source_kwargs["nba"] = ScheduledNBA(
                        target, CompletedHistoryStore(clock=runtime_clock),
                        archive_path=resolved_riskobet_db,
                        previous_events=previous_fixtures(previous.get("model_candidates") or ()),
                    )
            if riskobet_history_loaders is not None:
                default_source_kwargs["history_loaders"] = (
                    riskobet_history_loaders
                )
            configured_risk_sources, risk_source_due = (
                stage('riskobet_sources', _riskobet_default_sources,
                    football_state,
                    **default_source_kwargs,
                )
            )
            # Tomorrow's loaders serve the Wettfinder list only; RisikoBet keeps today.
            default_next_day_sources = configured_risk_sources.pop("next_day", None)
        else:
            configured_risk_sources = dict(riskobet_sources or {})
            default_next_day_sources = None
            risk_source_due = {
                sport: sport in configured_risk_sources
                for sport in (
                    "football",
                    "tennis",
                    "basketball",
                    "ice_hockey",
                    "cricket",
                    "esports",
                )
            }
        if list_other_next_day:
            # Read before the publication clock, so every tomorrow model clock
            # precedes generated_at; a failure leaves today unchanged.
            try:
                team_next_rows, team_next_summaries = _team_sport_next_day(
                    previous,
                    next_day_team_sources if next_day_team_sources is not None else default_next_day_sources,
                    target=target, stage=stage, regulation=nhl_next_regulation,
                    clock=(lambda: current) if fixed_now else (lambda: _utc(runtime_clock())),
                )
            except Exception as exc:
                team_next_rows, team_next_summaries = [], {
                    sport: {"search_date": next_target.isoformat(), "status": "failed",
                            "failure_type": type(exc).__name__}
                    for sport in NEXT_DAY_TEAM_SPORTS
                }
            if not fixed_now:
                current = _utc(runtime_clock())
        try:
            settlement_summary: Optional[dict[str, object]] = None
            should_settle = (
                (production_state and riskobet_sources is None)
                or riskobet_settlement_runner is not None
                or riskobet_result_loaders is not None
            )
            if should_settle:
                settlement_runner = (
                    riskobet_settlement_runner or run_riskobet_settlements
                )
                try:
                    settlement_result = stage('riskobet_results', settlement_runner,
                        db_path=resolved_riskobet_db,
                        latest_path=resolved_riskobet_latest,
                        now=current,
                        result_loaders=riskobet_result_loaders,
                        config=config or load_app_config(),
                    )
                    if hasattr(settlement_result, "to_dict"):
                        settlement_summary = dict(settlement_result.to_dict())
                    elif isinstance(settlement_result, Mapping):
                        settlement_summary = dict(settlement_result)
                    else:
                        raise TypeError("settlement runner returned no summary")
                except FrozenRevisionError:
                    # An integrity failure is not a provider outage. Do not
                    # publish a new RisikoBet revision over a suspicious store.
                    raise
                except Exception as exc:
                    # Result providers are isolated from the new model run and
                    # never expose raw provider text or credentials publicly.
                    settlement_summary = {
                        "run_id": None,
                        "due_candidates": 0,
                        "due_events": 0,
                        "checked_sports": [],
                        "terminal_settlements": 0,
                        "unresolved_candidates": 0,
                        "published": False,
                        "error_count": 1,
                        "operational_error_count": 1,
                        "errors": [
                            "automation:settlement_failed_"
                            f"{type(exc).__name__.casefold()}"
                        ],
                    }
            runner = riskobet_runner or run_riskobet
            risk_runtime_kwargs = (
                {"clock": runtime_clock}
                if not fixed_now and riskobet_runner is None else {}
            )
            risk_run = stage('riskobet_models', runner,
                football_source=configured_risk_sources.get("football"),
                tennis_source=configured_risk_sources.get("tennis"),
                basketball_source=configured_risk_sources.get("basketball"),
                ice_hockey_source=configured_risk_sources.get("ice_hockey"),
                cricket_source=configured_risk_sources.get("cricket"),
                esports_source=configured_risk_sources.get("esports"),
                source_due=risk_source_due,
                db_path=resolved_riskobet_db,
                latest_path=resolved_riskobet_latest,
                now=current,
                preserve_latest_on_total_failure=True,
                **risk_runtime_kwargs,
            )
            if not fixed_now:
                current = _utc(runtime_clock())
                # Publication happens after research loaders, not at the old
                # run-start time. Keep every source/model receipt unchanged.
                # Otherwise readers reject the new snapshots as future data.
                document["generated_at"] = current.isoformat()
            riskobet_summary = _riskobet_summary(risk_run)
            riskobet_summary["research_source_attempts"] = (
                _research_attempt_summary(
                    risk_run,
                    previous=previous,
                    source_due=risk_source_due,
                    target_date=target,
                    checked_at=current,
                )
            )
            document["riskobet"] = riskobet_summary
            from team_sport_forecasts import team_sport_forecast_rows, team_sport_source_coverage
            if isinstance(risk_run, Mapping):
                from types import SimpleNamespace
                from riskobet_automation import snapshot_from_dict
                bridge_errors = risk_run.get('errors', ())
                bridge_run = SimpleNamespace(
                    snapshots=tuple(snapshot_from_dict(row) for row in risk_run.get('snapshots', ())),
                    errors=tuple(bridge_errors) if isinstance(bridge_errors, (list, tuple)) else ())
            else:
                bridge_run = risk_run
            team_rows = team_sport_forecast_rows(bridge_run, now=current, target_date=target)
            from nhl_markets import regulation_snapshots
            standalone = regulation_snapshots(bridge_run.snapshots, current, target)
            if standalone or nhl_next_regulation:
                document["nhl_regulation_v1"] = standalone + nhl_next_regulation
            retained = [dict(row, status='PRICE_REQUIRED') for row in document['model_candidates']]
            merged = build_daily_forecast_catalog(
                [row for row in retained if row.get('source') == 'football_challenge'],
                [row for row in retained if row.get('source') != 'football_challenge'] + team_rows,
                now=current, target_date=target)
            document['model_candidates'] = build_model_selection_ledger((), merged, now=current, target_date=target)
            if not fixed_now:
                _revalidate_publication_price_overlays(document, now=current,
                                                       range_price_bounds=football_range_price_bounds)
            document['sources'].update(team_sport_source_coverage(bridge_run, team_rows, now=current, target_date=target))
            from team_sport_prices import refresh_team_sport_prices, snapshot_price_rows
            team_price_rows = [row for row in document['model_candidates'] if row.get('source') == 'team_sport_research']
            team_price_rows.extend(snapshot_price_rows(bridge_run.snapshots))
            team_price_key = (config or load_app_config()).api_football_key if production_state else None
            team_price_provider_status = ('not_requested_for_isolated_run' if not production_state
                                         else 'configured' if team_price_key else 'missing_api_key')
            team_price_summary = {'status': ('not_requested_for_isolated_run' if not production_state
                                            else 'missing_key' if not team_price_key else 'no_events'),
                                  'checked': 0, 'quotes': 0}
            if production_state and team_price_key and team_price_rows:
                try:
                    team_price_summary = stage('team_prices', refresh_team_sport_prices,
                        team_price_rows, api_key=team_price_key, capture_periods=True,
                        path=Path(state_path).parent / 'team_sport_quotes.json',
                        now=current if fixed_now else None)
                except Exception as exc:
                    team_price_summary = {'status': 'failed', 'error_type': type(exc).__name__,
                                          'checked': 0, 'quotes': 0}
            document['team_sport_prices'] = {**team_price_summary, 'provider_status': team_price_provider_status}
            if settlement_summary is not None:
                document["riskobet"]["settlement"] = settlement_summary
        except Exception as exc:
            # RisikoBet is a separate research surface.  Its failure is
            # recorded, but never suppresses an independently valid normal
            # Wettfinder publication or rewrites its price/model status.
            document["riskobet"] = {
                "status": "failed",
                "candidate_count": 0,
                "snapshot_count": 0,
                "error_count": 1,
                "failure_type": type(exc).__name__,
                "operational_error_count": 1,
                "research_source_attempts": _research_attempt_summary(
                    {
                        "errors": [
                            f"{sport}: failed"
                            for sport in ("basketball", "ice_hockey", "cricket")
                            if risk_source_due.get(sport) is True
                        ]
                    },
                    previous=previous,
                    source_due=risk_source_due,
                    target_date=target,
                    checked_at=current,
                ),
            }
    # This evidence store is separate from user money/ticket databases. Tests
    # opt in explicitly; only the canonical server worker records by default.
    if production_state or esports_settlement_runner is not None:
        from esports_shadow import settle_due_predictions
        try:
            document['esports_settlement'] = stage('esports_results', esports_settlement_runner or settle_due_predictions,
                ESPORTS_DB, now=current if fixed_now else None)
            if document['esports_settlement']['status'] == 'partial':
                document['run_status'] = 'degraded'
                document['operational_error_count'] += 1
        except Exception as exc:
            document['esports_settlement'] = {'status': 'failed', 'failure_type': type(exc).__name__}
            document['run_status'] = 'degraded'
            document['operational_error_count'] += 1
    if production_state or evidence_db_path is not None:
        evidence_path = evidence_db_path or ROOT / "runtime_state" / "forecast_evidence.db"
        try:
            evidence = stage('forecast_recording', _record_wettfinder_evidence,
                document,
                evidence_path,
                model_version=CHALLENGE_PREDICTION_VERSION,
                team_price_cache=Path(state_path).parent / 'team_sport_quotes.json',
                nhl_entry_at=current if fixed_now else _utc(runtime_clock()),
            )
            nhl_entry = evidence.get('nhl_entry')
            document["forecast_evidence"] = {
                "run_id": evidence["run_id"],
                "recorded": evidence["recorded"],
                "rejected_count": len(evidence["rejected"]),
                "quote_rejected_count": len(evidence["quotes_rejected"]),
                "closing_quotes_recorded": evidence.get("closing_quotes_recorded", 0),
                "status": "partial" if evidence["rejected"] or (
                    nhl_entry is not None and nhl_entry['status'] != 'recorded') else "completed",
            }
            if nhl_entry is not None:
                document["forecast_evidence"]['nhl_entry'] = nhl_entry
            if production_state or evidence_settlement_runner is not None:
                document["forecast_evidence"]["settlement"] = stage('forecast_results', _settle_forecast_evidence,
                    evidence_path, config=config, now=current if fixed_now else None,
                    runner=evidence_settlement_runner, production=production_state)
        except Exception as exc:
            document["forecast_evidence"] = {"status": "failed", "failure_type": type(exc).__name__}
            document["run_status"] = "degraded"
            document["operational_error_count"] += 1
    # Report auxiliary job failures without erasing independent forecasts or
    # rewriting their model/price decisions.
    risk_summary = document.get("riskobet") or {}
    risk_settlement = risk_summary.get("settlement") or {}
    evidence_settlement = (document.get("forecast_evidence") or {}).get("settlement") or {}
    auxiliary_errors = (
        int(risk_summary.get("operational_error_count") or 0)
        + int(risk_settlement.get("operational_error_count") or 0)
        + int(evidence_settlement.get("operational_error_count") or 0)
    )
    if auxiliary_errors:
        document["operational_error_count"] += auxiliary_errors
        document["run_status"] = "degraded"
    if original_collection_admission is not None:
        document['football_original_admission'] = original_collection_admission
    if original_collection_budget is not None:
        decisions = stage('football_opponent_comparisons', original_collection_budget.finish_optional_comparisons)
        if decisions is not None:
            document['football'].update(decision_report_fields({'football_context_decisions': decisions}))
        document['football_original_usage'] = original_collection_budget.report()
        from football_context_collection import finish_metered_capture
        document['football_original_admission']['completion'] = finish_metered_capture(
            Path(state_path).with_name('football-original-committed-admission-v2.json'),
            original_collection_admission['reservation_id'], usage=document['football_original_usage'], now=current)
    # Football's next day is inserted at this position after today's publication,
    # in front of the other sports' next day that is already loaded.
    next_day_insert_at = len(document["model_candidates"])
    if list_other_next_day:
        # Step 3a (11.11.2026): appended after tips, 15K, RisikoBet and evidence like
        # football's next day. Built at the publication clock the reader validates with.
        esports_next_rows = [
            row for row in esports_model_rows
            if (start := _parse_iso(row.get("scheduled_start"))) is not None
            and start.astimezone(ZURICH_TZ).date() == next_target
        ]
        other_next_ledger = _other_sports_next_day_ledger(
            document["model_candidates"], [*team_next_rows, *esports_next_rows],
            now=_utc(_parse_iso(document["generated_at"])), next_target=next_target,
        )
        document["model_candidates"] = [*document["model_candidates"], *other_next_ledger]
        for name, label, base in (
            ("basketball", "Basketball", team_next_summaries.get("basketball")),
            ("ice_hockey", "Eishockey", team_next_summaries.get("ice_hockey")),
            ("esports", "E-Sport", {"search_date": next_target.isoformat()}),
        ):
            if base is None:
                continue
            listed_rows = [row for row in other_next_ledger if row.get("sport") == label]
            document["sources"].setdefault(name, {})["next_day"] = {
                **base,
                "status": base.get("status") or ("listed" if listed_rows else "empty"),
                "candidate_count": len(listed_rows),
                "games": len({row.get("event_identity") for row in listed_rows}),
            }
        if other_next_ledger:
            document["next_day_search_date"] = next_target.isoformat()
        # Tennis needs no new scheduled job or API coverage: display only the
        # already frozen eligible models. Keep them outside every ledger and
        # quote target so no future feature can turn a preview into a wager.
        tennis_preview, tennis_summary = _saved_tennis_next_day(
            tennis_loader, publication=_utc(_parse_iso(document['generated_at'])), next_target=next_target,
        )
        document['sources'].setdefault('tennis', {})['next_day'] = tennis_summary
        if tennis_preview is not None:
            document['tennis_next_day'] = tennis_preview
            document['next_day_search_date'] = next_target.isoformat()

    receipt_failures: list[Exception] = []

    def publish_today() -> None:
        publish_live_bases(football_state, previous, day=target, now=datetime.now(timezone.utc))
        # First publication precedes tomorrow's scan. Preserve already frozen tomorrow
        # values even when this run stops before that second publication.
        if "football_next_day" not in document and previous_section(previous, next_target) is not None:
            carried = {"search_date": next_target.isoformat(), "discovery_model_version": CHALLENGE_PREDICTION_VERSION}
            publish_live_bases(carried, previous, day=next_target, now=datetime.now(timezone.utc))
            if carried.get("live_goal_priors", {}).get("rows"):
                document["football_next_day"] = carried
        stage('forecast_publication', write_state, document, state_path)
        if production_state:
            _publish_football_compounds(state_path, document['generated_at'], compound_packets, compound_quotes,
                                        now=current if fixed_now else _utc(runtime_clock()))
            # The receipts used to be the very last statement of the run. An error they do
            # not handle themselves must not cost tomorrow, the night-game evidence or the
            # background batch: it is kept and raised after the last write, so the exit
            # code and the alarm stay as before.
            try:
                from tip_publication import record_automatic_publication
                stage('tip_receipts', record_automatic_publication, state_path)
            except Exception as exc:
                receipt_failures.append(exc)
                _log_held_receipts_failure(exc, 'failed_held')
            if not force_football:
                _publish_football_form_comparison(
                    state_path, form_comparison_pairs,
                    recorded_at=current if fixed_now else _utc(runtime_clock()),
                )
                if dc_study is not None:
                    try:
                        from dc_btts_review import save as save_dc
                        inserted = save_dc(Path(state_path).parent, dc_study.pending,
                                           now=current if fixed_now else _utc(runtime_clock()))
                        print(json.dumps({"diagnostic": "dc_btts_capture", "evaluated": dc_study.observed,
                                          "pairs": len(dc_study.pending), "inserted": inserted}),
                              file=sys.stderr, flush=True)
                    except Exception as exc:
                        logging.getLogger(__name__).warning("DC BTTS evidence failed: %s", type(exc).__name__)

    if football_next_day_due:
        # Audit H5 (16.11.2026): today is public, with its tip receipts, before tomorrow
        # is searched. A kill or an unexpected error from here on leaves this file.
        if isinstance(document["sources"].get("football"), dict):
            document["sources"]["football"]["next_day"] = {
                "search_date": next_target.isoformat(), "status": "pending", "today_games": today_games}
        publish_today()
        if not fixed_now:
            # ``current`` stopped at the publication clock; tomorrow's context freshness
            # and price check need the real time after the first write.
            current = _utc(runtime_clock())
        app_config = config or load_app_config()
        next_day_state, next_day_summary = _football_next_day(
            previous.get("football_next_day"),
            next_target,
            rescan=force_football or due.due,
            scanner=football_scanner or (
                lambda scan_date: _default_football_scan(scan_date, app_config, **compound_options)
            ),
            refresher=football_context_refresher or (
                lambda pool, scan_date, checked_at: _default_football_context_refresh(
                    pool, scan_date, checked_at, app_config,
                )
            ),
            max_batches=FOOTBALL_CONTEXT_MAX_BATCHES_PER_RUN - context_batches_used,
            now=current,
            clock=(lambda: current) if fixed_now else (lambda: _utc(runtime_clock())),
            stage=stage,
        )
        next_day_summary["today_games"] = today_games
        if not fixed_now:
            current = _utc(runtime_clock())
        next_statuses = _validated_football_context_statuses(next_day_state)
        if next_statuses is not None:
            next_day_rows = [
                row
                for row in _persisted_football_records(
                    next_day_state,
                    field_name="candidates",
                    now=current,
                    target_date=next_target,
                    limit=None,
                    basic_only=False,
                )
                if next_statuses.get(str(row.get("fixture_id"))) == "verified"
            ]
    # The next day gets the same price check for the 1.20 display floor. Its
    # quote errors stay in its own summary and never degrade today's football.
    next_day_price_rows = select_price_check_candidates(
        (
            ({**row, "status": "PRICE_REQUIRED"} if observe_production_prices else row)
            for row in next_day_rows
            if exact_market_target(row.get("market_key")) is not None
        ),
        now=current,
        target_date=next_target,
        preserve_order=True,
        previous_checks=prior_price_checks,
        max_fixtures=MAX_SCAN_FIXTURES,
        max_markets_per_fixture=100,
    ) if football_quote_loader is not None and next_day_rows else []
    next_day_quotes: dict[str, MarketConsensus] = {}
    next_day_quote_errors: list[str] = []
    if next_day_price_rows:
        try:
            next_day_quotes, next_day_quote_errors = football_quote_loader(next_day_price_rows)
        except Exception as exc:
            next_day_quote_errors = _safe_quote_loader_error(exc)
        if not fixed_now:
            current = _utc(runtime_clock())
    next_day_quotes = _bind_received_quotes(
        next_day_quotes,
        {
            str(row.get("candidate_id") or "").strip(): row
            for row in next_day_price_rows
            if str(row.get("candidate_id") or "").strip()
        },
        football_quote_diagnostics,
    )
    next_day_price_status_counts, _next_day_playable = _apply_reference_quotes(
        next_day_rows,
        next_day_price_rows,
        next_day_quotes,
        now=current,
        previous_rows=previous.get("model_candidates") or (),
        range_price_bounds=football_range_price_bounds,
        # Fetched after the publication clock: the reader evaluates the floor at
        # this stamp instead of ``generated_at`` (as for a scheduled price refresh).
        price_evaluated_at=None if fixed_now else current,
    )
    _persist_quote_diagnostics(next_day_rows, next_day_price_rows, football_quote_diagnostics,
                               now=current, errors=next_day_quote_errors)
    # Folgetag: built only after tips, 15K, RisikoBet and evidence were derived from
    # today's rows and (audit H5) after today's document is public, so none of them can
    # contain a next-day game. Only night games (before 04:30 Zurich) are recorded as
    # evidence below (owner 13.11.2026).
    next_day_ledger = build_model_selection_ledger(
        (),
        build_daily_forecast_catalog(next_day_rows, (), now=current, target_date=next_target),
        now=current,
        target_date=next_target,
        limit=MAX_AUTOMATIC_CANDIDATES,
    ) if next_day_rows else []
    if next_day_ledger:
        # Stored order as before: today, football tomorrow, other sports tomorrow.
        stored_rows = document["model_candidates"]
        document["model_candidates"] = [
            *stored_rows[:next_day_insert_at], *next_day_ledger, *stored_rows[next_day_insert_at:]]
        document["next_day_search_date"] = next_target.isoformat()
        document["football_next_day"] = next_day_state
        checked_next_day_keys = {row["key"] for row in next_day_price_rows if row.get("key")}
        for row in next_day_ledger:
            key = str(row.get("key") or "")
            if key:
                document["price_check_attempts"][key] = (
                    current.isoformat() if key in checked_next_day_keys else prior_price_checks.get(key)
                )
        if not fixed_now:
            # Tomorrow's rows were modelled and priced after ``generated_at``. The
            # evidence owner takes ``decision_at`` first (forecast_evidence.py,
            # record_forecast_run and record_current_closing_quotes), so night games
            # and their later closing quotes are not rejected as future model input.
            # Today's rows were recorded before, at ``generated_at``, which stays.
            document["decision_at"] = current.isoformat()
        next_day_summary["status"] = (
            "listed_partial" if next_day_summary.get("status") == "scanned_partial" else "listed"
        )
        night_rows = _night_game_rows(next_day_ledger, next_target)
        if night_rows and (production_state or evidence_db_path is not None):
            night_summary = stage(
                "forecast_recording_night_games", _record_night_game_evidence, document, night_rows,
                evidence_db_path or ROOT / "runtime_state" / "forecast_evidence.db", next_target=next_target,
            )
            document["forecast_evidence_night_games"] = night_summary
            if night_summary["status"] == "failed":
                document["run_status"] = "degraded"
                document["operational_error_count"] += 1
    next_day_summary.update(
        candidate_count=len(next_day_ledger),
        games=len({row.get("fixture_id") for row in next_day_ledger}),
        price_checked_count=len(next_day_price_rows),
        price_status_counts=next_day_price_status_counts,
        quote_operational_error_count=len(_operational_quote_errors(next_day_quote_errors)),
    )
    if isinstance(document["sources"].get("football"), dict):
        document["sources"]["football"]["next_day"] = next_day_summary
    if football_next_day_due:
        if "live_goal_priors" in next_day_state:
            publish_live_bases(next_day_state, previous, day=next_target, now=datetime.now(timezone.utc))
            if not next_day_ledger:
                document["football_next_day"] = _live_only_football_state(next_day_state)
        stage('forecast_publication_next_day', write_state, document, state_path)
        if production_state:
            _publish_football_compounds(state_path, document['generated_at'], compound_packets, compound_quotes,
                                        now=current if fixed_now else _utc(runtime_clock()),
                                        allow_empty=compound_capture_enabled and
                                        document['sources']['football']['status'] == 'completed')
            # Tomorrow can move today's cards across a page boundary. The final
            # appearance report below only changes diagnostics, not the list.
            _record_visible_default_leads(state_path, now=current if fixed_now else None)
    else:
        publish_today()
    # A league FT list carries results, not the player-minute detail needed
    # for future availability modeling. Fill one bounded BACKGROUND batch of
    # already observed completed games, independently of priced recommendations.
    # This records fresh source facts; it never activates an unqualified effect.
    # Audit H5 (16.11.2026): it runs last, after today and tomorrow are public, and
    # its report reaches the file with one more write.
    if production_state:
        from context_sources.football_appearances import refresh_football_appearances
        try:
            app_config = config or load_app_config()
            if app_config.api_football_key:
                appearance_provider = _worker_football_provider(app_config.api_football_key, app_config.weather_key)
                document["football_context_history"] = stage('football_appearances', refresh_football_appearances,
                    appearance_provider, now=current if fixed_now else None)
            else:
                document["football_context_history"] = {"status": "missing_api_key", "requested_count": 0}
        except Exception as exc:
            document["football_context_history"] = {"status": "failed", "failure_type": type(exc).__name__}
            document["run_status"] = "degraded"
            document["operational_error_count"] += 1
        stage('forecast_publication_final', write_state, document, state_path)
    if receipt_failures:
        _log_held_receipts_failure(receipt_failures[0], 'failed_raised')
        raise receipt_failures[0]
    if compound_capture_enabled and due.due:
        # Only after today's and tomorrow's publications. No provider calls.
        _dc_btts_report(Path(state_path).parent, current if fixed_now else _utc(runtime_clock()))
        try:
            from corner_joint_review import write_review
            write_review(Path(state_path).parent, now=current if fixed_now else _utc(runtime_clock()))
        except Exception as exc:
            logging.getLogger(__name__).warning("Corner profile unavailable (%s)", type(exc).__name__)
    if away_study is not None:
        try:
            counts = away_study.publish(Path(state_path).parent,
                                        lambda: current if fixed_now else _utc(runtime_clock()))
            print(json.dumps({"diagnostic": "away_goal_shadow", **counts}), file=sys.stderr, flush=True)
        except Exception as exc:
            logging.getLogger(__name__).warning("Away study unavailable: %s", type(exc).__name__)
    if one_x_study is not None:
        try:
            one_x_study.publish(Path(state_path).parent, current if fixed_now else _utc(runtime_clock()),
                                form_comparison_pairs, football_model_rows, forecast_catalog, document)
        except Exception as exc:
            logging.getLogger(__name__).warning("1X study unavailable: %s", type(exc).__name__)
    return document


@contextmanager
def _quote_publication_lock(path):
    """One nonblocking publication owner shared by daily and scheduled CLIs."""
    lock_path = Path(path).with_name(f'.{Path(path).name}.publication.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('forecast publication already locked') from exc
        yield
    finally:
        os.close(fd)


def _require_price_worker_idle():
    import subprocess
    state = subprocess.run(['systemctl', 'show', 'betboy-wettfinder.service',
                            '--property=ActiveState', '--value'], capture_output=True, text=True, check=True).stdout.strip()
    if state not in {'inactive', 'failed'}:
        raise RuntimeError('wettfinder worker must be idle for a price-only refresh')


def _riskobet_tennis_identity(snapshot):
    """Point lookup of the frozen native origin, without loading a model."""
    import sqlite3
    from contextlib import closing
    ids = [f.factor_key.split(':', 1)[1] for f in snapshot.factors
           if f.factor_key.startswith('tennis_prediction_id:')]
    path = Path(TENNIS_DB)
    if (len(ids) != 1 or not ids[0].isascii() or not ids[0].isdigit()
            or not 0 < int(ids[0]) < 2**63 or not path.is_file()):
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as connection:
            row = connection.execute('SELECT fixture_source, provider_event_id, player_a, player_b, '
                'scheduled_start_utc FROM predictions WHERE id=?', (int(ids[0]),)).fetchone()
    except sqlite3.Error:
        return None
    if (row is None or not all(isinstance(value, str) and value.strip() for value in row)
            or row[2] == row[3] or snapshot.event_label != f'{row[2]} vs {row[3]}'
            or _parse_iso(row[4]) != snapshot.starts_at
            or snapshot.event_key != stable_event_key('tennis', row[0], row[1])):
        return None
    return row


def _riskobet_price_targets(document, snapshots, candidates, *, now):
    """Derive missing exact native targets, never new sporting candidates."""
    from riskobet_prices import football_market
    snapshot_by_id = {s.snapshot_id: s for s in snapshots}
    existing = document.get('model_candidates') or []
    old = {r.get('key'): r for r in document.get('riskobet_price_observations') or []
           if isinstance(r, dict)}
    rows = []
    for candidate in candidates:
        snapshot = snapshot_by_id.get(candidate.snapshot_id)
        if (snapshot is None or candidate.starts_at <= now
                or candidate.starts_at.astimezone(ZURICH_TZ).date() != target_search_date(now)):
            continue
        names = candidate.event_label.split(' vs ')
        if len(names) != 2 or not all(names) or names[0] == names[1]:
            continue
        key = f'price:{candidate.candidate_id}'
        if candidate.sport == 'tennis':
            if (candidate.market_key != 'match_winner' or candidate.selection_key not in {'home', 'away'}
                    or candidate.settlement_contract != 'riskobet-settlement-v1:tennis:match_winner:'+candidate.selection_key):
                continue
            identity = _riskobet_tennis_identity(snapshot)
            if identity is None:
                continue
            provider, event, player_a, player_b, start = identity
            selected = player_a if candidate.selection_key == 'home' else player_b
            if candidate.selection_label != selected:
                continue
            if any(r.get('source') == 'tennis_shadow' and r.get('fixture_source') == provider
                   and r.get('provider_event_id') == event and r.get('market_key') == 'H2H'
                   and r.get('competitor_a') == player_a and r.get('competitor_b') == player_b
                   and r.get('selected_competitor') == selected
                   and _parse_iso(r.get('scheduled_start')) == candidate.starts_at for r in existing):
                continue
            row = dict(key=key, candidate_id=key, source='tennis_shadow', sport='Tennis',
                fixture_id=None, fixture_source=provider, provider_event_id=event,
                competitor_a=player_a, competitor_b=player_b, selected_competitor=selected,
                market_key='H2H', scheduled_start=start, event_identity=candidate.event_key,
                modeled_at=snapshot.modeled_at.isoformat(), status='PRICE_REQUIRED')
            previous = old.get(key)
            quote = MarketConsensus.from_dict(previous.get('reference_quote')) if previous else None
            if quote_matches_candidate(quote, row):
                row['reference_quote'] = quote.to_dict()
            rows.append(row)
            continue
        if candidate.sport != 'football':
            continue
        ids = [f.factor_key.split(':', 1)[1] for f in snapshot.factors
               if f.factor_key.startswith('football_fixture_id:')]
        market = football_market(candidate)
        if (len(ids) != 1 or not ids[0].isascii() or not ids[0].isdigit()
                or not 0 < int(ids[0]) < 2**63 or market is None
                or candidate.event_key != stable_event_key('football', 'api-football', ids[0])):
            continue
        fixture_id = int(ids[0])
        if any(r.get('source') == 'football_challenge' and r.get('fixture_id') == fixture_id
               and r.get('market_key') == market and r.get('home_team') == names[0]
               and r.get('away_team') == names[1]
               and _parse_iso(r.get('scheduled_start')) == candidate.starts_at for r in existing):
            continue
        row = dict(key=key, candidate_id=key, source='football_challenge', sport='Fussball',
            fixture_id=fixture_id, home_team=names[0], away_team=names[1], market_key=market,
            scheduled_start=candidate.starts_at.isoformat(), event_identity=candidate.event_key,
            modeled_at=snapshot.modeled_at.isoformat(), status='PRICE_REQUIRED')
        previous = old.get(key)
        if previous:
            quote = MarketConsensus.from_dict(previous.get('reference_quote'))
            if quote_matches_candidate(quote, row):
                row['reference_quote'] = quote.to_dict()
        rows.append(row)
        if len(rows) >= MAX_SCAN_FIXTURES * 2:
            break
    return rows


def _republish_floor_candidates(document: dict[str, Any], *, now: Optional[datetime]) -> None:
    """Refill the public tips after a price refresh under the floor policy.

    Owner decision 25.10.2026 (docs/audits/2026-10-25-tipp-nachruecken.md): the
    nightly scan picks the public tips before any quote exists, and until then
    every price refresh cleared them because a release needed a fresh
    executable price; nothing returned before the next scan. Under ``floor``
    the release does not depend on price, so the scan's selection rule runs
    again on the stored model ledger: release-eligible rows of verified
    fixtures in ledger order, without those below 1.20 and without started
    games; the first three, one per event, are the public tips, and the 15K
    list keeps its playable corridor. Nothing is modelled, reordered or newly
    priced here. ``gate`` keeps the previous behaviour (cleared lists).
    """
    if not floor_only_pricing():
        return
    current = _utc(now or datetime.now(timezone.utc))
    try:
        target = date.fromisoformat(str(document.get("target_search_date")))
    except (TypeError, ValueError):
        return
    model_rows = [row for row in document.get("model_candidates") or [] if isinstance(row, dict)]
    football_state = document.get("football") if isinstance(document.get("football"), dict) else {}
    statuses = football_state.get("context_fixture_statuses")
    sources = document.get("sources") if isinstance(document.get("sources"), dict) else {}
    football_source = sources.get("football") if isinstance(sources.get("football"), dict) else {}
    tennis_source = sources.get("tennis") if isinstance(sources.get("tennis"), dict) else {}
    # The app loader rejects published rows while sources[...].operational_error_count
    # is not zero (ev_signal_sources), so the republication checks the same counter.
    football_publishable = (
        football_state.get("status") == "completed"
        and int(football_state.get("operational_error_count") or 0) == 0
        and int(football_source.get("operational_error_count") or 0) == 0
        and int(football_source.get("quote_operational_error_count") or 0) == 0
        and isinstance(statuses, dict)
    )
    tennis_publishable = (
        int(tennis_source.get("operational_error_count") or 0) == 0
        and int(tennis_source.get("quote_operational_error_count") or 0) == 0
    )
    pool: list[dict[str, Any]] = []
    for row in model_rows:
        source = row.get("source")
        if source == "football_challenge":
            if (
                not football_publishable
                or statuses.get(str(row.get("fixture_id"))) != "verified"
                or not _football_record_release_eligible(row)
                or _floor_withheld(row, now=current)
            ):
                continue
        elif source == "tennis_shadow":
            if not tennis_publishable or row.get("reference_price_status") != "PLAYABLE":
                continue
        else:
            continue
        pool.append({**row, "status": "PRICE_REQUIRED"})
    candidates = select_candidates(
        pool, now=current, target_date=target, limit=MAX_AUTOMATIC_RECOMMENDATIONS, preserve_order=True,
    )
    for row in candidates:
        row["status"] = "RECOMMENDED"
        if row.get("source") == "football_challenge":
            row["evidence_stage"] = "RELEASED"
            row["release_contract"] = AUTOMATED_FOOTBALL_RELEASE_CONTRACT
    document["candidates"] = candidates
    # The 15K ticket list keeps an observed price: a stake needs odds.
    release_list = [
        row
        for row in _ranked_candidates(pool, now=current, target_date=target, preserve_order=True)
        if row.get("source") == "football_challenge"
        and row.get("reference_price_status") == "PLAYABLE"
        and _challenge_leg_capable(row, now=current)
        and 0.58 - 1e-12 <= float(row["probability"]) <= 0.92 + 1e-12
        and float(row["conservative_probability"]) >= 0.55 - 1e-12
    ][:MAX_AUTOMATED_CHALLENGE_RELEASE_CANDIDATES]
    for row in release_list:
        row["status"] = "RECOMMENDED"
        row["evidence_stage"] = "RELEASED"
        row["release_contract"] = AUTOMATED_FOOTBALL_RELEASE_CONTRACT
    document["challenge_release_candidates"] = release_list
    for source_name, source_key in (("football", "football_challenge"), ("tennis", "tennis_shadow")):
        status = sources.get(source_name)
        if isinstance(status, dict):
            status["published_recommendation_count"] = sum(
                row.get("source") == source_key for row in candidates)
            if source_name == "football":
                status["challenge_release_candidate_count"] = len(release_list)


def _shared_football_markets(rows, selected, checks, current, next_day, per_fixture):
    """Inspect expired model prices on already requested fixtures, never schedule a request."""
    from market_consensus import WETTFINDER_FETCH_MAX_AGE

    def identity(row):
        return row.get('home_team'), row.get('away_team'), _parse_iso(row.get('scheduled_start'))

    identities = {}
    seen = {r['candidate_id'] for r in selected}
    for row in selected:
        fixture = row.get('fixture_id')
        if type(fixture) is not int or fixture <= 0 or exact_market_target(row.get('market_key')) is None:
            continue
        match = identity(row)
        if not all(match) or match[0] == match[1] or identities.setdefault(fixture, match) != match:
            identities[fixture] = None
    if not identities:
        return []
    stale = []
    for row in rows:
        fixture = row.get('fixture_id')
        if (type(fixture) is not int or identities.get(fixture) != identity(row)
                or row.get('status') not in {'MODEL_SELECTION', 'PRICE_REQUIRED'}
                or not row.get('key') or not row.get('candidate_id')
                or exact_market_target(row.get('market_key')) is None):
            continue
        checked = _parse_iso(checks.get(row['key']))
        if checked and WETTFINDER_FETCH_MAX_AGE < current - checked < SCHEDULED_PRICE_DUE_GAP:
            stale.append({**row, 'status': 'PRICE_REQUIRED'})
    extra = []
    for day in (target_search_date(current), next_day):
        if day is None:
            continue
        for row in _ranked_candidates(stale, now=current, target_date=day, preserve_order=True):
            fixture = row['fixture_id']
            if row['candidate_id'] not in seen and per_fixture[fixture] < 100:
                extra.append(row)
                seen.add(row['candidate_id'])
                per_fixture[fixture] += 1
    return extra


def _refresh_price_document(document, *, quote_sport, config, now, quote_loader=None,
                            scheduled=False, extra_rows=(), compound_packets=(), compound_quotes=None):
    """Mutate only price overlays in one unpublished snapshot."""
    from copy import deepcopy
    previous = deepcopy(document.get('model_candidates') or [])
    current = _utc(now or datetime.now(timezone.utc))
    row_source = 'tennis_shadow' if quote_sport == 'tennis' else 'football_challenge'
    rows = [r for r in document.get('model_candidates', []) if r.get('source') == row_source]
    extra_rows = list(extra_rows)
    previous.extend(deepcopy(extra_rows))
    all_rows = [*rows, *extra_rows]
    checks = document.get('price_check_attempts') or {}
    due_rows = all_rows
    shared_ids = set()
    if scheduled:
        due_rows = [r for r in all_rows if (checked := _parse_iso(checks.get(str(r.get('key') or '')))) is None
                    or current - checked >= SCHEDULED_PRICE_DUE_GAP]
    if quote_sport == 'tennis':
        selected = _tennis_price_check_candidates(
            [r for r in due_rows if r not in extra_rows], now=current, target_date=target_search_date(current),
            previous_checks=checks, min_gap=SCHEDULED_PRICE_DUE_GAP if scheduled else timedelta(0),
        )
        selected.extend(r for r in due_rows if r in extra_rows)
    else:
        def price_pool():
            return ({**r, 'status': 'PRICE_REQUIRED'} for r in due_rows if r not in extra_rows
                    if r.get('status') in {'MODEL_SELECTION', 'PRICE_REQUIRED'}
                    and exact_market_target(r.get('market_key')) is not None)
        selected = select_price_check_candidates(
            price_pool(),
            now=current, target_date=target_search_date(current), preserve_order=True,
            previous_checks=checks,
            max_fixtures=MAX_SCAN_FIXTURES, max_markets_per_fixture=100)
        # Listed next-day football rows (Folgetag) keep their 1.20 display floor current too.
        next_day = automated_next_day(document, target_search_date(current))
        if next_day is not None:
            selected.extend(select_price_check_candidates(
                price_pool(),
                now=current, target_date=next_day, preserve_order=True,
                previous_checks=checks,
                max_fixtures=MAX_SCAN_FIXTURES, max_markets_per_fixture=100))
        if scheduled:
            # Price-only targets have no probability fields by construction.
            # Share the same fixture/request bound without inventing probabilities.
            selected.extend(r for r in due_rows if r in extra_rows)
            epoch = datetime.min.replace(tzinfo=timezone.utc)
            selected.sort(key=lambda r: _parse_iso(checks.get(r['key'])) or epoch)
            limited, fixtures, per_fixture = [], set(), Counter()
            for row in selected:
                fixture = row.get('fixture_id')
                if fixture not in fixtures and len(fixtures) >= MAX_SCAN_FIXTURES:
                    continue
                if per_fixture[fixture] >= 100:
                    continue
                fixtures.add(fixture)
                per_fixture[fixture] += 1
                limited.append(row)
            shared = _shared_football_markets(rows, limited, checks, current, next_day, per_fixture)
            shared_ids = {r['candidate_id'] for r in shared}
            selected = limited + shared
    quotes, errors = {}, []
    diagnostics = {}
    football_range_price_bounds = {} if quote_sport == 'football' and floor_only_pricing() else None
    tennis_price_observations = []
    provider_status = 'configured'
    request_due = bool(selected) or (quote_sport == 'football' and not scheduled)
    if quote_loader is None and request_due:
        cfg = config or load_app_config()
        if quote_sport == 'tennis':
            provider_status = 'configured' if cfg.odds_api_key else 'missing_api_key'
            if cfg.odds_api_key:
                try:
                    quotes, errors = fetch_tennis_h2h_consensus(
                        cfg.odds_api_key, selected, now=current if now is not None else None,
                        price_observations=tennis_price_observations,
                        diagnostics=diagnostics,
                        **({'timeout': 10} if scheduled else {}),
                    )
                except Exception as exc:
                    errors = _safe_quote_loader_error(exc)
            else:
                errors = ["The-Odds-API-Key fuer Tennisquoten fehlt"]
                diagnostics.update({row['candidate_id']: dict(reason_code='REQUEST_FAILED',
                    error_type='MISSING_CREDENTIAL', checked_at=current.isoformat()) for row in selected})
        else:
            try:
                quotes, errors = fetch_football_consensus(
                    cfg.api_football_key or '', selected,
                    now=current if now is not None else None, timeout=10, diagnostics=diagnostics,
                    **_compound_quote_options(compound_packets, selected, compound_quotes, now=current,
                                              model_anchors=rows if scheduled else ()),
                    **({'range_price_bounds': football_range_price_bounds}
                       if football_range_price_bounds is not None else {}),
                    **({'deadline': monotonic()+240} if scheduled else {}))
            except Exception as exc:
                if not scheduled:
                    raise
                errors = _safe_quote_loader_error(exc)
    elif quote_loader is not None and request_due:
        try:
            quotes, errors = quote_loader(selected)
        except Exception as exc:
            if quote_sport != 'tennis':
                raise
            errors = _safe_quote_loader_error(exc)
    elif quote_loader is None:
        provider_status = 'not_requested_no_due_candidates'
    if now is None:
        current = _utc(datetime.now(timezone.utc))
    selected_by_id = {r['candidate_id']: r for r in selected}
    quotes = _bind_received_quotes(quotes, selected_by_id, diagnostics)
    attempted = [row for row in selected
                 if diagnostics.get(row.get('candidate_id'), {}).get('reason_code') != 'DEFERRED']
    if scheduled and football_range_price_bounds is not None:
        # The scheduled job changes price fields only. Carry forward the
        # unchanged, published identity if this fixture was not selected at
        # all; even a possibly partial attempt must use fresh proof or fall back.
        selected_fixtures = {row.get('fixture_id') for row in selected}
        current_identities = {row.get('key'): football_team_range_price_key(row) for row in rows}
        for row in previous:
            identity = football_team_range_price_key(row)
            if (identity is None or row.get('status') != 'MODEL_SELECTION'
                    or identity[0] in selected_fixtures or identity != current_identities.get(row.get('key'))):
                continue
            bound = valid_football_team_range_price_bound(row.get('reference_price_bound'), row, now=current)
            if bound is not None:
                football_range_price_bounds.setdefault(identity, bound)
    counts, _ = _apply_reference_quotes(all_rows, attempted, quotes, now=current, previous_rows=previous,
                                      price_evaluated_at=current, range_price_bounds=football_range_price_bounds)
    _persist_quote_diagnostics(all_rows, selected, diagnostics, now=current, errors=errors)
    # Existing releases carry execution proof for their previous quote. Do not
    # manufacture a release during this display-only operation.
    document['candidates'] = [r for r in document.get('candidates', []) if r.get('source') != row_source]
    if quote_sport == 'football':
        document['challenge_release_candidates'] = [r for r in document.get('challenge_release_candidates', [])
                                                    if r.get('source') != row_source]
    for row in attempted:
        if row['candidate_id'] in shared_ids:
            continue  # The scheduled request clock belongs to the original targets.
        document.setdefault('price_check_attempts', {})[row['key']] = current.isoformat()
    # RisikoBet uses a different event label for the same API-Football fixture.
    fixture_keys = {(r.get('fixture_id') if quote_sport == 'football' else None)
                    or r.get('event_identity') or r.get('fixture_id') or r['key'] for r in attempted}
    summary = dict(updated_at=current.isoformat(), fixtures=len(fixture_keys),
                   checked=len(attempted), quotes=len(quotes), errors=len(errors), status_counts=counts)
    if len(attempted) != len(selected):
        summary['deferred'] = len(selected)-len(attempted)
    if shared_ids:
        summary['shared_markets'] = sum(r['candidate_id'] in shared_ids for r in attempted)
        summary['shared_quotes'] = len(shared_ids.intersection(quotes))
    if scheduled:
        summary['operational_errors'] = len(_operational_quote_errors(errors))
    if quote_sport == 'tennis':
        document['tennis_price_observations'] = merge_tennis_price_observations(
            document.get('tennis_price_observations'), tennis_price_observations,
            selected, now=current,
        )
        summary['sport'] = quote_sport
        summary['operational_errors'] = len(_operational_quote_errors(errors))
        document['bookmaker_data_used'] = bool(document.get('bookmaker_data_used') or quotes)
    document['price_only_refresh'] = summary
    source = document.setdefault('sources', {}).setdefault(quote_sport, {})
    source.update(price_checked_count=len(attempted), price_fixture_count=summary['fixtures'],
                  reference_quote_count=len(quotes), price_status_counts=counts,
                  published_recommendation_count=0,
                  # Budget protection and missing market coverage are not operational
                  # failures (same filter as the scan and the tennis refresh, 25.10.2026).
                  quote_operational_error_count=len(_operational_quote_errors(errors)))
    if quote_sport == 'football':
        source['challenge_release_candidate_count'] = 0
    if quote_sport == 'tennis':
        source.update(price_provider_status=provider_status, quote_errors=errors[:10],
                      quote_operational_error_count=len(_operational_quote_errors(errors)))
    if not scheduled:
        # Owner 25.10.2026: under the floor policy the public tips follow the
        # refreshed prices instead of waiting for the next nightly scan.
        _republish_floor_candidates(document, now=current)
    return summary


def _refresh_scheduled_prices(document, *, path, config, now, compound_packets=(), compound_quotes=None,
                              nhl_revisions=None):
    """Observe stored fixtures; only an intervening NHL final revises a forecast."""
    current = _utc(now or datetime.now(timezone.utc))
    cfg = config or load_app_config()
    snapshots, candidates = (), ()
    risk_path = path.parent / 'riskobet_latest.json'
    risk_status = 'not_available'
    if risk_path.is_file():
        try:
            if risk_path.stat().st_size > 20_000_000:
                raise ValueError('bounded risk artifact exceeded')
            run = run_from_dict(json.loads(risk_path.read_text(encoding='utf-8')))
            snapshots, candidates = run.snapshots, run.candidates
            risk_status = 'reused_stored_model'
        except (OSError, ValueError, KeyError, TypeError):
            risk_status = 'invalid_stored_identity'
    extras = _riskobet_price_targets(document, snapshots, candidates, now=current)
    from riskobet_prices import _attempt_row_matches
    risk_diagnostics = {}
    for candidate in candidates:
        if candidate.sport not in {'football', 'tennis'} or candidate.starts_at <= current:
            continue
        matching = [*document.get('model_candidates', []), *extras]
        if not any(_attempt_row_matches(candidate, row) for row in matching):
            risk_diagnostics[candidate.candidate_id] = {'reason_code': 'UNSUPPORTED'}
    document['riskobet_price_diagnostics'] = risk_diagnostics
    summaries = {}
    for sport in ('football', 'tennis'):
        summaries[sport] = _refresh_price_document(document, quote_sport=sport, config=cfg,
            now=now, scheduled=True, extra_rows=[r for r in extras
                if r['source'] == ('football_challenge' if sport == 'football' else 'tennis_shadow')],
            **({'compound_packets': compound_packets, 'compound_quotes': compound_quotes}
               if sport == 'football' and (compound_packets or isinstance(compound_quotes, CompoundQuotes)) else {}))
    document['candidates'] = []
    document['challenge_release_candidates'] = []
    document['riskobet_price_observations'] = extras
    from team_sport_prices import (
        attach_cached_team_prices, quarantine_native_hockey_price_conflicts,
        refresh_team_sport_prices, snapshot_price_rows,
    )
    from esports_prices import refresh_esports_prices, snapshot_price_rows as esports_rows, attach_cached_esports_prices
    team_rows = [r for r in document.get('model_candidates', [])
                 if str(r.get('sport') or '').casefold() in {'basketball', 'eishockey', 'ice_hockey'}]
    team_rows.extend(snapshot_price_rows(snapshots))
    esports_model_rows = [r for r in document.get('model_candidates', []) if r.get('source') == 'esports_shadow']
    esports_targets = [*esports_model_rows, *esports_rows(snapshots)]
    nhl_pages = []
    for sport, target_rows, key, refresh, attach, cache_name in (
        ('team_sports', team_rows, cfg.api_football_key, refresh_team_sport_prices,
         attach_cached_team_prices, 'team_sport_quotes.json'),
        ('esports', esports_targets, cfg.oddspapi_key, refresh_esports_prices,
         attach_cached_esports_prices, 'esports_quotes.json'),
    ):
        summary = {'status': 'not_requested_no_due_candidates', 'quotes': 0}
        provider_now = _utc(now or datetime.now(timezone.utc))
        target_rows = [row for row in target_rows if (start := _parse_iso(row.get('scheduled_start'))) is not None
                       and provider_now < start <= provider_now+timedelta(days=3)]
        if target_rows:
            attempt_key = 'prices:'+sport
            previous_attempt = _parse_iso(document.get('price_check_attempts', {}).get(attempt_key))
            cooldown = previous_attempt is not None and current-previous_attempt < SCHEDULED_PRICE_DUE_GAP
            if cooldown:
                summary = {'status': 'not_due' if key else 'missing_key', 'quotes': 0}
            elif key:
                try:
                    kwargs = dict(api_key=key, path=path.parent/cache_name, now=now)
                    if sport == 'team_sports':
                        # The per-game clock must honour the same jitter as the scheduled worker.
                        kwargs['min_gap'] = SCHEDULED_PRICE_DUE_GAP
                        kwargs['capture_periods'] = True
                        if any(r.get('fixture_source') == 'NHL' for r in target_rows):
                            kwargs['nhl_pages'] = nhl_pages
                            if document.get("nhl_regulation_v1"):
                                kwargs['nhl_regulation'] = document["nhl_regulation_v1"]
                    summary = refresh(target_rows, **kwargs) if sport == 'team_sports' else refresh(**kwargs)
                except APIBudgetError as exc:
                    # Owner 25.10.2026 (Gesamtaudit D2): a spent budget is a deferral, not a failure.
                    summary = {'status': 'budget_deferred', 'error_type': type(exc).__name__, 'quotes': 0}
                except Exception as exc:
                    summary = {'status': 'failed', 'error_type': type(exc).__name__}
                document.setdefault('price_check_attempts', {})[attempt_key] = _utc(now or datetime.now(timezone.utc)).isoformat()
            else:
                summary = {'status': 'missing_key', 'quotes': 0}
                document.setdefault('price_check_attempts', {})[attempt_key] = current.isoformat()
            if sport == 'team_sports' and (cooldown or not key):
                # Fixture identity changes are not rate-limited provider work.
                try:
                    n = quarantine_native_hockey_price_conflicts(target_rows, now=provider_now,
                        path=path.parent/cache_name)
                    if n:
                        summary['identity_gaps'] = ['ice_hockey:conflicting_origin_identity'] * n
                except OSError as exc:
                    summary['status'] = 'unavailable'
                    summary['error_type'] = type(exc).__name__
            completed = _utc(now or datetime.now(timezone.utc))
            if sport == 'team_sports' and nhl_pages:
                from nhl_refresh import update
                try:
                    count = update(document['model_candidates'], nhl_pages,
                                   path.parent/'sports_completed_history.db', now=completed,
                                   comparison=summary.setdefault('nhl_comparison', {}), revised_rows=nhl_revisions)
                except Exception as exc:
                    summary['nhl_update_error'] = type(exc).__name__
                else:
                    summary['nhl_updated'] = count
                    if count:
                        target_rows = [r for r in document['model_candidates'] if r.get('fixture_source') == 'NHL'
                                       and _parse_iso(r.get('scheduled_start')) > completed] + [
                            r for r in target_rows if r.get('fixture_source') != 'NHL']
            for row, priced in zip(target_rows, attach(target_rows, now=completed, path=path.parent/cache_name)):
                for field in tuple(row):
                    if field.startswith('reference_quote_'):
                        row.pop(field)
                row.update(reference_quote=priced.get('reference_quote'),
                           reference_price_status=priced.get('reference_price_status', 'UNAVAILABLE'))
                # A playable E-sport price carries its execution fields (25.10.2026).
                row.update({key: value for key, value in priced.items() if key.startswith('reference_quote_')})
                if priced.get('reference_quote') is not None:
                    row['reference_price_evaluated_at'] = completed.isoformat()
                else:
                    row.pop('reference_price_evaluated_at', None)
            error_count = (summary.get('errors', 0) if isinstance(summary.get('errors', 0), int)
                           else len(summary.get('errors', [])))
            summary['operational_errors'] = max(error_count, int(summary.get('status') in
                {'failed', 'unavailable', 'missing_key', 'partial'}))
        summaries[sport] = summary
    # Owner 25.10.2026: under the floor policy the public tips and the 15K list
    # follow the refreshed prices (same selection rule as the nightly scan).
    _republish_floor_candidates(document, now=current)

    def _operational(summary):
        return summary.get('operational_errors',
                           int(summary.get('status') in {'failed', 'unavailable', 'missing_key', 'partial'}))

    # Owner 25.10.2026 (Gesamtaudit D2): only the football/tennis core decides the
    # exit code (and the failure alert); team sports and e-sports report their
    # own operational errors beside it.
    result = dict(sport='all', updated_at=_utc(now or datetime.now(timezone.utc)).isoformat(),
        checked=sum(s.get('checked', 0) for s in summaries.values()),
        fixtures=sum(s.get('fixtures', s.get('checked', 0)) for s in summaries.values()),
        quotes=sum(s.get('quotes', 0) for s in summaries.values()),
        errors=sum(s.get('errors', 0) if isinstance(s.get('errors', 0), int) else len(s.get('errors', []))
                   for s in summaries.values()),
        operational_errors=sum(_operational(s) for name, s in summaries.items() if name in {'football', 'tennis'}),
        side_operational_errors=sum(_operational(s) for name, s in summaries.items()
                                    if name not in {'football', 'tennis'}),
        budget_deferred=sum(len(s.get('budget_deferred') or []) + int(s.get('status') == 'budget_deferred')
                            for s in summaries.values()),
        sources=summaries, riskobet_status=risk_status)
    document['price_only_refresh'] = result
    return result


def _settle_forecast_evidence(evidence_path, *, config=None, now=None, runner=None, production=False):
    """Collect real results of started forecasts (nightly run and every quotes run).

    The already budgeted native final-detail response also owns the actual
    player-minute/lineup history, so it is received inside the football
    capture worker. No additional requests, inferred minutes or backdated data.
    """
    from forecast_evidence_settlement import run_forecast_evidence_settlements
    settle = runner or run_forecast_evidence_settlements
    provider = None
    if production:
        app_config = config or load_app_config()
        provider = _worker_football_provider(app_config.api_football_key or "", app_config.weather_key)
    with (capture_football_worker(provider) if provider is not None else nullcontext()) as result_capture:
        summary = settle(db_path=evidence_path, football_provider=provider, now=now,
                         tennis_db_path=TENNIS_DB, esports_db_path=ESPORTS_DB,
                         **({"form_comparison_path": Path(evidence_path).with_name(_FORM_COMPARISON_DB),
                             "collect_nhl": now is None and bool(os.getenv("INVOCATION_ID"))}
                            if production and runner is None else {}))
    if result_capture is not None:
        summary.update(capture_report_fields({"context_capture": result_capture.report()}))
    return summary


def _quotes_run_settlement(evidence_path, *, config, now, runner, production):
    """Results between nightly runs (10.11.2026): compact, never part of the snapshot.

    Unresolved results are data status, as in the nightly run; only a crash
    counts as an operational error of the quotes unit.
    """
    try:
        full = _settle_forecast_evidence(evidence_path, config=config, now=now, runner=runner,
                                         production=production)
    except Exception as exc:
        return {'status': 'failed', 'error_type': type(exc).__name__}
    compact = {'status': 'completed', **{key: int(full.get(key) or 0) for key in (
        'due_forecasts', 'checked_events', 'terminal_results', 'unresolved_forecasts', 'operational_error_count')}}
    compact['diagnostics'] = dict(Counter(str(item) for item in full.get('errors') or ()))
    if full.get('nhl_finals'):
        compact['nhl_finals'] = full['nhl_finals']
    if full.get('superseded_esports'):
        compact['superseded_esports'] = full['superseded_esports']
    capture = full.get('context_capture')
    if isinstance(capture, Mapping):
        compact['context_capture'] = {'status': capture.get('status'),
                                      'receipts': len(capture.get('receipt_refs') or ())}
    return compact


def _publication_digest(path):
    from hashlib import file_digest
    with Path(path).open('rb') as state:
        return file_digest(state, 'sha256').digest()


@contextmanager
def _chain_after_side_sports(path, enabled):
    """Yield a one-shot finisher. Enter and leave under the core publication lock."""
    if not enabled:
        yield None
        return
    from tip_publication import defer_chain_trial

    def finish():
        decision = pending.decision
        if decision is None:
            return {'status': pending.status} if pending.status else None
        pending.decision = None
        try:
            # A different producer may have written during the independent jobs.
            with _quote_publication_lock(path):
                if digest is not None and _publication_digest(path) == digest:
                    now = datetime.now(timezone.utc)
                    if now >= decision.published and target_search_date(now) == target_search_date(decision.published):
                        return decision.record(now)
        except Exception as exc:
            logging.getLogger(__name__).warning('Chain decision unavailable: %s', type(exc).__name__)
        return {'status': 'unavailable'}

    with defer_chain_trial() as pending:
        yield finish
    digest = None
    if pending.decision is not None:
        try:
            digest = _publication_digest(path)
        except OSError:
            pass  # The pending comparison will be unavailable, never guessed.


def _record_visible_default_leads(path, *, now=None):
    """Record the newly offered page after a durable write; never interrupt settlement."""
    try:
        from tip_publication import record_default_lead_publication
        receipt = record_default_lead_publication(path, as_of=now)
        known = {'recorded', 'unchanged', 'overnight', 'source_unavailable'}
        if receipt.get('status') in known and not receipt.get('skipped_tips'):
            return {key: receipt[key] for key in ('status', 'price_followup', 'chain_trial') if key in receipt}
    except Exception as exc:
        logging.getLogger(__name__).warning('Default lead receipt unavailable: %s', type(exc).__name__)
        return {'status': 'unavailable'}
    logging.getLogger(__name__).warning('Default lead receipt incomplete after publication')
    result = {'status': 'unavailable'}
    for key in ('price_followup', 'chain_trial'):
        if key in receipt:
            result[key] = receipt[key]
    return result


def refresh_prices_only(*, state_path=STATE_PATH, config=None, now=None, quote_loader=None,
                        quote_sport="football", evidence_db_path=None, evidence_settlement_runner=None):
    """Bounded refresh under the publication lock, with NHL final revisions in all-sport mode."""
    started = monotonic()
    if quote_sport not in {'football', 'tennis', 'all'}:
        raise ValueError('unsupported quote sport')
    path = Path(state_path)
    canonical = _same_artifact_path(path, STATE_PATH)
    retry_handball = (canonical and quote_sport == 'all' and os.getenv('BETBOY_HANDBALL_PILOT') == '1'
                      and all(value is None for value in (config, now, quote_loader, evidence_db_path,
                                                         evidence_settlement_runner)))
    with (_quote_publication_lock(path) if canonical or quote_sport == 'all' else nullcontext()), \
            _chain_after_side_sports(path, retry_handball) as finish_trial:
        if canonical:
            _require_price_worker_idle()
        original = path.read_bytes()
        document = json.loads(original)
        compound_packets, compound_quotes = (), {}
        if canonical and quote_sport in {'all', 'football'} and quote_loader is None:
            from football_compound_publication import FILENAME, load_football_compounds
            if quote_sport == 'all':
                compound_quotes = CompoundQuotes()
            compound_packets = tuple(load_football_compounds(
                path.with_name(FILENAME), document.get('generated_at'), now=_utc(now or datetime.now(timezone.utc))
            ).values())
        compound_options = ({'compound_packets': compound_packets, 'compound_quotes': compound_quotes}
                            if compound_packets or isinstance(compound_quotes, CompoundQuotes) else {})
        nhl_revisions = []
        if quote_sport == 'all':
            summary = _refresh_scheduled_prices(document, path=path, config=config, now=now,
                                                nhl_revisions=nhl_revisions, **compound_options)
        else:
            summary = _refresh_price_document(document, quote_sport=quote_sport, config=config,
                now=now, quote_loader=quote_loader, **compound_options)
        if canonical:
            _require_price_worker_idle()
        if path.read_bytes() != original:
            raise RuntimeError('snapshot changed during price refresh; nothing published')
        if canonical or evidence_db_path is not None:
            from forecast_evidence import record_current_closing_quotes
            db_path = evidence_db_path or ROOT / 'runtime_state' / 'forecast_evidence.db'
            if nhl_revisions:
                # Unlike a pure price change, a fresh NHL fit is a new decision.
                # Seal its two sides before publication, never backdate to the nightly run.
                from forecast_evidence import record_forecast_run
                first = nhl_revisions[0]
                evidence = record_forecast_run({
                    'decision_at': first['modeled_at'], 'model_candidates': nhl_revisions,
                    'selection_policy_version': first['policy_version'],
                }, db_path, first['model_version'])
                if evidence['rejected'] or evidence['recorded'] != len(nhl_revisions):
                    raise RuntimeError('incomplete NHL revision evidence; nothing published')
                summary['nhl_revision_rows'] = evidence['recorded']
            try:
                summary['closing_evidence'] = record_current_closing_quotes(
                    document, db_path=db_path,
                    model_version=CHALLENGE_PREDICTION_VERSION)
            except Exception as exc:
                summary['closing_evidence'] = {'status': 'failed', 'error_type': type(exc).__name__}
                summary['operational_errors'] = int(summary.get('operational_errors', summary.get('errors', 0))) + 1
        write_state(document, path)
        if compound_quotes:
            _publish_football_compounds(path, document['generated_at'], compound_packets, compound_quotes,
                                        now=_utc(now or datetime.now(timezone.utc)))
        elif isinstance(compound_quotes, CompoundQuotes) and (
                compound_quotes.special_football or compound_quotes.corner_batches):
            _publish_special_football_prices(path, compound_quotes, now=_utc(now or datetime.now(timezone.utc)))
        # Still under the publication lock, so the nightly run cannot overlap.
        if canonical:
            summary['lead_receipt'] = _record_visible_default_leads(path, now=now)
        if canonical or evidence_settlement_runner is not None:
            summary['evidence_settlement'] = _quotes_run_settlement(
                evidence_db_path or ROOT / 'runtime_state' / 'forecast_evidence.db', config=config,
                now=now, runner=evidence_settlement_runner, production=canonical)
            if summary['evidence_settlement']['status'] == 'failed':
                summary['operational_errors'] = int(summary.get('operational_errors', summary.get('errors', 0))) + 1
    # Handball has its own publication lock. Only the real all-sport schedule
    # may retry its saved games, after the core publication is already durable.
    if retry_handball:
        if monotonic() - started > 10 * 60 + 45:  # 12-minute quote unit; bounded worker takes up to 55s.
            summary['handball_prices'] = {'status': 'skipped_service_deadline'}
        else:
            try:
                from handball_pilot import scheduled_handball_price_refresh

                summary['handball_prices'] = scheduled_handball_price_refresh()
            except Exception as exc:
                summary['handball_prices'] = {'status': 'unavailable', 'error_type': type(exc).__name__}
        trial = finish_trial()
        if trial is not None:
            summary['lead_receipt']['chain_trial'] = trial
    return summary


def _report_disk_headroom() -> bool:
    """Check the runtime volume after each quotes run (Audit 25.10.2026 D6).

    A low headroom fails the unit, so the OnFailure alert carries the printed
    line; a failing measurement never does.
    """
    from runtime_disk_guard import guard_runtime_disk
    problem = guard_runtime_disk()
    if problem:
        print(problem)
    return problem is not None


def _scheduled_nhl_reports(args, process_started):
    """Only the two regular systemd invocations, after their primary work."""
    if (not os.getenv("INVOCATION_ID") or args.force_football
            or (args.quotes_only and args.quote_sport != "all")
            or not _same_artifact_path(Path(args.state_path), STATE_PATH)):
        return None
    try:
        from nhl_feed import scheduled

        # The existing units have 12 and 60 minutes respectively.
        deadline = process_started + (650 if args.quotes_only else 3480)
        return scheduled(STATE_PATH.parent, deadline)
    except Exception as exc:
        return {"status": "unavailable", "error_type": type(exc).__name__}


def _dc_btts_report(folder, now, *, quotes_only=False):
    try:
        from dc_btts_review import DB, write_review
        if quotes_only and not (folder / DB).exists():
            return {"paired": 0, "settled": 0}
        report = write_review(folder, now=now)
        return {key: report[key] for key in ("paired", "settled")}
    except Exception as exc:
        logging.getLogger(__name__).warning("DC BTTS review failed: %s", type(exc).__name__)
        return {"status": "unavailable", "error_type": type(exc).__name__}


def main(argv: Optional[list[str]] = None) -> int:
    process_started = monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force-football", action="store_true")
    parser.add_argument('--quotes-only', action='store_true')
    parser.add_argument('--quote-sport', choices=('football', 'tennis', 'all'), default='football')
    parser.add_argument("--state-path", default=str(STATE_PATH))
    args = parser.parse_args(argv)
    if args.quote_sport != 'football' and not args.quotes_only:
        parser.error('--quote-sport requires --quotes-only')
    if args.quotes_only:
        try:
            summary = refresh_prices_only(state_path=args.state_path, quote_sport=args.quote_sport)
        except Exception as exc:
            print(json.dumps({'status':'error', 'error_type':type(exc).__name__}))
            return 1
        reports = _scheduled_nhl_reports(args, process_started) if argv is None else None
        if reports is not None:
            summary["nhl_personnel"] = reports
        if (argv is None and os.getenv("INVOCATION_ID") and args.quote_sport == "all"
                and not args.force_football and _same_artifact_path(args.state_path, STATE_PATH)):
            # Only after settlement. Protect the 12-minute service window.
            if monotonic() - process_started >= 650:
                summary["football_compound_review"] = {"status": "skipped_service_deadline"}
            else:
                try:
                    from football_compound_offers import review_under45
                    # First full Swiss day after release. Do not credit earlier forecasts.
                    since = datetime(2026, 12, 27, 23, tzinfo=timezone.utc)
                    summary["football_compound_review"] = {
                        "since": since.isoformat(),
                        "by_market": review_under45(STATE_PATH.parent, since=since),
                    }
                except Exception as exc:
                    summary["football_compound_review"] = {"status": "unavailable", "error_type": type(exc).__name__}
            if monotonic() - process_started < 650:
                try:
                    from corner_joint_review import review as corner_review
                    report = corner_review(STATE_PATH.parent, now=datetime.now(timezone.utc))
                    summary['corner_joint_review'] = {k: v for k, v in report.items()
                                                      if k not in ('markets', 'observed_titles')}
                except Exception as exc:
                    summary['corner_joint_review'] = {'status': 'unavailable', 'error_type': type(exc).__name__}
            if monotonic() - process_started < 650:
                summary["dc_btts_review"] = _dc_btts_report(STATE_PATH.parent, datetime.now(timezone.utc),
                                                           quotes_only=True)
            if monotonic() - process_started < 650:
                try:
                    from nhl_market_review import report as nhl_review
                    review = nhl_review(STATE_PATH.parent, datetime.now(timezone.utc))
                    # Keep the journal compact. The offline report also has
                    # each native line without the favourite/other grouping.
                    review.pop("lines")
                    summary["nhl_lines_review"] = review
                except Exception as exc:
                    summary["nhl_lines_review"] = {"status": "unavailable", "error_type": type(exc).__name__}
        print(json.dumps(summary))
        disk_low = _report_disk_headroom()
        return 0 if not summary.get('operational_errors', summary['errors']) and not disk_low else 1
    try:
        regular = not args.force_football and _same_artifact_path(args.state_path, STATE_PATH)
        with _quote_publication_lock(args.state_path), _chain_after_side_sports(args.state_path, regular) as finish_trial:
            document = run_wettfinder(
                state_path=args.state_path,
                force_football=args.force_football,
            )
    except Exception as exc:
        print(
            json.dumps(
                {"status": "error", "error": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=True,
            )
        )
        return 1
    handball = None
    # A returned run can be degraded by an unrelated sport or settlement.
    # The core lock is released, and Handball has its own lock and API budget.
    if (os.getenv('BETBOY_HANDBALL_PILOT') == '1' and not args.force_football
            and _same_artifact_path(Path(args.state_path), STATE_PATH)):
        # The normal service has a 60-minute wall budget; leave ample margin.
        if monotonic() - process_started > 55 * 60:
            handball = {'status': 'skipped_service_deadline'}
        else:
            try:
                from handball_pilot import scheduled_handball_pilot

                handball = scheduled_handball_pilot(canonical=True, forced=False)
            except Exception as exc:
                handball = {'status': 'unavailable', 'error_type': type(exc).__name__}
    reports = _scheduled_nhl_reports(args, process_started) if argv is None else None
    volleyball = None
    market_research = None
    # Only the unmodified daily service command, after the existing jobs.
    daily_service = (argv is None and os.getenv("INVOCATION_ID") and not args.force_football
                     and _same_artifact_path(args.state_path, ROOT / "runtime_state" / "wettfinder_latest.json"))
    if daily_service:
        if monotonic() - process_started > 55 * 60:
            volleyball = {"status": "skipped_service_deadline"}
        else:
            try:
                from volleyball_daily import scheduled_volleyball

                volleyball = scheduled_volleyball()
            except Exception as exc:
                volleyball = {"status": "unavailable", "error_type": type(exc).__name__}
    trial = finish_trial() if finish_trial else None
    if daily_service and len(sys.argv) == 1:
        try:
            from scripts.market_lab.daily import scheduled

            market_research = scheduled(process_started + 58 * 60)
        except Exception as exc:
            market_research = {"status": "unavailable", "error_type": type(exc).__name__}
    print(
        json.dumps(
            {
                "status": document.get("run_status", "degraded"),
                "generated_at": document["generated_at"],
                "candidate_count": len(document["candidates"]),
                "model_candidate_count": len(document["model_candidates"]),
                "football_status": document["sources"]["football"]["status"],
                "football_due_reason": document["sources"]["football"]["due_reason"],
                "football_context_status": document["sources"]["football"][
                    "context_status"
                ],
                "football_discovery_scope": document["sources"]["football"][
                    "discovery_scope"
                ],
                "bookmaker_data_used": document["bookmaker_data_used"],
                "nhl_comparison": (document.get("nhl_context_capture") or {}).get("comparison", {}),
                **({"nhl_personnel": reports} if reports is not None else {}),
                **({"handball_pilot": handball} if handball is not None else {}),
                **({"volleyball": volleyball} if volleyball is not None else {}),
                **({"lead_receipt": {"chain_trial": trial}} if trial is not None else {}),
                **({"market_research": market_research} if market_research is not None else {}),
            },
            ensure_ascii=True,
        )
    )
    return 0 if int(document.get("operational_error_count") or 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
