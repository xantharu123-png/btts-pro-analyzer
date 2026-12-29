"""Bookmaker-independent model and ticket logic for the 15K challenge.

The module deliberately separates event probabilities from market prices.
Bookmaker odds may constrain a final ticket and determine value, but they never
create, modify, or rank the underlying match candidates.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
from functools import lru_cache
from itertools import combinations
import logging
import math
import re
import unicodedata
from typing import Any, Iterable, Optional

import model_loss_statistics as _loss_statistics

from betting_math import (
    MINIMUM_RECOMMENDED_DECIMAL_ODDS,
    MINIMUM_RISK_ADJUSTED_ROI_PERCENT,
    BettingMathError,
    evaluate_market_price,
    exact_odds_product,
    minimum_acceptable_odds,
    minimum_recommendation_odds,
    validate_decimal_odds,
)


TARGET_BALANCE = 15_000.0
# One provenance token for every persisted 15K model artifact, ticket and
# bookmaker observation.  Changing release mathematics requires a new token so
# stale artifacts cannot silently satisfy the current contract.
CHALLENGE_MODEL_CONTRACT_SIGNATURE = (
    "challenge-engine:hac-fdr-executable-frechet-v11"
)
# Prediction/cache provenance is separate from the immutable monetary ticket
# contract. Finder profiles/history updates must not invalidate old tickets.
# Production basis since 07.11.2026 (owner "Jetzt einschalten"): legacy rates with the pre-registered
# form strength (docs/audits/2026-11-07-formstaerke-eingeschaltet.md). The previous legacy token stays
# registered for the legacy basis, its caches and its frozen ORIGINALs.
LEGACY_PREDICTION_VERSION = "challenge-engine:coherent-joint-calibration-v14"
FORM_STRENGTH_PREDICTION_VERSION = "challenge-engine:legacy-form-strength-joint-calibration-v1"
CHALLENGE_PREDICTION_VERSION = FORM_STRENGTH_PREDICTION_VERSION
# Catalog coverage changes independently of the immutable calibrated law.
CHALLENGE_MARKET_CATALOG_SIGNATURE = "football-market-catalog:96-bounded-multigoal-v2"
CANDIDATE_PROFILE_CHALLENGE = "challenge"
CANDIDATE_PROFILE_WETTFINDER = "wettfinder"
TARGET_ODDS_MIN = 2.0
TARGET_ODDS_MAX = 3.0
USER_RECORDED_QUOTE_SOURCE = "USER_RECORDED"
MAX_TICKET_LEGS = 3
DEFAULT_CHALLENGE_STAKE_FRACTION = 0.05
MIN_CHALLENGE_STAKE_FRACTION = 0.05
MAX_CHALLENGE_STAKE_FRACTION = 0.25
KELLY_REFERENCE_CAP = 0.25
MAX_RISK_MANAGED_STAKE_FRACTION = 0.05
CROSS_LEG_MODEL_FACTOR = 0.97
SAME_LEAGUE_MODEL_FACTOR = 0.985

MIN_LEAGUE_MATCHES = 24
MIN_VENUE_MATCHES = 5
MIN_FORM_MATCHES = 5
# H2H is only a conservative contradiction guard. Missing meetings never
# block a candidate; a veto needs a recent, market-specific sample whose
# uncertainty interval still sits materially below the model estimate.
MIN_H2H_VETO_MATCHES = 6
H2H_MAX_AGE_DAYS = 3 * 365 + 1
H2H_CONFIDENCE_Z = 1.959963984540054
H2H_MATERIAL_GAP = 0.10
MODEL_SCOPE_SAME_COMPETITION = "same_competition"
MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST = (
    "cross_competition_provisional_forecast"
)
MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED = "cross_competition_unvalidated"
MODEL_SCOPE_SENIOR_NATIONAL = "senior_national_pooled"
UNVALIDATED_TRANSFER_REASON = (
    "Heimatliga-Transfermodell ist fuer UEFA-Duelle nicht validiert"
)
MIN_VALIDATION_MATCHES = 200
MIN_RELATIVE_BRIER_IMPROVEMENT = 0.02
# Strict market release requires evidence that the model's paired Brier loss is
# lower than the expanding-window baseline after accounting for all configured
# market hypotheses.  The one-sided normal approximation is only evaluated at
# MIN_VALIDATION_MATCHES or above; its standard error is Newey-West/HAC so a
# run of temporally correlated results cannot masquerade as 200 independent
# observations.  BH controls the false-discovery rate across MARKET_SPECS.
VALIDATION_FDR_ALPHA = 0.05
PAIRED_LOSS_CONFIDENCE_Z = _loss_statistics.PAIRED_LOSS_CONFIDENCE_Z
MIN_CALIBRATION_BINS = 3
MIN_CALIBRATION_BIN_SIZE = 20
MAX_EXPECTED_CALIBRATION_ERROR = 0.08
MAX_CALIBRATION_BIN_ERROR = 0.12
# z-Wert für die stichprobenadaptive Bin-Schwelle: ~98,8 % Konfidenz pro Bin,
# familienweise über 5 Bins ~6 % Falsch-Alarm bei perfekter Kalibrierung.
CALIBRATION_Z_SCORE = 2.5
# Kalibrierungsschicht: binierte, zur Identität geschrumpfte Isotonie-Karte
# pro Liga+Markt, gefittet ausschließlich auf Walk-forward-Prädiktionen.
CALIBRATION_MIN_SAMPLES = 100
CALIBRATION_REFIT_NEW_SAMPLES = 60
CALIBRATION_BIN_COUNT = 10
CALIBRATION_SHRINKAGE = 25.0
MIN_LEG_EXPECTED_ROI = MINIMUM_RISK_ADJUSTED_ROI_PERCENT / 100.0
CHALLENGE_LEG_ODDS_FLOOR = 1.25
MIN_CHALLENGE_LEG_ODDS = max(
    MINIMUM_RECOMMENDED_DECIMAL_ODDS,
    CHALLENGE_LEG_ODDS_FLOOR,
)

# Expected-Goals-Hybrid: Stärken werden aus Toren UND xG geschätzt.
# xG hat pro Spiel deutlich weniger Varianz als Tore; Inverse-Varianz-Logik
# (Var(Tore|lambda) = lambda vs. Var(xG-Fehler) ~ 0.6 * lambda) ergibt ~0.6.
XG_BLEND_WEIGHT = 0.6
XG_MIN_COVERAGE = 0.6
XG_MAX_MATCH_VALUE = 12.0
# Opt-in goal-rate source (audit 2026-10-16, H1). The default is the unchanged
# additive legacy basis; the Dixon-Coles path exists for validation and
# comparison and is never selected by a production caller.
GOAL_MODEL_LEGACY = "legacy"
GOAL_MODEL_DIXON_COLES = "dixon_coles"
# Pre-registered comparison variants (plan 2026-10-20): half-life in days and
# whether the intercept is pinned to the league level (hypotheses H1 and H2).
GOAL_MODEL_OPTIONS = {
    GOAL_MODEL_DIXON_COLES: {"half_life_days": 120.0, "level_prior": False},
    "dixon_coles_hl240": {"half_life_days": 240.0, "level_prior": False},
    "dixon_coles_hl365": {"half_life_days": 365.0, "level_prior": False},
    "dixon_coles_level": {"half_life_days": 120.0, "level_prior": True},
    "dixon_coles_hl240_level": {"half_life_days": 240.0, "level_prior": True},
    # Plan 2026-10-21: H4 venue-specific strengths and the coherent hybrid
    # (one matrix: Dixon-Coles result structure, legacy total-goal law).
    "dixon_coles_venue": {"half_life_days": 365.0, "level_prior": False, "venue_specific": True},
    "dixon_coles_hl365_hybrid": {"half_life_days": 365.0, "level_prior": False, "hybrid_totals": True},
    "dixon_coles_venue_hybrid": {"half_life_days": 365.0, "level_prior": False, "venue_specific": True,
                                 "hybrid_totals": True},
}
# Pre-registered form strength (docs/audits/2026-11-06-formstaerke-test.md): legacy rates times
# exp(0.11 * form gap) in domestic league games; elsewhere the legacy rates unchanged. Production
# basis since 07.11.2026 (owner decision; football_form_strength.py).
GOAL_MODEL_FORM_STRENGTH = "legacy_form_strength_v1"
PRODUCTION_GOAL_MODEL = GOAL_MODEL_FORM_STRENGTH
GOAL_MODELS = (GOAL_MODEL_LEGACY,) + tuple(GOAL_MODEL_OPTIONS) + (GOAL_MODEL_FORM_STRENGTH,)
# Shadow candidate basis (plan docs/superpowers/plans/2026-10-22-hybrid-aktivierung.md):
# the coherent hybrid carries its own prediction/contract pins, so caches,
# candidates and ORIGINALs of the two bases never satisfy each other's contract.
# Production keeps the legacy basis; every release check compares against
# CHALLENGE_PREDICTION_VERSION, so a candidate of another basis is never released.
GOAL_MODEL_SHADOW_CANDIDATE = "dixon_coles_hl365_hybrid"
assert GOAL_MODEL_SHADOW_CANDIDATE in GOAL_MODEL_OPTIONS
GOAL_MODEL_PREDICTION_VERSIONS = {
    GOAL_MODEL_LEGACY: LEGACY_PREDICTION_VERSION,
    GOAL_MODEL_FORM_STRENGTH: FORM_STRENGTH_PREDICTION_VERSION,
    GOAL_MODEL_SHADOW_CANDIDATE: "challenge-engine:dc-hl365-hybrid-joint-calibration-v1",
}
GOAL_MODEL_CONTRACT_SIGNATURES = {
    GOAL_MODEL_LEGACY: CHALLENGE_MODEL_CONTRACT_SIGNATURE,
    # The monetary ticket contract is unchanged; the prediction version separates the bases.
    GOAL_MODEL_FORM_STRENGTH: CHALLENGE_MODEL_CONTRACT_SIGNATURE,
    GOAL_MODEL_SHADOW_CANDIDATE: CHALLENGE_MODEL_CONTRACT_SIGNATURE + "+dc-hl365-hybrid-v1",
}


def prediction_version_for_goal_model(goal_model: str) -> str:
    """Prediction/cache provenance token of one rate basis.

    Registered bases have fixed pins; analysis-only variants derive a token that
    is never equal to a registered one, so their artifacts cannot be released.
    """
    if goal_model not in GOAL_MODELS:
        raise ValueError("goal_model is invalid")
    return GOAL_MODEL_PREDICTION_VERSIONS.get(
        goal_model, f"{CHALLENGE_PREDICTION_VERSION}+analysis:{goal_model}")


def model_contract_signature_for_goal_model(goal_model: str) -> str:
    """Model contract token of one rate basis (see ``prediction_version_for_goal_model``)."""
    if goal_model not in GOAL_MODELS:
        raise ValueError("goal_model is invalid")
    return GOAL_MODEL_CONTRACT_SIGNATURES.get(
        goal_model, f"{CHALLENGE_MODEL_CONTRACT_SIGNATURE}+analysis:{goal_model}")


def goal_model_for_prediction_version(prediction_version: Any) -> Optional[str]:
    """Registered basis of a prediction version; analysis tokens are not registered."""
    for goal_model, version in GOAL_MODEL_PREDICTION_VERSIONS.items():
        if version == prediction_version:
            return goal_model
    return None


@dataclass(frozen=True)
class MarketSpec:
    key: str
    market: str
    selection: str
    kind: str
    side: Optional[str] = None
    threshold: Optional[float] = None
    low: Optional[int] = None
    high: Optional[int] = None


@dataclass(frozen=True)
class ValidationMetrics:
    observations: int
    brier_score: Optional[float]
    baseline_brier_score: Optional[float]
    relative_improvement: Optional[float]
    expected_calibration_error: Optional[float]
    passed: bool
    calibration_bins: int = 0
    min_bin_size: int = 0
    max_calibration_error: Optional[float] = None
    max_error_bin_size: int = 0
    max_error_bin_mean_probability: Optional[float] = None
    raw_brier_score: Optional[float] = None
    # Positive values mean that the model lost less than the paired baseline.
    paired_loss_mean: Optional[float] = None
    paired_loss_hac_standard_error: Optional[float] = None
    paired_loss_lower_confidence_bound: Optional[float] = None
    paired_loss_p_value: Optional[float] = None
    fdr_q_value: Optional[float] = None
    tested_hypotheses: int = 0
    # Paired-loss/HAC/FDR evidence required for every Echtgeld release path.
    statistical_release_passed: bool = False
    prediction_version: Optional[str] = None


@dataclass
class ChallengeCandidate:
    candidate_id: str
    fixture_id: int
    league_id: int
    league_name: str
    kickoff: str
    home_team_id: int
    away_team_id: int
    home_team: str
    away_team: str
    market_key: str
    market: str
    selection: str
    probability: float
    conservative_probability: float
    probability_haircut_pp: float
    model_price: float
    evidence_score: float
    model_spread_pp: float
    expected_home_goals: float
    expected_away_goals: float
    venue_samples: tuple[int, int]
    form_samples: tuple[int, int]
    validation: Optional[ValidationMetrics]
    expected_market_home: Optional[float] = None
    expected_market_away: Optional[float] = None
    expected_unit: Optional[str] = None
    model_scope: str = MODEL_SCOPE_SAME_COMPETITION
    reasons: list[str] = field(default_factory=list)
    blocked_reasons: list[str] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)
    prediction_version: Optional[str] = None
    # Optional Daily3 comparison metadata. Never a probability/release input.
    market_comparison: Optional[dict[str, Any]] = None
    # Actual overall A-international samples for the national-team model.
    # Venue samples keep their literal home/away meaning and may be zero.
    national_samples: tuple[int, int] = (0, 0)

    @property
    def base_eligible(self) -> bool:
        return not self.blocked_reasons

    @property
    def eligible(self) -> bool:
        return candidate_is_credible(self)

    @property
    def forecast_eligible(self) -> bool:
        """Whether the candidate is a model forecast, not necessarily a tip."""
        return candidate_is_forecast_credible(self)

    @property
    def minimum_odds(self) -> float:
        """First offered price meeting ROI and 15K leg-usefulness gates."""
        price = minimum_recommendation_odds(
            self.conservative_probability * 100.0,
            minimum_expected_roi_percent=MIN_LEG_EXPECTED_ROI * 100.0,
            minimum_published_odds=MIN_CHALLENGE_LEG_ODDS,
        )
        return price if price is not None else math.inf

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.market_comparison is None:
            payload.pop('market_comparison')
        if self.national_samples == (0, 0):
            payload.pop("national_samples")
        # Preserve authenticated historical payload shape; absence is not a
        # current-version claim and must never become a newly signed null.
        if self.prediction_version is None:
            payload.pop("prediction_version")
        if self.validation is not None and self.validation.prediction_version is None:
            payload["validation"].pop("prediction_version")
        payload["base_eligible"] = self.base_eligible
        payload["eligible"] = self.eligible
        payload["forecast_eligible"] = self.forecast_eligible
        return payload


@dataclass
class WettfinderDoubleChanceCandidate(ChallengeCandidate):
    """Live-in-memory display metadata; the shared ticket dataclass stays unchanged."""

    result_probabilities: Optional[tuple[float, float, float]] = None

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload.pop('result_probabilities')
        return payload


@dataclass(frozen=True)
class QuotedLeg:
    candidate: ChallengeCandidate
    odds: float
    expected_roi: float
    quote_observation_id: Optional[int] = None
    quote_source: str = "N1Bet"
    quoted_at: Optional[str] = None
    fetched_at: Optional[str] = None
    bookmaker_count: int = 1
    quote_low: Optional[float] = None
    quote_high: Optional[float] = None


@dataclass(frozen=True)
class QuotedTicket:
    legs: tuple[QuotedLeg, ...]
    total_odds: float
    joint_probability: float
    expected_roi: float
    stake_fraction: float
    model_dependency_factor: float
    dependence_floor_probability: float

    @property
    def potential_multiplier(self) -> float:
        return self.total_odds


def market_specs(*, include_extended_ranges: bool = True) -> tuple[MarketSpec, ...]:
    """Return the N1Bet-compatible market subset the model can settle exactly."""
    specs: list[MarketSpec] = [
        MarketSpec("RESULT_HOME", "Endergebnis", "Heimsieg", "result", side="home"),
        MarketSpec("RESULT_DRAW", "Endergebnis", "Unentschieden", "result", side="draw"),
        MarketSpec("RESULT_AWAY", "Endergebnis", "Auswärtssieg", "result", side="away"),
        MarketSpec("DC_1X", "Doppelte Chance", "1X", "double_chance", side="1X"),
        MarketSpec("DC_X2", "Doppelte Chance", "X2", "double_chance", side="X2"),
        MarketSpec("DC_12", "Doppelte Chance", "12", "double_chance", side="12"),
        MarketSpec("BTTS_YES", "Beide Teams treffen", "Ja", "btts", side="yes"),
        MarketSpec("BTTS_NO", "Beide Teams treffen", "Nein", "btts", side="no"),
    ]

    for threshold in (0.5, 1.5, 2.5, 3.5, 4.5):
        token = str(threshold).replace(".", "_")
        specs.extend(
            (
                MarketSpec(
                    f"TOTAL_OVER_{token}",
                    "Gesamttore",
                    f"Über {threshold}",
                    "total",
                    side="over",
                    threshold=threshold,
                ),
                MarketSpec(
                    f"TOTAL_UNDER_{token}",
                    "Gesamttore",
                    f"Unter {threshold}",
                    "total",
                    side="under",
                    threshold=threshold,
                ),
            )
        )

    for team_side, market_label in (
        ("home", "Team 1 Gesamttore"),
        ("away", "Team 2 Gesamttore"),
    ):
        prefix = "HOME" if team_side == "home" else "AWAY"
        for threshold in (0.5, 1.5, 2.5):
            token = str(threshold).replace(".", "_")
            specs.extend(
                (
                    MarketSpec(
                        f"{prefix}_OVER_{token}",
                        market_label,
                        f"Über {threshold}",
                        "team_total",
                        side=f"{team_side}_over",
                        threshold=threshold,
                    ),
                    MarketSpec(
                        f"{prefix}_UNDER_{token}",
                        market_label,
                        f"Unter {threshold}",
                        "team_total",
                        side=f"{team_side}_under",
                        threshold=threshold,
                    ),
                )
            )
        specs.extend(
            (
                MarketSpec(
                    f"{prefix}_RANGE_1_3",
                    market_label,
                    "1-3 Tore",
                    "team_range",
                    side=team_side,
                    low=1,
                    high=3,
                ),
                MarketSpec(
                    f"{prefix}_RANGE_2_4",
                    market_label,
                    "2-4 Tore",
                    "team_range",
                    side=team_side,
                    low=2,
                    high=4,
                ),
            )
        )

    specs.extend(
        (
            MarketSpec(
                "RESULT_TOTAL_1X_UNDER_3_5",
                "Resultat & Gesamttore 3,5",
                "1X und Unter 3,5",
                "result_total",
                side="1X_under",
                threshold=3.5,
            ),
            MarketSpec(
                "RESULT_TOTAL_X2_UNDER_3_5",
                "Resultat & Gesamttore 3,5",
                "X2 und Unter 3,5",
                "result_total",
                side="X2_under",
                threshold=3.5,
            ),
            MarketSpec(
                "RESULT_TOTAL_12_OVER_1_5",
                "Resultat & Gesamttore 1,5",
                "12 und Über 1,5",
                "result_total",
                side="12_over",
                threshold=1.5,
            ),
            MarketSpec(
                "MIXED_BTTS_OR_OVER_2_5",
                "Gemischte Chance",
                "BTTS Ja oder Über 2,5 Tore",
                "mixed_or",
                side="btts_yes_or_over",
                threshold=2.5,
            ),
            MarketSpec(
                "MIXED_HOME_OR_OVER_2_5",
                "Gemischte Chance",
                "Team 1 gewinnt oder Über 2,5 Tore",
                "mixed_or",
                side="home_or_over",
                threshold=2.5,
            ),
            MarketSpec(
                "MIXED_AWAY_OR_OVER_2_5",
                "Gemischte Chance",
                "Team 2 gewinnt oder Über 2,5 Tore",
                "mixed_or",
                side="away_or_over",
                threshold=2.5,
            ),
        )
    )

    for threshold in (5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5):
        token = str(threshold).replace(".", "_")
        specs.extend(
            (
                MarketSpec(
                    f"CORNERS_OVER_{token}",
                    "Eckbälle: Gesamtzahl",
                    f"Über {threshold}",
                    "corner_total",
                    side="over",
                    threshold=threshold,
                ),
                MarketSpec(
                    f"CORNERS_UNDER_{token}",
                    "Eckbälle: Gesamtzahl",
                    f"Unter {threshold}",
                    "corner_total",
                    side="under",
                    threshold=threshold,
                ),
            )
        )
    for team_side, market_label in (
        ("home", "Eckbälle: Gesamtzahl Team 1"),
        ("away", "Eckbälle: Gesamtzahl Team 2"),
    ):
        prefix = "HOME_CORNERS" if team_side == "home" else "AWAY_CORNERS"
        for threshold in (2.5, 3.5, 4.5, 5.5):
            token = str(threshold).replace(".", "_")
            specs.extend(
                (
                    MarketSpec(
                        f"{prefix}_OVER_{token}",
                        market_label,
                        f"Über {threshold}",
                        "team_corners",
                        side=f"{team_side}_over",
                        threshold=threshold,
                    ),
                    MarketSpec(
                        f"{prefix}_UNDER_{token}",
                        market_label,
                        f"Unter {threshold}",
                        "team_corners",
                        side=f"{team_side}_under",
                        threshold=threshold,
                    ),
                )
            )

    for threshold in (1.5, 2.5, 3.5, 4.5):
        token = str(threshold).replace(".", "_")
        specs.extend(
            (
                MarketSpec(
                    f"YELLOW_OVER_{token}",
                    "Gesamtzahl Gelbe Karten",
                    f"Über {threshold}",
                    "yellow_total",
                    side="over",
                    threshold=threshold,
                ),
                MarketSpec(
                    f"YELLOW_UNDER_{token}",
                    "Gesamtzahl Gelbe Karten",
                    f"Unter {threshold}",
                    "yellow_total",
                    side="under",
                    threshold=threshold,
                ),
            )
        )
    for team_side, market_label in (
        ("home", "Gelbe Karten: Gesamtzahl Team 1"),
        ("away", "Gelbe Karten: Gesamtzahl Team 2"),
    ):
        prefix = "HOME_YELLOW" if team_side == "home" else "AWAY_YELLOW"
        for threshold in (0.5, 1.5, 2.5):
            token = str(threshold).replace(".", "_")
            specs.extend(
                (
                    MarketSpec(
                        f"{prefix}_OVER_{token}",
                        market_label,
                        f"Über {threshold}",
                        "team_yellow",
                        side=f"{team_side}_over",
                        threshold=threshold,
                    ),
                    MarketSpec(
                        f"{prefix}_UNDER_{token}",
                        market_label,
                        f"Unter {threshold}",
                        "team_yellow",
                        side=f"{team_side}_under",
                        threshold=threshold,
                    ),
                )
            )
    if include_extended_ranges:
        specs.extend(
            MarketSpec(f"TOTAL_RANGE_{low}_{high}", "Gesamttore", f"{low}-{high} Tore",
                       "total_range", low=low, high=high)
            for low, high in ((1, 3), (1, 4), (2, 4), (2, 3))
        )
        specs.extend(
            MarketSpec(f"{prefix}_RANGE_1_4", label, "1-4 Tore", "team_range",
                       side=side, low=1, high=4)
            for prefix, label, side in (("HOME", "Team 1 Gesamttore", "home"),
                                        ("AWAY", "Team 2 Gesamttore", "away"))
        )
    return tuple(specs)


# The immutable v1/v2 joint recipes were fitted against the original catalog.
# Extra settlement projections must not change its atoms or target weights.
LEGACY_MARKET_SPECS = market_specs(include_extended_ranges=False)
JOINT_FIT_MARKET_SPECS = LEGACY_MARKET_SPECS
MARKET_SPECS = market_specs()
PROJECTION_ONLY_MARKET_KEYS = frozenset(spec.key for spec in MARKET_SPECS) - frozenset(
    spec.key for spec in JOINT_FIT_MARKET_SPECS)
MARKET_BY_KEY = {spec.key: spec for spec in MARKET_SPECS}
COUNT_MARKET_KINDS = {"corner_total", "team_corners", "yellow_total", "team_yellow"}
GOAL_MARKET_SPECS = tuple(spec for spec in LEGACY_MARKET_SPECS if spec.kind not in COUNT_MARKET_KINDS)
GOAL_PROJECTION_MARKET_SPECS = tuple(spec for spec in MARKET_SPECS if spec.kind not in COUNT_MARKET_KINDS)

def _supplemental_market_specs() -> tuple[MarketSpec, ...]:
    """Only the named 90-minute combos, separate from fitting and ticket selection."""
    side_labels = {"1": "W1", "X": "X", "2": "W2", "1X": "1X", "12": "12", "X2": "X2"}
    specs = []
    for side, label in side_labels.items():
        for outcome, german in (("yes", "Ja"), ("no", "Nein")):
            specs.append(MarketSpec(f"RESULT_BTTS_{side}_{outcome.upper()}", "Resultat & Beide Teams treffen",
                                    f"{label} und {german}", "result_btts", side=f"{side}_{outcome}"))
        for whole_line in (1, 2, 3, 4):
            for direction, german in (("over", "Über"), ("under", "Unter")):
                key = f"RESULT_TOTAL_{side}_{direction.upper()}_{whole_line}_5"
                if key not in MARKET_BY_KEY:
                    specs.append(MarketSpec(key, f"Resultat & Gesamttore {whole_line},5",
                                            f"{label} und {german} {whole_line},5", "result_total",
                                            side=f"{side}_{direction}", threshold=whole_line + .5))
    interval = "Resultat & Gesamttore (Verlängertes Intervall)"
    for side in ("1", "X", "2"):
        label = side_labels[side]
        ranges = (((2, 2), (2, 4), (2, 6), (4, 4), (4, 6), (6, 6)) if side == "X" else
                  ((low, high) for low in range(1, 6) for high in range(low + 1, 7)))
        for low, high in ranges:
            selection = f"genau {low}" if low == high else f"{low}–{high}"
            specs.append(MarketSpec(f"RESULT_RANGE_{side}_{low}_{high}", interval,
                                    f"{label} und {selection} Tore", "result_range",
                                    side=side, low=low, high=high))
        if side != "X":
            specs.append(MarketSpec(f"RESULT_RANGE_{side}_7_PLUS", interval, f"{label} und 7+ Tore",
                                    "result_range", side=side, low=7))
    return tuple(specs)


SUPPLEMENTAL_MARKET_SPECS = _supplemental_market_specs()
SUPPLEMENTAL_MARKET_BY_KEY = {spec.key: spec for spec in SUPPLEMENTAL_MARKET_SPECS}
COMPOUND_GOAL_MARKET_SPECS = tuple(spec for spec in MARKET_SPECS if spec.kind == "result_total") + SUPPLEMENTAL_MARKET_SPECS
_COMPOUND_GOAL_BY_KEY = {spec.key: spec for spec in COMPOUND_GOAL_MARKET_SPECS}


def market_spec_for_projection(key: object) -> Optional[MarketSpec]:
    """The exact outcome definition; legacy fitting/admission still uses MARKET_BY_KEY."""
    if not isinstance(key, str):
        return None
    return MARKET_BY_KEY.get(key) or SUPPLEMENTAL_MARKET_BY_KEY.get(key)


# Broad safety lines are useful calibration outputs and often weak featured
# cards.  In the normal Wettfinder this classification is presentation metadata
# only; ``select_wettfinder_catalog`` never uses it as an eligibility gate.  The
# separate challenge-mode shortlist keeps its established presentation contract.
# Team under 1.5 is deliberately not classified as broad either.
BASIC_FORECAST_KINDS = frozenset({"double_chance", "team_range", "mixed_or"})
MAX_PUBLIC_SELECTIONS_PER_KIND = 3


def market_is_basic_forecast(market_key: str) -> bool:
    """Return whether a market is too broad for a consumer Top-Auswahl."""

    spec = MARKET_BY_KEY.get(str(market_key or "").strip())
    if spec is None:
        return False
    if spec.kind in BASIC_FORECAST_KINDS:
        return True
    side = str(spec.side or "")
    threshold = spec.threshold
    broad_lines = {
        "total": {("over", 0.5), ("under", 4.5)},
        "team_total": {("over", 0.5), ("under", 2.5)},
        "corner_total": {("over", 5.5), ("under", 11.5)},
        "team_corners": {("over", 2.5), ("under", 5.5)},
        "yellow_total": {("over", 1.5), ("under", 4.5)},
        "team_yellow": {("over", 0.5), ("under", 2.5)},
    }
    if spec.kind not in broad_lines or threshold is None:
        return False
    direction = "over" if side.endswith("over") else "under" if side.endswith("under") else ""
    return (direction, float(threshold)) in broad_lines[spec.kind]


def candidate_model_utility(candidate: ChallengeCandidate) -> float:
    """Price-independent usefulness from demonstrated OOS model skill."""

    if not isinstance(candidate, ChallengeCandidate):
        return 0.0
    improvement = (
        candidate.validation.relative_improvement
        if candidate.validation
        and candidate.validation.relative_improvement is not None
        else 0.0
    )
    evidence_weight = min(max(float(candidate.evidence_score) / 100.0, 0.0), 1.0)
    return max(float(improvement), 0.0) * evidence_weight


def candidate_selection_rank(
    candidate: ChallengeCandidate,
) -> tuple[float, float, float, float, float, float]:
    """Canonical quote-free ranking shared by context and public selection."""

    improvement = (
        candidate.validation.relative_improvement
        if candidate.validation
        and candidate.validation.relative_improvement is not None
        else -1.0
    )
    return (
        candidate_model_utility(candidate),
        float(candidate.evidence_score),
        float(improvement),
        -float(candidate.model_spread_pp),
        -float(candidate.probability_haircut_pp),
        float(candidate.conservative_probability),
    )


def candidate_context_summary(candidate: ChallengeCandidate) -> str:
    """Return one compact consumer-safe status line for context inputs."""

    context = candidate.context if isinstance(candidate.context, dict) else {}
    generic_labels = {
        "passed": "geprüft",
        "observed": "geprüft",
        "neutral": "geprüft, kein belastbares Veto",
        "pending": "noch offen",
        "unavailable": "nicht verfügbar",
        "provisional": "in Prüfung",
        "required_missing": "noch offen",
        "blocked": "spricht gegen die Auswahl",
    }

    def label(axis: str) -> str:
        payload = context.get(axis)
        status = payload.get("status") if isinstance(payload, dict) else None
        status = str(status or "")
        if axis == "injuries" and isinstance(payload, dict):
            if status == "observed":
                reported = payload.get("reported_players")
                complete = payload.get("impact_assessment_complete")
                unassessed = payload.get("unassessed_player_names")
                if reported == 0 and complete is True:
                    return "geprüft, keine gemeldet"
                if complete is True:
                    return "Liste und Veto geprüft"
                if isinstance(unassessed, list):
                    count = len([name for name in unassessed if str(name).strip()])
                    if count:
                        return f"Liste geprüft, Wirkung für {count} nicht modelliert"
                return "Liste geprüft, Wirkung nicht modelliert"
            if status == "blocked":
                return "verifizierte Wirkung spricht dagegen"
        if axis == "lineups" and isinstance(payload, dict):
            required = payload.get("required") is True
            if status == "confirmation_due":
                return "fehlen – keine vollständige Bestätigung kurz vor Anpfiff"
            if status in {"required_missing", "pending"}:
                return (
                    "fehlen (erforderlich)"
                    if required
                    else "für vollständige Bestätigung noch offen"
                )
            if status == "passed":
                return "bestätigt"
        return generic_labels.get(status, "nicht belegt")

    return (
        f"Kontext: H2H {label('h2h')} · "
        f"Ausfälle {label('injuries')} · "
        f"Wetter {label('weather')} · "
        f"Aufstellungen {label('lineups')}"
    )
CORNER_MARKET_SPECS = tuple(
    spec for spec in MARKET_SPECS if spec.kind in {"corner_total", "team_corners"}
)
YELLOW_MARKET_SPECS = tuple(
    spec for spec in MARKET_SPECS if spec.kind in {"yellow_total", "team_yellow"}
)


def _finite_nonnegative(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric) or numeric < 0:
        return None
    return numeric


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _parse_kickoff(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fixture_datetime(fixture: dict[str, Any]) -> Optional[datetime]:
    if not isinstance(fixture, dict):
        return None
    fixture_data = fixture.get("fixture")
    if not isinstance(fixture_data, dict):
        return None
    return _parse_kickoff(fixture_data.get("date"))


def _fixture_score(fixture: dict[str, Any]) -> Optional[tuple[int, int]]:
    if not isinstance(fixture, dict) or not isinstance(fixture.get("goals"), dict):
        return None
    metadata = fixture.get("fixture")
    status = metadata.get("status") if isinstance(metadata, dict) else None
    status_code = status.get("short") if isinstance(status, dict) else None
    # Explicit live/AET/PEN totals are not completed regulation scores. Keep
    # statusless legacy originals (including results-only CSV) replayable; the
    # public history provider independently requires FT or its named CSV source.
    if status_code is not None and status_code != "FT":
        return None
    home = fixture["goals"].get("home")
    away = fixture["goals"].get("away")
    if isinstance(home, bool) or isinstance(away, bool):
        return None
    if not isinstance(home, int) or not isinstance(away, int) or home < 0 or away < 0:
        return None
    return home, away


def _is_completed_before(fixture: dict[str, Any], before: datetime) -> bool:
    score = _fixture_score(fixture)
    played_at = _fixture_datetime(fixture)
    return score is not None and played_at is not None and played_at < before


def _fixture_xg(fixture: dict[str, Any]) -> Optional[tuple[float, float]]:
    """Expected-Goals-Paar (Heim, Auswärts) aus challenge_stats, sonst None."""
    if not isinstance(fixture, dict):
        return None
    stats = fixture.get("challenge_stats")
    if not isinstance(stats, dict):
        return None
    home = _finite_nonnegative(stats.get("xg_home"))
    away = _finite_nonnegative(stats.get("xg_away"))
    if (
        home is None
        or away is None
        or home > XG_MAX_MATCH_VALUE
        or away > XG_MAX_MATCH_VALUE
    ):
        return None
    return home, away


def score_matrix(home_lambda: float, away_lambda: float, max_goals: int = 25,
                 rho: float = 0.0) -> dict[tuple[int, int], float]:
    """Return a normalized independent-Poisson score matrix.

    ``rho`` (default 0, identical law) applies the Dixon-Coles low-score
    correction to the 0:0, 1:0, 0:1 and 1:1 cells before renormalisation; it
    is only set by the opt-in ``GOAL_MODEL_DIXON_COLES`` basis.
    """
    home_rate = _finite_nonnegative(home_lambda)
    away_rate = _finite_nonnegative(away_lambda)
    if home_rate is None or away_rate is None or home_rate > 8 or away_rate > 8:
        raise ValueError("Goal rates must be finite and between 0 and 8")
    if not isinstance(max_goals, int) or max_goals < 5:
        raise ValueError("max_goals must be an integer of at least 5")

    def poisson(k: int, rate: float) -> float:
        if rate == 0:
            return 1.0 if k == 0 else 0.0
        return math.exp(k * math.log(rate) - rate - math.lgamma(k + 1))

    def marginal(rate: float) -> list[float]:
        values = [poisson(goals, rate) for goals in range(max_goals + 1)]
        tail = max(0.0, 1.0 - sum(values))
        if tail > 0.00001:
            raise ValueError("max_goals truncates too much probability mass")
        values[-1] += tail
        mass = sum(values)
        return [value / mass for value in values]

    home_probabilities = marginal(home_rate)
    away_probabilities = marginal(away_rate)
    matrix = {
        (home, away): home_probabilities[home] * away_probabilities[away]
        for home in range(max_goals + 1)
        for away in range(max_goals + 1)
    }
    if rho:
        from football_dixon_coles import tau_correction
        rho_value = float(rho)
        if not math.isfinite(rho_value) or not -1.0 < rho_value < 1.0:
            raise ValueError("rho must be a finite dependence parameter in (-1, 1)")
        for cell in ((0, 0), (1, 0), (0, 1), (1, 1)):
            factor = tau_correction(cell[0], cell[1], home_rate, away_rate, rho_value)
            if factor <= 0.0:
                raise ValueError("rho leaves the valid Dixon-Coles range for these rates")
            matrix[cell] *= factor
    mass = sum(matrix.values())
    if mass <= 0:
        raise ValueError("Score matrix has no probability mass")
    return {score: probability / mass for score, probability in matrix.items()}


def _compound_result_matches(side: str, home: int, away: int) -> bool:
    return {
        "1": home > away,
        "X": home == away,
        "2": home < away,
        "1X": home >= away,
        "12": home != away,
        "X2": home <= away,
    }[side]


def market_outcome(spec: MarketSpec, home_count: int, away_count: int) -> bool:
    """Settle a supported market on its two full-time count values."""
    if not isinstance(spec, MarketSpec):
        raise ValueError("spec must be a supported MarketSpec")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in (home_count, away_count)
    ):
        raise ValueError("market counts must be non-negative integers")
    home_goals = home_count
    away_goals = away_count
    total = home_count + away_count
    if spec.kind == "result":
        return {
            "home": home_goals > away_goals,
            "draw": home_goals == away_goals,
            "away": home_goals < away_goals,
        }[str(spec.side)]
    if spec.kind == "double_chance":
        return {
            "1X": home_goals >= away_goals,
            "X2": home_goals <= away_goals,
            "12": home_goals != away_goals,
        }[str(spec.side)]
    if spec.kind == "btts":
        scored = home_goals > 0 and away_goals > 0
        return scored if spec.side == "yes" else not scored
    if spec.kind == "total":
        return total > float(spec.threshold) if spec.side == "over" else total < float(spec.threshold)
    if spec.kind == "total_range":
        return int(spec.low) <= total <= int(spec.high)
    if spec.kind == "team_total":
        goals = home_goals if str(spec.side).startswith("home") else away_goals
        return goals > float(spec.threshold) if str(spec.side).endswith("over") else goals < float(spec.threshold)
    if spec.kind == "team_range":
        goals = home_goals if spec.side == "home" else away_goals
        return int(spec.low) <= goals <= int(spec.high)
    if spec.kind == "result_total":
        side, direction = str(spec.side).split("_", 1)
        line_satisfied = {"under": total < float(spec.threshold), "over": total > float(spec.threshold)}[direction]
        return line_satisfied and _compound_result_matches(side, home_goals, away_goals)
    if spec.kind == "result_btts":
        side, selection = str(spec.side).split("_", 1)
        both_scored = home_goals > 0 and away_goals > 0
        return (both_scored == {"yes": True, "no": False}[selection]
                and _compound_result_matches(side, home_goals, away_goals))
    if spec.kind == "result_range":
        return (int(spec.low) <= total and (spec.high is None or total <= spec.high)
                and _compound_result_matches(str(spec.side), home_goals, away_goals))
    if spec.kind == "mixed_or":
        over = total > float(spec.threshold)
        return {
            "btts_yes_or_over": (home_goals > 0 and away_goals > 0) or over,
            "home_or_over": home_goals > away_goals or over,
            "away_or_over": home_goals < away_goals or over,
        }[str(spec.side)]
    if spec.kind in {"corner_total", "yellow_total"}:
        return total > float(spec.threshold) if spec.side == "over" else total < float(spec.threshold)
    if spec.kind in {"team_corners", "team_yellow"}:
        count = home_count if str(spec.side).startswith("home") else away_count
        return count > float(spec.threshold) if str(spec.side).endswith("over") else count < float(spec.threshold)
    raise ValueError(f"Unsupported market kind: {spec.kind}")


@lru_cache(maxsize=4096)
def markets_mutually_exclusive(left_key: str, right_key: str) -> bool:
    """Whether two selections for one fixture can never both settle as wins.

    Compare only within the same count family: goals, corners or cards.
    The grid extends beyond both definitions' thresholds, so the existing
    settlement rules decide conflicts instead of market-name heuristics.
    """
    left = market_spec_for_projection(left_key)
    right = market_spec_for_projection(right_key)
    if left is None or right is None or left_key == right_key:
        return False

    def family(spec: MarketSpec) -> str:
        if spec.kind in {"corner_total", "team_corners"}:
            return "corners"
        if spec.kind in {"yellow_total", "team_yellow"}:
            return "yellow"
        return "goals"

    if family(left) != family(right):
        return False
    bound = max(
        2,
        math.ceil(max(
            float(left.threshold or 0), float(right.threshold or 0),
            float(left.low or 0), float(right.low or 0),
            float(left.high or 0), float(right.high or 0),
        )) + 2,
    )
    return not any(
        market_outcome(left, home, away)
        and market_outcome(right, home, away)
        for home in range(bound + 1)
        for away in range(bound + 1)
    )


def market_probability(matrix: dict[tuple[int, int], float], spec: MarketSpec) -> float:
    return sum(
        probability
        for (home_goals, away_goals), probability in matrix.items()
        if market_outcome(spec, home_goals, away_goals)
    )


@lru_cache(maxsize=8)
def _market_score_masks(
    scores: tuple[tuple[int, int], ...],
    specs: tuple[MarketSpec, ...],
) -> tuple[tuple[tuple[int, int], ...], ...]:
    """Cache settlement masks for the fixed goal/count grids and market catalog."""
    return tuple(
        tuple(
            (home_count, away_count)
            for home_count, away_count in scores
            if market_outcome(spec, home_count, away_count)
        )
        for spec in specs
    )


def _market_probabilities(
    matrix: dict[tuple[int, int], float],
    specs: Iterable[MarketSpec],
) -> dict[str, float]:
    """Settle several markets without re-evaluating unchanged cell predicates."""
    ordered_specs = tuple(specs)
    masks = _market_score_masks(tuple(matrix), ordered_specs)
    return {
        spec.key: sum(matrix[score] for score in mask)
        for spec, mask in zip(ordered_specs, masks)
    }


def supplemental_goal_probabilities(model: object, *, keys: Iterable[str] | None = None) -> dict[str, float]:
    """Project the successful active goal law onto these joint events; do not refit."""
    value = model
    for key in ("distribution_capture", "families", "goals", "active"):
        if not isinstance(value, dict):
            return {}
        value = value.get(key)
    if not isinstance(value, dict) or not isinstance(value.get("diagnostics"), dict):
        return {}
    cells = value.get("effective_cells")
    if value["diagnostics"].get("success") is not True or not isinstance(cells, (tuple, list)) or not cells:
        return {}
    matrix = {}
    for cell in cells:
        if not isinstance(cell, (tuple, list)) or len(cell) != 3:
            return {}
        home, away, mass = cell
        if (type(home) is not int or type(away) is not int or min(home, away) < 0
                or type(mass) not in (int, float) or not 0.0 <= mass <= 1.0 or (home, away) in matrix):
            return {}
        matrix[home, away] = mass
    if not math.isclose(math.fsum(matrix.values()), 1.0, rel_tol=0.0, abs_tol=1e-10):
        return {}
    specs = COMPOUND_GOAL_MARKET_SPECS if keys is None else tuple(
        _COMPOUND_GOAL_BY_KEY[key] for key in dict.fromkeys(keys) if key in _COMPOUND_GOAL_BY_KEY)
    projected = _market_probabilities(matrix, specs)
    # The verified input may sum very slightly above one after normalization.
    return {key: min(probability, 1.0) for key, probability in projected.items()}


def _fixture_market_counts(
    spec: MarketSpec,
    fixture: dict[str, Any],
) -> Optional[tuple[int, int]]:
    if spec.kind not in COUNT_MARKET_KINDS:
        return _fixture_score(fixture)
    stats = fixture.get("challenge_stats") or {}
    if spec.kind in {"corner_total", "team_corners"}:
        home_value = stats.get("corners_home")
        away_value = stats.get("corners_away")
    else:
        home_value = stats.get("yellow_cards_home")
        away_value = stats.get("yellow_cards_away")
    if (
        isinstance(home_value, bool)
        or isinstance(away_value, bool)
        or not isinstance(home_value, int)
        or not isinstance(away_value, int)
        or home_value < 0
        or away_value < 0
    ):
        return None
    return home_value, away_value


def _fixture_market_outcome(spec: MarketSpec, fixture: dict[str, Any]) -> Optional[bool]:
    counts = _fixture_market_counts(spec, fixture)
    return market_outcome(spec, *counts) if counts is not None else None


def _venue_home_edge_unknown(fixture: dict[str, Any]) -> bool:
    return (
        fixture.get("challenge_neutral_venue") is True
        or fixture.get("challenge_venue_unknown") is True
    )


def _team_observations(
    fixtures: Iterable[dict[str, Any]],
    team_id: int,
    before: datetime,
    *,
    venue: Optional[str],
    limit: int,
    _fixtures: Optional[list[dict[str, Any]]] = None,
) -> list[tuple[float, float, datetime, Optional[float], Optional[float]]]:
    """Letzte Spiele eines Teams: (Tore, Gegentore, Datum, xG, xGA)."""
    rows: list[tuple[float, float, datetime, Optional[float], Optional[float]]] = []
    ordered = sorted(
        fixtures,
        key=lambda item: _fixture_datetime(item) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    for fixture in ordered:
        if not _is_completed_before(fixture, before):
            continue
        teams = fixture.get("teams", {})
        home_id = teams.get("home", {}).get("id")
        away_id = teams.get("away", {}).get("id")
        if team_id not in {home_id, away_id}:
            continue
        actual_venue = "home" if home_id == team_id else "away"
        if venue is not None and _venue_home_edge_unknown(fixture):
            continue
        if venue is not None and actual_venue != venue:
            continue
        home_goals, away_goals = _fixture_score(fixture) or (None, None)
        if home_goals is None:
            continue
        scored, conceded = (
            (home_goals, away_goals) if actual_venue == "home" else (away_goals, home_goals)
        )
        xg_pair = _fixture_xg(fixture)
        if xg_pair is not None:
            xg_scored, xg_conceded = (
                xg_pair if actual_venue == "home" else (xg_pair[1], xg_pair[0])
            )
        else:
            xg_scored, xg_conceded = None, None
        rows.append(
            (float(scored), float(conceded), _fixture_datetime(fixture), xg_scored, xg_conceded)
        )
        if _fixtures is not None:
            _fixtures.append(fixture)
        if len(rows) >= limit:
            break
    return rows


def _mean(values: Iterable[float]) -> float:
    values = list(values)
    if not values:
        raise ValueError("At least one observation is required")
    return sum(values) / len(values)


def _paired_loss_statistics(
    probabilities: list[float],
    baselines: list[float],
    outcomes: list[int],
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
]:
    """Return paired Brier advantage, HAC-SE, lower bound and one-sided p.

    Every row compares model and baseline on the *same* already generated
    walk-forward prediction.  Positive loss differences therefore mean the
    model beat its contemporaneous baseline without adding any future data.
    A Bartlett/Newey-West long-run variance protects the uncertainty estimate
    against short serial runs in chronological match order.
    """

    if not probabilities or not (
        len(probabilities) == len(baselines) == len(outcomes)
    ):
        return None, None, None, None
    try:
        paired_advantages = [
            (float(baseline) - int(outcome)) ** 2
            - (float(probability) - int(outcome)) ** 2
            for probability, baseline, outcome in zip(
                probabilities,
                baselines,
                outcomes,
            )
        ]
    except (TypeError, ValueError, OverflowError):
        return None, None, None, None
    if any(not math.isfinite(value) for value in paired_advantages):
        return None, None, None, None

    return _loss_statistics.paired_advantage_statistics(paired_advantages)


def _benjamini_hochberg_q_values(
    p_values: dict[str, float],
) -> dict[str, float]:
    """Preserve the existing whole-family BH policy through shared arithmetic."""
    return _loss_statistics.benjamini_hochberg_q_values(p_values)


def _shrunk_mean(values: Iterable[float], prior_mean: float, prior_weight: float = 4.0) -> float:
    sample = list(values)
    if not sample:
        return prior_mean
    return (sum(sample) + prior_weight * prior_mean) / (len(sample) + prior_weight)


def _hybrid_strength(
    rows: list[tuple[float, float, datetime, Optional[float], Optional[float]]],
    *,
    scored: bool,
    prior_mean: float,
    prior_weight: float = 4.0,
) -> tuple[float, float]:
    """Geschrumpfte Team-Stärke aus Toren, mit xG geblendet (0.6/0.4).

    Gibt (Stärke, xG-Abdeckung) zurück. xG und Tore werden separat gegen
    denselben Liga-Prior geschrumpft und erst danach gewichtet gemischt;
    bei zu geringer xG-Abdeckung bleibt es beim reinen Tormodell.
    """
    goals_index = 0 if scored else 1
    xg_index = 3 if scored else 4
    base = _shrunk_mean((row[goals_index] for row in rows), prior_mean, prior_weight)
    xg_values = [row[xg_index] for row in rows if row[xg_index] is not None]
    coverage = len(xg_values) / len(rows) if rows else 0.0
    if rows and coverage >= XG_MIN_COVERAGE and xg_values:
        xg_part = _shrunk_mean(xg_values, prior_mean, prior_weight)
        return XG_BLEND_WEIGHT * xg_part + (1.0 - XG_BLEND_WEIGHT) * base, coverage
    return base, coverage


def _league_goal_means(fixtures: Iterable[dict[str, Any]], before: datetime) -> Optional[tuple[float, float, int]]:
    scores = [
        _fixture_score(fixture)
        for fixture in fixtures
        if _is_completed_before(fixture, before)
        and not _venue_home_edge_unknown(fixture)
    ]
    scores = [score for score in scores if score is not None]
    if len(scores) < MIN_LEAGUE_MATCHES:
        return None
    return (
        _mean(score[0] for score in scores),
        _mean(score[1] for score in scores),
        len(scores),
    )


def _senior_national_fixture_model(
    fixture: dict[str, Any],
    history: list[dict[str, Any]],
    observations: list[dict[str, Any]],
    *,
    include_provenance: bool,
) -> Optional[dict[str, Any]]:
    """Overall A-team form model; neutral matches never create home advantage.

    Internationals are too sparse for the club model's five *home* and five
    *away* observations.  Both teams instead need five recent senior matches;
    the small pooled host effect is estimated only from non-neutral results.
    Walk-forward uses this exact function for every senior international.
    """
    kickoff = _fixture_datetime(fixture)
    teams = fixture.get("teams", {})
    home_id = teams.get("home", {}).get("id")
    away_id = teams.get("away", {}).get("id")
    if kickoff is None or not isinstance(home_id, int) or not isinstance(away_id, int):
        return None
    prior_scores = [
        score for row in history
        if _is_completed_before(row, kickoff)
        and (score := _fixture_score(row)) is not None
    ]
    if len(prior_scores) < MIN_LEAGUE_MATCHES:
        return None
    prior_goal_mean = _mean((home + away) / 2.0 for home, away in prior_scores)
    hosted_means = _league_goal_means(history, kickoff)
    host_factor = 1.0
    if not _venue_home_edge_unknown(fixture) and hosted_means is not None:
        host_mean, guest_mean, _ = hosted_means
        if host_mean > 0.0 and guest_mean > 0.0:
            # The quarter power avoids treating a small pooled location effect
            # as a full team-strength multiplier on top of overall form.
            host_factor = max(0.9, min(1.1, (host_mean / guest_mean) ** 0.25))

    home_season = _team_observations(observations, home_id, kickoff, venue=None, limit=12)
    away_season = _team_observations(observations, away_id, kickoff, venue=None, limit=12)
    home_form = home_season[:6]
    away_form = away_season[:6]
    if min(len(home_form), len(away_form)) < MIN_FORM_MATCHES:
        return None

    def pair_rates(home_rows, away_rows, prior_weight):
        home_attack, cov_ha = _hybrid_strength(
            home_rows, scored=True, prior_mean=prior_goal_mean, prior_weight=prior_weight,
        )
        away_defense, cov_ad = _hybrid_strength(
            away_rows, scored=False, prior_mean=prior_goal_mean, prior_weight=prior_weight,
        )
        away_attack, cov_aa = _hybrid_strength(
            away_rows, scored=True, prior_mean=prior_goal_mean, prior_weight=prior_weight,
        )
        home_defense, cov_hd = _hybrid_strength(
            home_rows, scored=False, prior_mean=prior_goal_mean, prior_weight=prior_weight,
        )
        rates = (
            max(0.05, min(6.0, (home_attack + away_defense) / 2.0 * host_factor)),
            max(0.05, min(6.0, (away_attack + home_defense) / 2.0 / host_factor)),
        )
        return rates, (cov_ha, cov_ad, cov_aa, cov_hd)

    season, season_coverage = pair_rates(home_season, away_season, 6.0)
    form, form_coverage = pair_rates(home_form, away_form, 4.0)
    active = tuple(0.75 * slow + 0.25 * recent for slow, recent in zip(season, form))
    latest_required = min(home_form[0][2], away_form[0][2])
    model = {
        "active_lambdas": active,
        "season_lambdas": season,
        "form_lambdas": form,
        "venue_samples": (
            len(_team_observations(observations, home_id, kickoff, venue="home", limit=12)),
            len(_team_observations(observations, away_id, kickoff, venue="away", limit=12)),
        ),
        "national_samples": (len(home_season), len(away_season)),
        "form_samples": (len(home_form), len(away_form)),
        "league_sample": len(prior_scores),
        "freshness_days": max(0.0, (kickoff - latest_required).total_seconds() / 86_400.0),
        "freshness_observed_at": latest_required.isoformat(),
        "xg_coverage": min(*season_coverage, *form_coverage),
    }
    if include_provenance:
        # The club goal-weight recipe is not the national model recipe.
        # Until a national recipe is specified, declare this provenance
        # unavailable rather than signing incorrect reference weights.
        model.update(history_refs=[], reference_weights={
            "schema": 1, "kind": "unavailable", "reason": "national-model-provenance-not-modeled",
        })
    return model


def _fixture_model(
    fixture: dict[str, Any],
    league_history: Iterable[dict[str, Any]],
    team_history: Optional[Iterable[dict[str, Any]]] = None,
    *,
    include_provenance: bool = False,
    native_provenance: Optional[dict[str, Any]] = None,
    native_resolver=None,
    goal_model: str = GOAL_MODEL_LEGACY,
) -> Optional[dict[str, Any]]:
    """Calculate the unchanged legacy basis; optionally expose its real inputs.

    ``native_provenance`` is the closed internal owning-source-adapter transport
    described by ``_football_native_bindings``, never untrusted provider flags.
    Invalid or unknown linkage affects provenance only, not a computable basis.
    ``goal_model`` selects the rate source: the legacy additive basis (default,
    byte-identical output) or the opt-in Dixon-Coles fit, which replaces all
    three legacy variants with one jointly fitted law and fails closed instead
    of falling back.
    """
    if goal_model not in GOAL_MODELS:
        raise ValueError("goal_model is invalid")
    if native_provenance is not None and native_resolver is not None:
        raise ValueError("direct native provenance and resolver are mutually exclusive")
    if native_resolver is not None and not callable(native_resolver):
        raise ValueError("native_resolver must be callable")
    kickoff = _fixture_datetime(fixture)
    teams = fixture.get("teams", {})
    home_id = teams.get("home", {}).get("id")
    away_id = teams.get("away", {}).get("id")
    if kickoff is None or not isinstance(home_id, int) or not isinstance(away_id, int):
        return None

    history = list(league_history)
    observations = list(team_history) if team_history is not None else history
    if (
        fixture.get("league", {}).get("id") == 5
        or fixture.get("challenge_senior_national_team") is True
    ):
        if goal_model not in (GOAL_MODEL_LEGACY, GOAL_MODEL_FORM_STRENGTH):
            return None  # Fail closed: the club-league fit has no senior-international basis.
        national = _senior_national_fixture_model(
            fixture, history, observations, include_provenance=include_provenance,
        )
        if national is not None and goal_model == GOAL_MODEL_FORM_STRENGTH:
            # Form strength was tested on league games only: national rates stay unchanged.
            national.update(goal_model=GOAL_MODEL_FORM_STRENGTH, form_strength=None)
        return national
    league_means = _league_goal_means(history, kickoff)
    if league_means is None:
        return None
    league_home, league_away, league_sample = league_means

    selected = (
        {name: [] for name in ("home_venue", "away_venue", "home_form", "away_form")}
        if include_provenance else {}
    )
    home_venue = _team_observations(
        observations, home_id, kickoff, venue="home", limit=12,
        _fixtures=selected.get("home_venue"),
    )
    away_venue = _team_observations(
        observations, away_id, kickoff, venue="away", limit=12,
        _fixtures=selected.get("away_venue"),
    )
    home_form = _team_observations(
        observations, home_id, kickoff, venue=None, limit=6,
        _fixtures=selected.get("home_form"),
    )
    away_form = _team_observations(
        observations, away_id, kickoff, venue=None, limit=6,
        _fixtures=selected.get("away_form"),
    )
    if min(len(home_venue), len(away_venue)) < MIN_VENUE_MATCHES:
        return None
    if min(len(home_form), len(away_form)) < MIN_FORM_MATCHES:
        return None

    home_scored, cov_hs = _hybrid_strength(home_venue, scored=True, prior_mean=league_home)
    home_conceded, cov_hc = _hybrid_strength(home_venue, scored=False, prior_mean=league_away)
    away_scored, cov_as = _hybrid_strength(away_venue, scored=True, prior_mean=league_away)
    away_conceded, cov_ac = _hybrid_strength(away_venue, scored=False, prior_mean=league_home)
    season_home = (home_scored + away_conceded) / 2.0
    season_away = (away_scored + home_conceded) / 2.0

    league_team_mean = (league_home + league_away) / 2.0
    form_home_attack, cov_fha = _hybrid_strength(
        home_form, scored=True, prior_mean=league_team_mean, prior_weight=3.0
    )
    form_away_defense, cov_fad = _hybrid_strength(
        away_form, scored=False, prior_mean=league_team_mean, prior_weight=3.0
    )
    form_away_attack, cov_faa = _hybrid_strength(
        away_form, scored=True, prior_mean=league_team_mean, prior_weight=3.0
    )
    form_home_defense, cov_fhd = _hybrid_strength(
        home_form, scored=False, prior_mean=league_team_mean, prior_weight=3.0
    )
    form_home = (form_home_attack + form_away_defense) / 2.0
    form_away = (form_away_attack + form_home_defense) / 2.0

    active_home = 0.75 * season_home + 0.25 * form_home
    active_away = 0.75 * season_away + 0.25 * form_away
    # Every one of these four series is required by the active model.  Reporting
    # only the newest team observation made a stale opponent look fresh.  The
    # conservative age is therefore measured from the oldest latest
    # observation among all required team/venue series.
    oldest_required_observation = min(
        home_venue[0][2],
        away_venue[0][2],
        home_form[0][2],
        away_form[0][2],
    )
    freshness_days = max(
        0.0,
        (kickoff - oldest_required_observation).total_seconds() / 86_400.0,
    )
    xg_coverage = min(
        cov_hs, cov_hc, cov_as, cov_ac, cov_fha, cov_fad, cov_faa, cov_fhd
    )
    # UEFA league strength (plan 2026-11-05, step 1): only the home-league
    # transfer path annotates its fixtures. A malformed or foreign annotation
    # fails closed instead of silently falling back to the unadjusted rates.
    league_strength = fixture.get("challenge_league_strength")
    if league_strength is not None:
        from football_league_strength import league_strength_factors
        factors = league_strength_factors(league_strength)
        if factors is None:
            return None
        home_factor, away_factor = factors
        season_home, form_home, active_home = (
            value * home_factor for value in (season_home, form_home, active_home)
        )
        season_away, form_away, active_away = (
            value * away_factor for value in (season_away, form_away, active_away)
        )
        if max(season_home, form_home, active_home, season_away, form_away, active_away) > 8.0:
            return None
    form_strength = None
    if goal_model == GOAL_MODEL_FORM_STRENGTH:
        from football_form_strength import (
            EXCLUDED_LEAGUE_IDS, form_strength_annotation, form_strength_factors, team_form,
        )
        league_id = fixture.get("league", {}).get("id")
        # Tested on domestic league games only: UEFA club competitions and the home-league
        # transfer path keep the legacy rates (no factor), as every game with too few matches.
        applicable = team_history is None and league_strength is None and league_id not in EXCLUDED_LEAGUE_IDS
        forms = ([team_form(history, team_id, league_id, kickoff,
                            fixture_datetime=_fixture_datetime, fixture_score=_fixture_score)
                  for team_id in (home_id, away_id)] if applicable else [None, None])
        if forms[0] is not None and forms[1] is not None:
            form_strength = form_strength_annotation(*forms)
            factors = form_strength_factors(form_strength)
            if factors is None:
                return None
            home_factor, away_factor = factors
            season_home, form_home, active_home = (
                value * home_factor for value in (season_home, form_home, active_home)
            )
            season_away, form_away, active_away = (
                value * away_factor for value in (season_away, form_away, active_away)
            )
            if max(season_home, form_home, active_home, season_away, form_away, active_away) > 8.0:
                return None
    goal_model_info = None
    dixon_coles_fit = None
    if goal_model in GOAL_MODEL_OPTIONS:
        from football_dixon_coles import DixonColesUnavailable, clamp_rho, fit_for_fixture, reweight_totals
        options = GOAL_MODEL_OPTIONS[goal_model]
        try:
            # An ORIGINAL must be replayable byte for byte: capture fits cold,
            # never from the process's warm-start history.
            fit = fit_for_fixture(fixture, history, half_life_days=options["half_life_days"],
                                  level_prior=options["level_prior"],
                                  venue_specific=options.get("venue_specific", False),
                                  cold_start=include_provenance)
            dc_home, dc_away = fit.rates(
                home_id, away_id, home_effect_known=not _venue_home_edge_unknown(fixture),
            )
        except DixonColesUnavailable:
            return None  # Fail closed: the opt-in path never falls back to the legacy basis.
        legacy_active = (active_home, active_away)
        # One jointly fitted law replaces all three legacy variants; the legacy
        # season/form disagreement does not exist for it (spread = 0). The
        # fitted rho is projected into the range valid for these two rates.
        active_home = season_home = form_home = dc_home
        active_away = season_away = form_away = dc_away
        effective_rho = clamp_rho(fit.rho, dc_home, dc_away)
        goal_model_info = {
            "goal_model": goal_model, "rho": effective_rho,
            "fitted_rho": fit.rho, "dixon_coles": fit.summary(),
            "legacy_lambdas": legacy_active,
        }
        dixon_coles_fit = fit
        if options.get("hybrid_totals"):
            # Coherent hybrid: Dixon-Coles split within each total, legacy total law.
            goal_model_info["goal_matrix_override"] = reweight_totals(
                score_matrix(*legacy_active), score_matrix(dc_home, dc_away, rho=effective_rho),
            )
    model = {
        "active_lambdas": (active_home, active_away),
        "season_lambdas": (season_home, season_away),
        "form_lambdas": (form_home, form_away),
        "venue_samples": (len(home_venue), len(away_venue)),
        "form_samples": (len(home_form), len(away_form)),
        "league_sample": league_sample,
        "freshness_days": freshness_days,
        "freshness_observed_at": oldest_required_observation.isoformat(),
        "xg_coverage": xg_coverage,
    }
    if goal_model_info is not None:
        model.update(goal_model_info)
    if league_strength is not None:
        model["league_strength"] = dict(league_strength)
    if goal_model == GOAL_MODEL_FORM_STRENGTH:
        model["goal_model"] = GOAL_MODEL_FORM_STRENGTH
        model["form_strength"] = dict(form_strength) if form_strength is not None else None
    if include_provenance and league_strength is not None:
        # The reference recipe describes unadjusted rates; it must not sign
        # league-strength-adjusted ones.
        model.update(history_refs=[], reference_weights={
            "schema": 1, "kind": "unavailable", "reason": "football-league-strength-not-modeled",
        })
    elif include_provenance:
        from context_models.contracts import ContextContractError, ContextIntegrityError
        try:
            model.update(_football_reference_provenance(
                fixture, history, selected,
                {"home_venue": home_venue, "away_venue": away_venue, "home_form": home_form, "away_form": away_form},
                league_means, native_provenance, native_resolver,
            ))
        except ContextIntegrityError:
            raise
        except ContextContractError:
            # Unknown/broken source linkage never discards a computable legacy
            # basis. Its roster provenance remains explicitly unavailable.
            model.update(history_refs=[], reference_weights={
                "schema": 1, "kind": "unavailable", "reason": "football-source-provenance-invalid",
            })
        if dixon_coles_fit is not None and model["reference_weights"].get("kind") != "unavailable":
            model["reference_weights"] = _dixon_coles_reference_weights(
                model["reference_weights"], model["history_refs"], history, dixon_coles_fit,
                options=options, effective_rho=effective_rho, legacy_lambdas=legacy_active,
                rates=(active_home, active_away),
                home_effect_known=not _venue_home_edge_unknown(fixture),
            )
        if form_strength is not None:
            # The selected sources were resolved above (the publication keeps them as inspected),
            # but the legacy reference recipe does not describe form-adjusted rates.
            model.update(history_refs=[], reference_weights={
                "schema": 1, "kind": "unavailable", "reason": "football-form-strength-not-modeled",
            })
    return model


def _dixon_coles_reference_weights(legacy_weights, history_refs, history, fit, *, options,
                                   effective_rho, legacy_lambdas, rates, home_effect_known):
    """Attach the fitted Dixon-Coles window to the exact legacy reference heads.

    The hybrid keeps the legacy total-goal law (its heads stay the actual
    inputs) and takes the result split from one league fit; the fit window and
    its decay weights are listed so the ORIGINAL names every consumed row.
    """
    from context_models.contracts import (
        ContextIntegrityError, canonical_timestamp, digest, validate_reference_weights,
    )
    from football_dixon_coles import MAX_HISTORY_DAYS, decay_weights, matches_from_fixtures
    cutoff = fit.cutoff
    horizon = cutoff - timedelta(days=MAX_HISTORY_DAYS)
    fitted = {row.fixture_id: row for row in matches_from_fixtures(history)
              if horizon <= row.played_at < cutoff}
    if len(fitted) != fit.matches:
        raise ContextIntegrityError("Dixon-Coles provenance differs from the fitted window")
    declared = {row["ref"] for row in history_refs}
    window: dict[str, float] = {}
    for row in history:
        data = row.get("fixture") if isinstance(row, dict) else None
        fixture_id = data.get("id") if isinstance(data, dict) else None
        match = fitted.get(fixture_id) if type(fixture_id) is int else None
        if match is None:
            continue
        ref = digest(football_base_history_record(row))
        if ref not in declared:
            raise ContextIntegrityError("Dixon-Coles window row is outside the declared history")
        days = max(0.0, (cutoff - match.played_at).total_seconds() / 86400.0)
        window[ref] = float(decay_weights(days, fit.half_life_days))
    if len(window) != fit.matches:
        raise ContextIntegrityError("Dixon-Coles window rows are not uniquely referenced")
    weights = {
        "schema": 1, "kind": "football-goals-hybrid-dc-v1", "heads": legacy_weights["heads"],
        "dixon_coles": {
            "version": fit.version, "half_life_days": float(fit.half_life_days),
            "cutoff": canonical_timestamp(cutoff), "max_history_days": MAX_HISTORY_DAYS,
            "options": {"level_prior": bool(options.get("level_prior", False)),
                        "venue_specific": bool(options.get("venue_specific", False)),
                        "hybrid_totals": bool(options.get("hybrid_totals", False))},
            "window": [{"ref": ref, "weight": weight} for ref, weight in sorted(window.items())],
            "fitted_rho": float(fit.rho), "effective_rho": float(effective_rho),
            "home_effect_known": bool(home_effect_known),
            "rates": [float(rates[0]), float(rates[1])],
            "legacy_lambdas": [float(legacy_lambdas[0]), float(legacy_lambdas[1])],
        },
    }
    return validate_reference_weights(weights, history_refs, family="football:goals:90min")


def football_base_history_record(fixture: dict[str, Any]) -> dict[str, Any]:
    """The exact allowlisted sport record hashed by opt-in base provenance.

    Team IDs here are LOCAL calculation IDs, not a native identity claim.
    Display names, prices, arbitrary provider fields and existing context flags
    are deliberately absent. Future target records may have unknown goals.
    """
    from context_models.contracts import ContextContractError, canonical_timestamp, require_text
    if type(fixture) is not dict or type(fixture.get("fixture")) is not dict:
        raise ContextContractError("football source record needs fixture metadata")
    data, teams, league = fixture["fixture"], fixture.get("teams") or {}, fixture.get("league") or {}
    if type(teams) is not dict or type(league) is not dict:
        raise ContextContractError("football source teams and league must be objects")
    raw_start = data.get("date")
    if type(raw_start) is not str:
        raise ContextContractError("football source record needs an actual aware date")
    source = fixture.get("challenge_source") or "unresolved"
    require_text(source, "football source marker", code=True)
    row = {"schema": 1, "source_marker": source, "fixture_id": data.get("id"),
           "scheduled_start": canonical_timestamp(raw_start), "league_id": league.get("id"),
           "season": league.get("season")}
    for side in ("home", "away"):
        team = teams.get(side) or {}
        if type(team) is not dict:
            raise ContextContractError("football source team must be an object")
        row[side + "_id"] = team.get("id")
    for name in ("fixture_id", "league_id", "season", "home_id", "away_id"):
        if row[name] is not None and type(row[name]) is not int:
            raise ContextContractError("football source IDs must be actual integers or unknown")
    try:
        score, xg = _fixture_score(fixture), _fixture_xg(fixture)
    except (ValueError, TypeError, OverflowError) as exc:
        # The league goal prior can be computable without ever inspecting a
        # nonselected row's xG. An invalid ancillary field must not hide it.
        raise ContextContractError("football source calculation metadata is not representable") from exc
    for side, index in (("home", 0), ("away", 1)):
        row["goals_" + side] = score[index] if score is not None else None
        row["xg_" + side] = xg[index] if xg is not None else None
    return row


def _football_native_bindings(
    native_provenance: Optional[dict[str, Any]],
    records: dict[str, dict[str, Any]],
    target_ref: str,
) -> dict[str, dict[str, Any]]:
    """Validate the CLOSED INTERNAL transport from the owning source adapter.

    This is not an endpoint for provider/user claims. The adapter must first
    resolve actual native API source responses and secured receipt identities.
    A public A1 hash checks that transport's bytes; it does not prove source
    truth or make an arbitrary hash/positive ID a verified roster. The complete
    event/team/schedule/result binding is checked again against the sport record.

    ``appearances`` establishes native identity links only: unknown minutes stay
    unknown, and a 120-minute aggregate is NOT regulation exposure. The owning
    feature builder must independently establish complete regulation coverage.
    """
    from context_models.contracts import (
        ContextContractError, canonical_timestamp, digest, require_digest,
        require_list, require_number, require_object, require_text,
    )
    if native_provenance is None:
        return {}

    def clock(value):
        if type(value) is not str or canonical_timestamp(value) != value:
            raise ContextContractError("native evidence needs canonical actual UTC timestamps")
        return value

    def positive(value):
        if type(value) is not int or value <= 0:
            raise ContextContractError("native football IDs must be actual positive integers")
        return value

    try:
        require_object(native_provenance, {"schema", "decision_at", "records"}, label="native football provenance")
        if type(native_provenance["schema"]) is not int or native_provenance["schema"] != 1:
            raise ContextContractError("unknown native football provenance schema")
        decision = clock(native_provenance["decision_at"])
        if decision >= records[target_ref]["scheduled_start"]:
            raise ContextContractError("native baseline provenance requires its prematch cutoff")
        if type(native_provenance["records"]) is not dict:
            raise ContextContractError("native football evidence must map complete record hashes")
        bindings, native_events = {}, {}
        fixed = {"fixture_id", "scheduled_start", "league_id", "season", "home_id", "away_id", "goals_home", "goals_away"}
        fields = {"schema", "source", "source_schema", "observed_at", "record_hash", "appearances"} | fixed
        for ref, envelope in native_provenance["records"].items():
            require_digest(ref, "baseline source record")
            if ref not in records:
                raise ContextContractError("native evidence is outside the actual baseline inputs")
            record = records[ref]
            require_object(envelope, {"digest", "kind", "payload"}, label="native football envelope")
            if envelope["kind"] != "football-base-native-evidence-v1":
                raise ContextContractError("unknown native football evidence kind")
            require_digest(envelope["digest"], "native football evidence digest")
            if digest({"kind": envelope["kind"], "payload": envelope["payload"]}) != envelope["digest"]:
                raise ContextContractError("native football evidence hash mismatch")
            payload = require_object(envelope["payload"], fields, label="native football evidence")
            if type(payload["schema"]) is not int or payload["schema"] != 1 or (
                payload["source"] != "api-football" or payload["source_schema"] != "fixtures-v3"
            ):
                raise ContextContractError("native football evidence source/schema mismatch")
            if payload["record_hash"] != ref or digest(record) != ref:
                raise ContextContractError("native evidence does not bind the complete baseline record")
            if record["source_marker"] not in {"unresolved", "api-football", "api-football-ft-tail"}:
                raise ContextContractError("CSV or unknown source records cannot be relabelled as API-native evidence")
            for name in ("fixture_id", "league_id", "season", "home_id", "away_id"):
                positive(payload[name])
            if payload["home_id"] == payload["away_id"]:
                raise ContextContractError("native fixture teams must be distinct")
            clock(payload["scheduled_start"])
            for name in ("goals_home", "goals_away"):
                if payload[name] is not None and (type(payload[name]) is not int or payload[name] < 0):
                    raise ContextContractError("native scores must be actual nonnegative integers or unknown")
            if any(payload[name] != record[name] for name in fixed):
                raise ContextContractError("native source fixture/team/schedule/result identity mismatch")
            observed = clock(payload["observed_at"])
            if observed > decision or (payload["goals_home"] is not None and observed < payload["scheduled_start"]):
                raise ContextContractError("native source evidence was not available at the declared cutoff")
            players, teams = set(), set()
            for appearance in require_list(payload["appearances"], "native appearance evidence"):
                require_object(appearance, {"fixture_id", "team_id", "player_id", "minutes", "started", "role"}, label="native appearance")
                for name in ("fixture_id", "team_id", "player_id"):
                    positive(appearance[name])
                if appearance["fixture_id"] != payload["fixture_id"] or appearance["team_id"] not in {payload["home_id"], payload["away_id"]}:
                    raise ContextContractError("native appearance is not bound to this fixture and team")
                if appearance["player_id"] in players:
                    raise ContextContractError("native appearance player identity is duplicated or on both sides")
                players.add(appearance["player_id"])
                teams.add(appearance["team_id"])
                if appearance["minutes"] is not None:
                    require_number(appearance["minutes"], "actual observed minutes", minimum=0)
                if appearance["started"] is not None and type(appearance["started"]) is not bool:
                    raise ContextContractError("observed starter status must be bool or unknown")
                if appearance["role"] is not None:
                    require_text(appearance["role"], "observed player role")
            event_key = f"api-football:football:{payload['fixture_id']}"
            if event_key in native_events and native_events[event_key] != ref:
                raise ContextContractError("multiple baseline revisions claim the same native event")
            native_events[event_key] = ref
            bindings[ref] = {"native_event_key": event_key,
                             "home_id": f"api-football:team:{payload['home_id']}",
                             "away_id": f"api-football:team:{payload['away_id']}",
                             "roster_join": "verified_native" if teams == {payload["home_id"], payload["away_id"]} else "unresolved"}
        return bindings
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise ContextContractError("invalid native football source provenance") from exc


def _football_reference_provenance(fixture, history, selected, series, league_means, native_provenance, native_resolver=None):
    """Expose the existing formula's actual selected inputs, without refitting."""
    from collections import Counter
    from context_models.contracts import ContextContractError, digest, validate_history_refs, validate_reference_weights
    kickoff = _fixture_datetime(fixture)
    prior_fixtures = [row for row in history if _is_completed_before(row, kickoff) and _fixture_score(row) is not None]
    records = {}
    selected_fixtures = {}

    def reference(row):
        record = football_base_history_record(row)
        try:
            ref = digest(record)
        except (ValueError, TypeError, OverflowError, RecursionError) as exc:
            raise ContextContractError("football source record is not canonical JSON") from exc
        records[ref] = record
        selected_fixtures[ref] = row
        return ref

    prior_refs = [reference(row) for row in prior_fixtures]
    series_refs = {name: [reference(row) for row in rows] for name, rows in selected.items()}
    historical_refs = set(records)
    target_ref = reference(fixture)
    if native_resolver is not None:
        native_provenance = native_resolver(tuple(selected_fixtures.values()))
    bindings = _football_native_bindings(native_provenance, records, target_ref)

    def weights(refs, denominator):
        return [{"ref": ref, "weight": count / denominator} for ref, count in sorted(Counter(refs).items())]

    prior_weights = weights(prior_refs, len(prior_refs))
    references = [{"ref": ref, "source": "api-football" if ref in bindings else (
                       "football-data" if record["source_marker"] == "football-data-results-only" else "unresolved"),
                   "source_event_id": str(record["fixture_id"]) if record["fixture_id"] is not None else "record:" + ref,
                   "native_event_key": bindings[ref]["native_event_key"] if ref in bindings else None,
                   "event_join": "verified_native" if ref in bindings else "unresolved",
                   "roster_join": bindings[ref]["roster_join"] if ref in bindings else "unresolved"}
                  for ref, record in sorted(records.items()) if ref in historical_refs]
    team_identity = {}
    for side in ("home", "away"):
        target_binding = bindings.get(target_ref)
        target_team = target_binding[side + "_id"] if target_binding is not None else None
        target_local = records[target_ref][side + "_id"]
        used_refs = set(series_refs[side + "_venue"] + series_refs[side + "_form"])
        verified = target_team is not None and all(
            ref in bindings and any(records[ref][position + "_id"] == target_local and bindings[ref][position + "_id"] == target_team
                                    for position in ("home", "away"))
            for ref in used_refs
        )
        team_identity[side] = (target_team, "verified_native" if verified else "unresolved")
    league_home, league_away, _ = league_means
    league_team = (league_home + league_away) / 2.0

    def component(series_name, *, scored, prior_value, prior_raw_weight):
        rows, refs = series[series_name], series_refs[series_name]
        xg_index = 3 if scored else 4
        xg_refs = [ref for ref, row in zip(refs, rows) if row[xg_index] is not None]
        use_xg = bool(rows and xg_refs and len(xg_refs) / len(rows) >= XG_MIN_COVERAGE)

        def term(actual_refs):
            denominator = len(actual_refs) + prior_raw_weight
            return {"samples": weights(actual_refs, denominator), "prior_weight": prior_raw_weight / denominator,
                    "prior_value": prior_value, "prior_refs": [dict(item) for item in prior_weights]}

        team_id, team_join = team_identity[series_name.split("_")[0]]
        return {"team_id": team_id, "team_join": team_join,
                "scope": "all_form" if series_name.endswith("form") else series_name,
                "prior_raw_weight": prior_raw_weight,
                "metric_weights": {"goals": 1.0 - XG_BLEND_WEIGHT if use_xg else 1.0, "xg": XG_BLEND_WEIGHT if use_xg else 0.0},
                "goals": term(refs), "xg": term(xg_refs) if use_xg else None}

    heads = {}
    for side in ("home", "away"):
        opponent = "away" if side == "home" else "home"
        venue_prior = league_home if side == "home" else league_away
        heads[side] = {
            "outer_weights": {"venue": .75, "form": .25},
            "pair_weights": {"venue": {"attack": .5, "defense": .5}, "form": {"attack": .5, "defense": .5}},
            "components": {
                "venue_attack": component(side + "_venue", scored=True, prior_value=venue_prior, prior_raw_weight=4),
                "venue_defense": component(opponent + "_venue", scored=False, prior_value=venue_prior, prior_raw_weight=4),
                "form_attack": component(side + "_form", scored=True, prior_value=league_team, prior_raw_weight=3),
                "form_defense": component(opponent + "_form", scored=False, prior_value=league_team, prior_raw_weight=3),
            },
        }
    refs = validate_history_refs(references)
    reference_weights = validate_reference_weights({"schema": 1, "kind": "football-goals-v1", "heads": heads}, refs, family="football:goals:90min")
    return {"history_refs": refs, "reference_weights": reference_weights}


def _fixture_count_pair(
    fixture: dict[str, Any],
    family: str,
) -> Optional[tuple[int, int]]:
    if not isinstance(fixture, dict):
        return None
    stats = fixture.get("challenge_stats") or {}
    if not isinstance(stats, dict):
        return None
    if family == "corners":
        home_value = stats.get("corners_home")
        away_value = stats.get("corners_away")
    elif family == "yellow":
        home_value = stats.get("yellow_cards_home")
        away_value = stats.get("yellow_cards_away")
    else:
        raise ValueError("Unknown count family")
    if (
        isinstance(home_value, bool)
        or isinstance(away_value, bool)
        or not isinstance(home_value, int)
        or not isinstance(away_value, int)
        or home_value < 0
        or away_value < 0
    ):
        return None
    return home_value, away_value


def _normalized_referee(value: Any) -> str:
    text = str(value or "").split(",", 1)[0]
    text = unicodedata.normalize("NFKD", text)
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()
    return re.sub(r"\s+", " ", text)


def _team_count_observations(
    fixtures: Iterable[dict[str, Any]],
    team_id: int,
    before: datetime,
    *,
    family: str,
    venue: Optional[str],
    limit: int,
) -> list[tuple[float, float, datetime]]:
    rows: list[tuple[float, float, datetime]] = []
    ordered = sorted(
        fixtures,
        key=lambda item: _fixture_datetime(item) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    for fixture in ordered:
        if not _is_completed_before(fixture, before):
            continue
        counts = _fixture_count_pair(fixture, family)
        if counts is None:
            continue
        teams = fixture.get("teams", {})
        home_id = teams.get("home", {}).get("id")
        away_id = teams.get("away", {}).get("id")
        if team_id not in {home_id, away_id}:
            continue
        actual_venue = "home" if home_id == team_id else "away"
        if venue is not None and _venue_home_edge_unknown(fixture):
            continue
        if venue is not None and actual_venue != venue:
            continue
        own, opponent = counts if actual_venue == "home" else (counts[1], counts[0])
        rows.append((float(own), float(opponent), _fixture_datetime(fixture)))
        if len(rows) >= limit:
            break
    return rows


def _league_count_means(
    fixtures: Iterable[dict[str, Any]],
    before: datetime,
    family: str,
) -> Optional[tuple[float, float, int]]:
    pairs = [
        _fixture_count_pair(fixture, family)
        for fixture in fixtures
        if _is_completed_before(fixture, before)
        and not _venue_home_edge_unknown(fixture)
    ]
    pairs = [pair for pair in pairs if pair is not None]
    if len(pairs) < MIN_LEAGUE_MATCHES:
        return None
    return _mean(pair[0] for pair in pairs), _mean(pair[1] for pair in pairs), len(pairs)


def _dispersion_alpha(values: Iterable[float]) -> float:
    sample = list(values)
    if len(sample) < 2:
        return 0.10
    mean = _mean(sample)
    if mean <= 0:
        return 0.10
    variance = sum((value - mean) ** 2 for value in sample) / (len(sample) - 1)
    alpha = (variance - mean) / (mean * mean)
    return max(0.03, min(1.5, alpha))


def _negative_binomial_pmf(k: int, mean: float, alpha: float) -> float:
    if k < 0 or mean < 0 or alpha <= 0:
        return 0.0
    if mean == 0:
        return 1.0 if k == 0 else 0.0
    size = 1.0 / alpha
    success = size / (size + mean)
    return math.exp(
        math.lgamma(k + size)
        - math.lgamma(k + 1)
        - math.lgamma(size)
        + size * math.log(success)
        + k * math.log1p(-success)
    )


def _count_matrix(
    home_mean: float,
    away_mean: float,
    home_alpha: float,
    away_alpha: float,
    max_count: int,
) -> dict[tuple[int, int], float]:
    if isinstance(max_count, bool) or not isinstance(max_count, int) or max_count < 1:
        raise ValueError("max_count must be a positive integer")
    parameters = (home_mean, away_mean, home_alpha, away_alpha)
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        for value in parameters
    ) or home_mean < 0 or away_mean < 0 or home_alpha <= 0 or away_alpha <= 0:
        raise ValueError("count distribution parameters are invalid")

    def marginal(mean: float, alpha: float) -> list[float]:
        values = [
            _negative_binomial_pmf(count, mean, alpha)
            for count in range(max_count)
        ]
        values.append(max(0.0, 1.0 - sum(values)))
        mass = sum(values)
        if mass <= 0:
            raise ValueError("Count distribution has no probability mass")
        return [value / mass for value in values]

    home_probabilities = marginal(home_mean, home_alpha)
    away_probabilities = marginal(away_mean, away_alpha)
    matrix = {
        (home, away): home_probabilities[home] * away_probabilities[away]
        for home in range(max_count + 1)
        for away in range(max_count + 1)
    }
    mass = sum(matrix.values())
    if mass <= 0:
        raise ValueError("Count matrix has no probability mass")
    return {counts: probability / mass for counts, probability in matrix.items()}


def _fixture_count_model(
    fixture: dict[str, Any],
    league_history: Iterable[dict[str, Any]],
    family: str,
    team_history: Optional[Iterable[dict[str, Any]]] = None,
) -> Optional[dict[str, Any]]:
    kickoff = _fixture_datetime(fixture)
    teams = fixture.get("teams", {})
    home_id = teams.get("home", {}).get("id")
    away_id = teams.get("away", {}).get("id")
    if kickoff is None or not isinstance(home_id, int) or not isinstance(away_id, int):
        return None
    history = list(league_history)
    observations = list(team_history) if team_history is not None else history
    league_means = _league_count_means(history, kickoff, family)
    if league_means is None:
        return None
    league_home, league_away, league_sample = league_means
    home_venue = _team_count_observations(
        observations, home_id, kickoff, family=family, venue="home", limit=12
    )
    away_venue = _team_count_observations(
        observations, away_id, kickoff, family=family, venue="away", limit=12
    )
    home_form = _team_count_observations(
        observations, home_id, kickoff, family=family, venue=None, limit=6
    )
    away_form = _team_count_observations(
        observations, away_id, kickoff, family=family, venue=None, limit=6
    )
    if min(len(home_venue), len(away_venue)) < MIN_VENUE_MATCHES:
        return None
    if min(len(home_form), len(away_form)) < MIN_FORM_MATCHES:
        return None

    season_home = (
        _shrunk_mean((row[0] for row in home_venue), league_home)
        + _shrunk_mean((row[1] for row in away_venue), league_home)
    ) / 2.0
    season_away = (
        _shrunk_mean((row[0] for row in away_venue), league_away)
        + _shrunk_mean((row[1] for row in home_venue), league_away)
    ) / 2.0
    league_team_mean = (league_home + league_away) / 2.0
    form_home = (
        _shrunk_mean((row[0] for row in home_form), league_team_mean, 3.0)
        + _shrunk_mean((row[1] for row in away_form), league_team_mean, 3.0)
    ) / 2.0
    form_away = (
        _shrunk_mean((row[0] for row in away_form), league_team_mean, 3.0)
        + _shrunk_mean((row[1] for row in home_form), league_team_mean, 3.0)
    ) / 2.0
    active_home = 0.75 * season_home + 0.25 * form_home
    active_away = 0.75 * season_away + 0.25 * form_away

    referee_sample = 0
    referee_mean = None
    if family == "yellow":
        referee = _normalized_referee(fixture.get("fixture", {}).get("referee"))
        if not referee:
            return None
        referee_totals = []
        for historical_fixture in history:
            if not _is_completed_before(historical_fixture, kickoff):
                continue
            if _normalized_referee(historical_fixture.get("fixture", {}).get("referee")) != referee:
                continue
            counts = _fixture_count_pair(historical_fixture, "yellow")
            if counts is not None:
                referee_totals.append(float(sum(counts)))
        if len(referee_totals) < 5:
            return None
        referee_sample = len(referee_totals)
        referee_mean = _shrunk_mean(referee_totals, league_home + league_away, 5.0)

        def apply_referee(home_value: float, away_value: float) -> tuple[float, float]:
            team_total = home_value + away_value
            if team_total <= 0:
                return referee_mean / 2.0, referee_mean / 2.0
            adjusted_total = 0.75 * team_total + 0.25 * referee_mean
            home_share = home_value / team_total
            return adjusted_total * home_share, adjusted_total * (1.0 - home_share)

        season_home, season_away = apply_referee(season_home, season_away)
        form_home, form_away = apply_referee(form_home, form_away)
        active_home, active_away = apply_referee(active_home, active_away)

    home_alpha = _dispersion_alpha(
        [row[0] for row in home_venue] + [row[1] for row in away_venue]
    )
    away_alpha = _dispersion_alpha(
        [row[0] for row in away_venue] + [row[1] for row in home_venue]
    )
    max_count = 25 if family == "corners" else 12
    # Count markets must date the actual count observations, not unrelated
    # goal-only games. All four team/venue series feed the active count law.
    oldest_required_observation = min(
        home_venue[0][2], away_venue[0][2], home_form[0][2], away_form[0][2],
    )
    return {
        "active_counts": (active_home, active_away),
        "season_counts": (season_home, season_away),
        "form_counts": (form_home, form_away),
        "active_matrix": _count_matrix(active_home, active_away, home_alpha, away_alpha, max_count),
        "season_matrix": _count_matrix(season_home, season_away, home_alpha, away_alpha, max_count),
        "form_matrix": _count_matrix(form_home, form_away, home_alpha, away_alpha, max_count),
        "venue_samples": (len(home_venue), len(away_venue)),
        "form_samples": (len(home_form), len(away_form)),
        "league_sample": league_sample,
        "dispersion": (home_alpha, away_alpha),
        "referee_sample": referee_sample,
        "referee_mean": referee_mean,
        "freshness_days": max(0.0, (kickoff - oldest_required_observation).total_seconds() / 86_400.0),
        "freshness_observed_at": oldest_required_observation.isoformat(),
    }


def fixture_market_probabilities(
    fixture: dict[str, Any],
    league_history: Iterable[dict[str, Any]],
    calibration: Optional[dict[str, MarketCalibration]] = None,
    *,
    team_history: Optional[Iterable[dict[str, Any]]] = None,
    original_capture=None,
    _validation_only: bool = False,
    native_provenance=None,
    native_resolver=None,
    _joint_law_version=None,
    goal_model: str = GOAL_MODEL_LEGACY,
) -> Optional[dict[str, Any]]:
    # Internal walk-forward mode consumes only active predictions. The same
    # projection path returns explicitly labeled singleton values, never fake
    # calibrated season/form values. Owning ORIGINALs always require all three.
    if _validation_only and original_capture is not None:
        raise ValueError("validation-only predictions cannot capture a full ORIGINAL")
    if original_capture is not None and not callable(original_capture):
        raise ValueError("original_capture must be callable or None")
    if goal_model not in GOAL_MODELS:
        raise ValueError("goal_model is invalid")
    history = list(league_history)
    observations = list(team_history) if team_history is not None else None
    if original_capture is not None:
        from football_original import calibration_recipe, capture_football_original, football_original_inputs
        original_inputs = football_original_inputs(fixture, history, observations,
                                                  logical_history_cutoff=_fixture_datetime(fixture))
    if native_provenance is not None and native_resolver is not None:
        raise ValueError("direct native provenance and resolver are mutually exclusive")
    model = (_fixture_model(fixture, history, observations, goal_model=goal_model) if original_capture is None
             else _fixture_model(fixture, history, observations, include_provenance=True,
                 native_provenance=native_provenance, native_resolver=native_resolver,
                 goal_model=goal_model))
    if model is None:
        return None
    if original_capture is not None:
        original_provenance = {key: model.pop(key) for key in ("history_refs", "reference_weights")}
    from football_joint_calibration import (
        ACTIVE_LAW_VERSION, recipe_for_law, prediction_version_for_law, calibrate_joint_distribution,
    )
    law_version = ACTIVE_LAW_VERSION if _joint_law_version is None else _joint_law_version
    recipe = recipe_for_law(law_version)
    model["probabilities"] = {}
    model["raw_probabilities"] = {}
    model["projection_success"] = True
    model["market_projection_success"] = {}
    model["probability_variants"] = ("active",) if _validation_only else ("active", "season", "form")
    model["distribution_capture"] = {"law_version": law_version, "recipe": recipe, "families": {}}

    def project_family(family, specs, family_model, means_suffix):
        records = {}
        raw_values, effective_values = [], []
        family_success = True
        for variant in model["probability_variants"]:
            mean_key = variant + means_suffix
            raw_means = family_model[mean_key]
            if family == "goals":
                override = model.get("goal_matrix_override")
                raw_matrix = (dict(override) if override is not None
                              else score_matrix(*raw_means, rho=float(model.get("rho", 0.0))))
            else:
                raw_matrix = family_model[variant + "_matrix"]
            effective, diagnostics = calibrate_joint_distribution(
                raw_matrix, specs, calibration, law_version=law_version,
            )
            family_model["raw_" + mean_key] = raw_means
            family_model[mean_key] = tuple(
                sum(cell[side] * mass for cell, mass in effective.items()) for side in (0, 1))
            if family != "goals":
                family_model[variant + "_matrix"] = effective
            raw_values.append(_market_probabilities(raw_matrix, specs))
            # Identity/failure paths return the exact raw law. Reuse its
            # marginals, avoiding a second full settlement scan in warmup.
            effective_values.append(_market_probabilities(effective, specs)
                if diagnostics["status"] == "projected" else raw_values[-1])
            records[variant] = {
                "raw_means": list(raw_means),
                "raw_cells": [[h, a, p] for (h, a), p in sorted(raw_matrix.items())],
                "effective_cells": [[h, a, p] for (h, a), p in sorted(effective.items())],
                "diagnostics": diagnostics,
            }
            model["projection_success"] = model["projection_success"] and diagnostics["success"]
            family_success = family_success and diagnostics["success"]
        model["distribution_capture"]["families"][family] = records
        for spec in specs:
            model["market_projection_success"][spec.key] = family_success
            model["raw_probabilities"][spec.key] = tuple(p[spec.key] for p in raw_values)
            model["probabilities"][spec.key] = tuple(p[spec.key] for p in effective_values)

    project_family("goals", GOAL_PROJECTION_MARKET_SPECS, model, "_lambdas")
    model["count_models"] = {}
    for family, specs in (
        ("corners", CORNER_MARKET_SPECS),
        ("yellow", YELLOW_MARKET_SPECS),
    ):
        count_model = _fixture_count_model(
            fixture,
            history,
            family,
            team_history=observations,
        )
        if count_model is None:
            continue
        model["count_models"][family] = count_model
        project_family(family, specs, count_model, "_counts")
    if original_capture is not None:
        original_raw_probabilities = dict(model["raw_probabilities"])
        original_calibration_recipes = {
            key: {"kind": "identity"}
            for key in model["probabilities"]
        }
    if calibration:
        for market_key, values in model["probabilities"].items():
            curve = calibration.get(market_key)
            if original_capture is not None:
                original_calibration_recipes[market_key] = calibration_recipe(curve)
        model["calibrated_markets"] = len(
            [key for key in model["probabilities"] if key in calibration]
        )
    if original_capture is not None:
        # Existing immutable ORIGINAL/context contracts retain their exact
        # 90-market catalog. Runtime-only extra marginals do not manufacture
        # owning context evidence or retroactively expand old snapshots.
        if goal_model == GOAL_MODEL_LEGACY:
            capture_version = prediction_version_for_law(law_version)
        elif law_version != ACTIVE_LAW_VERSION:
            raise ValueError("a non-legacy goal basis is bound to the active joint law")
        else:
            capture_version = prediction_version_for_goal_model(goal_model)
        legacy_keys = {spec.key for spec in LEGACY_MARKET_SPECS}
        original_model = {**model, "probabilities": {
            key: value for key, value in model["probabilities"].items() if key in legacy_keys}}
        original_capture(capture_football_original(
            inputs=original_inputs, model=original_model,
            raw_probabilities={key: value for key, value in original_raw_probabilities.items() if key in legacy_keys},
            calibration_recipes={key: value for key, value in original_calibration_recipes.items() if key in legacy_keys},
            provenance=original_provenance, market_specs=LEGACY_MARKET_SPECS,
            prediction_version=capture_version,
            model_contract_signature=model_contract_signature_for_goal_model(goal_model),
        ))
    return model


def _market_projection_succeeded(model: dict[str, Any], market_key: str) -> bool:
    """Qualification follows the law actually used by this market family."""
    per_market = model.get("market_projection_success")
    if isinstance(per_market, dict):
        return per_market.get(market_key) is True
    # Historical/testing model packets have only the global diagnostic.
    return model.get("projection_success") is True


def _calibration_diagnostics(
    predictions: list[float],
    outcomes: list[int],
) -> tuple[float, int, int, Optional[float], int, Optional[float]]:
    """ECE und Bin-Diagnostik auf besetzungsgleichen (Quantil-)Bins.

    Fixe 0.2-Raster passen nicht zum Vorhersagebereich des Modells: Liegen
    alle Wahrscheinlichkeiten z. B. zwischen 0.2 und 0.6, bleiben drei von
    fünf Rasterzellen leer und die Kalibrierung wirkt schlecht belegt, obwohl
    genug Daten vorliegen. Quantil-Bins (jeweils ~n/5 Beobachtungen) sind der
    übliche Schätzer und machen die Belegung konstruktionsbedingt gleich;
    identische Vorhersagewerte landen garantiert im selben Bin.
    """
    if not predictions or len(predictions) != len(outcomes):
        return 1.0, 0, 0, None, 0, None
    total = len(predictions)
    ordered_values = sorted(float(value) for value in predictions)
    edge_candidates = (
        ordered_values[min(total - 1, int(fraction * total))]
        for fraction in (0.2, 0.4, 0.6, 0.8)
    )
    edges = sorted(set(edge_candidates))

    bins: dict[int, list[int]] = {}
    for index, probability in enumerate(predictions):
        bin_index = bisect_right(edges, float(probability))
        bins.setdefault(bin_index, []).append(index)

    error = 0.0
    supported_sizes: list[int] = []
    supported_deviations: list[float] = []
    supported_means: list[float] = []
    for indices in bins.values():
        mean_probability = _mean(predictions[index] for index in indices)
        observed_rate = _mean(outcomes[index] for index in indices)
        deviation = abs(mean_probability - observed_rate)
        error += len(indices) / total * deviation
        if len(indices) >= MIN_CALIBRATION_BIN_SIZE:
            supported_sizes.append(len(indices))
            supported_deviations.append(deviation)
            supported_means.append(mean_probability)
    if not supported_deviations:
        return error, 0, 0, None, 0, None
    worst = max(range(len(supported_deviations)), key=lambda index: supported_deviations[index])
    return (
        error,
        len(supported_sizes),
        min(supported_sizes),
        supported_deviations[worst],
        supported_sizes[worst],
        supported_means[worst],
    )


def adaptive_bin_threshold(
    mean_probability: Optional[float],
    bin_size: int,
) -> float:
    """Stichprobenadaptive Bin-Schwelle: max(0.12, z * Binomial-SE).

    Eine starre Schwelle bestraft kleine Bins für reines Zufallsrauschen:
    bei n=56 liegt die 1σ-Streuung einer perfekt kalibrierten Vorhersage
    schon bei ±0.064. Die Schwelle steigt deshalb mit 1/sqrt(n), bleibt
    aber für große Stichproben beim inhaltlichen Standard 0.12.
    """
    if (
        mean_probability is None
        or not isinstance(mean_probability, (int, float))
        or not math.isfinite(float(mean_probability))
        or not isinstance(bin_size, int)
        or isinstance(bin_size, bool)
        or bin_size < 1
    ):
        return 1.0  # ohne Bin-Kontext kein Freispruch möglich
    probability = min(0.99, max(0.01, float(mean_probability)))
    standard_error = math.sqrt(probability * (1.0 - probability) / bin_size)
    return max(MAX_CALIBRATION_BIN_ERROR, CALIBRATION_Z_SCORE * standard_error)


@dataclass(frozen=True)
class MarketCalibration:
    """Monotone Kalibrierungskurve: rohe Modell-Wahrscheinlichkeit -> kalibriert.

    Stückweise linear zwischen den Stützstellen, außerhalb flach fortgesetzt.
    Die Kurve wird ausschließlich aus Walk-forward-Prädiktionen gefittet, also
    nur aus Information, die zum jeweiligen Vorhersagezeitpunkt vorlag.
    """

    points: tuple[tuple[float, float], ...]
    samples: int

    def __call__(self, probability: float) -> float:
        if not self.points:
            return probability
        value = min(1.0, max(0.0, float(probability)))
        xs = [point[0] for point in self.points]
        if value <= xs[0]:
            return self.points[0][1]
        if value >= xs[-1]:
            return self.points[-1][1]
        index = bisect_right(xs, value)
        x0, y0 = self.points[index - 1]
        x1, y1 = self.points[index]
        if x1 <= x0:
            return y1
        weight = (value - x0) / (x1 - x0)
        return y0 + weight * (y1 - y0)


@dataclass(frozen=True)
class ConservativeMarketCalibration:
    """The unchanged UEFA minimum law, with an explicit owning recipe type."""

    source_curves: tuple[Any, ...]

    def __call__(self, probability: float) -> float:
        return min(
            [float(probability)]
            + [float(curve(probability)) for curve in self.source_curves]
        )


def _pava(blocks: list[list[float]]) -> list[list[float]]:
    """Pool-Adjacent-Violators für monotone Niveaus (gewichtet).

    blocks: [sum_wx, sum_wy, sum_w] pro Bin; verschmilzt Verletzer zu Blöcken
    und liefert die Endblöcke mit ihren gewichteten Mittelpunkten.
    """
    merged = [block[:] for block in blocks]
    index = 0
    while index < len(merged) - 1:
        level_here = merged[index][1] / merged[index][2]
        level_next = merged[index + 1][1] / merged[index + 1][2]
        if level_here > level_next + 1e-12:
            merged[index][0] += merged[index + 1][0]
            merged[index][1] += merged[index + 1][1]
            merged[index][2] += merged[index + 1][2]
            del merged[index + 1]
            if index > 0:
                index -= 1
        else:
            index += 1
    return merged


def _fit_calibration_map(
    probabilities: list[float],
    outcomes: list[int],
) -> Optional[MarketCalibration]:
    """Binierte, isotonische Kalibrierungskarte mit Schrumpfung zur Identität.

    Gleich besetzte Bins über den rohen Wahrscheinlichkeiten; pro Bin wird die
    Trefferrate mit ``CALIBRATION_SHRINKAGE`` Pseudo-Beobachtungen Richtung der
    Vorhersage gezogen (kleine Bins => fast Identität), danach erzwingt PAVA
    Monotonie. Unter ``CALIBRATION_MIN_SAMPLES`` bleibt alles unkalibriert.
    """
    total = len(probabilities)
    if total < CALIBRATION_MIN_SAMPLES or total != len(outcomes):
        return None
    order = sorted(range(total), key=lambda index: probabilities[index])
    bin_count = min(CALIBRATION_BIN_COUNT, max(2, total // 40))
    blocks: list[list[float]] = []
    start = 0
    base, extra = divmod(total, bin_count)
    for bucket_index in range(bin_count):
        size = base + (1 if bucket_index < extra else 0)
        bucket = order[start : start + size]
        start += size
        if not bucket:
            continue
        mean_probability = _mean(probabilities[index] for index in bucket)
        observed_rate = _mean(outcomes[index] for index in bucket)
        count = len(bucket)
        shrunk_rate = (
            observed_rate * count + CALIBRATION_SHRINKAGE * mean_probability
        ) / (count + CALIBRATION_SHRINKAGE)
        blocks.append([mean_probability * count, shrunk_rate * count, float(count)])
    merged = _pava(blocks)
    points = tuple(
        (
            min(0.999, max(0.001, block[0] / block[2])),
            min(0.999, max(0.001, block[1] / block[2])),
        )
        for block in merged
    )
    # Stützstellen müssen streng aufsteigend sein (bisect-Interpolation).
    deduped: list[tuple[float, float]] = []
    for point in points:
        if deduped and point[0] <= deduped[-1][0] + 1e-9:
            deduped[-1] = point
        else:
            deduped.append(point)
    if len(deduped) < 2:
        return None
    return MarketCalibration(points=tuple(deduped), samples=total)


def _credible_validation(metric: Optional[ValidationMetrics]) -> bool:
    """Re-check the full validation contract instead of trusting one flag."""
    if metric is None or metric.passed is not True:
        return False
    count_values = (
        metric.observations,
        metric.calibration_bins,
        metric.min_bin_size,
    )
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in count_values
    ):
        return False
    numeric_values = (
        metric.brier_score,
        metric.baseline_brier_score,
        metric.relative_improvement,
        metric.expected_calibration_error,
        metric.max_calibration_error,
    )
    try:
        invalid_numeric = any(
            value is None
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in numeric_values
        )
    except (TypeError, ValueError):
        return False
    if invalid_numeric:
        return False
    if (
        not isinstance(metric.max_error_bin_size, int)
        or isinstance(metric.max_error_bin_size, bool)
        or metric.max_error_bin_size < 0
    ):
        return False
    bin_threshold = adaptive_bin_threshold(
        metric.max_error_bin_mean_probability,
        metric.max_error_bin_size,
    )
    return bool(
        metric.observations >= MIN_VALIDATION_MATCHES
        and 0.0 <= metric.brier_score <= 1.0
        and 0.0 < metric.baseline_brier_score <= 1.0
        and MIN_RELATIVE_BRIER_IMPROVEMENT <= metric.relative_improvement <= 1.0
        and 0.0 <= metric.expected_calibration_error <= MAX_EXPECTED_CALIBRATION_ERROR
        and MIN_CALIBRATION_BINS <= metric.calibration_bins <= 5
        and metric.min_bin_size >= MIN_CALIBRATION_BIN_SIZE
        and metric.min_bin_size <= metric.observations
        and metric.calibration_bins * metric.min_bin_size <= metric.observations
        and 0.0 <= metric.max_calibration_error <= bin_threshold
    )


def _credible_statistical_release_validation(
    metric: Optional[ValidationMetrics],
) -> bool:
    """Fail-closed paired-loss/HAC/FDR proof for Echtgeld release."""

    if not _credible_validation(metric) or metric is None:
        return False
    if metric.statistical_release_passed is not True:
        return False
    evidence_values = (
        metric.paired_loss_mean,
        metric.paired_loss_hac_standard_error,
        metric.paired_loss_lower_confidence_bound,
        metric.paired_loss_p_value,
        metric.fdr_q_value,
    )
    if any(value is None for value in evidence_values):
        return False
    try:
        mean_advantage = float(metric.paired_loss_mean)
        standard_error = float(metric.paired_loss_hac_standard_error)
        lower_bound = float(metric.paired_loss_lower_confidence_bound)
        p_value = float(metric.paired_loss_p_value)
        q_value = float(metric.fdr_q_value)
    except (TypeError, ValueError):
        return False
    if not all(
        math.isfinite(value)
        for value in (
            mean_advantage,
            standard_error,
            lower_bound,
            p_value,
            q_value,
        )
    ):
        return False
    # The family is either this league's market catalog or, with the cross-league
    # correction (cross_league_fdr.py), a whole multiple of it: leagues x markets.
    return bool(
        metric.tested_hypotheses >= len(MARKET_SPECS)
        and metric.tested_hypotheses % len(MARKET_SPECS) == 0
        and -1.0 <= mean_advantage <= 1.0
        and 0.0 <= standard_error <= 1.0
        and lower_bound > 0.0
        and lower_bound <= mean_advantage + 1e-9
        and 0.0 <= p_value <= 1.0
        and p_value <= q_value + 1e-9
        and 0.0 <= q_value <= VALIDATION_FDR_ALPHA
    )


def _walk_forward_market_records(
    fixtures: Iterable[dict[str, Any]],
    *,
    goal_model: str = GOAL_MODEL_LEGACY,
) -> dict[str, dict[str, list[Any]]]:
    """Collect one expanding-window, leakage-free record set for all markets."""
    ordered = sorted(
        (fixture for fixture in fixtures if _fixture_datetime(fixture) and _fixture_score(fixture)),
        key=lambda item: _fixture_datetime(item),
    )
    records: dict[str, dict[str, list[Any]]] = {
        spec.key: {"probabilities": [], "outcomes": [], "baselines": [], "raw": [], "projection_success": []}
        for spec in MARKET_SPECS
    }
    prior: list[dict[str, Any]] = []
    event_successes = {spec.key: 0 for spec in MARKET_SPECS}
    event_totals = {spec.key: 0 for spec in MARKET_SPECS}
    # Kalibrierungszustand pro Markt: Die Karte für Tag t wurde nur aus
    # Beobachtungen vor Tag t gefittet und wird periodisch nachgezogen.
    calibration_state: dict[str, dict[str, Any]] = {
        spec.key: {"map": None, "count": 0} for spec in MARKET_SPECS
    }

    grouped: dict[datetime, list[dict[str, Any]]] = {}
    for fixture in ordered:
        played_at = _fixture_datetime(fixture)
        if played_at is not None:
            day = played_at.replace(hour=0, minute=0, second=0, microsecond=0)
            grouped.setdefault(day, []).append(fixture)

    for day in sorted(grouped):
        day_fixtures = grouped[day]
        day_calibration = {key: state["map"] for key, state in calibration_state.items()
                           if state["map"] is not None}
        for fixture in day_fixtures:
            if (_venue_home_edge_unknown(fixture)
                    and fixture.get("challenge_senior_national_team") is not True):
                continue
            prediction = fixture_market_probabilities(fixture, prior, day_calibration, _validation_only=True,
                                                      goal_model=goal_model)
            if prediction is None:
                continue
            for spec in MARKET_SPECS:
                probability_values = prediction["probabilities"].get(spec.key)
                outcome_value = _fixture_market_outcome(spec, fixture)
                if probability_values is None or outcome_value is None:
                    continue
                raw_probability = prediction["raw_probabilities"][spec.key][0]
                probability = probability_values[0]
                outcome = int(outcome_value)
                baseline = (event_successes[spec.key] + 1.0) / (event_totals[spec.key] + 2.0)
                records[spec.key]["probabilities"].append(probability)
                records[spec.key]["outcomes"].append(outcome)
                records[spec.key]["baselines"].append(baseline)
                records[spec.key]["raw"].append(raw_probability)
                records[spec.key]["projection_success"].append(
                    _market_projection_succeeded(prediction, spec.key)
                )

        for fixture in day_fixtures:
            if (_venue_home_edge_unknown(fixture)
                    and fixture.get("challenge_senior_national_team") is not True):
                continue
            for spec in MARKET_SPECS:
                outcome_value = _fixture_market_outcome(spec, fixture)
                if outcome_value is None:
                    continue
                outcome = int(outcome_value)
                event_successes[spec.key] += outcome
                event_totals[spec.key] += 1
        prior.extend(day_fixtures)

        # Refit erst nach Tagesende: Die Karte ab morgen kennt heute.
        for spec in MARKET_SPECS:
            record = records[spec.key]
            state = calibration_state[spec.key]
            if len(record["raw"]) - state["count"] >= CALIBRATION_REFIT_NEW_SAMPLES:
                new_map = _fit_calibration_map(record["raw"], record["outcomes"])
                if new_map is not None:
                    state["map"] = new_map
                    state["count"] = len(record["raw"])

    return records


def _validation_metrics_from_records(
    records: dict[str, dict[str, list[Any]]],
    *,
    prediction_version: str = CHALLENGE_PREDICTION_VERSION,
) -> dict[str, ValidationMetrics]:
    prepared: dict[str, dict[str, Any]] = {}
    p_values = {spec.key: 1.0 for spec in MARKET_SPECS}
    for spec in MARKET_SPECS:
        record = records[spec.key]
        probabilities = record["probabilities"]
        outcomes = [int(value) for value in record["outcomes"]]
        baselines = record["baselines"]
        raw_probabilities = record["raw"]
        observations = len(probabilities)
        if observations == 0:
            prepared[spec.key] = {"observations": 0}
            continue
        brier = _mean((probability - outcome) ** 2 for probability, outcome in zip(probabilities, outcomes))
        raw_brier = _mean(
            (probability - outcome) ** 2 for probability, outcome in zip(raw_probabilities, outcomes)
        )
        baseline_brier = _mean((probability - outcome) ** 2 for probability, outcome in zip(baselines, outcomes))
        improvement = (baseline_brier - brier) / baseline_brier if baseline_brier > 0 else None
        (
            ece,
            calibration_bins,
            min_bin_size,
            max_calibration_error,
            max_error_bin_size,
            max_error_bin_mean,
        ) = _calibration_diagnostics(probabilities, outcomes)
        bin_threshold = adaptive_bin_threshold(max_error_bin_mean, max_error_bin_size)
        (
            paired_loss_mean,
            paired_loss_standard_error,
            paired_loss_lower_bound,
            paired_loss_p_value,
        ) = _paired_loss_statistics(probabilities, baselines, outcomes)
        if paired_loss_p_value is not None:
            p_values[spec.key] = paired_loss_p_value
        prepared[spec.key] = {
            "observations": observations,
            "brier": brier,
            "raw_brier": raw_brier,
            "baseline_brier": baseline_brier,
            "improvement": improvement,
            "ece": ece,
            "calibration_bins": calibration_bins,
            "min_bin_size": min_bin_size,
            "max_calibration_error": max_calibration_error,
            "max_error_bin_size": max_error_bin_size,
            "max_error_bin_mean": max_error_bin_mean,
            "bin_threshold": bin_threshold,
            "paired_loss_mean": paired_loss_mean,
            "paired_loss_standard_error": paired_loss_standard_error,
            "paired_loss_lower_bound": paired_loss_lower_bound,
            "paired_loss_p_value": paired_loss_p_value,
        }

    q_values = _benjamini_hochberg_q_values(p_values)
    hypothesis_count = len(MARKET_SPECS)
    metrics: dict[str, ValidationMetrics] = {}
    for spec in MARKET_SPECS:
        values = prepared[spec.key]
        observations = values["observations"]
        if observations == 0:
            metrics[spec.key] = ValidationMetrics(
                0,
                None,
                None,
                None,
                None,
                False,
                tested_hypotheses=hypothesis_count,
                prediction_version=prediction_version,
            )
            continue
        improvement = values["improvement"]
        paired_loss_lower_bound = values["paired_loss_lower_bound"]
        paired_loss_p_value = values["paired_loss_p_value"]
        q_value = q_values[spec.key] if paired_loss_p_value is not None else None
        statistical_evidence_passed = (
            paired_loss_lower_bound is not None
            and paired_loss_lower_bound > 0.0
            and paired_loss_p_value is not None
            and q_value is not None
            and q_value <= VALIDATION_FDR_ALPHA
        )
        passed = (
            observations >= MIN_VALIDATION_MATCHES
            and all(records[spec.key].get("projection_success", []))
            and improvement is not None
            and improvement >= MIN_RELATIVE_BRIER_IMPROVEMENT
            and values["ece"] <= MAX_EXPECTED_CALIBRATION_ERROR
            and values["calibration_bins"] >= MIN_CALIBRATION_BINS
            and values["min_bin_size"] >= MIN_CALIBRATION_BIN_SIZE
            and values["max_calibration_error"] is not None
            and values["max_calibration_error"] <= values["bin_threshold"]
        )
        metrics[spec.key] = ValidationMetrics(
            prediction_version=prediction_version,
            observations=observations,
            brier_score=round(values["brier"], 6),
            baseline_brier_score=round(values["baseline_brier"], 6),
            relative_improvement=round(improvement, 6) if improvement is not None else None,
            expected_calibration_error=round(values["ece"], 6),
            passed=passed,
            calibration_bins=values["calibration_bins"],
            min_bin_size=values["min_bin_size"],
            max_calibration_error=(
                round(values["max_calibration_error"], 6)
                if values["max_calibration_error"] is not None else None
            ),
            max_error_bin_size=values["max_error_bin_size"],
            max_error_bin_mean_probability=(
                round(values["max_error_bin_mean"], 6)
                if values["max_error_bin_mean"] is not None else None
            ),
            raw_brier_score=round(values["raw_brier"], 6),
            paired_loss_mean=(
                round(values["paired_loss_mean"], 10)
                if values["paired_loss_mean"] is not None else None
            ),
            paired_loss_hac_standard_error=(
                round(values["paired_loss_standard_error"], 10)
                if values["paired_loss_standard_error"] is not None else None
            ),
            paired_loss_lower_confidence_bound=(
                round(paired_loss_lower_bound, 10)
                if paired_loss_lower_bound is not None else None
            ),
            paired_loss_p_value=(
                round(paired_loss_p_value, 10)
                if paired_loss_p_value is not None else None
            ),
            fdr_q_value=(round(q_value, 10) if q_value is not None else None),
            tested_hypotheses=hypothesis_count,
            statistical_release_passed=(
                passed and statistical_evidence_passed
            ),
        )
    return metrics


def _calibration_maps_from_records(
    records: dict[str, dict[str, list[Any]]],
) -> dict[str, MarketCalibration]:
    maps: dict[str, MarketCalibration] = {}
    for spec in MARKET_SPECS:
        record = records[spec.key]
        curve = _fit_calibration_map(record["raw"], record["outcomes"])
        if curve is not None:
            maps[spec.key] = curve
    return maps


def validate_league_markets(
    fixtures: Iterable[dict[str, Any]],
    *,
    goal_model: str = GOAL_MODEL_LEGACY,
) -> dict[str, ValidationMetrics]:
    """Run an expanding-window, leakage-free market validation."""
    return _validation_metrics_from_records(
        _walk_forward_market_records(fixtures, goal_model=goal_model),
        prediction_version=prediction_version_for_goal_model(goal_model),
    )


def fit_market_calibration(
    fixtures: Iterable[dict[str, Any]],
    *,
    goal_model: str = GOAL_MODEL_LEGACY,
) -> dict[str, MarketCalibration]:
    """Fit final, leakage-free calibration maps for future candidates."""
    return _calibration_maps_from_records(_walk_forward_market_records(fixtures, goal_model=goal_model))


def build_market_model_artifact(
    fixtures: Iterable[dict[str, Any]],
    *,
    goal_model: str = GOAL_MODEL_LEGACY,
) -> tuple[dict[str, ValidationMetrics], dict[str, MarketCalibration]]:
    """Build validation and final calibration from one identical walk-forward pass.

    ``goal_model`` selects the opt-in rate basis for analysis artifacts; the
    production cache keeps building the legacy artifact.
    """
    records = _walk_forward_market_records(fixtures, goal_model=goal_model)
    return (
        _validation_metrics_from_records(
            records, prediction_version=prediction_version_for_goal_model(goal_model)),
        _calibration_maps_from_records(records),
    )


def _fixture_identity(fixture: dict[str, Any]) -> Optional[dict[str, Any]]:
    fixture_data = fixture.get("fixture", {})
    teams = fixture.get("teams", {})
    league = fixture.get("league", {})
    fixture_id = fixture_data.get("id")
    league_id = league.get("id")
    home_id = teams.get("home", {}).get("id")
    away_id = teams.get("away", {}).get("id")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value <= 0
        for value in (fixture_id, league_id, home_id, away_id)
    ) or home_id == away_id:
        return None
    kickoff = _fixture_datetime(fixture)
    if kickoff is None:
        return None
    return {
        "fixture_id": fixture_id,
        "league_id": league_id,
        "league_name": str(league.get("name") or f"Liga {league_id}"),
        "kickoff": kickoff.isoformat(),
        "home_team_id": home_id,
        "away_team_id": away_id,
        "home_team": str(teams.get("home", {}).get("name") or "Heimteam"),
        "away_team": str(teams.get("away", {}).get("name") or "Auswärtsteam"),
    }


def _capture_form_comparison(callback, fixture, identity, model, *, model_scope, basis_version, history=()):
    """Observe active/season 1X2 from this calculation, not a second model pass."""
    if (basis_version != CHALLENGE_PREDICTION_VERSION or model.get("goal_model") != PRODUCTION_GOAL_MODEL
            or model_scope == MODEL_SCOPE_SENIOR_NATIONAL or "national_samples" in model
            or identity["league_id"] == 5 or fixture.get("challenge_senior_national_team") is True):
        return
    native = fixture["fixture"]
    status, goals = native.get("status"), fixture.get("goals", {})
    if (not isinstance(status, dict) or status.get("short") != "NS" or status.get("elapsed") is not None
            or not isinstance(goals, dict) or any(goals.get(side) is not None for side in ("home", "away"))):
        return
    raw_start = native.get("date")
    if not isinstance(raw_start, str):
        return
    # The general model accepts legacy naïve times; the prospective ledger cannot.
    try:
        kickoff = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
        if kickoff.utcoffset() is None:
            return
        if "timestamp" in native and (type(native["timestamp"]) is not int or native["timestamp"] != kickoff.timestamp()):
            return
    except (ValueError, OverflowError, OSError):
        return
    goals_capture = model["distribution_capture"]["families"]["goals"]
    variants = ("active", "season")
    if any(goals_capture[variant]["diagnostics"]["success"] is not True for variant in variants):
        return
    markets = model["probabilities"]
    keys = ("RESULT_HOME", "RESULT_DRAW", "RESULT_AWAY")
    if any(len(markets.get(key, ())) < len(variants) for key in keys):
        return
    with_form, without_form = (tuple(markets[key][index] for key in keys) for index in range(len(variants)))
    for arm in (with_form, without_form):
        if (not all(type(p) in (float, int) and 0 <= p <= 1 for p in arm)
                or not math.isclose(math.fsum(arm), 1., rel_tol=0., abs_tol=1e-10)):
            return
    captured_at = datetime.now(timezone.utc)
    if captured_at >= kickoff:
        return
    pair = {"fixture_id": identity["fixture_id"], "league_id": identity["league_id"],
              "home_id": identity["home_team_id"], "away_id": identity["away_team_id"],
              "kickoff": identity["kickoff"], "captured_at": captured_at.isoformat(),
              "model_version": basis_version, "model_scope": model_scope,
              "with_form": with_form, "without_form": without_form}
    callback(pair)
    if hasattr(type(callback), "observe_goal_law"):
        callback.observe_goal_law(pair, fixture, history, goals_capture["active"]["effective_cells"])


def _capture_supplemental_goals(callback, fixture, identity, model, *, model_scope, basis_version):
    """A prematch projection of the very same law, never an admitted candidate."""
    if basis_version != CHALLENGE_PREDICTION_VERSION or model.get("goal_model") != PRODUCTION_GOAL_MODEL:
        return
    native = fixture["fixture"]
    status, goals = native.get("status"), fixture.get("goals", {})
    if (not isinstance(status, dict) or status.get("short") != "NS" or status.get("elapsed") is not None
            or not isinstance(goals, dict) or any(goals.get(side) is not None for side in ("home", "away"))):
        return
    raw_start = native.get("date")
    if not isinstance(raw_start, str):
        return
    try:
        kickoff = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
        if kickoff.utcoffset() is None or kickoff != datetime.fromisoformat(identity["kickoff"]):
            return
        if "timestamp" in native and (type(native["timestamp"]) is not int or native["timestamp"] != kickoff.timestamp()):
            return
    except (ValueError, OverflowError, OSError):
        return
    modeled_at = datetime.now(timezone.utc)
    if modeled_at >= kickoff:
        return
    probabilities = supplemental_goal_probabilities(model)
    if not probabilities:
        return
    packet = {"fixture_id": identity["fixture_id"], "league_id": identity["league_id"],
              "home_id": identity["home_team_id"], "away_id": identity["away_team_id"],
              "scheduled_start": identity["kickoff"], "modeled_at": modeled_at.isoformat(),
              "model_version": basis_version, "model_scope": model_scope, "probabilities": probabilities}
    callback(packet)
    return packet


def build_fixture_candidates(
    fixture: dict[str, Any],
    league_history: Iterable[dict[str, Any]],
    validation: dict[str, ValidationMetrics],
    calibration: Optional[dict[str, MarketCalibration]] = None,
    *,
    team_history: Optional[Iterable[dict[str, Any]]] = None,
    model_scope: str = MODEL_SCOPE_SAME_COMPETITION,
    allow_above_challenge_probability: bool = False,
    candidate_profile: str = CANDIDATE_PROFILE_CHALLENGE,
    original_capture=None,
    native_provenance=None,
    native_resolver=None,
    goal_model: str = GOAL_MODEL_LEGACY,
    live_goal_prior_capture=None,
    form_comparison_capture=None,
    supplemental_capture=None,
    corner_joint_capture=None,
) -> list[ChallengeCandidate]:
    """Build price-independent candidates for one fixture.

    ``goal_model`` selects the rate basis; candidates of a non-legacy basis
    carry that basis's prediction version and are therefore never release
    eligible (shadow cohorts only).
    """
    if not isinstance(allow_above_challenge_probability, bool):
        raise ValueError("allow_above_challenge_probability must be boolean")
    if goal_model not in GOAL_MODELS:
        raise ValueError("goal_model is invalid")
    basis_version = prediction_version_for_goal_model(goal_model)
    if candidate_profile not in (
        CANDIDATE_PROFILE_CHALLENGE, CANDIDATE_PROFILE_WETTFINDER,
    ):
        raise ValueError("candidate_profile must be challenge or wettfinder")
    if model_scope not in {
        MODEL_SCOPE_SAME_COMPETITION,
        MODEL_SCOPE_SENIOR_NATIONAL,
        MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST,
        MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED,
    }:
        raise ValueError("model_scope is invalid")
    if native_provenance is not None and native_resolver is not None:
        raise ValueError("direct native provenance and resolver are mutually exclusive")
    identity = _fixture_identity(fixture)
    league_history = list(league_history)
    if original_capture is None:
        model = fixture_market_probabilities(
            fixture,
            league_history,
            calibration,
            team_history=team_history,
            goal_model=goal_model,
        )
    else:
        model = fixture_market_probabilities(
            fixture, league_history, calibration, team_history=team_history,
            original_capture=original_capture,
            native_provenance=native_provenance, native_resolver=native_resolver,
            goal_model=goal_model,
        )
    if identity is None or model is None:
        return []

    if (corner_joint_capture is not None and candidate_profile == CANDIDATE_PROFILE_WETTFINDER
            and goal_model == PRODUCTION_GOAL_MODEL and model_scope == MODEL_SCOPE_SAME_COMPETITION
            and team_history is None and "national_samples" not in model):
        try:
            from corner_joint_review import capture_model
            capture_model(corner_joint_capture, fixture, identity, league_history)
        except Exception as exc:
            logging.getLogger(__name__).warning("Corner joint study unavailable (%s)", type(exc).__name__)

    if (supplemental_capture is not None and candidate_profile == CANDIDATE_PROFILE_WETTFINDER
            and goal_model == PRODUCTION_GOAL_MODEL):
        try:
            packet = _capture_supplemental_goals(supplemental_capture, fixture, identity, model,
                                                 model_scope=model_scope, basis_version=basis_version)
            if (packet and model_scope == MODEL_SCOPE_SAME_COMPETITION and team_history is None
                    and "national_samples" not in model and hasattr(type(supplemental_capture), "observe_dc_btts")):
                supplemental_capture.observe_dc_btts(packet, fixture, league_history, model)
        except Exception as exc:
            logging.getLogger(__name__).warning("Football supplemental projection failed (%s)", type(exc).__name__)

    if form_comparison_capture is not None and goal_model == PRODUCTION_GOAL_MODEL:
        try:
            _capture_form_comparison(form_comparison_capture, fixture, identity, model,
                                     model_scope=model_scope, basis_version=basis_version, history=league_history)
        except Exception as exc:
            logging.getLogger(__name__).warning("Football form comparison capture failed (%s)", type(exc).__name__)

    active_home, active_away = model["active_lambdas"]
    expected_home_goals, expected_away_goals = round(active_home, 3), round(active_away, 3)
    # Capture the same calibrated goal means as public candidates, independent of the returned markets.
    # In particular a failed projection returns raw rates for research, not a live prior.
    if live_goal_prior_capture is not None and model_scope == MODEL_SCOPE_SAME_COMPETITION:
        modeled_at = datetime.now(timezone.utc)
        active_goal = (model.get("distribution_capture", {}).get("families", {})
                       .get("goals", {}).get("active", {}))
        if (goal_model == model.get("goal_model") == PRODUCTION_GOAL_MODEL
                and basis_version == CHALLENGE_PREDICTION_VERSION
                and team_history is None and "national_samples" not in model
                and active_goal.get("diagnostics", {}).get("success") is True
                and all(type(v) in (float, int) and 0 <= v <= 8 for v in (active_home, active_away))
                and modeled_at < datetime.fromisoformat(identity["kickoff"])):
            live_goal_prior_capture({
                "fixture_id": identity["fixture_id"], "league_id": identity["league_id"],
                "home_id": identity["home_team_id"], "away_id": identity["away_team_id"],
                "home_team": identity["home_team"], "away_team": identity["away_team"],
                "scheduled_start": identity["kickoff"], "modeled_at": modeled_at.isoformat(),
                "model_version": basis_version, "model_scope": model_scope,
                "expected_home_goals": expected_home_goals, "expected_away_goals": expected_away_goals,
            })
    comparisons = {}
    result_probabilities = None
    if candidate_profile == CANDIDATE_PROFILE_WETTFINDER and _market_projection_succeeded(model, 'RESULT_HOME'):
        results = tuple(model['probabilities'].get(key, ()) for key in ('RESULT_HOME', 'RESULT_DRAW', 'RESULT_AWAY'))
        if all(results):
            result_probabilities = tuple(values[0] for values in results)
    if candidate_profile == CANDIDATE_PROFILE_WETTFINDER and model_scope in {
        MODEL_SCOPE_SAME_COMPETITION, MODEL_SCOPE_SENIOR_NATIONAL,
    }:
        from daily3_comparison import build_market_comparisons
        comparisons = build_market_comparisons(
            fixture, league_history, model['probabilities'], validation,
            prediction_version=basis_version, as_of=datetime.now(timezone.utc),
            model_scope=model_scope,
        )
    candidates: list[ChallengeCandidate] = []
    for spec in MARKET_SPECS:
        probability_values = model["probabilities"].get(spec.key)
        if probability_values is None:
            continue
        active, season, form = probability_values
        referee_sample = 0
        if spec.kind in {"corner_total", "team_corners"}:
            count_model = model["count_models"]["corners"]
            freshness_days = float(count_model["freshness_days"])
            venue_samples = count_model["venue_samples"]
            form_samples = count_model["form_samples"]
            expected_market_home, expected_market_away = count_model["active_counts"]
            expected_unit = "Ecken"
        elif spec.kind in {"yellow_total", "team_yellow"}:
            count_model = model["count_models"]["yellow"]
            freshness_days = float(count_model["freshness_days"])
            venue_samples = count_model["venue_samples"]
            form_samples = count_model["form_samples"]
            expected_market_home, expected_market_away = count_model["active_counts"]
            expected_unit = "Gelbe Karten"
            referee_sample = int(count_model.get("referee_sample", 0))
        else:
            freshness_days = float(model["freshness_days"])
            venue_samples = model["venue_samples"]
            form_samples = model["form_samples"]
            expected_market_home = None
            expected_market_away = None
            expected_unit = None
        spread_pp = (max(active, season, form) - min(active, season, form)) * 100.0
        national = model_scope == MODEL_SCOPE_SENIOR_NATIONAL and spec.kind not in COUNT_MARKET_KINDS
        sample_basis = model.get("national_samples", venue_samples) if national else venue_samples
        sample_penalty = max(0.0, 8 - min(sample_basis)) * 0.5
        freshness_penalty = (
            max(0.0, freshness_days - 45.0) * 0.04 if national
            else max(0.0, freshness_days - 14.0) * 0.12
        )
        metric = validation.get(spec.key)
        structural_haircut = 3.0 + spread_pp * 0.5 + sample_penalty + freshness_penalty
        calibration_haircut = (
            float(metric.max_calibration_error) * 100.0
            if metric and metric.max_calibration_error is not None
            and math.isfinite(float(metric.max_calibration_error))
            else 20.0
        )
        haircut_pp = min(20.0, max(structural_haircut, calibration_haircut))
        conservative = max(0.0, min(active, season, form) - haircut_pp / 100.0)
        validation_passed = _credible_validation(metric)
        if goal_model != GOAL_MODEL_LEGACY and (
            metric is None or metric.prediction_version != basis_version
        ):
            validation_passed = False  # A basis never borrows another basis's validation.

        sample_score = 35.0 * min(1.0, min(sample_basis) / 10.0)
        form_score = 15.0 * min(1.0, min(form_samples) / 6.0)
        agreement_score = 20.0 * max(0.0, 1.0 - spread_pp / 20.0)
        freshness_score = 10.0 * max(0.0, 1.0 - max(
            0.0, freshness_days - (35.0 if national else 7.0)
        ) / (145.0 if national else 28.0))
        validation_score = 20.0 if validation_passed else 0.0
        evidence = min(100.0, sample_score + form_score + agreement_score + freshness_score + validation_score)

        blocked: list[str] = []
        if not _market_projection_succeeded(model, spec.key):
            blocked.append("Gemeinsame Kalibrierung fehlgeschlagen; kohärente Rohverteilung ohne Freigabe")
        if model_scope == MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED:
            blocked.append(UNVALIDATED_TRANSFER_REASON)
        challenge_profile = candidate_profile == CANDIDATE_PROFILE_CHALLENGE
        if challenge_profile and (active < 0.58 or (
            active > 0.92 and not allow_above_challenge_probability
        )):
            blocked.append(
                "Modellwahrscheinlichkeit außerhalb des Challenge-Korridors"
            )
        if challenge_profile and conservative < 0.55 and not math.isclose(
            conservative, 0.55, rel_tol=0.0, abs_tol=1e-12,
        ):
            blocked.append("Konservative Wahrscheinlichkeit unter 55 %")
        if spread_pp > 12.0:
            blocked.append("Saison- und Formmodell widersprechen sich")
        if not validation_passed:
            blocked.append("Markt hat das Walk-forward-Gate nicht bestanden")
        elif spec.kind not in COUNT_MARKET_KINDS:
            # Optional second gate (audit K2): base-rate skill is not market skill.
            from market_release_gate import BLOCK_REASON, market_benchmark_passed, market_benchmark_required
            if market_benchmark_required() and not market_benchmark_passed(identity["league_id"], spec.key):
                blocked.append(BLOCK_REASON)
        if evidence < 72.0:
            blocked.append("Evidenzscore unter 72")
        if freshness_days > (180.0 if national else 35.0):
            blocked.append("Letzte Formbeobachtung ist zu alt")

        model_price = 1.0 / conservative if conservative > 0 else math.inf
        candidate_id = f"{identity['fixture_id']}:{spec.key}"
        reasons = [
            f"Konservativ {conservative * 100:.1f} % nach {haircut_pp:.1f} PP Abschlag",
            (f"A-Länderspiel-Stichprobe {sample_basis[0]}/{sample_basis[1]}"
             if national else f"Venue-Stichprobe {venue_samples[0]}/{venue_samples[1]}"),
            f"Saison/Form-Spanne {spread_pp:.1f} PP",
        ]
        if active > 0.92:
            reasons.append(
                "Sehr hohe Modellwahrscheinlichkeit; die konkrete Quote entscheidet "
                "über den Wettwert"
            )
        xg_coverage = float(model.get("xg_coverage", 0.0) or 0.0)
        if xg_coverage >= XG_MIN_COVERAGE:
            reasons.append(f"xG-Hybrid aktiv (Abdeckung {xg_coverage * 100:.0f} %)")
        if expected_unit and expected_market_home is not None and expected_market_away is not None:
            reasons.append(
                f"Erwartete {expected_unit} {expected_market_home:.1f}/{expected_market_away:.1f}"
            )
        if referee_sample:
            reasons.append(f"Schiedsrichter-Stichprobe {referee_sample}")
        uses_result_basis = spec.kind == 'double_chance' and result_probabilities is not None
        candidate_type = WettfinderDoubleChanceCandidate if uses_result_basis else ChallengeCandidate
        result_basis = {'result_probabilities': result_probabilities} if uses_result_basis else {}
        candidates.append(
            candidate_type(
                candidate_id=candidate_id,
                prediction_version=basis_version,
                market_comparison=comparisons.get(spec.key),
                **result_basis,
                **identity,
                market_key=spec.key,
                market=spec.market,
                selection=spec.selection,
                probability=round(active, 6),
                conservative_probability=round(conservative, 6),
                probability_haircut_pp=round(haircut_pp, 2),
                model_price=round(model_price, 4) if math.isfinite(model_price) else math.inf,
                evidence_score=round(evidence, 1),
                model_spread_pp=round(spread_pp, 2),
                expected_home_goals=expected_home_goals,
                expected_away_goals=expected_away_goals,
                venue_samples=venue_samples,
                form_samples=form_samples,
                national_samples=model.get("national_samples", (0, 0)) if national else (0, 0),
                validation=metric,
                expected_market_home=(
                    round(expected_market_home, 3)
                    if expected_market_home is not None else None
                ),
                expected_market_away=(
                    round(expected_market_away, 3)
                    if expected_market_away is not None else None
                ),
                expected_unit=expected_unit,
                model_scope=model_scope,
                reasons=reasons,
                blocked_reasons=blocked,
            )
        )
    return candidates


def _relevant_h2h_fixtures(
    fixtures: Iterable[dict[str, Any]],
    current_home_team_id: int,
    current_away_team_id: int,
    *,
    before: Optional[datetime] = None,
    max_age_days: Optional[int] = None,
) -> list[dict[str, Any]]:
    before_utc = before
    if before_utc is not None:
        if before_utc.tzinfo is None:
            before_utc = before_utc.replace(tzinfo=timezone.utc)
        else:
            before_utc = before_utc.astimezone(timezone.utc)
    cutoff = (
        before_utc - timedelta(days=max_age_days)
        if before_utc is not None and max_age_days is not None
        else None
    )
    ordered = sorted(
        (fixture for fixture in fixtures if isinstance(fixture, dict)),
        key=lambda item: _fixture_datetime(item) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    relevant: list[dict[str, Any]] = []
    for fixture in ordered:
        played_at = _fixture_datetime(fixture)
        if before_utc is not None and (played_at is None or played_at >= before_utc):
            continue
        if cutoff is not None and played_at is not None and played_at < cutoff:
            continue
        teams = fixture.get("teams")
        if not isinstance(teams, dict):
            continue
        home = teams.get("home")
        away = teams.get("away")
        if not isinstance(home, dict) or not isinstance(away, dict):
            continue
        historical_home = home.get("id")
        historical_away = away.get("id")
        if {historical_home, historical_away} != {current_home_team_id, current_away_team_id}:
            continue
        relevant.append(fixture)
        if len(relevant) >= 10:
            break
    return relevant


def _h2h_scores(
    fixtures: Iterable[dict[str, Any]],
    current_home_team_id: int,
    current_away_team_id: int,
    *,
    before: Optional[datetime] = None,
    max_age_days: Optional[int] = None,
) -> list[tuple[int, int]]:
    # Provider order is not trusted. Scores are also re-oriented so the tuple
    # always represents today's home team followed by today's away team.
    relevant = _relevant_h2h_fixtures(
        fixtures,
        current_home_team_id,
        current_away_team_id,
        before=before,
        max_age_days=max_age_days,
    )
    scores: list[tuple[int, int]] = []
    for fixture in relevant:
        score = _fixture_score(fixture)
        if score is None:
            continue
        teams = fixture["teams"]
        historical_home = teams["home"].get("id")
        if historical_home == current_home_team_id:
            scores.append(score)
        else:
            scores.append((score[1], score[0]))
    return scores


def _h2h_market_outcomes(
    spec: MarketSpec,
    fixtures: Iterable[dict[str, Any]],
    current_home_team_id: int,
    current_away_team_id: int,
    *,
    before: datetime,
) -> tuple[list[dict[str, Any]], list[bool]]:
    relevant = _relevant_h2h_fixtures(
        fixtures,
        current_home_team_id,
        current_away_team_id,
        before=before,
        max_age_days=H2H_MAX_AGE_DAYS,
    )
    outcomes: list[bool] = []
    for fixture in relevant:
        counts = _fixture_market_counts(spec, fixture)
        if counts is None:
            continue
        historical_home = fixture["teams"]["home"].get("id")
        oriented = counts if historical_home == current_home_team_id else (counts[1], counts[0])
        outcomes.append(market_outcome(spec, *oriented))
    return relevant, outcomes


def _wilson_upper_bound(
    hits: int,
    observations: int,
    *,
    z: float = H2H_CONFIDENCE_Z,
) -> Optional[float]:
    """Upper endpoint of a Wilson interval for a Bernoulli hit rate."""
    if observations <= 0:
        return None
    if hits < 0 or hits > observations:
        raise ValueError("hits must be between zero and observations")
    proportion = hits / observations
    z_squared = z * z
    denominator = 1.0 + z_squared / observations
    center = (proportion + z_squared / (2.0 * observations)) / denominator
    radius = (
        z
        * math.sqrt(
            (
                proportion * (1.0 - proportion)
                + z_squared / (4.0 * observations)
            )
            / observations
        )
        / denominator
    )
    return min(1.0, center + radius)


def _injury_summary(
    injuries: Optional[list[dict[str, Any]]],
    home_team_id: int,
    away_team_id: int,
    coverage_available: bool,
) -> tuple[Optional[bool], dict[str, Any], Optional[str]]:
    if not coverage_available:
        return None, {
            "status": "unavailable",
            "availability": "not_covered",
            "coverage_available": False,
            "reason": "Verletzungsdaten werden für diese Liga nicht abgedeckt",
        }, None
    if injuries is None:
        return None, {
            "status": "unavailable",
            "availability": "provider_unavailable",
            "coverage_available": True,
            "reason": "Verletzungsdaten konnten nicht verifiziert werden",
        }, None
    if not isinstance(injuries, list) or any(not isinstance(entry, dict) for entry in injuries):
        return None, {
            "status": "unavailable",
            "availability": "invalid",
            "coverage_available": True,
            "reason": "Verletzungsdaten sind ungültig",
        }, None

    summary: dict[int, dict[str, Any]] = {
        home_team_id: {"missing": set(), "questionable": set(), "names": []},
        away_team_id: {"missing": set(), "questionable": set(), "names": []},
    }
    reported_players: dict[tuple[int, Any], str] = {}
    impact_verified_players: set[tuple[int, Any]] = set()
    for entry in injuries:
        team = entry.get("team")
        player = entry.get("player")
        if not isinstance(team, dict) or not isinstance(player, dict):
            return None, {
                "status": "unavailable",
                "availability": "invalid",
                "coverage_available": True,
                "reason": "Verletzungsdaten sind unvollständig",
            }, None
        team_id = team.get("id")
        if team_id not in summary:
            return None, {
                "status": "unavailable",
                "availability": "invalid",
                "coverage_available": True,
                "reason": "Verletzungsmeldung ist keinem Spielteam zugeordnet",
            }, None
        raw_player_id = player.get("id")
        if raw_player_id is None:
            raw_player_id = player.get("name")
        if (
            isinstance(raw_player_id, int)
            and not isinstance(raw_player_id, bool)
            and raw_player_id > 0
        ):
            player_id: int | str = raw_player_id
        elif isinstance(raw_player_id, str) and raw_player_id.strip():
            player_id = raw_player_id.strip()
        else:
            return None, {
                "status": "unavailable",
                "availability": "invalid",
                "coverage_available": True,
                "reason": "Verletzungsmeldung hat keine eindeutige Spieleridentität",
            }, None
        player_key = (team_id, player_id)
        injury_type = str(player.get("type") or "").casefold()
        bucket = "questionable" if "question" in injury_type else "missing"
        summary[team_id][bucket].add(player_id)
        name = str(player.get("name") or player_id)
        # Presentation metadata only: keep reported absences separate from
        # doubtful players. Existing counts/model decisions remain unchanged.
        summary[team_id].setdefault(bucket + "_names", {})[player_id] = name
        reported_players[player_key] = name
        impact = entry.get("material_impact")
        if (
            isinstance(impact, dict)
            and impact.get("verified") is True
            and isinstance(impact.get("veto"), bool)
        ):
            impact_verified_players.add(player_key)
        if name not in summary[team_id]["names"]:
            summary[team_id]["names"].append(name)

    material_vetoes: list[str] = []
    for entry in injuries:
        team = entry.get("team")
        if not isinstance(team, dict) or team.get("id") not in summary:
            continue
        impact = entry.get("material_impact")
        if not (
            isinstance(impact, dict)
            and impact.get("verified") is True
            and impact.get("veto") is True
        ):
            continue
        player = entry.get("player")
        player_name = (
            str(player.get("name") or player.get("id") or "unbekannt")
            if isinstance(player, dict)
            else "unbekannt"
        )
        if player_name not in material_vetoes:
            material_vetoes.append(player_name)

    passed = not material_vetoes
    unassessed_player_keys = set(reported_players) - impact_verified_players
    unassessed_player_names = [
        name
        for player_key, name in reported_players.items()
        if player_key in unassessed_player_keys
    ]
    impact_assessment_complete = not unassessed_player_keys
    reported_count = len(reported_players)
    public_summary = {
        "status": "observed" if passed else "blocked",
        "availability": "available",
        "coverage_available": True,
        "home_missing": len(summary[home_team_id]["missing"]),
        "home_questionable": len(summary[home_team_id]["questionable"]),
        "away_missing": len(summary[away_team_id]["missing"]),
        "away_questionable": len(summary[away_team_id]["questionable"]),
        "home_names": summary[home_team_id]["names"],
        "away_names": summary[away_team_id]["names"],
        "home_missing_names": list(summary[home_team_id].get("missing_names", {}).values()),
        "away_missing_names": list(summary[away_team_id].get("missing_names", {}).values()),
        "home_questionable_names": list(summary[home_team_id].get("questionable_names", {}).values()),
        "away_questionable_names": list(summary[away_team_id].get("questionable_names", {}).values()),
        "material_impact_model": "explicit_verified_veto_only",
        "reported_players": reported_count,
        "impact_verified_players": len(impact_verified_players),
        "impact_assessment_complete": impact_assessment_complete,
        "unassessed_player_names": unassessed_player_names,
        "material_vetoes": material_vetoes,
        "reason": (
            "Verifizierte materielle Spielerwirkung spricht gegen die Auswahl"
            if material_vetoes
            else (
                "Ausfallliste geprüft; keine Ausfälle gemeldet"
                if reported_count == 0
                else (
                    "Ausfallliste und Wirkung der gemeldeten Spieler geprüft; kein Veto"
                    if impact_assessment_complete
                    else (
                        "Ausfallliste geprüft; Wirkung nicht für alle gemeldeten "
                        "Spieler modelliert, daher daraus kein Veto"
                    )
                )
            )
        ),
    }
    reason = (
        "Verifizierte materielle Spielerwirkung spricht gegen die Auswahl"
        if material_vetoes
        else None
    )
    return passed, public_summary, reason


def _weather_market_direction(spec: MarketSpec) -> str:
    """Classify only directions with a defensible scoring relationship."""
    if spec.kind == "btts":
        return "scoring_up" if spec.side == "yes" else "scoring_down"
    if spec.kind in {"total", "team_total"}:
        if spec.side == "over" or str(spec.side).endswith("_over"):
            return "scoring_up"
        if spec.side == "under" or str(spec.side).endswith("_under"):
            return "scoring_down"
    if spec.kind == "result_total":
        if str(spec.side).endswith("_over"):
            return "scoring_up"
        if str(spec.side).endswith("_under"):
            return "scoring_down"
    return "neutral"


def _weather_summary(
    weather: Optional[dict[str, Any]],
    spec: MarketSpec,
) -> tuple[Optional[bool], dict[str, Any], Optional[str]]:
    if not isinstance(weather, dict) or weather.get("status") != "ok":
        return None, {
            "status": "unavailable",
            "availability": "provider_unavailable",
            "reason": "Wetter zum Anpfiff konnte nicht verifiziert werden",
        }, None
    temperature = _finite_number(weather.get("temperature_c"))
    wind = _finite_nonnegative(weather.get("wind_mps"))
    rain = _finite_nonnegative(weather.get("rain_3h_mm"))
    snow = _finite_nonnegative(weather.get("snow_3h_mm"))
    if temperature is None or wind is None or rain is None or snow is None:
        return None, {
            "status": "unavailable",
            "availability": "invalid",
            "reason": "Wetterdaten sind unvollständig",
        }, None
    suppressive_extreme = wind >= 12.0 or rain >= 6.0 or snow >= 2.0
    temperature_extreme = temperature < 0.0 or temperature > 35.0
    market_direction = _weather_market_direction(spec)
    veto = suppressive_extreme and market_direction == "scoring_up"
    if veto:
        status = "blocked"
        market_effect = "adverse"
    elif suppressive_extreme and market_direction == "scoring_down":
        status = "observed"
        market_effect = "aligned"
    elif suppressive_extreme or temperature_extreme:
        status = "observed"
        market_effect = "neutral"
    else:
        status = "passed"
        market_effect = "none"
    summary = {
        "status": status,
        "availability": "available",
        "temperature_c": round(temperature, 1),
        "wind_mps": round(wind, 1),
        "rain_3h_mm": round(rain, 1),
        "snow_3h_mm": round(snow, 1),
        "description": weather.get("description") or "n/a",
        "forecast_at": weather.get("forecast_at"),
        "market_direction": market_direction,
        "market_effect": market_effect,
        "veto_applied": veto,
    }
    return (
        not veto,
        summary,
        (
            "Extremwetter ist für diese torsteigernde Auswahl gegenläufig"
            if veto
            else None
        ),
    )


def _lineup_summary(
    lineups: Optional[list[dict[str, Any]]],
    kickoff: datetime,
    now: datetime,
    home_team_id: int,
    away_team_id: int,
) -> tuple[bool, dict[str, Any], Optional[str]]:
    minutes_to_kickoff = (kickoff - now).total_seconds() / 60.0
    confirmed_teams: set[int] = set()
    if isinstance(lineups, list):
        for item in lineups:
            if not isinstance(item, dict):
                continue
            team = item.get("team")
            starters = item.get("startXI")
            if not isinstance(team, dict) or not isinstance(starters, list):
                continue
            team_id = team.get("id")
            if team_id not in {home_team_id, away_team_id} or team_id in confirmed_teams:
                continue
            player_ids: list[int] = []
            for starter in starters:
                if not isinstance(starter, dict) or not isinstance(starter.get("player"), dict):
                    continue
                player_id = starter["player"].get("id")
                if isinstance(player_id, bool) or not isinstance(player_id, int) or player_id <= 0:
                    continue
                player_ids.append(player_id)
            if len(player_ids) == 11 and len(set(player_ids)) == 11:
                confirmed_teams.add(team_id)
    complete = confirmed_teams == {home_team_id, away_team_id}
    if not complete:
        reason = (
            "Aufstellungen fehlen kurz vor Anpfiff"
            if minutes_to_kickoff <= 60
            else "Aufstellungen sind noch nicht verifiziert"
        )
        return False, {"status": "required_missing", "required": True}, reason
    return True, {
        "status": "passed",
        "required": True,
        "teams": len(confirmed_teams),
    }, None


def extract_lineup_display(
    lineups: Optional[list[dict[str, Any]]],
    home_team_id: int,
    away_team_id: int,
) -> dict[str, Any]:
    """Anzeigefähige Startaufstellung aus dem Provider-Lineup.

    Liefert pro Seite Formation, Coach und 11 Spielernamen — nur für Teams
    mit vollständigem, eindeutigem Startblock. Unvollständige Seiten fehlen
    einfach. Diese Funktion rendert nur; das separate Aufstellungs-Gate wird
    in ``apply_candidate_context`` ausgewertet.
    """
    if not isinstance(lineups, list):
        return {}
    valid_ids = {
        team_id
        for team_id in (home_team_id, away_team_id)
        if isinstance(team_id, int) and not isinstance(team_id, bool) and team_id > 0
    }
    if len(valid_ids) != 2:
        return {}
    result: dict[str, Any] = {}
    seen: set[int] = set()
    for item in lineups:
        if not isinstance(item, dict):
            continue
        team = item.get("team")
        team_id = team.get("id") if isinstance(team, dict) else None
        if team_id not in valid_ids or team_id in seen:
            continue
        starters = item.get("startXI")
        if not isinstance(starters, list):
            continue
        names: list[str] = []
        for starter in starters:
            player = starter.get("player") if isinstance(starter, dict) else None
            name = player.get("name") if isinstance(player, dict) else None
            if not isinstance(name, str) or not name.strip():
                continue
            cleaned = name.strip()
            if cleaned not in names:
                names.append(cleaned)
        if len(names) < 11:
            continue
        seen.add(team_id)
        formation = item.get("formation")
        coach = item.get("coach")
        coach_name = coach.get("name") if isinstance(coach, dict) else None
        result["home" if team_id == home_team_id else "away"] = {
            "formation": (
                formation.strip()
                if isinstance(formation, str) and formation.strip()
                else None
            ),
            "coach": (
                coach_name.strip()
                if isinstance(coach_name, str) and coach_name.strip()
                else None
            ),
            "starters": names[:11],
        }
    return result


def _context_probability_integration_summary(
    injuries: dict[str, Any],
    weather: dict[str, Any],
    lineups: dict[str, Any],
) -> dict[str, Any]:
    """Disclose whether context changed the numerical model probability.

    The current provider payloads contain verified veto decisions, weather
    thresholds and confirmed player identities, but no historically validated
    candidate-specific effect sizes.  Turning those fields into probability
    points would invent weights.  Keep the existing fail-closed release gates
    and record explicitly that the numerical forecast was not adjusted.
    """

    injury_axis = (
        "verified_veto_only"
        if injuries.get("impact_assessment_complete") is True
        else "effect_assessment_incomplete"
    )
    weather_axis = (
        "validated_threshold_veto_only"
        if weather.get("availability") == "available"
        else "weather_unavailable"
    )
    lineup_axis = (
        "confirmed_identity_only"
        if lineups.get("status") == "passed"
        else "lineup_effect_unavailable"
    )
    return {
        "status": "not_adjusted",
        "applied": False,
        "adjustment_pp": 0.0,
        "model": "veto_only_no_validated_effect_size",
        "axes": {
            "injuries": injury_axis,
            "weather": weather_axis,
            "lineups": lineup_axis,
        },
        "reason": (
            "Kontext wurde als verifiziertes Veto geprüft; für eine Änderung "
            "der Modellwahrscheinlichkeit fehlen validierte Effektgrößen"
        ),
    }


def apply_candidate_context(
    candidate: ChallengeCandidate,
    *,
    h2h_fixtures: Optional[list[dict[str, Any]]],
    injuries: Optional[list[dict[str, Any]]],
    injury_coverage: bool,
    weather: Optional[dict[str, Any]],
    lineups: Optional[list[dict[str, Any]]],
    now: Optional[datetime] = None,
    require_lineups: bool = False,
) -> ChallengeCandidate:
    """Attach non-price context and disclose its numerical model treatment.

    ``require_lineups=True`` ist ein explizites Opt-in des jeweiligen
    Workflows. Sonst bleiben Aufstellungen ergänzende Anzeige-Evidenz. Current
    context fields are validated veto/coverage inputs, not calibrated effect
    sizes, so the model probability remains unchanged and this is persisted in
    ``probability_integration``.
    """
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)
    kickoff = _parse_kickoff(candidate.kickoff)
    checked_at = now_utc.isoformat()
    if kickoff is None:
        candidate.context = {
            "passed": False,
            "forecast_passed": False,
            "release_eligible": False,
            "checked_at": checked_at,
            "blocked_reasons": ["Anstoßzeit ist ungültig"],
        }
        return candidate
    if kickoff <= now_utc:
        candidate.context = {
            "passed": False,
            "forecast_passed": False,
            "release_eligible": False,
            "checked_at": checked_at,
            "blocked_reasons": ["Spiel hat bereits begonnen"],
        }
        return candidate

    blocked: list[str] = []
    # Pooled A-international backtests support a model forecast.  They do not
    # establish an independent Nations-League-only Echtgeld release claim.
    release_validated = candidate.model_scope == MODEL_SCOPE_SAME_COMPETITION
    forecast_supported = candidate.model_scope in {
        MODEL_SCOPE_SAME_COMPETITION,
        MODEL_SCOPE_SENIOR_NATIONAL,
        MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST,
    }
    if not forecast_supported:
        blocked.append(UNVALIDATED_TRANSFER_REASON)
    spec = MARKET_BY_KEY[candidate.market_key]
    h2h_available = isinstance(h2h_fixtures, list) and all(
        isinstance(item, dict) for item in h2h_fixtures
    )
    relevant_h2h, h2h_outcomes = _h2h_market_outcomes(
        spec,
        h2h_fixtures if h2h_available else [],
        candidate.home_team_id,
        candidate.away_team_id,
        before=kickoff,
    )
    h2h_observations = len(h2h_outcomes)
    hits = sum(int(value) for value in h2h_outcomes) if h2h_outcomes else None
    h2h_rate = (
        (hits + 1.0) / (h2h_observations + 2.0)
        if hits is not None
        else None
    )
    h2h_upper = (
        _wilson_upper_bound(hits, h2h_observations)
        if hits is not None
        else None
    )
    h2h_veto_threshold = max(
        0.0,
        candidate.conservative_probability - H2H_MATERIAL_GAP,
    )
    h2h_contradicts = (
        h2h_observations >= MIN_H2H_VETO_MATCHES
        and h2h_upper is not None
        and h2h_upper < h2h_veto_threshold
    )
    if not h2h_available:
        h2h_status = "unavailable"
        h2h_reason = "H2H-Daten konnten nicht verifiziert werden"
    elif h2h_contradicts:
        h2h_status = "blocked"
        h2h_reason = "Aktuelles H2H widerspricht der Auswahl statistisch deutlich"
        blocked.append(h2h_reason)
    elif h2h_observations < MIN_H2H_VETO_MATCHES:
        h2h_status = "neutral"
        h2h_reason = (
            "Keine aktuellen marktspezifischen Direktduelle"
            if h2h_observations == 0
            else "H2H-Stichprobe ist zu klein für ein belastbares Veto"
        )
    else:
        h2h_status = "passed"
        h2h_reason = "Aktuelles H2H liefert kein statistisch belastbares Veto"
    h2h_observed_at = max(
        (
            observed_at
            for item in relevant_h2h
            if (observed_at := _fixture_datetime(item)) is not None
        ),
        default=None,
    )

    injuries_passed, injuries_summary, injuries_reason = _injury_summary(
        injuries,
        candidate.home_team_id,
        candidate.away_team_id,
        injury_coverage,
    )
    if injuries_reason:
        blocked.append(injuries_reason)
    weather_passed, weather_summary, weather_reason = _weather_summary(
        weather,
        spec,
    )
    if weather_reason:
        blocked.append(weather_reason)
    lineup_passed, lineup_summary, lineup_reason = _lineup_summary(
        lineups,
        kickoff,
        now_utc,
        candidate.home_team_id,
        candidate.away_team_id,
    )
    if lineup_reason and require_lineups:
        blocked.append(lineup_reason)
    if not require_lineups and not lineup_passed:
        minutes_to_kickoff = (kickoff - now_utc).total_seconds() / 60.0
        lineup_summary = {
            **lineup_summary,
            "status": (
                "confirmation_due"
                if minutes_to_kickoff <= 60.0
                else "pending"
            ),
            "reason": (
                "Aufstellungen fehlen kurz vor Anpfiff; Forecast bleibt sichtbar, "
                "ist aber nicht vollständig bestätigt"
                if minutes_to_kickoff <= 60.0
                else "Aufstellungen sind für die vollständige Bestätigung noch offen"
            ),
            "minutes_to_kickoff": round(minutes_to_kickoff, 1),
        }
    lineup_summary = {
        **lineup_summary,
        "required": require_lineups,
        "display": extract_lineup_display(
            lineups, candidate.home_team_id, candidate.away_team_id
        ),
    }

    injuries_summary = {**injuries_summary, "checked_at": checked_at}
    weather_summary = {**weather_summary, "checked_at": checked_at}
    lineup_summary = {**lineup_summary, "checked_at": checked_at}
    probability_integration = _context_probability_integration_summary(
        injuries_summary,
        weather_summary,
        lineup_summary,
    )

    lineup_ok = lineup_passed or not require_lineups
    forecast_passed = (
        forecast_supported
        and not blocked
        and not h2h_contradicts
        and injuries_passed is not False
        and weather_passed is not False
        and lineup_ok
    )
    injury_impact_complete = (
        injuries_summary.get("impact_assessment_complete") is True
    )
    release_context_limitations: list[str] = []
    if injuries_passed is not None and not injury_impact_complete:
        release_context_limitations.append(
            "Wirkung gemeldeter Ausfälle ist nicht vollständig modelliert"
        )
    if not lineup_passed:
        release_context_limitations.append(
            "Beide bestätigten Startaufstellungen fehlen"
        )
    release_context_complete = (
        h2h_available
        and injuries_passed is not None
        and injury_impact_complete
        and weather_passed is not None
        and lineup_passed
    )
    release_eligible = (
        release_validated
        and forecast_passed
        and release_context_complete
    )
    candidate.context = {
        "passed": forecast_passed,
        "forecast_passed": forecast_passed,
        "release_context_complete": release_context_complete,
        "release_context_limitations": release_context_limitations,
        "release_eligible": release_eligible,
        # Owner decision 23.10.2026: the public release needs the validated
        # model and a passed context check; confirmed line-ups and modelled
        # injury impact stay informative (see context_release_eligible).
        "release_eligible_without_lineups": bool(release_validated and forecast_passed),
        "checked_at": checked_at,
        "model_transfer": {
            "status": (
                "passed"
                if release_validated
                else "provisional"
                if forecast_supported
                else "blocked"
            ),
            "scope": candidate.model_scope,
            "release_eligible": release_validated,
            "checked_at": checked_at,
            "reason": (
                None
                if release_validated
                else (
                    "A-Länderspiele geprüft; Nations League allein noch nicht ausreichend belegt"
                    if candidate.league_id == 5
                    else
                    "Konservativ validierte Heimatliga-Prognose; "
                    "kein historisch freigegebenes UEFA-Transfermodell"
                )
                if forecast_supported
                else UNVALIDATED_TRANSFER_REASON
            ),
        },
        "h2h": {
            "status": h2h_status,
            "availability": "available" if h2h_available else "provider_unavailable",
            "checked_at": checked_at,
            "latest_observed_at": (
                h2h_observed_at.isoformat()
                if h2h_observed_at is not None
                else None
            ),
            "matches": h2h_observations,
            "meetings_considered": len(relevant_h2h),
            "hits": hits,
            "smoothed_hit_rate": round(h2h_rate, 4) if h2h_rate is not None else None,
            "upper_confidence_bound": (
                round(h2h_upper, 4) if h2h_upper is not None else None
            ),
            "veto_threshold": (
                round(h2h_veto_threshold, 4)
                if h2h_observations >= MIN_H2H_VETO_MATCHES
                else None
            ),
            "minimum_veto_matches": MIN_H2H_VETO_MATCHES,
            "max_age_days": H2H_MAX_AGE_DAYS,
            "descriptive_only": h2h_status == "neutral",
            "reason": h2h_reason,
        },
        "injuries": injuries_summary,
        "weather": weather_summary,
        "lineups": lineup_summary,
        "probability_integration": probability_integration,
        "blocked_reasons": blocked,
    }
    return candidate


def _select_public_candidates(
    candidates: Iterable[ChallengeCandidate],
    *,
    credible,
    max_candidates: int,
    basic_only: bool = False,
) -> list[ChallengeCandidate]:
    """Select quote-free, fixture-distinct and market-diverse candidates."""

    if (
        isinstance(max_candidates, bool)
        or not isinstance(max_candidates, int)
        or max_candidates < 1
    ):
        raise ValueError("max_candidates must be a positive integer")
    eligible = [
        candidate
        for candidate in candidates
        if credible(candidate)
        and market_is_basic_forecast(candidate.market_key) is basic_only
    ]
    eligible.sort(
        key=lambda candidate: (
            *(-value for value in candidate_selection_rank(candidate)),
            candidate.candidate_id,
        ),
    )
    selected: list[ChallengeCandidate] = []
    selected_fixtures: set[int] = set()
    selected_ids: set[str] = set()
    kind_counts: dict[str, int] = {}

    def add(
        candidate: ChallengeCandidate,
        *,
        enforce_kind_cap: bool = True,
    ) -> bool:
        if candidate.fixture_id in selected_fixtures:
            return False
        spec = MARKET_BY_KEY.get(candidate.market_key)
        kind = spec.kind if spec is not None else "other"
        if (
            enforce_kind_cap
            and kind_counts.get(kind, 0) >= MAX_PUBLIC_SELECTIONS_PER_KIND
        ):
            return False
        selected.append(candidate)
        selected_ids.add(candidate.candidate_id)
        selected_fixtures.add(candidate.fixture_id)
        kind_counts[kind] = kind_counts.get(kind, 0) + 1
        return True

    # The first three cards should explain different decisions rather than
    # repeating the same market family three times.
    featured_kinds: set[str] = set()
    for candidate in eligible:
        spec = MARKET_BY_KEY.get(candidate.market_key)
        kind = spec.kind if spec is not None else "other"
        if kind in featured_kinds:
            continue
        if add(candidate):
            featured_kinds.add(kind)
        if len(selected) >= min(3, max_candidates):
            break

    if len(selected) >= max_candidates:
        return selected
    for candidate in eligible:
        if candidate.candidate_id in selected_ids:
            continue
        add(candidate)
        if len(selected) >= max_candidates:
            break
    # Diversity is a presentation preference, never another hidden scarcity
    # gate. If only one or two useful market kinds are validated today, keep
    # filling with distinct fixtures instead of recreating the old three-card
    # ceiling.
    if len(selected) < max_candidates:
        for candidate in eligible:
            if candidate.candidate_id in selected_ids:
                continue
            add(candidate, enforce_kind_cap=False)
            if len(selected) >= max_candidates:
                break
    return selected


def select_shortlist(
    candidates: Iterable[ChallengeCandidate],
    max_candidates: int = 6,
) -> list[ChallengeCandidate]:
    """Select meaningful release-credible fixtures for the quote gate."""

    return _select_public_candidates(
        candidates,
        credible=candidate_is_credible,
        max_candidates=max_candidates,
    )


def select_forecast_shortlist(
    candidates: Iterable[ChallengeCandidate],
    max_candidates: int = 6,
) -> list[ChallengeCandidate]:
    """Select meaningful forecasts without implying tip eligibility."""

    return _select_public_candidates(
        candidates,
        credible=candidate_is_forecast_credible,
        max_candidates=max_candidates,
    )


def select_basis_forecasts(
    candidates: Iterable[ChallengeCandidate],
    max_candidates: int = 10,
) -> list[ChallengeCandidate]:
    """Keep broad model outputs for audit without promoting them as picks."""

    return _select_public_candidates(
        candidates,
        credible=candidate_is_forecast_credible,
        max_candidates=max_candidates,
        basic_only=True,
    )


def select_wettfinder_catalog(
    candidates: Iterable[ChallengeCandidate],
    max_candidates: Optional[int] = None,
    *,
    require_release: bool = False,
    max_per_fixture: Optional[int] = None,
    avoid_conflicts: bool = True,
) -> list[ChallengeCandidate]:
    """Select the normal consumer catalog without market-name scarcity gates.

    Unlike the challenge-mode shortlist, this Wettfinder path deliberately
    keeps multiple markets per fixture and never filters on
    ``market_is_basic_forecast``.  Model/context credibility remains mandatory;
    ``require_release=True`` additionally applies the strict release contract.
    A caller may cap processing volume and the number of markets per fixture,
    but both caps are applied only after the common evidence ranking and never
    by market type.  The fixture cap is applied before the global cap so one
    match cannot crowd every other match out of the catalog.  The display
    default omits mutually impossible same-match selections; the internal
    model/quote pool may opt out without changing model probabilities.
    """

    if not isinstance(require_release, bool):
        raise ValueError("require_release must be boolean")
    if not isinstance(avoid_conflicts, bool):
        raise ValueError("avoid_conflicts must be boolean")
    if max_candidates is not None and (
        isinstance(max_candidates, bool)
        or not isinstance(max_candidates, int)
        or max_candidates < 1
    ):
        raise ValueError("max_candidates must be a positive integer or None")
    if max_per_fixture is not None and (
        isinstance(max_per_fixture, bool)
        or not isinstance(max_per_fixture, int)
        or max_per_fixture < 1
    ):
        raise ValueError("max_per_fixture must be a positive integer or None")
    credible = (
        candidate_is_wettfinder_release_credible
        if require_release
        else candidate_is_forecast_credible
    )
    eligible = [candidate for candidate in candidates if credible(candidate)]
    eligible.sort(
        key=lambda candidate: (
            *(-value for value in candidate_selection_rank(candidate)),
            candidate.candidate_id,
        ),
    )
    if avoid_conflicts:
        compatible: list[ChallengeCandidate] = []
        fixture_markets: dict[int, list[str]] = {}
        for candidate in eligible:
            prior = fixture_markets.setdefault(candidate.fixture_id, [])
            if any(markets_mutually_exclusive(candidate.market_key, key) for key in prior):
                continue
            prior.append(candidate.market_key)
            compatible.append(candidate)
        eligible = compatible
    if max_per_fixture is not None:
        fixture_counts: dict[int, int] = {}
        capped: list[ChallengeCandidate] = []
        for candidate in eligible:
            count = fixture_counts.get(candidate.fixture_id, 0)
            if count >= max_per_fixture:
                continue
            fixture_counts[candidate.fixture_id] = count + 1
            capped.append(candidate)
        eligible = capped
    return eligible if max_candidates is None else eligible[:max_candidates]


def _candidate_model_contract_is_valid(candidate: ChallengeCandidate) -> bool:
    """Re-check every price-independent numerical and validation gate."""
    if not isinstance(candidate, ChallengeCandidate):
        return False
    if (
        not isinstance(candidate.blocked_reasons, list)
        or candidate.blocked_reasons
    ):
        return False
    if not _credible_validation(candidate.validation):
        return False
    integer_values = (
        candidate.fixture_id,
        candidate.league_id,
        candidate.home_team_id,
        candidate.away_team_id,
    )
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value <= 0
        for value in integer_values
    ):
        return False
    if candidate.home_team_id == candidate.away_team_id:
        return False
    if candidate.market_key not in MARKET_BY_KEY:
        return False
    numeric_values = (
        candidate.probability,
        candidate.conservative_probability,
        candidate.probability_haircut_pp,
        candidate.model_price,
        candidate.evidence_score,
        candidate.model_spread_pp,
        candidate.expected_home_goals,
        candidate.expected_away_goals,
    )
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        for value in numeric_values
    ):
        return False
    if not (
        0.0 < candidate.conservative_probability <= candidate.probability <= 1.0
        and 0.0 <= candidate.probability_haircut_pp <= 20.0
        and 72.0 <= candidate.evidence_score <= 100.0
        and 0.0 <= candidate.model_spread_pp <= 12.0
        and 0.0 <= candidate.expected_home_goals <= 8.0
        and 0.0 <= candidate.expected_away_goals <= 8.0
    ):
        return False
    expected_price = 1.0 / candidate.conservative_probability
    if not math.isclose(candidate.model_price, expected_price, rel_tol=0.0, abs_tol=0.001):
        return False
    national = candidate.model_scope == MODEL_SCOPE_SENIOR_NATIONAL
    for samples, minimum in (
        (candidate.venue_samples, 0 if national else MIN_VENUE_MATCHES),
        (candidate.form_samples, MIN_FORM_MATCHES),
        (candidate.national_samples, MIN_FORM_MATCHES if national else 0),
    ):
        if (
            not isinstance(samples, tuple)
            or len(samples) != 2
            or any(
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < minimum
                for value in samples
            )
        ):
            return False
    return True


def candidate_is_forecast_credible(candidate: ChallengeCandidate) -> bool:
    """Accept a cleared model forecast without promoting it to a real tip.

    A provisional UEFA forecast has passed the conservative validation maps
    of both teams' domestic source leagues.  It remains outside the release
    contract until the cross-competition transfer itself has been validated.
    """
    if not _candidate_model_contract_is_valid(candidate):
        return False
    if candidate.model_scope not in {
        MODEL_SCOPE_SAME_COMPETITION,
        MODEL_SCOPE_SENIOR_NATIONAL,
        MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST,
    }:
        return False
    if not isinstance(candidate.context, dict):
        return False
    forecast_passed = candidate.context.get(
        "forecast_passed",
        candidate.context.get("passed"),
    )
    if forecast_passed is not True:
        return False
    model_transfer = candidate.context.get("model_transfer")
    if candidate.model_scope in {
        MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST,
        MODEL_SCOPE_SENIOR_NATIONAL,
    }:
        if (
            not isinstance(model_transfer, dict)
            or model_transfer.get("status") != "provisional"
            or candidate.context.get("release_eligible") is not False
        ):
            return False
    elif (
        isinstance(model_transfer, dict)
        and model_transfer.get("status") != "passed"
    ):
        return False
    context_blocked = candidate.context.get("blocked_reasons", [])
    if not isinstance(context_blocked, list) or context_blocked:
        return False
    for section in ("model_transfer", "h2h", "injuries", "weather", "lineups"):
        details = candidate.context.get(section)
        if isinstance(details, dict) and details.get("status") == "blocked":
            return False
    lineups = candidate.context.get("lineups")
    if (
        isinstance(lineups, dict)
        and lineups.get("required") is True
        and lineups.get("status") != "passed"
    ):
        return False
    return True


def candidate_is_credible(candidate: ChallengeCandidate) -> bool:
    """Re-check the 15K corridor even for a normal-finder source candidate."""
    return (
        candidate_is_wettfinder_release_credible(candidate)
        and 0.58 <= candidate.probability <= 0.92
        and (
            candidate.conservative_probability >= 0.55
            or math.isclose(
                candidate.conservative_probability, 0.55,
                rel_tol=0.0, abs_tol=1e-12,
            )
        )
    )


def candidate_is_15k_model_eligible(candidate: ChallengeCandidate) -> bool:
    """Validate the 15K model without requiring pre-match lineup coverage.

    A known context veto still excludes the selection. Missing lineups, injury
    coverage or weather do not change the model probability or erase a
    statistically validated forecast from the user's model-only selection.
    """
    return (
        candidate_is_forecast_credible(candidate)
        and candidate.prediction_version == CHALLENGE_PREDICTION_VERSION
        and candidate.validation is not None
        and candidate.validation.prediction_version == CHALLENGE_PREDICTION_VERSION
        and _credible_statistical_release_validation(candidate.validation)
        and candidate.model_scope == MODEL_SCOPE_SAME_COMPETITION
        and 0.58 <= candidate.probability <= 0.92
        and (
            candidate.conservative_probability >= 0.55
            or math.isclose(
                candidate.conservative_probability, 0.55,
                rel_tol=0.0, abs_tol=1e-12,
            )
        )
    )


def context_release_eligible(context: object) -> bool:
    """Release context under the active price policy.

    Until 22.10.2026 a public release needed the complete release context
    (confirmed line-ups of both teams, modelled injury impact). Since the
    owner decision of 23.10.2026 (docs/audits/2026-10-23-preisregel-1-20.md)
    the default ``floor`` policy needs the validated model transfer and a passed
    context check; line-ups and injury impact stay informative, because the
    daily scan runs hours before kick-off. ``BETBOY_PRICE_POLICY=gate`` keeps
    the old requirement.
    """
    if not isinstance(context, dict):
        return False
    from market_consensus import floor_only_pricing
    if floor_only_pricing():
        if context.get("passed") is not True:
            return False
        flag = context.get("release_eligible_without_lineups")
        if isinstance(flag, bool):
            return flag
        transfer = context.get("model_transfer")
        return isinstance(transfer, dict) and transfer.get("status") == "passed"
    return (
        context.get("release_context_complete") is True
        and context.get("release_eligible") is True
    )


def hypothesis_count_is_catalog_multiple(value: object) -> bool:
    """A validation family is the market catalog or a whole multiple (cross-league FDR)."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= len(MARKET_SPECS)
        and value % len(MARKET_SPECS) == 0
    )


def candidate_is_wettfinder_release_credible(
    candidate: ChallengeCandidate,
) -> bool:
    """Strict model/context release without the separate 15K ticket corridor."""
    return (
        candidate_is_forecast_credible(candidate)
        and candidate.prediction_version == CHALLENGE_PREDICTION_VERSION
        and candidate.validation is not None
        and candidate.validation.prediction_version == CHALLENGE_PREDICTION_VERSION
        and _credible_statistical_release_validation(candidate.validation)
        and candidate.model_scope == MODEL_SCOPE_SAME_COMPETITION
        and isinstance(candidate.context, dict)
        and candidate.context.get("passed") is True
        and context_release_eligible(candidate.context)
    )


def _future_candidate(candidate: ChallengeCandidate, now: datetime) -> bool:
    kickoff = _parse_kickoff(candidate.kickoff)
    return kickoff is not None and kickoff > now


def _independent_fixture_set(candidates: Iterable[ChallengeCandidate]) -> bool:
    """Reject repeated fixtures or teams inside one accumulator."""
    items = tuple(candidates)
    if len({candidate.fixture_id for candidate in items}) != len(items):
        return False
    team_ids = [
        team_id
        for candidate in items
        for team_id in (candidate.home_team_id, candidate.away_team_id)
    ]
    return len(set(team_ids)) == len(team_ids)


def ticket_dependency_factor(
    candidates: Iterable[ChallengeCandidate],
) -> float:
    """Policy haircut for shared model risk across accumulator legs."""
    items = tuple(candidates)
    if not items:
        raise ValueError("A ticket needs at least one candidate")
    same_league_pairs = sum(
        1
        for first, second in combinations(items, 2)
        if first.league_id == second.league_id
    )
    return (
        CROSS_LEG_MODEL_FACTOR ** max(0, len(items) - 1)
        * SAME_LEAGUE_MODEL_FACTOR ** same_league_pairs
    )


def dependence_floor_probability(
    candidates: Iterable[ChallengeCandidate],
) -> float:
    """Frechet lower bound using only conservative marginal probabilities."""
    items = tuple(candidates)
    if not items:
        raise ValueError("A ticket needs at least one candidate")
    return max(
        0.0,
        sum(candidate.conservative_probability for candidate in items)
        - (len(items) - 1),
    )


def ticket_stress_probability(ticket: QuotedTicket) -> float:
    """Return the release/stake probability under the dependence stress rule.

    A single leg has no cross-leg dependence uncertainty and therefore keeps
    its existing joint probability.  Multi-leg tickets use the Fréchet lower
    bound that is persisted with the ticket.
    """

    if not isinstance(ticket, QuotedTicket) or not ticket.legs:
        raise ValueError("A quoted ticket with at least one leg is required")
    raw_probability = (
        ticket.dependence_floor_probability
        if len(ticket.legs) > 1
        else ticket.joint_probability
    )
    probability = _finite_nonnegative(raw_probability)
    if probability is None or probability > 1.0:
        raise ValueError("Ticket stress probability must be between zero and one")
    return probability


def select_model_ticket(
    candidates: Iterable[ChallengeCandidate],
    odds_min: float = TARGET_ODDS_MIN,
    odds_max: float = TARGET_ODDS_MAX,
    *,
    now: Optional[datetime] = None,
) -> tuple[ChallengeCandidate, ...]:
    """Choose a quote-free preview using conservative model prices only."""
    try:
        odds_min = validate_decimal_odds(odds_min)
        odds_max = validate_decimal_odds(odds_max)
    except BettingMathError as exc:
        raise ValueError("Odds corridor must contain valid decimal odds") from exc
    if odds_min > odds_max:
        raise ValueError("Odds corridor minimum must not exceed its maximum")
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)
    board = [
        candidate for candidate in candidates
        if candidate_is_credible(candidate) and _future_candidate(candidate, now_utc)
    ]
    options: list[tuple[float, float, int, tuple[ChallengeCandidate, ...]]] = []
    for size in range(1, MAX_TICKET_LEGS + 1):
        for legs in combinations(board, size):
            if not _independent_fixture_set(legs):
                continue
            dependency_factor = ticket_dependency_factor(legs)
            joint = (
                math.prod(leg.conservative_probability for leg in legs)
                * dependency_factor
            )
            stress_probability = (
                dependence_floor_probability(legs)
                if len(legs) > 1
                else joint
            )
            minimum_total = minimum_acceptable_odds(
                stress_probability * 100.0,
                minimum_expected_roi_percent=MIN_LEG_EXPECTED_ROI * 100.0,
            )
            if (
                minimum_total is None
                or not odds_min <= minimum_total <= odds_max
            ):
                continue
            average_evidence = _mean(leg.evidence_score for leg in legs)
            options.append((joint, average_evidence, -size, legs))
    if not options:
        return ()
    return max(options, key=lambda item: item[:3])[3]


def select_quoted_ticket(
    candidates: Iterable[ChallengeCandidate],
    odds_by_candidate: dict[str, float],
    *,
    quote_observation_ids: Optional[dict[str, int]] = None,
    quote_metadata_by_candidate: Optional[dict[str, dict[str, Any]]] = None,
    odds_min: float = TARGET_ODDS_MIN,
    odds_max: float = TARGET_ODDS_MAX,
    minimum_ticket_roi: float = MIN_LEG_EXPECTED_ROI,
    minimum_leg_roi: float = MIN_LEG_EXPECTED_ROI,
    now: Optional[datetime] = None,
    allow_user_model_context: bool = False,
) -> Optional[QuotedTicket]:
    """Return the strongest valid 1-3 leg ticket after a price observation."""
    try:
        odds_min = validate_decimal_odds(odds_min)
        odds_max = validate_decimal_odds(odds_max)
    except BettingMathError as exc:
        raise ValueError("Odds corridor must contain valid decimal odds") from exc
    if odds_min > odds_max:
        raise ValueError("Odds corridor minimum must not exceed its maximum")
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)
    if (
        isinstance(minimum_ticket_roi, bool)
        or isinstance(minimum_leg_roi, bool)
        or not isinstance(minimum_ticket_roi, (int, float))
        or not isinstance(minimum_leg_roi, (int, float))
        or not math.isfinite(float(minimum_ticket_roi))
        or not math.isfinite(float(minimum_leg_roi))
        or minimum_ticket_roi < 0.0
        or minimum_leg_roi < 0.0
    ):
        raise ValueError("ROI thresholds must be finite and non-negative")
    observation_ids = quote_observation_ids or {}
    if not isinstance(observation_ids, dict):
        raise ValueError("quote_observation_ids must be a mapping")
    quote_metadata = quote_metadata_by_candidate or {}
    if not isinstance(quote_metadata, dict):
        raise ValueError("quote_metadata_by_candidate must be a mapping")
    priced: list[
        tuple[
            ChallengeCandidate,
            float,
            float,
            Optional[int],
            str,
            Optional[str],
            Optional[str],
            int,
            Optional[float],
            Optional[float],
        ]
    ] = []
    for candidate in candidates:
        candidate_metadata = quote_metadata.get(candidate.candidate_id) or {}
        user_model_context = (
            allow_user_model_context
            and isinstance(candidate_metadata, dict)
            and candidate_metadata.get("source") == USER_RECORDED_QUOTE_SOURCE
        )
        credible = (
            candidate_is_15k_model_eligible(candidate)
            if user_model_context else candidate_is_credible(candidate)
        )
        if not credible or not _future_candidate(candidate, now_utc):
            continue
        raw_odds = odds_by_candidate.get(candidate.candidate_id)
        if raw_odds in (None, 0, 0.0):
            continue
        try:
            odds = validate_decimal_odds(raw_odds)
            if odds + 1e-9 < MIN_CHALLENGE_LEG_ODDS:
                continue
            metrics = evaluate_market_price(
                candidate.conservative_probability * 100.0,
                odds,
                probability_haircut=0.0,
                kelly_fraction=0.25,
                kelly_cap=KELLY_REFERENCE_CAP,
            )
        except BettingMathError:
            continue
        if metrics.risk_adjusted_expected_roi < minimum_leg_roi * 100.0:
            continue
        observation_id = observation_ids.get(candidate.candidate_id)
        if observation_id is not None and (
            isinstance(observation_id, bool)
            or not isinstance(observation_id, int)
            or observation_id <= 0
        ):
            raise ValueError("quote observation IDs must be positive integers")
        metadata = quote_metadata.get(candidate.candidate_id) or {}
        if not isinstance(metadata, dict):
            raise ValueError("quote metadata entries must be mappings")
        quote_source = str(metadata.get("source") or "N1Bet").strip()
        quoted_at = (
            str(metadata.get("quoted_at")).strip()
            if metadata.get("quoted_at")
            else None
        )
        fetched_at = (
            str(metadata.get("fetched_at")).strip()
            if metadata.get("fetched_at")
            else None
        )
        bookmaker_count = metadata.get("bookmaker_count", 1)
        if (
            not quote_source
            or isinstance(bookmaker_count, bool)
            or not isinstance(bookmaker_count, int)
            or bookmaker_count <= 0
        ):
            raise ValueError("quote metadata is invalid")
        try:
            quote_low = (
                validate_decimal_odds(metadata.get("quote_low"))
                if metadata.get("quote_low") is not None
                else None
            )
            quote_high = (
                validate_decimal_odds(metadata.get("quote_high"))
                if metadata.get("quote_high") is not None
                else None
            )
        except BettingMathError as exc:
            raise ValueError("quote metadata range is invalid") from exc
        if (
            quote_low is not None
            and quote_high is not None
            and not quote_low <= odds <= quote_high
        ):
            raise ValueError("ticket odds must lie inside the quoted market range")
        # For multi-bookmaker tickets ``quote_low`` is persisted as the actual
        # executable reference price. The synthetic lower quartile remains a
        # consensus gate only and must never become a ticket leg price.
        reference_odds = (
            odds
            if quote_low is not None and quote_high is not None
            else quote_low
        )
        priced.append(
            (
                candidate,
                odds,
                metrics.risk_adjusted_expected_roi / 100.0,
                observation_id,
                quote_source,
                quoted_at,
                fetched_at,
                bookmaker_count,
                reference_odds,
                quote_high,
            )
        )

    options: list[QuotedTicket] = []
    for size in range(1, MAX_TICKET_LEGS + 1):
        for entries in combinations(priced, size):
            candidates_in_ticket = tuple(entry[0] for entry in entries)
            if not _independent_fixture_set(candidates_in_ticket):
                continue
            total_odds_decimal = exact_odds_product(entry[1] for entry in entries)
            if not Decimal(str(odds_min)) <= total_odds_decimal <= Decimal(str(odds_max)):
                continue
            total_odds = float(total_odds_decimal)
            dependency_factor = ticket_dependency_factor(candidates_in_ticket)
            joint_probability = (
                math.prod(
                    candidate.conservative_probability for candidate in candidates_in_ticket
                )
                * dependency_factor
            )
            expected_roi = joint_probability * total_odds - 1.0
            if expected_roi < minimum_ticket_roi:
                continue
            stress_probability = (
                dependence_floor_probability(candidates_in_ticket)
                if len(candidates_in_ticket) > 1
                else joint_probability
            )
            stress_expected_roi = stress_probability * total_odds - 1.0
            if stress_expected_roi < minimum_ticket_roi:
                continue
            metrics = evaluate_market_price(
                stress_probability * 100.0,
                total_odds,
                probability_haircut=0.0,
                kelly_fraction=0.25,
                kelly_cap=KELLY_REFERENCE_CAP,
            )
            legs = tuple(
                QuotedLeg(
                    candidate=entry[0],
                    odds=entry[1],
                    expected_roi=entry[2],
                    quote_observation_id=entry[3],
                    quote_source=entry[4],
                    quoted_at=entry[5],
                    fetched_at=entry[6],
                    bookmaker_count=entry[7],
                    quote_low=entry[8],
                    quote_high=entry[9],
                )
                for entry in entries
            )
            options.append(
                QuotedTicket(
                    legs=legs,
                    total_odds=round(total_odds, 4),
                    joint_probability=round(joint_probability, 6),
                    expected_roi=round(expected_roi, 6),
                    stake_fraction=round(metrics.kelly_fraction, 6),
                    model_dependency_factor=round(dependency_factor, 6),
                    dependence_floor_probability=round(
                        dependence_floor_probability(candidates_in_ticket),
                        6,
                    ),
                )
            )
    if not options:
        return None
    return max(
        options,
        key=lambda ticket: (
            ticket.joint_probability,
            ticket.expected_roi,
            -len(ticket.legs),
        ),
    )


def _stake_fraction(value: Any, label: str) -> float:
    fraction = _finite_nonnegative(value)
    if (
        fraction is None
        or fraction < MIN_CHALLENGE_STAKE_FRACTION
        or fraction > MAX_CHALLENGE_STAKE_FRACTION
    ):
        raise ValueError(f"{label} must be between 5% and 25%")
    return fraction


def ticket_stake(
    ticket: QuotedTicket,
    available_balance: float,
    challenge_fraction: float = DEFAULT_CHALLENGE_STAKE_FRACTION,
) -> float:
    """Return the risk-managed, log-positive stake recommendation.

    The configured challenge fraction is an upper exposure limit, never an
    instruction to use more than quarter-Kelly or the 5% single-ticket cap.
    """
    balance = _finite_nonnegative(available_balance)
    if balance is None:
        raise ValueError("Available balance must be finite and non-negative")
    configured_cap = challenge_stake_cap(balance, challenge_fraction)
    risk_cap = risk_managed_ticket_stake(ticket, balance)
    stake = min(configured_cap, risk_cap)
    if balance <= 0.0 or stake <= 0.0:
        return 0.0
    if not ticket_stake_passes_log_growth_gate(ticket, stake / balance):
        return 0.0
    return stake


def challenge_stake_cap(
    available_balance: float,
    challenge_fraction: float = DEFAULT_CHALLENGE_STAKE_FRACTION,
) -> float:
    """Return the configured bankroll cap, rounded down exactly like the ledger."""
    balance = _finite_nonnegative(available_balance)
    if balance is None:
        raise ValueError("Available balance must be finite and non-negative")
    fraction = _stake_fraction(challenge_fraction, "Challenge stake fraction")
    stake = min(
        Decimal(str(balance)),
        Decimal(str(balance)) * Decimal(str(fraction)),
    )
    return float(
        stake.quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
    )


def _ticket_kelly_fraction_for_price(
    ticket: QuotedTicket,
    decimal_odds: float,
) -> float:
    """Recalculate quarter-Kelly from the stressed probability and price."""

    probability = ticket_stress_probability(ticket)
    try:
        metrics = evaluate_market_price(
            probability * 100.0,
            decimal_odds,
            probability_haircut=0.0,
            kelly_fraction=0.25,
            kelly_cap=KELLY_REFERENCE_CAP,
        )
    except BettingMathError as exc:
        raise ValueError("Ticket probability and odds are invalid") from exc
    return metrics.kelly_fraction


def kelly_reference_stake(ticket: QuotedTicket, available_balance: float) -> float:
    """Return stressed quarter-Kelly as a comparison value."""

    balance = _finite_nonnegative(available_balance)
    if balance is None:
        raise ValueError("Available balance must be finite and non-negative")
    fraction = _ticket_kelly_fraction_for_price(ticket, ticket.total_odds)
    return float(
        Decimal(str(balance * fraction)).quantize(
            Decimal("0.01"),
            rounding=ROUND_FLOOR,
        )
    )


def risk_managed_ticket_stake(
    ticket: QuotedTicket,
    available_balance: float,
    *,
    decimal_odds: Optional[float] = None,
) -> float:
    """Return price-current stressed quarter-Kelly with a 5% hard cap."""

    balance = _finite_nonnegative(available_balance)
    if balance is None:
        raise ValueError("Available balance must be finite and non-negative")
    price = ticket.total_odds if decimal_odds is None else decimal_odds
    fraction = _ticket_kelly_fraction_for_price(ticket, price)
    fraction = min(fraction, MAX_RISK_MANAGED_STAKE_FRACTION)
    return float(
        Decimal(str(balance * fraction)).quantize(
            Decimal("0.01"),
            rounding=ROUND_FLOOR,
        )
    )


def expected_log_growth(
    ticket: QuotedTicket,
    stake_fraction: float,
) -> float:
    """Expected log-bankroll growth for one repeated ticket policy."""
    return expected_log_growth_for_price(
        ticket_stress_probability(ticket),
        ticket.total_odds,
        stake_fraction,
    )


def expected_log_growth_for_price(
    probability: float,
    decimal_odds: float,
    stake_fraction: float,
) -> float:
    """Expected log growth for an explicitly supplied probability and price."""
    fraction = _finite_nonnegative(stake_fraction)
    if fraction is None or fraction >= 1.0:
        raise ValueError("Stake fraction must be finite and below 100%")
    chance = _finite_nonnegative(probability)
    try:
        odds = validate_decimal_odds(decimal_odds)
    except BettingMathError as exc:
        raise ValueError("Ticket probability and odds are invalid") from exc
    if chance is None or chance > 1.0:
        raise ValueError("Ticket probability and odds are invalid")
    if fraction == 0.0:
        return 0.0
    win_multiplier = 1.0 + fraction * (odds - 1.0)
    loss_multiplier = 1.0 - fraction
    return (
        chance * math.log(win_multiplier)
        + (1.0 - chance) * math.log(loss_multiplier)
    )


def ticket_stake_passes_log_growth_gate(
    ticket: QuotedTicket,
    stake_fraction: float,
    *,
    decimal_odds: Optional[float] = None,
) -> bool:
    """Return whether a proposed bankroll fraction has positive log growth.

    This small, side-effect-free predicate is suitable for both UI and
    persistence/service boundaries. Invalid or zero fractions fail closed.
    """
    try:
        growth = (
            expected_log_growth(ticket, stake_fraction)
            if decimal_odds is None
            else expected_log_growth_for_price(
                ticket_stress_probability(ticket),
                decimal_odds,
                stake_fraction,
            )
        )
        return growth > 1e-12
    except (TypeError, ValueError, OverflowError):
        return False


def consecutive_wins_to_target(
    current_balance: float,
    target_balance: float,
    decimal_odds: float,
    challenge_fraction: float,
) -> Optional[int]:
    """Return loss-free wins needed when the same bankroll fraction is rolled over."""
    current = _finite_nonnegative(current_balance)
    target = _finite_nonnegative(target_balance)
    if current is None or target is None:
        raise ValueError("Balances must be finite and non-negative")
    if current >= target:
        return 0
    if current <= 0.0:
        return None
    try:
        odds = validate_decimal_odds(decimal_odds)
    except BettingMathError as exc:
        raise ValueError("Decimal odds must be greater than 1") from exc
    fraction = _finite_nonnegative(challenge_fraction)
    if (
        fraction is None
        or fraction <= 0.0
        or fraction > MAX_CHALLENGE_STAKE_FRACTION
    ):
        raise ValueError("Challenge stake fraction must be above 0% and at most 25%")
    win_multiplier = 1.0 + fraction * (odds - 1.0)
    raw_steps = math.log(target / current) / math.log(win_multiplier)
    return max(1, math.ceil(raw_steps - 1e-12))


__all__ = [
    "CHALLENGE_MODEL_CONTRACT_SIGNATURE",
    "CHALLENGE_PREDICTION_VERSION",
    "GOAL_MODEL_LEGACY",
    "GOAL_MODEL_FORM_STRENGTH",
    "PRODUCTION_GOAL_MODEL",
    "LEGACY_PREDICTION_VERSION",
    "GOAL_MODEL_SHADOW_CANDIDATE",
    "GOAL_MODELS",
    "goal_model_for_prediction_version",
    "model_contract_signature_for_goal_model",
    "prediction_version_for_goal_model",
    "context_release_eligible",
    "hypothesis_count_is_catalog_multiple",
    "CANDIDATE_PROFILE_CHALLENGE",
    "CANDIDATE_PROFILE_WETTFINDER",
    "ChallengeCandidate",
    "COMPOUND_GOAL_MARKET_SPECS",
    "CROSS_LEG_MODEL_FACTOR",
    "DEFAULT_CHALLENGE_STAKE_FRACTION",
    "KELLY_REFERENCE_CAP",
    "MAX_RISK_MANAGED_STAKE_FRACTION",
    "MARKET_BY_KEY",
    "MARKET_SPECS",
    "MAX_CHALLENGE_STAKE_FRACTION",
    "MAX_TICKET_LEGS",
    "MIN_CHALLENGE_STAKE_FRACTION",
    "MIN_RELATIVE_BRIER_IMPROVEMENT",
    "MODEL_SCOPE_CROSS_COMPETITION_PROVISIONAL_FORECAST",
    "MODEL_SCOPE_CROSS_COMPETITION_UNVALIDATED",
    "MODEL_SCOPE_SAME_COMPETITION",
    "QuotedTicket",
    "SAME_LEAGUE_MODEL_FACTOR",
    "SUPPLEMENTAL_MARKET_BY_KEY",
    "SUPPLEMENTAL_MARKET_SPECS",
    "TARGET_BALANCE",
    "TARGET_ODDS_MAX",
    "TARGET_ODDS_MIN",
    "USER_RECORDED_QUOTE_SOURCE",
    "UNVALIDATED_TRANSFER_REASON",
    "VALIDATION_FDR_ALPHA",
    "ValidationMetrics",
    "apply_candidate_context",
    "build_fixture_candidates",
    "build_market_model_artifact",
    "candidate_is_forecast_credible",
    "candidate_is_15k_model_eligible",
    "candidate_is_credible",
    "candidate_is_wettfinder_release_credible",
    "candidate_context_summary",
    "candidate_model_utility",
    "candidate_selection_rank",
    "challenge_stake_cap",
    "consecutive_wins_to_target",
    "dependence_floor_probability",
    "expected_log_growth",
    "expected_log_growth_for_price",
    "fixture_market_probabilities",
    "market_outcome",
    "markets_mutually_exclusive",
    "market_is_basic_forecast",
    "market_probability",
    "market_spec_for_projection",
    "score_matrix",
    "select_model_ticket",
    "select_quoted_ticket",
    "select_shortlist",
    "kelly_reference_stake",
    "risk_managed_ticket_stake",
    "select_forecast_shortlist",
    "select_basis_forecasts",
    "select_wettfinder_catalog",
    "supplemental_goal_probabilities",
    "ticket_stake",
    "ticket_stake_passes_log_growth_gate",
    "ticket_stress_probability",
    "ticket_dependency_factor",
    "validate_league_markets",
]
