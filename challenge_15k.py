"""Responsive 15K challenge workspace with strict model and price gates."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace as dataclass_replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import time
from typing import Any, Optional

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

import scan_jobs

from account_identity import storage_scope
from bet_finder_ui import (
    coherent_consumer_forecasts,
    group_consumer_markets_by_fixture,
    merge_consumer_forecast_catalog,
    partition_consumer_featured_forecasts,
    partition_consumer_forecasts,
)
from forecast_compact import football_injury_fact
from api_budget import (
    APIBudgetError,
    APIBudgetExceeded,
    APIBudgetPriority,
    api_football_get,
)
from challenge_engine import (
    PRODUCTION_GOAL_MODEL,
    CANDIDATE_PROFILE_CHALLENGE,
    CANDIDATE_PROFILE_WETTFINDER,
    CHALLENGE_MODEL_CONTRACT_SIGNATURE,
    CHALLENGE_PREDICTION_VERSION,
    CHALLENGE_MARKET_CATALOG_SIGNATURE,
    ChallengeCandidate,
    COUNT_MARKET_KINDS,
    MARKET_BY_KEY,
    MIN_CHALLENGE_LEG_ODDS,
    MARKET_SPECS,
    MAX_CHALLENGE_STAKE_FRACTION,
    MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST,
    MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED,
    MODEL_SCOPE_SAME_COMPETITION,
    MODEL_SCOPE_SENIOR_NATIONAL,
    MIN_LEG_EXPECTED_ROI,
    QuotedTicket,
    TARGET_ODDS_MAX,
    TARGET_ODDS_MIN,
    USER_RECORDED_QUOTE_SOURCE,
    UNVALIDATED_TRANSFER_REASON,
    MarketSpec,
    ValidationMetrics,
    apply_candidate_context,
    build_fixture_candidates,
    build_market_model_artifact,
    candidate_is_forecast_credible,
    candidate_is_15k_model_eligible,
    candidate_is_credible,
    candidate_selection_rank,
    challenge_stake_cap,
    consecutive_wins_to_target,
    extract_lineup_display,
    fixture_market_probabilities,
    market_outcome,
    market_is_basic_forecast,
    market_specs,
    select_basis_forecasts,
    select_forecast_shortlist,
    select_quoted_ticket,
    select_shortlist,
    select_wettfinder_catalog,
    risk_managed_ticket_stake,
    ticket_stake,
    ticket_stake_passes_log_growth_gate,
    ticket_stress_probability,
)
from challenge_model_cache import load_model_artifact, save_model_artifact
from cross_league_fdr import apply_cross_league_fdr
from challenge_store import ChallengeLedger, SETTLEMENT_RULE_VERSION
from config_loader import load_app_config
from quote_publication import publication_allowed, publication_quote, latest_reference_quotes, quote_receipt, read_shared_quote_rows
from date_context import ZURICH_TIMEZONE, german_day_label, zurich_today
from ui_components import (
    milestone_bar_html,
    scan_progress_fragment,
)
from football_data_history import fetch_history as fetch_stat_history
from football_data_history import _normalized_team_name, _pseudo_team_id
from football_data_history import merge_api_tail
from football_coverage_cache import load_coverage, remember_coverage
from football_league_strength import league_strength_annotation
from league_catalog import ALTERNATIVE_MARKET_LEAGUES, LEAGUE_BY_ID
from market_consensus import (
    quote_below_publication_floor,
    MarketConsensus,
    challenge_quote_matches_candidate,
    deserialize_consensus_map,
    exact_market_target,
    floor_only_pricing,
    reference_price_status,
    wettfinder_consensus,
    wettfinder_reference_price_status,
)
from riskobet_candidates import football_risk_source_pool
from season_utils import current_season_start_year_for_id
from xg_backfill import annotate_history as annotate_history_xg


CHALLENGE_SNAPSHOT_VERSION = 21
CHALLENGE_WORKSPACE_VERSION = 11
CHALLENGE_TIMEZONE = ZURICH_TIMEZONE
DEFAULT_CHALLENGE_LEAGUES = (78, 39, 140, 135, 61)  # xG-validierte Top-5-Ligen
# Do not offer a cosmetic sport filter. A 15K sport appears here only after it
# has the same leakage-free validation, executable-price evidence and
# settlement contract as football.
CHALLENGE_SPORT_OPTIONS = ("Fußball",)
CHALLENGE_ENABLED_SPORTS = ("Fußball",)
API_TAIL_DAYS = 7  # Frische-Tail: API-FT-Ergebnisse über die CSV-Historie legen
MAX_HISTORY_GAMES = 1200  # bounded, continuous current-plus-previous-season window
MAX_CONTEXT_FIXTURES = 20
MAX_DISCOVERY_MARKETS_PER_FIXTURE = 8
MAX_PRICE_CHECK_FIXTURES = 10
MAX_PUBLIC_FORECASTS = 15
# Owner decision 03.11.2026: the 15K page lists at most five games; the internal shortlist
# and context bounds above are unchanged (docs/audits/2026-11-03-15k-liste-5.md).
CHALLENGE_PAGE_MAX_GAMES = 5
MAX_BASIC_FORECASTS = 10
MAX_FEATURED_FORECASTS = 3
# Safety-Ventil, kein Modell-Limit: Alle gültigen Provider-Fixtures der
# gewählten Ligen werden modelliert. Die zusätzlichen Pflichtkontext-Checks
# bleiben über MAX_CONTEXT_FIXTURES gedeckelt.
MAX_SCAN_FIXTURES = 1200
MAX_SCAN_HORIZON_DAYS = 14
WEATHER_CONTEXT_HORIZON_DAYS = 5
CHALLENGE_MODEL_MAX_AGE_MINUTES = 24 * 60
XG_MAX_NEW_CALLS_PER_SCAN = 12
CONTINENTAL_LEAGUE_IDS = frozenset({2, 3, 848})
DOMESTIC_HISTORY_LAST_FIXTURES = 60
NATIONAL_TEAM_HISTORY_DAYS = 730
# One competition-season request covers every national team in that pool.  The
# former team-by-team loop was expensive and left walk-forward validation with
# only the teams scheduled on the search date, not an independent population.
NATIONAL_HISTORY_LEAGUES = (5, 32, 10, 1)
NATIONAL_COMPETITIONS = frozenset({
    "uefa nations league",
    "world cup",
    "euro championship",
    "friendlies",
})
# Auto-Nachprüfung: Die App wartet selbst auf frischen Pflichtkontext
# (Ausfälle und Wetter; H2H ergänzend), statt dass der Nutzer den ganzen Tag
# manuell neu scannt. Aufstellungen werden später nur zur Anzeige ergänzt.
# Läuft nur, solange die Seite offen ist und noch kein Kandidat freigegeben wurde.
AUTO_RECHECK_WINDOW_MINUTES = 80
AUTO_RECHECK_MIN_GAP_MINUTES = 12
AUTO_RECHECK_POLL_SECONDS = 180
MAX_AUTO_RECHECK_LEAGUES = 12

MARKET_KIND_LABELS = {
    "result": "Endergebnis",
    "double_chance": "Doppelte Chance",
    "btts": "Beide Teams treffen",
    "total": "Gesamttore",
    "total_range": "Gesamttore 1-3 / 1-4 / 2-4",
    "team_total": "Teamtore",
    "team_range": "Teamtore 1-3 / 1-4 / 2-4",
    "result_total": "Resultat & Tore",
    "mixed_or": "Gemischte Chance",
    "corner_total": "Eckbälle gesamt",
    "team_corners": "Team-Eckbälle",
    "yellow_total": "Gelbe Karten gesamt",
    "team_yellow": "Team-Karten",
}
MARKET_KIND_DETAILS = {
    "result": "1 / X / 2",
    "double_chance": "1X / X2 / 12",
    "btts": "Ja / Nein",
    "total": "Über / Unter 0,5 bis 4,5",
    "total_range": "insgesamt 1-3, 1-4 oder 2-4 Tore",
    "team_total": "je Team Über / Unter 0,5 bis 2,5",
    "team_range": "je Team 1-3, 1-4 oder 2-4 Tore",
    "result_total": "1X & U3,5 / X2 & U3,5 / 12 & Ü1,5",
    "mixed_or": "BTTS / Heimsieg / Auswärtssieg ODER Ü2,5",
    "corner_total": "Über / Unter 5,5 bis 11,5",
    "team_corners": "je Team Über / Unter 2,5 bis 5,5",
    "yellow_total": "Über / Unter 1,5 bis 4,5",
    "team_yellow": "je Team Über / Unter 0,5 bis 2,5",
}


# Explicitly bump this value only when probability, validation or calibration
# semantics change. Context-only policy edits must not invalidate the costly
# walk-forward artifacts.
CHALLENGE_MODEL_SIGNATURE = CHALLENGE_MODEL_CONTRACT_SIGNATURE


def _challenge_today(now: Optional[datetime] = None) -> date:
    """Return the current calendar date in the challenge timezone.

    Provider requests use ``timezone=Europe/Zurich``; the search date must be
    derived from the same zone, otherwise a UTC server picks the wrong match
    day between 00:00 and 02:00 Swiss time.
    """
    return zurich_today(now)


def _positive_integer(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _fixture_kickoff(fixture: dict[str, Any]) -> Optional[datetime]:
    fixture_data = fixture.get("fixture")
    if not isinstance(fixture_data, dict):
        return None
    try:
        kickoff = datetime.fromisoformat(str(fixture_data.get("date")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if kickoff.tzinfo is None:
        return None
    return kickoff.astimezone(timezone.utc)


def _senior_national_result(row: dict[str, Any]) -> bool:
    """Accept only senior national-team competitions, never clubs/youth/women."""
    league = row.get("league")
    teams = row.get("teams")
    if not isinstance(league, dict) or not isinstance(teams, dict):
        return False
    if str(league.get("country") or "").strip().casefold() != "world":
        return False
    name = str(league.get("name") or "").strip().casefold()
    if name not in NATIONAL_COMPETITIONS and not name.startswith((
        "world cup - qualification ",
        "euro championship - qualification ",
    )):
        return False
    for side in ("home", "away"):
        team = teams.get(side)
        if not isinstance(team, dict) or _positive_integer(team.get("id")) is None:
            return False
        team_name = str(team.get("name") or "")
        if re.search(r"(?i)(?:\b(?:women|woman|female|olympic|u-?(?:17|18|19|20|21|23))\b|\(w\))", team_name):
            return False
    return True


def _uncertain_national_venue(row: dict[str, Any]) -> bool:
    name = str(row["league"].get("name") or "").strip().casefold()
    # The fixtures feed has no verified neutral flag. Finals and friendlies
    # may be hosted or neutral, so never assert either from competition alone.
    return name in {"world cup", "euro championship", "friendlies"}


def _bounded_completed_history(
    rows: list[dict[str, Any]],
    *,
    before: datetime,
    league_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Keep completed, causal, unique results within a rolling row budget.

    Conflicting native revisions have no trustworthy ordering here. Inspect
    them before admission: a later non-FT/rescheduled row must invalidate an
    old FT result rather than disappear in the status or time filter. This
    does not choose a correction, invent a result, or change CSV identities.
    """
    native_versions: dict[int, tuple] = {}
    ambiguous_native_ids: set[int] = set()

    def field(mapping: object, name: str) -> object:
        return mapping.get(name) if isinstance(mapping, dict) else None

    def typed(value: object) -> tuple:
        # True equals 1 in Python, but it is not the same native ID or score.
        # Preserve scalar types without serialising whole provider payloads.
        if type(value) in (str, int, float, bool, type(None)):
            return type(value), value
        return type(value), None

    for row in rows:
        if not isinstance(row, dict):
            continue
        data = row.get("fixture")
        fixture_id = field(data, "id")
        if type(fixture_id) is not int or fixture_id <= 0:
            continue
        teams, goals, league = row.get("teams"), row.get("goals"), row.get("league")
        version = (
            _fixture_kickoff(row), typed(field(field(data, "status"), "short")),
            typed(field(league, "id")),
            typed(field(field(teams, "home"), "id")), typed(field(field(teams, "away"), "id")),
            typed(field(goals, "home")), typed(field(goals, "away")),
        )
        if fixture_id in native_versions and version != native_versions[fixture_id]:
            ambiguous_native_ids.add(fixture_id)
        native_versions[fixture_id] = version

    def event_key(row: dict[str, Any]) -> tuple:
        return (
            row["league"].get("id"), _fixture_kickoff(row),
            row["teams"]["home"]["id"], row["teams"]["away"]["id"],
        )

    by_id: dict[int, dict[str, Any]] = {}
    event_scores: dict[tuple, tuple[int, int]] = {}
    conflicting_event_scores: set[tuple] = set()
    ambiguous_native_event_keys: set[tuple] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        data = row.get("fixture")
        goals = row.get("goals")
        league = row.get("league")
        teams = row.get("teams")
        kickoff = _fixture_kickoff(row)
        if not all(isinstance(value, dict) for value in (data, goals, league, teams)):
            continue
        fixture_id = data.get("id")
        status = data.get("status")
        status_code = status.get("short") if isinstance(status, dict) else None
        if (
            isinstance(fixture_id, bool) or not isinstance(fixture_id, int)
            or fixture_id == 0 or kickoff is None or kickoff >= before
            or (league_id is not None and league.get("id") != league_id)
            or status_code not in (None, "FT")
            or (
                status_code is None
                and row.get("challenge_source") != "football-data-results-only"
            )
            or any(
                isinstance(goals.get(side), bool)
                or not isinstance(goals.get(side), int)
                or goals[side] < 0
                for side in ("home", "away")
            )
            or any(
                not isinstance(teams.get(side), dict)
                or not _history_team_identity(teams[side], row.get("challenge_source"))
                for side in ("home", "away")
            )
        ):
            continue
        if teams["home"]["id"] == teams["away"]["id"]:
            continue
        key = event_key(row)
        score = goals["home"], goals["away"]
        if key in event_scores and event_scores[key] != score:
            conflicting_event_scores.add(key)
        event_scores[key] = score
        if fixture_id in ambiguous_native_ids:
            # A different fixture ID cannot resurrect this quarantined old
            # native result through the exact same event alias.
            ambiguous_native_event_keys.add(key)
            continue
        by_id[fixture_id] = row
    by_event: dict[tuple, dict[str, Any]] = {}
    for row in by_id.values():
        key = event_key(row)
        if key in conflicting_event_scores or key in ambiguous_native_event_keys:
            continue
        prior = by_event.get(key)
        # An ID is only a deterministic tie-break, not proof of a correction
        # or newer result. Prefer an unchanged native row over a CSV alias.
        if prior is None or (
            row["fixture"]["id"] > 0, row["fixture"]["id"]
        ) > (prior["fixture"]["id"] > 0, prior["fixture"]["id"]):
            by_event[key] = row
    return sorted(
        by_event.values(),
        key=lambda row: (_fixture_kickoff(row), row["fixture"]["id"]),
    )[-MAX_HISTORY_GAMES:]


def _history_team_identity(team: dict, source: object) -> bool:
    """CSV-only opponents use deterministic model IDs, never native IDs."""
    value = team.get("id")
    if _positive_integer(value) is not None:
        return True
    if (type(value) is not int or value >= 0
            or source not in ("football-data-results-only", "api-football-ft-tail")):
        return False
    name = _normalized_team_name(team.get("name"))
    return bool(name) and value == _pseudo_team_id(name)


def _valid_upcoming_fixture(value: Any, expected_league_id: int) -> bool:
    if not isinstance(value, dict):
        return False
    fixture_data = value.get("fixture")
    league = value.get("league")
    teams = value.get("teams")
    if not all(isinstance(item, dict) for item in (fixture_data, league, teams)):
        return False
    home = teams.get("home")
    away = teams.get("away")
    if not isinstance(home, dict) or not isinstance(away, dict):
        return False
    fixture_id = _positive_integer(fixture_data.get("id"))
    league_id = _positive_integer(league.get("id"))
    home_id = _positive_integer(home.get("id"))
    away_id = _positive_integer(away.get("id"))
    if None in (fixture_id, league_id, home_id, away_id):
        return False
    if league_id != expected_league_id or home_id == away_id:
        return False
    home_name = home.get("name")
    away_name = away.get("name")
    if (
        not isinstance(home_name, str)
        or not home_name.strip()
        or not isinstance(away_name, str)
        or not away_name.strip()
    ):
        return False
    return _fixture_kickoff(value) is not None


def _live_goal_prior_target(fixture, competition, start_date, end_date) -> bool:
    """Only a consistent, native pre-match club fixture can own a live goal basis."""
    league, native = fixture["league"], fixture["fixture"]
    kickoff = _fixture_kickoff(fixture)
    if (competition is None or league["id"] != competition[0]
            or league["id"] == 5 or league["id"] in CONTINENTAL_LEAGUE_IDS
            or fixture.get("challenge_senior_national_team") is True or kickoff is None
            or not start_date <= kickoff.astimezone(CHALLENGE_TIMEZONE).date() <= end_date
            or ("season" in league and _positive_integer(league["season"]) != competition[1])
            or ("timestamp" in native and (type(native["timestamp"]) is not int
                                            or native["timestamp"] != kickoff.timestamp()))):
        return False
    status = native.get("status")
    goals = fixture.get("goals", {})
    return (isinstance(status, dict) and status.get("short") == "NS" and status.get("elapsed") is None
            and isinstance(goals, dict) and all(goals.get(side) is None for side in ("home", "away")))


def _reconcile_candidate_fixture(
    candidate: ChallengeCandidate,
    detail: object,
    *,
    now: datetime,
    search_date: date,
    search_end_date: Optional[date] = None,
) -> bool:
    """Bind a context refresh to the current event identity, time and status."""
    reason = "Aktuelle Spieldaten sind nicht vollständig bestätigt"
    fixture_state = "unavailable"
    if isinstance(detail, dict) and _valid_upcoming_fixture(detail, candidate.league_id):
        data = detail["fixture"]
        teams = detail["teams"]
        identity_matches = (
            data["id"] == candidate.fixture_id
            and teams["home"]["id"] == candidate.home_team_id
            and teams["away"]["id"] == candidate.away_team_id
        )
        kickoff = _fixture_kickoff(detail)
        status = data.get("status")
        status_code = status.get("short") if isinstance(status, dict) else None
        if identity_matches and kickoff is not None:
            # Retain the corrected time even when the event left this search
            # date. The stale original kickoff must not survive a refresh.
            candidate.kickoff = kickoff.isoformat()
            fixture_state = str(status_code or "unavailable")
            if status_code != "NS":
                reason = "Spiel ist aktuell nicht als bevorstehend bestätigt"
            elif kickoff <= now:
                reason = "Spiel hat bereits begonnen"
            elif not (
                search_date <= kickoff.astimezone(CHALLENGE_TIMEZONE).date()
                <= (search_end_date or search_date)
            ):
                reason = "Spieltermin liegt außerhalb des gewählten Zeitraums"
            else:
                return True
        elif not identity_matches:
            reason = "Aktuelle Spielidentität stimmt nicht mit der Auswahl überein"
    candidate.context = {
        "checked_at": now.isoformat(),
        "passed": False,
        "forecast_passed": False,
        "release_context_complete": False,
        "release_eligible": False,
        "blocked_reasons": [reason],
        "fixture": {"status": fixture_state, "checked_at": now.isoformat()},
    }
    return False


def _validate_scan_inputs(
    league_ids: list[int],
    search_date: date,
    max_fixtures: int,
    search_end_date: Optional[date] = None,
) -> None:
    if not isinstance(league_ids, list) or not league_ids:
        raise ValueError("league_ids must be a non-empty list")
    if any(_positive_integer(league_id) is None for league_id in league_ids):
        raise ValueError("league_ids must contain only positive integer IDs")
    if len(set(league_ids)) != len(league_ids):
        raise ValueError("league_ids must not contain duplicates")
    if not isinstance(search_date, date) or isinstance(search_date, datetime):
        raise ValueError("search_date must be a date")
    end_date = search_end_date or search_date
    if not isinstance(end_date, date) or isinstance(end_date, datetime):
        raise ValueError("search_end_date must be a date")
    horizon_days = (end_date - search_date).days
    if not 0 <= horizon_days <= MAX_SCAN_HORIZON_DAYS:
        raise ValueError(
            "search_end_date must be between search_date and "
            f"{MAX_SCAN_HORIZON_DAYS} days later"
        )
    if (
        isinstance(max_fixtures, bool)
        or not isinstance(max_fixtures, int)
        or not 1 <= max_fixtures <= MAX_SCAN_FIXTURES
    ):
        raise ValueError(
            f"max_fixtures must be an integer between 1 and {MAX_SCAN_FIXTURES}"
        )


def _continental_team_history(
    provider: "ChallengeDataProvider",
    fixture: dict[str, Any],
    search_date: date,
) -> Optional[dict[str, Any]]:
    kickoff = _fixture_kickoff(fixture)
    teams = fixture.get("teams")
    if kickoff is None or not isinstance(teams, dict):
        return None
    team_ids: list[int] = []
    for side in ("home", "away"):
        team = teams.get(side)
        if not isinstance(team, dict):
            return None
        team_id = _positive_integer(team.get("id"))
        if team_id is None:
            return None
        team_ids.append(team_id)

    combined: list[dict[str, Any]] = []
    profiles: list[tuple[int, int]] = []
    for team_id in team_ids:
        profile = provider.domestic_team_history(team_id, search_date, kickoff)
        if not isinstance(profile, dict):
            return None
        league_id = _positive_integer(profile.get("league_id"))
        season = _positive_integer(profile.get("season"))
        if league_id is None or season is None:
            return None
        fixtures = profile.get("fixtures")
        if not isinstance(fixtures, list) or not fixtures:
            return None
        profiles.append((league_id, season))
        combined.extend(item for item in fixtures if isinstance(item, dict))

    unique: dict[int, dict[str, Any]] = {}
    for item in combined:
        fixture_data = item.get("fixture")
        if not isinstance(fixture_data, dict):
            continue
        fixture_id = _positive_integer(fixture_data.get("id"))
        if fixture_id is not None:
            unique[fixture_id] = item
    if not unique:
        return None
    return {
        "fixtures": sorted(
            unique.values(),
            key=lambda item: _fixture_kickoff(item)
            or datetime.min.replace(tzinfo=timezone.utc),
        ),
        "profiles": tuple(profiles),
    }


def _conservative_validation_map(
    validation_maps: list[dict[str, ValidationMetrics]],
) -> dict[str, ValidationMetrics]:
    """Require every source league and retain the weakest metric per gate."""
    if not validation_maps:
        return {}
    combined: dict[str, ValidationMetrics] = {}
    for spec in market_specs():
        metrics = [
            validation.get(spec.key)
            for validation in validation_maps
        ]
        if any(not isinstance(metric, ValidationMetrics) for metric in metrics):
            continue
        valid_metrics = [metric for metric in metrics if metric is not None]
        weakest = min(
            valid_metrics,
            key=lambda metric: (
                metric.relative_improvement
                if metric.relative_improvement is not None
                else -math.inf
            ),
        )
        worst_calibration = max(
            valid_metrics,
            key=lambda metric: (
                metric.max_calibration_error
                if metric.max_calibration_error is not None
                else math.inf
            ),
        )
        raw_brier_values = [
            metric.raw_brier_score
            for metric in valid_metrics
            if metric.raw_brier_score is not None
        ]
        combined[spec.key] = ValidationMetrics(
            prediction_version=(valid_metrics[0].prediction_version
                if all(metric.prediction_version == valid_metrics[0].prediction_version
                       for metric in valid_metrics) else None),
            observations=min(metric.observations for metric in valid_metrics),
            brier_score=weakest.brier_score,
            baseline_brier_score=weakest.baseline_brier_score,
            relative_improvement=min(
                metric.relative_improvement
                if metric.relative_improvement is not None
                else -math.inf
                for metric in valid_metrics
            ),
            expected_calibration_error=max(
                metric.expected_calibration_error
                if metric.expected_calibration_error is not None
                else math.inf
                for metric in valid_metrics
            ),
            passed=all(metric.passed is True for metric in valid_metrics),
            calibration_bins=min(
                metric.calibration_bins for metric in valid_metrics
            ),
            min_bin_size=min(metric.min_bin_size for metric in valid_metrics),
            max_calibration_error=worst_calibration.max_calibration_error,
            max_error_bin_size=worst_calibration.max_error_bin_size,
            max_error_bin_mean_probability=(
                worst_calibration.max_error_bin_mean_probability
            ),
            raw_brier_score=max(raw_brier_values) if raw_brier_values else None,
        )
    return combined


def _conservative_calibration_map(
    calibration_maps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Use the lowest calibrated probability across both source leagues."""
    if not calibration_maps:
        return {}
    combined: dict[str, Any] = {}
    for spec in market_specs():
        curves = [
            calibration.get(spec.key)
            for calibration in calibration_maps
        ]
        if any(curve is None or not callable(curve) for curve in curves):
            continue

        from challenge_engine import ConservativeMarketCalibration
        combined[spec.key] = ConservativeMarketCalibration(tuple(curves))
    return combined


def _transfer_probe_validation_map() -> dict[str, ValidationMetrics]:
    """Optimistic validation used only to decide which source leagues to test.

    The probe can only widen the expensive-validation shortlist. Final
    candidates are rebuilt exclusively with real source-league metrics.
    """
    probe = ValidationMetrics(
        observations=300,
        brier_score=0.15,
        baseline_brier_score=0.20,
        relative_improvement=0.25,
        expected_calibration_error=0.0,
        passed=True,
        calibration_bins=4,
        min_bin_size=30,
        max_calibration_error=0.0,
        max_error_bin_size=30,
        max_error_bin_mean_probability=0.5,
        raw_brier_score=0.15,
        # The probe stands for the production basis; a non-legacy basis never accepts an
        # unversioned validation (form strength is the production basis since 07.11.2026).
        prediction_version=CHALLENGE_PREDICTION_VERSION,
    )
    return {
        spec.key: probe
        for spec in market_specs()
    }


def _segmented(label: str, options: list[str], key: str, default: str) -> str:
    if hasattr(st, "segmented_control"):
        kwargs: dict[str, Any] = {
            "key": key,
            "selection_mode": "single",
        }
        if key not in st.session_state:
            kwargs["default"] = default
        value = st.segmented_control(label, options, **kwargs)
        return value or default
    index = None if key in st.session_state else options.index(default)
    return st.radio(label, options, index=index, horizontal=True, key=key) or default


def _challenge_sports_for_selection(sport: str) -> tuple[str, ...]:
    if sport not in CHALLENGE_SPORT_OPTIONS:
        raise ValueError(f"Unbekannte Sportart: {sport}")
    return (sport,) if sport in CHALLENGE_ENABLED_SPORTS else ()


def _zurich_datetime(value: Any) -> Optional[datetime]:
    """Parse a stored instant without ever consulting the host timezone."""
    if value in (None, ""):
        return None
    try:
        moment = (
            value
            if isinstance(value, datetime)
            else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        )
        # Old snapshots may contain a naive timestamp. BetBoy has always stored
        # operational timestamps as UTC, so interpret that legacy shape
        # explicitly instead of letting ``astimezone()`` use the VPS timezone.
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(CHALLENGE_TIMEZONE)
    except (TypeError, ValueError, OverflowError):
        return None


def _format_time(value: Any) -> str:
    if value in (None, ""):
        return "n/a"
    moment = _zurich_datetime(value)
    return moment.strftime("%d.%m.%Y %H:%M") if moment is not None else str(value)


def _format_euro(value: float) -> str:
    text = f"{float(value):,.2f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".") + " €"


def _scope_signature(
    league_ids: list[int],
    search_date: date,
    max_fixtures: int,
    search_end_date: Optional[date] = None,
) -> dict[str, Any]:
    scope = {
        "league_ids": sorted(int(league_id) for league_id in league_ids),
        "date": search_date.isoformat(),
        "max_fixtures": int(max_fixtures),
    }
    end_date = search_end_date or search_date
    if end_date != search_date:
        scope["end_date"] = end_date.isoformat()
    return scope


CHALLENGE_SESSIONS_DIR = Path(__file__).resolve().parent / "challenge_sessions"


@st.cache_resource
def _challenge_ledger(session_scope: str) -> ChallengeLedger:
    """Keep browser accounts out of each other's bankroll."""
    account_id = hashlib.sha256(session_scope.encode("utf-8")).hexdigest()[:24]
    CHALLENGE_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    return ChallengeLedger(CHALLENGE_SESSIONS_DIR / f"{account_id}.db")


def _challenge_job_key() -> str:
    scope = scan_jobs.session_scope(st.session_state)
    return scan_jobs.scoped_key("challenge_15k", scope)


@st.cache_data(ttl=6 * 3600, max_entries=64, show_spinner=False)
def _cached_market_artifact(
    league_id: int,
    season: int,
    history: list[dict[str, Any]],
):
    cached = load_model_artifact(
        CHALLENGE_PREDICTION_VERSION,
        league_id,
        season,
        history,
        market_catalog_signature=CHALLENGE_MARKET_CATALOG_SIGNATURE,
        expected_market_keys=tuple(spec.key for spec in MARKET_SPECS),
    )
    if cached is not None:
        return cached
    validation, calibration = build_market_model_artifact(history, goal_model=PRODUCTION_GOAL_MODEL)
    save_model_artifact(
        CHALLENGE_PREDICTION_VERSION,
        league_id,
        season,
        history,
        validation,
        calibration,
        market_catalog_signature=CHALLENGE_MARKET_CATALOG_SIGNATURE,
    )
    return validation, calibration


@st.cache_data(ttl=6 * 3600, max_entries=64, show_spinner=False)
def _cached_market_validation(
    league_id: int,
    season: int,
    history: list[dict[str, Any]],
):
    return _cached_market_artifact(league_id, season, history)[0]


@st.cache_data(ttl=6 * 3600, max_entries=64, show_spinner=False)
def _cached_market_calibration(
    league_id: int,
    season: int,
    history: list[dict[str, Any]],
):
    return _cached_market_artifact(league_id, season, history)[1]


CROSS_LEAGUE_FDR_FLAG = "BETBOY_CROSS_LEAGUE_FDR"


def cross_league_fdr_enabled() -> bool:
    """Whether BH-FDR runs once over leagues x markets (Audit 2026-10-16, M5).

    Each per-league artifact adjusts its paired-loss p-values only within its
    own market catalogue, while candidates are selected across every scanned
    league.  Default on; ``BETBOY_CROSS_LEAGUE_FDR=0`` restores the
    per-league families (previous behaviour).
    """
    import os
    return os.environ.get(CROSS_LEAGUE_FDR_FLAG, "1").strip() != "0"


def _family_adjusted_validations(
    validations: dict[tuple[int, int], dict[str, Any]],
) -> dict[tuple[int, int], dict[str, Any]]:
    """Re-adjust one run's per-league validations over the whole family.

    In-memory only: the result depends on the league set of this run and is
    never written to the per-league model cache.  With the switch off the
    input is returned unchanged.
    """
    if not validations or not cross_league_fdr_enabled():
        return validations
    return apply_cross_league_fdr(validations)


# Owner 18.11.2026 („Ja, reparieren“): after a provider rate limit (HTTP 429) a background worker waits once and
# asks again. On 18.11.2026 the block lasted about 20 s (02:41:28 to 02:41:47 UTC) and the night run's search for
# tomorrow lost 34 of 66 leagues to it; 30 s leaves a margin. One wait per provider instance: a lasting limit
# (for example an empty daily quota) must not add half a minute to every request.
RATE_LIMIT_RETRY_DELAY_SECONDS = 30.0


class ChallengeDataProvider:
    """Small provider wrapper with structured errors and per-scan caching."""

    def __init__(self, api_key: str, weather_key: Optional[str]):
        self.api_key = api_key
        self.weather_key = weather_key
        self.base_url = "https://v3.football.api-sports.io"
        self.headers = {"x-apisports-key": api_key}
        self.errors: list[str] = []
        self._last_request = 0.0
        self._weather_cache: dict[tuple[str, str], Optional[dict[str, Any]]] = {}
        self._weather_receipts: dict[tuple[str, str], dict[str, Any]] = {}
        # Keep the already received small forecast for this provider's existing
        # city/hour scope. A kickoff MINUTE can select another three-hour point;
        # sharing only the first game's selected point would be incorrect.
        self._weather_forecasts: dict[tuple[str, str], dict[str, Any]] = {}
        self._domestic_history_cache: dict[
            tuple[int, str], Optional[dict[str, Any]]
        ] = {}
        # Only explicit background/manual workers enable immutable B1 capture.
        # Default providers (including 15K display/price paths) remain unchanged.
        self._context_capture = None
        self.week_calendar_sink = None
        self.last_request_budget_deferred = False
        # True when the last request ended in a provider rate limit (HTTP 429).
        self.last_request_rate_limited = False
        # Off by default: app pages, manual scans and price paths never wait. Workers switch it on.
        self._retry_rate_limited = False
        self._rate_limit_wait_spent = False

    def enable_rate_limit_retry(self) -> None:
        """Background workers only: wait once after a rate limit and ask again (see the constant above)."""
        self._retry_rate_limited = True

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < 0.5:
            time.sleep(0.5 - elapsed)
        self._last_request = time.monotonic()

    def _football_get(
        self,
        path: str,
        params: dict[str, Any],
        label: str,
        *,
        priority: APIBudgetPriority | str = APIBudgetPriority.RECOMMENDATION,
    ) -> Optional[list[dict[str, Any]]]:
        self.last_request_budget_deferred = False
        self.last_request_rate_limited = False
        while True:
            self._rate_limit()
            rate_limited = False
            try:
                response = api_football_get(
                    f"{self.base_url}/{path}",
                    headers=self.headers,
                    params=params,
                    timeout=20,
                    priority=priority,
                    label=label,
                    **({"allow_redirects": False} if self._context_capture is not None else {}),
                )
                rate_limited = getattr(response, "status_code", None) == 429
                if rate_limited and self._retry_rate_limited and not self._rate_limit_wait_spent:
                    # The rejected answer is already booked in the ledger; the second request books its own.
                    self._rate_limit_wait_spent = True
                    time.sleep(RATE_LIMIT_RETRY_DELAY_SECONDS)
                    continue
                response.raise_for_status()
                payload = response.json()
            except (APIBudgetError, requests.RequestException, ValueError) as exc:
                # Only this exception proves reservation failed before requests.get.
                # A response/completion failure must keep the normal retry backoff.
                self.last_request_budget_deferred = isinstance(exc, APIBudgetExceeded)
                self.last_request_rate_limited = rate_limited
                self.errors.append(f"{label}: {exc}")
                return None
            break
        calendar = (self.week_calendar_sink is not None and path == "fixtures"
                    and params.get("status") == "NS" and "from" in params and "to" in params)
        if self._context_capture is not None or calendar:
            observed = self._context_received_at()
        if self._context_capture is not None:
            self._context_capture.record(path, params, payload,
                observed_at=observed, status=response.status_code)
        if calendar and response.status_code == 200:
            self._record_week_calendar(params, payload, observed)
        if not isinstance(payload, dict):
            self.errors.append(f"{label}: ungültige Provider-Antwort")
            return None
        provider_errors = payload.get("errors")
        if provider_errors:
            plan_error = (
                provider_errors.get("plan")
                if isinstance(provider_errors, dict)
                else None
            )
            if plan_error and "do not have access to this season" in str(plan_error):
                self.errors.append(
                    f"{label}: Der aktuelle API-Tarif hat keinen Zugriff auf diese Saison "
                    "(laut Provider nur 2022 bis 2024)."
                )
            else:
                self.errors.append(f"{label}: {provider_errors}")
            return None
        data = payload.get("response")
        if not isinstance(data, list):
            self.errors.append(f"{label}: ungültige Provider-Antwort")
            return None
        if any(not isinstance(item, dict) for item in data):
            self.errors.append(f"{label}: ungültige Einträge in der Provider-Antwort")
            return None
        return data

    def _record_week_calendar(self, params, payload, observed):
        """Independent research copy; never turn a partial page into an empty week."""
        from context_sources.football_provider import _response

        try:
            rows, _ = _response({"payload": payload, "observed_at": observed})
            seen = set()
            for row in rows:
                if not _valid_upcoming_fixture(row, params["league"]):
                    raise ValueError("invalid fixture")
                native, kickoff = row["fixture"], _fixture_kickoff(row)
                day = kickoff.astimezone(CHALLENGE_TIMEZONE).date().isoformat()
                if (native["id"] in seen or not params["from"] <= day <= params["to"]
                        or _positive_integer(row["league"].get("season")) != params["season"]
                        or native["status"]["short"] != "NS" or native["status"].get("elapsed") is not None
                        or any(row["goals"][side] is not None for side in ("home", "away"))
                        or "timestamp" in native and (type(native["timestamp"]) is not int
                                                     or native["timestamp"] != kickoff.timestamp())):
                    raise ValueError("inconsistent calendar")
                seen.add(native["id"])
            self.week_calendar_sink(deepcopy([r for r in rows if _fixture_kickoff(r) > observed]), observed)
        except (KeyError, TypeError, ValueError, OverflowError, RuntimeError, OSError) as exc:
            logging.getLogger(__name__).warning("Week calendar unavailable for league %s: %s",
                                                params["league"], type(exc).__name__)

    def upcoming_fixtures(self, league_id: int, season: int, search_date: date) -> Optional[list[dict[str, Any]]]:
        if self.week_calendar_sink is not None:
            # Only the first season segment: never add another provider call.
            _, _, last = _league_season_segments(league_id, search_date, search_date + timedelta(days=7))[0]
            rows = self.upcoming_fixtures_range(league_id, season, search_date, last)
            if rows is None:
                return None
            return [row for row in rows if (at := _fixture_kickoff(row)) is not None
                    and at.astimezone(CHALLENGE_TIMEZONE).date() == search_date]
        return self._football_get(
            "fixtures",
            {
                "league": league_id,
                "season": season,
                "date": search_date.isoformat(),
                "timezone": "Europe/Zurich",
                "status": "NS",
            },
            f"Fixtures Liga {league_id}",
        )

    def upcoming_fixtures_range(
        self,
        league_id: int,
        season: int,
        start_date: date,
        end_date: date,
    ) -> Optional[list[dict[str, Any]]]:
        """Fetch an inclusive fixture window in one provider request."""
        return self._football_get(
            "fixtures",
            {
                "league": league_id,
                "season": season,
                "from": start_date.isoformat(),
                "to": end_date.isoformat(),
                "timezone": "Europe/Zurich",
                "status": "NS",
            },
            f"Fixtures Liga {league_id} {start_date.isoformat()} bis {end_date.isoformat()}",
        )

    def recent_ft_results(
        self,
        league_id: int,
        season: int,
        from_date: date,
        to_date: date,
    ) -> Optional[list[dict[str, Any]]]:
        """Endstände der letzten Tage aus API-Football (Frische-Tail für die CSV)."""
        return self._football_get(
            "fixtures",
            {
                "league": league_id,
                "season": season,
                "status": "FT",
                "from": from_date.isoformat(),
                "to": to_date.isoformat(),
                "timezone": "Europe/Zurich",
            },
            f"FT-Tail Liga {league_id}",
            priority=APIBudgetPriority.BACKGROUND,
        )

    def completed_history(
        self,
        league_id: int,
        season: int,
        upcoming_fixtures: list[dict[str, Any]],
    ) -> Optional[list[dict[str, Any]]]:
        if league_id == 5:
            # Fetch the recent senior international population, not only the
            # teams playing today.  Validation must have independent previous
            # fixtures, and a bulk competition query spends far fewer calls
            # than querying every team/season combination. Never request 2022.
            target_kickoffs = [
                kickoff for row in upcoming_fixtures
                if isinstance(row, dict)
                and (kickoff := _fixture_kickoff(row)) is not None
            ]
            if not target_kickoffs:
                return None
            before = min(datetime.now(timezone.utc), min(target_kickoffs))
            earliest = before - timedelta(days=NATIONAL_TEAM_HISTORY_DAYS)
            target_team_ids = {
                team_id
                for row in upcoming_fixtures if isinstance(row, dict)
                for side in ("home", "away")
                if isinstance(row.get("teams"), dict)
                and isinstance(row["teams"].get(side), dict)
                if (team_id := _positive_integer(row["teams"][side].get("id"))) is not None
            }
            if not target_team_ids:
                return None
            by_league: dict[int, list[dict[str, Any]]] = {}
            for source_league_id in NATIONAL_HISTORY_LEAGUES:
                source_rows: list[dict[str, Any]] = []
                for history_season in range(earliest.year, before.year + 1):
                    recent = self._football_get(
                        "fixtures",
                        {
                            "league": source_league_id,
                            "season": history_season,
                            "from": earliest.date().isoformat(),
                            "to": before.date().isoformat(),
                            "status": "FT",
                            "timezone": "Europe/Zurich",
                        },
                        f"A-Länderspiele Liga {source_league_id} Saison {history_season}",
                        priority=APIBudgetPriority.BACKGROUND,
                    )
                    if recent is None:
                        # Nations League and European qualifying are the
                        # required base.  Friendlies/finals are optional form
                        # sources and must be reported as partial if missing.
                        if source_league_id in {5, 32}:
                            return None
                        continue
                    for row in recent:
                        if not _senior_national_result(row):
                            continue
                        if row["league"].get("id") != source_league_id:
                            continue
                        kickoff = _fixture_kickoff(row)
                        if kickoff is None or not earliest <= kickoff < before:
                            continue
                        source_rows.append({
                            **row,
                            "challenge_senior_national_team": True,
                            **({"challenge_venue_unknown": True}
                               if _uncertain_national_venue(row) else {}),
                        })
                by_league[source_league_id] = source_rows
            # Nations League membership is the stable UEFA-team identity.
            # Include friendlies/finals against non-UEFA sides for the UEFA
            # team's form, but never fold unrelated national competitions into
            # the population or its validation baseline.
            uefa_team_ids = target_team_ids | {
                team["id"]
                for row in by_league[5]
                for team in (row["teams"]["home"], row["teams"]["away"])
            }
            gathered = [
                row
                for source_rows in by_league.values()
                for row in source_rows
                if any(
                    row["teams"][side]["id"] in uefa_team_ids
                    for side in ("home", "away")
                )
            ]
            return _bounded_completed_history(gathered, before=before) or None

        statistical_history = fetch_stat_history(
            league_id,
            season,
            upcoming_fixtures,
        )
        if statistical_history:
            today = datetime.now(CHALLENGE_TIMEZONE).date()
            tail = self.recent_ft_results(
                league_id,
                season,
                today - timedelta(days=API_TAIL_DAYS),
                today,
            )
            history = (
                merge_api_tail(statistical_history, tail, tail_days=API_TAIL_DAYS)
                if tail
                else list(statistical_history)
            )
        else:
            history = self._football_get(
                "fixtures",
                {"league": league_id, "season": season, "status": "FT"},
                f"Historie Liga {league_id}",
                priority=APIBudgetPriority.BACKGROUND,
            ) or []
        if (
            isinstance(season, int)
            and not isinstance(season, bool)
            and season > 2020
        ):
            previous_seasons = (season - 1,)
            for previous_season in previous_seasons:
                if previous_season < 2020:
                    continue
                previous = fetch_stat_history(
                    league_id, previous_season, upcoming_fixtures,
                )
                if not previous:
                    previous = self._football_get(
                        "fixtures",
                        {"league": league_id, "season": previous_season, "status": "FT"},
                        f"Vorsaison Liga {league_id}",
                        priority=APIBudgetPriority.BACKGROUND,
                    )
                if previous:
                    history = list(previous) + list(history)
        cutoff = datetime.now(timezone.utc)
        target_kickoffs = [
            kickoff
            for item in upcoming_fixtures
            if isinstance(item, dict)
            and (kickoff := _fixture_kickoff(item)) is not None
        ]
        if target_kickoffs:
            cutoff = min(cutoff, min(target_kickoffs))
        return _bounded_completed_history(
            history, before=cutoff, league_id=league_id,
        ) or None

    def domestic_team_history(
        self,
        team_id: int,
        search_date: date,
        before: datetime,
    ) -> Optional[dict[str, Any]]:
        """Return recent results from the team's current domestic league.

        Continental qualifiers do not contain enough same-competition team
        history for many clubs. The UEFA competition remains the goal-
        environment prior; this method supplies only team-level form and
        home/away observations. Both domestic source leagues are validated
        separately before a candidate can pass.
        """
        valid_team_id = _positive_integer(team_id)
        if (
            valid_team_id is None
            or not isinstance(search_date, date)
            or isinstance(search_date, datetime)
            or not isinstance(before, datetime)
            or before.tzinfo is None
        ):
            return None
        cache_key = (valid_team_id, search_date.isoformat())
        if cache_key in self._domestic_history_cache:
            return self._domestic_history_cache[cache_key]

        league_entries = self._football_get(
            "leagues",
            {"team": valid_team_id},
            f"Heimatliga Team {valid_team_id}",
        )
        recent = self._football_get(
            "fixtures",
            {
                "team": valid_team_id,
                "last": DOMESTIC_HISTORY_LAST_FIXTURES,
                "status": "FT",
                "timezone": "Europe/Zurich",
            },
            f"Teamhistorie {valid_team_id}",
        )
        if league_entries is None or recent is None:
            self._domestic_history_cache[cache_key] = None
            return None

        recent_by_league: dict[int, list[dict[str, Any]]] = {}
        for fixture in recent:
            league = fixture.get("league")
            teams = fixture.get("teams")
            kickoff = _fixture_kickoff(fixture)
            if (
                not isinstance(league, dict)
                or not isinstance(teams, dict)
                or kickoff is None
                or kickoff >= before.astimezone(timezone.utc)
            ):
                continue
            league_id = _positive_integer(league.get("id"))
            home = teams.get("home")
            away = teams.get("away")
            if (
                league_id is None
                or not isinstance(home, dict)
                or not isinstance(away, dict)
                or valid_team_id not in {home.get("id"), away.get("id")}
            ):
                continue
            goals = fixture.get("goals")
            if (
                not isinstance(goals, dict)
                or isinstance(goals.get("home"), bool)
                or isinstance(goals.get("away"), bool)
                or not isinstance(goals.get("home"), int)
                or not isinstance(goals.get("away"), int)
                or goals.get("home") < 0
                or goals.get("away") < 0
            ):
                continue
            recent_by_league.setdefault(league_id, []).append(fixture)

        candidates: list[tuple[tuple[int, int, int, int], int, int]] = []
        for entry in league_entries:
            league = entry.get("league")
            if not isinstance(league, dict) or league.get("type") != "League":
                continue
            league_id = _positive_integer(league.get("id"))
            if league_id is None or league_id in CONTINENTAL_LEAGUE_IDS:
                continue
            country = entry.get("country")
            country_name = (
                country.get("name")
                if isinstance(country, dict)
                else str(country or "")
            )
            if str(country_name).strip().casefold() == "world":
                continue
            seasons = entry.get("seasons")
            if not isinstance(seasons, list):
                continue
            for season in seasons:
                if not isinstance(season, dict):
                    continue
                year = _positive_integer(season.get("year"))
                if year is None:
                    continue
                contains_date = False
                try:
                    start = date.fromisoformat(str(season.get("start")))
                    end = date.fromisoformat(str(season.get("end")))
                    contains_date = start <= search_date <= end
                except (TypeError, ValueError):
                    pass
                is_current = season.get("current") is True
                if not contains_date and not is_current:
                    continue
                sample = len(recent_by_league.get(league_id, []))
                score = (
                    int(contains_date),
                    int(is_current),
                    sample,
                    int(league_id in LEAGUE_BY_ID),
                )
                candidates.append((score, league_id, year))

        if not candidates:
            self._domestic_history_cache[cache_key] = None
            return None
        _score, league_id, season = max(candidates, key=lambda item: item[0])
        fixtures = sorted(
            recent_by_league.get(league_id, []),
            key=lambda item: _fixture_kickoff(item)
            or datetime.min.replace(tzinfo=timezone.utc),
        )
        if not fixtures:
            self._domestic_history_cache[cache_key] = None
            return None
        result = {
            "league_id": league_id,
            "season": season,
            "fixtures": fixtures,
        }
        self._domestic_history_cache[cache_key] = result
        return result

    def coverage(self, league_id: int, season: int) -> dict[str, bool]:
        cached = load_coverage(league_id, season)
        if cached is not None:
            self.last_request_budget_deferred = self.last_request_rate_limited = False
            return cached
        data = self._football_get(
            "leagues",
            {"id": league_id, "season": season},
            f"Coverage Liga {league_id}",
        )
        verified = remember_coverage(league_id, season, data)
        if verified is not None:
            return verified
        if not data:
            return {"injuries": False, "lineups": False}
        seasons = data[0].get("seasons") or []
        if not isinstance(seasons, list):
            self.errors.append(f"Coverage Liga {league_id}: ungültige Saisondaten")
            return {"injuries": False, "lineups": False}
        seasons = [item for item in seasons if isinstance(item, dict)]
        season_data = next(
            (
                item
                for item in seasons
                if not isinstance(item.get("year"), bool)
                and item.get("year") == season
            ),
            None,
        )
        if season_data is None:
            self.errors.append(f"Coverage Liga {league_id}: Saison {season} fehlt")
            return {"injuries": False, "lineups": False}
        coverage = season_data.get("coverage") or {}
        if not isinstance(coverage, dict):
            self.errors.append(f"Coverage Liga {league_id}: ungültige Abdeckungsdaten")
            return {"injuries": False, "lineups": False}
        fixtures = coverage.get("fixtures") or {}
        if not isinstance(fixtures, dict):
            fixtures = {}
        return {
            "injuries": coverage.get("injuries") is True,
            "lineups": fixtures.get("lineups") is True,
        }

    def h2h(self, home_team_id: int, away_team_id: int) -> Optional[list[dict[str, Any]]]:
        return self._football_get(
            "fixtures/headtohead",
            {"h2h": f"{home_team_id}-{away_team_id}", "last": 10},
            f"H2H {home_team_id}-{away_team_id}",
        )

    def injuries_by_fixture(self, fixture_ids: list[int]) -> dict[int, Optional[list[dict[str, Any]]]]:
        result: dict[int, Optional[list[dict[str, Any]]]] = {fixture_id: [] for fixture_id in fixture_ids}
        for start in range(0, len(fixture_ids), 20):
            chunk = fixture_ids[start : start + 20]
            data = self._football_get(
                "injuries",
                {"ids": "-".join(str(fixture_id) for fixture_id in chunk)},
                "Verletzungen",
            )
            if data is None:
                for fixture_id in chunk:
                    fallback = self._football_get(
                        "injuries",
                        {"fixture": fixture_id},
                        f"Verletzungen Fixture {fixture_id}",
                    )
                    if fallback is None:
                        result[fixture_id] = None
                        continue
                    valid_fallback = all(
                        isinstance(entry.get("fixture"), dict)
                        and entry["fixture"].get("id") == fixture_id
                        for entry in fallback
                    )
                    if valid_fallback:
                        result[fixture_id] = fallback
                    else:
                        self.errors.append(
                            f"Verletzungen Fixture {fixture_id}: ungültige Fixture-Zuordnung"
                        )
                        result[fixture_id] = None
                continue
            response_ids = []
            for entry in data:
                fixture_data = entry.get("fixture")
                fixture_id = fixture_data.get("id") if isinstance(fixture_data, dict) else None
                if _positive_integer(fixture_id) is None or fixture_id not in chunk:
                    response_ids = []
                    break
                response_ids.append(fixture_id)
            if data and not response_ids:
                self.errors.append("Verletzungen: ungültige Fixture-Zuordnung")
                for fixture_id in chunk:
                    result[fixture_id] = None
                continue
            for entry, fixture_id in zip(data, response_ids):
                if result[fixture_id] is not None:
                    result[fixture_id].append(entry)
        return result

    def _background_football_get(
        self,
        path: str,
        params: dict[str, Any],
        label: str,
    ) -> Optional[list[dict[str, Any]]]:
        return self._football_get(
            path,
            params,
            label,
            priority=APIBudgetPriority.BACKGROUND,
        )

    @staticmethod
    def _context_received_at() -> datetime:
        """Actual new-fetch clock; callers cannot backdate a context batch."""
        return datetime.now(timezone.utc)

    def _context_football_response(self, path: str, fixture_ids: tuple[int, ...]):
        """Opt-in, one budgeted GET with envelope/receipt retained for B4.

        Unlike the existing recommendation helper this never falls back to
        per-fixture calls. Pagination/error metadata cannot be discarded and
        interpreted as complete context. No response headers or secret values
        are returned or logged into the context transport.
        """
        from context_models.contracts import canonical_timestamp
        self._rate_limit()
        try:
            response = api_football_get(
                f"{self.base_url}/{path}", headers=self.headers,
                params={"ids": "-".join(str(value) for value in fixture_ids)},
                timeout=20, allow_redirects=False, priority=APIBudgetPriority.BACKGROUND,
                label=f"Kontext {path}",
            )
            response.raise_for_status()
            if type(response.status_code) is not int or response.status_code != 200:
                raise requests.HTTPError("context source did not return a complete HTTP 200 response")
            payload = response.json()
            observed = canonical_timestamp(self._context_received_at())
        except (APIBudgetError, requests.RequestException, ValueError):
            self.errors.append(f"Kontext {path}: Quelle nicht verfügbar")
            return None
        return {"payload": payload, "observed_at": observed}

    def football_context_batch(self, events: tuple[dict, ...], *, historical_fixture_ids: tuple[int, ...] = ()) -> dict:
        """Collect at most 20 native fixtures with two bounded BACKGROUND GETs.

        This is an explicit source-ingestion seam only. Ordinary scans do not
        call it, and it does not train, persist or activate a model. Returned
        normalized contents retain their own actual receipt clocks for B1.
        """
        from context_sources.football_provider import collect_football_context
        return collect_football_context(self, events, historical_fixture_ids=historical_fixture_ids)

    def details_by_fixture(self, fixture_ids: list[int]) -> dict[int, Optional[dict[str, Any]]]:
        result: dict[int, Optional[dict[str, Any]]] = {fixture_id: None for fixture_id in fixture_ids}
        for start in range(0, len(fixture_ids), 20):
            chunk = fixture_ids[start : start + 20]
            data = self._football_get(
                "fixtures",
                {"ids": "-".join(str(fixture_id) for fixture_id in chunk)},
                "Fixture-Details",
            )
            if data is None and self.last_request_rate_limited:
                # Single requests into a rate limit are rejected too and only spend budget: in all twelve
                # blocks from 11.11. to 18.11.2026 none of the 63 single requests was answered. The fixtures
                # come back as None, exactly as after rejected single requests: a settlement leaves its games
                # open for the next run, the context refresh treats them as any missing detail.
                continue
            if data is None:
                for fixture_id in chunk:
                    fallback = self._football_get(
                        "fixtures",
                        {"id": fixture_id},
                        f"Fixture-Details {fixture_id}",
                    )
                    if (
                        fallback
                        and len(fallback) == 1
                        and isinstance(fallback[0].get("fixture"), dict)
                        and fallback[0]["fixture"].get("id") == fixture_id
                    ):
                        result[fixture_id] = fallback[0]
                    elif fallback:
                        self.errors.append(
                            f"Fixture-Details {fixture_id}: ungültige Fixture-Zuordnung"
                        )
                continue
            batch_valid = True
            response_ids: set[int] = set()
            for fixture in data:
                fixture_data = fixture.get("fixture")
                fixture_id = fixture_data.get("id") if isinstance(fixture_data, dict) else None
                if (
                    _positive_integer(fixture_id) is None
                    or fixture_id not in chunk
                    or fixture_id in response_ids
                ):
                    batch_valid = False
                    break
                response_ids.add(fixture_id)
            if not batch_valid:
                self.errors.append("Fixture-Details: ungültige Fixture-Zuordnung")
                for fixture_id in chunk:
                    result[fixture_id] = None
                continue
            for fixture in data:
                result[fixture["fixture"]["id"]] = fixture
        return result

    def statistics_by_fixture(self, fixture_id: int) -> Optional[list[dict[str, Any]]]:
        """Team-Statistiken (Ecken, Gelbe Karten) eines Spiels.

        Wird für die Abrechnung von Zählmarkt-Tickets gebraucht: Ohne diesen
        Feed bleiben Ecken-/Karten-Legs bewusst offen, statt auf Toren
        abgerechnet zu werden.
        """
        data = self._football_get(
            "fixtures/statistics",
            {"fixture": fixture_id},
            f"Statistik Fixture {fixture_id}",
        )
        if data is None:
            return None
        valid = all(
            isinstance(entry, dict)
            and isinstance(entry.get("team"), dict)
            and _positive_integer(entry["team"].get("id")) is not None
            and isinstance(entry.get("statistics"), list)
            for entry in data
        )
        if not valid:
            self.errors.append(f"Statistik Fixture {fixture_id}: ungültige Provider-Antwort")
            return None
        return data

    def weather(self, fixture: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not self.weather_key:
            return None
        kickoff_text = fixture.get("fixture", {}).get("date")
        try:
            kickoff = datetime.fromisoformat(str(kickoff_text).replace("Z", "+00:00"))
            if kickoff.tzinfo is None:
                kickoff = kickoff.replace(tzinfo=timezone.utc)
            kickoff = kickoff.astimezone(timezone.utc)
        except (TypeError, ValueError):
            return None
        venue = fixture.get("fixture", {}).get("venue") or {}
        city = str(venue.get("city") or "").strip()
        country = str(fixture.get("league", {}).get("country") or "").strip()
        if not city:
            return None
        cache_key = (f"{city},{country}", kickoff.strftime("%Y-%m-%dT%H"))
        if cache_key in self._weather_cache:
            source = self._weather_forecasts.get(cache_key)
            if source is None:
                return self._weather_cache[cache_key]
            return self._weather_from_forecast(fixture, kickoff, cache_key, source)

        try:
            geocode = requests.get(
                "https://api.openweathermap.org/geo/1.0/direct",
                params={
                    "q": f"{city},{country}" if country else city,
                    "limit": 1,
                    "appid": self.weather_key,
                },
                timeout=15,
            )
            geocode.raise_for_status()
            locations = geocode.json()
            if not isinstance(locations, list) or not locations or not isinstance(locations[0], dict):
                self._weather_cache[cache_key] = None
                return None
            latitude = locations[0].get("lat")
            longitude = locations[0].get("lon")
            if (
                isinstance(latitude, bool)
                or isinstance(longitude, bool)
                or not isinstance(latitude, (int, float))
                or not isinstance(longitude, (int, float))
                or not math.isfinite(float(latitude))
                or not math.isfinite(float(longitude))
                or not -90 <= float(latitude) <= 90
                or not -180 <= float(longitude) <= 180
            ):
                self._weather_cache[cache_key] = None
                return None
            forecast_response = requests.get(
                "https://api.openweathermap.org/data/2.5/forecast",
                params={
                    "lat": latitude,
                    "lon": longitude,
                    "appid": self.weather_key,
                    "units": "metric",
                    "lang": "de",
                },
                timeout=15,
            )
            forecast_response.raise_for_status()
            forecast_payload = forecast_response.json()
            forecast_received_at = self._context_received_at() if self._context_capture is not None else None
            forecasts = (
                forecast_payload.get("list")
                if isinstance(forecast_payload, dict)
                else None
            )
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            # Requests exception strings may include the fully prepared URL,
            # including the OpenWeather ``appid`` query parameter.  Persist
            # only the failure class so API keys can never reach logs or the
            # consumer diagnostics artifact.
            self.errors.append(
                f"Wetter {city}: Abruf fehlgeschlagen ({type(exc).__name__})"
            )
            self._weather_cache[cache_key] = None
            return None
        if not isinstance(forecasts, list):
            self.errors.append(f"Wetter {city}: ungültige Provider-Antwort")
            self._weather_cache[cache_key] = None
            return None
        # The normal five-day response has 40 points. Bound the extra request-
        # local RAM independently of provider claims; never store a huge body
        # or silently truncate it to a potentially wrong nearest point.
        try:
            if (len(forecasts) > 64 or len(json.dumps(forecasts, ensure_ascii=False,
                    separators=(",", ":")).encode("utf-8")) > 64 * 1024):
                self._weather_cache[cache_key] = None
                return None
        except (TypeError, ValueError, OverflowError, RecursionError):
            self._weather_cache[cache_key] = None
            return None
        valid_forecasts = []
        for item in forecasts:
            if not isinstance(item, dict):
                continue
            timestamp = item.get("dt")
            if (
                isinstance(timestamp, bool)
                or not isinstance(timestamp, (int, float))
            ):
                continue
            try:
                # A finite positive number is not necessarily representable as
                # a datetime (e.g. 1e100). One bad source point must not abort
                # the existing scan or discard other usable forecast points.
                if not math.isfinite(float(timestamp)) or timestamp <= 0:
                    continue
                datetime.fromtimestamp(timestamp, timezone.utc)
            except (ValueError, OverflowError, OSError):
                continue
            valid_forecasts.append(deepcopy(item))
        if not valid_forecasts:
            self._weather_cache[cache_key] = None
            return None
        source = {"points": tuple(valid_forecasts), "latitude": latitude,
                  "longitude": longitude, "observed_at": forecast_received_at}
        self._weather_forecasts[cache_key] = source
        return self._weather_from_forecast(fixture, kickoff, cache_key, source)

    def _weather_from_forecast(self, fixture, kickoff, cache_key, source):
        """Project this exact kickoff without a request or new receipt clock."""
        nearest = min(
            source["points"],
            key=lambda item: abs(datetime.fromtimestamp(item["dt"], timezone.utc) - kickoff),
        )
        forecast_time = datetime.fromtimestamp(nearest["dt"], timezone.utc)
        if abs((forecast_time - kickoff).total_seconds()) > 4 * 3600:
            self._weather_cache[cache_key] = None
            return None
        main_data = nearest.get("main") if isinstance(nearest.get("main"), dict) else {}
        wind_data = nearest.get("wind") if isinstance(nearest.get("wind"), dict) else {}
        rain_data = nearest.get("rain") if isinstance(nearest.get("rain"), dict) else {}
        snow_data = nearest.get("snow") if isinstance(nearest.get("snow"), dict) else {}
        weather_items = nearest.get("weather")
        weather_item = (
            weather_items[0]
            if isinstance(weather_items, list)
            and weather_items
            and isinstance(weather_items[0], dict)
            else {}
        )
        result = {
            "status": "ok",
            "forecast_at": forecast_time.isoformat(),
            "temperature_c": main_data.get("temp"),
            "wind_mps": wind_data.get("speed"),
            "rain_3h_mm": rain_data.get("3h", 0.0),
            "snow_3h_mm": snow_data.get("3h", 0.0),
            "description": weather_item.get("description"),
        }
        if self._context_capture is not None and source["observed_at"] is not None:
            receipt = {"point": deepcopy(nearest), "latitude": source["latitude"], "longitude": source["longitude"],
                       "observed_at": source["observed_at"]}
            self._weather_receipts[cache_key] = receipt
            self._context_capture.record_weather(fixture, **receipt)
        self._weather_cache[cache_key] = deepcopy(result)
        return result


def _candidate_rank(
    candidate: ChallengeCandidate,
) -> tuple[float, float, float, float, float, float, float]:
    """Rank context and discovery by usefulness before raw probability."""

    return (
        0.0 if market_is_basic_forecast(candidate.market_key) else 1.0,
        *candidate_selection_rank(candidate),
    )


def _scan_candidate_diagnostics(
    candidates: list[ChallengeCandidate],
    selected_market_kinds: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Describe every scan phase without implying that skipped gates failed."""
    configured_specs = [
        spec
        for spec in market_specs()
        if selected_market_kinds is None or spec.kind in selected_market_kinds
    ]
    configured_by_kind: dict[str, int] = {}
    for spec in configured_specs:
        configured_by_kind[spec.kind] = configured_by_kind.get(spec.kind, 0) + 1

    modeled_keys_by_kind: dict[str, set[str]] = {}
    candidate_counts_by_kind: dict[str, int] = {}
    model_blocked_counts: dict[str, int] = {}
    context_blocked_counts: dict[str, int] = {}
    blocked_counts: dict[str, int] = {}
    transfer_only: list[ChallengeCandidate] = []

    for candidate in candidates:
        spec = MARKET_BY_KEY.get(candidate.market_key)
        if spec is not None:
            modeled_keys_by_kind.setdefault(spec.kind, set()).add(candidate.market_key)
            candidate_counts_by_kind[spec.kind] = (
                candidate_counts_by_kind.get(spec.kind, 0) + 1
            )

        model_reasons = set(candidate.blocked_reasons)
        context_reasons = set(candidate.context.get("blocked_reasons", []))
        for reason in model_reasons:
            model_blocked_counts[reason] = model_blocked_counts.get(reason, 0) + 1
        if not model_reasons:
            for reason in context_reasons:
                context_blocked_counts[reason] = (
                    context_blocked_counts.get(reason, 0) + 1
                )
        for reason in model_reasons or context_reasons:
            blocked_counts[reason] = blocked_counts.get(reason, 0) + 1
        if model_reasons == {UNVALIDATED_TRANSFER_REASON}:
            transfer_only.append(candidate)

    market_coverage = []
    for kind in MARKET_KIND_LABELS:
        configured = configured_by_kind.get(kind, 0)
        if configured <= 0:
            continue
        market_coverage.append(
            {
                "kind": kind,
                "label": MARKET_KIND_LABELS[kind],
                "details": MARKET_KIND_DETAILS[kind],
                "configured": configured,
                "modeled": len(modeled_keys_by_kind.get(kind, set())),
                "candidates": candidate_counts_by_kind.get(kind, 0),
            }
        )

    transfer_only.sort(key=_candidate_rank, reverse=True)
    return {
        "market_candidates": len(candidates),
        "configured_market_definitions": len(configured_specs),
        "modeled_market_definitions": len(
            {candidate.market_key for candidate in candidates}
        ),
        "market_coverage": market_coverage,
        "model_blocked_counts": model_blocked_counts,
        "context_blocked_counts": context_blocked_counts,
        "blocked_counts": blocked_counts,
        "transfer_only_candidates": len(transfer_only),
        "transfer_only_fixtures": len(
            {candidate.fixture_id for candidate in transfer_only}
        ),
        "transfer_only_examples": [
            {
                "fixture_id": candidate.fixture_id,
                "kickoff": candidate.kickoff,
                "match": f"{candidate.home_team} vs {candidate.away_team}",
                "market": candidate.market,
                "selection": candidate.selection,
                "model_percent": round(candidate.probability * 100.0, 1),
                "conservative_percent": round(
                    candidate.conservative_probability * 100.0,
                    1,
                ),
                "evidence": round(candidate.evidence_score, 1),
            }
            for candidate in transfer_only[:10]
        ],
    }


def _split_provider_messages(errors: list[str]) -> tuple[list[str], list[str]]:
    """Separate optional xG coverage notes from operational provider errors."""
    coverage_notices = [
        error
        for error in errors
        if str(error).startswith("xG Liga ") and "Tormodell dominant" in str(error)
    ]
    operational_errors = [error for error in errors if error not in coverage_notices]
    return coverage_notices, operational_errors


def _discovery_candidate_pool(
    candidates: list[ChallengeCandidate],
    fixture_ids: list[int],
    *,
    candidate_profile: str = CANDIDATE_PROFILE_CHALLENGE,
) -> list[ChallengeCandidate]:
    """Keep the normal full pool or the bounded 15K pool for later refreshes."""
    if candidate_profile not in (
        CANDIDATE_PROFILE_CHALLENGE, CANDIDATE_PROFILE_WETTFINDER,
    ):
        raise ValueError("candidate_profile must be challenge or wettfinder")
    allowed = set(fixture_ids)
    ranked = sorted(candidates, key=_candidate_rank, reverse=True)
    if candidate_profile == CANDIDATE_PROFILE_WETTFINDER:
        selected_ids: set[str] = set()
        selected: list[ChallengeCandidate] = []
        for candidate in ranked:
            if (
                candidate.fixture_id not in allowed
                or candidate.candidate_id in selected_ids
            ):
                continue
            selected.append(candidate)
            selected_ids.add(candidate.candidate_id)
        return selected

    per_fixture: dict[int, int] = {}
    kinds_by_fixture: dict[int, set[str]] = {}
    selected_ids: set[str] = set()
    selected: list[ChallengeCandidate] = []

    def add(candidate: ChallengeCandidate, *, require_new_kind: bool) -> bool:
        if candidate.fixture_id not in allowed:
            return False
        count = per_fixture.get(candidate.fixture_id, 0)
        if count >= MAX_DISCOVERY_MARKETS_PER_FIXTURE:
            return False
        spec = MARKET_BY_KEY.get(candidate.market_key)
        kind = spec.kind if spec is not None else "other"
        fixture_kinds = kinds_by_fixture.setdefault(candidate.fixture_id, set())
        if require_new_kind and kind in fixture_kinds:
            return False
        selected.append(candidate)
        selected_ids.add(candidate.candidate_id)
        per_fixture[candidate.fixture_id] = count + 1
        fixture_kinds.add(kind)
        return True

    # Preserve at least one strong option from each available market family
    # before filling the remaining refresh slots by model rank.
    for candidate in ranked:
        add(candidate, require_new_kind=True)
    for candidate in ranked:
        if candidate.candidate_id in selected_ids:
            continue
        add(candidate, require_new_kind=False)
    return selected


def _price_candidate_pool(
    candidates: list[ChallengeCandidate],
    *,
    max_fixtures: int = MAX_PRICE_CHECK_FIXTURES,
) -> list[ChallengeCandidate]:
    """Keep several credible markets per fixture until the price gate."""
    if (
        isinstance(max_fixtures, bool)
        or not isinstance(max_fixtures, int)
        or max_fixtures < 1
    ):
        raise ValueError("max_fixtures must be a positive integer")
    eligible = [
        candidate
        for candidate in candidates
        if candidate_is_forecast_credible(candidate)
        and not market_is_basic_forecast(candidate.market_key)
        and exact_market_target(candidate.market_key) is not None
    ]
    fixture_ids = _ranked_fixture_ids(eligible, limit=max_fixtures)
    return _discovery_candidate_pool(eligible, fixture_ids)


def _forecast_candidate_pool(
    candidates: list[ChallengeCandidate],
) -> list[ChallengeCandidate]:
    """Return credible forecasts without requiring a quote-provider mapping."""

    return [
        candidate
        for candidate in candidates
        if candidate_is_forecast_credible(candidate)
    ]


def _challenge_model_candidate_pool(
    candidates: list[ChallengeCandidate],
) -> list[ChallengeCandidate]:
    """15K model candidates; quote coverage does not affect inclusion."""
    return [candidate for candidate in candidates if candidate_is_15k_model_eligible(candidate)]


def _ranked_fixture_ids(
    candidates: list[ChallengeCandidate],
    *,
    limit: int = MAX_CONTEXT_FIXTURES,
) -> list[int]:
    """Rank fixtures by their strongest price-independent market."""
    best_by_fixture: dict[int, ChallengeCandidate] = {}
    for candidate in candidates:
        current = best_by_fixture.get(candidate.fixture_id)
        if current is None or _candidate_rank(candidate) > _candidate_rank(current):
            best_by_fixture[candidate.fixture_id] = candidate
    return [
        candidate.fixture_id
        for candidate in sorted(
            best_by_fixture.values(),
            key=_candidate_rank,
            reverse=True,
        )[:limit]
    ]


def _context_and_discovery_fixture_ids(
    candidates: list[ChallengeCandidate],
) -> tuple[list[int], list[int]]:
    """Return the immediate context batch and the complete refresh pool."""
    fixture_count = len({candidate.fixture_id for candidate in candidates})
    discovery_fixture_ids = _ranked_fixture_ids(
        candidates,
        limit=fixture_count,
    )
    return (
        discovery_fixture_ids[:MAX_CONTEXT_FIXTURES],
        discovery_fixture_ids,
    )


def _context_scope_facts(
    candidates: list[ChallengeCandidate],
    context_fixture_ids: list[int],
    deferred_fixture_ids: set[int],
) -> dict[str, Any]:
    """Return consumer-safe facts about how much of the model pool was verified.

    A strict context gate can be fail-closed without pretending that every
    modeled fixture received H2H, injury and weather verification. These
    counters deliberately contain no provider messages or model internals.
    """

    base_fixture_ids = {candidate.fixture_id for candidate in candidates}
    selected_fixture_ids = set(context_fixture_ids) & base_fixture_ids
    deferred_ids = set(deferred_fixture_ids) & base_fixture_ids

    def data_is_complete(context: object) -> bool:
        if not isinstance(context, dict):
            return False
        terminal_reasons = {"Spiel hat bereits begonnen", "Anstoßzeit ist ungültig"}
        blocked_reasons = context.get("blocked_reasons")
        if isinstance(blocked_reasons, list) and terminal_reasons.intersection(
            str(reason) for reason in blocked_reasons
        ):
            return True
        required_statuses = {
            "model_transfer": {"passed", "provisional", "blocked"},
            "h2h": {"passed", "blocked", "neutral", "unavailable"},
            "injuries": {"passed", "observed", "blocked", "unavailable"},
            "weather": {"passed", "observed", "blocked", "unavailable"},
        }
        for section, allowed in required_statuses.items():
            value = context.get(section)
            if not isinstance(value, dict) or value.get("status") not in allowed:
                return False
        lineups = context.get("lineups")
        if not isinstance(lineups, dict):
            return False
        if lineups.get("required") is True:
            return lineups.get("status") in {"passed", "required_missing"}
        return lineups.get("status") in {
            "passed",
            "pending",
            "confirmation_due",
            "unavailable",
            "required_missing",
        }

    incomplete_ids: set[int] = set()
    for fixture_id in selected_fixture_ids:
        fixture_candidates = [
            candidate for candidate in candidates if candidate.fixture_id == fixture_id
        ]
        if not fixture_candidates or not all(
            data_is_complete(candidate.context) for candidate in fixture_candidates
        ):
            incomplete_ids.add(fixture_id)

    unchecked_ids = base_fixture_ids - selected_fixture_ids - deferred_ids
    verified_ids = selected_fixture_ids - incomplete_ids
    statuses = {
        str(fixture_id): (
            "verified"
            if fixture_id in verified_ids
            else "data_incomplete"
            if fixture_id in incomplete_ids
            else "deferred"
            if fixture_id in deferred_ids
            else "unchecked"
        )
        for fixture_id in sorted(base_fixture_ids)
    }

    axis_sources = {
        "model_transfer": "challenge_model",
        "h2h": "api_football",
        "injuries": "api_football",
        "weather": "openweathermap",
        "lineups": "api_football",
    }
    provenance: dict[str, Any] = {}
    for fixture_id in sorted(base_fixture_ids):
        fixture_candidates = [
            candidate
            for candidate in candidates
            if candidate.fixture_id == fixture_id
        ]
        contexts = [
            candidate.context
            for candidate in fixture_candidates
            if isinstance(candidate.context, dict)
        ]
        checked_values = sorted(
            {
                str(context.get("checked_at"))
                for context in contexts
                if isinstance(context.get("checked_at"), str)
                and str(context.get("checked_at")).strip()
            }
        )
        axes: dict[str, Any] = {}
        for section, source in axis_sources.items():
            values = [
                context.get(section)
                for context in contexts
                if isinstance(context.get(section), dict)
            ]
            section_checked = sorted(
                {
                    str(value.get("checked_at"))
                    for value in values
                    if isinstance(value.get("checked_at"), str)
                    and str(value.get("checked_at")).strip()
                }
            )
            statuses_for_axis = sorted(
                {
                    str(value.get("status"))
                    for value in values
                    if isinstance(value.get("status"), str)
                    and str(value.get("status")).strip()
                }
            )
            axis: dict[str, Any] = {
                "source": source,
                "statuses": statuses_for_axis,
                "checked_at": section_checked[-1] if section_checked else None,
            }
            availability = sorted(
                {
                    str(value.get("availability"))
                    for value in values
                    if isinstance(value.get("availability"), str)
                    and str(value.get("availability")).strip()
                }
            )
            if availability:
                axis["availability"] = availability
            observed_values = sorted(
                {
                    str(value.get(timestamp_key))
                    for value in values
                    for timestamp_key in ("latest_observed_at", "forecast_at")
                    if isinstance(value.get(timestamp_key), str)
                    and str(value.get(timestamp_key)).strip()
                }
            )
            if observed_values:
                axis["observed_at"] = observed_values[-1]
            axes[section] = axis
        provenance[str(fixture_id)] = {
            "scope_status": statuses[str(fixture_id)],
            "candidate_count": len(fixture_candidates),
            "model_scopes": sorted(
                {
                    str(getattr(candidate, "model_scope", ""))
                    for candidate in fixture_candidates
                    if str(getattr(candidate, "model_scope", "")).strip()
                }
            ),
            "checked_at": checked_values[-1] if checked_values else None,
            "forecast_passed_candidates": sum(
                context.get("forecast_passed", context.get("passed")) is True
                for context in contexts
            ),
            "release_eligible_candidates": sum(
                context.get("release_eligible") is True
                for context in contexts
            ),
            "axes": axes,
        }
    return {
        "base_fixture_count": len(base_fixture_ids),
        "context_verified_fixtures": len(verified_ids),
        "context_data_incomplete_fixtures": len(incomplete_ids),
        "context_unchecked_fixtures": len(unchecked_ids),
        "context_scope_complete": not (
            incomplete_ids or unchecked_ids or deferred_ids
        ),
        "context_fixture_statuses": statuses,
        "context_fixture_provenance": provenance,
    }


def _run_challenge_scan_worker(
    provider: "ChallengeDataProvider",
    league_ids: list[int],
    search_date: date,
    max_fixtures: int,
    progress_cb=None,
) -> dict[str, Any]:
    """Run the 15K model scan without querying bookmaker prices."""
    return scan_daily_challenge(
        provider,
        league_ids,
        search_date,
        max_fixtures,
        progress_cb=progress_cb,
    )


def _candidate_kickoff(candidate: ChallengeCandidate) -> Optional[datetime]:
    """Anpfiff eines Kandidaten als UTC-Datum, sonst None."""
    try:
        kickoff = datetime.fromisoformat(str(candidate.kickoff).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if kickoff.tzinfo is None:
        return None
    return kickoff.astimezone(timezone.utc)


def _load_scheduled_challenge_snapshot(
    scope: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Load the server-timer result without starting another provider scan."""
    try:
        # Local import avoids the module cycle: the automation runner imports
        # the shared challenge scanner, while this consumer is called only
        # after both modules have completed initialization.
        from wettfinder_automation import (
            build_scheduled_challenge_snapshot,
            load_state,
        )

        return build_scheduled_challenge_snapshot(
            load_state(),
            scope=scope,
        )
    except (ImportError, OSError, TypeError, ValueError):
        return None


def _load_next_day_challenge_preview(
    scope: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Tomorrow's read-only 15K preview from the daily artifact, never a provider scan."""
    try:
        from wettfinder_automation import (
            build_next_day_challenge_preview,
            load_state,
        )

        return build_next_day_challenge_preview(load_state(), scope=scope)
    except (ImportError, OSError, TypeError, ValueError):
        return None


def _snapshot_moment(snapshot: object) -> Optional[datetime]:
    if not isinstance(snapshot, dict):
        return None
    try:
        moment = datetime.fromisoformat(
            str(snapshot.get("scanned_at") or "").replace("Z", "+00:00")
        )
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc)


def _prefer_scheduled_snapshot(
    current: object,
    scheduled: object,
    *,
    scope: dict[str, Any],
    now: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """Choose the newer same-scope result while preserving fresh manual work."""
    if not isinstance(scheduled, dict) or scheduled.get("scope") != scope:
        return current if isinstance(current, dict) else None
    if not isinstance(current, dict) or current.get("scope") != scope:
        return scheduled
    current_at = _snapshot_moment(current)
    scheduled_at = _snapshot_moment(scheduled)
    if scheduled_at is None:
        return current
    if current_at is None or scheduled_at > current_at:
        return scheduled
    if scheduled_at == current_at:
        # A quote-only refresh deliberately keeps scanned_at/model revisions.
        # Adopt prices for exactly equal frozen model rows, never replace a
        # browser's manual work, model values, ledger or planning state.
        def models(snapshot):
            result = {}
            for field in ('challenge_model_candidates', 'base_shortlist', 'price_candidates',
                          'forecast_shortlist', 'shortlist'):
                collection = snapshot.get(field)
                if not isinstance(collection, (list, tuple)):
                    continue
                for candidate in collection:
                    if isinstance(candidate, ChallengeCandidate):
                        previous = result.get(candidate.candidate_id)
                        result[candidate.candidate_id] = candidate if previous is None or previous == candidate else False
            return {key: value for key, value in result.items() if value is not False}
        own_models, fresh_models = models(current), models(scheduled)
        targets = [candidate for key, candidate in own_models.items()
                   if key in fresh_models and vars(candidate) == vars(fresh_models[key])]
        if targets:
            old_quotes = deserialize_consensus_map(current.get('reference_quotes'))
            fresh_quotes = deserialize_consensus_map(scheduled.get('reference_quotes'))
            receipts = [quote_receipt(fresh_models[candidate.candidate_id], fresh_quotes[candidate.candidate_id])
                        for candidate in targets if candidate.candidate_id in fresh_quotes]
            merged = latest_reference_quotes(targets, old_quotes, shared_rows=receipts,
                now=now or datetime.now(timezone.utc))
            from market_consensus import _parse_utc
            previous_conflicts = current.get('reference_quote_conflicts')
            previous_conflicts = previous_conflicts if isinstance(previous_conflicts, dict) else {}
            conflicts = {key: stamp for key, stamp in previous_conflicts.items()
                         if key in own_models and _parse_utc(stamp) is not None}
            for candidate in targets:
                key = candidate.candidate_id
                old_quote, new_quote = old_quotes.get(key), fresh_quotes.get(key)
                if (key not in merged and old_quote is not None and new_quote is not None
                        and _parse_utc(old_quote.fetched_at) == _parse_utc(new_quote.fetched_at)):
                    # Keep this ambiguity as price-only session state. Removing
                    # the old quote must not resurrect the conflicting copy on
                    # the next ordinary rerender; only a newer receipt clears it.
                    conflicts[key] = new_quote.fetched_at
                if key in merged and key in conflicts:
                    if _parse_utc(merged[key].fetched_at) <= _parse_utc(conflicts[key]):
                        merged.pop(key)
                    else:
                        conflicts.pop(key)
            retained = {key: quote for key, quote in old_quotes.items()
                        if key not in {candidate.candidate_id for candidate in targets}}
            updated_quotes = {**retained, **merged}
            if updated_quotes != old_quotes or conflicts != previous_conflicts:
                from market_consensus import serialize_consensus_map
                return dict(current, reference_quotes=serialize_consensus_map(updated_quotes),
                            reference_quote_conflicts=conflicts)
    return current


def _auto_recheck_eligible(snapshot: Any, search_date: date) -> bool:
    """Auto-Nachprüfung nur im Wartezustand: nichts freigegeben, aber
    mathematisch tragfähige Kandidaten vorhanden — und nur für heute,
    weil der Live-Kontext erst am Spieltag entsteht."""
    return (
        isinstance(snapshot, dict)
        and not snapshot.get("shortlist")
        and bool(snapshot.get("base_shortlist"))
        and search_date == _challenge_today()
    )


@st.fragment(run_every=AUTO_RECHECK_POLL_SECONDS)
def _scheduled_challenge_refresh_fragment(scope: dict[str, Any]) -> None:
    """Reflect a newer systemd result while the 15K page remains open."""
    from customer_access import require_feature
    require_feature(st, "15k")
    scheduled = _load_scheduled_challenge_snapshot(scope)
    current = st.session_state.get("challenge_snapshot")
    preferred = _prefer_scheduled_snapshot(
        current,
        scheduled,
        scope=scope,
    )
    if preferred is not current and isinstance(preferred, dict):
        st.session_state["challenge_snapshot"] = preferred
        st.session_state.pop("challenge_quote_result", None)
        st.rerun()


def _auto_recheck_scope_allowed(league_ids: list[int]) -> bool:
    """Keep periodic context rescans within a predictable provider budget."""
    return 0 < len(league_ids) <= MAX_AUTO_RECHECK_LEAGUES


def _auto_recheck_decision(
    base_shortlist: list[ChallengeCandidate],
    now: datetime,
    last_attempt: Optional[datetime],
    seen_fixture_ids: set[int],
) -> dict[str, Any]:
    """Reine Entscheidung: Muss der Kontext-Scan jetzt automatisch neu laufen?

    Feuert, wenn ein Shortlist-Spiel neu ins Kontextfenster gerückt ist
    (Anpfiff innerhalb AUTO_RECHECK_WINDOW_MINUTES) oder wenn Spiele im
    Fenster auf verspätet veröffentlichten Kontext warten und der
    Mindestabstand verstrichen ist. Feuert nie öfter als
    AUTO_RECHECK_MIN_GAP_MINUTES und nie für Spiele nach Anpfiff.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    window_end = now + timedelta(minutes=AUTO_RECHECK_WINDOW_MINUTES)
    grace_start = now - timedelta(minutes=5)
    in_window: set[int] = set()
    next_kickoff: Optional[datetime] = None
    for candidate in base_shortlist:
        kickoff = _candidate_kickoff(candidate)
        if kickoff is None:
            continue
        if grace_start <= kickoff <= window_end:
            in_window.add(candidate.fixture_id)
        elif kickoff > window_end and (next_kickoff is None or kickoff < next_kickoff):
            next_kickoff = kickoff
    gap_ok = (
        last_attempt is None
        or (now - last_attempt) >= timedelta(minutes=AUTO_RECHECK_MIN_GAP_MINUTES)
    )
    decision: dict[str, Any] = {
        "due": False,
        "in_window": in_window,
        "next_kickoff": next_kickoff,
        "reason": "",
    }
    if not in_window:
        decision["reason"] = "Kein Shortlist-Spiel im Kontextfenster."
        return decision
    if not gap_ok:
        decision["reason"] = "Mindestabstand zwischen den Prüfläufen noch nicht erreicht."
        return decision
    if in_window - seen_fixture_ids:
        decision["due"] = True
        decision["reason"] = "Neue Shortlist-Spiele sind ins Kontextfenster gerückt."
        return decision
    decision["due"] = True
    decision["reason"] = "Spiele warten im Fenster auf verspäteten Kontext — Nachprüfung fällig."
    return decision


def _refresh_lineup_displays(provider: "ChallengeDataProvider", snapshot: dict[str, Any]) -> int:
    """Lädt bestätigte Aufstellungen für freigegebene Kandidaten nach.

    Leichtgewichtig: nur Fixture-Details, keine Gates, keine Preise — der
    Snapshot und ein laufender Preis-Check bleiben unverändert. Gibt die
    Zahl der Kandidaten zurück, deren Anzeige neu befüllt wurde.
    """
    shortlist = snapshot.get("shortlist") or []
    pending = [
        candidate
        for candidate in shortlist
        if len(((candidate.context or {}).get("lineups") or {}).get("display") or {}) < 2
    ]
    if not pending:
        return 0
    fixture_ids = sorted({candidate.fixture_id for candidate in pending})
    details = provider.details_by_fixture(fixture_ids)
    updated = 0
    for candidate in pending:
        detail = details.get(candidate.fixture_id)
        if not isinstance(detail, dict):
            continue
        display = extract_lineup_display(
            detail.get("lineups"), candidate.home_team_id, candidate.away_team_id
        )
        if not display:
            continue
        context = candidate.context if isinstance(candidate.context, dict) else {}
        lineups_summary = dict(context.get("lineups") or {})
        lineups_summary["display"] = display
        context["lineups"] = lineups_summary
        candidate.context = context
        updated += 1
    return updated


def _lineup_refresh_tick(
    snapshot: dict[str, Any], api_football_key: str, weather_key: Optional[str]
) -> None:
    """Holt bestätigte Aufstellungen nach, sobald sie veröffentlicht sind.

    Das ist nur eine Anzeigeaktualisierung; Modell, Shortlist und Preise
    bleiben unverändert.
    """
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(minutes=5)
    window_end = now + timedelta(minutes=75)
    due = [
        candidate
        for candidate in (snapshot.get("shortlist") or [])
        if len(((candidate.context or {}).get("lineups") or {}).get("display") or {}) < 2
        and (kickoff := _candidate_kickoff(candidate)) is not None
        and window_start <= kickoff <= window_end
    ]
    if not due:
        return
    try:
        last_poll = datetime.fromisoformat(
            str(st.session_state.get("challenge_lineup_poll_at") or "")
        ).astimezone(timezone.utc)
    except (TypeError, ValueError):
        last_poll = None
    if last_poll is not None and (now - last_poll) < timedelta(
        seconds=AUTO_RECHECK_POLL_SECONDS
    ):
        return
    st.session_state["challenge_lineup_poll_at"] = now.isoformat()
    provider = ChallengeDataProvider(api_football_key, weather_key)
    updated = _refresh_lineup_displays(provider, snapshot)
    if updated:
        st.toast("Bestätigte Aufstellungen wurden ergänzt.")
        st.rerun()


@st.fragment(run_every=AUTO_RECHECK_POLL_SECONDS)
def _challenge_auto_recheck_fragment(
    api_football_key: str,
    weather_key: Optional[str],
    league_ids: list[int],
    search_date: date,
    max_fixtures: int,
) -> None:
    """Wartet an Stelle des Nutzers auf frischen Pflichtkontext.

    Sobald Shortlist-Spiele ins Fenster rutschen, prüft die App Ausfälle,
    Wetter und ergänzendes H2H erneut. Das läuft nur, solange nichts freigegeben
    ist und die Seite offen bleibt.
    """
    snapshot = st.session_state.get("challenge_snapshot")
    if not isinstance(snapshot, dict):
        return
    if snapshot.get("shortlist"):
        # Fehlende Namen und Formationen werden nur für die Anzeige nachgeladen.
        _lineup_refresh_tick(snapshot, api_football_key, weather_key)
        return
    if not _auto_recheck_eligible(snapshot, search_date):
        return
    if not _auto_recheck_scope_allowed(league_ids):
        return
    if scan_jobs.get_job(_challenge_job_key()).get("state") == "running":
        return
    now = datetime.now(timezone.utc)
    try:
        last_attempt = datetime.fromisoformat(
            str(st.session_state.get("challenge_auto_recheck_at") or "")
        ).astimezone(timezone.utc)
    except (TypeError, ValueError):
        last_attempt = None
    seen = st.session_state.get("challenge_auto_seen")
    if not isinstance(seen, set):
        seen = set()
    decision = _auto_recheck_decision(
        snapshot["base_shortlist"], now, last_attempt, seen
    )
    if not decision["due"]:
        next_kickoff = decision.get("next_kickoff")
        if next_kickoff is not None:
            st.caption(
                "Automatische Prüfung aktiv: Nächster relevanter Anpfiff um "
                f"{next_kickoff.astimezone(CHALLENGE_TIMEZONE).strftime('%H:%M')} — "
                "die App prüft dann selbstständig erneut, solange diese Seite offen bleibt."
            )
        return
    st.session_state["challenge_auto_recheck_at"] = now.isoformat()
    st.session_state["challenge_auto_seen"] = set(decision["in_window"]) | seen
    provider = ChallengeDataProvider(api_football_key, weather_key)
    scan_jobs.start_job(
        _challenge_job_key(),
        _run_challenge_scan_worker,
        args=(provider, list(league_ids), search_date, max_fixtures),
    )
    st.toast("Neue Spieldaten sind verfügbar. Die Auswahl wird aktualisiert.")
    st.rerun()


def _league_season_segments(
    league_id: int,
    start_date: date,
    end_date: date,
) -> list[tuple[int, date, date]]:
    """Split a short search window whenever the provider season changes."""
    segments: list[tuple[int, date, date]] = []
    segment_start = start_date
    segment_season = current_season_start_year_for_id(league_id, start_date)
    current = start_date + timedelta(days=1)
    while current <= end_date:
        season = current_season_start_year_for_id(league_id, current)
        if season != segment_season:
            segments.append(
                (segment_season, segment_start, current - timedelta(days=1))
            )
            segment_start = current
            segment_season = season
        current += timedelta(days=1)
    segments.append((segment_season, segment_start, end_date))
    return segments


def scan_daily_challenge(
    provider: ChallengeDataProvider,
    league_ids: list[int],
    search_date: date,
    max_fixtures: int,
    *,
    search_end_date: Optional[date] = None,
    market_kinds: Optional[set[str]] = None,
    allow_above_challenge_probability: bool = False,
    candidate_profile: str = CANDIDATE_PROFILE_CHALLENGE,
    max_new_xg_calls: int = XG_MAX_NEW_CALLS_PER_SCAN,
    progress_cb=None,
    original_publication=None,
    capture_live_goal_priors: bool = True,
    form_comparison_capture=None,
    supplemental_capture=None,
) -> dict[str, Any]:
    """Run one explicit, quota-aware scan over at most fourteen days."""
    if not isinstance(allow_above_challenge_probability, bool):
        raise ValueError("allow_above_challenge_probability must be boolean")
    if type(max_new_xg_calls) is not int or not 0 <= max_new_xg_calls <= XG_MAX_NEW_CALLS_PER_SCAN:
        raise ValueError("xG call limit must stay within the scan budget")
    if candidate_profile not in (
        CANDIDATE_PROFILE_CHALLENGE, CANDIDATE_PROFILE_WETTFINDER,
    ):
        raise ValueError("candidate_profile must be challenge or wettfinder")
    capture_priors = capture_live_goal_priors is True and candidate_profile == CANDIDATE_PROFILE_WETTFINDER
    end_date = search_end_date or search_date
    _validate_scan_inputs(league_ids, search_date, max_fixtures, end_date)
    supported_market_kinds = {spec.kind for spec in market_specs()}
    selected_market_kinds = (
        {str(kind).strip() for kind in market_kinds if str(kind).strip()}
        if market_kinds is not None
        else None
    )
    if selected_market_kinds is not None:
        unknown_market_kinds = selected_market_kinds - supported_market_kinds
        if not selected_market_kinds or unknown_market_kinds:
            unknown = ", ".join(sorted(unknown_market_kinds)) or "leere Auswahl"
            raise ValueError(f"Unbekannter Markt-Scope: {unknown}")
    if progress_cb:
        progress_cb(
            0.01,
            f"Scan für {len(league_ids)} Ligen wird vorbereitet",
        )
    fixtures: list[dict[str, Any]] = []
    histories: dict[tuple[int, int], list[dict[str, Any]]] = {}
    coverage: dict[tuple[int, int], dict[str, bool]] = {}
    fixture_competitions: dict[int, tuple[int, int]] = {}
    ambiguous_prior_ids: set[int] = set()

    league_total = len(league_ids)
    for league_index, league_id in enumerate(league_ids):
        league_name = ALTERNATIVE_MARKET_LEAGUES.get(
            league_id,
            f"Liga {league_id}",
        )
        if progress_cb:
            progress_cb(
                0.03 + 0.45 * league_index / league_total,
                f"Liga {league_index + 1}/{league_total}: {league_name}",
            )
        for season, segment_start, segment_end in _league_season_segments(
            league_id,
            search_date,
            end_date,
        ):
            if segment_start == segment_end:
                upcoming = provider.upcoming_fixtures(
                    league_id,
                    season,
                    segment_start,
                )
            else:
                upcoming = provider.upcoming_fixtures_range(
                    league_id,
                    season,
                    segment_start,
                    segment_end,
                )
            if upcoming is None:
                continue
            valid_upcoming = [
                fixture
                for fixture in upcoming
                if _valid_upcoming_fixture(fixture, league_id)
            ]
            invalid_count = len(upcoming) - len(valid_upcoming)
            if invalid_count:
                provider.errors.append(
                    f"Fixtures Liga {league_id}: {invalid_count} ungültige Einträge verworfen"
                )
            fixtures.extend(valid_upcoming)
            for fixture in valid_upcoming:
                fixture_id = fixture["fixture"]["id"]
                competition = league_id, season
                if fixture_competitions.get(fixture_id, competition) != competition:
                    ambiguous_prior_ids.add(fixture_id)
                fixture_competitions[fixture_id] = competition
            if valid_upcoming:
                history = provider.completed_history(
                    league_id,
                    season,
                    valid_upcoming,
                )
                if history and league_id != 5:
                    try:
                        xg_stats = annotate_history_xg(
                            history,
                            league_id,
                            season,
                            provider._background_football_get,
                            max_new_calls=max_new_xg_calls,
                        )
                        if xg_stats.get("coverage", 0.0) < 0.5:
                            provider.errors.append(
                                f"xG Liga {league_id}: nur {xg_stats.get('annotated', 0)}/"
                                f"{xg_stats.get('total', 0)} Spiele mit xG — Tormodell dominant"
                            )
                    except Exception as exc:  # xG ist optional, der Scan läuft ohne weiter
                        provider.errors.append(
                            f"xG Liga {league_id}: Annotation fehlgeschlagen ({exc})"
                        )
                competition = (league_id, season)
                histories[competition] = history or []
                coverage[competition] = provider.coverage(league_id, season)
        if progress_cb:
            progress_cb(
                0.03 + 0.45 * (league_index + 1) / league_total,
                f"Liga {league_index + 1}/{league_total} geladen",
            )

    if progress_cb:
        progress_cb(0.50, "Spiele werden bereinigt und sortiert")
    fixtures.sort(key=lambda item: _fixture_kickoff(item) or datetime.max.replace(tzinfo=timezone.utc))
    unique_fixtures: list[dict[str, Any]] = []
    seen_fixtures: dict[int, dict[str, Any]] = {}
    for fixture in fixtures:
        fixture_id = fixture["fixture"]["id"]
        if fixture_id in seen_fixtures:
            if seen_fixtures[fixture_id] != fixture:
                ambiguous_prior_ids.add(fixture_id)
            provider.errors.append(f"Fixture {fixture_id}: doppelter Provider-Eintrag verworfen")
            continue
        seen_fixtures[fixture_id] = fixture
        unique_fixtures.append(fixture)
    fixtures = unique_fixtures
    if len(fixtures) > max_fixtures:
        provider.errors.append(
            f"Fixture-Limit erreicht: {len(fixtures)} gefunden, "
            f"nur die ersten {max_fixtures} modelliert"
        )
    fixtures = fixtures[:max_fixtures]

    history_items = [
        (competition, history)
        for competition, history in histories.items()
        if history
    ]
    validations: dict[tuple[int, int], dict[str, Any]] = {}
    history_total = len(history_items)
    for history_index, (competition, history) in enumerate(history_items):
        league_id, season = competition
        if progress_cb:
            progress_cb(
                0.52 + 0.09 * history_index / max(1, history_total),
                f"Walk-forward-Validierung {history_index + 1}/{history_total}",
            )
        validations[competition] = _cached_market_validation(
            league_id,
            season,
            history,
        )
    # Audit 2026-10-16 M5: all leagues of this run are known here, so the
    # BH family becomes leagues x markets before any candidate is built.
    validations = _family_adjusted_validations(validations)
    if progress_cb:
        progress_cb(0.61, "Wahrscheinlichkeiten werden kalibriert")
    calibrations: dict[tuple[int, int], dict[str, Any]] = {}
    for history_index, (competition, history) in enumerate(history_items):
        league_id, season = competition
        if progress_cb:
            progress_cb(
                0.61 + 0.09 * history_index / max(1, history_total),
                f"Kalibrierung {history_index + 1}/{history_total}",
            )
        calibrations[competition] = _cached_market_calibration(
            league_id,
            season,
            history,
        )

    fixture_team_histories: dict[int, list[dict[str, Any]]] = {}
    fixture_domestic_profiles: dict[int, tuple[tuple[int, int], ...]] = {}
    continental_fixture_ids = {
        fixture["fixture"]["id"]
        for fixture in fixtures
        if fixture.get("league", {}).get("id") in CONTINENTAL_LEAGUE_IDS
    }
    fallback_targets = []
    for fixture in fixtures:
        league_id = fixture.get("league", {}).get("id")
        if league_id not in CONTINENTAL_LEAGUE_IDS:
            continue
        competition = fixture_competitions.get(fixture["fixture"]["id"])
        if fixture_market_probabilities(
            fixture,
            histories.get(competition, []),
            goal_model=PRODUCTION_GOAL_MODEL,
        ) is None:
            fallback_targets.append(fixture)

    fallback_failed: set[int] = set()
    for fallback_index, fixture in enumerate(fallback_targets):
        fixture_id = fixture["fixture"]["id"]
        if progress_cb:
            progress_cb(
                0.70 + 0.04 * fallback_index / max(1, len(fallback_targets)),
                (
                    "Heimatliga-Historie für UEFA-Spiel "
                    f"{fallback_index + 1}/{len(fallback_targets)}"
                ),
            )
        kickoff = _fixture_kickoff(fixture)
        fixture_search_date = (
            kickoff.astimezone(CHALLENGE_TIMEZONE).date()
            if kickoff is not None
            else search_date
        )
        fallback_data = _continental_team_history(
            provider,
            fixture,
            fixture_search_date,
        )
        league_id = fixture.get("league", {}).get("id")
        team_history = (
            fallback_data.get("fixtures")
            if isinstance(fallback_data, dict)
            else None
        )
        profiles = (
            fallback_data.get("profiles")
            if isinstance(fallback_data, dict)
            else None
        )
        if (
            isinstance(team_history, list)
            and team_history
            and isinstance(profiles, tuple)
            and len(profiles) == 2
            and fixture_market_probabilities(
                fixture,
                histories.get(fixture_competitions.get(fixture_id), []),
                team_history=team_history,
                goal_model=PRODUCTION_GOAL_MODEL,
            )
            is not None
        ):
            fixture_team_histories[fixture_id] = team_history
            fixture_domestic_profiles[fixture_id] = profiles
        else:
            fallback_failed.add(fixture_id)

    fixture_by_id = {
        fixture["fixture"]["id"]: fixture
        for fixture in fixtures
    }
    # UEFA league strength (plan 2026-11-05, step 1). The annotation lives on
    # the fixture itself, so every later model call, the ORIGINAL capture and
    # the shadow see the same adjusted rates. Without an estimate for both
    # source leagues the game keeps no validated transfer model.
    league_strength_missing: set[int] = set()
    for fixture in fixtures:
        fixture.pop("challenge_league_strength", None)  # never reuse a stale annotation
    for fixture_id, profiles in fixture_domestic_profiles.items():
        annotation = (
            league_strength_annotation(profiles[0][0], profiles[1][0])
            if len(profiles) == 2
            else None
        )
        if annotation is None:
            league_strength_missing.add(fixture_id)
        else:
            fixture_by_id[fixture_id]["challenge_league_strength"] = annotation
    transfer_probe = _transfer_probe_validation_map()
    validation_target_fixture_ids: set[int] = set()
    for fixture_id, team_history in fixture_team_histories.items():
        if fixture_id in league_strength_missing:
            continue
        fixture = fixture_by_id[fixture_id]
        competition = fixture_competitions.get(fixture_id)
        probe_candidates = build_fixture_candidates(
            fixture,
            histories.get(competition, []),
            transfer_probe,
            {},
            team_history=team_history,
            goal_model=PRODUCTION_GOAL_MODEL,
            allow_above_challenge_probability=(
                allow_above_challenge_probability
            ),
            candidate_profile=candidate_profile,
        )
        if any(candidate.base_eligible for candidate in probe_candidates):
            validation_target_fixture_ids.add(fixture_id)

    domestic_requests: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for fixture_id, profiles in fixture_domestic_profiles.items():
        if fixture_id not in validation_target_fixture_ids:
            continue
        fixture = fixture_by_id[fixture_id]
        for profile in set(profiles):
            domestic_requests.setdefault(profile, []).append(fixture)

    domestic_validations: dict[tuple[int, int], dict[str, ValidationMetrics]] = {}
    domestic_calibrations: dict[tuple[int, int], dict[str, Any]] = {}
    domestic_total = len(domestic_requests)
    for domestic_index, ((league_id, season), source_fixtures) in enumerate(
        domestic_requests.items()
    ):
        if progress_cb:
            progress_cb(
                0.74 + 0.08 * domestic_index / max(1, domestic_total),
                (
                    "Heimatliga-Validierung "
                    f"{domestic_index + 1}/{domestic_total}"
                ),
            )
        competition = (league_id, season)
        if histories.get(competition):
            history = histories[competition]
            validation = validations.get(competition, {})
            calibration = calibrations.get(competition, {})
        else:
            history = provider.completed_history(
                league_id,
                season,
                source_fixtures,
            ) or []
            validation = (
                _cached_market_validation(league_id, season, history)
                if history
                else {}
            )
            calibration = (
                _cached_market_calibration(league_id, season, history)
                if history
                else {}
            )
        domestic_validations[(league_id, season)] = validation
        domestic_calibrations[(league_id, season)] = calibration

    fixture_validations: dict[int, dict[str, ValidationMetrics]] = {}
    fixture_calibrations: dict[int, dict[str, Any]] = {}
    for fixture_id, profiles in fixture_domestic_profiles.items():
        unique_profiles = list(dict.fromkeys(profiles))
        fixture_validations[fixture_id] = _conservative_validation_map(
            [
                domestic_validations.get(profile, {})
                for profile in unique_profiles
            ]
        )
        fixture_calibrations[fixture_id] = _conservative_calibration_map(
            [
                domestic_calibrations.get(profile, {})
                for profile in unique_profiles
            ]
        )
    provisional_fixture_ids = {
        fixture_id
        for fixture_id, profiles in fixture_domestic_profiles.items()
        if fixture_id in fixture_team_histories
        and fixture_id not in league_strength_missing
        and len(profiles) == 2
        and all(
            bool(domestic_validations.get(profile))
            for profile in profiles
        )
        and bool(fixture_validations.get(fixture_id))
    }

    if progress_cb:
        progress_cb(
            0.82,
            f"{len(fixtures)} Spiele werden mathematisch modelliert",
        )
    all_candidates: list[ChallengeCandidate] = []
    football_recent_results = {}
    live_goal_priors = []
    if original_publication is not None:
        original_publication.freeze(tuple([*fixtures,
            *(row for rows in histories.values() for row in rows),
            *(row for rows in fixture_team_histories.values() for row in rows)]))
    fixture_total = len(fixtures)
    progress_stride = max(1, fixture_total // 20)
    for fixture_index, fixture in enumerate(fixtures):
        fixture_id = fixture["fixture"]["id"]
        competition = fixture_competitions.get(fixture_id)
        validation = (
            fixture_validations.get(fixture_id, {})
            if fixture_id in fixture_team_histories
            else validations.get(competition, {})
        )
        calibration = (
            fixture_calibrations.get(fixture_id, {})
            if fixture_id in fixture_team_histories
            else calibrations.get(competition, {})
        )
        comparison_options = {}
        if form_comparison_capture is not None and fixture_id not in ambiguous_prior_ids and competition is not None:
            league = fixture.get("league")
            kickoff = _fixture_kickoff(fixture)
            if (kickoff is not None and isinstance(league, dict) and league.get("id") == competition[0]
                    and ("season" not in league or _positive_integer(league["season"]) == competition[1])
                    and search_date <= kickoff.astimezone(CHALLENGE_TIMEZONE).date() <= end_date):
                comparison_options["form_comparison_capture"] = form_comparison_capture
        if supplemental_capture is not None and fixture_id not in ambiguous_prior_ids and competition is not None:
            league, kickoff = fixture.get("league"), _fixture_kickoff(fixture)
            if (kickoff is not None and isinstance(league, dict) and league.get("id") == competition[0]
                    and ("season" not in league or _positive_integer(league["season"]) == competition[1])
                    and search_date <= kickoff.astimezone(CHALLENGE_TIMEZONE).date() <= end_date):
                comparison_options["supplemental_capture"] = supplemental_capture
        fixture_candidates = build_fixture_candidates(
            fixture,
            histories.get(competition, []),
            validation,
            calibration,
            team_history=fixture_team_histories.get(fixture_id),
            goal_model=PRODUCTION_GOAL_MODEL,
            model_scope=(
                MODEL_SCOPE_SENIOR_NATIONAL
                if (
                    competition is not None
                    and competition[0] == 5
                    and bool(histories.get(competition))
                    and all(
                        row.get("challenge_senior_national_team") is True
                        for row in histories[competition]
                    )
                )
                else
                MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED
                if competition is not None and competition[0] == 5
                else
                MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST
                if fixture_id in provisional_fixture_ids
                else MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED
                if fixture_id in fixture_team_histories
                else MODEL_SCOPE_SAME_COMPETITION
            ),
            allow_above_challenge_probability=(
                allow_above_challenge_probability
            ),
            candidate_profile=candidate_profile,
            **(original_publication.model_kwargs(decision_at=datetime.now(timezone.utc))
               if original_publication is not None else {}),
            **({"live_goal_prior_capture": live_goal_priors.append}
               if (capture_priors and fixture_id not in ambiguous_prior_ids
                   and _live_goal_prior_target(fixture, competition, search_date, end_date)) else {}),
            **comparison_options,
        )
        if fixture_candidates:
            from football_customer_facts import build_football_recent_results
            recent = build_football_recent_results(fixture,
                fixture_team_histories.get(fixture_id, histories.get(competition, [])),
                as_of=datetime.now(timezone.utc), model_scope=fixture_candidates[0].model_scope)
            if recent is not None:
                football_recent_results[str(fixture_id)] = recent
        if fixture_id in fixture_team_histories:
            strength = fixture.get("challenge_league_strength")
            for candidate in fixture_candidates:
                candidate.reasons.append(
                    "Teamform und Heim/Auswärts-Stichprobe aus den jeweiligen Heimatligen"
                )
                if isinstance(strength, dict):
                    candidate.reasons.append(
                        "Ligastärke aus Europapokal-Duellen eingerechnet: Torerwartung Heim ×"
                        + f"{strength['home_factor']:.2f}".replace(".", ",")
                        + ", Gast ×"
                        + f"{strength['away_factor']:.2f}".replace(".", ",")
                    )
        all_candidates.extend(fixture_candidates)
        if progress_cb and (
            (fixture_index + 1) % progress_stride == 0
            or fixture_index + 1 == fixture_total
        ):
            progress_cb(
                0.82 + 0.02 * (fixture_index + 1) / max(1, fixture_total),
                f"Spiel {fixture_index + 1}/{fixture_total} modelliert",
            )

    # RisikoBet branches from the complete, price-free model output before the
    # normal Wettfinder/15K eligibility gates *and* before a user narrows the
    # normal market catalogue.  The dedicated tab must not silently lose its
    # support signals merely because a separate Wettfinder search selected a
    # different market family.  The adapter keeps only the small support set
    # required to reproduce at most two plausible scenarios per fixture; it
    # never sees or consults a bookmaker quote.
    riskobet_source_candidates = football_risk_source_pool(all_candidates)

    if selected_market_kinds is not None:
        all_candidates = [
            candidate
            for candidate in all_candidates
            if MARKET_BY_KEY[candidate.market_key].kind in selected_market_kinds
        ]

    base_candidates = [candidate for candidate in all_candidates if candidate.base_eligible]
    context_candidates = base_candidates
    riskobet_context_candidates = riskobet_source_candidates
    deferred_context_fixture_ids: set[int] = set()
    if end_date > search_date:
        context_deadline = datetime.now(timezone.utc) + timedelta(
            days=WEATHER_CONTEXT_HORIZON_DAYS
        )
        context_candidates = []
        for candidate in base_candidates:
            kickoff = _candidate_kickoff(candidate)
            if kickoff is not None and kickoff <= context_deadline:
                context_candidates.append(candidate)
            else:
                deferred_context_fixture_ids.add(candidate.fixture_id)
        riskobet_context_candidates = [
            candidate
            for candidate in riskobet_source_candidates
            if (
                (kickoff := _candidate_kickoff(candidate)) is not None
                and kickoff <= context_deadline
            )
        ]
    context_fixture_ids, discovery_fixture_ids = (
        _context_and_discovery_fixture_ids(context_candidates)
    )
    normal_context_fixture_ids = list(context_fixture_ids)
    # Preserve the normal foreground context priority exactly.  RisikoBet may
    # use only otherwise free slots in this bounded batch; remaining fixtures
    # are persisted for the existing background refresher.
    riskobet_fixture_count = len(
        {candidate.fixture_id for candidate in riskobet_context_candidates}
    )
    riskobet_fixture_ids = _ranked_fixture_ids(
        riskobet_context_candidates,
        limit=riskobet_fixture_count,
    )
    if len(context_fixture_ids) < MAX_CONTEXT_FIXTURES:
        selected_context_ids = set(context_fixture_ids)
        context_fixture_ids.extend(
            fixture_id
            for fixture_id in riskobet_fixture_ids
            if fixture_id not in selected_context_ids
        )
        del context_fixture_ids[MAX_CONTEXT_FIXTURES:]
    discovery_fixture_count = len(discovery_fixture_ids)
    # The foreground scan verifies a bounded first batch so it stays
    # responsive.  The complete price-independent candidate pool is persisted
    # below; the systemd timer then refreshes every near-kickoff batch without
    # requiring the page or a second league scan.
    if progress_cb:
        progress_cb(
            0.85,
            f"Pflichtkontext: erster Stapel mit {len(context_fixture_ids)} Spielen",
        )
    injuries = provider.injuries_by_fixture(context_fixture_ids) if context_fixture_ids else {}
    details = provider.details_by_fixture(context_fixture_ids) if context_fixture_ids else {}
    h2h_by_fixture: dict[int, Optional[list[dict[str, Any]]]] = {}
    weather_by_fixture: dict[int, Optional[dict[str, Any]]] = {}
    context_total = len(context_fixture_ids)
    for context_index, fixture_id in enumerate(context_fixture_ids):
        if progress_cb:
            progress_cb(
                0.88 + 0.08 * context_index / max(1, context_total),
                f"H2H und Wetter {context_index + 1}/{context_total}",
            )
        fixture = fixture_by_id[fixture_id]
        teams = fixture.get("teams", {})
        h2h_by_fixture[fixture_id] = provider.h2h(
            teams.get("home", {}).get("id"),
            teams.get("away", {}).get("id"),
        )
        current_detail = details.get(fixture_id)
        weather_by_fixture[fixture_id] = (
            provider.weather(current_detail)
            if isinstance(current_detail, dict)
            else None
        )

    if progress_cb:
        progress_cb(0.96, "Kontextgates werden angewendet")
    context_checked_at = (
        datetime.now(timezone.utc)
        if context_fixture_ids
        else None
    )
    # Apply a fetched fixture context once to both consumers.  Candidate IDs
    # de-duplicate rows that belong to the normal pool and the risk support
    # pool at the same time.
    context_input_by_id = {
        candidate.candidate_id: candidate
        for candidate in [*base_candidates, *riskobet_source_candidates]
    }
    contextualized_all: list[ChallengeCandidate] = []
    invalidated_fixture_ids: set[int] = set()
    for candidate in context_input_by_id.values():
        if candidate.fixture_id not in context_fixture_ids:
            reason = (
                "Pflichtkontext liegt noch außerhalb des Fünf-Tage-Fensters"
                if candidate.fixture_id in deferred_context_fixture_ids
                else "Pflichtkontext wird im Hintergrund nachgeladen"
            )
            candidate.context = {
                "passed": False,
                "forecast_passed": False,
                "release_eligible": False,
                "blocked_reasons": [reason],
            }
            contextualized_all.append(candidate)
            continue
        detail = details.get(candidate.fixture_id) or {}
        if not _reconcile_candidate_fixture(
            candidate, detail,
            now=context_checked_at,
            search_date=search_date,
            search_end_date=end_date,
        ):
            invalidated_fixture_ids.add(candidate.fixture_id)
            contextualized_all.append(candidate)
            continue
        league_coverage = coverage.get(
            fixture_competitions.get(candidate.fixture_id),
            {},
        )
        apply_candidate_context(
            candidate,
            h2h_fixtures=h2h_by_fixture.get(candidate.fixture_id),
            injuries=injuries.get(candidate.fixture_id),
            injury_coverage=bool(league_coverage.get("injuries")),
            weather=weather_by_fixture.get(candidate.fixture_id),
            lineups=(
                detail.get("lineups")
                if isinstance(detail, dict) and league_coverage.get("lineups") is True
                else None
            ),
            now=context_checked_at,
            require_lineups=False,
        )
        contextualized_all.append(candidate)

    contextualized = [
        candidate
        for candidate in contextualized_all
        if candidate.base_eligible
    ]
    contextualized_riskobet_sources = football_risk_source_pool([
        candidate for candidate in contextualized_all
        if candidate.fixture_id not in invalidated_fixture_ids
    ])
    riskobet_context_checked_fixture_ids = sorted(
        {
            candidate.fixture_id
            for candidate in contextualized_riskobet_sources
            if candidate.fixture_id in context_fixture_ids
        }
    )

    forecast_candidates = _forecast_candidate_pool(contextualized)
    # Separate full pool for the normal Wettfinder. Existing 15K shortlist,
    # featured and ticket fields below deliberately keep their prior contract.
    wettfinder_candidates = select_wettfinder_catalog(contextualized, avoid_conflicts=False)
    price_candidates = _price_candidate_pool(contextualized)
    challenge_model_candidates = _challenge_model_candidate_pool(contextualized)
    forecast_shortlist = select_forecast_shortlist(
        forecast_candidates,
        max_candidates=MAX_PUBLIC_FORECASTS,
    )
    basis_forecasts = select_basis_forecasts(
        forecast_candidates,
        max_candidates=MAX_BASIC_FORECASTS,
    )
    shortlist = select_shortlist(
        price_candidates,
        max_candidates=MAX_FEATURED_FORECASTS,
    )
    base_shortlist = sorted(base_candidates, key=_candidate_rank, reverse=True)[:10]
    discovery_candidates = _discovery_candidate_pool(
        base_candidates,
        discovery_fixture_ids,
        candidate_profile=candidate_profile,
    )
    diagnostics = _scan_candidate_diagnostics(
        all_candidates,
        selected_market_kinds,
    )
    context_scope_facts = _context_scope_facts(
        contextualized,
        normal_context_fixture_ids,
        deferred_context_fixture_ids,
    )
    provisional_forecast_candidates = [
        candidate
        for candidate in forecast_candidates
        if candidate.model_scope
        == MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST
    ]
    coverage_notices, operational_errors = _split_provider_messages(provider.errors)
    if progress_cb:
        progress_cb(
            1.0,
            f"Fertig: {len(fixtures)} Spiele, {len(shortlist)} Freigaben",
        )
    return {
        "version": CHALLENGE_SNAPSHOT_VERSION,
        "invalidated_fixture_ids": sorted(invalidated_fixture_ids),
        "football_recent_results": football_recent_results,
        **({"live_goal_priors": {"version": 1, "rows": live_goal_priors}} if capture_priors else {}),
        **({"football_original_capture": original_publication.report()} if original_publication is not None else {}),
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "scope": _scope_signature(
            league_ids,
            search_date,
            max_fixtures,
            end_date,
        ),
        "search_date": search_date.isoformat(),
        "search_end_date": end_date.isoformat(),
        "market_kinds": (
            sorted(selected_market_kinds)
            if selected_market_kinds is not None
            else None
        ),
        "fixture_kickoffs": [
            kickoff.isoformat()
            for kickoff in (
                _fixture_kickoff(fixture)
                for fixture in fixtures
            )
            if kickoff is not None
        ],
        "fixtures_found": len(fixtures),
        "fixtures_modeled": len({candidate.fixture_id for candidate in all_candidates}),
        "modeled_fixture_ids": sorted({candidate.fixture_id for candidate in all_candidates}),
        "continental_fixtures_found": len(continental_fixture_ids),
        "continental_fallback_modeled": len(fixture_team_histories),
        "continental_fallback_failed": len(fallback_failed),
        "continental_league_strength_missing": len(league_strength_missing),
        "continental_validation_fixtures": len(validation_target_fixture_ids),
        "continental_provisional_scope_fixtures": len(
            {
                candidate.fixture_id
                for candidate in base_candidates
                if candidate.model_scope
                == MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST
                and candidate.league_id in CONTINENTAL_LEAGUE_IDS
            }
        ),
        "base_candidates": len(base_candidates),
        "discovery_fixture_count": discovery_fixture_count,
        "context_fixtures": len(normal_context_fixture_ids),
        "deferred_context_fixtures": len(deferred_context_fixture_ids),
        "context_checked_at": (
            context_checked_at.isoformat()
            if context_checked_at is not None
            else None
        ),
        **context_scope_facts,
        "forecast_candidates": len(forecast_candidates),
        "forecast_fixture_count": len(
            {candidate.fixture_id for candidate in forecast_candidates}
        ),
        "provisional_forecast_candidates": len(
            provisional_forecast_candidates
        ),
        "provisional_forecast_fixtures": len(
            {
                candidate.fixture_id
                for candidate in provisional_forecast_candidates
            }
        ),
        "forecast_shortlist": forecast_shortlist,
        "wettfinder_candidates": wettfinder_candidates,
        "basis_forecasts": basis_forecasts,
        "approved_candidates": len(shortlist),
        "shortlist": shortlist,
        "price_candidates": price_candidates,
        "challenge_model_candidates": challenge_model_candidates,
        "price_candidate_count": len(price_candidates),
        "price_fixture_count": len(
            {candidate.fixture_id for candidate in price_candidates}
        ),
        "base_shortlist": base_shortlist,
        "discovery_candidates": discovery_candidates,
        "riskobet_source_candidates": contextualized_riskobet_sources,
        "riskobet_context_checked_fixture_ids": (
            riskobet_context_checked_fixture_ids
        ),
        **diagnostics,
        "coverage_notices": coverage_notices,
        "operational_errors": operational_errors,
        "errors": list(provider.errors),
    }


def refresh_discovered_candidates(
    provider: ChallengeDataProvider,
    candidates: list[ChallengeCandidate],
    search_date: date,
    *,
    now: Optional[datetime] = None,
    max_candidates: int = MAX_PUBLIC_FORECASTS,
) -> dict[str, Any]:
    """Refresh only persisted candidate fixtures, never the full league pool."""
    if not isinstance(search_date, date) or isinstance(search_date, datetime):
        raise ValueError("search_date must be a date")
    if (
        isinstance(max_candidates, bool)
        or not isinstance(max_candidates, int)
        or not 1 <= max_candidates <= MAX_PUBLIC_FORECASTS
    ):
        raise ValueError(
            "max_candidates must be an integer between 1 and "
            f"{MAX_PUBLIC_FORECASTS}"
        )
    if not isinstance(candidates, list) or any(
        not isinstance(candidate, ChallengeCandidate) for candidate in candidates
    ):
        raise ValueError("candidates must contain ChallengeCandidate objects")

    refreshed = [deepcopy(candidate) for candidate in candidates]
    base_candidates = [
        candidate for candidate in refreshed if candidate.base_eligible
    ]
    checked_at = now or datetime.now(timezone.utc)
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=timezone.utc)
    else:
        checked_at = checked_at.astimezone(timezone.utc)
    # The caller may pass persisted pre-gate RisikoBet support rows alongside
    # normal discovery rows.  Refresh their shared fixture context as well,
    # while every normal Wettfinder statistic below remains based only on the
    # base-eligible subset.
    fixture_ids = _ranked_fixture_ids(refreshed)
    if not fixture_ids:
        return {
            "checked_at": checked_at.isoformat(),
            "fixture_ids": [],
            "shortlist": [],
            "forecast_shortlist": [],
            "price_candidates": [],
            "forecast_candidates": 0,
            "forecast_fixture_count": 0,
            "provisional_forecast_candidates": 0,
            "provisional_forecast_fixtures": 0,
            "candidates": [],
            "riskobet_source_candidates": [],
            "riskobet_context_checked_fixture_ids": [],
            "blocked_counts": {},
            "errors": list(provider.errors),
        }

    details = provider.details_by_fixture(fixture_ids)
    injuries = provider.injuries_by_fixture(fixture_ids)
    coverage: dict[int, dict[str, bool]] = {}
    for candidate in refreshed:
        if candidate.fixture_id not in fixture_ids or candidate.league_id in coverage:
            continue
        season = current_season_start_year_for_id(candidate.league_id, search_date)
        coverage[candidate.league_id] = provider.coverage(
            candidate.league_id,
            season,
        )

    representative = {
        candidate.fixture_id: candidate
        for candidate in sorted(refreshed, key=_candidate_rank)
        if candidate.fixture_id in fixture_ids
    }
    h2h_by_fixture: dict[int, Optional[list[dict[str, Any]]]] = {}
    weather_by_fixture: dict[int, Optional[dict[str, Any]]] = {}
    for fixture_id, candidate in representative.items():
        h2h_by_fixture[fixture_id] = provider.h2h(
            candidate.home_team_id,
            candidate.away_team_id,
        )
        detail = details.get(fixture_id)
        weather_by_fixture[fixture_id] = (
            provider.weather(detail) if isinstance(detail, dict) else None
        )

    contextualized_all: list[ChallengeCandidate] = []
    invalidated_fixture_ids: set[int] = set()
    for candidate in refreshed:
        if candidate.fixture_id not in fixture_ids:
            continue
        detail = details.get(candidate.fixture_id)
        if not _reconcile_candidate_fixture(
            candidate, detail, now=checked_at, search_date=search_date,
        ):
            invalidated_fixture_ids.add(candidate.fixture_id)
            contextualized_all.append(candidate)
            continue
        league_coverage = coverage.get(candidate.league_id, {})
        apply_candidate_context(
            candidate,
            h2h_fixtures=h2h_by_fixture.get(candidate.fixture_id),
            injuries=injuries.get(candidate.fixture_id),
            injury_coverage=bool(league_coverage.get("injuries")),
            weather=weather_by_fixture.get(candidate.fixture_id),
            lineups=(
                detail.get("lineups")
                if isinstance(detail, dict)
                and league_coverage.get("lineups") is True
                else None
            ),
            now=checked_at,
            require_lineups=False,
        )
        contextualized_all.append(candidate)

    contextualized = [
        candidate
        for candidate in contextualized_all
        if candidate.base_eligible
    ]
    contextualized_riskobet_sources = football_risk_source_pool([
        candidate for candidate in contextualized_all
        if candidate.fixture_id not in invalidated_fixture_ids
    ])
    riskobet_context_checked_fixture_ids = sorted(
        {
            candidate.fixture_id
            for candidate in contextualized_riskobet_sources
            if candidate.fixture_id in fixture_ids
        }
    )

    forecast_candidates = _forecast_candidate_pool(contextualized)
    wettfinder_candidates = select_wettfinder_catalog(contextualized, avoid_conflicts=False)
    price_candidates = _price_candidate_pool(contextualized)
    forecast_shortlist = select_forecast_shortlist(
        forecast_candidates,
        max_candidates=max_candidates,
    )
    basis_forecasts = select_basis_forecasts(
        forecast_candidates,
        max_candidates=MAX_BASIC_FORECASTS,
    )
    shortlist = select_shortlist(
        price_candidates,
        max_candidates=min(max_candidates, MAX_FEATURED_FORECASTS),
    )
    provisional_forecast_candidates = [
        candidate
        for candidate in forecast_candidates
        if candidate.model_scope
        == MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST
    ]
    blocked_counts: dict[str, int] = {}
    for candidate in contextualized:
        reasons = candidate.blocked_reasons or candidate.context.get(
            "blocked_reasons",
            [],
        )
        for reason in set(reasons):
            blocked_counts[reason] = blocked_counts.get(reason, 0) + 1
    context_scope_facts = _context_scope_facts(contextualized, fixture_ids, set())
    coverage_notices, operational_errors = _split_provider_messages(provider.errors)
    return {
        "checked_at": checked_at.isoformat(),
        "invalidated_fixture_ids": sorted(invalidated_fixture_ids),
        "fixture_ids": fixture_ids,
        "shortlist": shortlist,
        "forecast_shortlist": forecast_shortlist,
        "wettfinder_candidates": wettfinder_candidates,
        "basis_forecasts": basis_forecasts,
        "price_candidates": price_candidates,
        "forecast_candidates": len(forecast_candidates),
        "forecast_fixture_count": len(
            {candidate.fixture_id for candidate in forecast_candidates}
        ),
        "provisional_forecast_candidates": len(
            provisional_forecast_candidates
        ),
        "provisional_forecast_fixtures": len(
            {
                candidate.fixture_id
                for candidate in provisional_forecast_candidates
            }
        ),
        "candidates": contextualized,
        "riskobet_source_candidates": contextualized_riskobet_sources,
        "riskobet_context_checked_fixture_ids": (
            riskobet_context_checked_fixture_ids
        ),
        "blocked_counts": blocked_counts,
        **context_scope_facts,
        "coverage_notices": coverage_notices,
        "operational_errors": operational_errors,
        "errors": list(provider.errors),
    }


# Zählmarkt-Abrechnung: Ecken/Gelbe Karten kommen aus fixtures/statistics,
# NICHT aus dem Endstand. Dieselben Obergrenzen wie beim Historien-Import.
_COUNT_STAT_BOUNDS = {"corners": 40, "yellow_cards": 20}
_COUNT_STAT_TYPES = {"Corner Kicks": "corners", "Yellow Cards": "yellow_cards"}


def _count_stat_value(value: Any, maximum: int) -> Optional[int]:
    """Statistikwert des Providers: strikt nicht-negative ganze Zahl mit Obergrenze."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value.isdigit():
            return None
        value = int(value)
    if not isinstance(value, int) or not 0 <= value <= maximum:
        return None
    return value


def count_stats_from_response(
    data: Any,
    home_team_id: Any,
    away_team_id: Any,
) -> dict[str, int]:
    """Ecken/Gelbe Karten Heim/Auswärts aus einer fixtures/statistics-Antwort.

    Strikte Team-Zuordnung: genau die beiden erwarteten Teams, jedes genau
    einmal. Bei jeder Unklarheit {} — die Abrechnung bleibt dann offen,
    statt auf falschen Zahlen zu entscheiden.
    """
    home_id = _positive_integer(home_team_id)
    away_id = _positive_integer(away_team_id)
    if home_id is None or away_id is None or home_id == away_id:
        return {}
    if not isinstance(data, list) or len(data) != 2:
        return {}
    result: dict[str, int] = {}
    seen: set[int] = set()
    for entry in data:
        if not isinstance(entry, dict):
            return {}
        team = entry.get("team")
        team_id = team.get("id") if isinstance(team, dict) else None
        if team_id not in {home_id, away_id} or team_id in seen:
            return {}
        seen.add(team_id)
        statistics = entry.get("statistics")
        if not isinstance(statistics, list):
            return {}
        prefix = "home" if team_id == home_id else "away"
        for item in statistics:
            if not isinstance(item, dict):
                continue
            family = _COUNT_STAT_TYPES.get(str(item.get("type")))
            if family is None:
                continue
            parsed = _count_stat_value(item.get("value"), _COUNT_STAT_BOUNDS[family])
            if parsed is not None:
                result[f"{family}_{prefix}"] = parsed
    return result


# Endstand nur über reguläre Spielzeit ("FT"). Verlängerung/Elfmeterschießen
# ("AET"/"PEN") wertet der Buchmacher für 90-Minuten-Märkte anders — diese
# Tickets bleiben zur manuellen Abrechnung offen.
SETTLED_STATUSES = {"FT"}
MANUAL_REVIEW_STATUSES = {"PST", "CANC", "ABD", "AWD", "WO"}


def _spec_by_market_selection() -> dict[tuple[str, str], MarketSpec]:
    mapping: dict[tuple[str, str], MarketSpec] = {}
    for spec in market_specs():
        mapping.setdefault((spec.market, spec.selection), spec)
    return mapping


def auto_settle_open_tickets(
    ledger: ChallengeLedger,
    provider: ChallengeDataProvider,
    *,
    max_api_calls: int = 10,
) -> dict[str, int]:
    """Settle pending challenge tickets against final API results.

    A loss remains a real loss. Provider postponement/cancellation/abandonment,
    awarded/walkover states and AET/PEN are not bookmaker settlement rules;
    they stay open until the user confirms the actual credited payout.
    """
    summary = {"won": 0, "lost": 0, "void": 0, "open": 0, "resets": 0}
    try:
        pending = ledger.pending_tickets()
    except Exception:
        return summary
    if not pending:
        return summary
    spec_by_key = _spec_by_market_selection()
    fixture_cache: dict[int, Optional[dict[str, Any]]] = {}
    api_calls = 0

    def fixture_details(fixture_id: int) -> Optional[dict[str, Any]]:
        nonlocal api_calls
        if fixture_id in fixture_cache:
            return fixture_cache[fixture_id]
        if api_calls >= max_api_calls:
            return None
        api_calls += 1
        try:
            data = provider.details_by_fixture([fixture_id])
            fixture_cache[fixture_id] = data.get(fixture_id)
        except Exception:
            fixture_cache[fixture_id] = None
        return fixture_cache[fixture_id]

    stats_cache: dict[int, Optional[dict[str, int]]] = {}

    def count_values(
        fixture_id: int, details: dict[str, Any], kind: str
    ) -> Optional[tuple[int, int]]:
        """Ecken-/Karten-Zählwerte eines FT-Spiels aus der Provider-Statistik.

        Liefert None, wenn der Feed fehlt oder unklar ist — das Leg bleibt
        dann zur manuellen Abrechnung offen, statt auf Toren entschieden
        zu werden.
        """
        nonlocal api_calls
        if fixture_id not in stats_cache:
            if api_calls >= max_api_calls:
                return None
            api_calls += 1
            teams = details.get("teams") or {}
            home_id = _positive_integer((teams.get("home") or {}).get("id"))
            away_id = _positive_integer((teams.get("away") or {}).get("id"))
            cached: Optional[dict[str, int]] = None
            if home_id is not None and away_id is not None:
                try:
                    response = provider.statistics_by_fixture(fixture_id)
                except Exception:
                    response = None
                if response is not None:
                    counts = count_stats_from_response(response, home_id, away_id)
                    cached = counts or None
            stats_cache[fixture_id] = cached
        counts = stats_cache[fixture_id]
        if not counts:
            return None
        if kind in {"corner_total", "team_corners"}:
            pair = (counts.get("corners_home"), counts.get("corners_away"))
        else:
            pair = (counts.get("yellow_cards_home"), counts.get("yellow_cards_away"))
        home_value, away_value = pair
        if home_value is None or away_value is None:
            return None
        return (home_value, away_value)

    for ticket in pending:
        legs = ticket.get("legs") or []
        if not legs:
            summary["open"] += 1
            continue
        leg_wins = 0
        leg_losses = 0
        undecided = False
        for leg in legs:
            market_key = str(leg.get("market_key") or "")
            spec = MARKET_BY_KEY.get(market_key)
            if spec is None:
                # Legacy records may lack a persisted key. They remain manual:
                # inferring settlement semantics after placement is unsafe.
                spec = spec_by_key.get(
                    (str(leg.get("market", "")), str(leg.get("selection", "")))
                )
            fixture_id = leg.get("fixture_id")
            if (
                spec is None
                or fixture_id is None
                or leg.get("settlement_rule_version") != SETTLEMENT_RULE_VERSION
                or leg.get("market_key") != spec.key
                or leg.get("market_kind") != spec.kind
                or leg.get("market_side") != spec.side
                or leg.get("market_threshold") != spec.threshold
                or leg.get("market_low") != spec.low
                or leg.get("market_high") != spec.high
            ):
                undecided = True
                break
            details = fixture_details(int(fixture_id))
            if details is None:
                undecided = True
                break
            fixture_data = details.get("fixture") or {}
            status = str(
                (fixture_data.get("status") or {}).get("short", "")
            ).upper()
            if status in MANUAL_REVIEW_STATUSES:
                undecided = True
                break
            if status not in SETTLED_STATUSES:
                undecided = True
                break
            if spec.kind in COUNT_MARKET_KINDS:
                # Zählmärkte (Ecken, Gelbe Karten) werden NUR mit echten
                # Zählwerten aus der Statistik abgerechnet — niemals mit
                # Toren. Fehlt der Feed, bleibt das Leg offen.
                counts = count_values(int(fixture_id), details, spec.kind)
                if counts is None:
                    undecided = True
                    break
                home, away = counts
            else:
                goals = details.get("goals") or {}
                home, away = goals.get("home"), goals.get("away")
                if (
                    isinstance(home, bool)
                    or isinstance(away, bool)
                    or not isinstance(home, int)
                    or not isinstance(away, int)
                ):
                    undecided = True
                    break
            if market_outcome(spec, home, away):
                leg_wins += 1
            else:
                leg_losses += 1
        if undecided:
            summary["open"] += 1
            continue
        try:
            if leg_losses == 0 and leg_wins == len(legs):
                ledger.settle_ticket(
                    int(ticket["id"]),
                    "WON",
                    source="AUTO_PROVIDER_FT",
                    reason="All persisted legs settled from verified FT data",
                )
                summary["won"] += 1
            else:
                ledger.settle_ticket(
                    int(ticket["id"]),
                    "LOST",
                    source="AUTO_PROVIDER_FT",
                    reason="At least one persisted leg lost on verified FT data",
                )
                summary["lost"] += 1
        except Exception:
            summary["open"] += 1
    return summary


def _auto_settle_feedback(ledger: ChallengeLedger) -> None:
    """Run auto-settlement once per render when tickets are pending."""
    try:
        if not ledger.pending_tickets():
            return
        config = load_app_config(st)
        if not config.api_football_key:
            return
        summary = auto_settle_open_tickets(
            ledger,
            ChallengeDataProvider(config.api_football_key, config.weather_key),
        )
    except Exception:
        return
    if summary.get("lost"):
        st.warning(f"{summary['lost']} Ticket(s) als verloren abgerechnet.")
    if summary.get("won"):
        st.success(f"{summary['won']} Ticket(s) gewonnen und abgerechnet.")
    if summary.get("void"):
        st.info(f"{summary['void']} Ticket(s) storniert — Einsatz zurückgebucht.")


def _render_progress(ledger: ChallengeLedger) -> dict[str, Any]:
    settings = ledger.settings()
    current = settings["current_balance"]
    target = settings["target_balance"]
    start = settings["starting_balance"]
    stake_fraction = settings["stake_fraction"]
    values = (
        ("Guthaben", _format_euro(current)),
        ("Ziel", _format_euro(target)),
        ("Noch offen", _format_euro(max(0.0, target - current))),
        ("Challenge-Einsatz", _format_euro(current * stake_fraction)),
    )
    stats_html = "".join(
        '<div class="bb-challenge-stat">'
        f'<div class="bb-challenge-label">{label}</div>'
        f'<div class="bb-challenge-value">{value}</div>'
        "</div>"
        for label, value in values
    )
    st.markdown(
        f'<div class="bb-challenge-grid">{stats_html}</div>',
        unsafe_allow_html=True,
    )
    st.markdown(milestone_bar_html(current, target, start), unsafe_allow_html=True)
    wins_needed = consecutive_wins_to_target(current, target, 2.5, stake_fraction)
    if current >= target:
        st.success("Ziel erreicht: 15.000 € sind geknackt.")
    elif wins_needed is not None:
        st.caption(
            f"Rechnerisch: {wins_needed} Gewinne in Folge bei Quote 2,50 "
            f"und {int(round(stake_fraction * 100))} % Roll-over bis zum Ziel. Kein Versprechen, nur Mathematik."
        )
    return settings


CHALLENGE_RESULT_LABELS = {
    "PENDING": "Offen",
    "WON": "Gewonnen",
    "LOST": "Verloren",
    "VOID": "Storniert",
}
DEFAULT_MANUAL_SETTLEMENT_REASON = (
    "User confirmed result and bookmaker credit in UI"
)


def _manual_settlement_reason(value: Any) -> str:
    """Return a compact, auditable first-settlement reason."""
    normalized = " ".join(str(value or "").split())
    if len(normalized) > 500:
        raise ValueError("Der Abrechnungsgrund darf höchstens 500 Zeichen haben.")
    return normalized or DEFAULT_MANUAL_SETTLEMENT_REASON


def _bookmaker_adjustment_inputs(ticket, odds, payout, key_prefix):
    """Show a second, amount-bound approval only for an unusual real credit."""
    if odds is None or payout is None:
        return {}, True
    stake_cents = int((Decimal(str(ticket['stake']))*100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    payout_cents = int((Decimal(str(payout))*100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    recorded = dict(stake_cents=stake_cents, played_odds=ticket.get('played_odds'), total_odds=ticket['total_odds'])
    if not ChallengeLedger.payout_needs_confirmation(recorded, odds, payout_cents):
        return {}, True
    binding = hashlib.sha256(json.dumps([
        ticket['id'], ticket.get('ticket_definition_hash'), ticket.get('settled_at'),
        ticket.get('status'), ticket.get('payout'), odds, payout_cents,
    ], separators=(',', ':')).encode()).hexdigest()[:24]
    st.warning('Die Auszahlungsquote oder Gutschrift liegt über der gespeicherten Wette. '
               'Bitte zuerst einen Tippfehler ausschließen; eine echte Buchmacher-Sondergutschrift braucht eine zusätzliche Bestätigung und einen konkreten Grund.')
    confirmed = st.checkbox(
        'Ich bestätige zusätzlich: Genau diese höhere Quote und Gutschrift sind vom Buchmacher geprüft.',
        key=f'{key_prefix}_adjustment_confirmed:{binding}',
    )
    reason = st.text_input('Konkreter Grund der höheren Buchmacher-Gutschrift', max_chars=500,
        key=f'{key_prefix}_adjustment_reason:{binding}')
    ready = confirmed is True and 5 <= len(reason.strip()) <= 500
    return dict(adjustment_confirmed=confirmed, adjustment_reason=reason), ready


def _manual_history_result(
    result: Any,
    actual_payout: Any,
) -> tuple[str, Optional[float]]:
    """Map the historical-result UI and require the real winning credit."""
    statuses = {
        "Gewonnen": "WON",
        "Verloren": "LOST",
        "Storniert": "VOID",
    }
    status = statuses.get(result)
    if status is None:
        raise ValueError("Bitte das Ergebnis laut Buchmacher auswählen.")
    if status != "WON":
        return status, None
    if isinstance(actual_payout, bool):
        raise ValueError("Bei einem Gewinn ist die tatsächliche Gutschrift erforderlich.")
    try:
        payout = float(actual_payout)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(
            "Bei einem Gewinn ist die tatsächliche Gutschrift erforderlich."
        ) from exc
    if not math.isfinite(payout) or payout <= 0.0:
        raise ValueError("Bei einem Gewinn ist die tatsächliche Gutschrift erforderlich.")
    return status, payout


def _ticket_description(ticket: dict[str, Any]) -> str:
    labels: list[str] = []
    for leg in ticket.get("legs") or []:
        if leg.get("manual"):
            label = str(leg.get("label") or "Manuell nachgetragene Wette").strip()
        else:
            match = str(leg.get("match") or "Spiel").strip()
            market = str(leg.get("market") or "Markt").strip()
            selection = str(leg.get("selection") or "Auswahl").strip()
            label = f"{match}: {market} - {selection}"
        if label:
            labels.append(label)
    return " + ".join(labels) or "Wette ohne Beschreibung"


def _render_ledger_notice() -> None:
    notice = st.session_state.pop("challenge_ledger_notice", None)
    if notice:
        st.success(str(notice))


def _render_pending_ticket_actions(
    ledger: ChallengeLedger,
    *,
    key_prefix: str,
) -> bool:
    pending = ledger.pending_tickets()
    if not pending:
        return False

    ticket = pending[0]
    st.subheader("Offene 15K-Wette")
    with st.container(border=True):
        st.markdown(f"**{_ticket_description(ticket)}**")
        st.caption(
            f"Ticket #{ticket['id']} · {ticket['analysis_date']} · "
            f"Einsatz {_format_euro(ticket['stake'])} · "
            f"Gesamtquote {ticket['total_odds']:.2f} · "
            f"mögliche Auszahlung {_format_euro(ticket['stake'] * ticket['total_odds'])}"
        )
        result = st.selectbox(
            "Ergebnis laut Buchmacher",
            ["Gewonnen", "Verloren", "Storniert"],
            index=None,
            placeholder="Bitte Ergebnis auswählen",
            key=f"{key_prefix}_settlement",
        )
        settlement_odds = None
        actual_payout = None
        if result == "Gewonnen":
            settlement_odds = st.number_input(
                "Tatsächliche Auszahlungsquote",
                min_value=1.01,
                max_value=1000.0,
                value=float(ticket["total_odds"]),
                step=0.01,
                format="%.2f",
                key=f"{key_prefix}_settlement_odds",
                help=(
                    "Bei stornierten Kombi-Legs die vom Buchmacher reduzierte "
                    "Quote eintragen."
                ),
            )
            actual_payout = st.number_input(
                "Tatsächliche Buchmacher-Gutschrift",
                min_value=0.01,
                max_value=1_000_000.0,
                value=round(float(ticket["stake"]) * settlement_odds, 2),
                step=0.01,
                format="%.2f",
                key=f"{key_prefix}_settlement_payout",
            )
        settlement_reason_input = st.text_input(
            "Abrechnungsgrund / Legstatus (optional)",
            max_chars=500,
            placeholder=(
                "z. B. Auswahl 2 storniert; Auswahl 1 gewonnen"
            ),
            help=(
                "Bei einer teilweise stornierten Kombi hier festhalten, welche "
                "Auswahl der Buchmacher wie abgerechnet hat."
            ),
            key=f"{key_prefix}_settlement_reason",
        )
        confirmed = st.checkbox(
            "Ich habe Ergebnis und gegebenenfalls Gutschrift beim Buchmacher geprüft.",
            key=f"{key_prefix}_settlement_confirmed",
        )
        adjustment_args, adjustment_ready = _bookmaker_adjustment_inputs(
            ticket, settlement_odds, actual_payout, key_prefix
        )
        if st.button(
            "Ergebnis verbuchen",
            type="primary",
            width="stretch",
            key=f"{key_prefix}_settle_button",
            disabled=result is None or not confirmed or not adjustment_ready,
        ):
            status = {
                "Gewonnen": "WON",
                "Verloren": "LOST",
                "Storniert": "VOID",
            }[result]
            try:
                settled = ledger.settle_ticket(
                    int(ticket["id"]),
                    status,
                    settlement_odds=settlement_odds,
                    actual_payout=actual_payout,
                    source="MANUAL_CONFIRMED",
                    reason=_manual_settlement_reason(settlement_reason_input),
                    **adjustment_args,
                )
                balance = ledger.settings()["current_balance"]
                st.session_state["challenge_ledger_notice"] = (
                    f"Ticket #{settled['id']} als {result.lower()} verbucht. "
                    f"Neues Guthaben: {_format_euro(balance)}."
                )
                st.rerun()
            except ValueError as exc:
                st.warning(str(exc))
    return True


@st.dialog("Vergangene 15K-Wette nachtragen")
def _render_manual_result_dialog(ledger: ChallengeLedger) -> None:
    from customer_access import enabled, require_feature
    if enabled():
        require_feature(st, "15k")
        ledger = _challenge_ledger(storage_scope(st.session_state))
    settings = ledger.settings()
    if ledger.pending_tickets():
        st.warning("Zuerst die offene 15K-Wette abrechnen.")
        return
    suggested_stake = challenge_stake_cap(
        settings["current_balance"],
        settings["stake_fraction"],
    )
    maximum_stake = float(settings["current_balance"])
    if maximum_stake < 0.01:
        st.warning("Kein Challenge-Guthaben für eine Nachtragung verfügbar.")
        return

    st.caption(
        "Für eine Nachtragung zählt der tatsächlich damals gespielte Einsatz. "
        "Der heutige Einsatzanteil begrenzt nur neue 15K-Tickets."
    )

    with st.form("challenge_manual_result_form"):
        bet_date = st.date_input(
            "Wettdatum",
            value=_challenge_today() - timedelta(days=1),
            max_value=_challenge_today(),
        )
        description = st.text_input(
            "Gespielte Wette",
            placeholder="z. B. Team A - Team B: Über 1,5 Tore",
            max_chars=300,
        )
        values = st.columns(2)
        stake = values[0].number_input(
            "Tatsächlicher Einsatz",
            min_value=0.01,
            max_value=maximum_stake,
            value=suggested_stake,
            step=1.0,
            format="%.2f",
        )
        total_odds = values[1].number_input(
            "Tatsächliche Gesamtquote",
            min_value=1.01,
            max_value=100.0,
            value=2.0,
            step=0.01,
            format="%.2f",
        )
        result = st.selectbox(
            "Ergebnis laut Buchmacher",
            ["Gewonnen", "Verloren", "Storniert"],
            index=None,
            placeholder="Bitte Ergebnis auswählen",
        )
        actual_payout = st.number_input(
            "Tatsächliche Buchmacher-Gutschrift bei Gewinn",
            min_value=0.0,
            max_value=1_000_000.0,
            value=0.0,
            step=0.01,
            format="%.2f",
            help=(
                "Bei einem Gewinn die effektiv gutgeschriebene Summe inklusive "
                "Einsatz eintragen. Bei verloren oder storniert wird dieses Feld "
                "nicht verwendet."
            ),
        )
        confirmed = st.checkbox(
            "Ich habe Datum, Einsatz, Quote, Ergebnis und Gutschrift beim Buchmacher geprüft."
        )
        submitted = st.form_submit_button(
            "Wette nachtragen",
            type="primary",
            width="stretch",
        )
    st.caption(
        "Die Nachtragung aktualisiert das Guthaben und bleibt im Verlauf als "
        "manuell erfasst gekennzeichnet."
    )
    if not submitted:
        return
    if not confirmed:
        st.warning("Bitte die geprüften Buchmacherdaten ausdrücklich bestätigen.")
        return
    try:
        status, verified_actual_payout = _manual_history_result(
            result,
            actual_payout,
        )
        ticket_id = ledger.record_manual_result(
            bet_date.isoformat(),
            description,
            stake,
            total_odds,
            status,
            actual_payout=verified_actual_payout,
        )
        balance = ledger.settings()["current_balance"]
        st.session_state["challenge_ledger_notice"] = (
            f"Vergangene Wette #{ticket_id} als {result.lower()} nachgetragen. "
            f"Neues Guthaben: {_format_euro(balance)}."
        )
        st.rerun(scope="app")
    except ValueError as exc:
        st.warning(str(exc))


def _render_account(ledger: ChallengeLedger, settings: dict[str, Any]) -> None:
    st.subheader("Challenge-Konto")
    stake_percent = st.slider(
        "Einsatzanteil je Ticket (%)",
        min_value=5,
        max_value=int(MAX_CHALLENGE_STAKE_FRACTION * 100),
        value=int(round(settings["stake_fraction"] * 100)),
        step=5,
        key="challenge_stake_percent",
    )
    if st.button(
        "Einsatzanteil speichern",
        type="primary",
        width="stretch",
        key="challenge_save_stake_fraction",
    ):
        try:
            ledger.set_stake_fraction(stake_percent / 100.0)
            st.success("Einsatzanteil aktualisiert.")
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))

    preview_fraction = stake_percent / 100.0
    loss_balance = settings["current_balance"] * (1.0 - preview_fraction)
    wins_at_two = consecutive_wins_to_target(
        settings["current_balance"],
        settings["target_balance"],
        2.0,
        preview_fraction,
    )
    wins_at_three = consecutive_wins_to_target(
        settings["current_balance"],
        settings["target_balance"],
        3.0,
        preview_fraction,
    )
    projection = st.columns(3)
    projection[0].metric(
        "Quote 2,00",
        f"{wins_at_two} Siege" if wins_at_two is not None else "nicht erreichbar",
    )
    projection[1].metric(
        "Quote 3,00",
        f"{wins_at_three} Siege" if wins_at_three is not None else "nicht erreichbar",
    )
    projection[2].metric("Saldo nach Verlust", _format_euro(loss_balance))
    if stake_percent > 5:
        st.warning(
            f"{stake_percent} % je Ticket überschreitet den vorsichtigen "
            "Sicherheitswert. Das ist eine bewusst aggressive "
            "Challenge-Simulation und keine professionelle "
            "Echtgeld-Einsatzempfehlung."
        )

    st.divider()
    balance = st.number_input(
        "Guthaben korrigieren",
        min_value=0.0,
        value=float(settings["current_balance"]),
        step=10.0,
        format="%.2f",
        key="challenge_balance_input",
    )
    actions = st.columns(2)
    if actions[0].button("Aktuelles Guthaben setzen", width="stretch"):
        try:
            ledger.set_balance(balance)
            st.success("Guthaben aktualisiert.")
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))
    if actions[1].button("Startwert und Guthaben setzen", width="stretch"):
        try:
            ledger.set_balance(balance, reset_start=True)
            st.success("Start- und aktuelles Guthaben wurden gesetzt.")
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))
    st.caption(
        "Das Ziel bleibt 15.000 €. Der Einsatzanteil wird immer vom aktuellen Guthaben "
        "berechnet; es gibt keine Martingale-Verdopplung nach Verlusten. Manuelle "
        "Einzahlungen oder Korrekturen werden im Kontobuch ausgewiesen. Ein offenes "
        "Ticket muss vor dem nächsten Ticket abgerechnet sein."
    )

    with st.expander("⚙️ Erweitert — Gefahrenzone"):
        st.caption(
            "Setzt die Challenge komplett zurück: Guthaben und Startwert gehen "
            "zurück auf den Anfang. Die bisherige Ticket-Historie bleibt im "
            "Verlauf erhalten. Nur nutzen, wenn die Challenge wirklich neu "
            "starten soll."
        )
        reset_text = st.text_input(
            'Bestätigung 1 von 2: „RESET" eintippen',
            key="challenge_reset_text",
        )
        reset_check = st.checkbox(
            "Bestätigung 2 von 2: Ich verstehe, dass der aktuelle "
            "Challenge-Fortschritt verworfen wird.",
            key="challenge_reset_check",
        )
        if st.button(
            "Challenge endgültig zurücksetzen",
            type="secondary",
            width="stretch",
            key="challenge_reset_button",
        ):
            if reset_text.strip().upper() != "RESET" or not reset_check:
                st.warning("Nicht zurückgesetzt: Beide Bestätigungen sind nötig.")
            else:
                try:
                    fresh = ledger.settings()
                    ledger.set_balance(fresh["starting_balance"], reset_start=True)
                    st.success("Challenge wurde zurückgesetzt — Neustart ab jetzt.")
                    st.rerun()
                except ValueError:
                    st.warning(
                        "Es gibt noch ein offenes Ticket. Erst abrechnen, "
                        "dann zurücksetzen."
                    )


def _render_equity_curve(ledger: ChallengeLedger, settings: dict[str, Any]) -> None:
    """Render the exact account path from the append-only transaction ledger."""
    tickets = ledger.tickets()
    transactions = ledger.transactions()
    settled = [
        ticket
        for ticket in tickets
        if ticket["status"] in ("WON", "LOST", "VOID") and ticket.get("settled_at")
    ]
    start = float(settings["starting_balance"])
    if not transactions:
        st.caption(
            "Noch keine Kontobewegung vorhanden. Jeder spätere Punkt ist eine "
            "echte Buchung — kein Backtest."
        )
        return

    times = [
        _zurich_datetime(item["created_at"]) or item["created_at"]
        for item in transactions
    ]
    balances = [float(item["balance_after"]) for item in transactions]
    marker_colors = []
    for item in transactions:
        if item["kind"] in {"PAYOUT", "VOID_REFUND"}:
            marker_colors.append("#16784b")
        elif item["kind"] == "STAKE":
            marker_colors.append("#b4232f")
        elif item["kind"] in {
            "OPENING_BALANCE",
            "BALANCE_ADJUSTMENT",
            "CHALLENGE_RESET",
        }:
            marker_colors.append("#1d4ed8")
        else:
            marker_colors.append("#66707a")
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=times,
            y=balances,
            mode="lines+markers",
            line={"color": "#16784b", "width": 2},
            marker={"size": 9, "color": marker_colors},
            hovertemplate="%{x|%d.%m.%Y %H:%M}<br>Guthaben: %{y:,.2f} €<extra></extra>",
        )
    )
    figure.add_hline(
        y=float(settings["target_balance"]),
        line_dash="dot",
        line_color="#a45f00",
        annotation_text="Ziel",
        annotation_position="top left",
    )
    figure.add_hline(y=start, line_dash="dot", line_color="#dfe3e7")
    figure.update_layout(
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
        height=280,
        showlegend=False,
        xaxis={"showgrid": False},
        yaxis={"title": "Guthaben €", "gridcolor": "#eceef0"},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})

    wins = sum(ticket["status"] == "WON" for ticket in settled)
    losses = sum(ticket["status"] == "LOST" for ticket in settled)
    decided = wins + losses
    staked_total = sum(float(ticket["stake"]) for ticket in settled)
    betting_net = sum(
        float(ticket["payout"]) - float(ticket["stake"])
        for ticket in settled
    )
    kpis = st.columns(4)
    kpis[0].metric(
        "Wett-P/L",
        f"{betting_net:+,.2f} €".replace(",", "X").replace(".", ",").replace("X", "."),
    )
    kpis[1].metric(
        "Trefferquote",
        f"{wins}/{decided}" if decided else "—",
    )
    kpis[2].metric(
        "ROI auf Einsatz",
        f"{(betting_net / staked_total) * 100:+.1f} %"
        if staked_total > 0
        else "—",
    )
    kpis[3].metric(
        "Netto finanziert",
        _format_euro(settings.get("net_external_funding", 0.0)),
    )


def _render_history(ledger: ChallengeLedger) -> None:
    settings = ledger.settings()
    _render_equity_curve(ledger, settings)
    tickets = ledger.tickets()
    if not tickets:
        st.info("Noch kein Challenge-Ticket eingetragen.")
    transactions = ledger.transactions()
    if transactions:
        with st.expander("Kontobewegungen"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Zeit": _format_time(item["created_at"]),
                            "Art": item["kind"],
                            "Betrag €": item["amount"],
                            "Saldo €": item["balance_after"],
                            "Ticket": item["ticket_id"],
                        }
                        for item in reversed(transactions)
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
    if not tickets:
        return
    frame = pd.DataFrame(
        [
            {
                "ID": ticket["id"],
                "Datum": ticket["analysis_date"],
                "Status": CHALLENGE_RESULT_LABELS.get(ticket["status"], ticket["status"]),
                "Wette": _ticket_description(ticket),
                "Erfasst": (
                    "Nachgetragen"
                    if ticket.get("entry_source") == "MANUAL"
                    else "15K-Tagestipp"
                ),
                "Legs": len(ticket["legs"]),
                "Quote": round(ticket["total_odds"], 2),
                "Einsatz €": ticket["stake"],
                "Auszahlung €": ticket["payout"],
            }
            for ticket in tickets
        ]
    )
    st.dataframe(frame, width="stretch", hide_index=True)

    _render_pending_ticket_actions(ledger, key_prefix="challenge_history")
    settled_tickets = [ticket for ticket in tickets if ticket["status"] != "PENDING"]
    if settled_tickets:
        with st.expander("Abrechnung korrigieren oder zurücknehmen"):
            by_label = {
                f"#{ticket['id']} · {ticket['analysis_date']} · "
                f"{CHALLENGE_RESULT_LABELS.get(ticket['status'], ticket['status'])}": ticket
                for ticket in settled_tickets
            }
            selected_label = st.selectbox(
                "Abgerechnetes Ticket",
                list(by_label),
                key="challenge_correction_ticket",
            )
            selected_ticket = by_label[selected_label]
            correction_action = st.selectbox(
                "Aktion",
                ["Abrechnung korrigieren", "Abrechnung zurücknehmen und wieder öffnen"],
                index=None,
                placeholder="Bitte Aktion auswählen",
                key="challenge_correction_action",
            )
            correction_result = None
            correction_odds = None
            correction_payout = None
            if correction_action == "Abrechnung korrigieren":
                correction_result = st.selectbox(
                    "Korrektes Ergebnis laut Buchmacher",
                    ["Gewonnen", "Verloren", "Storniert"],
                    index=None,
                    placeholder="Bitte Ergebnis auswählen",
                    key="challenge_correction_result",
                )
                if correction_result == "Gewonnen":
                    correction_odds = st.number_input(
                        "Korrekte Auszahlungsquote",
                        min_value=1.01,
                        max_value=1000.0,
                        value=float(
                            selected_ticket.get("settlement_odds")
                            or selected_ticket["total_odds"]
                        ),
                        step=0.01,
                        format="%.2f",
                        key="challenge_correction_odds",
                    )
                    correction_payout = st.number_input(
                        "Korrekte Buchmacher-Gutschrift",
                        min_value=0.01,
                        max_value=1_000_000.0,
                        value=round(
                            float(selected_ticket["stake"]) * correction_odds,
                            2,
                        ),
                        step=0.01,
                        format="%.2f",
                        key="challenge_correction_payout",
                    )
            correction_reason = st.text_input(
                "Begründung",
                max_chars=500,
                placeholder="z. B. Buchmacher hat ein Kombi-Leg storniert",
                key="challenge_correction_reason",
            )
            correction_confirmed = st.checkbox(
                "Ich habe die ursprüngliche Buchung beim Buchmacher erneut geprüft.",
                key="challenge_correction_confirmed",
            )
            adjustment_args, adjustment_ready = _bookmaker_adjustment_inputs(
                selected_ticket, correction_odds, correction_payout, 'challenge_correction'
            )
            action_ready = bool(
                correction_confirmed
                and adjustment_ready
                and len(correction_reason.strip()) >= 5
                and correction_action is not None
                and (
                    correction_action
                    == "Abrechnung zurücknehmen und wieder öffnen"
                    or correction_result is not None
                )
            )
            if st.button(
                "Korrektur verbuchen",
                type="primary",
                disabled=not action_ready,
                key="challenge_correction_submit",
            ):
                try:
                    if correction_action == "Abrechnung korrigieren":
                        corrected_status = {
                            "Gewonnen": "WON",
                            "Verloren": "LOST",
                            "Storniert": "VOID",
                        }[correction_result]
                        ledger.correct_settlement(
                            int(selected_ticket["id"]),
                            corrected_status,
                            settlement_odds=correction_odds,
                            actual_payout=correction_payout,
                            reason=correction_reason,
                            **adjustment_args,
                        )
                    else:
                        ledger.reverse_settlement(
                            int(selected_ticket["id"]),
                            reason=correction_reason,
                        )
                    st.session_state["challenge_ledger_notice"] = (
                        f"Abrechnung von Ticket #{selected_ticket['id']} "
                        "nachvollziehbar korrigiert."
                    )
                    st.rerun()
                except ValueError as exc:
                    st.warning(str(exc))


def _format_kickoff(raw: str) -> str:
    """'2026-07-31T18:30:00+00:00' -> '31.07. 20:30' in Europe/Zurich."""
    moment = _zurich_datetime(raw)
    return moment.strftime("%d.%m. %H:%M") if moment is not None else str(raw or "?")


def _recommendation_day_label(
    raw_search_date: Any,
    *,
    today: Optional[date] = None,
) -> str:
    """Return the day label for the date that was actually scanned."""
    return german_day_label(
        raw_search_date,
        today=today or _challenge_today(),
    )


def _shortlist_frame(shortlist: list[ChallengeCandidate]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Anpfiff": _format_kickoff(candidate.kickoff),
                "Match": f"{candidate.home_team} vs {candidate.away_team}",
                "Markt": candidate.market,
                "Auswahl": candidate.selection,
                "Modell %": round(candidate.probability * 100, 1),
                "Konservativ %": round(candidate.conservative_probability * 100, 1),
                "Evidenz": candidate.evidence_score,
                "Value-Grenze": round(candidate.minimum_odds, 2),
            }
            for candidate in shortlist
        ]
    )


def _shortlist_counts(shortlist: list[ChallengeCandidate]) -> tuple[int, int]:
    """Return market and unique-fixture counts for an honest UI summary."""
    return len(shortlist), len({candidate.fixture_id for candidate in shortlist})


def scan_no_result_copy(
    snapshot: dict[str, Any],
    *,
    day_label: str,
    recommendation_label: str,
) -> tuple[str, str]:
    """Explain the furthest completed gate instead of blaming skipped checks."""
    found = int(snapshot.get("fixtures_found") or 0)
    modeled = int(snapshot.get("fixtures_modeled") or 0)
    market_candidates = int(snapshot.get("market_candidates") or 0)
    base_candidates = int(snapshot.get("base_candidates") or 0)
    context_fixtures = int(snapshot.get("context_fixtures") or 0)
    deferred_context = int(snapshot.get("deferred_context_fixtures") or 0)
    headline = f"{day_label} keine belastbare {recommendation_label}."

    if found <= 0:
        detail = "Im gewählten Zeitraum wurden keine verwertbaren Spiele gefunden."
    elif modeled <= 0:
        detail = (
            f"{found} Spiele wurden gefunden, aber für keines reichte die Statistik "
            "für eine Modellbewertung."
        )
    elif market_candidates > 0 and base_candidates <= 0:
        detail = (
            f"{market_candidates} Marktkandidaten aus {modeled} modellierten Spielen "
            "scheiterten bereits an Modell- oder Walk-forward-Prüfungen. H2H, "
            "Ausfälle und Wetter wurden deshalb nicht abgefragt."
        )
    elif base_candidates > 0 and context_fixtures <= 0 and deferred_context > 0:
        detail = (
            f"{base_candidates} Marktkandidaten bestanden die Modellprüfung, liegen "
            "aber noch außerhalb des verfügbaren Kontextfensters."
        )
    elif base_candidates > 0:
        detail = (
            f"{base_candidates} Marktkandidaten bestanden die Modellprüfung; "
            f"für {context_fixtures} Spiele wurde Live-Kontext geprüft. Dort blieb "
            "keine Auswahl freigabefähig."
        )
    else:
        detail = (
            f"{found} Spiele wurden gefunden und {modeled} modelliert, aber es "
            "entstand kein freigabefähiger Marktkandidat."
        )
    return headline, detail


def render_football_scan_diagnostics(
    snapshot: dict[str, Any],
    *,
    approved_count: Optional[int] = None,
) -> None:
    """Render the shared football gate and market coverage audit."""
    approved = (
        int(snapshot.get("approved_candidates") or 0)
        if approved_count is None
        else int(approved_count)
    )
    metric_values = (
        ("Spiele gefunden", int(snapshot.get("fixtures_found") or 0)),
        ("Spiele modelliert", int(snapshot.get("fixtures_modeled") or 0)),
        ("Marktprüfungen", int(snapshot.get("market_candidates") or 0)),
        ("Modell bestanden", int(snapshot.get("base_candidates") or 0)),
        ("Kontext-Spiele", int(snapshot.get("context_fixtures") or 0)),
        ("Freigegeben", approved),
    )
    for offset in range(0, len(metric_values), 3):
        columns = st.columns(3)
        for column, (label, value) in zip(columns, metric_values[offset : offset + 3]):
            column.metric(label, value)

    deferred_context = int(snapshot.get("deferred_context_fixtures") or 0)
    if deferred_context:
        st.caption(
            f"{deferred_context} spätere Spiele liegen noch außerhalb des "
            "verfügbaren Kontextfensters."
        )
    continental = int(snapshot.get("continental_fixtures_found") or 0)
    if continental:
        fallback_modeled = int(snapshot.get("continental_fallback_modeled") or 0)
        fallback_failed = int(snapshot.get("continental_fallback_failed") or 0)
        message = (
            f"UEFA-Qualifikation: {continental} Spiele gefunden, "
            f"{fallback_modeled} mit Heimatliga-Historie modelliert"
        )
        if fallback_failed:
            message += f", {fallback_failed} ohne ausreichende Teamstichprobe"
        st.caption(message + ".")

    configured = int(snapshot.get("configured_market_definitions") or 0)
    modeled = int(snapshot.get("modeled_market_definitions") or 0)
    coverage = snapshot.get("market_coverage")
    if isinstance(coverage, list) and coverage:
        st.markdown("**Geprüfte Wettarten**")
        st.caption(
            f"{modeled} von {configured} konfigurierten Marktdefinitionen konnten "
            "für mindestens ein Spiel berechnet werden."
        )
        coverage_frame = pd.DataFrame(
            [
                {
                    "Wettart": item.get("label"),
                    "Ausprägungen": item.get("details"),
                    "Konfiguriert": item.get("configured", 0),
                    "Berechnet": item.get("modeled", 0),
                    "Prüfungen": item.get("candidates", 0),
                }
                for item in coverage
            ]
        )
        st.dataframe(coverage_frame, width="stretch", hide_index=True)

    model_blocked_counts = snapshot.get("model_blocked_counts")
    if not isinstance(model_blocked_counts, dict):
        model_blocked_counts = snapshot.get("blocked_counts")
    if isinstance(model_blocked_counts, dict) and model_blocked_counts:
        st.markdown("**Modell- und Validierungssperren**")
        st.caption(
            "Gezählt werden Marktkandidaten; ein Kandidat kann mehrere Sperrgründe haben."
        )
        st.dataframe(
            pd.DataFrame(
                [
                    {"Sperrgrund": reason, "Marktkandidaten": count}
                    for reason, count in sorted(
                        model_blocked_counts.items(),
                        key=lambda item: item[1],
                        reverse=True,
                    )
                ]
            ),
            width="stretch",
            hide_index=True,
        )

    context_blocked_counts = snapshot.get("context_blocked_counts")
    if isinstance(context_blocked_counts, dict) and context_blocked_counts:
        st.markdown("**Kontextsperren**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Sperrgrund": reason, "Marktkandidaten": count}
                    for reason, count in sorted(
                        context_blocked_counts.items(),
                        key=lambda item: item[1],
                        reverse=True,
                    )
                ]
            ),
            width="stretch",
            hide_index=True,
        )

    transfer_only = int(snapshot.get("transfer_only_candidates") or 0)
    transfer_examples = snapshot.get("transfer_only_examples")
    if transfer_only and isinstance(transfer_examples, list):
        st.markdown("**Nur am UEFA-Transfergate gesperrt - keine Empfehlungen**")
        st.caption(
            f"{transfer_only} Marktkandidaten bestanden die übrigen Modellprüfungen. "
            "Ihr Heimatliga-Modell ist für UEFA-Duelle noch nicht historisch validiert; "
            "der Live-Kontext wurde daher nicht geprüft."
        )
        if transfer_examples:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Spiel": item.get("match"),
                            "Markt": item.get("market"),
                            "Auswahl": item.get("selection"),
                            "Konservativ %": item.get("conservative_percent"),
                            "Evidenz": item.get("evidence"),
                        }
                        for item in transfer_examples
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

    coverage_notices = snapshot.get("coverage_notices")
    if isinstance(coverage_notices, list) and coverage_notices:
        st.caption("Datenabdeckung: " + " | ".join(map(str, coverage_notices)))
    operational_errors = snapshot.get("operational_errors")
    if isinstance(operational_errors, list) and operational_errors:
        st.warning(
            f"{len(operational_errors)} technische Provider-Prüfungen waren unvollständig."
        )
        st.dataframe(
            pd.DataFrame({"Provider-Meldung": operational_errors}),
            width="stretch",
            hide_index=True,
        )


def _render_candidate_context(candidate: ChallengeCandidate) -> None:
    context = candidate.context
    h2h = context.get("h2h", {})
    injury_fact = football_injury_fact(context, candidate.home_team, candidate.away_team,
                                      now=datetime.now(timezone.utc))
    weather = context.get("weather", {})
    checks = st.columns(3)
    h2h_hits = h2h.get("hits")
    h2h_matches = int(h2h.get("matches") or 0)
    if h2h.get("status") == "neutral":
        h2h_value = f"Neutral ({h2h_matches})"
    elif h2h_hits is not None:
        h2h_value = f"{h2h_hits}/{h2h_matches}"
    else:
        h2h_value = "n/a"
    checks[0].metric(
        "H2H",
        h2h_value,
        help=h2h.get("reason"),
    )
    checks[1].metric(
        injury_fact.label,
        injury_fact.value,
        help="\n".join(injury_fact.details),
    )
    checks[2].metric(
        "Wetter",
        f"{weather.get('temperature_c', 'n/a')} °C",
    )
    lineup_display = (context.get("lineups") or {}).get("display") or {}
    if lineup_display:
        with st.expander("Bestätigte Aufstellungen", expanded=False):
            lineup_cols = st.columns(2)
            for col, side, team_name in (
                (lineup_cols[0], "home", candidate.home_team),
                (lineup_cols[1], "away", candidate.away_team),
            ):
                info = lineup_display.get(side)
                if not info:
                    col.caption(f"{team_name}: noch nicht veröffentlicht")
                    continue
                formation = f" ({info['formation']})" if info.get("formation") else ""
                col.markdown(f"**{team_name}**{formation}")
                if info.get("coach"):
                    col.caption(f"Coach: {info['coach']}")
                col.markdown(
                    "\n".join(
                        f"{index}. {name}"
                        for index, name in enumerate(info.get("starters", []), start=1)
                    )
                )
    else:
        st.caption("Aufstellungen: noch nicht veröffentlicht")


def _automatic_challenge_ticket(
    shortlist: list[ChallengeCandidate],
    reference_quotes: dict[str, MarketConsensus],
    *,
    now: Optional[datetime] = None,
) -> tuple[
    Optional[QuotedTicket],
    dict[str, Any],
    dict[str, MarketConsensus],
]:
    """Return ticket, statuses and its exact approved provider evidence."""
    decision_now = now or datetime.now(timezone.utc)
    odds_by_candidate: dict[str, float] = {}
    metadata_by_candidate: dict[str, dict[str, Any]] = {}
    approved_quotes: dict[str, MarketConsensus] = {}
    statuses = {}
    for candidate in shortlist:
        quote = reference_quotes.get(candidate.candidate_id)
        if not challenge_quote_matches_candidate(quote, candidate):
            quote = None
        status = wettfinder_reference_price_status(
            quote,
            candidate.minimum_odds,
            candidate=candidate,
            now=decision_now,
        )
        statuses[candidate.candidate_id] = status
        approved_quote = wettfinder_consensus(quote, now=decision_now)
        if approved_quote is None or status.usable_odds is None:
            continue
        usable_odds = status.usable_odds
        if floor_only_pricing():
            # The floor reads every quote of the last 24 hours (best offer); a
            # ticket leg is priced only at the executable offer of the fresh
            # consensus, the one the ledger persists and verifies. The rendered
            # price check names that same offer.
            executable = approved_quote.executable_point
            if executable is None:
                continue
            usable_odds = executable.odds
            statuses[candidate.candidate_id] = dataclass_replace(
                status,
                usable_odds=executable.odds,
                bookmaker=executable.bookmaker,
                bookmaker_id=executable.bookmaker_id,
                observed_at=executable.observed_at,
            )
        approved_quotes[candidate.candidate_id] = approved_quote
        odds_by_candidate[candidate.candidate_id] = usable_odds
        metadata_by_candidate[candidate.candidate_id] = {
            "source": approved_quote.source,
            "quoted_at": approved_quote.quoted_at,
            "fetched_at": approved_quote.fetched_at,
            "bookmaker_count": approved_quote.bookmaker_count,
            # Persist the exact executable offer as the lower edge of the
            # ticket evidence. Q25 remains an internal consensus threshold,
            # never a price that a user could actually play.
            "quote_low": usable_odds,
            "quote_high": approved_quote.best_odds,
        }
    return (
        select_quoted_ticket(
            shortlist,
            odds_by_candidate,
            quote_metadata_by_candidate=metadata_by_candidate,
            now=decision_now,
        ),
        statuses,
        approved_quotes,
    )


def _ticket_probability_display(ticket: Any) -> tuple[float, float]:
    """Return the decision-grade stress probability before the model estimate."""
    return ticket_stress_probability(ticket), float(ticket.joint_probability)


def _played_ticket_notice(
    ticket: Any,
    *,
    suggested_stake: float,
    played_total_odds: float,
    played_stake: float,
    price_is_valid: bool,
) -> tuple[str, str]:
    """Keep the visual tip status bound to the user's actual executable terms."""
    if price_is_valid:
        return (
            "success",
            f"15K-TIPP: {len(ticket.legs)} Spiel(e) @ tatsächlicher Gesamtquote "
            f"{played_total_odds:.2f} | tatsächlicher Einsatz {played_stake:.2f} €. "
            "Auswahl, Modell, Istquote und Isteinsatz bestehen die Prüfungen.",
        )
    return (
        "info",
        f"REFERENZVORSCHLAG: {len(ticket.legs)} Spiel(e) @ Referenz-Gesamtquote "
        f"{ticket.total_odds:.2f} | Referenzeinsatz {suggested_stake:.2f} €. "
        "Die eingegebene Istquote oder der Isteinsatz ist so nicht als "
        "15K-Tipp freigegeben.",
    )


def _render_challenge_candidate(
    candidate: ChallengeCandidate,
    quote: Optional[MarketConsensus],
    status,
    index: int,
) -> None:
    best_point = (
        max(quote.points, key=lambda point: point.odds)
        if quote is not None and quote.points
        else None
    )
    observed_point = (
        quote.executable_point
        if quote is not None and status.code == "PLAYABLE"
        else best_point
    )
    st.markdown(f"### {index}. {candidate.market}: {candidate.selection}")
    st.caption(f"{candidate.home_team} vs {candidate.away_team}")
    summary = st.columns(4)
    summary[0].metric("Modell", f"{candidate.probability * 100:.1f} %")
    summary[1].metric(
        "Vorsichtige Prognose",
        f"{candidate.conservative_probability * 100:.1f} %",
    )
    summary[2].metric(
        "Value-Grenze",
        f"{candidate.minimum_odds:.2f}",
        help=(
            "Preis, ab dem die vorsichtige Modellrechnung den Zielwert erreicht; "
            "keine erwartete oder übliche Buchmacherquote."
        ),
    )
    summary[3].metric(
        "Beobachtete Anbieterquote",
        f"{observed_point.odds:.2f}" if observed_point is not None else "offen",
        help=(
            f"Tatsächlich beobachtetes Angebot bei {observed_point.bookmaker}. "
            f"Die interne Konsensschwelle {quote.conservative_odds:.2f} ist nur "
            "eine Plausibilitätsprüfung und keine angebotene Quote."
            if observed_point is not None and quote is not None
            else "Es liegt noch kein exakt passendes Anbieterangebot vor."
        ),
    )
    if status.code == "PLAYABLE" and quote is not None:
        st.success(
            f"PASSENDE ANBIETERQUOTE: {status.usable_odds:.2f} bei "
            f"{status.bookmaker or 'dem bestätigten Anbieter'}. Die Auswahl wird "
            "erst als 15K-Tagestipp angezeigt, wenn auch das gesamte Ticket passt."
        )
    elif status.code == "BORDERLINE" and quote is not None:
        st.info(
            f"MODELL-AUSWAHL BLEIBT: Nur einzelne Anbieter erreichen "
            f"die Value-Grenze {candidate.minimum_odds:.2f}; der Preis ist deshalb "
            "noch nicht zuverlässig bestätigt."
        )
    elif status.code == "TOO_LOW" and quote is not None:
        st.info(
            f"MODELL-AUSWAHL BLEIBT: Die beste beobachtete Anbieterquote "
            f"{quote.best_odds:.2f}"
            f"{f' bei {best_point.bookmaker}' if best_point is not None else ''} "
            f"liegt unter der Value-Grenze "
            f"{candidate.minimum_odds:.2f}. Die Grenze ist keine erwartete "
            "Buchmacherquote. Nicht zu diesem Preis spielen."
        )
    else:
        reason = {
            "THIN": "Zu wenige Anbieter für eine automatische Preisfreigabe",
            "STALE": "Der Marktvergleich ist nicht mehr aktuell",
            "UNAVAILABLE": "Aktuell liegt keine exakt passende Vergleichsquote vor",
            "INVALID_MINIMUM": "Die Value-Grenze ist nicht belastbar",
            "EDGE_CAP": "Das Modell liegt zu weit über dem Marktkonsens (Kappung aktiv)",
        }.get(status.code, "Keine automatische Preisfreigabe")
        st.info(
            f"MODELL-AUSWAHL: {candidate.selection}. {reason}. Ohne "
            "belastbaren Preis kann der mögliche Spielausgang gezeigt, aber "
            "kein Einsatz bewertet werden."
        )
    _render_candidate_context(candidate)


def _render_price_check(
    snapshot: dict[str, Any],
    ledger: ChallengeLedger,
    settings: dict[str, Any],
) -> None:
    shortlist: list[ChallengeCandidate] = snapshot["shortlist"]
    displayed_candidates: list[ChallengeCandidate] = coherent_consumer_forecasts(merge_consumer_forecast_catalog(
        snapshot.get("forecast_shortlist") or shortlist,
        snapshot.get("basis_forecasts"),
    ), model_clock=snapshot.get('scanned_at'))
    if not displayed_candidates:
        st.info("Für diesen Spieltag gibt es aktuell keinen 15K-Tipp.")
        st.caption(
            "Aktuell erfüllt keine Auswahl alle Voraussetzungen für einen "
            "15K-Tipp."
        )
        return

    price_decision_now = datetime.now(timezone.utc)
    raw_quotes = deserialize_consensus_map(snapshot.get('reference_quotes'))
    raw_quotes = latest_reference_quotes(displayed_candidates, raw_quotes,
        shared_rows=read_shared_quote_rows(), now=price_decision_now,
        blocked_at=snapshot.get('reference_quote_conflicts'))
    displayed_candidates = [candidate for candidate in displayed_candidates
                            if publication_allowed(
                                raw_quotes.get(candidate.candidate_id), candidate=candidate, now=price_decision_now)]
    if not displayed_candidates:
        st.info('Aktuell keine passende 15K-Auswahl.')
        return
    all_price_candidates: list[ChallengeCandidate] = (
        snapshot.get("price_candidates") or shortlist
    )
    price_candidates_by_id = {
        candidate.candidate_id: candidate
        for candidate in all_price_candidates
    }
    # A quote may annotate a visible forecast, but an invisible lower-ranked
    # candidate must never become the actual ticket merely because its price
    # happens to pass.
    price_candidates = [
        price_candidates_by_id[candidate.candidate_id]
        for candidate in displayed_candidates
        if candidate.candidate_id in price_candidates_by_id
    ]
    reference_quotes = raw_quotes
    displayed_by_id = {
        candidate.candidate_id: candidate
        for candidate in displayed_candidates
    }
    reference_quotes = {
        candidate_id: quote
        for candidate_id, quote in reference_quotes.items()
        if challenge_quote_matches_candidate(
            quote,
            displayed_by_id.get(candidate_id),
        )
    }
    primary_candidates, extreme_short_candidates = partition_consumer_forecasts(
        displayed_candidates,
        quote_for=lambda candidate: reference_quotes.get(candidate.candidate_id),
        price_status_for=reference_price_status,
    )
    featured_candidates, additional_candidates = (
        partition_consumer_featured_forecasts(
            primary_candidates,
            max_featured=MAX_FEATURED_FORECASTS,
        )
    )
    ticket, statuses, approved_reference_quotes = _automatic_challenge_ticket(
        price_candidates,
        reference_quotes,
        now=price_decision_now,
    )
    display_reference_quotes = {
        candidate_id: effective_quote
        for candidate_id, quote in reference_quotes.items()
        if (
            effective_quote := wettfinder_consensus(
                quote,
                now=price_decision_now,
            )
        )
        is not None
    }

    st.subheader("Auswahlen und Quoten")
    if primary_candidates:
        st.caption(
            "Modell-Auswahlen. Ein 15K-Ticket benötigt zusätzlich bestätigte "
            "Modell-, Kontext- und Preisprüfungen."
        )
    else:
        st.info(
            "Keine nützliche Hauptauswahl: Die berechneten Prognosen haben nur "
            "bestätigte Extrem-Kurzquoten. Sie bleiben unten sichtbar."
        )
    if any(
        MARKET_BY_KEY[candidate.market_key].kind in COUNT_MARKET_KINDS
        for candidate in price_candidates
    ):
        st.warning(
            "Bei Ecken und Karten können Abrechnungsregeln zwischen Anbietern "
            "abweichen. Auswahl und Linie müssen beim eigenen Anbieter identisch sein."
        )

    def render_rows(rows: list[ChallengeCandidate], *, start_index: int) -> None:
        for offset, candidate in enumerate(rows):
            index = start_index + offset
            status = statuses.get(candidate.candidate_id)
            if status is None:
                status = wettfinder_reference_price_status(
                    reference_quotes.get(candidate.candidate_id),
                    candidate.minimum_odds,
                    candidate=candidate,
                    now=price_decision_now,
                )
            _render_challenge_candidate(
                candidate,
                display_reference_quotes.get(candidate.candidate_id),
                status,
                index,
            )
            if offset < len(rows) - 1:
                st.divider()

    featured_ids = {row.candidate_id for row in featured_candidates}
    index = 1
    for label, rows in group_consumer_markets_by_fixture(featured_candidates + additional_candidates):
        # One closable block per game, including its highlighted selection.
        # Team labels are plain text, not externally supplied Markdown links.
        label = label.replace("\\", "\\\\")
        for char in "[]()*_`":
            label = label.replace(char, "\\" + char)
        with st.expander(f"{label} · {len(rows)} Auswahlen",
                         expanded=any(row.candidate_id in featured_ids for row in rows)):
            render_rows(rows, start_index=index)
        index += len(rows)

    if extreme_short_candidates:
        with st.expander(
            f"Sehr kurze Quoten – {len(extreme_short_candidates)} Modellprognosen",
            expanded=False,
        ):
            st.caption(
                "Kein Modellurteil wurde gelöscht. Diese Märkte liegen selbst "
                "beim besten beobachteten Anbieter unter Quote 1,25 und belegen "
                "deshalb keinen prominenten Wett-Auswahlplatz."
            )
            render_rows(
                extreme_short_candidates,
                start_index=len(primary_candidates) + 1,
            )

    if ticket is None:
        st.warning(
            "Aktuell gibt es keinen 15K-Tagestipp: Kein automatisch geprüfter "
            "Preis ergibt ein freigegebenes Ticket zwischen Quote 2,00 und 3,00."
        )
        return

    current_balance = settings["current_balance"]
    stake_fraction = settings["stake_fraction"]
    suggested_stake = ticket_stake(ticket, current_balance, stake_fraction)
    reference_risk_stake = risk_managed_ticket_stake(ticket, current_balance)
    if suggested_stake <= 0:
        st.error("Kein risikoseitig freigegebener Challenge-Einsatz für diesen Tipp.")
        return

    st.subheader("15K-Tagestipp")
    stress_probability, model_joint_probability = _ticket_probability_display(ticket)
    ticket_metrics = st.columns(4)
    ticket_metrics[0].metric("Spiele", len(ticket.legs))
    ticket_metrics[1].metric("Gesamtquote", f"{ticket.total_odds:.2f}")
    ticket_metrics[2].metric(
        "Vorsichtige Kombi-Chance",
        f"{stress_probability * 100:.1f} %",
    )
    ticket_metrics[3].metric(
        "Empfohlener Einsatz",
        _format_euro(suggested_stake),
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Match": (
                        f"{leg.candidate.home_team} vs {leg.candidate.away_team}"
                    ),
                    "Empfehlung": (
                        f"{leg.candidate.market}: {leg.candidate.selection}"
                    ),
                    "Referenzquote": round(leg.odds, 2),
                    "Value-Grenze": round(leg.candidate.minimum_odds, 2),
                }
                for leg in ticket.legs
            ]
        ),
        width="stretch",
        hide_index=True,
    )
    if len(ticket.legs) > 1:
        st.caption(
            f"Zusätzliche Modellschätzung: "
            f"{model_joint_probability * 100:.1f} %. Für Tipp und Einsatz "
            f"zählt die vorsichtigere Schätzung, die mögliche Abhängigkeiten "
            f"zwischen den Spielen berücksichtigt: "
            f"{stress_probability * 100:.1f} %."
        )

    if ledger.pending_tickets():
        st.info(
            "Dieser Tagestipp kann erst als gespielt markiert werden, wenn die "
            "offene 15K-Wette oben abgerechnet ist."
        )
        return

    entry_fingerprint = hashlib.sha256(
        (
            f"{snapshot['search_date']}:{current_balance:.2f}:"
            + ":".join(leg.candidate.candidate_id for leg in ticket.legs)
        ).encode("utf-8")
    ).hexdigest()[:12]
    played_stake = st.number_input(
        "Tatsächlicher Einsatz",
        min_value=0.01,
        max_value=challenge_stake_cap(current_balance, stake_fraction),
        value=suggested_stake,
        step=1.0,
        format="%.2f",
        key=f"challenge_played_stake_{entry_fingerprint}",
    )
    st.markdown("**Tatsächlich gespielte Quote je Auswahl**")
    played_leg_odds: list[float] = []
    for index, leg in enumerate(ticket.legs, start=1):
        played_leg_odds.append(
            st.number_input(
                f"{index}. {leg.candidate.market}: {leg.candidate.selection}",
                min_value=1.01,
                max_value=100.0,
                value=round(float(leg.odds), 2),
                step=0.01,
                format="%.2f",
                key=f"challenge_played_leg_{entry_fingerprint}_{index}",
            )
        )
    played_total_odds = math.prod(played_leg_odds)
    actual_risk_stake = risk_managed_ticket_stake(
        ticket,
        current_balance,
        decimal_odds=played_total_odds,
    )
    st.metric("Tatsächliche Gesamtquote", f"{played_total_odds:.4f}")
    played_leg_rois = [
        leg.candidate.conservative_probability * odds - 1.0
        for leg, odds in zip(ticket.legs, played_leg_odds)
    ]
    actual_fraction = played_stake / current_balance
    log_growth_passed = ticket_stake_passes_log_growth_gate(
        ticket,
        actual_fraction,
        decimal_odds=played_total_odds,
    )
    played_expected_roi = model_joint_probability * played_total_odds - 1.0
    stress_expected_roi = stress_probability * played_total_odds - 1.0
    price_is_valid = (
        TARGET_ODDS_MIN <= played_total_odds <= TARGET_ODDS_MAX
        and played_expected_roi >= MIN_LEG_EXPECTED_ROI
        and stress_expected_roi >= MIN_LEG_EXPECTED_ROI
        and all(roi >= MIN_LEG_EXPECTED_ROI for roi in played_leg_rois)
        and played_stake <= actual_risk_stake + 1e-9
        and log_growth_passed
    )
    win_balance = (
        current_balance - played_stake + played_stake * played_total_odds
    )
    loss_balance = current_balance - played_stake
    wins_remaining = consecutive_wins_to_target(
        current_balance,
        settings["target_balance"],
        played_total_odds,
        actual_fraction,
    )
    stake_metrics = st.columns(4)
    stake_metrics[0].metric("Challenge-Einsatz", _format_euro(played_stake))
    stake_metrics[1].metric("Saldo bei Gewinn", _format_euro(win_balance))
    stake_metrics[2].metric("Saldo bei Verlust", _format_euro(loss_balance))
    stake_metrics[3].metric(
        "Vorsichtiger Einsatz zur Ist-Quote",
        _format_euro(actual_risk_stake),
    )
    if wins_remaining is not None and wins_remaining > 0:
        path_probability = stress_probability ** wins_remaining
        st.caption(
            f"Bei unveränderter Quote wären {wins_remaining} Siege in Folge bis "
            f"zum Ziel nötig. Chance dieser Siegesserie unter derselben "
            f"vorsichtigen Risikorechnung: "
            f"{path_probability * 100:.4f} %."
        )
    if not log_growth_passed:
        st.warning(
            "Der gewählte Challenge-Einsatz ist für dieses Risiko zu hoch. "
            "Der niedrigere vorsichtige Einsatz wäre sicherer."
        )
    elif played_stake > actual_risk_stake:
        st.warning(
            "Der Challenge-Einsatz liegt über dem vorsichtig berechneten Wert. "
            "Das erhöht das Verlustrisiko deutlich."
        )
    notice_level, notice = _played_ticket_notice(
        ticket,
        suggested_stake=suggested_stake,
        played_total_odds=played_total_odds,
        played_stake=played_stake,
        price_is_valid=price_is_valid,
    )
    if notice_level == "success":
        st.success(notice)
    else:
        st.info(notice)
    if not math.isclose(reference_risk_stake, actual_risk_stake, abs_tol=0.01):
        st.caption(
            f"Referenz-Einsatz {reference_risk_stake:.2f} €; nach deiner "
            f"tatsächlichen Quote höchstens {actual_risk_stake:.2f} €."
        )
    st.caption(
        "Die App platziert keine Wette. Beim eigenen Anbieter müssen Auswahl, "
        "Linie und mindestens die angezeigte Value-Grenze übereinstimmen."
    )
    if not price_is_valid:
        st.warning(
            "Diese tatsächliche Quote oder der gewählte Einsatz erfüllt den "
            "15K-Zielbereich, die vorsichtige Risikoprüfung und die aktuelle "
            "Einsatzgrenze "
            "nicht vollständig. Das Ticket kann so nicht gespeichert werden."
        )
    played_quote_confirmed = st.checkbox(
        "Ich habe Auswahl, Linie und jede einzelne Quote beim Buchmacher geprüft.",
        key=f"challenge_played_confirmed_{entry_fingerprint}",
    )
    if st.button(
        f"Als gespielt markieren und {played_stake:.2f} € abbuchen",
        type="primary",
        width="stretch",
        key="challenge_place_ticket",
        disabled=not price_is_valid or not played_quote_confirmed,
    ):
        try:
            ticket_id = ledger.place_ticket(
                snapshot["search_date"],
                ticket,
                played_stake,
                snapshot.get("price_checked_at") or snapshot["scanned_at"],
                played_odds=played_total_odds,
                played_leg_odds=played_leg_odds,
                reference_quote_evidence={
                    leg.candidate.candidate_id: approved_reference_quotes[
                        leg.candidate.candidate_id
                    ].to_dict()
                    for leg in ticket.legs
                },
            )
            st.session_state["challenge_ledger_notice"] = (
                f"Ticket #{ticket_id} als gespielt markiert. "
                f"{_format_euro(played_stake)} Einsatz wurden vom Guthaben abgezogen."
            )
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))


def _user_recorded_challenge_ticket(
    candidates: list[ChallengeCandidate],
    odds_by_candidate: dict[str, float],
    *,
    now: datetime,
) -> Optional[QuotedTicket]:
    """Price the user's exact model selections only when recording a bet."""
    if not candidates or len(candidates) > 3:
        return None
    if len({candidate.fixture_id for candidate in candidates}) != len(candidates):
        return None
    if set(odds_by_candidate) != {candidate.candidate_id for candidate in candidates}:
        return None
    captured_at = now.astimezone(timezone.utc).isoformat()
    ticket = select_quoted_ticket(
        candidates,
        odds_by_candidate,
        quote_metadata_by_candidate={
            candidate.candidate_id: {
                "source": USER_RECORDED_QUOTE_SOURCE,
                "quoted_at": captured_at,
                "fetched_at": captured_at,
                "bookmaker_count": 1,
                "quote_low": odds_by_candidate[candidate.candidate_id],
                "quote_high": odds_by_candidate[candidate.candidate_id],
            }
            for candidate in candidates
        },
        now=now,
        allow_user_model_context=True,
    )
    if ticket is None or {
        leg.candidate.candidate_id for leg in ticket.legs
    } != set(odds_by_candidate):
        return None
    return ticket


def _user_recorded_quote_evidence(
    ticket: QuotedTicket,
    bookmaker: str,
    *,
    recorded_at: datetime,
) -> dict[str, dict[str, Any]]:
    """Bind confirmed user input to exact ticket legs without provider claims."""
    bookmaker = str(bookmaker).strip()
    if not bookmaker or len(bookmaker) > 80:
        raise ValueError("Buchmachername mit höchstens 80 Zeichen eingeben")
    timestamp = recorded_at.astimezone(timezone.utc).isoformat()
    return {
        leg.candidate.candidate_id: {
            "candidate_id": leg.candidate.candidate_id,
            "fixture_id": leg.candidate.fixture_id,
            "market_key": leg.candidate.market_key,
            "source": USER_RECORDED_QUOTE_SOURCE,
            "bookmaker": bookmaker,
            "odds": leg.odds,
            "recorded_at": timestamp,
            "confirmed_by_user": True,
        }
        for leg in ticket.legs
    }


def challenge_leg_odds(quote, *, candidate, now):
    """Odds at which a 15K ticket would price this market as a leg, else None.

    The admitted publication quote (observed within 24 hours, median at or
    above 1.20) must carry an executable offer of at least
    ``MIN_CHALLENGE_LEG_ODDS``; below that the ticket builder drops the leg.
    The ticket itself prices a leg only from a fresh consensus; that clock is
    checked when the ticket is built, not here (owner decision 03.11.2026).
    """
    admitted = publication_quote(quote, candidate=candidate, now=now)
    if admitted is None:
        return None
    executable = admitted.executable_point
    if executable is None:
        return None
    return executable.odds if executable.odds + 1e-9 >= MIN_CHALLENGE_LEG_ODDS else None


def _challenge_page_selections(
    pool: list[ChallengeCandidate],
    quotes: dict[str, MarketConsensus],
    *,
    now: datetime,
) -> list[ChallengeCandidate]:
    """Per game the most probable market that can be a 15K ticket leg (owner decision 03.11.2026).

    Games without such a market stay off the page; at most
    ``CHALLENGE_PAGE_MAX_GAMES`` games, most probable first.
    """
    best: dict[int, ChallengeCandidate] = {}
    for candidate in pool:
        kickoff = _candidate_kickoff(candidate)
        if kickoff is None or kickoff <= now:
            continue
        quote = quotes.get(candidate.candidate_id)
        if not challenge_quote_matches_candidate(quote, candidate):
            continue
        if challenge_leg_odds(quote, candidate=candidate, now=now) is None:
            continue
        current = best.get(candidate.fixture_id)
        if current is None or candidate.probability > current.probability:
            best[candidate.fixture_id] = candidate
    ordered = sorted(best.values(), key=lambda item: (-item.probability, item.kickoff, item.candidate_id))
    return ordered[:CHALLENGE_PAGE_MAX_GAMES]


def _challenge_card_signal(candidate: ChallengeCandidate, snapshot: dict[str, Any]):
    """Read-only adapter to the shared sports cards, using this forecast's facts."""
    from betting_math import BETTING_POLICY_VERSION
    from ev_signal_sources import ModelSignal
    from forecast_analysis import project_football_analysis, read_football_analysis

    basis = dict(vars(candidate))
    records = snapshot.get("challenge_display_records")
    saved = records.get(candidate.candidate_id) if isinstance(records, dict) else None
    bound = (
        isinstance(saved, dict)
        and all(saved.get(field) == candidate.prediction_version
                for field in ("prediction_version", "model_version") if field in saved)
        and project_football_analysis(saved, model_basis=basis) is not None
    )
    # Never label the publication/render time as a new model calculation.
    modeled_at = saved.get("modeled_at") if bound else snapshot.get("scanned_at")
    cutoff = saved.get("input_cutoff_at") if bound else modeled_at
    row = {**basis, "modeled_at": modeled_at, "input_cutoff_at": cutoff}
    if bound:
        row.update(context=saved.get("context", candidate.context),
                   analysis_evidence=saved.get("analysis_evidence"))
        if "context_stale" in saved:
            row["context_stale"] = saved["context_stale"]
    analysis = read_football_analysis(row) if bound else None
    if analysis is None:
        recent = snapshot.get("football_recent_results")
        basis["customer_recent_results"] = (
            recent.get(str(candidate.fixture_id)) if isinstance(recent, dict) else None
        )
        analysis = project_football_analysis(row, model_basis=basis)
    # A bound original from the daily producer has the same display lifetime
    # as in Wettfinder. Manual/unbound snapshots keep the shorter window.
    source = (
        "automated_wettfinder_forecast"
        if bound and snapshot.get("automatic_source") == "wettfinder_systemd_timer"
        else "challenge_15k_forecast"
    )
    return ModelSignal(
        key=f"challenge-15k-{candidate.candidate_id}",
        label=f"{candidate.home_team} vs {candidate.away_team}: {candidate.selection}",
        probability=candidate.probability,
        probability_haircut=candidate.probability - candidate.conservative_probability,
        evidence_stage="SHADOW", policy_version=BETTING_POLICY_VERSION,
        minimum_odds=candidate.minimum_odds,
        detail="15K-Modellauswahl", source=source, sport="Fußball",
        event_label=f"{candidate.home_team} vs {candidate.away_team}",
        scheduled_start=candidate.kickoff,
        market=candidate.market, selection=candidate.selection, market_key=candidate.market_key,
        candidate_id=candidate.candidate_id, fixture_id=candidate.fixture_id,
        home_team=candidate.home_team, away_team=candidate.away_team,
        home_team_id=candidate.home_team_id, away_team_id=candidate.away_team_id,
        fixture_source="api_football", model_scope=candidate.model_scope,
        model_version=candidate.prediction_version,
        modeled_at=modeled_at, input_cutoff_at=cutoff,
        context_evidence=row.get("context"), analysis_evidence=analysis,
    )


def _render_model_challenge(
    snapshot: dict[str, Any],
    ledger: ChallengeLedger,
    settings: dict[str, Any],
    *,
    preview: bool = False,
) -> None:
    """Display 15K model selections before any bookmaker quote is entered.

    ``preview`` shows a later day read-only (owner 11.11.2026): the cards only,
    no ticket selection, no stake and no ledger entry before the match day.
    """
    raw_pool = snapshot.get("challenge_model_candidates")
    if raw_pool is None:
        raw_pool = snapshot.get("base_shortlist") or snapshot.get("price_candidates") or []
    pool = _challenge_model_candidate_pool(list(raw_pool))
    now = datetime.now(timezone.utc)
    quotes = deserialize_consensus_map(snapshot.get('reference_quotes'))
    # Resolve the model direction before the floor; never flip it for a price.
    pool = coherent_consumer_forecasts(pool, model_clock=snapshot.get('scanned_at'))
    quotes = latest_reference_quotes(pool, quotes, shared_rows=read_shared_quote_rows(), now=now,
        blocked_at=snapshot.get('reference_quote_conflicts'))
    # Owner decision 03.11.2026: per game the most probable market that can be a
    # ticket leg, at most CHALLENGE_PAGE_MAX_GAMES games.
    selections = _challenge_page_selections(pool, quotes, now=now)
    if preview:
        st.subheader("Morgen (Vorschau)")
        st.caption("Je Spiel der wahrscheinlichste Markt mit spielbarer Quote ab 1,25. Ein Ticket "
                   "lässt sich erst am Spieltag erfassen; bis dahin kann sich die Auswahl ändern.")
        if not selections:
            st.info("Für morgen noch keine ausreichend geprüfte 15K-Modellauswahl.")
            return
    elif not selections:
        st.info("Heute keine ausreichend geprüfte 15K-Modellauswahl.")
        return
    else:
        st.subheader("15K-Modellauswahl")
        st.caption("Je Spiel der wahrscheinlichste Markt mit spielbarer Quote ab 1,25, wie ein Ticket-Leg. Deine tatsächliche Quote erfasst du mit der Wette.")
    from tip_display_order import display_order_control, ordered_event_rows
    sort_mode = display_order_control(st, key='challenge_model_order')
    selections = ordered_event_rows(selections, mode=sort_mode,
        event_key=lambda candidate: candidate.fixture_id, starts_at=lambda candidate: candidate.kickoff,
        probability=lambda candidate: candidate.probability)
    from wettfinder_identity import rendered_identity_card
    from wettfinder_surface import build_wettfinder_card, render_editorial_card_html

    for game_index, (label, rows) in enumerate(group_consumer_markets_by_fixture(selections)):
        safe_label = label.replace("\\", "\\\\")
        for char in "[]()*_`":
            safe_label = safe_label.replace(char, "\\" + char)
        signals = [_challenge_card_signal(candidate, snapshot) for candidate in rows]
        cards = [build_wettfinder_card(signal, quote=quotes.get(candidate.candidate_id), now=now)
                 for candidate, signal in zip(rows, signals)]
        count_label = "1 Auswahl" if len(rows) == 1 else f"{len(rows)} Auswahlen"
        with st.expander(
            f"{safe_label} · Fußball · {cards[0].scheduled_start_label} · {count_label}",
            expanded=game_index < 3,
            key=f"wettfinder_v2_game_challenge_{rows[0].fixture_id}",
        ):
            shown_forms = set()
            for index, (signal, card) in enumerate(zip(signals, cards)):
                forms = card.compact_analysis.forms if card.compact_analysis else ()
                show_form = forms not in shown_forms
                shown_forms.add(forms)
                with st.container(key=f"wettfinder_v2_game_market_{card.manual_quote_key}"):
                    if index == 0:
                        card = rendered_identity_card(card, signal)
                    st.markdown(render_editorial_card_html(
                        card, grouped=True, include_match=index == 0, show_form=show_form,
                    ), unsafe_allow_html=True)

    if preview:
        return  # Read-only: tickets and stakes stay on the match day.
    by_id = {candidate.candidate_id: candidate for candidate in selections}
    labels = {
        candidate.candidate_id: (
            f"{candidate.home_team} – {candidate.away_team}: "
            f"{candidate.market} {candidate.selection}"
        )
        for candidate in selections
    }
    chosen_ids = st.multiselect(
        "Für ein 15K-Ticket auswählen (maximal 3 Spiele)",
        options=list(by_id),
        format_func=lambda candidate_id: labels[candidate_id],
        max_selections=3,
        key="challenge_model_ticket_selections",
        placeholder="Auswahlen wählen",
    )
    if not chosen_ids:
        return
    chosen = [by_id[candidate_id] for candidate_id in chosen_ids]
    if len({candidate.fixture_id for candidate in chosen}) != len(chosen):
        st.info("Pro Spiel kann nur eine Auswahl ins Ticket.")
        return
    if ledger.pending_tickets():
        st.info("Zuerst das offene 15K-Ticket abrechnen.")
        return

    st.subheader("Tatsächliche Wette erfassen")
    bookmaker = st.text_input("Buchmacher", key="challenge_recorded_bookmaker")
    played_odds: dict[str, float] = {}
    for candidate in chosen:
        odd = st.number_input(
            f"Tatsächliche Quote: {labels[candidate.candidate_id]}",
            min_value=1.01,
            max_value=100.0,
            value=None,
            step=0.01,
            format="%.2f",
            key=f"challenge_recorded_odds_{candidate.candidate_id}",
        )
        if odd is not None:
            played_odds[candidate.candidate_id] = float(odd)
    if len(played_odds) != len(chosen):
        return
    captured_at = datetime.now(timezone.utc)
    ticket = _user_recorded_challenge_ticket(chosen, played_odds, now=captured_at)
    if ticket is None:
        st.info(
            "Diese Istquoten ergeben kein 15K-Ticket im Zielbereich 2,00–3,00 "
            "mit den bestehenden Risiko- und Mindestwertregeln."
        )
        return
    balance = float(settings["current_balance"])
    suggested_stake = ticket_stake(ticket, balance, settings["stake_fraction"])
    if suggested_stake < 0.01:
        st.info("Für dieses Ticket ergibt die Risikorechnung keinen positiven Einsatz.")
        return
    st.metric("Tatsächliche Gesamtquote", f"{ticket.total_odds:.2f}")
    st.caption(f"Maximal vorsichtiger Einsatz: {_format_euro(suggested_stake)}")
    played_stake = st.number_input(
        "Tatsächlicher Einsatz",
        min_value=0.01,
        max_value=challenge_stake_cap(balance, settings["stake_fraction"]),
        value=suggested_stake,
        step=1.0,
        format="%.2f",
        key="challenge_recorded_stake",
    )
    quote_confirmed = st.checkbox(
        "Auswahl, Linie, Buchmacher und Quoten selbst geprüft",
        key="challenge_recorded_quote_confirmed",
    )
    if st.button(
        "Als gespielt markieren und Einsatz abbuchen",
        type="primary",
        disabled=not quote_confirmed or not str(bookmaker).strip(),
        key="challenge_recorded_place_ticket",
    ):
        try:
            evidence = _user_recorded_quote_evidence(
                ticket, bookmaker, recorded_at=captured_at,
            )
            ticket_id = ledger.place_ticket(
                snapshot["search_date"],
                ticket,
                played_stake,
                captured_at.isoformat(),
                played_odds=ticket.total_odds,
                played_leg_odds=[leg.odds for leg in ticket.legs],
                reference_quote_evidence=evidence,
            )
            st.session_state["challenge_ledger_notice"] = (
                f"Ticket #{ticket_id} als gespielt erfasst. "
                f"{_format_euro(played_stake)} abgebucht."
            )
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))


def _render_analysis(ledger: ChallengeLedger, settings: dict[str, Any]) -> None:
    config = load_app_config(st)
    manual_scan_available = bool(config.api_football_key and config.weather_key)
    st.caption("Modellauswahl mit beobachteter Quote ab 1,25; Istquote erst bei der Wett-Erfassung.")
    st.markdown("**Sport:** Fußball · separate 15K-Ticketprüfung")
    st.caption(
        "Weitere Sportarten erscheinen hier erst nach Modell- und Abrechnungsprüfung."
    )

    sport_scope = "Fußball"
    controls = st.columns(2)
    with controls[0]:
        date_mode = _segmented(
            "Spieltag",
            ["Heute", "Morgen"],
            "challenge_date_mode",
            "Heute",
        )
    search_date = (
        _challenge_today()
        if date_mode == "Heute"
        else _challenge_today() + timedelta(days=1)
    )
    # Kein künstliches Modell-Limit: Alle gültigen Fixtures der gewählten
    # Ligen werden modelliert. Die zusätzlichen Pflichtkontext-Checks bleiben
    # über MAX_CONTEXT_FIXTURES gedeckelt; MAX_SCAN_FIXTURES ist nur das
    # technische Sicherheitsventil.
    max_fixtures = MAX_SCAN_FIXTURES
    controls[1].caption(
        "Alle Spiele der gewählten Ligen werden durchsucht."
    )

    enabled_sports = _challenge_sports_for_selection(sport_scope)
    if not enabled_sports:
        st.info(
            f"{sport_scope} ist im Wettfinder verfügbar. Dafür gibt es derzeit "
            "noch keine 15K-Tipps."
        )
        return
    available_ids = list(ALTERNATIVE_MARKET_LEAGUES)
    favorites = [league_id for league_id in DEFAULT_CHALLENGE_LEAGUES if league_id in available_ids]
    all_scope_label = f"Alle ({len(available_ids)})"
    favorite_scope_label = f"Favoriten ({len(favorites)})"
    league_scope = _segmented(
        "Ligen",
        [all_scope_label, favorite_scope_label, "Auswahl"],
        "challenge_league_scope_v2",
        all_scope_label,
    )
    if league_scope == favorite_scope_label:
        selected_leagues = favorites
        st.caption(", ".join(ALTERNATIVE_MARKET_LEAGUES[item] for item in selected_leagues))
    elif league_scope == all_scope_label:
        selected_leagues = available_ids
    else:
        selected_leagues = st.multiselect(
            "Ligen auswählen",
            available_ids,
            default=favorites,
            format_func=lambda league_id: ALTERNATIVE_MARKET_LEAGUES.get(league_id, str(league_id)),
            key="challenge_selected_leagues",
        )

    current_scope = _scope_signature(selected_leagues, search_date, max_fixtures)
    scheduled_scope = (
        search_date == _challenge_today()
        and sorted(selected_leagues) == sorted(available_ids)
    )
    if (
        search_date == _challenge_today() + timedelta(days=1)
        and sorted(selected_leagues) == sorted(available_ids)
    ):
        # Owner 11.11.2026: tomorrow comes read-only from the daily artifact; no
        # browser scan, no automatic recheck and no ticket before the match day.
        _render_next_day_challenge_preview(current_scope, ledger, settings)
        return
    if scheduled_scope:
        st.caption(
            "Der aktuelle Tageslauf erscheint hier automatisch."
        )
    elif search_date == _challenge_today():
        st.caption(
            "Diese individuelle Liga-Auswahl ist eine manuelle Zusatzsuche. "
            "Der planmäßige Lauf aktualisiert weiterhin alle Ligen."
        )
    if not manual_scan_available:
        st.info(
            "Die planmäßigen Serverergebnisse bleiben sichtbar. Eine zusätzliche "
            "manuelle Live-Suche ist in dieser Sitzung vorübergehend nicht möglich."
        )

    if st.button(
        "Jetzt zusätzlich neu prüfen" if scheduled_scope else "Jetzt neu prüfen",
        type="primary",
        width="stretch",
        key="run_challenge_scan",
        disabled=not manual_scan_available,
    ):
        if not selected_leagues:
            st.warning("Mindestens eine Liga auswählen.")
        elif scan_jobs.get_job(_challenge_job_key())["state"] == "running":
            st.info("Die 15K-Suche läuft bereits im Hintergrund.")
        else:
            provider = ChallengeDataProvider(config.api_football_key, config.weather_key)
            st.session_state.pop("challenge_auto_recheck_at", None)
            st.session_state.pop("challenge_auto_seen", None)
            scan_jobs.start_job(
                _challenge_job_key(),
                _run_challenge_scan_worker,
                args=(provider, list(selected_leagues), search_date, max_fixtures),
            )

    job = scan_jobs.get_job(_challenge_job_key())
    if job["state"] == "running":
        scan_progress_fragment(_challenge_job_key(), "15K-Suche")
    elif job["state"] == "done":
        st.session_state["challenge_snapshot"] = job.get("result")
        st.session_state.pop("challenge_quote_result", None)
        scan_jobs.clear_job(_challenge_job_key())
    elif job["state"] == "error":
        st.error("Die 15K-Suche konnte nicht abgeschlossen werden.")
        scan_jobs.clear_job(_challenge_job_key())

    snapshot = st.session_state.get("challenge_snapshot")
    if scheduled_scope:
        scheduled_snapshot = _load_scheduled_challenge_snapshot(current_scope)
        snapshot = _prefer_scheduled_snapshot(
            snapshot,
            scheduled_snapshot,
            scope=current_scope,
        )
        if isinstance(snapshot, dict):
            st.session_state["challenge_snapshot"] = snapshot
    if not isinstance(snapshot, dict):
        if scheduled_scope:
            st.info(
                "Der Tageslauf hat für heute noch kein verwendbares "
                "15K-Ergebnis erzeugt."
            )
            _scheduled_challenge_refresh_fragment(current_scope)
        else:
            st.info("Noch keine 15K-Suche für diese Auswahl.")
        return
    if snapshot.get("version") != CHALLENGE_SNAPSHOT_VERSION:
        st.warning("Dieses Ergebnis stammt aus einer älteren App-Version. Wetten neu suchen.")
        return
    if snapshot.get("scope") != current_scope:
        st.warning("Datum, Liga oder Prüfumfang wurden seit dem Ergebnis geändert. Wetten neu suchen.")
        return

    st.caption(
        f"Datenstand: {_format_time(snapshot.get('scanned_at'))} · "
        f"{snapshot.get('fixtures_found', 0)} Spiele geprüft"
    )
    try:
        scanned_at = datetime.fromisoformat(snapshot["scanned_at"]).astimezone(timezone.utc)
        snapshot_age = (
            datetime.now(timezone.utc) - scanned_at
        ).total_seconds() / 60.0
    except (KeyError, TypeError, ValueError):
        snapshot_age = float("inf")
    if snapshot_age > CHALLENGE_MODEL_MAX_AGE_MINUTES or snapshot_age < -1:
        st.warning(
            "Dieser Modellstand ist nicht mehr aktuell. Bitte einen neuen Tageslauf abwarten."
        )
        return
    # A ticket is placed only on the match day (owner 11.11.2026), also after a manual scan.
    _render_model_challenge(snapshot, ledger, settings, preview=search_date != _challenge_today())
    if scheduled_scope:
        _scheduled_challenge_refresh_fragment(current_scope)
    elif (
        manual_scan_available
        and _auto_recheck_eligible(snapshot, search_date)
        and _auto_recheck_scope_allowed(list(selected_leagues))
    ):
        _challenge_auto_recheck_fragment(
            config.api_football_key,
            config.weather_key,
            list(selected_leagues),
            search_date,
            max_fixtures,
        )
    elif _auto_recheck_eligible(snapshot, search_date):
        st.caption(
            "Diese große individuelle Auswahl wird nicht im Browser wiederholt. "
            "Der planmäßige Alle-Ligen-Lauf aktualisiert den Pflichtkontext weiter."
        )


def _render_next_day_challenge_preview(
    scope: dict[str, Any],
    ledger: ChallengeLedger,
    settings: dict[str, Any],
) -> None:
    """Tomorrow's 15K cards from the daily artifact, read-only (owner 11.11.2026)."""
    snapshot = _load_next_day_challenge_preview(scope)
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("version") != CHALLENGE_SNAPSHOT_VERSION
        or snapshot.get("scope") != scope
    ):
        st.info("Für morgen liegt noch keine 15K-Vorschau aus dem Tageslauf vor.")
        return
    try:
        scanned_at = datetime.fromisoformat(snapshot["scanned_at"]).astimezone(timezone.utc)
        snapshot_age = (datetime.now(timezone.utc) - scanned_at).total_seconds() / 60.0
    except (KeyError, TypeError, ValueError):
        snapshot_age = float("inf")
    if snapshot_age > CHALLENGE_MODEL_MAX_AGE_MINUTES or snapshot_age < -1:
        st.warning("Dieser Modellstand ist nicht mehr aktuell. Bitte einen neuen Tageslauf abwarten.")
        return
    st.caption(
        f"Datenstand: {_format_time(snapshot.get('scanned_at'))} · "
        f"{snapshot.get('fixtures_found', 0)} Spiele geprüft"
    )
    _render_model_challenge(snapshot, ledger, settings, preview=True)


def render_challenge_15k() -> None:
    """Render the focused challenge finder without nested workspace tabs."""
    ledger = _challenge_ledger(storage_scope(st.session_state))
    _auto_settle_feedback(ledger)
    _render_ledger_notice()
    settings = _render_progress(ledger)
    st.caption(
        f"Einsatzanteil {settings['stake_fraction'] * 100:.0f} % | "
        "Tageszielquote 2,00-3,00 | maximal drei verschiedene Spiele | "
        "Modellauswahl ohne Quote"
    )
    _render_pending_ticket_actions(ledger, key_prefix="challenge_main")
    with st.expander("Challenge-Konto einstellen", expanded=False):
        _render_account(ledger, ledger.settings())
    if st.button(
        "Vergangene Wette nachtragen",
        icon=":material/history:",
        key="challenge_open_manual_result",
    ):
        _render_manual_result_dialog(ledger)
    _render_analysis(ledger, settings)


def render_challenge_history() -> None:
    """Render challenge tickets in the shared records workspace."""
    ledger = _challenge_ledger(storage_scope(st.session_state))
    _auto_settle_feedback(ledger)
    _render_ledger_notice()
    _render_history(ledger)


def render_challenge_account() -> None:
    """Render challenge bankroll controls in settings."""
    ledger = _challenge_ledger(storage_scope(st.session_state))
    _render_account(ledger, ledger.settings())


__all__ = [
    "ChallengeDataProvider",
    "refresh_discovered_candidates",
    "render_challenge_account",
    "render_challenge_15k",
    "render_challenge_history",
    "scan_daily_challenge",
]
