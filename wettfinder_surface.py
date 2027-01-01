"""Pure, price-neutral presentation data for the Wettfinder V2 surface.

This module deliberately owns no Streamlit state and does not evaluate a bet.
It turns loader-approved model rows and an already exact-bound consensus quote
into safe consumer-facing data. The user floor excludes known offers below
1.20 after coherence; price never changes model probability or ranks survivors.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from html import escape
import math
import re
from typing import Iterable, Mapping, Optional
import unicodedata
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from bet_finder_ui import (
    ReferencePriceEvaluation,
    _consumer_market_identity,
    consumer_fixture_label,
)
from challenge_engine import MARKET_BY_KEY
from ev_signal_sources import ModelSignal
from daily3_comparison import Comparison, football_form_comparison
from forecast_analysis import build_forecast_analysis, forecast_highlight_reason, format_model_clock
from forecast_compact import CompactAnalysis, build_compact_analysis, football_double_chance_name, render_compact_analysis_html
from forecast_selection import (double_chance_supports_lead, select_consumer_forecasts,
                                select_event_leads, unvalidated_football_transfer, validated_selection_rank)
from tip_display_order import START_TIME, ordered_event_rows
from match_stakes import signal_stakes, volleyball_stakes
from forecast_price_checks import has_current_price_check
from quote_publication import publication_quote
from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS
from market_consensus import (
    FLOOR_BASIS_MODEL,
    MarketConsensus,
    ReferencePriceStatus,
    floor_only_pricing,
    floor_price_status,
    quote_matches_candidate,
    quote_below_publication_floor,
    observed_consensus,
    wettfinder_consensus,
    wettfinder_reference_price_status,
)
from multi_sport_recommendations import RecommendationCandidate
from selection_coherence import consumer_event_identity


_ALL_SPORT_FILTERS = {"", "alle", "all"}
_ZURICH_TZ = ZoneInfo("Europe/Zurich")
_ALL_WETTFINDER_FAMILIES = "Alle Wettarten"
_OTHER_WETTFINDER_FAMILIES = "Weitere Wettarten"
_WETTFINDER_FAMILY_KINDS = {
    "Sieger & Ergebnis": ("result", "H2H"),
    "Doppelte Chance": ("double_chance",),
    "Tore Über/Unter": ("total", "team_total"),
    "Torbereiche": ("total_range", "team_range"),
    "Beide treffen": ("btts",),
    "Ecken": ("corner_total", "team_corners"),
    "Karten": ("yellow_total", "team_yellow"),
    "Kombimärkte": ("result_total", "mixed_or"),
}
_STANDARD_MARKET_FAMILIES = (
    _ALL_WETTFINDER_FAMILIES, *_WETTFINDER_FAMILY_KINDS, _OTHER_WETTFINDER_FAMILIES,
)
_VOLLEYBALL_FAMILIES = {
    "VOLLEYBALL_WINNER": "Sieger & Ergebnis",
    "VOLLEYBALL_FIRST_SET": "Sieger 1. Satz",
    "VOLLEYBALL_SET_HANDICAP": "Satzhandicap",
    "VOLLEYBALL_TOTAL_SETS": "Sätze Über/Unter",
}
_HANDBALL_LINES = {
    "HANDBALL_HANDICAP": "Handicap",
    "HANDBALL_HOME_TOTAL": "Teamtore",
    "HANDBALL_AWAY_TOTAL": "Teamtore",
}
_NHL_LINES = {
    "NHL_HOME": "Teamtore", "NHL_AWAY": "Teamtore", "NHL_TOTAL": "Gesamttore",
    "NHL_HANDICAP": "Handicap", "NHL_BOTH": "Beide Teams 2+", "NHL_DOUBLE": "Doppelte Chance",
}
WETTFINDER_MARKET_FAMILIES = tuple(dict.fromkeys((
    *_STANDARD_MARKET_FAMILIES, *_VOLLEYBALL_FAMILIES.values(), *_HANDBALL_LINES.values(), *_NHL_LINES.values())))
_WETTFINDER_KIND_FAMILY = {
    kind: family for family, kinds in _WETTFINDER_FAMILY_KINDS.items() for kind in kinds
}


@dataclass(frozen=True)
class WettfinderCard:
    """One immutable, display-ready model forecast."""

    key: str
    sport: str
    scheduled_start_label: str
    event_label: str
    market: str
    selection: str
    model_probability: float
    cautious_probability: Optional[float]
    value_threshold: Optional[float]
    observed_odds: Optional[float]
    bookmaker: Optional[str]
    price_code: str
    price_label: str
    price_tone: str
    evidence_label: str
    evidence_tone: str
    context_label: str
    detail: str
    confirmed_tip: bool
    reference_quote: Optional[MarketConsensus]
    manual_quote_key: str
    can_check_manual_quote: bool = True
    market_key: Optional[str] = None
    analysis_basis: str = ""
    analysis_caution: str = ""
    analysis_samples: str = ""
    # Original event binding, never reconstructed from a formatted display date
    # or a bookmaker quote. Shared coherence runs before sections/pagination.
    fixture_id: Optional[int] = None
    fixture_source: Optional[str] = None
    provider_event_id: Optional[str] = None
    scheduled_start: Optional[str] = None
    home_team: Optional[str] = None
    away_team: Optional[str] = None
    home_team_id: Optional[int] = None
    away_team_id: Optional[int] = None
    competitor_a: Optional[str] = None
    competitor_b: Optional[str] = None
    selected_competitor: Optional[str] = None
    competitor_a_id: Optional[str] = None
    competitor_b_id: Optional[str] = None
    modeled_at: Optional[str] = None
    input_cutoff_at: Optional[str] = None
    model_version: Optional[str] = None
    policy_version: Optional[str] = None
    model_scope: Optional[str] = None
    # Model evidence/clocks qualify direction independently of TOP context admission.
    model_eligible: bool = False
    highlight_eligible: bool = False
    # Admission only after price-blind whole-pool direction selection.
    price_check_completed: bool = False
    highlight_reason: str = "Modellgrundlagen nicht geprüft"
    analysis_data_age: str = ""
    compact_analysis: Optional[CompactAnalysis] = None
    # Separate from evidence qualification: coherence must still choose the
    # model's modal direction before any presentation-interest comparison.
    highlight_comparison: Optional[Comparison] = None
    quote_floor_excluded: bool = False
    # Optional presentation-only raster assets. Attached after model/price
    # selection; the builder never resolves images or performs network calls.
    home_image: Optional[str] = None
    away_image: Optional[str] = None
    home_image_credit: Optional[str] = None
    away_image_credit: Optional[str] = None
    home_image_source: Optional[str] = None
    away_image_source: Optional[str] = None
    home_image_crop: Optional[tuple[float, float, float]] = None
    away_image_crop: Optional[tuple[float, float, float]] = None
    # Human-readable aliases only; all native model and quote identities stay intact.
    display_home_name: Optional[str] = None
    display_away_name: Optional[str] = None
    display_selection: Optional[str] = None
    selection_rank: Optional[tuple[float, ...]] = None
    competition: Optional[str] = None
    display_only: bool = False
    next_day_preview: bool = False
    result_probabilities: tuple[float, float, float] | None = None
    stakes: tuple[str, ...] = ()
    # Only for model cards. None means an alternative, not an automatic lead.
    volleyball_priority: int | None = None
    statistically_verified: bool = False
    nhl_underdog: bool = False  # presentation only, never a lead or a tip receipt

    def __post_init__(self):
        object.__setattr__(self, 'selection_rank', validated_selection_rank(self.selection_rank))

    @property
    def unvalidated_league_transfer(self) -> bool:
        return unvalidated_football_transfer(self)

    @property
    def public_event_label(self) -> str:
        if (self.competitor_a and self.competitor_b
                and self.event_label == f'{self.competitor_a} vs {self.competitor_b}'):
            return f'{self.display_home_name or self.competitor_a} vs {self.display_away_name or self.competitor_b}'
        return self.event_label


@dataclass(frozen=True)
class WettfinderFixtureGroup:
    """Selections for one sport-specific event identity."""

    fixture_identity: str
    label: str
    cards: tuple[WettfinderCard, ...]
    # Original price-blind primary, even when its offer cannot be published.
    lead: Optional[WettfinderCard] = None
    # Best same-revision ranked market in the already coherent offered pool.
    # This never replaces the original lead in stored catalog metadata.
    visible_lead: Optional[WettfinderCard] = None

    @property
    def comparison_only(self) -> bool:
        # A filtered-out main market is not evidence for a different revision.
        if self.lead is not None and self.lead.unvalidated_league_transfer:
            return True
        return self.visible_lead is None and any(card.unvalidated_league_transfer for card in self.cards)


@dataclass(frozen=True)
class WettfinderReleaseOverlay:
    """A strict decision bound to one persisted model and execution quote."""

    signal_key: str
    quote_candidate_id: str
    quote_market_key: str
    status: str
    quoted_odds: float
    quote_source: str
    bookmaker_id: str
    observed_at: str

    def __post_init__(self) -> None:
        if not all(
            str(value or "").strip()
            for value in (
                self.signal_key,
                self.quote_candidate_id,
                self.quote_market_key,
                self.status,
                self.quote_source,
                self.bookmaker_id,
                self.observed_at,
            )
        ):
            raise ValueError("release overlay identity is required")
        if (
            isinstance(self.quoted_odds, bool)
            or not isinstance(self.quoted_odds, (int, float))
            or not math.isfinite(float(self.quoted_odds))
            or float(self.quoted_odds) <= 1.0
        ):
            raise ValueError("release overlay odds are invalid")


@dataclass(frozen=True)
class WettfinderCatalog:
    """Price-neutral primary cards and logically compatible additional cards.

    The complete model pool remains upstream, not a list of contradictory
    standalone user recommendations. Section and page boundaries cannot reset
    the event's selected scenario.
    """

    featured: tuple[WettfinderCard, ...]
    additional: tuple[WettfinderCard, ...]
    additional_groups: tuple[WettfinderFixtureGroup, ...]
    event_leads: tuple[WettfinderCard, ...] = ()


def _token(value: object) -> str:
    normalized = unicodedata.normalize(
        "NFKD", str(value or "").casefold().replace("ß", "ss")
    )
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "_", ascii_value).strip("_")


def _clean_text(value: object, fallback: str = "–") -> str:
    text = str(value or "").strip()
    return text or fallback


def _consumer_context_label(value: object) -> str:
    """Keep the visible ``Kontext:`` prefix in one rendering layer only."""

    text = _clean_text(value, "ausstehend")
    while True:
        cleaned = re.sub(
            r"^kontext(?:\s*:\s*|\s+)",
            "",
            text,
            count=1,
            flags=re.I,
        )
        if cleaned == text:
            break
        text = cleaned.strip()
    return text or "ausstehend"


def format_scheduled_start(value: object) -> str:
    """Format only valid ISO datetimes; malformed input never reaches HTML."""

    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return "–"
    if parsed.tzinfo is None:
        return "–"
    return parsed.astimezone(_ZURICH_TZ).strftime("%d.%m. %H:%M")


def format_probability(value: object) -> str:
    """Return a bounded display value without mutating the model probability."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "–"
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        return "–"
    rounded = f"{number * 100:.1f}"
    if rounded == "100.0" and number < 1:
        return ">99.9 %"
    if rounded == "0.0" and number > 0:
        return "<0.1 %"
    return f"{rounded} %"


def format_decimal_odds(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "–"
    number = float(value)
    if not math.isfinite(number) or number <= 1.0:
        return "–"
    return f"{number:.2f}"


def _normalise_quote(quote: object) -> Optional[MarketConsensus]:
    if isinstance(quote, MarketConsensus):
        return quote
    if isinstance(quote, Mapping):
        return MarketConsensus.from_dict(quote)
    return None


def wettfinder_quote_binding_candidate(
    signal: ModelSignal,
) -> dict[str, object]:
    """Adapt retained loader identity to the existing quote-binding contract."""

    return {
        "candidate_id": signal.candidate_id or signal.key,
        "market_key": signal.market_key,
        "sport": signal.sport,
        "source": signal.source,
        "fixture_id": signal.fixture_id,
        "scheduled_start": signal.scheduled_start,
        "selection": signal.selection,
        "home_team": signal.home_team,
        "away_team": signal.away_team,
        "home_id": signal.home_team_id,
        "away_id": signal.away_team_id,
        "quote_provider_event_id": signal.quote_provider_event_id,
        "competitor_a": signal.competitor_a,
        "competitor_b": signal.competitor_b,
        "selected_competitor": signal.selected_competitor,
        "fixture_source": signal.fixture_source,
        "provider_event_id": signal.provider_event_id,
        "competition": signal.competition,
        # Floor stages 2 and 3 (owner 25.10.2026) read these two fields.
        "probability": signal.probability,
        "reference_price_bound": signal.reference_price_bound,
    }


def wettfinder_recommendation_candidate(
    signal: ModelSignal,
) -> RecommendationCandidate:
    """Build the complete immutable price candidate represented by a signal."""

    probability = signal.probability * 100.0
    haircut = signal.probability_haircut * 100.0 if signal.probability_haircut is not None else None
    normalized_sport = (
        str(signal.sport or "").strip().casefold().replace("ß", "ss")
    )
    return RecommendationCandidate(
        event_key=signal.key,
        sport=signal.sport or "Sport",
        event_label=signal.event_label or signal.label,
        market=signal.market or "Auswahl",
        selection=signal.selection or signal.label,
        line=None,
        model_probability=round(probability, 2),
        risk_adjusted_probability=round(probability - haircut, 2) if haircut is not None else None,
        probability_haircut=round(haircut, 2) if haircut is not None else None,
        fair_odds=round(100.0 / probability, 3),
        minimum_odds=signal.minimum_odds,
        model_name=signal.detail,
        expected_total=None,
        evidence=(
            signal.detail,
            (
                "Automatischer Marktvergleich liegt vor."
                if signal.reference_quote is not None
                else "Modellprognose und Wettpreis werden getrennt bewertet."
            ),
        ),
        blockers=(
            ()
            if signal.minimum_odds is not None or floor_only_pricing()
            else ("Keine belastbare Value-Grenze berechenbar.",)
        ),
        evidence_stage=signal.evidence_stage,
        release_pending=(
            normalized_sport == "fussball"
            and signal.statistical_release_passed is not True
        ),
    )


def _overlay_matches(
    overlay: Optional[WettfinderReleaseOverlay],
    signal: ModelSignal,
    quote: Optional[MarketConsensus],
    status: ReferencePriceStatus,
) -> bool:
    if overlay is None or quote is None or status.usable_odds is None:
        return False
    return bool(
        overlay.status == "BET"
        and overlay.signal_key == signal.key
        and overlay.quote_candidate_id == quote.candidate_id
        and overlay.quote_market_key.strip().upper()
        == quote.market_key.strip().upper()
        and overlay.quote_source == quote.source
        and overlay.bookmaker_id == status.bookmaker_id
        and overlay.observed_at == status.observed_at
        and math.isclose(
            float(overlay.quoted_odds),
            float(status.usable_odds),
            rel_tol=0.0,
            abs_tol=1e-9,
        )
    )


def _price_copy(
    status: ReferencePriceStatus,
    quote: Optional[MarketConsensus],
    *,
    confirmed_tip: bool,
) -> tuple[str, str, Optional[float], Optional[str]]:
    """Present a status without ever relabelling an old price as current."""

    labels = {
        "TOO_LOW": ("Unter Value", "muted"),
        "BORDERLINE": ("Quote offen", "warning"),
        "THIN": ("Quote zu dünn", "warning"),
        "STALE": ("Veraltet", "muted"),
        "UNAVAILABLE": ("Quote fehlt", "muted"),
        "INVALID_MINIMUM": ("Quote offen", "warning"),
        "EDGE_CAP": ("Abstand zum Markt zu gross", "warning"),
        "OBSERVED": ("Quote abgerufen", "neutral"),
        "UNPRICED": ("Quote beim Buchmacher prüfen", "neutral"),
        "BELOW_FLOOR": ("Unter 1,20", "muted"),
    }
    if status.code == "PLAYABLE":
        # Report only what the price check established; the user decides
        # whether to place a bet, independently of internal model status.
        return (
            "Quote über 1,20 beobachtet" if floor_only_pricing() else "Quote im Value-Bereich", "neutral",
            status.usable_odds, status.bookmaker,
        )
    label, tone = labels.get(status.code, ("Quote offen", "warning"))
    if status.code in {"TOO_LOW", "BORDERLINE", "THIN", "STALE", "OBSERVED", "EDGE_CAP"} and quote is not None:
        best = max(quote.points, key=lambda point: point.odds, default=None)
        return (
            label,
            tone,
            quote.best_odds,
            best.bookmaker if best is not None else None,
        )
    return label, tone, None, None


def _evidence_copy(signal: ModelSignal, confirmed_tip: bool) -> tuple[str, str]:
    if confirmed_tip:
        return "Modell geprüft", "positive"
    evidence_stage = str(signal.evidence_stage or "").strip().upper()
    if evidence_stage == "RELEASED":
        if signal.statistical_release_passed is True:
            return "Modell geprüft", "positive"
        return "Modellprüfung offen", "warning"
    if evidence_stage == "SHADOW":
        return "Evidenzprüfung", "warning"
    if evidence_stage == "RESEARCH":
        return ("Modell noch nicht unabhängig bestätigt" if signal.source == 'team_sport_research' else "Forschungsmodell"), "muted"
    return "Modellprüfung", "muted"


def build_handball_wettfinder_card(selection) -> WettfinderCard:
    """Present one admitted 1X2 selection without creating a recommendation signal."""
    from handball_pilot_model import goal_margin_from_1x2

    key = f"handball:{selection.event_id}"
    fixture = getattr(selection, "fixture", None)
    side = {"home": selection.home, "draw": "Unentschieden", "away": selection.away}[selection.side]
    probabilities = selection.outcome_probabilities
    margin = goal_margin_from_1x2(probabilities)
    basis = ""
    if margin is not None and abs(margin) >= .05 and selection.side == ("home" if margin > 0 else "away"):
        difference = f"{abs(margin):.1f}".rstrip("0").rstrip(".").replace(".", ",")
        unit = "Tor" if difference == "1" else "Tore"
        basis = (f"{side} liegt im Modell rund {difference} {unit} vorn. "
                 "Basis: Ligaergebnisse mit Gegnerstärke und Heimvorteil.")
        if (split := getattr(selection, "strength_split", None)) is not None:
            parts = []
            for label, value in (("Angriff", split.attack), ("Abwehr", split.defence),
                                 ("Heimfaktor", split.home_edge)):
                if abs(value) < .05:
                    continue
                team = selection.home if value > 0 else selection.away
                goals = f"{abs(value):.1f}".replace(".", ",")
                parts.append(f"{label}: {team} (+{goals})")
            if parts:
                basis = f"{side} liegt im Modell rund {difference} {unit} vorn. " + " · ".join(parts)
    elif probabilities is not None:
        basis = "Reguläre Spielzeit: " + " · ".join(
            f"{label} {format_probability(p)}"
            for label, p in zip((selection.home, "Remis", selection.away), probabilities, strict=True)
        )
    return WettfinderCard(
        key=key, sport="Handball", competition=selection.league,
        scheduled_start_label=format_scheduled_start(selection.starts_at.isoformat()),
        scheduled_start=selection.starts_at.isoformat(),
        event_label=f"{selection.home} – {selection.away}", home_team=selection.home, away_team=selection.away,
        fixture_source="API-Handball", provider_event_id=selection.event_id,
        stakes=getattr(selection, "stakes", ()),
        home_team_id=fixture[2] if fixture else None, away_team_id=fixture[3] if fixture else None,
        market="1X2", market_key="HANDBALL_1X2", selection=side,
        model_probability=selection.probability, cautious_probability=None, value_threshold=None,
        observed_odds=None, bookmaker=None, reference_quote=None, price_code="", price_label="", price_tone="",
        evidence_label="Modell-Auswahl", evidence_tone="muted", context_label="", detail="",
        analysis_basis=basis,
        confirmed_tip=False, manual_quote_key=key, can_check_manual_quote=False, display_only=True,
    )


def build_nhl_line_cards(rows, folder, *, now, regulation=()):
    """One team forecast, multiple independent model lines. No H2H price carryover."""
    if not floor_only_pricing():
        return ()
    from nhl_markets import models
    from nhl_market_review import floors, profile_line, underdog_forms
    from team_sport_forecasts import research_signal_row
    from sports_identity_media import participant_display_name

    native = [research_signal_row(signal) for signal, _ in rows
              if signal.fixture_source == "NHL" and signal.source == "team_sport_research"]
    plans = models(native, now)
    seen = {r["provider_event_id"] for r in native}
    plans += tuple(m for m in regulation if m.event not in seen and m.modeled <= now < m.start)
    if not plans:
        return ()
    for plan in plans:
        plan.markets()  # select every direction before reading prices
    forms = underdog_forms(folder, plans)
    excluded = floors(folder, plans, now)
    cards = []
    for plan in plans:
        names = [participant_display_name("ice_hockey", name, team_id=team_id,
                 fixture_source="NHL", competition="NHL")
                 for name,team_id in ((plan.home, plan.home_id), (plan.away, plan.away_id))]
        for line in plan.markets():
            if line.key == "winner" or line.key in excluded.get(plan.identity, ()):
                continue
            kind, _, value = line.key.partition(":")
            market_key = "NHL_" + kind.upper()
            side = 0 if line.positive else 1
            means = [f"{v:.2f}".replace(".", ",") for v in (plan.home_goals, plan.away_goals)]
            basis = f"Erwartete Tore nach 60 Minuten: {names[0]} {means[0]} · {names[1]} {means[1]}"
            if kind in ("home", "away", "total"):
                direction = "Über" if line.positive else "Unter"
                owner = "Im Spiel"
                if kind != "total":
                    idx = int(kind == "away")
                    owner = names[idx]
                    basis = f"{owner}: {means[idx]} erwartete Tore gegen {names[1-idx]}"
                choice = f"{owner}: {direction} {value.replace('.', ',')} Tore"
            elif kind == "handicap":
                number = float(value) * (1 if line.positive else -1)
                label = "Sieg mit mindestens 2 Toren" if number < 0 else "Sieg oder Niederlage mit höchstens 1 Tor"
                signed = f"{number:+.1f}".replace(".", ",").replace("-", "−")
                choice = f"{names[side]} {signed} · {label}"
            elif kind == "double":
                choice = f"{names[side]} oder Remis ({'X2' if side else '1X'})"
            elif kind == "both":
                choice = "Beide mindestens 2 Tore" if line.positive else "Mindestens ein Team unter 2 Toren"
            else:
                continue
            profile = profile_line(plan, line, forms.get(plan))
            if profile:
                dog = int(plan.home_win > .5)
                favourite = max(plan.home_win, 1 - plan.home_win)
                chance = f"{100*favourite:.1f}".replace(".", ",")
                goals = f" {means[dog]} erwartete Tore für {names[dog]}." if kind in ("home", "away") else ""
                basis = (f"Enges Duell: {names[1-dog]} mit {chance} % Siegchance. "
                         f"In {forms[plan]} von 5 Spielen gewann {names[dog]} oder verlor mit nur einem Tor.{goals}")
            key = f"nhl:{plan.event}:{plan.input_hash}:{line.key}"
            scope = "inkl. Verlängerung und Penaltyschiessen" if kind == "handicap" else "60 Min."
            cards.append(WettfinderCard(
                key=key, sport="Eishockey", competition="NHL",
                event_label=f"{plan.home} vs {plan.away}", scheduled_start=plan.start.isoformat(),
                scheduled_start_label=format_scheduled_start(plan.start.isoformat()),
                competitor_a=plan.home, competitor_b=plan.away, competitor_a_id=plan.home_id,
                competitor_b_id=plan.away_id, display_home_name=names[0], display_away_name=names[1],
                provider_event_id=plan.event, fixture_source="NHL", market_key=market_key,
                market=f"{_NHL_LINES[market_key]} · {scope}", selection=choice,
                analysis_basis=basis, model_probability=line.probability, nhl_underdog=profile,
                modeled_at=plan.modeled.isoformat(), display_only=True,
                cautious_probability=None, value_threshold=None, observed_odds=None, bookmaker=None,
                price_code="MODEL_ONLY", price_label="", price_tone="", evidence_label="Modellvergleich",
                evidence_tone="", context_label="", detail="", confirmed_tip=False,
                reference_quote=None, can_check_manual_quote=False, manual_quote_key=key))
    return tuple(cards)


def build_handball_line_cards(card, fit) -> tuple[WettfinderCard, ...]:
    """Separate half-lines, one unambiguous direction per market; never a bet receipt."""
    if fit is None or card.market_key != "HANDBALL_1X2" or not card.display_only:
        return ()
    from handball_lines import probabilities

    rows = []
    expected = f"{fit.home:.1f} : {fit.away:.1f}".replace(".", ",")
    for line, chance in probabilities(fit).items():
        if not 0 < chance < 1 or chance == .5:
            continue
        positive = chance > .5
        if "_over_" in line:
            team, threshold = line.split("_over_")
            market_key = f"HANDBALL_{team.upper()}_TOTAL"
            name = card.home_team if team == "home" else card.away_team
            direction = "Über" if positive else "Unter"
            selection = f"{name}: {direction} {threshold.replace('.', ',')} Tore"
            mean = fit.home if team == "home" else fit.away
            goals = f"{mean:.1f}".replace(".", ",")
            basis = f"{name}: {goals} erwartete Tore"
        else:
            market_key = "HANDBALL_HANDICAP"
            name = card.home_team if positive else card.away_team
            signed = float(line.removeprefix("home_")) * (1 if positive else -1)
            label = f"{signed:+.1f}".replace(".", ",").replace("-", "−")
            meaning = (f"Sieg mit mindestens {int(-signed)+1} Toren Vorsprung" if signed < 0 else
                       f"höchstens {int(signed)} Tore Rückstand")
            selection = f"{name} {label} · {meaning}"
            basis = f"Erwartete Tore: {expected}"
        key = f"{card.key}:lines:{line}"
        rows.append(replace(card, key=key, manual_quote_key=key, market_key=market_key,
                            market=_HANDBALL_LINES[market_key], selection=selection,
                            model_probability=max(chance, 1 - chance),
                            analysis_basis=f"{basis} · Form und Gegnerstärke aus {fit.games} Ligaspielen · 60 Minuten"))
    return tuple(rows)


def _volleyball_selection(game, market) -> str:
    if market.kind == "total_sets":
        direction = {"over": "Über", "under": "Unter"}[market.side]
        line = f"{market.line:.1f}".replace(".", ",")
        return f"{direction} {line} Sätze"
    team = {"home": game.home_name, "away": game.away_name}[market.side]
    if market.kind != "set_handicap":
        return team
    meaning = {1.5: "mindestens zwei Sätze", 2.5: "mindestens ein Satz",
               -1.5: "Sieg mit 3:0 oder 3:1", -2.5: "Sieg mit 3:0"}[market.line]
    signed_line = f"{market.line:+.1f}".replace(".", ",")
    return f"{team} {signed_line} · {meaning}"


def _volleyball_basis(game, fit, side: str) -> str:
    from volleyball_quality import HybridForecast

    # Totals have no selected team, so describe the home team's match-up.
    if side == "away":
        team, venue, own, other = game.away_name, "auswärts", fit.away_games, fit.home_games
        chance, neutral = 1 - fit.home_set_probability, 1 - fit.neutral_home_set_probability
    else:
        team, venue, own, other = game.home_name, "zu Hause", fit.home_games, fit.away_games
        chance, neutral = fit.home_set_probability, fit.neutral_home_set_probability
    label = "Chance auf den ersten Satz" if isinstance(fit, HybridForecast) else "Satzchance"
    return (f"{label} für {team}: {format_probability(chance)} {venue}, "
            f"{format_probability(neutral)} auf neutralem Feld. "
            f"Mit Gegnerstärke aus {own} eigenen Ligaspielen und {other} des Gegners.")


def build_volleyball_cards(selection, *, now: datetime) -> tuple[WettfinderCard, ...]:
    """Read-only alternatives from one validated best-of-five publication."""
    from volleyball_daily import LEAGUE_NAMES
    from volleyball_model import lead_markets

    game, fit = selection.game, selection.forecast
    if now.utcoffset() is None or game.status != "NS" or not selection.observed_at <= now < game.kickoff:
        return ()
    today = now.astimezone(_ZURICH_TZ).date()
    if selection.observed_at.astimezone(_ZURICH_TZ).date() != today or (game.day - today).days not in (0, 1):
        return ()
    start = game.kickoff.isoformat()
    priority = {market: i for i, market in enumerate(lead_markets(fit, selection.markets))}
    if not priority:
        return ()
    stakes = volleyball_stakes(selection)
    cards = []
    # The reader removed offers below the floor. Each line is binary: only
    # the original model majority can survive, never its priced complement.
    for market in selection.markets:
        if not .5 < market.probability <= 1:
            continue
        market_key = f"VOLLEYBALL_{market.kind.upper()}"
        key = f"volleyball:{game.game_id}:{market.kind}:{market.side}:{market.line}"
        cards.append(WettfinderCard(
            key=key, sport="Volleyball", competition=LEAGUE_NAMES[game.league_id],
            scheduled_start_label=format_scheduled_start(start), scheduled_start=start,
            event_label=f"{game.home_name} – {game.away_name}", home_team=game.home_name, away_team=game.away_name,
            home_team_id=game.home_id, away_team_id=game.away_id,
            fixture_source="API-Volleyball", provider_event_id=str(game.game_id),
            market_key=market_key, market="Spielsieger" if market.kind == "winner" else _VOLLEYBALL_FAMILIES[market_key],
            selection=_volleyball_selection(game, market), model_probability=market.probability,
            cautious_probability=None, value_threshold=None, observed_odds=None, bookmaker=None, reference_quote=None,
            price_code="", price_label="", price_tone="", evidence_label="Modell-Auswahl", evidence_tone="muted",
            context_label="", detail="", analysis_basis=_volleyball_basis(game, fit, market.side), stakes=stakes,
            confirmed_tip=False, manual_quote_key=key, can_check_manual_quote=False, display_only=True,
            next_day_preview=game.day != today,
            volleyball_priority=priority.get(market),
        ))
    return tuple(sorted(cards, key=lambda card: (card.volleyball_priority != 0, -card.model_probability)))


def build_wettfinder_card(
    signal: ModelSignal,
    quote: object = None,
    *,
    now: Optional[datetime] = None,
    release_overlay: Optional[WettfinderReleaseOverlay] = None,
    price_evaluation: Optional[ReferencePriceEvaluation] = None,
) -> WettfinderCard:
    """Map one model signal and its exact-key quote to a display card.

    ``release_overlay`` is the identity- and execution-bound output of the
    strict price/decision path. It is optional because a normal model forecast
    remains visible before any release decision exists.
    """

    now = now or (price_evaluation.evaluated_at if price_evaluation else datetime.now(timezone.utc))
    if signal.probability_haircut is None and release_overlay is not None:
        raise ValueError('Research forecast cannot receive a release overlay')
    if price_evaluation is None:
        normalized_quote = _normalise_quote(quote)
        status = wettfinder_reference_price_status(
            normalized_quote,
            signal.minimum_odds,
            candidate=wettfinder_quote_binding_candidate(signal),
            now=now,
        )
        current_quote = wettfinder_consensus(normalized_quote, now=now) or observed_consensus(
            normalized_quote, candidate=wettfinder_quote_binding_candidate(signal), now=now)
        if status.code == 'UNAVAILABLE':
            current_quote = None
    else:
        expected_candidate = wettfinder_recommendation_candidate(signal)
        if price_evaluation.candidate != expected_candidate:
            raise ValueError("price evaluation candidate mismatch")
        if now is not None:
            if now.tzinfo is None:
                raise ValueError("now must be timezone-aware")
            if now.astimezone(timezone.utc) != price_evaluation.evaluated_at:
                raise ValueError("price evaluation clock mismatch")
        status = price_evaluation.status
        current_quote = (
            None if status.code == "UNAVAILABLE" else price_evaluation.quote
        )
        if current_quote is not None and not quote_matches_candidate(
            current_quote,
            wettfinder_quote_binding_candidate(signal),
        ):
            raise ValueError("price evaluation quote mismatch")
        normalized_quote = current_quote
    admitted_quote = publication_quote(normalized_quote,
        candidate=wettfinder_quote_binding_candidate(signal), now=now)
    if admitted_quote is not None and admitted_quote != current_quote:
        # Display exactly the positively admitted native subset. In particular
        # the provider's tolerated clock skew cannot display a future offer.
        current_quote = normalized_quote = admitted_quote
        status = wettfinder_reference_price_status(admitted_quote, signal.minimum_odds,
            candidate=wettfinder_quote_binding_candidate(signal), now=now)
    # NHL forecasts may be shown without a price. Only the probability-based
    # proxy is waived here, never a measured median below the floor.
    nhl_projection = (
        floor_only_pricing() and status.code == "BELOW_FLOOR"
        and status.market_basis == FLOOR_BASIS_MODEL
        and signal.source == "team_sport_research" and signal.evidence_stage == "RESEARCH"
        and signal.fixture_source == "NHL" and signal.competition == "NHL"
        and signal.market_key == "H2H"
    )
    if nhl_projection:
        status = floor_price_status(None, now=now)
    released = signal.evidence_stage == "RELEASED"
    if floor_only_pricing():
        # Owner decision 23.10.2026: the model confirms the tip; price only
        # withholds it below the 1.20 floor.
        confirmed_tip = bool(
            released and signal.statistical_release_passed is True and status.code != "BELOW_FLOOR")
    else:
        confirmed_tip = bool(
            released
            and signal.statistical_release_passed is True
            and status.code == "PLAYABLE"
            and _overlay_matches(release_overlay, signal, normalized_quote, status)
        )
    price_label, price_tone, observed_odds, bookmaker = _price_copy(
        status,
        current_quote,
        confirmed_tip=confirmed_tip,
    )
    evidence_label, evidence_tone = _evidence_copy(signal, confirmed_tip)
    model_probability = float(signal.probability)
    cautious_probability = model_probability - float(signal.probability_haircut) if signal.probability_haircut is not None else None
    analysis = build_forecast_analysis(signal, now=now)
    compact_analysis = build_compact_analysis(signal, analysis, now=now, explain_double_chance=True)
    display_selection = (football_double_chance_name(signal.market_key, _clean_text(signal.home_team, 'Heimteam'),
                         _clean_text(signal.away_team, 'Gastteam'), with_code=True)
                         if _token(signal.sport) in {'fussball', 'football'} else None)
    display_home_name = display_away_name = None
    if _token(signal.sport) == 'basketball':
        from team_customer_facts import team_display_names
        a, b = team_display_names(signal)
        display_home_name = a if a != signal.competitor_a else None
        display_away_name = b if b != signal.competitor_b else None
        if signal.selection == signal.selected_competitor:
            if signal.selection == signal.competitor_a:
                display_selection = display_home_name
            elif signal.selection == signal.competitor_b:
                display_selection = display_away_name
    highlight_reason = forecast_highlight_reason(signal, now=now, analysis=analysis)
    return WettfinderCard(
        key=signal.key,
        sport=_clean_text(signal.sport, "Modell"),
        scheduled_start_label=format_scheduled_start(signal.scheduled_start),
        event_label=_clean_text(signal.event_label or signal.label),
        market=_clean_text(signal.market, "Auswahl"),
        market_key=signal.market_key,
        selection=_clean_text(signal.selection or signal.label),
        model_probability=model_probability,
        cautious_probability=cautious_probability,
        value_threshold=(float(MINIMUM_RECOMMENDED_DECIMAL_ODDS) if floor_only_pricing()
                         else signal.minimum_odds),
        observed_odds=observed_odds,
        bookmaker=bookmaker,
        price_code=status.code,
        price_label=price_label,
        price_tone=price_tone,
        evidence_label=evidence_label,
        evidence_tone=evidence_tone,
        context_label=_consumer_context_label(signal.context_summary),
        detail=_clean_text(signal.detail),
        confirmed_tip=confirmed_tip,
        reference_quote=current_quote,
        manual_quote_key=signal.key,
        display_only=nhl_projection,
        can_check_manual_quote=not nhl_projection,
        analysis_basis=analysis.basis,
        analysis_caution=analysis.caution,
        analysis_samples=analysis.samples,
        fixture_id=signal.fixture_id,
        fixture_source=signal.fixture_source,
        provider_event_id=signal.provider_event_id,
        scheduled_start=signal.scheduled_start,
        home_team=signal.home_team,
        away_team=signal.away_team,
        home_team_id=signal.home_team_id,
        away_team_id=signal.away_team_id,
        competitor_a=signal.competitor_a,
        competitor_b=signal.competitor_b,
        selected_competitor=signal.selected_competitor,
        competitor_a_id=signal.competitor_a_id,
        competitor_b_id=signal.competitor_b_id,
        modeled_at=signal.modeled_at,
        input_cutoff_at=signal.input_cutoff_at,
        model_version=signal.model_version,
        policy_version=signal.policy_version,
        model_scope=signal.model_scope,
        selection_rank=signal.selection_rank,
        model_eligible=not forecast_highlight_reason(signal, now=now, analysis=analysis, check_context=False),
        highlight_eligible=not highlight_reason,
        statistically_verified=released and signal.statistical_release_passed is True,
        price_check_completed=has_current_price_check(signal, now=now, quote=normalized_quote),
        highlight_reason=highlight_reason,
        analysis_data_age=analysis.data_age,
        compact_analysis=compact_analysis,
        stakes=signal_stakes(signal, compact_analysis, now=now, supported=analysis.supported),
        display_home_name=display_home_name,
        display_away_name=display_away_name,
        display_selection=display_selection,
        result_probabilities=compact_analysis.result_probabilities,
        highlight_comparison=(football_form_comparison(signal, now=now)
                              if not highlight_reason else None),
        # The legacy gate still requires an admitted quote.
        quote_floor_excluded=(status.code == "BELOW_FLOOR") if floor_only_pricing() else admitted_quote is None,
    )


def _fixture_identity(card: WettfinderCard) -> str:
    return consumer_event_identity(card)


def _round_robin_by_sport(cards: Iterable[WettfinderCard]) -> list[WettfinderCard]:
    queues: OrderedDict[str, list[WettfinderCard]] = OrderedDict()
    for card in cards:
        queues.setdefault(_token(card.sport) or "modell", []).append(card)
    result: list[WettfinderCard] = []
    offsets = {sport: 0 for sport in queues}
    while True:
        appended = False
        for sport, queue in queues.items():
            offset = offsets[sport]
            if offset < len(queue):
                result.append(queue[offset])
                offsets[sport] = offset + 1
                appended = True
        if not appended:
            return result


def _can_feature(card: WettfinderCard) -> bool:
    if card.display_only or card.unvalidated_league_transfer or not card.highlight_eligible:
        return False
    if not card.price_check_completed and not floor_only_pricing():
        return False
    if _token(card.sport) in {"fussball", "football"}:
        return card.highlight_comparison is not None and double_chance_supports_lead(card)
    return True


def _select_featured(
    cards: Iterable[WettfinderCard],
    *,
    max_featured: int,
) -> tuple[WettfinderCard, ...]:
    """Admit actually checked cards, then rank without considering price values."""

    # Rank football only after whole-pool directional coherence. Keep the
    # other sports' evidence rules and cross-sport rotation; no quote or
    # raw-probability ranking, and no quota filled with unsupported forecasts.
    queues: OrderedDict[str, list[WettfinderCard]] = OrderedDict()
    for card in cards:
        if _can_feature(card):
            queues.setdefault(_token(card.sport), []).append(card)
    for sport, queue in queues.items():
        if sport in {"fussball", "football"}:
            queue.sort(key=lambda card: (-card.highlight_comparison.margin, card.key))
    ranked = _round_robin_by_sport(card for queue in queues.values() for card in queue)
    selected: list[WettfinderCard] = []
    fixtures: set[str] = set()
    markets: set[str] = set()
    for card in ranked:
        fixture = _fixture_identity(card)
        market = f"{_token(card.sport)}:{_consumer_market_identity(card)}"
        if fixture in fixtures or market in markets:
            continue
        selected.append(card)
        fixtures.add(fixture)
        markets.add(market)
        if len(selected) == max_featured:
            break
    return tuple(selected)


def _group_additional(
    cards: Iterable[WettfinderCard],
) -> tuple[WettfinderFixtureGroup, ...]:
    groups: OrderedDict[str, list[WettfinderCard]] = OrderedDict()
    for card in cards:
        groups.setdefault(_fixture_identity(card), []).append(card)
    return tuple(
        WettfinderFixtureGroup(
            fixture_identity=identity,
            label=(group_cards[0].public_event_label[:160]
                   if group_cards[0].public_event_label != group_cards[0].event_label
                   else consumer_fixture_label(group_cards[0])),
            cards=tuple(group_cards),
        )
        for identity, group_cards in groups.items()
    )


def _volleyball_projection(card: WettfinderCard) -> bool:
    return (card.display_only and card.sport == "Volleyball" and card.fixture_source == "API-Volleyball"
            and card.market_key in _VOLLEYBALL_FAMILIES)


def _nhl_line(card: WettfinderCard) -> bool:
    return (card.display_only and card.fixture_source == "NHL" and card.sport == "Eishockey"
            and card.market_key in _NHL_LINES)


def _handball_line(card: WettfinderCard) -> bool:
    return (card.display_only and card.sport == "Handball" and card.fixture_source == "API-Handball"
            and card.market_key in _HANDBALL_LINES)


def _with_volleyball_lead(cards):
    """A slider must not promote a comparison-only line for a filtered game."""
    eligible = {_fixture_identity(c) for c in cards if c.volleyball_priority is not None}
    return [c for c in cards if not _volleyball_projection(c) or _fixture_identity(c) in eligible]


def compose_wettfinder_catalog(
    cards: Iterable[WettfinderCard],
    *,
    sport_filter: str = "Alle",
    max_featured: int = 3,
    min_probability: float = 0.0,
) -> WettfinderCatalog:
    """Compose coherent selections, then apply the known-offer minimum.

    Shared canonical coherence precedes every sport/section/page filter.
    Highlight qualification is retained from the common card-build clock;
    Unknown prices remain in the model pool, not public tips. No price can
    select another direction. ``min_probability`` is the viewer's minimum
    model chance (owner 05.11.2026); like the sport filter it only narrows
    the view after coherence and compares the shown, rounded percentage.
    """

    if (
        isinstance(max_featured, bool)
        or not isinstance(max_featured, int)
        or max_featured < 1
    ):
        raise ValueError("max_featured must be a positive integer")
    if (
        isinstance(min_probability, bool)
        or not isinstance(min_probability, (int, float))
        or not math.isfinite(min_probability)
        or not 0 <= min_probability <= 1
    ):
        raise ValueError("min_probability must be a fraction between 0 and 1")
    # Independent score and set alternatives are not a jointly playable scenario.
    # Keep them out of recommendation coherence and published event leads.
    ordinary, projections = [], []
    for card in cards:
        (projections if _volleyball_projection(card) or _handball_line(card) or _nhl_line(card) else ordinary).append(card)
    coherent = select_consumer_forecasts(ordinary)
    # Owner decision 23.10.2026: the lead of a game is its most probable shown
    # selection within one model revision; pools without a comparable
    # revision get no lead instead of an invented one.
    event_leads = tuple(select_event_leads(coherent, require_comparable=True))
    ranked_events = {_fixture_identity(card) for card in event_leads}
    lead_keys = {card.key for card in event_leads}
    comparison_events_without_anchor = {_fixture_identity(card) for card in coherent
        if card.unvalidated_league_transfer and _fixture_identity(card) not in ranked_events}
    original = [card for card in (*coherent, *projections) if not card.quote_floor_excluded]
    requested = _token(sport_filter)
    if requested in _ALL_SPORT_FILTERS:
        ordered = _round_robin_by_sport(original)
    else:
        ordered = [card for card in original if _token(card.sport) == requested]
    if min_probability > 0:
        ordered = [card for card in ordered if meets_min_probability(card, min_probability)]
        ordered = _with_volleyball_lead(ordered)
    featured = _select_featured(
        (card for card in ordered if _fixture_identity(card) not in comparison_events_without_anchor
         and (_fixture_identity(card) not in ranked_events or card.key in lead_keys)),
        max_featured=max_featured,
    )
    featured_keys = {card.key for card in featured}
    remaining = [card for card in ordered if card.key not in featured_keys]
    groups = _group_additional(remaining)
    additional = tuple(card for group in groups for card in group.cards)
    return WettfinderCatalog(featured, additional, groups, event_leads)


def meets_min_probability(card: WettfinderCard, min_probability: float) -> bool:
    """Compare the percentage the card shows (one decimal), never an unknown chance."""
    value = card.model_probability
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not 0 <= value <= 1):
        return False
    return round(value * 100, 1) >= round(min_probability * 100, 1)


def wettfinder_market_families(sport_filter: str) -> tuple[str, ...]:
    if sport_filter == "Eishockey":
        return (_ALL_WETTFINDER_FAMILIES, "Sieger & Ergebnis", *dict.fromkeys(_NHL_LINES.values()))
    if sport_filter == "Handball":
        return (_ALL_WETTFINDER_FAMILIES, "Sieger & Ergebnis", "Handicap", "Teamtore")
    if sport_filter == "Volleyball":
        return (_ALL_WETTFINDER_FAMILIES, *_VOLLEYBALL_FAMILIES.values())
    return WETTFINDER_MARKET_FAMILIES if sport_filter == "Alle" else _STANDARD_MARKET_FAMILIES


def _wettfinder_market_family(card: WettfinderCard) -> str:
    if _nhl_line(card):
        return _NHL_LINES[card.market_key]
    if _handball_line(card):
        return _HANDBALL_LINES[card.market_key]
    if _volleyball_projection(card):
        return _VOLLEYBALL_FAMILIES[card.market_key]
    key = str(card.market_key or "").strip().upper()
    if key == "HANDBALL_1X2" and _token(card.sport) == "handball":
        return "Sieger & Ergebnis"
    spec = MARKET_BY_KEY.get(key) if _token(card.sport) in {"fussball", "football"} else None
    kind = spec.kind if spec is not None else key if key == "H2H" else ""
    return _WETTFINDER_KIND_FAMILY.get(kind, _OTHER_WETTFINDER_FAMILIES)


def best_wettfinder_by_market(
    catalog: WettfinderCatalog,
    *,
    family: str = _ALL_WETTFINDER_FAMILIES,
    min_probability: float = 0.0,
) -> WettfinderCatalog:
    """Keep the strongest offered card per comparable group and event in its original revision.

    Apply this only to the already coherent, price-approved catalog. No new
    direction, revision, highlight or published tip is selected by this view.
    """
    if family not in WETTFINDER_MARKET_FAMILIES:
        raise ValueError("unknown Wettfinder market family")
    if (isinstance(min_probability, bool) or not isinstance(min_probability, (int, float))
            or not 0 <= min_probability <= 1):
        raise ValueError("min_probability must be a fraction between 0 and 1")

    cards = catalog.featured + catalog.additional
    candidates: dict[tuple, list[WettfinderCard]] = {}
    projections: dict[tuple[str, str], WettfinderCard] = {}
    for card in cards:
        value = card.model_probability
        if (card.quote_floor_excluded or isinstance(value, bool) or not isinstance(value, (int, float))
                or not 0 <= value <= 1 or not meets_min_probability(card, min_probability)):
            continue
        card_family = _wettfinder_market_family(card)
        if family == _ALL_WETTFINDER_FAMILIES or card_family == family:
            if _volleyball_projection(card) or _handball_line(card) or _nhl_line(card):
                # Multiple lines of one family, bound to a single published
                # forecast by the reader. Rank without creating a tip lead.
                # Team totals for two different teams are not interchangeable.
                slot = (_fixture_identity(card), card.market_key)
                if _volleyball_projection(card) and card.market_key == "VOLLEYBALL_SET_HANDICAP":
                    if card.volleyball_priority is None:
                        continue
                    if slot not in projections or card.volleyball_priority < projections[slot].volleyball_priority:
                        projections[slot] = card
                elif slot not in projections or value > projections[slot].model_probability:
                    projections[slot] = card
                continue
            comparison_group = (card_family,)
            if card_family == "Torbereiche":
                spec = MARKET_BY_KEY[str(card.market_key).strip().upper()]
                # For one side, a superset wins the probability comparison by
                # construction. Compare three-count bands with three-count
                # bands; don't make either team compete with all match goals.
                comparison_group += (spec.kind, spec.side, spec.high - spec.low + 1)
            candidates.setdefault(comparison_group, []).append(card)

    selected_ids = {
        id(card)
        for pool in candidates.values()
        for card in select_event_leads(pool, revision_anchors=catalog.event_leads)
    }
    # Display-only selections have already been chosen by the producer and
    # intentionally carry no comparable revision in the betting catalog.
    selected_ids.update(id(card) for pool in candidates.values() for card in pool if card.display_only)
    selected = projections.values()
    if family == _ALL_WETTFINDER_FAMILIES:
        selected = _with_volleyball_lead(selected)
    selected_ids.update(id(card) for card in selected)
    groups = _group_additional(card for card in cards if id(card) in selected_ids)
    visible_events = {group.fixture_identity for group in groups}
    anchors = tuple(card for card in catalog.event_leads if _fixture_identity(card) in visible_events)
    return WettfinderCatalog((), tuple(card for group in groups for card in group.cards), groups, anchors)


def wettfinder_overview(catalog: WettfinderCatalog) -> WettfinderCatalog:
    """Condense comparable line markets; keep other markets and model-only events."""
    families = ('Tore Über/Unter', 'Ecken')
    winners = tuple(card for family in families
                    for card in best_wettfinder_by_market(catalog, family=family).additional)
    winner_ids = {id(card) for card in winners}
    covered = {(_fixture_identity(card), _wettfinder_market_family(card)) for card in winners}

    def kept(card):
        # A projection may lack comparable revision evidence. Preserve those
        # catalogue rows as-is rather than choosing a fictitious lead.
        group = (_fixture_identity(card), _wettfinder_market_family(card))
        return group not in covered or id(card) in winner_ids

    featured = tuple(card for card in catalog.featured if kept(card))
    additional = tuple(card for card in catalog.additional if kept(card))
    return WettfinderCatalog(featured, additional, _group_additional(additional), catalog.event_leads)


def group_wettfinder_games(catalog: WettfinderCatalog) -> tuple[WettfinderFixtureGroup, ...]:
    """Move all displayed markets of a game into one block, including highlights.

    Coherence has already run on the complete pool. Retain its original leads;
    separately rank an offered fallback only within that lead's exact cohort.
    No new direction or price check is introduced and every card stays intact.
    """
    leads = {_fixture_identity(card): card for card in catalog.event_leads}
    groups = _group_additional((*catalog.featured, *catalog.additional))
    visible_leads = {_fixture_identity(card): card for card in select_event_leads(
        (card for group in groups for card in group.cards
         if not card.quote_floor_excluded and not card.unvalidated_league_transfer),
        revision_anchors=catalog.event_leads,
    )} if catalog.event_leads else {}
    return tuple(replace(group, lead=leads.get(group.fixture_identity),
                         visible_lead=visible_leads.get(group.fixture_identity))
                 for group in groups)


WETTFINDER_MIN_CHANCE_DEFAULT = 70
WETTFINDER_GAMES_PER_PAGE = 20


def ordered_wettfinder_games(catalog, sort_mode=START_TIME):
    """Canonical game/market display order, shared with default publication receipts."""
    original_groups = group_wettfinder_games(catalog)
    # Keep each game's lead (its most probable shown selection). Chronological
    # game order does not change which market is the primary tip.
    ordered_cards = ordered_event_rows(
        ((group.fixture_identity, card) for group in original_groups for card in group.cards),
        mode=sort_mode, event_key=lambda item: item[0],
        starts_at=lambda item: item[1].scheduled_start, probability=lambda item: item[1].model_probability)
    # One shared pass ranks both games and markets, including invalid values
    # and clocks, without trusting an unchecked max or only the first card.
    cards_by_group = {}
    for identity, card in ordered_cards:
        cards_by_group.setdefault(identity, []).append(card)
    original_by_identity = {group.fixture_identity: group for group in original_groups}
    groups = []
    for identity, cards in cards_by_group.items():
        original = original_by_identity[identity]
        # A 1X2 display receipt must remain a 1X2 card, not a line-model result.
        if any(_handball_line(card) for card in cards):
            cards.sort(key=_handball_line)
        if any(_nhl_line(card) for card in cards):
            cards.sort(key=_nhl_line)
        if _volleyball_projection(cards[0]):
            # Preserve the probability order of the remaining alternatives.
            lead = min((c for c in cards if c.volleyball_priority is not None),
                       key=lambda c: c.volleyball_priority, default=None)
            if lead is not None:
                cards = [lead, *(c for c in cards if c is not lead)]
        if original.visible_lead is not None:
            cards = ([card for card in cards if card.key == original.visible_lead.key]
                     + [card for card in cards if card.key != original.visible_lead.key])
        groups.append(replace(original, cards=tuple(cards)))
    # The first pass already used every card's known event clock. A lead with
    # no clock must not send that whole game behind later games on this pass.
    if sort_mode != START_TIME:
        groups = ordered_event_rows(
            groups, mode=sort_mode, event_key=lambda group: group.fixture_identity,
            starts_at=lambda group: (group.visible_lead or group.cards[0]).scheduled_start,
            probability=lambda group: (group.visible_lead or group.cards[0]).model_probability,
        )
    return tuple(groups)


def page_event_lead_keys(groups):
    """Do not promote the first incidental row when no comparable lead survives."""
    return tuple(group.visible_lead.key for group in groups if group.visible_lead is not None
                 and not group.comparison_only and not group.visible_lead.unvalidated_league_transfer)


def wettfinder_game_label(group: WettfinderFixtureGroup) -> str:
    """Plain event facts, safely escaped for Streamlit's Markdown labels."""
    first = group.cards[0]
    noun = 'Auswahl' if len(group.cards) == 1 else 'Auswahlen'
    label = f'{group.label} · {first.sport} · {first.scheduled_start_label} · {len(group.cards)} {noun}'
    return re.sub(r'([\\`*_{}\[\]()<>!|~#])', r'\\\1', ' '.join(label.split()))


def plain_markdown(text: object) -> str:
    """One line of data as plain text for Streamlit's Markdown widgets (caption, write).

    Names and results must never become formatting, links, formulas or a numbered list: „1. FC Köln: …“ is a
    team, not list item one.
    """
    value = re.sub(r'([\\`*_{}\[\]()<>!|~#$])', r'\\\1', ' '.join(str(text).split()))
    value = re.sub(r'^(\d+)\.', r'\1\\.', value)
    return re.sub(r'^([-+])(?=\s)', r'\\\1', value)


_PRICE_NOTES = {
    "PLAYABLE": "Quote im Value-Bereich.",
    "TOO_LOW": "Quote unter Value.",
    "BORDERLINE": "Value nur bei einzelnen Anbietern.",
    "THIN": "Wenige Vergleichsanbieter.",
    "STALE": "Letzter Quotenstand · beim Buchmacher prüfen.",
    "UNAVAILABLE": "Quote fehlt · eigene Quote prüfen.",
    "INVALID_MINIMUM": "Die Value-Grenze ist aktuell nicht belastbar.",
    "EDGE_CAP": "Modell liegt zu weit über dem Marktkonsens · kein Tipp.",
    "UNPRICED": "Mindestquote 1,20 beim Buchmacher prüfen.",
    "BELOW_FLOOR": "Marktquote unter 1,20 · kein Tipp.",
}


def _status_badges(card: WettfinderCard, *, featured: bool, show_price: bool = True) -> str:
    badges = []
    if featured and _can_feature(card):
        badges.append(
            '<span class="wf-badge wf-badge-top" '
            'aria-label="Aktuelle Modell-Auswahl">MODELL-AUSWAHL</span>'
        )
    if show_price:
        badges.append(
            '<span class="wf-badge wf-badge-price '
            f'wf-price-{escape(card.price_tone, quote=True)}">'
            f"{escape(card.price_label)}</span>"
        )
    return '<div class="wf-status-row">' + "".join(badges) + "</div>"


def _metric(label: str, value: str, *, note: Optional[str] = None) -> str:
    note_markup = (
        f'<span class="wf-metric-note">{escape(note)}</span>' if note else ""
    )
    return (
        '<div class="wf-metric"><span class="wf-metric-label">'
        f"{escape(label)}</span><strong>{escape(value)}</strong>"
        f"{note_markup}</div>"
    )


def _row_value(label: str, value: str, *, note: Optional[str] = None) -> str:
    note_markup = (
        f'<span class="wf-row-note">{escape(note)}</span>' if note else ""
    )
    return (
        '<div class="wf-row-value"><span class="wf-row-label">'
        f"{escape(label)}</span><strong>{escape(value)}</strong>"
        f"{note_markup}</div>"
    )


def _analysis_markup(card: WettfinderCard, *, featured: bool = False) -> str:
    supporting_fact = (card.highlight_comparison.summary
                       if featured and _can_feature(card) and card.highlight_comparison else "")
    if card.compact_analysis is not None:
        return render_compact_analysis_html(card.compact_analysis, supporting_fact=supporting_fact, instance_key=card.key)
    support = f'<p class="wf-analysis-support">{escape(supporting_fact)}</p>' if supporting_fact else ''
    return (
        '<section class="wf-analysis">'
        '<h4>Warum diese Auswahl?</h4>'
        f'{support}'
        '<p>Für diese Auswahl liegen keine weiteren Spielstatistiken vor.</p>'
        '</section>'
    )


def quote_display_note(card: WettfinderCard) -> Optional[str]:
    if card.observed_odds is None:
        return None
    parts = [card.bookmaker] if card.bookmaker else []
    if card.reference_quote is not None:
        point = next((p for p in card.reference_quote.points
                      if p.bookmaker == card.bookmaker and abs(p.odds-card.observed_odds) < 0.000001), None)
        stamp = point.observed_at if point else card.reference_quote.quoted_at
        if stamp:
            parts.append(('Abgerufen: ' if card.price_code == 'OBSERVED' else 'Stand: ') + format_model_clock(stamp))
    return ' · '.join(parts) or None


def _top_card_markup(card: WettfinderCard, *, show_price: bool = True) -> str:
    metrics = ''
    price_details = ''
    if floor_only_pricing():
        show_price = False  # Owner decision 23.10.2026: no bookmaker prices in the app.
    if show_price:
        price = format_decimal_odds(card.observed_odds)
        bookmaker_note = quote_display_note(card)
        metrics += _metric("Risikopreis ab", format_decimal_odds(card.value_threshold))
        metrics += _metric(
            "Letzte Quote" if card.price_code == 'STALE' else
            "Quote" if card.price_code == 'OBSERVED' else "Aktuell",
            price, note=bookmaker_note,
        )
        price_note = _PRICE_NOTES.get(card.price_code, "Wettpreis separat prüfen. Die Prognose bleibt unverändert.")
        price_details = (
            f'<p class="wf-price-note wf-price-note-{escape(card.price_tone, quote=True)}" '
            f'data-price-code="{escape(card.price_code, quote=True)}">{escape(price_note)}</p>'
        )
    event_label = escape(card.public_event_label)
    selection = card.display_selection if _token(card.sport) == 'basketball' and card.display_selection else card.selection
    return (
        f'<article class="wf-top-card" data-key="{escape(card.key, quote=True)}" '
        f'aria-label="Modellprognose für {escape(card.public_event_label, quote=True)}">'
        f"{_status_badges(card, featured=True, show_price=show_price)}"
        '<p class="wf-meta">'
        f'<span class="wf-sport">{escape(card.sport)}</span>'
        '<span aria-hidden="true"> · </span>'
        f'<span class="wf-start">{escape(card.scheduled_start_label)}</span></p>'
        f'<h3 class="wf-event">{event_label}</h3>'
        f'<p class="wf-market">{escape(card.market)}</p>'
        f'<p class="wf-selection">{escape(selection)}</p>'
        '<div class="wf-primary-probability">'
        '<span>Modellwahrscheinlichkeit</span>'
        f'<strong>{escape(format_probability(card.model_probability))}</strong>'
        "</div>"
        f"{_analysis_markup(card, featured=True)}"
        f'<div class="wf-metric-grid">{metrics}</div>'
        f'{price_details}'
        "</article>"
    )


def _compact_row_markup(card: WettfinderCard, *, grouped: bool = False, featured: bool = False, show_price: bool = True) -> str:
    """Render one flat comparison row without duplicating full-card copy."""

    selection = card.display_selection if _token(card.sport) == 'basketball' and card.display_selection else card.selection
    event = '' if grouped else (
        '<div class="wf-row-event"><span class="wf-row-meta">'
        f'{escape(card.sport)} · {escape(card.scheduled_start_label)}</span>'
        f'<strong>{escape(card.public_event_label)}</strong></div>'
    )
    group_attribute = ' data-grouped="true"' if grouped else ''
    price_columns = ''
    if show_price:
        price = format_decimal_odds(card.observed_odds)
        bookmaker_note = quote_display_note(card)
        price_columns = (
            f'{_row_value("Risikopreis ab", format_decimal_odds(card.value_threshold))}'
            f'{_row_value("Letzte Quote" if card.price_code == "STALE" else "Quote" if card.price_code == "OBSERVED" else "Aktuell", price, note=bookmaker_note)}'
        )
    uncertainty_note = ''
    if featured and show_price:
        message = _PRICE_NOTES.get(card.price_code, 'Wettpreis separat prüfen.') if show_price else ''
        uncertainty_note = (
            f'<p class="wf-group-price-note">{escape(message)}</p>'
        )
    price_attribute = f' data-price-code="{escape(card.price_code, quote=True)}"' if show_price else ''
    return (
        f'<article class="wf-row"{group_attribute} data-key="{escape(card.key, quote=True)}"{price_attribute} '
        f'aria-label="Modellprognose für {escape(card.public_event_label, quote=True)}">'
        f'{event}'
        '<div class="wf-row-pick">'
        f'<span class="wf-row-label">{escape(card.market)}</span>'
        f"<strong>{escape(selection)}</strong></div>"
        f'{_row_value("Modell", format_probability(card.model_probability))}'
        f'{price_columns}'
        f"{_status_badges(card, featured=featured, show_price=show_price)}"
        f"{_analysis_markup(card, featured=featured)}"
        f'{uncertainty_note}'
        "</article>"
    )


def render_top_card_html(card: WettfinderCard, *, show_price: bool = True) -> str:
    """Return escaped standalone markup for one top card."""

    return _top_card_markup(card, show_price=show_price)


def render_compact_row_html(card: WettfinderCard, *, grouped: bool = False, featured: bool = False, show_price: bool = True) -> str:
    """Return escaped standalone markup for one flat additional row."""

    return _compact_row_markup(card, grouped=grouped, featured=featured, show_price=show_price)


def _safe_identity_image_uri(value: object) -> Optional[str]:
    """Only reviewed CDN paths; image bytes never pass through this server."""
    from sports_identity_media import safe_participant_image_url
    return safe_participant_image_url(value)


def _safe_identity_image_source(value: object) -> Optional[str]:
    """Only a canonical Wikimedia Commons file page may be an attribution link."""
    if not isinstance(value, str) or len(value) > 2048:
        return None
    if re.search(r'[\s<>"\'\\]', value) or re.search(r"%(?![0-9a-fA-F]{2})", value):
        return None
    try:
        source = urlsplit(value)
        path = unquote(source.path, encoding="utf-8", errors="strict")
    except (ValueError, UnicodeDecodeError):
        return None
    if (
        source.scheme != "https" or source.netloc != "commons.wikimedia.org"
        or not path.startswith("/wiki/File:") or path == "/wiki/File:"
        or source.query or source.fragment
        or any(ord(character) < 32 or ord(character) == 127 for character in path)
    ):
        return None
    return value


def _safe_identity_crop_style(value: object) -> str:
    """A bounded numeric focal point/zoom, never caller-provided CSS markup."""
    if type(value) not in (tuple, list) or len(value) != 3:
        return ''
    if any(isinstance(number, bool) or not isinstance(number, (int, float)) for number in value):
        return ''
    try:
        x, y, scale = (float(number) for number in value)
    except (ValueError, OverflowError):
        return ''
    if not all(math.isfinite(number) for number in (x, y, scale)):
        return ''
    if not (0 <= x <= 100 and 0 <= y <= 100 and 1 <= scale <= 3):
        return ''
    # Formatting only converted floats prevents objects/strings from injecting
    # styles. Canonical zero avoids a redundant negative-zero percentage.
    focal_x, focal_y, zoom = (format(number or 0.0, '.6g') for number in (x, y, scale))
    return f'transform:scale({zoom});transform-origin:{focal_x}% {focal_y}%'


def render_match_header_html(card: WettfinderCard) -> str:
    """Keep the original shield, with verified portraits/crests or neutral initials."""
    first = card.display_home_name or card.home_team or card.competitor_a
    second = card.display_away_name or card.away_team or card.competitor_b
    if not first or not second:
        return f'<p class="se-event">{escape(card.public_event_label)}</p>'
    sport = _token(card.sport)
    image_kind = {'tennis': 'tennis', 'fussball': 'football', 'football': 'football',
                  'soccer': 'football', 'basketball': 'basketball', 'eishockey': 'ice_hockey',
                  'ice_hockey': 'ice_hockey', 'cricket': 'cricket',
                  'e_sport': 'esports', 'esport': 'esports', 'esports': 'esports'}.get(sport)

    def team(name, image_value, credit_value, source_value, crop_value):
        initials = ''.join(word[0] for word in name.split()[:2]).upper()
        image_uri = _safe_identity_image_uri(image_value) if image_kind else None
        if image_uri:
            from sports_identity_media import participant_image_url_matches_kind
            if not participant_image_url_matches_kind(image_kind, image_uri):
                image_uri = None
        attribution = ''
        if image_uri:
            crop_style = _safe_identity_crop_style(crop_value)
            image_style = f' style="{escape(crop_style, quote=True)}"' if crop_style else ''
            shield = (
                f'<span class="se-shield se-shield-image se-shield-{image_kind}" aria-hidden="true">'
                f'<span class="se-image-initials">{escape(initials)}</span>'
                f'<img src="{escape(image_uri, quote=True)}" alt="" decoding="async" loading="lazy" '
                f'referrerpolicy="no-referrer"{image_style}></span>'
            )
            source = _safe_identity_image_source(source_value)
            if source:
                credit = str(credit_value).strip() if credit_value is not None else ''
                credit = credit or "Wikimedia Commons"
                credit_label = '© Foto' if image_kind == 'tennis' else '© Logo'
                attribution = (
                    f'<a class="se-image-credit" href="{escape(source, quote=True)}" '
                    f'target="_blank" rel="noopener noreferrer" title="{escape(credit, quote=True)}" '
                    f'aria-label="Bildnachweis: {escape(credit, quote=True)}">{credit_label}</a>'
                )
        else:
            shield = f'<span class="se-shield" aria-hidden="true">{escape(initials)}</span>'
        return (f'<div class="se-team"><span class="se-identity">{shield}{attribution}</span>'
                f'<strong>{escape(name)}</strong></div>')
    return ('<div class="se-match">' + team(first, card.home_image, card.home_image_credit, card.home_image_source, card.home_image_crop)
        + f'<div class="se-match-time"><span>{escape(card.sport)}</span><b>VS</b>'
        + f'<span>{escape(card.scheduled_start_label)}</span></div>'
        + team(second, card.away_image, card.away_image_credit, card.away_image_source, card.away_image_crop) + '</div>')


def render_editorial_card_html(card: WettfinderCard, *, grouped=False, featured=False, supporting_fact='', show_form=True, include_match=False) -> str:
    """Sport-first customer facts; raw model notes stay on the card object."""
    has_match = not grouped or include_match
    head = render_match_header_html(card) if has_match else ''
    note = quote_display_note(card)
    quote_label = 'Letzte Quote' if card.price_code == 'STALE' else 'Quote'
    quote_note = f' title="{escape(note, quote=True)}"' if note else ''
    provenance = f'<small class="se-meta">{escape(note)}</small>' if note else ''
    quote_html = f'<div class="se-number se-number-quote"{quote_note}><span>{quote_label}</span><strong>{escape(format_decimal_odds(card.observed_odds))}</strong>{provenance}</div>'
    # The minimum odds and the price status belong on the first level: a reader
    # must see whether the shown quote is enough (audit 2026-10-16, H10/K5).
    threshold_html = ('<div class="se-number se-number-threshold" title="Preis, ab dem die vorsichtige '
                      'Modellrechnung 3 % Risiko-Erwartungswert erreicht; keine erwartete Buchmacherquote.">'
                      f'<span>Mindestquote</span><strong>{escape(format_decimal_odds(card.value_threshold))}</strong></div>')
    price_note = _PRICE_NOTES.get(card.price_code, 'Wettpreis separat prüfen.')
    status_text = (price_note if price_note.startswith(card.price_label)
                   else f'{card.price_label} · {price_note}')
    status_html = (f'<p class="se-price-status se-tone-{escape(card.price_tone, quote=True)}">'
                   f'<strong>{escape(card.price_label)}</strong>{escape(status_text[len(card.price_label):])}</p>')
    if floor_only_pricing():
        # Owner decision 23.10.2026: no bookmaker quotes, no price status and
        # no minimum-quote cell in the app; the 1.20 floor works only in the
        # background (docs/audits/2026-10-23-hauptauswahl-wahrscheinlichkeit.md).
        quote_html = ''
        threshold_html = ''
        status_html = ''
    if card.compact_analysis is not None:
        compact = card.compact_analysis
        if not supporting_fact and featured and _can_feature(card) and card.highlight_comparison is not None:
            supporting_fact = card.highlight_comparison.summary
        analysis_html = render_compact_analysis_html(compact,
            instance_key=card.key, show_form=show_form, show_summary=False)
        reason = '<p class="wf-analysis-short">' + escape(compact.summary) + '</p>'
        if supporting_fact:
            reason += '<p class="se-reason-support">' + escape(supporting_fact) + '</p>'
    else:
        analysis_html = _analysis_markup(card, featured=featured)
        reason = ''
    reason_html = ('<div class="se-reason"><h4>Die Auswahl im Kurzcheck</h4>' + reason + '</div>') if reason else ''
    secondary = grouped and not include_match
    if secondary:
        analysis_html = ('<details class="se-market-details"><summary>Analyse & Details</summary>'
                         + reason_html + analysis_html + '</details>')
        reason_html = ''
    return (
        f'<article class="wf-row se-card" data-key="{escape(card.key, quote=True)}"'
        + (' data-grouped="true"' if grouped else '')
        + f' aria-label="Modellprognose für {escape(card.public_event_label, quote=True)}">'
        + ('<div class="se-card-top">' + head if has_match else '<div class="se-card-top se-card-top-market">')
        + '<div class="se-pick-and-reason"><div class="se-pick"><div class="se-pick-label">'
        f'<span>{escape(card.market)}</span><strong>{escape(card.display_selection or card.selection)}</strong></div>'
        f'<div class="se-number"><span aria-label="Modellchance">Modell</span><strong>{escape(format_probability(card.model_probability))}</strong></div>'
        f'{quote_html}{threshold_html}</div>{status_html}{reason_html}</div></div>{analysis_html}</article>'
    )


def render_wettfinder_row_html(card: WettfinderCard, *, competition: object = None, featured: bool = False,
                               show_context: bool = True, event_lead: bool = False) -> str:
    """One selection as a flat RisikoBet-style row (owner 15.11.2026: Wettfinder „ganz wie RisikoBet“).

    Uses the RisikoBet row classes (``rb-row``) so both pages share one look. Sport, league and kickoff head the
    row; the pick, the model chance and the short reasons follow. Bookmaker prices stay out under ``floor``.
    The context summary is a small muted line, shown once per game (``show_context``), never a badge: live it is
    a long sentence that filled a pill on every market (15.11.2026 after release 20261115-2).
    """
    competition_text = _clean_text(competition, "")
    preview = 'Morgen · Vorschau' if card.next_day_preview else ''
    meta = " · ".join(part for part in (card.sport, competition_text, card.scheduled_start_label, preview) if part)
    if card.nhl_underdog:
        meta = "Außenseiterprofil · " + meta
    compact = card.compact_analysis
    basis = _clean_text(compact.summary if compact is not None else card.analysis_basis, "")
    caution = _clean_text(card.analysis_caution, "")
    event_label = card.public_event_label
    selection = card.display_selection or card.selection
    first, second = card.competitor_a, card.competitor_b
    if _token(card.sport) in {"eishockey", "ice_hockey"} and first and second and first != second:
        from sports_identity_media import participant_display_name

        # The ordinary list has no logo header. Use the same reviewed NHL
        # identities for its visible labels without rewriting the card.
        display_first, display_second = (
            participant_display_name("ice_hockey", name, team_id=team_id,
                fixture_source=card.fixture_source, competition=card.competition or competition_text)
            for name, team_id in ((first, card.competitor_a_id), (second, card.competitor_b_id))
        )
        if event_label == f"{first} vs {second}":
            event_label = f"{display_first} vs {display_second}"
        if selection == card.selected_competitor:
            if selection == first:
                selection = display_first
            elif selection == second:
                selection = display_second
    market_markup = f"<span>{escape(card.market)}</span>" if card.market and card.market != selection else ""
    # Catalog highlights get no visible quality badge (like the editorial cards); only a data attribute.
    reasons = ""
    if basis:
        reasons += '<span class="rb-row-pro"><b>Grundlage:</b> ' + escape(basis) + "</span>"
    if compact is not None and compact.football_goal_history:
        # Keep the mathematical complement separate from contrary evidence.
        # Data gaps are already available in the context and match details.
        risk = next((fact.value for fact in compact.facts if fact.label == 'Gegenrisiko'), '')
        contrary = next((fact.details[0] for fact in compact.facts
                         if fact.label == 'Gegenargument' and fact.details), '')
        if risk:
            reasons += '<span class="rb-row-risk"><b>Gegenrisiko:</b> ' + escape(risk) + "</span>"
        if contrary:
            reasons += '<span class="rb-row-contra"><b>Contra:</b> ' + escape(contrary) + "</span>"
    elif caution:
        reasons += '<span class="rb-row-contra"><b>Contra:</b> ' + escape(caution) + "</span>"
    if show_context and card.context_label and card.context_label != "ausstehend":
        reasons += '<span class="rb-row-missing">Kontext: ' + escape(card.context_label) + "</span>"
    football_80 = (event_lead and _token(card.sport) in {"fussball", "football"}
                   and 0.80 <= card.model_probability <= 1.0)
    # Rank and confidence are independent. Use the original model probability, never a quote.
    confidence = ""
    if (event_lead and card.statistically_verified and card.model_eligible and card.highlight_eligible
            and not (card.display_only or card.next_day_preview or card.quote_floor_excluded
                     or card.unvalidated_league_transfer)
            and 0.70 <= card.model_probability <= 1.0):
        confidence = "strong" if card.model_probability >= 0.80 else "good"
    return (
        f'<article class="rb-row wf-rb-row" data-key="{escape(card.key, quote=True)}" '
        + ('data-nhl-profile="true" ' if card.nhl_underdog else '')
        + ('data-event-lead="true" ' if event_lead else '')
        + ('data-football-80="true" ' if football_80 else '')
        + (f'data-confidence="{confidence}" ' if confidence else '')
        + ('data-featured="true" ' if featured else '')
        + f'aria-label="Modellprognose für {escape(event_label, quote=True)}">'
        '<div class="rb-row-event">'
        f'<span class="rb-row-meta">{escape(meta)}</span>'
        f"<strong>{escape(event_label)}</strong></div>"
        '<div class="rb-row-pick">'
        f"{market_markup}<strong>{escape(selection)}</strong></div>"
        '<div class="rb-row-probabilities"><span>Modell <strong>'
        f"{escape(format_probability(card.model_probability))}</strong></span></div>"
        f'<div class="rb-row-reasons">{reasons}</div>'
        "</article>"
    )


__all__ = [
    "render_editorial_card_html",
    "render_wettfinder_row_html",
    "render_match_header_html",
    "WettfinderCard",
    "WettfinderCatalog",
    "WettfinderFixtureGroup",
    "WettfinderReleaseOverlay",
    "build_wettfinder_card",
    "build_handball_wettfinder_card",
    "build_handball_line_cards",
    "build_volleyball_cards",
    "compose_wettfinder_catalog",
    "wettfinder_market_families",
    "wettfinder_overview",
    "group_wettfinder_games",
    "wettfinder_game_label",
    "plain_markdown",
    "format_decimal_odds",
    "format_probability",
    "format_scheduled_start",
    "render_compact_row_html",
    "render_top_card_html",
    "wettfinder_quote_binding_candidate",
    "wettfinder_recommendation_candidate",
]
