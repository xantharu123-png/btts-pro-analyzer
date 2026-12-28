"""Responsive BetBoy analysis workspace."""

import importlib
import hashlib
from functools import wraps
import logging
import math
import os
import sqlite3
import threading
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

import league_catalog as _league_catalog
from account_identity import account_scope_ready, ensure_account_scope
from customer_access import PAGE_FEATURES, bind_customer, require_feature
from legal_notice import render_legal_footer
from api_budget import APIBudgetPriority, api_football_get
from live_tip_surface import record_visible_analysis


_REQUIRED_LEAGUE_CATALOG_VERSION = 2
if getattr(_league_catalog, "CATALOG_VERSION", 0) < _REQUIRED_LEAGUE_CATALOG_VERSION:
    _league_catalog = importlib.reload(_league_catalog)

import advanced_analyzer as _advanced_analyzer
import alternative_markets_tab_extended as _alternative_markets
import challenge_15k as _challenge_15k
import football_recommendations as _football_recommendations
import scan_jobs

_REQUIRED_ANALYZER_MODULE_VERSION = 3
if getattr(_advanced_analyzer, "ANALYZER_MODULE_VERSION", 0) < _REQUIRED_ANALYZER_MODULE_VERSION:
    _advanced_analyzer = importlib.reload(_advanced_analyzer)

_REQUIRED_CHALLENGE_WORKSPACE_VERSION = 11
if getattr(_challenge_15k, "CHALLENGE_WORKSPACE_VERSION", 0) < _REQUIRED_CHALLENGE_WORKSPACE_VERSION:
    _challenge_15k = importlib.reload(_challenge_15k)

_REQUIRED_MARKET_WORKFLOW_VERSION = 12
if getattr(_alternative_markets, "MARKET_WORKFLOW_VERSION", 0) < _REQUIRED_MARKET_WORKFLOW_VERSION:
    _alternative_markets = importlib.reload(_alternative_markets)

_REQUIRED_FOOTBALL_RECOMMENDATIONS_VERSION = 3
if (
    getattr(_football_recommendations, "FOOTBALL_RECOMMENDATIONS_VERSION", 0)
    < _REQUIRED_FOOTBALL_RECOMMENDATIONS_VERSION
):
    _football_recommendations = importlib.reload(_football_recommendations)

AdvancedBTTSAnalyzer = _advanced_analyzer.AdvancedBTTSAnalyzer
ML_FEATURE_NAMES = _advanced_analyzer.ML_FEATURE_NAMES
ML_MODEL_PATH = _advanced_analyzer.ML_MODEL_PATH
create_alternative_markets_tab_extended = (
    _alternative_markets.create_alternative_markets_tab_extended
)
render_challenge_15k = _challenge_15k.render_challenge_15k
live_football_candidate = _football_recommendations.live_football_candidate
prematch_btts_candidate = _football_recommendations.prematch_btts_candidate
red_card_candidate = _football_recommendations.red_card_candidate

from bet_finder_ui import (
    evaluate_reference_price,
    render_model_selection,
    render_tip_bookmark,
    render_price_decision,
)
from betting_math import BETTING_POLICY_VERSION
from ev_signal_sources import (
    AutomatedWettfinderStatus,
    ModelSignal,
    TENNIS_NEXT_DAY_PREVIEW_SOURCE,
    automated_wettfinder_snapshot,
    listed_next_day_signal,
    tennis_next_day_preview,
)
from ui_components import plain_german, scan_progress_fragment
from config_loader import load_app_config
from date_context import ZURICH_TIMEZONE, format_zurich_time, german_date_window, zurich_today
from manual_search_filters import SearchFilters, render_search_filters
from manual_search_results import esports_search_results
from tip_display_order import START_TIME, display_order_control, ordered_event_rows, recommendation_probability
from league_catalog import ALTERNATIVE_MARKET_LEAGUES, ANALYZER_LEAGUE_IDS
from multi_sport_recommendations import (
    EVIDENCE_RELEASED,
    RecommendationCandidate,
    build_candidate,
)
from wettfinder_surface import (
    WettfinderReleaseOverlay,
    wettfinder_market_families,
    best_wettfinder_by_market,
    build_handball_wettfinder_card,
    build_handball_line_cards,
    build_volleyball_cards,
    build_wettfinder_card,
    compose_wettfinder_catalog,
    meets_min_probability,
    ordered_wettfinder_games, page_event_lead_keys, wettfinder_overview, WETTFINDER_GAMES_PER_PAGE,
    WETTFINDER_MIN_CHANCE_DEFAULT,
    render_compact_row_html,
    render_top_card_html,
    render_editorial_card_html,
    render_match_header_html,
    render_wettfinder_row_html,
    plain_markdown,
    format_probability,
    wettfinder_quote_binding_candidate,
    wettfinder_recommendation_candidate,
)


PAGE_INFO = {
    "Wettfinder": (
        "Wettfinder",
        "Statistische Auswahlen und ihre Datengrundlage.",
    ),
    "RisikoBet": (
        "RisikoBet",
        "Außenseiter-Szenarien mit Chancen und Gegenrisiken.",
    ),
    "Live": (
        "Live Wettfinder",
        "Live-Auswahlen zum aktuellen Spielstand.",
    ),
    "15K": (
        "15K Challenge",
        "Dein nächstes Challenge-Ticket.",
    ),
    "Meine Tipps": (
        "Meine Tipps",
        "Deine Wetten und Ergebnisse.",
    ),
}

MAIN_PAGES = ("Wettfinder", "RisikoBet", "Live", "15K", "Meine Tipps")
AREA_OPTIONS = (
    "Automatisch", "Eigene Suche", "RisikoBet", "Doublebet", "15K", "Live", "Meine Tipps",
)
LEGACY_PAGE_ALIASES = {
    "Spiele": "Wettfinder",
    "Märkte": "Wettfinder",
    "Wett-Check": "Wettfinder",
    "Multi-Sport": "Wettfinder",
    "Tennis": "Wettfinder",
    "15K Challenge": "15K",
}

# Seiten mit Hintergrund-Scans: Läuft einer dieser Jobs, dreht in der
# Sidebar neben dem Seitennamen ein Rädchen (CSS, siehe _scan_spinner_css).
PAGE_SCAN_JOBS = {
    "Wettfinder": (
        "prematch",
        "markets",
        "tennis",
        "multi_sport",
        "multi_sport_basketball",
        "multi_sport_eishockey",
        "multi_sport_tennis",
        "multi_sport_cricket",
        "multi_sport_esport",
    ),
    # RisikoBet liest ausschließlich den vom planmäßigen Wettfinder-Lauf
    # veröffentlichten Modellstand. Der Tab selbst startet keinen Providerjob.
    "RisikoBet": (),
    "Live": ("live", "red_cards"),
    "15K": ("challenge_15k",),
    "Meine Tipps": (),
}

PREMATCH_SNAPSHOT_VERSION = 4
LIVE_SNAPSHOT_VERSION = 5
RED_CARD_SNAPSHOT_VERSION = 4
DEFAULT_PREMATCH_LEAGUES = ("BL1", "PL", "PD")
LIVE_QUALITY_LABELS = {
    "LOW": "Basis: teilweise Daten",
    "MEDIUM": "Streng: Live-xG + Prematch",
}
LIVE_DATA_BASIS_OPTIONS = (
    "Streng: Live-xG + Prematch (empfohlen)",
    "Basis: teilweise Daten",
)
LIVE_MARKET_OPTIONS = ("BTTS", "Noch ein Tor", "Team trifft noch")
MULTI_SPORT_OPTIONS = (
    "Basketball",
    "Eishockey",
    "Tennis",
    "Cricket",
    "E-Sport",
)
FINDER_SINGLE_SPORT_OPTIONS = (
    "Fußball",
    "Tennis",
    "Basketball",
    "Eishockey",
    "Cricket",
    "E-Sport",
)
FINDER_SPORT_OPTIONS = ("Alle", *FINDER_SINGLE_SPORT_OPTIONS)
FINDER_AUTOMATIC_SPORT_OPTIONS = (*FINDER_SPORT_OPTIONS, "Handball", "Volleyball")
FINDER_SPORT_CAPABILITIES = {
    "Fußball": "Pre-Match-Modell mit Markt- und Kontextprüfung.",
    "Tennis": "Pre-Match-Modell mit Belag- und Formdaten.",
    "Basketball": "Live-Modell; vor Spielbeginn nur Spielplan, keine Prognose.",
    "Eishockey": "Live-Modell; vor Spielbeginn nur Spielplan, keine Prognose.",
    "Cricket": "Nur Spielplan; derzeit kein validiertes Wettmodell.",
    "E-Sport": "Modellprognosen mit dokumentierter Datenlage.",
}
SEARCH_HORIZONS = {
    "Heute": 0,
    "3 Tage voraus": 3,
    "7 Tage voraus": 7,
    "14 Tage voraus": 14,
}
# Backward-compatible name for callers/tests from the football-only rollout.
FOOTBALL_SEARCH_HORIZONS = SEARCH_HORIZONS
MULTI_SPORT_FILTER_OPTIONS = {
    "Basketball": ("Alle Ligen", "NBA", "EuroLeague"),
    "E-Sport": ("Alle Spiele", "CS2", "LoL", "Dota2", "Valorant"),
}


def _league_label_for_code(league_code: str) -> str:
    """Format a league code using catalog symbols present before this release."""
    code = str(league_code).upper()
    league_id = ANALYZER_LEAGUE_IDS.get(code)
    return ALTERNATIVE_MARKET_LEAGUES.get(league_id, code)


def _get_supabase_url() -> Optional[str]:
    """Return the configured PostgreSQL URL when available."""
    return load_app_config(st).supabase_db_url


def _freemode_enabled() -> bool:
    """Research display flag; recommendation vetoes always remain active."""
    try:
        return bool(load_app_config(st).freemode)
    except Exception:
        return False


def _session_scope_id() -> str:
    return scan_jobs.session_scope(st.session_state)


def _job_key(name: str) -> str:
    return scan_jobs.scoped_key(name, _session_scope_id())


def _finder_sports_for_selection(sport: str) -> tuple[str, ...]:
    if sport == "Alle":
        return FINDER_SINGLE_SPORT_OPTIONS
    if sport not in FINDER_SINGLE_SPORT_OPTIONS:
        raise ValueError(f"Unbekannte Sportart: {sport}")
    return (sport,)


def _sport_capability_text(sport: str) -> str:
    try:
        return FINDER_SPORT_CAPABILITIES[sport]
    except KeyError as exc:
        raise ValueError(f"Unbekannte Sportart: {sport}") from exc


def _multi_sport_job_name(sport: str) -> str:
    key_parts = {
        "Basketball": "basketball",
        "Eishockey": "eishockey",
        "Tennis": "tennis",
        "Cricket": "cricket",
        "E-Sport": "esport",
    }
    try:
        return f"multi_sport_{key_parts[sport]}"
    except KeyError as exc:
        raise ValueError(f"Unbekannte Sportart: {sport}") from exc


_ANALYZER_LOCKS_GUARD = threading.Lock()
_ANALYZER_LOCKS: dict[int, threading.RLock] = {}


def _serialized_analyzer(position: int = 0):
    """Serialize mutable analyzer access while keeping unrelated jobs parallel."""
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            analyzer = (
                args[position]
                if len(args) > position
                else kwargs.get("analyzer")
            )
            if analyzer is None:
                return fn(*args, **kwargs)
            analyzer_id = id(analyzer)
            with _ANALYZER_LOCKS_GUARD:
                lock = _ANALYZER_LOCKS.setdefault(
                    analyzer_id,
                    threading.RLock(),
                )
            with lock:
                return fn(*args, **kwargs)

        return wrapped

    return decorate


def _get_db_connection(db_path: str = "betboy_data.db"):
    """Open the configured PostgreSQL database or the local SQLite fallback."""
    supabase_url = _get_supabase_url()
    if supabase_url:
        try:
            import psycopg2

            return psycopg2.connect(supabase_url)
        except ImportError:
            print("WARNING: psycopg2 is not installed")
        except Exception as exc:
            print(f"WARNING: PostgreSQL connection error: {exc}")
    from db_paths import LEGACY_DB_NAME, PRIMARY_DB_NAME, ensure_primary_db

    if db_path in (LEGACY_DB_NAME, PRIMARY_DB_NAME):
        db_path = ensure_primary_db()
    return sqlite3.connect(db_path)


def _format_optional(value, decimals: int = 1, suffix: str = "") -> str:
    """Format observed or model values without inventing a fallback."""
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{decimals}f}{suffix}"
    except (TypeError, ValueError):
        return "n/a"


def _numeric_or_zero(value) -> float:
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _format_snapshot_time(value: Optional[str]) -> str:
    return format_zurich_time(value, seconds=True)


def _snapshot_age_seconds(
    value: Optional[str],
    *,
    now: Optional[datetime] = None,
) -> Optional[float]:
    if not value:
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if timestamp.tzinfo is None:
        return None
    reference = now or datetime.now().astimezone()
    if reference.tzinfo is None:
        return None
    return (reference.astimezone() - timestamp.astimezone()).total_seconds()


def _scope_signature(
    leagues: list[str],
    days_ahead: int,
    search_date: Optional[date] = None,
) -> dict:
    start_date = search_date or zurich_today()
    if isinstance(start_date, datetime) or not isinstance(start_date, date):
        raise ValueError("search_date must be a date")
    return {
        "leagues": sorted(str(league) for league in leagues),
        "days_ahead": int(days_ahead),
        "start_date": start_date.isoformat(),
    }


def _prematch_window_label(
    scope: object,
    *,
    today: Optional[date] = None,
) -> str:
    if not isinstance(scope, dict):
        return "unbekannt"
    return german_date_window(
        scope.get("start_date"),
        scope.get("days_ahead"),
        today=today or zurich_today(),
    )


def _percent_series(series: pd.Series) -> pd.Series:
    """Normalize percentages that arrive as strings or zero-to-one values."""
    cleaned = series.astype(str).str.rstrip("%").str.strip()
    numeric = pd.to_numeric(cleaned, errors="coerce")
    return numeric.map(lambda value: value * 100 if pd.notna(value) and abs(value) <= 1 else value)


def _segmented(label: str, options: list[str], key: str, default: str) -> str:
    """Use a segmented control with a radio fallback for older Streamlit builds."""
    if hasattr(st, "segmented_control"):
        value = st.segmented_control(
            label,
            options,
            default=default,
            key=key,
            selection_mode="single",
        )
        return value or default
    return st.radio(label, options, index=options.index(default), horizontal=True, key=key)


# Owner 15.11.2026 „ganz wie RisikoBet“: the Wettfinder game list reuses the RisikoBet row styles. The RisikoBet
# section of the stylesheet is copied once with the Wettfinder container keys, so both pages keep one look.
_RISK_ROW_KEYS_FOR_WETTFINDER = (
    ("st-key-riskobet_page", "st-key-wettfinder_v2_additional"),
    ("st-key-riskobet_additional_row_", "st-key-wettfinder_game_row_"),
    # Owner 17.11.2026: also the RisikoBet card grid. The detail block gets its few rules by name below; the
    # RisikoBet action rules include a two-column grid that must never reach table, lines and drawer.
    ("st-key-riskobet_featured_grid", "st-key-wettfinder_game_grid"),
)
_WETTFINDER_RISK_ROW_EXTRA = """
        /* Wettfinder cards share the main column with the rail: two row columns, reasons below. */
        .st-key-wettfinder_v2_additional .rb-row {
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }

        .st-key-wettfinder_v2_additional .wf-rb-row[data-event-lead="true"][data-confidence] {
            border-radius: 8px;
            padding: 0.75rem;
            box-sizing: border-box;
        }

        .st-key-wettfinder_v2_additional .wf-rb-row[data-event-lead="true"][data-confidence="good"] {
            background-color: #eaf6ee;
        }

        .st-key-wettfinder_v2_additional .wf-rb-row[data-event-lead="true"][data-confidence="strong"] {
            background-color: #c6e9d1;
            box-shadow: inset 4px 0 0 #16784b;
        }

        .st-key-wettfinder_v2_additional .wf-rb-row[data-nhl-profile] {
            padding: 0.75rem 0.85rem;
            border-radius: 8px;
            box-sizing: border-box;
            background: #e9f5fc;
            box-shadow: inset 4px 0 0 #1476a2;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_additional .wf-rb-row[data-nhl-profile] .rb-row-meta {
            color: #115979;
            font-weight: 700;
        }

        .st-key-wettfinder_v2_additional .wf-rb-row[data-football-80="true"][data-confidence="strong"] .rb-row-probabilities strong,
        .st-key-wettfinder_v2_additional .wf-rb-row[data-confidence="strong"] .rb-row-probabilities strong {
            background-color: #154d39;
            color: white;
            padding: 0.12em 0.45em;
            border-radius: 5px;
            white-space: nowrap;
        }

        .st-key-wettfinder_v2_additional .rb-row-reasons {
            grid-column: 1 / -1;
        }

        /* The page layout sets a wide gap between main column and rail; the card grid keeps the RisikoBet gap. */
        .st-key-editorial_auto_layout .st-key-wettfinder_game_grid [data-testid="stHorizontalBlock"] {
            align-items: stretch;
            gap: 0.9rem !important;
        }

        /* Like a RisikoBet card: no line above the first row; a line only separates further markets of the game.
           Streamlit may wrap each container, so both shapes of the first child are named. */
        [class*="st-key-wettfinder_game_row_"] > :first-child > [class*="st-key-wettfinder_v2_game_market_"],
        [class*="st-key-wettfinder_game_row_"] > [class*="st-key-wettfinder_v2_game_market_"]:first-child {
            border-top: 0;
            padding-top: 0;
        }

        /* Keep the two closed disclosure controls grouped at the top of each game. */
        [class*="st-key-wettfinder_game_details_"] {
            min-width: 0;
        }

        [class*="st-key-wettfinder_game_details_"] [data-testid="stExpander"] {
            min-width: 0;
            width: 100%;
        }

        [class*="st-key-wettfinder_game_details_"] [data-testid="stExpander"] details > summary {
            min-height: 44px;
        }

        .st-key-wettfinder_game_grid .form-heading h4 [data-testid="stHeaderActionElements"] {
            display: none;
        }

        /* From 1081 px two cards share the main column: there the table heading is a little smaller, so its
           switch stays on the same line. Below, one card per row and phones keep the sizes of the RisikoBet page. */
        @media (min-width: 1081px) {
            .st-key-wettfinder_game_grid .form-heading h4 {
                font-size: 1.4rem !important;
            }
        }

        /* „Tipp merken“ is a small pill under its row, not a bar across the card. */
        .st-key-wettfinder_v2_additional [class*="st-key-bookmark_"] button {
            border-radius: 999px !important;
            padding: 0 1rem;
            width: auto !important;
        }

        .st-key-wettfinder_v2_additional [class*="st-key-bookmark_"] button p {
            font-size: 0.8rem;
        }

        @media (max-width: 760px) {
            .st-key-wettfinder_v2_additional .rb-row {
                grid-template-columns: 1fr;
            }
        }
"""


def _with_wettfinder_risk_rows(css: str) -> str:
    start = css.index("/* --- RisikoBet: flat, price-independent decision surface --- */")
    end = css.index("/* --- Shared area navigation", start)
    section = css[start:end]
    for old, new in _RISK_ROW_KEYS_FOR_WETTFINDER:
        section = section.replace(old, new)
    copy = "/* --- Wettfinder rows in the RisikoBet look --- */\n" + section + _WETTFINDER_RISK_ROW_EXTRA
    return css.replace("</style>", copy + "        </style>", 1)


def _apply_app_styles() -> None:
    css = """
        <style>
        :root {
            --bb-ink: #202428;
            --bb-muted: #66707a;
            --bb-line: #dfe3e7;
            --bb-surface: #ffffff;
            --bb-canvas: #f6f7f8;
            --bb-green: #16784b;
            --bb-red: #b4232f;
            --bb-amber: #a45f00;
        }

        html, body, [class*="css"] {
            letter-spacing: 0 !important;
        }

        body, [data-testid="stAppViewContainer"] {
            background: var(--bb-canvas);
            color: var(--bb-ink);
            overflow-x: hidden;
        }

        [data-testid="stMain"] .block-container {
            max-width: 1380px;
            padding: 3rem 1.5rem 3rem;
        }

        [data-testid="stSidebar"] {
            border-right: 1px solid var(--bb-line);
            background: var(--bb-surface);
        }

        [data-testid="stSidebarContent"] {
            padding-top: 1rem;
        }

        h1 {
            color: var(--bb-ink);
            font-size: 2rem !important;
            line-height: 1.15 !important;
            margin-bottom: 0.25rem !important;
        }

        h2 {
            color: var(--bb-ink);
            font-size: 1.35rem !important;
            line-height: 1.25 !important;
        }

        h3 {
            color: var(--bb-ink);
            font-size: 1.05rem !important;
            line-height: 1.3 !important;
        }

        p, label, [data-testid="stMarkdownContainer"] {
            overflow-wrap: anywhere;
        }

        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p {
            max-width: 100%;
            overflow-wrap: anywhere;
            white-space: normal !important;
        }

        .bb-context {
            color: var(--bb-green);
            font-size: 0.75rem;
            font-weight: 750;
            letter-spacing: 0 !important;
            margin: 0 0 0.25rem;
            text-transform: uppercase;
        }

        .bb-status {
            align-items: center;
            color: var(--bb-ink);
            display: flex;
            font-size: 0.88rem;
            gap: 0.55rem;
            margin: 0.35rem 0;
        }

        .bb-dot {
            background: var(--bb-green);
            border-radius: 50%;
            flex: 0 0 0.55rem;
            height: 0.55rem;
            width: 0.55rem;
        }

        .bb-dot.warn { background: var(--bb-amber); }
        .bb-dot.error { background: var(--bb-red); }

        .bb-challenge-grid {
            display: grid;
            gap: 1rem;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            margin-top: 0.35rem;
        }

        .bb-challenge-stat {
            border-top: 2px solid var(--bb-line);
            min-width: 0;
            padding: 0.7rem 0 0.25rem;
        }

        .bb-challenge-label {
            color: var(--bb-ink);
            font-size: 0.88rem;
            margin-bottom: 0.35rem;
        }

        .bb-challenge-value {
            color: var(--bb-ink);
            font-size: 1.55rem;
            line-height: 1.2;
            overflow-wrap: anywhere;
        }

        [data-testid="stMetric"] {
            border-top: 2px solid var(--bb-line);
            padding: 0.7rem 0 0.15rem;
        }

        [data-testid="stMetricValue"] {
            color: var(--bb-ink);
            font-size: 1.55rem;
            line-height: 1.2;
            overflow-wrap: anywhere;
            white-space: normal;
        }

        [data-testid="stButton"] button,
        [data-testid="stFormSubmitButton"] button,
        [data-baseweb="button-group"] button {
            border-radius: 6px !important;
            min-height: 2.75rem;
        }

        [data-testid="stButton"] button p,
        [data-testid="stFormSubmitButton"] button p {
            white-space: normal;
        }

        [data-testid="stDataFrame"],
        [data-testid="stTable"] {
            border: 1px solid var(--bb-line);
            border-radius: 6px;
            overflow: hidden;
        }

        [data-testid="stAlert"] {
            border-radius: 6px;
        }

        [data-baseweb="button-group"] {
            flex-wrap: wrap;
        }

        div[data-baseweb="select"] > div,
        [data-testid="stNumberInput"] input,
        [data-testid="stTextInput"] input,
        [data-testid="stDateInput"] input {
            min-height: 2.75rem;
        }

        .stPlotlyChart,
        [data-testid="stDataFrame"] {
            max-width: 100%;
            overflow-x: auto;
        }

        /* --- Edge / EV badges; edge is diagnostic, risk-EV drives price status --- */
        .bb-edge-badge {
            border-radius: 6px;
            display: inline-block;
            font-size: 0.95rem;
            font-weight: 650;
            margin: 0.15rem 0.4rem 0.15rem 0;
            padding: 0.35rem 0.7rem;
        }
        .bb-edge-label {
            font-size: 0.75rem;
            font-weight: 750;
            opacity: 0.75;
            text-transform: uppercase;
        }
        .bb-edge-strong { background: #e3f3ea; color: #16784b; }
        .bb-edge-ok { background: #fdf3e0; color: #a45f00; }
        .bb-edge-weak { background: #fbe9ea; color: #b4232f; }
        .bb-edge-none { background: #eceef0; color: #66707a; }

        /* --- Informative empty states --- */
        .bb-empty {
            background: var(--bb-surface);
            border: 1px solid var(--bb-line);
            border-radius: 8px;
            margin: 0.5rem 0 1rem;
            padding: 1.1rem 1.25rem;
        }
        .bb-empty-title {
            color: var(--bb-ink);
            font-size: 1.05rem;
            font-weight: 700;
            margin-bottom: 0.5rem;
        }
        .bb-empty-steps {
            color: var(--bb-muted);
            list-style: none;
            margin: 0 0 0.6rem;
            padding: 0;
        }
        .bb-empty-steps li {
            align-items: center;
            display: flex;
            gap: 0.55rem;
            margin: 0.3rem 0;
        }
        .bb-empty-step-num {
            align-items: center;
            background: var(--bb-green);
            border-radius: 50%;
            color: #ffffff;
            display: inline-flex;
            flex: 0 0 1.3rem;
            font-size: 0.78rem;
            font-weight: 700;
            height: 1.3rem;
            justify-content: center;
            width: 1.3rem;
        }
        .bb-empty-duration {
            color: var(--bb-muted);
            font-size: 0.82rem;
            margin-bottom: 0.8rem;
        }
        .bb-empty-example {
            background: var(--bb-canvas);
            border: 1px dashed var(--bb-line);
            border-radius: 6px;
            padding: 0.6rem 0.8rem;
        }
        .bb-empty-example-tag {
            color: var(--bb-green);
            display: block;
            font-size: 0.72rem;
            font-weight: 750;
            margin-bottom: 0.2rem;
            text-transform: uppercase;
        }
        .bb-empty-example-line {
            color: var(--bb-ink);
            font-weight: 650;
        }
        .bb-empty-example-pick {
            color: var(--bb-muted);
            font-size: 0.88rem;
        }

        /* --- 15K milestone bar (log scale) --- */
        .bb-mile-wrap {
            margin: 1.4rem 0 2.6rem;
            padding-top: 0.4rem;
            position: relative;
        }
        .bb-mile-track {
            background: #e4e7ea;
            border-radius: 4px;
            height: 10px;
            position: relative;
        }
        .bb-mile-fill {
            background: var(--bb-green);
            border-radius: 4px;
            height: 100%;
            transition: width 0.4s ease;
        }
        .bb-mile-marker {
            position: absolute;
            top: -3px;
            transform: translateX(-50%);
        }
        .bb-mile-marker.bb-align-right {
            transform: translateX(-100%);
        }
        .bb-mile-marker.bb-align-right .bb-mile-tick {
            margin: 0 0 0 auto;
        }
        .bb-mile-marker.bb-align-right .bb-mile-label {
            text-align: right;
        }
        .bb-mile-tick {
            background: var(--bb-muted);
            height: 16px;
            margin: 0 auto;
            width: 2px;
        }
        .bb-mile-marker.passed .bb-mile-tick {
            background: var(--bb-green);
        }
        .bb-mile-label {
            color: var(--bb-muted);
            font-size: 0.72rem;
            margin-top: 3px;
            text-align: center;
            white-space: nowrap;
        }
        .bb-mile-marker.passed .bb-mile-label {
            color: var(--bb-green);
            font-weight: 700;
        }
        .bb-mile-current {
            position: absolute;
            top: -6px;
            transform: translateX(-50%);
        }
        .bb-mile-current.bb-align-left {
            transform: none;
        }
        .bb-mile-current.bb-align-left .bb-mile-dot {
            margin: 0;
        }
        .bb-mile-current.bb-align-left .bb-mile-current-label {
            margin-left: -3px;
        }
        .bb-mile-current.bb-align-right {
            transform: translateX(-100%);
        }
        .bb-mile-current.bb-align-right .bb-mile-dot {
            margin: 0 0 0 auto;
        }
        .bb-mile-current.bb-align-right .bb-mile-current-label {
            margin-right: -3px;
        }
        .bb-mile-dot {
            background: #ffffff;
            border: 3px solid var(--bb-green);
            border-radius: 50%;
            height: 16px;
            margin: 0 auto;
            width: 16px;
        }
        .bb-mile-current-label {
            background: var(--bb-green);
            border-radius: 4px;
            color: #ffffff;
            font-size: 0.75rem;
            font-weight: 700;
            margin-top: 5px;
            padding: 2px 6px;
            white-space: nowrap;
        }

        /* --- Wettfinder V2: scoped decision surface --- */
        .st-key-wettfinder_v2_page {
            max-width: 100%;
            min-width: 0;
            overflow-x: clip;
        }

        .st-key-wettfinder_v2_page *,
        .st-key-wettfinder_v2_page *::before,
        .st-key-wettfinder_v2_page *::after {
            box-sizing: border-box;
        }

        .st-key-wettfinder_v2_mode {
            margin: 0.45rem 0 1rem;
            max-width: 31rem;
        }

        .st-key-wettfinder_v2_mode [data-testid="stWidgetLabel"],
        .st-key-wettfinder_v2_sports [data-testid="stWidgetLabel"] {
            display: none;
        }

        .st-key-wettfinder_v2_mode [data-baseweb="button-group"] {
            background: #e8eeeb;
            border-radius: 12px;
            display: flex;
            gap: 0.25rem;
            padding: 0.25rem;
            width: 100%;
        }

        .st-key-wettfinder_v2_mode [data-baseweb="button-group"] button {
            border: 0 !important;
            border-radius: 9px !important;
            flex: 1 1 0;
            min-height: 44px;
        }

        .st-key-wettfinder_v2_section_header {
            margin-top: 0.2rem;
        }

        .st-key-wettfinder_v2_page .wf-section-heading,
        .st-key-wettfinder_v2_page .wf-additional-heading {
            margin-bottom: 0.45rem;
        }

        .st-key-wettfinder_v2_page .wf-section-heading h2,
        .st-key-wettfinder_v2_page .wf-additional-heading h2 {
            font-size: 1.18rem !important;
            margin: 0 !important;
        }

        .st-key-wettfinder_v2_page .wf-section-heading p,
        .st-key-wettfinder_v2_page .wf-additional-heading p {
            color: var(--bb-muted);
            font-size: 0.82rem;
            margin: 0.2rem 0 0;
        }

        .st-key-wettfinder_v2_sports {
            margin-bottom: 0.85rem;
        }

        .st-key-wettfinder_v2_sports [data-baseweb="button-group"] {
            background: transparent;
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
        }

        .st-key-wettfinder_v2_sports [data-baseweb="button-group"] button {
            border: 1px solid var(--bb-line) !important;
            border-radius: 999px !important;
            flex: 0 0 auto;
            min-height: 44px;
            padding-left: 0.95rem !important;
            padding-right: 0.95rem !important;
        }

        .st-key-wettfinder_v2_sports [data-baseweb="button-group"] button[aria-pressed="true"] {
            background: #12251d !important;
            color: #ffffff !important;
        }

        .st-key-wettfinder_v2_top_grid {
            margin-bottom: 1.8rem;
            min-width: 0;
        }

        .st-key-wettfinder_v2_top_grid > [data-testid="stVerticalBlock"] > [data-testid="stHorizontalBlock"],
        .st-key-wettfinder_v2_top_grid [data-testid="stHorizontalBlock"] {
            align-items: stretch;
            flex-wrap: wrap;
            gap: 0.9rem;
        }

        .st-key-wettfinder_v2_top_grid [data-testid="stColumn"] {
            display: flex;
            min-width: 0 !important;
        }

        .st-key-wettfinder_v2_top_grid [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
            width: 100%;
        }

        [class*="st-key-wettfinder_v2_top_card_"] {
            background: var(--bb-surface);
            border: 1px solid var(--bb-line);
            border-radius: 17px;
            box-shadow: 0 10px 28px rgba(26, 54, 42, 0.055);
            height: 100%;
            min-width: 0;
            padding: 1rem;
            width: 100%;
        }

        [class*="st-key-wettfinder_v2_top_card_"] > [data-testid="stVerticalBlock"] {
            display: flex;
            flex-direction: column;
            height: 100%;
        }

        .st-key-wettfinder_v2_page .wf-top-card,
        .st-key-wettfinder_v2_page .wf-row {
            color: var(--bb-ink);
            min-width: 0;
        }

        .st-key-wettfinder_v2_page .wf-status-row {
            align-items: center;
            display: flex;
            flex-wrap: wrap;
            gap: 0.35rem;
            margin-bottom: 1rem;
            min-width: 0;
        }

        .st-key-wettfinder_v2_page .wf-badge {
            border-radius: 999px;
            display: inline-flex;
            font-size: 0.7rem;
            font-weight: 800;
            line-height: 1;
            padding: 0.42rem 0.58rem;
            text-transform: uppercase;
        }

        .st-key-wettfinder_v2_page .wf-badge-top {
            background: #13231d;
            border-radius: 7px;
            color: #ffffff;
        }

        .st-key-wettfinder_v2_page .wf-badge-price {
            margin-left: auto;
        }

        .st-key-wettfinder_v2_page .wf-evidence-positive,
        .st-key-wettfinder_v2_page .wf-price-positive {
            background: #dff2e7;
            color: #11623e;
        }

        .st-key-wettfinder_v2_page .wf-evidence-neutral {
            background: #e5f0f7;
            color: #16577e;
        }

        .st-key-wettfinder_v2_page .wf-evidence-warning,
        .st-key-wettfinder_v2_page .wf-price-warning {
            background: #fff0cc;
            color: #7a4800;
        }

        .st-key-wettfinder_v2_page .wf-evidence-muted,
        .st-key-wettfinder_v2_page .wf-price-muted {
            background: #edf0f1;
            color: #53606a;
        }

        .st-key-wettfinder_v2_page .wf-meta {
            color: #52665c;
            font-size: 0.78rem;
            font-weight: 650;
            margin: 0 0 0.35rem;
        }

        .st-key-wettfinder_v2_page .wf-event {
            font-size: 1.02rem !important;
            line-height: 1.25 !important;
            margin: 0 0 0.75rem !important;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-market {
            color: #66766e;
            font-size: 0.75rem;
            font-weight: 800;
            letter-spacing: 0.02em !important;
            margin: 0 0 0.2rem;
            text-transform: uppercase;
        }

        .st-key-wettfinder_v2_page .wf-selection {
            color: #0f6a42;
            font-size: 1rem;
            font-weight: 800;
            margin: 0 0 0.9rem;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-primary-probability {
            align-items: center;
            background: #edf5f1;
            border-radius: 11px;
            display: flex;
            gap: 0.65rem;
            justify-content: space-between;
            margin-bottom: 0.7rem;
            min-height: 3.35rem;
            padding: 0.65rem 0.75rem;
        }

        .st-key-wettfinder_v2_page .wf-primary-probability span {
            color: #42564c;
            font-size: 0.76rem;
            font-weight: 650;
        }

        .st-key-wettfinder_v2_page .wf-primary-probability strong {
            color: #0d7045;
            flex: 0 0 auto;
            font-size: 1.45rem;
            line-height: 1;
        }

        .st-key-wettfinder_v2_page .wf-metric-grid {
            display: grid;
            gap: 0.5rem;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            margin-bottom: 0.75rem;
        }

        .st-key-wettfinder_v2_page .wf-metric {
            border-top: 2px solid #dbe4df;
            min-width: 0;
            padding-top: 0.45rem;
        }

        .st-key-wettfinder_v2_page .wf-metric-label,
        .st-key-wettfinder_v2_page .wf-metric-note {
            color: var(--bb-muted);
            display: block;
            font-size: 0.7rem;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-metric strong {
            display: block;
            font-size: 0.92rem;
            margin-top: 0.1rem;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-price-note {
            border-left: 3px solid var(--bb-amber);
            border-radius: 8px;
            font-size: 0.76rem;
            line-height: 1.45;
            margin: 0 0 0.65rem;
            padding: 0.55rem 0.65rem;
        }

        .st-key-wettfinder_v2_page .wf-price-note-positive {
            background: #e5f4eb;
            border-left-color: var(--bb-green);
            color: #155f3d;
        }

        .st-key-wettfinder_v2_page .wf-price-note-warning {
            background: #fff3d6;
            color: #714300;
        }

        .st-key-wettfinder_v2_page .wf-price-note-muted {
            background: #f3f4f4;
            border-left-color: #89939a;
            color: #4d5961;
        }

        .st-key-wettfinder_v2_page .wf-analysis {
            grid-column: 1 / -1;
            min-width: 0;
            color: #334a3f;
            font-size: 0.84rem;
            line-height: 1.5;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-analysis h4 {
            color: #254737;
            font-size: 0.84rem;
            font-weight: 750;
            margin: 0 0 0.35rem;
        }

        .st-key-wettfinder_v2_page .wf-analysis p {
            margin: 0;
        }

        .st-key-wettfinder_v2_page .wf-analysis .wf-analysis-caution {
            color: #655136;
            font-size: 0.8rem;
            margin-top: 0.4rem;
        }

        .st-key-wettfinder_v2_page .wf-analysis .wf-analysis-samples {
            color: var(--bb-muted);
            font-size: 0.74rem;
            margin-top: 0.4rem;
        }

        .wf-analysis-short { font-weight: 650; }
        .wf-facts {
            display: flex; flex-wrap: wrap; gap: 0.4rem;
            margin: 0.55rem 0; min-width: 0;
        }
        .wf-fact {
            border: 1px solid #d5e0d9; border-radius: 8px;
            background: #f3f7f4; color: #264735;
            font-size: 0.76rem; min-width: 0; max-width: 100%;
            box-sizing: border-box; overflow-wrap: anywhere;
        }
        span.wf-fact { padding: 0.45rem 0.6rem; }
        details.wf-fact > summary {
            cursor: pointer; list-style: none; padding: 0.45rem 0.6rem;
            min-height: 44px; display: flex; align-items: center;
            flex-wrap: wrap; gap: 0.3rem; box-sizing: border-box;
        }
        details.wf-fact > summary::-webkit-details-marker { display: none; }
        details.wf-fact > summary::after { content: '⌄'; margin-left: auto; }
        details.wf-fact[open] > summary::after { content: '⌃'; }
        details.wf-fact > summary:hover { background: #e5efe8; border-radius: 8px; }
        details.wf-fact > summary:focus-visible { outline: 3px solid #14794b; outline-offset: 2px; }
        details.wf-fact[open] { flex-basis: 100%; width: 100%; }
        .wf-fact-detail { padding: 0.6rem; border-top: 1px solid #d5e0d9; }
        .wf-fact-detail p { margin: 0 0 0.4rem !important; font-size: 0.8rem; }
        .wf-fact-detail p:last-child { margin-bottom: 0 !important; }
        .wf-fact-warning { color: #714300; border-color: #e7ce92; background: #fff6df; }
        .st-key-wettfinder_v2_page .wf-analysis .wf-analysis-alert {
            color: #714300; font-size: 0.78rem; margin: 0.45rem 0;
        }
        .wf-analysis-footer {
            display: flex; align-items: center; flex-wrap: wrap; gap: 0.5rem;
            color: #58665d; font-size: 0.72rem; margin-top: 0.55rem;
        }
        .wf-price-explain { margin: 0.4rem 0; }

        [class*="st-key-wettfinder_v2_actions_"] {
            margin-top: auto;
            padding-top: 0.8rem;
        }

        [class*="st-key-wettfinder_v2_actions_"] > [data-testid="stVerticalBlock"] {
            align-items: start;
            display: grid;
            gap: 0.45rem;
            grid-template-columns: minmax(0, 1fr);
        }

        [class*="st-key-wettfinder_v2_price_action_"] {
            min-width: 0;
            width: 100%;
        }

        [class*="st-key-wettfinder_v2_price_action_"] [data-testid="stPopover"] button,
        [class*="st-key-wettfinder_v2_price_action_"] [data-testid="stButton"] button {
            min-height: 44px;
            width: 100%;
        }

        .st-key-wettfinder_v2_additional {
            margin-bottom: 1.4rem;
        }

        [class*="st-key-wettfinder_v2_additional_row_"] {
            background: var(--bb-surface);
            border: 1px solid var(--bb-line);
            border-radius: 13px;
            margin-bottom: 0.65rem;
            min-width: 0;
            padding: 0.9rem 1rem;
        }

        .st-key-wettfinder_v2_page .wf-row {
            align-items: center;
            display: grid;
            gap: 0.65rem 0.8rem;
            grid-template-columns:
                minmax(12rem, 1.45fr)
                minmax(9rem, 1fr)
                repeat(4, minmax(4.8rem, 0.55fr))
                minmax(9rem, auto);
        }

        .st-key-wettfinder_v2_page .wf-row .wf-status-row {
            justify-content: flex-end;
            margin: 0;
        }

        .st-key-wettfinder_v2_page .wf-row-event,
        .st-key-wettfinder_v2_page .wf-row-pick,
        .st-key-wettfinder_v2_page .wf-row-value {
            min-width: 0;
        }

        .st-key-wettfinder_v2_page .wf-row-event strong,
        .st-key-wettfinder_v2_page .wf-row-pick strong,
        .st-key-wettfinder_v2_page .wf-row-value strong {
            display: block;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-row-event strong {
            font-size: 0.9rem;
            line-height: 1.25;
        }

        .st-key-wettfinder_v2_page .wf-row-pick strong {
            color: #0f6a42;
            font-size: 0.88rem;
        }

        .st-key-wettfinder_v2_page .wf-row-meta,
        .st-key-wettfinder_v2_page .wf-row-label,
        .st-key-wettfinder_v2_page .wf-row-note {
            color: var(--bb-muted);
            display: block;
            font-size: 0.68rem;
            line-height: 1.3;
            overflow-wrap: anywhere;
        }

        .st-key-wettfinder_v2_page .wf-row-value strong {
            font-size: 0.83rem;
            margin-top: 0.1rem;
        }

        .st-key-wettfinder_v2_page .wf-row .wf-group-price-note {
            grid-column: 1 / -1; margin: 0; color: var(--bb-muted);
            font-size: 0.74rem; overflow-wrap: anywhere;
        }
        [class*="st-key-wettfinder_v2_game_"] [data-testid="stExpander"] {
            background: var(--bb-surface); border-radius: 13px;
            min-width: 0; max-width: 100%;
        }
        [class*="st-key-wettfinder_v2_game_"] [data-testid="stExpander"] summary {
            min-height: 48px; overflow-wrap: anywhere;
        }
        [class*="st-key-wettfinder_v2_game_market_"] {
            border-top: 1px solid var(--bb-line);
            padding: 0.8rem 0; min-width: 0;
        }
        .st-key-wettfinder_v2_page [data-testid="stExpanderDetails"][inert] .wf-fact > summary::after {
            content: none;
        }
        @media (min-width: 1081px) {
            .st-key-wettfinder_v2_page .wf-row[data-grouped="true"] {
                grid-template-columns: minmax(9rem, 1.4fr)
                    repeat(4, minmax(0, 0.65fr)) minmax(0, 1fr);
            }
        }

        div[data-baseweb="popover"]:has([class*="st-key-bet_price_wettfinder_v2_"]),
        [data-testid="stPopoverBody"]:has([class*="st-key-bet_price_wettfinder_v2_"]),
        div[data-baseweb="popover"]:has([class*="st-key-riskobet-quote-"]),
        [data-testid="stPopoverBody"]:has([class*="st-key-riskobet-quote-"]),
        [data-testid="stPopoverBody"][aria-label="Eigene Quote prüfen"] {
            min-width: 0 !important;
            max-width: min(34rem, calc(100vw - 2rem)) !important;
            overflow-x: hidden;
        }

        @media (min-width: 1081px) {
            .st-key-wettfinder_v2_top_grid [data-testid="stColumn"] {
                flex: 1 1 calc((100% - 1.8rem) / 3) !important;
                width: auto !important;
            }
        }

        @media (min-width: 761px) and (max-width: 1080px) {
            .st-key-wettfinder_v2_top_grid [data-testid="stColumn"] {
                flex: 1 1 calc((100% - 0.9rem) / 2) !important;
                min-width: calc((100% - 0.9rem) / 2) !important;
                width: auto !important;
            }

            .st-key-wettfinder_v2_page .wf-row {
                grid-template-columns: repeat(4, minmax(0, 1fr));
            }

            .st-key-wettfinder_v2_page .wf-row-event,
            .st-key-wettfinder_v2_page .wf-row-pick {
                grid-column: span 2;
            }

            .st-key-wettfinder_v2_page .wf-row .wf-status-row {
                grid-column: 1 / -1;
                justify-content: flex-start;
            }
        }

        @media (max-width: 760px) {
            .st-key-wettfinder_v2_page {
                padding-bottom: calc(1rem + env(safe-area-inset-bottom, 0px));
            }

            .st-key-wettfinder_v2_top_grid [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }

            .st-key-wettfinder_v2_page .wf-row {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }

            .st-key-wettfinder_v2_page .wf-row-event,
            .st-key-wettfinder_v2_page .wf-row-pick,
            .st-key-wettfinder_v2_page .wf-row .wf-status-row {
                grid-column: 1 / -1;
            }

            .st-key-wettfinder_v2_page .wf-row .wf-status-row {
                justify-content: flex-start;
            }

            [class*="st-key-wettfinder_v2_additional_row_"] {
                padding: 0.85rem;
            }
        }

        @media (max-width: 430px) {
            [class*="st-key-wettfinder_v2_top_card_"] {
                border-radius: 14px;
                padding: 0.85rem;
            }

            .st-key-wettfinder_v2_page .wf-status-row {
                gap: 0.3rem;
            }

            .st-key-wettfinder_v2_page .wf-badge {
                font-size: 0.66rem;
                padding: 0.4rem 0.5rem;
            }

            .st-key-wettfinder_v2_page .wf-primary-probability strong {
                font-size: 1.35rem;
            }
        }

        @media (max-width: 360px) {
            [class*="st-key-wettfinder_v2_actions_"] > [data-testid="stVerticalBlock"] {
                grid-template-columns: 1fr;
            }

            .st-key-wettfinder_v2_page .wf-badge-price {
                margin-left: 0;
            }
        }

        /* --- RisikoBet: flat, price-independent decision surface --- */
        .st-key-riskobet_page {
            max-width: 100%;
            min-width: 0;
            overflow-x: clip;
        }

        .st-key-riskobet_page *,
        .st-key-riskobet_page *::before,
        .st-key-riskobet_page *::after {
            box-sizing: border-box;
        }

        .st-key-riskobet_summary {
            background: linear-gradient(135deg, #14271f 0%, #1d3b2e 100%);
            border: 1px solid #294b3c;
            border-radius: 15px;
            color: #ffffff;
            margin: 0.35rem 0 1rem;
            padding: 0.95rem 1.05rem;
        }

        .st-key-riskobet_summary p {
            color: #dbe9e2;
            margin: 0;
        }

        .st-key-riskobet_filters {
            margin: 0 0 1rem;
        }

        .st-key-riskobet_filters [data-testid="stWidgetLabel"] {
            display: none;
        }

        .st-key-riskobet_filters [data-testid="stButtonGroup"],
        .st-key-riskobet_filters [data-baseweb="button-group"] {
            background: transparent;
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
        }

        .st-key-riskobet_filters [data-testid="stButtonGroup"] button,
        .st-key-riskobet_filters [data-baseweb="button-group"] button {
            border: 1px solid var(--bb-line) !important;
            border-radius: 999px !important;
            flex: 0 0 auto;
            min-height: 44px;
            padding-left: 0.9rem !important;
            padding-right: 0.9rem !important;
        }

        .st-key-riskobet_filters [data-testid="stButtonGroup"] button[aria-pressed="true"],
        .st-key-riskobet_filters [data-baseweb="button-group"] button[aria-pressed="true"] {
            background: #14271f !important;
            color: #ffffff !important;
        }

        .st-key-riskobet_featured_grid {
            margin: 0.15rem 0 1.7rem;
            min-width: 0;
        }

        .st-key-riskobet_featured_grid [data-testid="stHorizontalBlock"] {
            align-items: stretch;
            flex-wrap: wrap;
            gap: 0.9rem;
        }

        .st-key-riskobet_featured_grid [data-testid="stColumn"] {
            display: flex;
            min-width: 0 !important;
        }

        .st-key-riskobet_featured_grid [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
            width: 100%;
        }

        [class*="st-key-riskobet_featured_card_"],
        [class*="st-key-riskobet_additional_row_"] {
            background: var(--bb-surface);
            border: 1px solid var(--bb-line);
            min-width: 0;
            width: 100%;
        }

        [class*="st-key-riskobet_featured_card_"] {
            border-radius: 17px;
            box-shadow: 0 12px 30px rgba(29, 59, 46, 0.07);
            height: 100%;
            padding: 1rem;
        }

        [class*="st-key-riskobet_featured_card_"] > [data-testid="stVerticalBlock"] {
            display: flex;
            flex-direction: column;
            height: 100%;
        }

        .st-key-riskobet_page .rb-card,
        .st-key-riskobet_page .rb-row {
            color: var(--bb-ink);
            min-width: 0;
        }

        .st-key-riskobet_page .rb-status-row,
        .st-key-riskobet_page .rb-row-status {
            align-items: center;
            display: flex;
            flex-wrap: wrap;
            gap: 0.35rem;
        }

        .st-key-riskobet_page .rb-status-row {
            margin-bottom: 0.75rem;
        }

        .st-key-riskobet_page .rb-badge {
            border-radius: 999px;
            display: inline-flex;
            font-size: 0.68rem;
            font-weight: 800;
            line-height: 1;
            padding: 0.42rem 0.56rem;
            text-transform: uppercase;
        }

        .st-key-riskobet_page .rb-badge-sport {
            background: #e9eff7;
            color: #244b73;
        }

        .st-key-riskobet_page .rb-evidence-positive,
        .st-key-riskobet_page .rb-context-positive,
        .st-key-riskobet_page .rb-price-positive {
            background: #dff2e7;
            color: #11623e;
        }

        .st-key-riskobet_page .rb-evidence-warning,
        .st-key-riskobet_page .rb-context-warning,
        .st-key-riskobet_page .rb-price-warning {
            background: #fff0cc;
            color: #7a4800;
        }

        .st-key-riskobet_page .rb-evidence-muted,
        .st-key-riskobet_page .rb-context-muted,
        .st-key-riskobet_page .rb-price-muted {
            background: #edf0f1;
            color: #53606a;
        }

        .st-key-riskobet_page .rb-price-neutral {
            background: #e5f0f7;
            color: #16577e;
        }

        .st-key-riskobet_page .rb-meta {
            color: #586a61;
            font-size: 0.77rem;
            font-weight: 650;
            margin: 0 0 0.35rem;
        }

        .st-key-riskobet_page .rb-event {
            font-size: 1.06rem !important;
            line-height: 1.25 !important;
            margin: 0 0 0.75rem !important;
            overflow-wrap: anywhere;
        }

        .st-key-riskobet_page .rb-market {
            color: #66766e;
            font-size: 0.72rem;
            font-weight: 800;
            letter-spacing: 0.02em !important;
            margin: 0 0 0.2rem;
            text-transform: uppercase;
        }

        .st-key-riskobet_page .rb-selection {
            color: #0f6a42;
            font-size: 1.05rem;
            font-weight: 850;
            margin: 0 0 0.85rem;
            overflow-wrap: anywhere;
        }

        .st-key-riskobet_page .rb-probabilities {
            display: grid;
            gap: 0.5rem;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            margin-bottom: 0.75rem;
        }

        .st-key-riskobet_page .rb-probabilities > div {
            background: #edf5f1;
            border-radius: 10px;
            min-width: 0;
            padding: 0.65rem 0.7rem;
        }

        .st-key-riskobet_page .rb-probabilities span {
            color: #4b5d54;
            display: block;
            font-size: 0.68rem;
            line-height: 1.25;
        }

        .st-key-riskobet_page .rb-probabilities strong {
            color: #0d7045;
            display: block;
            font-size: 1.25rem;
            margin-top: 0.2rem;
        }

        .st-key-riskobet_page .rb-reasons {
            display: grid;
            gap: 0.55rem;
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }

        .st-key-riskobet_page .rb-reason {
            border-radius: 9px;
            min-width: 0;
            padding: 0.62rem 0.7rem;
        }

        .st-key-riskobet_page .rb-reason-pro {
            background: #e8f5ed;
            border-left: 3px solid var(--bb-green);
        }

        .st-key-riskobet_page .rb-reason-contra {
            background: #fff0ed;
            border-left: 3px solid #c24a3c;
        }

        .st-key-riskobet_page .rb-reason h4 {
            font-size: 0.72rem;
            margin: 0 0 0.32rem;
        }

        .st-key-riskobet_page .rb-reason ul {
            font-size: 0.74rem;
            line-height: 1.35;
            margin: 0;
            padding-left: 1rem;
        }

        .st-key-riskobet_page .rb-missing,
        .st-key-riskobet_page .rb-price-separation {
            color: var(--bb-muted);
            font-size: 0.72rem;
            line-height: 1.4;
        }

        .st-key-riskobet_page .rb-missing span {
            color: var(--bb-ink);
            font-weight: 750;
        }

        .st-key-riskobet_page .rb-price {
            align-items: center;
            border-top: 1px solid var(--bb-line);
            display: grid;
            gap: 0.35rem 0.55rem;
            grid-template-columns: auto 1fr auto;
            margin-top: 0.75rem;
            padding-top: 0.7rem;
        }

        .st-key-riskobet_page .rb-field-label {
            color: var(--bb-muted);
            font-size: 0.68rem;
            font-weight: 750;
            text-transform: uppercase;
        }

        .st-key-riskobet_page .rb-price-odds {
            font-size: 0.95rem;
            text-align: right;
        }

        .st-key-riskobet_page .rb-price-bookmaker {
            color: var(--bb-muted);
            font-size: 0.7rem;
            grid-column: 2 / -1;
        }

        [class*="st-key-riskobet_actions_"] {
            margin-top: auto;
            padding-top: 0.75rem;
        }

        [class*="st-key-riskobet_actions_"] > [data-testid="stVerticalBlock"] {
            align-items: start;
            display: grid;
            gap: 0.45rem;
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }

        [class*="st-key-riskobet_actions_"] [data-testid="stExpander"],
        [class*="st-key-riskobet_price_action_"] {
            min-width: 0;
            width: 100%;
        }

        [class*="st-key-riskobet_actions_"] [data-testid="stExpander"] details > summary,
        [class*="st-key-riskobet_price_action_"] [data-testid="stPopover"] button,
        [class*="st-key-riskobet_price_action_"] [data-testid="stButton"] button {
            min-height: 44px;
            width: 100%;
        }

        .st-key-riskobet_additional {
            margin-bottom: 1.2rem;
        }

        [class*="st-key-riskobet_additional_row_"] {
            border-radius: 13px;
            margin-bottom: 0.65rem;
            padding: 0.85rem 0.95rem;
        }

        .st-key-riskobet_page .rb-row {
            align-items: center;
            display: grid;
            gap: 0.65rem 0.8rem;
            grid-template-columns:
                minmax(12rem, 1.35fr)
                minmax(9rem, 0.9fr)
                minmax(8rem, 0.7fr)
                minmax(14rem, 1.3fr)
                minmax(8rem, auto);
        }

        .st-key-riskobet_page .rb-row-event,
        .st-key-riskobet_page .rb-row-pick,
        .st-key-riskobet_page .rb-row-probabilities,
        .st-key-riskobet_page .rb-row-reasons,
        .st-key-riskobet_page .rb-row-price {
            min-width: 0;
        }

        .st-key-riskobet_page .rb-row-event > strong,
        .st-key-riskobet_page .rb-row-pick > strong {
            display: block;
            overflow-wrap: anywhere;
        }

        .st-key-riskobet_page .rb-row-meta,
        .st-key-riskobet_page .rb-row-pick > span,
        .st-key-riskobet_page .rb-row-probabilities > span,
        .st-key-riskobet_page .rb-row-reasons > span,
        .st-key-riskobet_page .rb-row-missing {
            color: var(--bb-muted);
            display: block;
            font-size: 0.68rem;
            line-height: 1.35;
            overflow-wrap: anywhere;
        }

        .st-key-riskobet_page .rb-row-pick > strong {
            color: #0f6a42;
            font-size: 0.86rem;
        }

        .st-key-riskobet_page .rb-row-probabilities > span + span,
        .st-key-riskobet_page .rb-row-reasons > span + span {
            margin-top: 0.18rem;
        }

        .st-key-riskobet_page .rb-row-price {
            display: grid;
            gap: 0.25rem;
            justify-items: start;
        }

        .st-key-riskobet_page .rb-row-price .rb-price-odds {
            text-align: left;
        }

        @media (min-width: 1081px) {
            .st-key-riskobet_featured_grid [data-testid="stColumn"] {
                flex: 1 1 calc((100% - 0.9rem) / 2) !important;
                min-width: calc((100% - 0.9rem) / 2) !important;
                width: auto !important;
            }
        }

        @media (min-width: 761px) and (max-width: 1080px) {
            .st-key-riskobet_featured_grid [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }

            .st-key-riskobet_page .rb-row {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }

            .st-key-riskobet_page .rb-row-reasons,
            .st-key-riskobet_page .rb-row-price {
                grid-column: 1 / -1;
            }
        }

        @media (max-width: 760px) {
            .st-key-riskobet_page {
                padding-bottom: calc(1rem + env(safe-area-inset-bottom, 0px));
            }

            .st-key-riskobet_featured_grid [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }

            .st-key-riskobet_page .rb-row,
            .st-key-riskobet_page .rb-reasons {
                grid-template-columns: 1fr;
            }

            .st-key-riskobet_page .rb-probabilities {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }

            .st-key-riskobet_page .rb-row-reasons,
            .st-key-riskobet_page .rb-row-price {
                grid-column: 1;
            }
        }

        @media (max-width: 430px) {
            [class*="st-key-riskobet_featured_card_"] {
                border-radius: 14px;
                padding: 0.82rem;
            }

            .st-key-riskobet_page .rb-probabilities {
                grid-template-columns: 1fr;
            }

            .st-key-riskobet_page .rb-price {
                grid-template-columns: auto 1fr;
            }

            .st-key-riskobet_page .rb-price-odds {
                grid-column: 2;
            }
        }

        @media (max-width: 360px) {
            [class*="st-key-riskobet_actions_"] > [data-testid="stVerticalBlock"] {
                grid-template-columns: 1fr;
            }
        }

        /* --- Shared area navigation: one control on desktop and mobile --- */
        .st-key-bb_area_nav {
            min-width: 0;
            max-width: 36rem;
            width: 100%;
        }

        .st-key-bb_area_nav [data-baseweb="select"] > div {
            min-height: 48px;
        }

        .st-key-bb_area_nav [data-baseweb="select"] input:focus-visible {
            outline: 3px solid var(--bb-green);
            outline-offset: 2px;
        }

        @media (max-width: 900px) {
            [data-testid="stMain"] .block-container {
                padding: 3rem 1rem 2.5rem;
            }

            [data-testid="stHorizontalBlock"] {
                flex-wrap: wrap;
                gap: 0.75rem;
            }

            [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
                flex: 1 1 calc(50% - 0.75rem) !important;
                min-width: 220px !important;
                width: auto !important;
            }

            .bb-challenge-grid {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }
        }

        @media (min-width: 641px) and (max-width: 760px) {
            .st-key-wettfinder_v2_page .st-key-wettfinder_v2_top_grid [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }
        }

        @media (max-width: 760px) {
            /* This rule comes after the generic <=900px column cascade so
               RisikoBet rows are truly one-column through the full mobile
               breakpoint, including the 641-760px interval. */
            .st-key-riskobet_page .st-key-riskobet_featured_grid [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }
        }

        @media (max-width: 640px) {
            [data-testid="stMain"] .block-container {
                padding: 3rem 0.75rem 2rem;
            }

            h1 { font-size: 1.65rem !important; }
            h2 { font-size: 1.2rem !important; }

            [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }

            [data-testid="stButton"] button,
            [data-testid="stFormSubmitButton"] button {
                min-height: 3rem;
                width: 100%;
            }

            [data-testid="stMetricValue"] {
                font-size: 1.35rem;
            }

            .bb-challenge-grid {
                gap: 0.75rem;
            }

            .bb-challenge-value {
                font-size: 1.35rem;
            }

            .bb-mile-label {
                font-size: 0.62rem;
            }

            .bb-mile-current-label {
                font-size: 0.68rem;
            }
        }

        @media (min-width: 761px) and (max-width: 1080px) {
            .st-key-riskobet_page .st-key-riskobet_featured_grid [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }
        }

        </style>
        """
    st.markdown(_with_wettfinder_risk_rows(css), unsafe_allow_html=True)


    from editorial_theme import editorial_css
    st.markdown(editorial_css(), unsafe_allow_html=True)
    from wettfinder_identity import install_image_fallback
    install_image_fallback()


@st.cache_resource
def get_analyzer(
    module_version: int = _REQUIRED_ANALYZER_MODULE_VERSION,
    session_scope_id: str = "system",
):
    """Initialize the analyzer from the central configuration."""
    if module_version != _REQUIRED_ANALYZER_MODULE_VERSION:
        raise ValueError("Unsupported analyzer module version")
    config = load_app_config(st)
    if not config.api_football_key:
        return None
    return AdvancedBTTSAnalyzer(
        api_key=config.api_football_key,
        weather_api_key=config.weather_key,
        api_football_key=config.api_football_key,
    )


@st.cache_data(ttl=300, show_spinner=False)
def _api_football_health(api_key: str) -> dict:
    """Return provider account state without exposing credential material.

    ``checked_at`` is cached together with the result, so it honestly shows
    when the check actually ran — not when the page was rendered.
    """
    checked_at = datetime.now().astimezone().isoformat()
    try:
        response = api_football_get(
            "https://v3.football.api-sports.io/status",
            headers={"x-apisports-key": api_key},
            timeout=8,
            priority=APIBudgetPriority.RECOMMENDATION,
            label="account status",
        )
        payload = response.json()
    except Exception as exc:
        return {
            "state": "unreachable",
            "label": "Live-API nicht erreichbar",
            "detail": type(exc).__name__,
            "checked_at": checked_at,
        }

    errors = payload.get("errors") if isinstance(payload, dict) else None
    if errors:
        if isinstance(errors, dict):
            raw_detail = errors.get("access") or "; ".join(
                f"{key}: {value}" for key, value in errors.items()
            )
        else:
            raw_detail = str(errors)
        detail_text = str(raw_detail).strip() or "Unbekannter API-Fehler"
        lowered = detail_text.casefold()
        if "suspend" in lowered:
            state, label = "suspended", "Live-API gesperrt"
        elif "ratelimit" in lowered.replace(" ", "") or "rate limit" in lowered:
            # Kurzzeit-Limit (pro Minute): transient, kein harter Fehler
            state, label = "error", "Live-API Kurzzeit-Limit"
        else:
            state, label = "error", "Live-API Fehler"
        return {
            "state": state,
            "label": label,
            "detail": detail_text,
            "checked_at": checked_at,
        }

    provider_response = payload.get("response") if isinstance(payload, dict) else None
    if not isinstance(provider_response, dict):
        return {
            "state": "error",
            "label": "Live-API Status unklar",
            "detail": f"HTTP {response.status_code}",
            "checked_at": checked_at,
        }

    subscription = provider_response.get("subscription") or {}
    active = subscription.get("active")
    plan = str(subscription.get("plan") or "aktiv")
    if active is False:
        return {
            "state": "suspended",
            "label": "Live-API inaktiv",
            "detail": f"Tarif: {plan}",
            "checked_at": checked_at,
        }
    return {
        "state": "active",
        "label": f"Live-API aktiv ({plan})",
        "detail": "",
        "checked_at": checked_at,
    }


def _format_stand(moment: Optional[datetime]) -> str:
    """German relative timestamp: 'heute 14:32', 'gestern 21:40', '27.07. 14:32'."""
    if moment is None or moment.tzinfo is None or moment.utcoffset() is None:
        return "unbekannt"
    local = moment.astimezone(ZURICH_TIMEZONE)
    now = datetime.now(timezone.utc).astimezone(ZURICH_TIMEZONE)
    if local.date() == now.date():
        return f"heute {local:%H:%M}"
    if (now.date() - local.date()).days == 1:
        return f"gestern {local:%H:%M}"
    return f"{local:%d.%m. %H:%M}"


def _stats_freshness() -> Optional[datetime]:
    """Newest modification time across the writable data stores."""
    candidates = (
        Path(__file__).resolve().parent / "shadow_clv.db",
        Path(__file__).resolve().parent / "xg_cache.db",
        Path(__file__).resolve().parent / "challenge_15k.db",
    )
    mtimes = [
        datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        for path in candidates
        if path.exists()
    ]
    return max(mtimes) if mtimes else None


def _scan_spinner_css(running_pages: set) -> str:
    """CSS für ein drehendes Rädchen (Border-Spinner) am Radio-Label jeder
    Seite, deren Hintergrund-Scan läuft. Greift der Selektor nach einer
    Streamlit-DOM-Änderung nicht mehr, fehlt schlicht das Rädchen — die
    Caption-Zeile darunter bleibt als Fallback."""
    order = list(MAIN_PAGES)
    rules = []
    for page in sorted(running_pages):
        if page not in order:
            continue
        nth = order.index(page) + 1
        rules.append(
            'section[data-testid="stSidebar"] [data-testid="stRadio"] '
            f'[role="radiogroup"] > label:nth-of-type({nth}) p::after {{'
            'content: ""; display: inline-block; width: 0.72em; height: 0.72em; '
            "margin-left: 0.45em; vertical-align: -0.08em; "
            "border: 2px solid rgba(128, 128, 128, 0.35); "
            "border-top-color: #22c55e; border-radius: 50%; "
            "animation: bbNavSpin 0.8s linear infinite; }"
        )
    if not rules:
        return ""
    return (
        "<style>@keyframes bbNavSpin { to { transform: rotate(360deg); } }"
        + "".join(rules)
        + "</style>"
    )


@st.fragment(run_every=2)
def _sidebar_scan_poller() -> None:
    """Löst nur dann einen Voll-Rerun aus, wenn sich die Menge der Seiten
    mit laufendem Scan ändert — so erscheint und verschwindet das Rädchen
    von selbst, ohne Dauer-Reruns."""
    running = frozenset(
        scan_jobs.running_pages(PAGE_SCAN_JOBS, scope=_session_scope_id())
    )
    if running != st.session_state.get("_nav_running_pages"):
        st.session_state["_nav_running_pages"] = running
        st.rerun()


def _render_sidebar(analyzer) -> str:
    del analyzer  # Adminfunktionen sind nicht Teil der öffentlichen Navigation.
    with st.sidebar:
        st.markdown("## BetBoy")
        st.caption("Wettfinder")
        previous_workspace = st.session_state.get("workspace")
        if previous_workspace == "System":
            st.session_state["workspace"] = "Wettfinder"
            st.session_state["settings_open"] = False
        elif previous_workspace in LEGACY_PAGE_ALIASES:
            st.session_state["workspace"] = LEGACY_PAGE_ALIASES[previous_workspace]
        elif previous_workspace not in MAIN_PAGES:
            st.session_state["workspace"] = "Wettfinder"

        # This is application state, not a third (hidden) navigation widget.
        # A stale sidebar-radio value must not overwrite a mobile route click.
        workspace = st.session_state["workspace"]
        st.session_state["settings_open"] = False
        st.session_state.setdefault("_nav_running_pages", frozenset())
        running_scan_pages = scan_jobs.running_pages(
            PAGE_SCAN_JOBS,
            scope=_session_scope_id(),
        )
        if running_scan_pages:
            st.markdown(
                _scan_spinner_css(running_scan_pages), unsafe_allow_html=True
            )
            st.caption("Suche läuft: " + ", ".join(sorted(running_scan_pages)))
        _sidebar_scan_poller()

    return workspace


def _area_for_workspace(workspace: str) -> str:
    """Restore the visible area from the existing internal route and mode."""
    workspace = LEGACY_PAGE_ALIASES.get(workspace, workspace)
    if workspace in MAIN_PAGES and workspace != "Wettfinder":
        return workspace
    mode = st.session_state.get("wettfinder_mode_v2", "Automatisch")
    return mode if mode in {"Automatisch", "Eigene Suche", "Doublebet"} else "Automatisch"


def _set_active_area(area: str) -> None:
    """Update only navigation state; selecting a view never starts a scan."""
    if area not in AREA_OPTIONS:
        return
    if area in {"Automatisch", "Eigene Suche", "Doublebet"}:
        st.session_state["workspace"] = "Wettfinder"
        st.session_state["wettfinder_mode_v2"] = area
    else:
        st.session_state["workspace"] = area
    st.session_state["bb_area_navigation"] = area
    st.session_state["settings_open"] = False


def _commit_area_choice(widget_key: str) -> None:
    _set_active_area(st.session_state.get(widget_key))


def _render_editorial_header(workspace: str) -> None:
    """One keyboard-accessible, directly visible main menu at every width."""
    key = "bb_area_navigation"
    area = _area_for_workspace(workspace)
    def _go():
        _commit_area_choice(key)
    if st.session_state.get(key) != area:
        st.session_state[key] = area
    st.markdown('<div class="se-edition"><span>BETBOY · SPORT &amp; STATISTIK</span>'
        '<span>DEIN SPIELTAG</span></div>', unsafe_allow_html=True)
    with st.container(key='bb_editorial_header'):
        st.markdown('<p class="bb-brand">BetBoy</p>', unsafe_allow_html=True)
        st.caption("Wettfinder")
        with st.container(key="bb_area_nav"):
            st.radio("Hauptnavigation", AREA_OPTIONS, key=key, on_change=_go,
                horizontal=True, label_visibility="collapsed",
                format_func=lambda value: {
                    "Automatisch": "Wettfinder", "Eigene Suche": "Manuelle Suche",
                }.get(value, value))


def _daily3_rail_allowed() -> bool:
    # bind_customer has already verified this request's account. Do not turn
    # the new public rail into a bypass of the existing Daily3 entitlement.
    from customer_access import enabled, ACCESS_KEY
    return not enabled() or 'daily3' in st.session_state.get(ACCESS_KEY, {}).get('features', ())


def _persist_prematch(results) -> Optional[dict]:
    """Verdichtet den BTTS-Scan zu Wett-Check-Signalen (JSON-bar)."""
    if not isinstance(results, pd.DataFrame) or results.empty:
        return {"signals": []}
    rows = []
    for row in results.head(40).to_dict("records"):
        analysis = row.get("_analysis")
        analysis = analysis if isinstance(analysis, dict) else {}
        details = analysis.get("details")
        details = details if isinstance(details, dict) else {}
        candidate = prematch_btts_candidate(
            row,
            snapshot_age_seconds=0.0,
            validated_model_available=details.get("ml_active") is True,
            freemode=False,
        )
        probability = candidate.model_probability
        haircut = candidate.probability_haircut
        if not candidate.model_ready or probability is None or haircut is None:
            continue
        rows.append(
            {
                "home": row.get("Home"),
                "away": row.get("Away"),
                "league": row.get("League"),
                "date": str(row.get("Date")),
                "market": f"BTTS {candidate.selection}",
                "p": probability / 100.0,
                "haircut": haircut / 100.0,
                "evidence_stage": candidate.evidence_stage,
                "policy_version": BETTING_POLICY_VERSION,
            }
        )
    return {"signals": rows}


def _persist_red_cards(snapshot: dict) -> Optional[dict]:
    """Verdichtet den Platzverweis-Scan zu Wett-Check-Signalen."""
    if not isinstance(snapshot, dict):
        return {"signals": []}
    rows = []
    for entry in (snapshot.get("cards") or [])[:20]:
        if not isinstance(entry, dict):
            continue
        candidate = red_card_candidate(
            entry,
            snapshot_age_seconds=0.0,
            freemode=False,
        )
        probability = candidate.model_probability
        haircut = candidate.probability_haircut
        home, away = entry.get("home"), entry.get("away")
        if (
            not candidate.model_ready
            or probability is None
            or haircut is None
            or not home
            or not away
        ):
            continue
        rows.append(
            {
                "home": home,
                "away": away,
                "league": None,
                "date": snapshot.get("scanned_at"),
                "market": f"Nächstes Tor: {candidate.selection}",
                "p": probability / 100.0,
                "haircut": haircut / 100.0,
                "evidence_stage": candidate.evidence_stage,
                "policy_version": BETTING_POLICY_VERSION,
            }
        )
    return {"signals": rows}


def _persist_live(snapshot: dict) -> Optional[dict]:
    """Verdichtet den Live-Scan zu Wett-Check-Signalen (alle drei Märkte).

    Nutzt dieselbe _live_market_signal-Logik wie die Live-Seite, damit die
    Wett-Check-Wahrscheinlichkeit exakt der Seiten-Logik entspricht
    (Live-Werte liegen in Prozent vor → /100).
    """
    if not isinstance(snapshot, dict):
        return {"signals": []}
    rows = []
    for item in (snapshot.get("analyses") or [])[:40]:
        if not isinstance(item, dict):
            continue
        home, away = item.get("home_team"), item.get("away_team")
        if not home or not away:
            continue
        score = item.get("score")
        minute = item.get("minute")
        context = (
            f"Stand {score}, {minute}'"
            if score is not None and minute is not None
            else "Live"
        )
        for market in LIVE_MARKET_OPTIONS:
            probability, selection = _live_market_signal(item, market)
            if probability is None or not 0.0 < probability < 100.0:
                continue
            candidate = live_football_candidate(
                item,
                market=market,
                selection=selection,
                probability=probability,
                snapshot_age_seconds=0.0,
                freemode=False,
            )
            if (
                not candidate.model_ready
                or candidate.model_probability is None
                or candidate.probability_haircut is None
            ):
                continue
            rows.append(
                {
                    "home": home,
                    "away": away,
                    "league": item.get("league"),
                    "date": snapshot.get("scanned_at"),
                    "market": f"Live: {selection} ({context})",
                    "p": candidate.model_probability / 100.0,
                    "haircut": candidate.probability_haircut / 100.0,
                    "evidence_stage": candidate.evidence_stage,
                    "policy_version": BETTING_POLICY_VERSION,
                }
            )
    return {"signals": rows}


def _prepare_results(results: list[pd.DataFrame]) -> pd.DataFrame:
    if not results:
        return pd.DataFrame()
    combined = pd.concat(results, ignore_index=True)
    required = {"BTTS %", "Data Quality"}
    if not required.issubset(combined.columns):
        raise ValueError("Analyzer result is missing probability or data-quality columns")
    combined["BTTS_num"] = _percent_series(combined["BTTS %"])
    combined["Quality_num"] = _percent_series(combined["Data Quality"])
    return combined


@_serialized_analyzer()
def _scan_prematch(
    analyzer,
    leagues: list[str],
    days_ahead: int,
    search_date: Optional[date] = None,
    progress_cb=None,
) -> pd.DataFrame:
    # Hintergrund-tauglich: mit progress_cb keinerlei st.*-Aufrufe.
    scan_start = search_date or zurich_today()
    if isinstance(scan_start, datetime) or not isinstance(scan_start, date):
        raise ValueError("search_date must be a date")
    progress = None if progress_cb else st.progress(0)
    status = None if progress_cb else st.empty()
    collected = []
    total = max(len(leagues), 1)
    if progress_cb:
        progress_cb(0.01, f"{len(leagues)} Ligen werden vorbereitet")
    try:
        for index, league_code in enumerate(leagues):
            if progress_cb:
                progress_cb(
                    0.03 + 0.92 * index / total,
                    f"Liga {index + 1}/{len(leagues)}: "
                    f"{_league_label_for_code(league_code)}",
                )
            else:
                status.caption(f"Analysiere {league_code} ({index + 1}/{len(leagues)})")
            league_results = analyzer.analyze_upcoming_matches(
                league_code,
                days_ahead=days_ahead,
                min_probability=0,
                start_date=scan_start,
            )
            if league_results is not None and not league_results.empty:
                league_results = league_results.copy()
                league_results["League"] = league_code
                collected.append(league_results)
            if progress_cb:
                progress_cb(
                    0.03 + 0.92 * (index + 1) / total,
                    f"Liga {index + 1}/{len(leagues)} abgeschlossen",
                )
            else:
                fraction = (index + 1) / total
                progress.progress(
                    fraction,
                    text=f"{int(round(fraction * 100))} % · "
                    f"Liga {index + 1}/{len(leagues)}",
                )
    finally:
        if status is not None:
            status.empty()
        if progress is not None:
            progress.empty()
    result = _prepare_results(collected)
    if progress_cb:
        progress_cb(1.0, f"Fertig: {len(result)} Spiele modelliert")
    return result


def _analysis_for_row(row: pd.Series) -> dict:
    value = row.get("_analysis")
    return value if isinstance(value, dict) else {}


def _render_match_overview(row: pd.Series) -> None:
    analysis = _analysis_for_row(row)
    st.subheader(f"{row.get('Home', 'Home')} vs {row.get('Away', 'Away')}")
    st.caption(f"{row.get('League', 'n/a')} | {row.get('Date', 'n/a')}")

    metrics = st.columns(3)
    metrics[0].metric("BTTS", row.get("BTTS %", "n/a"))
    metrics[1].metric("Evidenzscore", row.get("Data Quality", "n/a"))
    metrics[2].metric("Erwartete Tore", row.get("xG Total", "n/a"))

    model_status = row.get("Modellstatus", "Keine Schätzung")
    st.info(
        f"Explorative Modellschätzung: {model_status}. Nicht kalibriert, nicht "
        "als gesicherte Trefferchance belegt."
    )

    home_stats = analysis.get("home_stats", {})
    away_stats = analysis.get("away_stats", {})
    home_form = analysis.get("home_form", {})
    away_form = analysis.get("away_form", {})
    insights = []
    if _numeric_or_zero(home_stats.get("btts_rate")) >= 70 and _numeric_or_zero(
        away_stats.get("btts_rate")
    ) >= 70:
        insights.append("Beide Teams haben am jeweiligen Spielort eine hohe BTTS-Rate.")
    if _numeric_or_zero(home_stats.get("avg_goals_scored")) >= 2 and _numeric_or_zero(
        away_stats.get("avg_goals_scored")
    ) >= 1.5:
        insights.append("Beide Offensiven liegen über den aktiven Schwellen.")
    if _numeric_or_zero(home_stats.get("avg_goals_conceded")) >= 1.3 and _numeric_or_zero(
        away_stats.get("avg_goals_conceded")
    ) >= 1.3:
        insights.append("Beide Defensiven lassen im Mittel mindestens 1,3 Tore zu.")
    if (
        _numeric_or_zero(home_form.get("matches_played")) >= 3
        and _numeric_or_zero(away_form.get("matches_played")) >= 3
        and _numeric_or_zero(home_form.get("btts_rate")) >= 60
        and _numeric_or_zero(away_form.get("btts_rate")) >= 60
    ):
        insights.append("Die jüngste Ligafrom unterstützt das BTTS-Signal.")

    if insights:
        st.markdown("**Einordnung**")
        for insight in insights:
            st.write(f"- {insight}")
    else:
        st.caption("Keine zusätzliche Auffälligkeit oberhalb der festen Signalschwellen.")


def _render_match_models(row: pd.Series) -> None:
    analysis = _analysis_for_row(row)
    if not analysis:
        st.info("Für dieses Match ist kein Methoden-Breakdown gespeichert.")
        return

    ml_active = bool(analysis.get("details", {}).get("ml_active"))
    model_rows = [
        {
            "Methode": "Statistisches Aggregat",
            "Wahrscheinlichkeit": analysis.get("statistical_probability"),
            "Gewicht": 0 if ml_active else 60,
        },
        {
            "Methode": "Poisson-Basis",
            "Wahrscheinlichkeit": analysis.get("poisson_btts"),
            "Gewicht": 0 if ml_active else 40,
        },
    ]
    if ml_active and analysis.get("ml_probability") is not None:
        model_rows.append(
            {
                "Methode": "Walk-forward ML",
                "Wahrscheinlichkeit": analysis["ml_probability"],
                "Gewicht": 100,
            }
        )

    methods = pd.DataFrame(model_rows).dropna(subset=["Wahrscheinlichkeit"])
    if methods.empty:
        st.info("Keine vergleichbaren Modellwerte vorhanden.")
        return

    figure = go.Figure(
        go.Bar(
            x=methods["Wahrscheinlichkeit"],
            y=methods["Methode"],
            orientation="h",
            marker_color=["#202428", "#1f8a70", "#d38b18"][: len(methods)],
            text=methods["Wahrscheinlichkeit"].map(lambda value: f"{value:.1f}%"),
            textposition="auto",
        )
    )
    figure.update_layout(
        height=260,
        margin=dict(l=0, r=12, t=12, b=30),
        xaxis_title="BTTS-Wahrscheinlichkeit (%)",
        yaxis_title=None,
        showlegend=False,
    )
    st.plotly_chart(figure, use_container_width=True, config={"displayModeBar": False})
    st.dataframe(methods, use_container_width=True, hide_index=True)
    evidence = analysis.get("details", {}).get("evidence_breakdown", {})
    contributions = evidence.get("contributions", {})
    if contributions:
        labels = {
            "home_venue": ("Heim-Venue-Stichprobe", 30.0),
            "away_venue": ("Auswärts-Venue-Stichprobe", 30.0),
            "home_form": ("Heimform", 10.0),
            "away_form": ("Auswärtsform", 10.0),
            "model_agreement": ("Modellübereinstimmung", 20.0),
        }
        evidence_rows = [
            {
                "Evidenzkomponente": labels[key][0],
                "Punkte": round(float(contributions.get(key, 0.0)), 1),
                "Maximum": labels[key][1],
            }
            for key in labels
        ]
        st.markdown("### Evidenzscore")
        st.dataframe(pd.DataFrame(evidence_rows), use_container_width=True, hide_index=True)
        samples = evidence.get("samples", {})
        st.caption(
            "Stichproben Heim/Auswärts/Form: "
            f"{samples.get('home_venue_matches', 0)}/"
            f"{samples.get('away_venue_matches', 0)}/"
            f"{samples.get('home_form_matches', 0)}/"
            f"{samples.get('away_form_matches', 0)}. "
            "Der Score ist kein kalibriertes Sicherheits- oder Gewinnmaß."
        )
    st.caption("H2H ist deskriptiv und besitzt im aktiven Modell kein Gewicht.")


def _render_team_block(name: str, venue: str, stats: dict, form: dict) -> None:
    st.markdown(f"### {name}")
    st.caption(venue)
    st.write(f"Spiele: **{stats.get('matches_played', 0)}**")
    st.write(f"BTTS-Rate: **{_format_optional(stats.get('btts_rate'), 1, '%')}**")
    st.write(f"Tore/Spiel: **{_format_optional(stats.get('avg_goals_scored'), 2)}**")
    st.write(f"Gegentore/Spiel: **{_format_optional(stats.get('avg_goals_conceded'), 2)}**")
    st.write(f"Form: **{form.get('form_string', 'n/a')}**")
    st.write(f"Form-BTTS: **{_format_optional(form.get('btts_rate'), 1, '%')}**")


def _render_match_teams(row: pd.Series) -> None:
    analysis = _analysis_for_row(row)
    if not analysis:
        st.info("Für dieses Match sind keine Teamdetails gespeichert.")
        return

    columns = st.columns(2)
    with columns[0]:
        _render_team_block(
            str(row.get("Home", "Home")),
            "Heim",
            analysis.get("home_stats", {}),
            analysis.get("home_form", {}),
        )
    with columns[1]:
        _render_team_block(
            str(row.get("Away", "Away")),
            "Auswärts",
            analysis.get("away_stats", {}),
            analysis.get("away_form", {}),
        )

    h2h = analysis.get("h2h", {})
    st.divider()
    st.markdown("### Direkter Vergleich")
    st.caption("Nur deskriptiv; kein Eingang in Modell oder Konfidenz.")
    h2h_columns = st.columns(3)
    h2h_columns[0].metric("Spiele", h2h.get("matches_played", 0))
    h2h_columns[1].metric("BTTS", h2h.get("btts_count", 0))
    h2h_columns[2].metric("BTTS-Rate", _format_optional(h2h.get("btts_rate"), 1, "%"))


def _render_prematch_results(
    results: pd.DataFrame,
    min_probability: int,
    min_quality: int,
    *,
    scanned_at: Optional[str],
    validated_model_available: bool,
) -> None:
    btts_probability = pd.to_numeric(results["BTTS_num"], errors="coerce")
    likely_btts_probability = pd.concat(
        [btts_probability, 100.0 - btts_probability],
        axis=1,
    ).max(axis=1)
    eligible = results[
        (likely_btts_probability >= min_probability)
        & (results["Quality_num"] >= min_quality)
    ].copy()
    if eligible.empty:
        st.error(
            "KEINE WETTE — kein Spiel erreicht die gewählten Mindestwerte. "
            "Die Schwellen lassen sich oben im Filter lockern."
        )
        return

    snapshot_age = _snapshot_age_seconds(scanned_at)
    candidate_rows = []
    for _, row in eligible.iterrows():
        candidate = prematch_btts_candidate(
            row,
            snapshot_age_seconds=snapshot_age,
            validated_model_available=validated_model_available,
            freemode=_freemode_enabled(),
        )
        candidate_rows.append((candidate, row))
    candidate_rows.sort(
        key=lambda item: (
            item[0].model_ready,
            item[0].risk_adjusted_probability or -1.0,
            _numeric_or_zero(item[1].get("Quality_num")),
        ),
        reverse=True,
    )
    shortlist = candidate_rows[:3]
    ready_rows = [(candidate, row) for candidate, row in shortlist if candidate.model_ready]

    if not ready_rows:
        st.warning(
            f"Keines der {len(candidate_rows)} geprüften Spiele erfüllt "
            "derzeit alle Modellkriterien. Die Prognosen bleiben sichtbar."
        )
        st.caption("Die offenen Daten- oder Modellprüfungen stehen direkt beim Kandidaten.")
        selectable_rows = shortlist
    else:
        st.success(
            f"{len(ready_rows)} von {len(candidate_rows)} geprüften Spielen bestehen "
            "die Modellprüfung."
        )
        selectable_rows = ready_rows

    if selectable_rows:
        sort_mode = display_order_control(st, key='prematch_display_order')
        selectable_rows = ordered_event_rows(selectable_rows, mode=sort_mode,
            event_key=lambda item: item[0].event_key, starts_at=lambda item: item[1].get('_fixture_date'),
            probability=lambda item: recommendation_probability(item[0]))
        options = list(range(len(selectable_rows)))
        selected_position = st.selectbox(
            "Spiel auswählen",
            options,
            format_func=lambda position: (
                f"{selectable_rows[position][0].event_label} | "
                f"{selectable_rows[position][0].market}: "
                f"{selectable_rows[position][0].selection or 'keine Auswahl'}"
            ),
            key="prematch_bet_candidate",
        )
        candidate, selected_row = selectable_rows[selected_position]
        from quote_publication import native_football_publication_offer
        price_now = datetime.now(timezone.utc)
        cached = automated_wettfinder_snapshot(now=price_now)
        quote, binding = native_football_publication_offer(cached.forecasts,
            fixture_id=selected_row.get('_fixture_id'), scheduled_start=selected_row.get('_fixture_date'),
            market_key='BTTS_YES' if candidate.selection == 'Ja' else 'BTTS_NO',
            selection=candidate.selection, home_team=selected_row.get('Home'), away_team=selected_row.get('Away'),
            now=price_now)
        render_model_selection(candidate, save_source="Fußball Prematch",
            reference_quote=quote, reference_binding_candidate=binding, now=price_now)

    with st.expander(f"Alle {len(candidate_rows)} geprüften Spiele mit Einzelgründen"):
        display_rows = ordered_event_rows(candidate_rows, mode=sort_mode,
            event_key=lambda item: item[0].event_key, starts_at=lambda item: item[1].get('_fixture_date'),
            probability=lambda item: recommendation_probability(item[0]))
        display_frame = pd.DataFrame(
            [
                {
                    "Modellprüfung": (
                        "✅ Bestanden" if item.model_ready else "❌ Blockiert"
                    ),
                    "Zeit": row.get("Date"),
                    "Liga": row.get("League"),
                    "Spiel": item.event_label,
                    "Auswahl": item.selection,
                    "Modell %": item.model_probability,
                    "Grund": "" if item.model_ready else plain_german(
                        item.blockers[0] if item.blockers else "Kriterien nicht erfüllt"
                    ),
                }
                for item, row in display_rows
            ]
        )
        st.dataframe(display_frame, use_container_width=True, hide_index=True)


def render_matches(analyzer) -> None:
    if analyzer is None:
        st.error("Die Fußball-Suche ist vorübergehend nicht verfügbar.")
        return

    search_date = zurich_today()
    st.subheader("Filter")
    filter_columns = st.columns(3)
    min_probability = filter_columns[0].slider(
        "Min. wahrscheinlichere BTTS-Auswahl (%)",
        50,
        90,
        60,
        5,
        key="prematch_min_probability",
        help="Modellwahrscheinlichkeit ohne Buchmacherquote; wird lokal auf den Snapshot angewendet.",
    )
    min_quality = filter_columns[1].slider(
        "Min. Evidenzscore (%)",
        50,
        95,
        60,
        5,
        key="prematch_min_quality",
        help=(
            "Kein Gewinnmaß: 60 Punkte Venue-Stichproben, 20 Punkte Formstichproben "
            "und 20 Punkte Modellübereinstimmung."
        ),
    )
    days_ahead = filter_columns[2].slider(
        "Tage voraus", 1, 14, 7, key="prematch_days_ahead"
    )

    available_leagues = list(analyzer.engine.LEAGUES_CONFIG)
    defaults = [code for code in DEFAULT_PREMATCH_LEAGUES if code in available_leagues]
    if not defaults:
        defaults = available_leagues[: min(3, len(available_leagues))]
    all_scope_label = f"Alle ({len(available_leagues)})"
    favorite_scope_label = f"Favoriten ({len(defaults)})"
    league_scope = _segmented(
        "Ligen",
        [all_scope_label, favorite_scope_label, "Auswahl"],
        "prematch_league_scope_v2",
        all_scope_label,
    )
    if league_scope == favorite_scope_label:
        selected_leagues = defaults
        st.caption(
            ", ".join(_league_label_for_code(code) for code in selected_leagues)
        )
    elif league_scope == all_scope_label:
        selected_leagues = available_leagues
    else:
        selected_leagues = st.multiselect(
            "Ligen auswählen",
            available_leagues,
            default=defaults,
            format_func=_league_label_for_code,
            key="prematch_leagues",
        )

    action_columns = st.columns([1, 2])
    run_scan = action_columns[0].button(
        "BTTS-Wetten finden",
        type="primary",
        use_container_width=True,
        key="run_prematch_scan",
    )
    if run_scan and not selected_leagues:
        st.warning("Mindestens eine Liga auswählen.")
    elif run_scan:
        if scan_jobs.get_job(_job_key("prematch"))["state"] == "running":
            st.info("Der BTTS-Scan läuft bereits im Hintergrund.")
        else:
            st.session_state["prematch_pending_scope"] = _scope_signature(
                selected_leagues,
                days_ahead,
                search_date,
            )
            scan_jobs.start_job(
                _job_key("prematch"),
                _scan_prematch,
                args=(
                    analyzer,
                    list(selected_leagues),
                    days_ahead,
                    search_date,
                ),
                persist_name="prematch",
                persist_fn=_persist_prematch,
                persist_scope=_session_scope_id(),
            )

    job = scan_jobs.get_job(_job_key("prematch"))
    if job["state"] == "running":
        scan_progress_fragment(
            _job_key("prematch"),
            "BTTS-Scan",
        )
    elif job["state"] == "done":
        results = job.get("result")
        snapshot = {
            "version": PREMATCH_SNAPSHOT_VERSION,
            "scanned_at": datetime.now().astimezone().isoformat(),
            "scope": st.session_state.pop(
                "prematch_pending_scope",
                _scope_signature(selected_leagues, days_ahead, search_date),
            ),
            "results": results,
        }
        st.session_state["prematch_snapshot"] = snapshot
        st.session_state["prematch_results"] = results
        st.session_state["all_results"] = results
        scan_jobs.clear_job(_job_key("prematch"))
        if results.empty:
            window_label = _prematch_window_label(snapshot.get("scope"))
            st.error(
                f"NICHT WETTEN: Im Zeitraum {window_label} wurden für diese "
                "Auswahl keine kommenden Spiele gefunden."
            )
        else:
            st.success(f"{len(results)} Spiele geprüft — Ergebnis:")
    elif job["state"] == "error":
        st.error("Die BTTS-Suche konnte nicht abgeschlossen werden.")
        scan_jobs.clear_job(_job_key("prematch"))

    snapshot = st.session_state.get("prematch_snapshot")
    if not isinstance(snapshot, dict):
        st.info("Noch keine BTTS-Suche für diese Auswahl.")
        return
    if snapshot.get("version") != PREMATCH_SNAPSHOT_VERSION:
        st.warning("Dieses Prematch-Ergebnis stammt aus einer älteren App-Version. Wetten neu suchen.")
        return
    current_scope = _scope_signature(selected_leagues, days_ahead, search_date)
    if snapshot.get("scope") != current_scope:
        st.warning("Liga oder Zeitraum wurden seit dem Ergebnis geändert. Wetten neu suchen.")
        return
    results = snapshot.get("results")
    window_label = _prematch_window_label(snapshot.get("scope"))
    st.caption(
        f"Datenstand: {_format_snapshot_time(snapshot.get('scanned_at'))} · "
        f"Suchzeitraum: {window_label}"
    )
    if not isinstance(results, pd.DataFrame) or results.empty:
        st.info(f"Im Zeitraum {window_label} wurden keine kommenden Spiele gefunden.")
        return
    _render_prematch_results(
        results,
        min_probability,
        min_quality,
        scanned_at=snapshot.get("scanned_at"),
        validated_model_available=bool(analyzer.model_trained),
    )


def _live_probability(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        probability = float(value)
    except (TypeError, ValueError):
        return None
    return probability if math.isfinite(probability) and 0.0 <= probability <= 100.0 else None


def _live_market_signal(analysis: dict, market: str) -> tuple[Optional[float], str]:
    """Return the selected live-market probability and its concrete selection."""
    if not isinstance(analysis, dict):
        return None, "Ungültige Modelldaten"
    if market == "BTTS":
        return _live_probability(analysis.get("btts_prob")), "Beide Teams treffen"

    remaining = analysis.get("remaining_goals")
    if not isinstance(remaining, dict):
        return None, "Restspiel nicht berechenbar"
    if market == "Noch ein Tor":
        return (
            _live_probability(remaining.get("over_0_5_probability")),
            "Mindestens 1 weiteres Tor",
        )
    if market == "Team trifft noch":
        home_probability = _live_probability(remaining.get("home_scores_probability"))
        away_probability = _live_probability(remaining.get("away_scores_probability"))
        if home_probability is None or away_probability is None:
            return None, "Teamtor nicht berechenbar"
        if math.isclose(home_probability, away_probability, abs_tol=0.05):
            return None, "Kein klarer Teamvorteil"
        if home_probability > away_probability:
            return home_probability, f"{analysis.get('home_team', 'Heimteam')} trifft noch"
        return away_probability, f"{analysis.get('away_team', 'Auswärtsteam')} trifft noch"
    raise ValueError("Unbekannter Live-Markt")


def _filter_live_opportunities(
    analyses: list[dict],
    minimum_probability: int,
    minimum_quality: str,
    market: str = "BTTS",
) -> list[dict]:
    quality_rank = {"LOW": 1, "MEDIUM": 2}
    required_rank = {
        "Basis: teilweise Daten": 1,
        "Berechenbar": 1,
        "Streng: Live-xG + Prematch (empfohlen)": 2,
        "Live-xG + Prematch": 2,
    }.get(minimum_quality)
    if required_rank is None:
        raise ValueError("Unbekannte Live-Datenbasis")
    if market not in LIVE_MARKET_OPTIONS:
        raise ValueError("Unbekannter Live-Markt")

    opportunities = []
    for analysis in analyses:
        probability, _ = _live_market_signal(analysis, market)
        quality = analysis.get(
            "live_data_quality",
            analysis.get("btts_confidence", "INSUFFICIENT"),
        )
        if market == "BTTS" and analysis.get("btts_confidence") == "COMPLETE":
            continue
        if probability is None:
            continue
        if probability >= minimum_probability and quality_rank.get(quality, 0) >= required_rank:
            opportunities.append(analysis)
    return sorted(
        opportunities,
        key=lambda item: _live_market_signal(item, market)[0] or 0.0,
        reverse=True,
    )


@st.cache_resource(show_spinner=False)
def _live_ticker_resources(api_football_key):
    """Only the upstream feed and its credential are shared, keyed by provider account."""
    from live_football_feed import LiveFootballFeed
    from live_stat_archive import record_live_batch
    from live_football_source import LiveFootballSource
    return (LiveFootballFeed(retain_detail_history=True, observation_sink=record_live_batch),
            LiveFootballSource(api_football_key))


def _live_pressure_study_on():
    return os.getenv("BETBOY_LIVE_PRESSURE_STUDY") == "1"


def _live_session_connected():
    from streamlit import runtime
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    ctx = get_script_run_ctx()
    return ctx is not None and runtime.exists() and runtime.get_instance().is_active_session(ctx.session_id)


def _live_viewer_active(owner):
    from customer_access import ACCESS_KEY, CustomerAccessDenied, assert_current_scope, enabled
    # Reading session state is also a Streamlit execution-control yield point:
    # a pending navigation rerun can interrupt between provider calls.
    if st.session_state.get("workspace") != "Live" or not _live_session_connected():
        return False
    if enabled():
        if not owner or st.session_state.get(ACCESS_KEY, {}).get("account_id") != owner:
            return False
        try:
            assert_current_scope(st.context.cookies, owner, "live")
        except CustomerAccessDenied:
            return False
    return True


def _analyze_ticker_fixture(fixture, analyzer):
    from live_football_source import analyze_detail

    return analyze_detail(fixture, live_only=True)


def _live_closed_window(fixture):
    """A current scoreboard can establish a closed model window, even without xG."""
    from live_market_comparison import MIN_PUBLIC_LIVE_MINUTE
    from redcard_events import period_clock, score_pair
    status = fixture["fixture"]["status"]
    phase, minute = status.get("short"), status.get("elapsed")
    extra = status.get("extra")
    extra = 0 if extra is None else extra
    if score_pair(fixture.get("goals")) is None:
        return "Spielstand unklar"
    if phase in ("INT", "SUSP"):
        return "Spiel unterbrochen – kein neuer Tipp"
    if phase in ("ET", "BT", "P"):
        if type(minute) is not int or not 90 <= minute <= 130 or type(extra) is not int or not 0 <= extra <= 40:
            return "Spielzeit unklar"
        return "Elfmeterschießen – kein neuer Tipp" if phase == "P" else "Verlängerung – kein neuer Tipp"
    if period_clock(phase, minute, extra) is None:
        return "Spielzeit unklar"
    if phase == "1H" and minute < MIN_PUBLIC_LIVE_MINUTE:
        return "Noch zu früh für einen Live-Tipp"
    if phase == "2H" and minute >= 90:
        return "Keine neuen Tipps ab Minute 90"
    return None


def _live_analysis_gap(fixture):
    """Explain an observable missing input, never guess why a provider withheld it."""
    from live_football_board import MISSING_XG_REASON, native_stat_pairs
    from live_recent_pressure import assess_recent_pressure

    if fixture["fixture"]["status"].get("short") == "HT":
        return "Halbzeit – kein neuer Live-Trend"
    if fixture.get("statistics") == []:
        return "Noch keine Live-Statistik"
    # Read only the current fixture's own rows. Another game's data, a missing
    # detail packet, or an incomplete model output cannot establish missing xG.
    fid = fixture["fixture"]["id"]
    pairs = native_stat_pairs(fixture, fid)
    phase_status = None
    if isinstance(fixture.get("statistics"), list) and isinstance(fixture.get("events"), list):
        _, phase_status = assess_recent_pressure(fixture, ())
        if phase_status == "inconsistent":
            return "Live-Daten passen nicht zusammen"
    if pairs is not None and None in pairs["xg"]:
        return MISSING_XG_REASON
    if phase_status == "missing_stats":
        return "Live-Statistik unvollständig"
    return "Kein verlässlicher Live-Tipp"


def _assess_live_fixture(fixture, ordinary, dismissal, *, age, freemode, recent_window=None,
                         phase_status="collecting"):
    """One automatic regulation market, ranked on the information in this live game.

    The specialist's raw next-goal probability is not a comparable lift. Its
    manual research view is unchanged; the ticker uses one joint distribution.
    """
    from live_football_source import confirmed_live_dismissals
    from live_football_board import live_percent, native_stat_pairs
    from live_market_comparison import (
        LIVE_ONLY_MODEL_VERSION, LIVE_PHASE_MODEL_VERSION, LIVE_ANCHOR_MODEL_VERSION,
        anchor_scope, compare_public_anchor,
        compare_live_markets, compare_recent_phase_markets, display_market,
    )
    from live_tip_surface import live_snapshot_fields
    from redcard_events import score_pair
    from football_recommendations import LIVE_MAX_AGE_SECONDS

    if type(age) not in (int, float) or not 0 <= age <= LIVE_MAX_AGE_SECONDS:
        return None, "Kein aktueller Detailstand"
    if closed := _live_closed_window(fixture):
        return None, closed
    if not ordinary:
        return None, _live_analysis_gap(fixture)
    teams, source = fixture["teams"], fixture["fixture"]
    phase = source["status"]
    home, away = teams["home"], teams["away"]
    score = score_pair(fixture["goals"])
    native = dict(fixture_id=source["id"], minute=phase["elapsed"], phase=phase["short"],
                  extra=phase.get("extra"), home_id=home["id"], away_id=away["id"],
                  home_goals=score[0], away_goals=score[1])
    clock = ordinary.get("phase_data") or {}
    model_identity = dict(fixture_id=ordinary.get("fixture_id"), minute=ordinary.get("minute"),
                          phase=clock.get("status"), extra=clock.get("extra"),
                          home_id=ordinary.get("home_team_id"), away_id=ordinary.get("away_team_id"),
                          home_goals=ordinary.get("home_score"), away_goals=ordinary.get("away_score"))
    if ("extra" not in clock or not isinstance(ordinary.get("model_version"), str)
            or not ordinary["model_version"].strip()
            or ordinary.get("home_team") != home["name"] or ordinary.get("away_team") != away["name"]
            or any(type(model_identity[k]) is not type(v) or model_identity[k] != v for k, v in native.items())):
        return None, "Live-Stand nicht eindeutig"
    recent_model = ordinary["model_version"] == LIVE_ONLY_MODEL_VERSION
    output_version = ordinary["model_version"]
    if recent_model:
        if phase["short"] == "HT":
            return None, "Halbzeit – kein neuer Live-Trend"
        # Scheduled kickoff identifies the fixture, not the actual whistle.
        # The feed has already verified the recent game clock against receipt times.
        if recent_window is None:
            return None, {
                "collecting": "Live-Verlauf wird gesammelt",
                "missing_stats": "Live-Statistik unvollständig",
            }.get(phase_status, "Live-Daten passen nicht zusammen")
        if anchor_scope(fixture):
            output_version = LIVE_ANCHOR_MODEL_VERSION
            choices = compare_public_anchor(ordinary, recent_window, league=fixture["league"]["id"])
        else:
            output_version = LIVE_PHASE_MODEL_VERSION
            choices = compare_recent_phase_markets(ordinary, recent_window)
        if choices is None:
            return None, "Live-Daten passen nicht zusammen"
    else:
        choices = compare_live_markets(ordinary)
    if choices is None:
        return None, _live_analysis_gap(fixture)
    cards = [(side, minute, extra) for side, minute, extra, off in confirmed_live_dismissals(fixture) if not off]
    if any(sum(c[0] == side for c in cards) != ordinary["red_cards"].get(f"{side}_count")
           for side in ("home", "away")):
        return None, "Platzverweisstand nicht eindeutig"
    if not choices or not choices[0].has_clear_lift:
        return None, "Geprüft – kein Tipp"
    pick = choices[0]
    market_label = display_market(pick.market)

    def num(value, places):
        return f"{value:.{places}f}".replace(".", ",")

    dismissal_note = ""
    if len(cards) == 1:
        side, minute, extra = cards[0]
        when = f"{minute}+{extra}" if extra else str(minute)
        dismissal_note = f", Rot für {teams[side]['name']} ({when}′)"
    if recent_model:
        home_xg, away_xg = recent_window["deltas"]["xg"]
        shot_home, shot_away = recent_window["deltas"]["on_target"]
        reason = (
            f"Letzte {recent_window['minutes']} Spielminuten: Torchancen (xG) "
            f"{num(home_xg, 2)} zu {num(away_xg, 2)}, {shot_home}:{shot_away} Schüsse aufs Tor. "
            f"Bei {score[0]}:{score[1]}{dismissal_note} und gleicher Restzeit steigt die Modellchance "
            f"mit dieser Phase von {live_percent(pick.reference * 100)} auf {live_percent(pick.probability * 100)}."
        )
    else:
        basis = ordinary["xg_data"]
        stats = native_stat_pairs(fixture, native["fixture_id"]) or {}
        on_target = stats.get("on_target", (None, None))
        shots = stats.get("shots", (None, None))
        shot_note = (f" {on_target[0]}:{on_target[1]} Schüsse aufs Tor."
                     if all(type(value) is int for value in (*on_target, *shots))
                     and all(on <= total for on, total in zip(on_target, shots, strict=True)) else "")
        situation = f"{home['name']} – {away['name']}, {score[0]}:{score[1]}{dismissal_note}"
        reason = (f"{situation}. Torchancen (xG): {num(basis['home_xg'], 2)} zu {num(basis['away_xg'], 2)}.{shot_note} "
                  f"Bei gleichem Stand und gleicher Restzeit: {live_percent(pick.reference * 100)} ohne Live-Signale, "
                  f"jetzt {live_percent(pick.probability * 100)}.")
    item = dict(ordinary, model_version=output_version,
                live_comparison={"market": pick.market, "side": pick.side, "label": pick.label,
                                            "market_label": market_label, "reason": reason, "lift": pick.lift})
    candidate = live_football_candidate(item, market=market_label, selection=pick.label,
                                       probability=100 * pick.probability, snapshot_age_seconds=age, freemode=freemode)
    fields = live_snapshot_fields(candidate, item, red=False)
    if not candidate.forecast_available or not fields or any(
            type(fields[k]) is not type(v) or fields[k] != v for k, v in native.items()):
        return None, "Live-Stand nicht eindeutig"
    return (candidate, item, False), "Live-Tipp"


def _record_ticker_pressure_study(feed, game, ordinary, history, *, received_at, now, viewer_active, writer=None):
    """Internal paired observation only; never replaced or consumed by the UI pick."""
    from live_football_board import fresh_age
    from live_market_comparison import LIVE_ONLY_MODEL_VERSION, paired_live_market_probabilities
    from live_recent_pressure import recent_pressure

    if (not isinstance(ordinary, dict) or ordinary.get("model_version") != LIVE_ONLY_MODEL_VERSION
            or not history or not viewer_active() or fresh_age(game.detailed_at, now) is None
            or fresh_age(received_at, now) is None or received_at < game.detailed_at):
        return
    try:
        clock = ordinary["phase_data"]
        kickoff = datetime.fromisoformat(ordinary["scheduled_start"])
        since_kickoff = (received_at - kickoff).total_seconds() / 60
        if not clock["elapsed_minutes"] - 5 <= since_kickoff <= clock["elapsed_minutes"] + 60:
            return
        window = recent_pressure(game.fixture, history)
        if window is None or not (pairs := paired_live_market_probabilities(ordinary, window)):
            return
        with feed.current_detail(game.id, game.detailed_at, game.fixture) as current:
            if not current:
                return
        if not viewer_active():
            return
        if writer is None:
            from live_pressure_study import record_live_pressure_pair
            writer = record_live_pressure_pair
        writer(fixture_id=game.id, home_id=ordinary["home_team_id"], away_id=ordinary["away_team_id"],
               scheduled_start=kickoff, snapshot_at=received_at, minute=ordinary["minute"],
               phase=clock["status"], home_goals=ordinary["home_score"], away_goals=ordinary["away_score"],
               pairs=pairs, now=now)
    except (ArithmeticError, AttributeError, KeyError, OSError, TypeError, ValueError, sqlite3.Error) as exc:
        # An optional analysis receipt is never required to show a public result.
        logging.getLogger(__name__).warning("Live pressure evidence skipped: %s", type(exc).__name__)


def _live_status(state):
    """Only transitions of fixed codes; never log credentials, fixtures or viewers."""
    if st.session_state.get("_live_status") != state:
        st.session_state["_live_status"] = state
        print(f"Live-Ticker: {state}", flush=True)


def _render_live_football(analyzer, *, viewer_active):
    from live_football_board import fresh_age, games_in_start_order, render_board
    from live_market_comparison import LIVE_ANCHOR_MODEL_VERSION, LIVE_ONLY_MODEL_VERSION, LIVE_PHASE_MODEL_VERSION
    from live_recent_pressure import assess_recent_pressure
    config = load_app_config(st)
    if not config.api_football_key:
        _live_status("not_configured")
        st.info("Der Live-Spielstand ist vorübergehend nicht verfügbar.")
        return
    feed, source = _live_ticker_resources(config.api_football_key)
    now = datetime.now(timezone.utc)
    board = st  # A warm refresh must leave the existing scoreboard in place during I/O.
    loading_text = "Live-Spielstände werden geladen …"
    if feed.awaiting_discovery(now):
        board = st.empty()
        board.info(loading_text)
    view = feed.tick_view(source, now=now, viewer_active=viewer_active)
    if not viewer_active():
        _live_status("inactive")
        board.info("Live-Zugang nicht verfügbar.")
        return
    if view.loading:
        _live_status("loading")
        board.info(loading_text)
        return
    _live_status(view.issue.value if view.issue else ("ready" if view.rows else "empty"))
    games = games_in_start_order(view.rows)
    admitted, reasons = {}, {}
    study, paired_observations = _live_pressure_study_on(), []
    phase_probes = []
    now = datetime.now(timezone.utc)
    for game in games:
        age = fresh_age(game.detailed_at, now)
        try:
            state = (_live_closed_window(game.fixture)
                     if age is not None or fresh_age(game.observed_at, now) is not None else None)
            if state or age is None:
                reasons[game.id] = state or ("Spielereignisse fehlen" if fresh_age(game.stats_at, now) is not None
                                             else "Nur Spielstand verfügbar" if game.detailed_at is None
                                             and fresh_age(game.observed_at, now) is not None
                                             else "Kein aktueller Detailstand")
                continue
            ordinary, dismissal = _analyze_ticker_fixture(game.fixture, analyzer)
            entry = view.rows[game.id]
            phase_history = entry.get("phase_detail_history", ())
            received = entry.get("pressure_received_at")
            window, phase_status = None, "collecting"
            if ordinary is not None and ordinary.get("model_version") == LIVE_ONLY_MODEL_VERSION:
                if phase_history and (fresh_age(received, now) is None or received < game.detailed_at):
                    phase_status = "inconsistent"
                else:
                    window, phase_status = assess_recent_pressure(game.fixture, phase_history)
                    if phase_status == "collecting" and entry.get("phase_clock_inconsistent") is True:
                        phase_status = "inconsistent"
            if study and ordinary is not None and (history := entry.get("detail_history")):
                paired_observations.append((game, ordinary, history, received))
            best, status = _assess_live_fixture(
                game.fixture, ordinary, dismissal, age=age, freemode=config.freemode,
                recent_window=window, phase_status=phase_status,
            )
            if window and phase_status == "ready":
                phase_probes.append((game, ordinary, window, received))
        except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError):
            # Malformed data in one game cannot erase the rest of the scoreboard.
            reasons[game.id] = "Kein verlässlicher Live-Tipp"
            continue
        if best is not None:
            admitted[game.id] = best
        else:
            reasons[game.id] = status
    preferred_id = max(admitted, key=lambda fid: (admitted[fid][1]["live_comparison"]["lift"],
                                                  admitted[fid][0].model_probability, -fid), default=None)

    recorded = set()

    def publish_pick(game, pair, emit):
        candidate, item, red = pair
        if not viewer_active():
            return False
        snapshot_at = (view.rows[game.id]["pressure_received_at"]
                       if item["model_version"] in (LIVE_PHASE_MODEL_VERSION, LIVE_ANCHOR_MODEL_VERSION)
                       else game.detailed_at)
        with feed.current_detail(game.id, game.detailed_at, game.fixture) as current:
            publish_time = datetime.now(timezone.utc)
            age = fresh_age(snapshot_at, publish_time)
            if not current or age is None or fresh_age(game.detailed_at, publish_time) is None:
                return False
            emit(candidate)
        # One game, one model choice in this feed snapshot, even when visible in two places.
        # Do not hold up feed publication during receipt I/O.
        if game.id not in recorded:
            recorded.add(game.id)
            record_visible_analysis(candidate, item, snapshot_at=snapshot_at.isoformat(), age_seconds=age, red=red)
        return True

    with board.container():
        render_board(st, games, admitted, preferred_id=preferred_id,
                     format_time=_format_snapshot_time, publish_pick=publish_pick, reasons=reasons,
                     now=datetime.now(timezone.utc), refresh_issue=view.issue)
    for game, ordinary, history, received in paired_observations:
        _record_ticker_pressure_study(feed, game, ordinary, history, received_at=received,
                                     now=datetime.now(timezone.utc), viewer_active=viewer_active)
    for game, ordinary, window, received in phase_probes:
        try:
            import live_phase_probe
            live_phase_probe.record(feed, game, ordinary, window, received,
                                    now=datetime.now(timezone.utc), viewer_active=viewer_active)
        except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError,
                OSError, RuntimeError, StopIteration, sqlite3.Error) as exc:
            logging.getLogger(__name__).warning("Live phase comparison skipped: %s", type(exc).__name__)


def _red_card_entry(
    alert_system,
    card: dict,
    analyzer=None,
    api_key: Optional[str] = None,
    *,
    fixture_red_card_count: int,
) -> dict:
    from redcard_events import period_clock, regulation_clock

    match = card["match"]
    fixture_id = match["fixture"]["id"]
    home = match["teams"]["home"]
    away = match["teams"]["away"]
    home_goals = match.get("goals", {}).get("home")
    away_goals = match.get("goals", {}).get("away")
    entry = {
        "card": card,
        "home": home["name"],
        "away": away["name"],
        "score": f"{home_goals}-{away_goals}" if home_goals is not None and away_goals is not None else "n/a",
        "live_stats": None,
        "prediction": None,
        "prediction_minute": None,
        "fixture_red_card_count": fixture_red_card_count,
        "error": None,
    }
    if fixture_red_card_count != 1:
        entry["error"] = "Das einzelne 11 gegen 10 ist für dieses Spiel nicht belegt."
        return entry
    if home_goals is None or away_goals is None:
        entry["error"] = "Aktueller Spielstand fehlt"
        return entry

    if card.get("team_id") == home["id"]:
        red_side = "home"
        opponent = away["name"]
    elif card.get("team_id") == away["id"]:
        red_side = "away"
        opponent = home["name"]
    else:
        entry["error"] = "Team des Platzverweises ist nicht eindeutig"
        return entry

    entry["red_side"] = red_side
    entry["opponent"] = opponent
    snapshot_minute = alert_system.model_snapshot_minute(match)
    if snapshot_minute is None:
        entry["error"] = "Aktuelle Spielminute liegt außerhalb des unterstützten 0-93-Modells"
        return entry
    status = match["fixture"]["status"]
    phase, extra = status.get("short"), status.get("extra")
    if phase == "2H" and snapshot_minute >= 90:
        entry["error"] = "Nachspielzeit: Die verbleibende Spielzeit ist unbekannt; keine neue Prognose."
        return entry
    snapshot_clock = period_clock(phase, snapshot_minute, 0 if extra is None else extra)
    try:
        card_clock = regulation_clock({"time": {"elapsed": card.get("minute"),
                                               "extra": card.get("extra_minute")}}, phase)
    except ValueError:
        card_clock = None
    if snapshot_clock is None or card_clock is None or card_clock > snapshot_clock:
        entry["error"] = "Platzverweis und regulärer Spielstand sind zeitlich nicht gemeinsam belegt."
        return entry
    entry["prediction_minute"] = snapshot_minute
    entry["live_stats"] = alert_system.get_live_stats(fixture_id, home["id"], away["id"])
    if alert_system.predictor:
        from red_card_impact_predictor import RED_CARD_MODEL_VERSION
        prior_home, prior_away = _red_card_prematch_priors(
            home["id"],
            away["id"],
            match.get("league", {}).get("id"),
            _analyzer=analyzer,
            api_key=api_key,
        )
        prediction = alert_system.predictor.predict(
            minute=snapshot_minute,
            home_goals=home_goals,
            away_goals=away_goals,
            red_card_team=red_side,
            live_stats=entry["live_stats"],
            prior_home_goals=prior_home,
            prior_away_goals=prior_away,
            red_card_minute=card.get("minute"),
        )
        entry["prediction"] = asdict(prediction)
        entry["model_version"] = RED_CARD_MODEL_VERSION
    return entry


@st.cache_data(ttl=3600, show_spinner=False)
def _red_card_prematch_priors(
    home_team_id: int,
    away_team_id: int,
    league_id,
    _analyzer=None,
    api_key: Optional[str] = None,
):
    """Prematch-Torerwartung fuer das Rotkarten-Kontextmodell (Staerke-Daempfung)."""
    if not isinstance(league_id, int):
        return None, None
    try:
        from api_football import APIFootball
        from ultra_live_scanner_v3 import UltraLiveScanner

        if _analyzer is None or not api_key:
            return None, None
        api = APIFootball(api_key)
        scanner = UltraLiveScanner(_analyzer, api)
        return scanner._get_prematch_goal_priors(home_team_id, away_team_id, league_id)
    except Exception:
        return None, None


@_serialized_analyzer(position=3)
def _scan_red_cards(
    api_key: str,
    league_ids: Optional[list[int]],
    scope_label: str,
    analyzer=None,
    progress_cb=None,
    streamlit_mode: bool = True,
) -> dict:
    import red_card_bot as red_card_module
    from redcard_signal_log import log_signal as record_shadow_signal

    if getattr(red_card_module, "RED_CARD_BOT_VERSION", 0) < 3:
        red_card_module = importlib.reload(red_card_module)
    RedCardBotEnhanced = red_card_module.RedCardBotEnhanced

    scanned_at = datetime.now().astimezone().isoformat()
    if progress_cb:
        progress_cb(0.03, "Live-Spielplan wird geladen")
    # Hintergrund-tauglich: im Worker streamlit_mode=False, weil der Bot
    # sonst st.session_state ohne Session-Kontext anfasst.
    finder = RedCardBotEnhanced(
        api_key=api_key,
        streamlit_mode=streamlit_mode,
    )
    live_matches = finder.get_live_matches(league_ids)
    if progress_cb:
        progress_cb(
            0.15,
            f"{len(live_matches)} Live-Spiele werden geprüft",
        )
    cards = []
    total = max(len(live_matches), 1)
    for index, match in enumerate(live_matches):
        match_cards = finder.check_match_for_red_cards(match, include_seen=True)
        for card in match_cards:
            entry = _red_card_entry(
                finder,
                card,
                analyzer=analyzer,
                api_key=api_key,
                fixture_red_card_count=card["source_dismissal_count"],
            )
            cards.append(entry)
            # Independent research cohort: every fresh, supported scan prediction,
            # including those never displayed. Never replay an old scan on page load.
            if entry.get("prediction"):
                age = _snapshot_age_seconds(scanned_at)
                if age is not None and 0 <= age <= _football_recommendations.LIVE_MAX_AGE_SECONDS:
                    record_shadow_signal(entry)
        if progress_cb:
            progress_cb(
                0.15 + 0.80 * (index + 1) / total,
                f"Spiel {index + 1}/{len(live_matches)} auf Platzverweise geprüft",
            )
    if progress_cb:
        progress_cb(1.0, f"Fertig: {len(cards)} Platzverweise gefunden")
    return {
        "version": RED_CARD_SNAPSHOT_VERSION,
        "scanned_at": scanned_at,
        "scope": scope_label,
        "live_matches": len(live_matches),
        "cards": cards,
        "errors": list(finder.errors),
    }


def _render_red_card_detail(entry: dict) -> None:
    card = entry["card"]
    st.subheader(f"{entry['home']} vs {entry['away']}")
    caption_parts = [
        entry["score"],
        f"Platzverweis Minute {card['minute']}",
        f"{card['player']} ({card['team']})",
    ]
    if entry.get("prediction_minute") is not None:
        caption_parts.append(f"Modell-Snapshot Minute {entry['prediction_minute']}")
    st.caption(" | ".join(caption_parts))
    if entry.get("error"):
        st.warning(entry["error"])
        return

    prediction = entry.get("prediction")
    if not prediction:
        st.warning("Für dieses Ereignis ist kein Wirkungsmodell verfügbar.")
        return

    next_goal = st.columns(3)
    next_goal[0].metric(
        f"{entry['opponent']} trifft",
        f"{prediction['next_goal_by_opponent'] * 100:.0f}%",
    )
    next_goal[1].metric(
        f"{card['team']} trifft",
        f"{prediction['next_goal_by_red_team'] * 100:.0f}%",
    )
    next_goal[2].metric("Kein Tor mehr", f"{prediction['no_more_goals'] * 100:.0f}%")

    outcomes = st.columns(3)
    outcomes[0].metric(
        f"{entry['opponent']} gewinnt",
        f"{prediction['opponent_wins'] * 100:.0f}%",
    )
    outcomes[1].metric("Unentschieden", f"{prediction['draw'] * 100:.0f}%")
    outcomes[2].metric(
        f"{card['team']} gewinnt",
        f"{prediction['red_team_wins'] * 100:.0f}%",
    )
    st.caption(
        f"Modell-Datenbasis: {prediction['data_quality']} | Erwartete Zeit bis zum nächsten Tor: "
        f"{prediction['expected_minutes_to_goal']:.0f} Minuten"
    )

    context = prediction.get("context_effects") or {}
    adjustments = context.get("adjustments") or []
    if adjustments:
        ratio = context.get("strength_ratio")
        ratio_label = (
            f" | Stärkeverhältnis 10-Mann-Team: {ratio:.2f}x"
            if isinstance(ratio, (int, float))
            else ""
        )
        st.caption(
            "Kontext-Adjustment: " + "; ".join(adjustments) + ratio_label
        )

    live_stats = entry.get("live_stats")
    if live_stats:
        stats = pd.DataFrame(
            [
                {
                    "Team": entry["home"],
                    "Ballbesitz %": live_stats.get("possession_home"),
                    "Schüsse aufs Tor": live_stats.get("shots_on_goal_home"),
                    "Angriffe": live_stats.get("total_attacks_home"),
                },
                {
                    "Team": entry["away"],
                    "Ballbesitz %": live_stats.get("possession_away"),
                    "Schüsse aufs Tor": live_stats.get("shots_on_goal_away"),
                    "Angriffe": live_stats.get("total_attacks_away"),
                },
            ]
        )
        st.dataframe(stats, use_container_width=True, hide_index=True)

    if prediction["too_late_for_signal"]:
        st.warning("Zu wenig Restzeit für ein belastbares Modellsignal.")
    elif prediction["model_signals"]:
        st.info("Modellsignale: " + " | ".join(prediction["model_signals"]))
    if prediction["risk_flags"]:
        st.warning("Risikofaktoren: " + " | ".join(prediction["risk_flags"]))


def _render_red_cards(analyzer) -> None:
    config = load_app_config(st)
    scan_scope = "Weltweit"
    st.caption("Die weltweite Suche läuft einmalig und prüft auch Spiele außerhalb der konfigurierten Ligen.")
    if st.button(
        "Weltweite Platzverweis-Suche starten",
        type="primary",
        use_container_width=True,
        key="run_red_card_scan",
    ):
        if not config.api_football_key:
            st.error("Die Platzverweis-Suche ist vorübergehend nicht verfügbar.")
        elif scan_jobs.get_job(_job_key("red_cards"))["state"] == "running":
            st.info("Der Platzverweis-Scan läuft bereits im Hintergrund.")
        else:
            scan_jobs.start_job(
                _job_key("red_cards"),
                _scan_red_cards,
                args=(config.api_football_key, None, scan_scope, analyzer),
                kwargs={"streamlit_mode": False},
                persist_name="red_cards",
                persist_fn=_persist_red_cards,
                persist_scope=_session_scope_id(),
            )

    job = scan_jobs.get_job(_job_key("red_cards"))
    if job["state"] == "running":
        scan_progress_fragment(
            _job_key("red_cards"),
            "Platzverweis-Scan",
        )
    elif job["state"] == "done":
        red_card_snapshot = job.get("result")
        st.session_state["red_card_snapshot"] = red_card_snapshot
        scan_jobs.clear_job(_job_key("red_cards"))
    elif job["state"] == "error":
        st.error("Die Platzverweis-Suche konnte nicht abgeschlossen werden.")
        scan_jobs.clear_job(_job_key("red_cards"))

    snapshot = st.session_state.get("red_card_snapshot")
    if not snapshot:
        st.info("Noch keine Platzverweis-Suche.")
        return
    if snapshot.get("version") != RED_CARD_SNAPSHOT_VERSION:
        st.warning("Dieses Platzverweis-Ergebnis stammt aus einer älteren App-Version. Wetten neu suchen.")
        return
    if snapshot.get("scope") != scan_scope:
        st.warning("Der Suchumfang wurde seit dem Ergebnis geändert. Wetten neu suchen.")
        return

    st.caption(
        f"Datenstand: {_format_snapshot_time(snapshot.get('scanned_at'))} | "
        f"Umfang: {snapshot.get('scope')}"
    )
    if snapshot.get("errors"):
        st.warning(
            f"{len(snapshot['errors'])} Provider-Abfragen sind fehlgeschlagen; "
            "vorhandene Ereignisse bleiben sichtbar."
        )
    if not snapshot["cards"]:
        st.error("NICHT WETTEN: Kein aktueller Platzverweis mit prüfbarem Markt gefunden.")
        return

    snapshot_age = _snapshot_age_seconds(snapshot.get("scanned_at"))
    if snapshot_age is None or not 0 <= snapshot_age <= _football_recommendations.LIVE_MAX_AGE_SECONDS:
        st.info("Kein aktueller Modellvorschlag. Die weltweite Suche bei Bedarf erneut starten.")
        return
    candidate_entries = [
        (
            red_card_candidate(
                entry,
                snapshot_age_seconds=snapshot_age,
                freemode=_freemode_enabled(),
            ),
            entry,
        )
        for entry in snapshot["cards"]
    ]
    candidate_entries.sort(
        key=lambda pair: (
            pair[0].model_ready,
            pair[0].risk_adjusted_probability or -1.0,
        ),
        reverse=True,
    )
    candidate_entries = candidate_entries[:3]
    sort_mode = display_order_control(st, key='live_redcard_order')
    candidate_entries = ordered_event_rows(candidate_entries, mode=sort_mode,
        event_key=lambda pair: pair[0].event_key,
        starts_at=lambda pair: pair[1].get('card', {}).get('match', {}).get('fixture', {}).get('date'),
        probability=lambda pair: recommendation_probability(pair[0]))
    detail_key = "red_card_detail"
    by_id = {pair[0].event_key: pair for pair in candidate_entries}
    detail_options = list(by_id)
    if st.session_state.get(detail_key) not in detail_options:
        st.session_state[detail_key] = detail_options[0]
    selected = st.selectbox(
        "Wettkandidat",
        detail_options,
        format_func=lambda card_id: (
            f"{'Berechnet' if by_id[card_id][0].forecast_available else 'Daten offen'} | "
            f"{by_id[card_id][0].event_label} | {by_id[card_id][0].selection}"
        ),
        key=detail_key,
    )
    candidate, entry = by_id[selected]
    render_model_selection(candidate, save_source="Live nach Platzverweis", analysis_only=True)
    if entry.get("error"):
        st.caption(entry["error"])
    record_visible_analysis(
        candidate, entry, snapshot_at=snapshot.get("scanned_at"), age_seconds=snapshot_age, red=True
    )


def render_live(analyzer) -> None:
    from customer_access import ACCESS_KEY
    owner = st.session_state.get(ACCESS_KEY, {}).get("account_id")
    def viewer_active():
        return _live_viewer_active(owner)

    from editorial_theme import live_pitch_css
    st.markdown(live_pitch_css(), unsafe_allow_html=True)

    # Register before checking connectivity: a transient disconnect at the
    # first render must not permanently prevent the next authorized tick.
    @st.fragment(run_every=15)
    def open_ticker():
        denied = False
        def can_show():
            nonlocal denied
            if not denied:
                denied = not viewer_active()
            return not denied
        if not can_show():
            _live_status("inactive")
            st.info("Live-Zugang nicht verfügbar.")
            return
        today = zurich_today()
        weekday = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")[today.weekday()]
        st.markdown(
            '<header class="bb-live-mast"><div class="bb-live-mast__brand">BetBoy <b>Live</b></div>'
            '<h1>Live Wettfinder</h1>'
            f'<time datetime="{today.isoformat()}">{weekday}, {today:%d.%m.%Y}</time></header>',
            unsafe_allow_html=True,
        )
        _render_live_football(analyzer, viewer_active=can_show)
        # Age out any visible manual result on the same clock as the board.
        # A closed drawer never reads its snapshot; only the explicit button starts a scan.
        with st.expander("Manuelle weltweite Platzverweis-Suche", key="live_worldwide_research", on_change="rerun"):
            if st.session_state.get("live_worldwide_research") is True and can_show():
                if analyzer is None:
                    st.info("Die manuelle Platzverweis-Suche ist nicht verfügbar.")
                else:
                    _render_red_cards(analyzer)

    open_ticker()


def _render_model_validation(analyzer) -> None:
    if analyzer.model_trained:
        metrics = analyzer.model_metrics
        st.success("Das ML-Modell hat das chronologische Brier-Gate bestanden.")
        columns = st.columns(4)
        columns[0].metric("Training", metrics.get("training_matches", 0))
        columns[1].metric("Holdout", metrics.get("validation_matches", 0))
        columns[2].metric("Brier", _format_optional(metrics.get("brier_score"), 4))
        columns[3].metric(
            "Basis-Brier", _format_optional(metrics.get("baseline_brier_score"), 4)
        )

        importance = pd.DataFrame(
            {
                "Merkmal": ML_FEATURE_NAMES,
                "Bedeutung": analyzer.ml_model.feature_importances_,
            }
        ).sort_values("Bedeutung", ascending=True)
        figure = px.bar(
            importance,
            x="Bedeutung",
            y="Merkmal",
            orientation="h",
            color_discrete_sequence=["#1f8a70"],
        )
        figure.update_layout(height=390, margin=dict(l=0, r=12, t=12, b=30))
        st.plotly_chart(figure, use_container_width=True, config={"displayModeBar": False})
    elif analyzer.model_metrics:
        st.warning(
            "ML ist inaktiv, weil es die chronologische Prävalenz-Baseline nicht geschlagen hat."
        )
    else:
        st.warning("ML ist wegen zu wenig leakage-freier Trainingsdaten inaktiv.")

    if ML_MODEL_PATH.exists():
        trained_at = datetime.fromtimestamp(ML_MODEL_PATH.stat().st_mtime).strftime(
            "%d.%m.%Y %H:%M"
        )
        st.caption(f"Modelldatei zuletzt geändert: {trained_at}")


def _run_data_refresh(analyzer, leagues: list[str], force: bool) -> int:
    progress = st.progress(
        0.01,
        text=f"1 % · {len(leagues)} Ligen werden vorbereitet",
    )
    status = st.empty()
    refreshed = 0
    total = max(len(leagues), 1)
    try:
        for index, league_code in enumerate(leagues):
            status.caption(f"Lade {league_code} ({index + 1}/{len(leagues)})")
            analyzer.engine.fetch_league_matches(league_code, force_refresh=force)
            refreshed += 1
            fraction = (index + 1) / total
            progress.progress(
                fraction,
                text=f"{int(round(fraction * 100))} % · "
                f"Liga {index + 1}/{len(leagues)} aktualisiert",
            )
    finally:
        status.empty()
        progress.empty()
    return refreshed


def _smart_refresh(analyzer, leagues: list[str]) -> int:
    connection = _get_db_connection("btts_data.db")
    refreshed = 0
    progress = st.progress(
        0.01,
        text=f"1 % · {len(leagues)} Ligen werden geprüft",
    )
    status = st.empty()
    try:
        cursor = connection.cursor()
        placeholder = "%s" if hasattr(connection, "info") else "?"
        total = max(len(leagues), 1)
        for index, league_code in enumerate(leagues):
            status.caption(f"Prüfe {league_code} ({index + 1}/{len(leagues)})")
            cursor.execute(
                f"SELECT MAX(date) FROM matches WHERE league_code = {placeholder}",
                (league_code,),
            )
            row = cursor.fetchone()
            last_date = row[0] if row else None
            is_current = False
            if last_date:
                try:
                    last_day = pd.to_datetime(last_date).date()
                    is_current = (datetime.now().date() - last_day).days <= 2
                except (TypeError, ValueError, OverflowError):
                    is_current = False
            if not is_current:
                analyzer.engine.fetch_league_matches(league_code, force_refresh=False)
                refreshed += 1
            fraction = (index + 1) / total
            progress.progress(
                fraction,
                text=f"{int(round(fraction * 100))} % · "
                f"Liga {index + 1}/{len(leagues)} geprüft",
            )
    finally:
        connection.close()
        status.empty()
        progress.empty()
    return refreshed


def _training_match_count() -> int:
    connection = _get_db_connection("btts_data.db")
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM matches WHERE btts IS NOT NULL")
        return int(cursor.fetchone()[0])
    finally:
        connection.close()


def _render_data_management(analyzer) -> None:
    available = list(analyzer.engine.LEAGUES_CONFIG)
    all_scope_label = f"Alle ({len(available)})"
    scope = _segmented(
        "Datenumfang",
        [all_scope_label, "Auswahl"],
        "data_league_scope_v2",
        all_scope_label,
    )
    if scope == all_scope_label:
        selected = available
    else:
        defaults = [code for code in ["BL1", "PL", "PD"] if code in available]
        selected = st.multiselect(
            "Ligen",
            available,
            default=defaults,
            format_func=_league_label_for_code,
            key="data_selected_leagues",
        )

    refresh_columns = st.columns(2)
    smart = refresh_columns[0].button(
        "Nur veraltete Daten laden",
        use_container_width=True,
        key="smart_data_refresh",
    )
    full = refresh_columns[1].button(
        (
            "Alle Ligen komplett neu laden"
            if scope == all_scope_label
            else "Auswahl komplett neu laden"
        ),
        use_container_width=True,
        key="full_data_refresh",
    )
    if (smart or full) and not selected:
        st.warning("Mindestens eine Liga auswählen.")
    elif smart:
        try:
            refreshed = _smart_refresh(analyzer, selected)
            if refreshed:
                st.success(f"{refreshed} Ligen aktualisiert.")
            else:
                st.info("Alle gewählten Ligen sind höchstens zwei Tage alt.")
        except Exception as exc:
            st.error(f"Smart-Update fehlgeschlagen: {exc}")
    elif full:
        try:
            refreshed = _run_data_refresh(analyzer, selected, force=True)
            st.success(f"{refreshed} Ligen vollständig geladen.")
        except Exception as exc:
            st.error(f"Vollständiges Update fehlgeschlagen: {exc}")

    st.divider()
    st.subheader("Training")
    training_scope = _segmented(
        "Trainingsumfang",
        ["Gewählte Ligen", "Alle Ligen"],
        "training_scope",
        "Gewählte Ligen",
    )
    training_leagues = selected if training_scope == "Gewählte Ligen" else available
    if st.button(
        "Modell neu trainieren",
        type="primary",
        use_container_width=True,
        key="retrain_model",
    ):
        if not training_leagues:
            st.warning("Mindestens eine Liga auswählen.")
            return
        try:
            _run_data_refresh(
                analyzer,
                training_leagues,
                force=training_scope == "Alle Ligen",
            )
            with st.spinner("Chronologische Modellvalidierung läuft..."):
                succeeded = analyzer.train_model()
            matches = _training_match_count()
            if succeeded:
                st.success(f"Modell-Gate bestanden; {matches} gespeicherte Matches.")
            else:
                st.warning(
                    "Kandidat hat das Brier-Gate nicht bestanden; das zuvor validierte Modell bleibt aktiv."
                )
        except Exception as exc:
            st.error(f"Training fehlgeschlagen: {exc}")


def render_model(analyzer) -> None:
    if analyzer is None:
        st.error("Analyzer nicht bereit. API-Schlüssel in Secrets, Environment oder config.ini prüfen.")
        return
    mode = _segmented(
        "Modellbereich",
        ["Validierung", "Daten"],
        "model_workspace",
        "Validierung",
    )
    if mode == "Validierung":
        _render_model_validation(analyzer)
    else:
        _render_data_management(analyzer)


def _multi_sport_scope_key(
    sport: str,
    detail_filter: Optional[str],
    search_date: Optional[date] = None,
    search_end_date: Optional[date] = None,
) -> str:
    start_date = search_date or zurich_today()
    end_date = search_end_date or start_date
    return (
        f"{sport}:{detail_filter or 'all'}:"
        f"{start_date.isoformat()}:{end_date.isoformat()}"
    )


def _validate_multi_sport_window(
    search_date: Optional[date],
    search_end_date: Optional[date],
) -> tuple[date, date]:
    start_date = search_date or zurich_today()
    end_date = search_end_date or start_date
    if (
        isinstance(start_date, datetime)
        or not isinstance(start_date, date)
        or isinstance(end_date, datetime)
        or not isinstance(end_date, date)
    ):
        raise ValueError("Suchzeitraum muss aus Datumswerten bestehen")
    if not 0 <= (end_date - start_date).days <= 14:
        raise ValueError("Suchzeitraum darf höchstens 14 Tage voraus reichen")
    return start_date, end_date


def _multi_sport_event_label(sport: str, item: dict) -> str:
    if item.get("status") == "upcoming":
        raw_start = item.get("start_time") or item.get("begin_at")
        try:
            start = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
            # Zurich like every other surface; the VPS runs in UTC (Audit 25.10.2026 U3).
            kickoff = (
                start.astimezone(ZURICH_TIMEZONE).strftime("%d.%m., %H:%M")
                if start.tzinfo is not None else "Termin offen"
            )
        except (TypeError, ValueError):
            kickoff = "Termin offen"
        if sport == "Eishockey":
            matchup = (
                f"{item.get('away_team', 'AWAY')} @ "
                f"{item.get('home_team', 'HOME')}"
            )
        elif sport == "Tennis":
            matchup = (
                f"{item.get('player1', 'Spieler 1')} vs "
                f"{item.get('player2', 'Spieler 2')}"
            )
        else:
            home = item.get("home_team") or item.get("team1") or "Team 1"
            away = item.get("away_team") or item.get("team2") or "Team 2"
            matchup = f"{home} vs {away}"
        return f"{matchup} | {kickoff}"
    if sport == "Basketball":
        return (
            f"{item.get('home_team', 'HOME')} vs {item.get('away_team', 'AWAY')} | "
            f"Q{item.get('period', 'n/a')} | {item.get('home_score', 'n/a')}:"
            f"{item.get('away_score', 'n/a')}"
        )
    if sport == "Eishockey":
        return (
            f"{item.get('away_team', 'AWAY')} @ {item.get('home_team', 'HOME')} | "
            f"P{item.get('period', 'n/a')} | {item.get('away_score', 'n/a')}:"
            f"{item.get('home_score', 'n/a')}"
        )
    if sport == "Tennis":
        return (
            f"{item.get('player1', 'Spieler 1')} vs {item.get('player2', 'Spieler 2')} | "
            f"{item.get('player1_score', 'n/a')}:{item.get('player2_score', 'n/a')}"
        )
    if sport == "Cricket":
        score = (
            f"{item.get('current_runs')}/{item.get('current_wickets')}"
            if item.get("current_runs") is not None
            and item.get("current_wickets") is not None
            else "n/a"
        )
        return (
            f"{item.get('team1', 'Team 1')} vs {item.get('team2', 'Team 2')} | "
            f"{score} nach {item.get('current_over', 'n/a')} Over"
        )
    return (
        f"{item.get('team1', 'Team 1')} vs {item.get('team2', 'Team 2')} | "
        f"{item.get('team1_score', 'n/a')}:{item.get('team2_score', 'n/a')}"
    )


def _fetch_multi_sport_snapshot(
    sport: str,
    detail_filter: Optional[str] = None,
    search_date: Optional[date] = None,
    search_end_date: Optional[date] = None,
) -> dict:
    """Fetch upcoming events for one sport and an explicit date window."""
    if sport not in MULTI_SPORT_OPTIONS:
        raise ValueError(f"Unbekannte Sportart: {sport}")
    start_date, end_date = _validate_multi_sport_window(
        search_date,
        search_end_date,
    )
    valid_filters = MULTI_SPORT_FILTER_OPTIONS.get(sport)
    if valid_filters:
        detail_filter = detail_filter or valid_filters[0]
        if detail_filter not in valid_filters:
            raise ValueError(f"Ungültiger Filter für {sport}: {detail_filter}")
    elif detail_filter is not None:
        raise ValueError(f"{sport} unterstützt keinen Detailfilter")

    snapshot = {
        "version": 3,
        "scanned_at": datetime.now().astimezone().isoformat(),
        "sport": sport,
        "detail_filter": detail_filter,
        "search_date": start_date.isoformat(),
        "search_end_date": end_date.isoformat(),
        "items": [],
        "credentials_available": True,
        "errors": {},
    }

    if sport == "Basketball":
        try:
            from scanners.basketball_scanner import BasketballScanner

            scanner = BasketballScanner()
            provider_filter = {
                "Alle Ligen": "All",
                "NBA": "NBA",
                "EuroLeague": "Euroleague",
            }[detail_filter]
            for game in scanner.get_upcoming_games(
                provider_filter,
                start_date,
                end_date,
            ):
                snapshot["items"].append(dict(game))
            for provider, message in scanner.errors.items():
                snapshot["errors"][provider] = message
        except Exception:
            snapshot["errors"]["Basketball"] = "Provider nicht verfügbar"
        return snapshot

    if sport == "Eishockey":
        try:
            from scanners.hockey_scanner import HockeyScanner

            scanner = HockeyScanner()
            snapshot["items"] = scanner.get_upcoming_games(
                start_date,
                end_date,
            )
            for provider, message in scanner.errors.items():
                snapshot["errors"][provider] = message
        except Exception:
            snapshot["errors"]["Eishockey"] = "Provider nicht verfügbar"
        return snapshot

    if sport == "Tennis":
        try:
            from scripts.tennis_daily import fetch_fixtures

            total_days = (end_date - start_date).days + 1
            for offset in range(total_days):
                target_date = start_date + timedelta(days=offset)
                for fixture in fetch_fixtures(target_date.isoformat()):
                    snapshot["items"].append(
                        {
                            "match_id": fixture.get("provider_event_id"),
                            "player1": fixture.get("player_a"),
                            "player2": fixture.get("player_b"),
                            "tournament": fixture.get("tournament"),
                            "status": "upcoming",
                            "start_time": fixture.get("scheduled_start_utc"),
                            "source": fixture.get("fixture_source"),
                        }
                    )
        except Exception:
            snapshot["errors"]["Tennis"] = "Provider nicht verfügbar"
        return snapshot

    if sport == "Cricket":
        try:
            from scanners.cricket_scanner import CricketScanner

            scanner = CricketScanner()
            snapshot["items"] = scanner.get_upcoming_matches(
                start_date,
                end_date,
            )
            if scanner.last_error:
                snapshot["errors"]["Cricket"] = scanner.last_error
        except Exception:
            snapshot["errors"]["Cricket"] = "Provider nicht verfügbar"
        return snapshot

    try:
        from scanners.esports_scanner import EsportsScanner

        scanner = EsportsScanner()
        snapshot["credentials_available"] = bool(scanner.api_key)
        if scanner.api_key:
            provider_filter = "all" if detail_filter == "Alle Spiele" else detail_filter.lower()
            for match in scanner.get_upcoming_matches(
                provider_filter,
                start_date,
                end_date,
            ):
                snapshot["items"].append(dict(match))
            for provider, message in scanner.errors.items():
                snapshot["errors"][provider] = message
    except Exception:
        snapshot["errors"]["PandaScore"] = "Provider nicht verfügbar"
    return snapshot


def _run_multi_sport_worker(
    sport: str,
    detail_filter: Optional[str] = None,
    search_date: Optional[date] = None,
    search_end_date: Optional[date] = None,
    progress_cb=None,
) -> dict:
    """Hintergrund-Worker für den Multi-Sport-Scan (thread-sicher, kein st.*)."""
    if progress_cb:
        progress_cb(0.05, "wird vorbereitet")
        progress_cb(0.25, "Provider wird abgefragt")
    start_date, end_date = _validate_multi_sport_window(
        search_date,
        search_end_date,
    )
    snapshot = _fetch_multi_sport_snapshot(
        sport,
        detail_filter,
        start_date,
        end_date,
    )
    if progress_cb:
        progress_cb(
            0.90,
            f"{len(snapshot.get('items') or [])} Ereignisse werden ausgewertet",
        )
        progress_cb(1.0, "Fertig")
    return {
        "scope_key": _multi_sport_scope_key(
            sport,
            detail_filter,
            start_date,
            end_date,
        ),
        "snapshot": snapshot,
    }


def _render_esports_shadow_status() -> None:
    """Compact proof line: shadow-log calibration for e-sport candidates."""
    try:
        from esports_shadow import DEFAULT_DB_PATH, EsportsShadowLog

        if not DEFAULT_DB_PATH.exists():
            return
        log = EsportsShadowLog()
        summary = log.summary()
        release = log.release_status()
    except Exception:
        return
    predictions = summary.get("predictions") or 0
    settled = summary.get("settled") or 0
    if not predictions:
        return
    if settled:
        st.caption(
            f"E-Sport Shadow-Protokoll (nur Pre-Match): {predictions} Tipps protokolliert | "
            f"{settled}/{release['required']} abgerechnet | Treffer {summary['hit_rate']} % bei Ø "
            f"risikoadjustiert {summary['avg_risk_adjusted_probability']} % | "
            f"{summary['open']} offen | "
            f"{'Modell geprüft' if release['ready'] else 'Modellprüfung läuft'}"
        )
    else:
        st.caption(
            f"E-Sport Shadow-Protokoll: {predictions} Tipps protokolliert, "
            "Abrechnung nach Spielende."
        )


def _multi_sport_release_blockers(
    sport: str,
    item: dict,
    esports_release: Optional[dict] = None,
) -> tuple[str, ...]:
    if sport == "Basketball":
        return (
            "Das Live-Totalmodell besitzt noch keinen unabhängigen "
            "Out-of-sample- und Closing-Line-Nachweis.",
        )
    if sport == "Eishockey":
        return (
            "Das NHL-Totalmodell besitzt noch keinen unabhängigen "
            "Out-of-sample- und Goalie-spezifischen Nachweis.",
        )
    if sport != "E-Sport":
        return ()
    if item.get("status") != "upcoming":
        return (
            "Das E-Sport-Shadow-Gate validiert nur Pre-Match bei Serienstand 0:0, "
            "nicht score-konditionierte Live-Wetten.",
        )
    if esports_release is None:
        try:
            from esports_shadow import EsportsShadowLog

            esports_release = EsportsShadowLog().release_status()
        except Exception:
            esports_release = {"ready": False, "settled": 0, "required": 300}
    if (
        esports_release.get("ready") is True
        and esports_release.get("price_evidence_ready") is True
    ):
        return ()
    if (
        esports_release.get("calibration_ready") is True
        and esports_release.get("price_evidence_ready") is not True
    ):
        return (
            "E-Sport ist kalibrierungsreif, aber timestamped Opening-/Closing-"
            "Quoten, CLV und ein positives Rendite-Konfidenzintervall fehlen.",
        )
    return (
        "E-Sport ist noch in der ehrlichen Shadow-Anlaufphase: "
        f"{int(esports_release.get('settled') or 0)}/"
        f"{int(esports_release.get('required') or 300)} Prematch-Fälle abgerechnet.",
    )


def render_multi_sport(
    preselected_sport: Optional[str] = None,
    search_date: Optional[date] = None,
    search_end_date: Optional[date] = None,
    search_filters: Optional[SearchFilters] = None,
) -> None:
    if preselected_sport is not None and preselected_sport not in MULTI_SPORT_OPTIONS:
        raise ValueError(f"Unbekannte Sportart: {preselected_sport}")
    start_date, end_date = _validate_multi_sport_window(
        search_date,
        search_end_date,
    )
    sport = preselected_sport or st.selectbox(
        "Sportart",
        list(MULTI_SPORT_OPTIONS),
        key="multi_sport_selected_sport",
    )
    st.caption(f"Abdeckung: {_sport_capability_text(sport)}")
    job_key = _job_key(_multi_sport_job_name(sport))
    sport_key = _multi_sport_job_name(sport).removeprefix("multi_sport_")
    detail_filter = None
    filter_options = MULTI_SPORT_FILTER_OPTIONS.get(sport)
    if filter_options:
        detail_filter = st.selectbox(
            "Liga" if sport == "Basketball" else "Spiel",
            list(filter_options),
            key=f"multi_sport_filter_{sport_key}",
        )
    snapshots = st.session_state.get("multi_sport_snapshots")
    if not isinstance(snapshots, dict):
        snapshots = {}
        st.session_state["multi_sport_snapshots"] = snapshots
    scope_key = _multi_sport_scope_key(
        sport,
        detail_filter,
        start_date,
        end_date,
    )
    if st.button(
        f"{sport}-Suche starten",
        type="primary",
        use_container_width=True,
        key=f"run_multi_sport_{sport_key}",
    ):
        if scan_jobs.get_job(job_key)["state"] == "running":
            st.info(f"Die {sport}-Suche läuft bereits im Hintergrund.")
        else:
            scan_jobs.start_job(
                job_key,
                _run_multi_sport_worker,
                args=(sport, detail_filter, start_date, end_date),
            )

    job = scan_jobs.get_job(job_key)
    if job["state"] == "running":
        scan_progress_fragment(
            job_key,
            f"{sport}-Suche",
        )
    elif job["state"] == "done":
        result = job.get("result") or {}
        result_scope = result.get("scope_key")
        result_snapshot = result.get("snapshot")
        if result_scope and isinstance(result_snapshot, dict):
            snapshots[result_scope] = result_snapshot
        scan_jobs.clear_job(job_key)
    elif job["state"] == "error":
        st.error(f"Die {sport}-Suche konnte nicht abgeschlossen werden.")
        scan_jobs.clear_job(job_key)

    snapshot = snapshots.get(scope_key)
    if not snapshot:
        st.info(f"Noch keine {sport}-Suche.")
        return

    snapshot_items = snapshot.get("items")
    snapshot_items = snapshot_items if isinstance(snapshot_items, list) else []
    item_count = len(snapshot_items)
    events_label = f"{item_count} anstehende Ereignisse"
    caption_parts = [
        f"Datenstand: {_format_snapshot_time(snapshot.get('scanned_at'))}",
        f"Zeitraum: {start_date:%d.%m.%Y} bis {end_date:%d.%m.%Y}",
        events_label,
    ]
    if detail_filter:
        caption_parts.append(f"Filter: {detail_filter}")
    st.caption(" | ".join(caption_parts))

    snapshot_age = _snapshot_age_seconds(snapshot.get("scanned_at"))
    missing_esports_key = sport == "E-Sport" and not snapshot.get(
        "credentials_available"
    )
    if missing_esports_key:
        st.info("Die E-Sport-Suche ist vorübergehend nicht verfügbar.")

    if snapshot.get("errors"):
        st.caption(f"Ein Teil der {sport}-Daten ist derzeit nicht verfügbar.")

    if not snapshot_items:
        if not missing_esports_key:
            st.info(f"Keine anstehenden {sport}-Ereignisse im Zeitraum.")
        return

    # Snapshot positions remain stable when presentation order changes. Bind
    # game selection and manually confirmed lines to that original event,
    # never to its new visual position after a sort toggle.
    original_positions = {id(item): index for index, item in enumerate(snapshot_items)}
    filtered_results = None
    if search_filters is not None or sport == "E-Sport":
        if sport == "E-Sport":
            filtered_results = esports_search_results(snapshot_items, search_filters or SearchFilters())
            snapshot_items = [result.item for result in filtered_results]
        elif not search_filters.matches(probability=None):
            # These upcoming paths provide a timetable, not a fabricated model
            # probability or price. They cannot satisfy active numerical filters.
            snapshot_items = []
        if not snapshot_items:
            st.info("Keine Auswahl passt zu diesen Filtern.")
            return
    sort_mode = display_order_control(st, key=f'manual_{sport_key}_order',
        probability_available=filtered_results is not None)
    if filtered_results is not None:
        filtered_results = ordered_event_rows(filtered_results, mode=sort_mode,
            event_key=lambda result: result.candidate.event_key,
            starts_at=lambda result: result.item.get('start_time') or result.item.get('begin_at'),
            probability=lambda result: recommendation_probability(result.candidate))
        snapshot_items = [result.item for result in filtered_results]
    else:
        snapshot_items = ordered_event_rows(snapshot_items, mode=sort_mode,
            event_key=lambda item: (item.get('source'), item.get('id') or item.get('game_id') or item.get('match_id'))
                if item.get('id') or item.get('game_id') or item.get('match_id') else None,
            starts_at=lambda item: item.get('start_time') or item.get('begin_at'),
            probability=lambda item: None)
    by_position = {original_positions[id(item)]: index for index, item in enumerate(snapshot_items)}
    selected_position = st.selectbox(
        "Spiel",
        list(by_position),
        format_func=lambda position: _multi_sport_event_label(sport, snapshot_items[by_position[position]]),
        key=f"multi_sport_event_{scope_key}",
    )
    selected_index = by_position[selected_position]
    selected_item = snapshot_items[selected_index]
    is_upcoming = (
        isinstance(selected_item, dict) and selected_item.get("status") == "upcoming"
    )
    max_snapshot_age = 3600 if is_upcoming else 180
    if snapshot_age is None or snapshot_age < -30 or snapshot_age > max_snapshot_age:
        if is_upcoming:
            st.error(
                "Die Spieldaten sind ungültig oder älter als eine Stunde. "
                "Bitte die Suche aktualisieren."
            )
        else:
            st.error("NICHT WETTEN: Live-Snapshot ist ungültig oder älter als drei Minuten.")
        return
    if is_upcoming:
        upcoming_copy = {
            "Basketball": (
                "Nur Spielplan: Das Basketballmodell bewertet erst einen "
                "verifizierten Live-Spielstand mit Spieluhr."
            ),
            "Eishockey": (
                "Nur Spielplan: Das Eishockeymodell bewertet erst einen "
                "verifizierten Live-Spielstand."
            ),
            "Tennis": (
                "Tennisprognosen werden ausschließlich im separaten "
                "Tennis-Wettfinder berechnet."
            ),
            "Cricket": (
                "Nur Spielplan: Für Cricket fehlt noch ein belastbares "
                "Vorhersagemodell."
            ),
            "E-Sport": (
                "Modellprognose vor Serienbeginn; Datenlage am Spiel beachten."
            ),
        }
        st.caption(upcoming_copy[sport])
        if sport == "Cricket":
            from match_stakes import cricket_stakes
            for line in cricket_stakes(selected_item, snapshot_items,
                                       now=datetime.now(timezone.utc), scanned_at=snapshot.get("scanned_at")):
                st.caption(plain_markdown(line), unsafe_allow_html=False)
    snapshot_token = str(snapshot.get("scanned_at") or "snapshot").replace(":", "_")
    line_value = None
    if sport in {"Basketball", "Eishockey"} and not is_upcoming:
        line_label = (
            "Buchmacher-Gesamtpunkte-Linie (x,5)"
            if sport == "Basketball"
            else "Buchmacher-Gesamttore-Linie (x,5)"
        )
        raw_line = st.text_input(
            line_label,
            placeholder="z. B. 221,5" if sport == "Basketball" else "z. B. 5,5",
            key=f"multi_sport_line_{scope_key}_{selected_position}_{snapshot_token}",
        ).strip()
        if not raw_line:
            st.info("Für diesen Markt zuerst die exakte angebotene Linie eintragen.")
            return
        try:
            line_value = float(raw_line.replace(",", "."))
        except ValueError:
            line_value = raw_line
        # A mistyped line changes the model probability itself, so the line
        # needs the same explicit bookmaker cross-check as the price.
        line_confirmed = st.checkbox(
            f"Linie {raw_line} wurde unmittelbar beim Buchmacher abgeglichen",
            value=False,
            key=f"multi_sport_line_confirmed_{scope_key}_{selected_position}_{snapshot_token}",
        )
        if not line_confirmed:
            st.info("Bitte die angebotene Linie abgleichen und bestätigen.")
            return

    candidate = (filtered_results[selected_index].candidate if filtered_results is not None
                 else build_candidate(sport, selected_item, market_line=line_value))
    release_blockers = _multi_sport_release_blockers(sport, selected_item)
    if release_blockers:
        candidate = replace(
            candidate,
            blockers=tuple(dict.fromkeys(candidate.blockers + release_blockers)),
        )
    elif sport == "E-Sport":
        candidate = replace(candidate, evidence_stage=EVIDENCE_RELEASED)

    if candidate.expected_total is not None:
        st.caption(f"Erwartete Gesamtzahl: {candidate.expected_total:.2f}")
    from market_consensus import floor_only_pricing
    if (filtered_results is not None and filtered_results[selected_index].quote is not None
            and not floor_only_pricing()):
        # Owner 23.10.2026: no bookmaker quotes in the app under the floor policy.
        st.metric("Quote", f"{filtered_results[selected_index].quote.best_odds:.2f}")
    render_model_selection(candidate,
        reference_quote=filtered_results[selected_index].quote if filtered_results is not None else None,
        reference_binding_candidate=filtered_results[selected_index].binding if filtered_results is not None else None,
        analysis_only=not is_upcoming)


def _automated_signal_candidate(signal: ModelSignal) -> RecommendationCandidate:
    return wettfinder_recommendation_candidate(signal)


def _automatic_target_label(value: Optional[str]) -> str:
    try:
        target = date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return "Spieltag unbekannt"
    today = zurich_today()
    if target == today:
        return "Heute"
    if target == today + timedelta(days=1):
        return "Morgen"
    return target.strftime("%d.%m.%Y")


_AUTOMATIC_PRICE_STATUS_LABELS = {
    "TOO_LOW": "unter der Value-Grenze",
    "UNAVAILABLE": "ohne exakt passende Marktquote",
    "BORDERLINE": "nur bei einzelnen Anbietern ausreichend",
    "THIN": "mit zu wenigen Vergleichsanbietern",
    "STALE": "mit veraltetem Marktstand",
    "INVALID_MINIMUM": "mit ungültiger Value-Grenze",
    "PLAYABLE": "im Value-Bereich",
}


def _automatic_price_summary(status: AutomatedWettfinderStatus) -> Optional[str]:
    """Format internal price diagnostics; never render this in consumer UI."""
    counts = dict(status.price_status_counts)
    parts = [
        f"{counts[code]} {_AUTOMATIC_PRICE_STATUS_LABELS[code]}"
        for code in _AUTOMATIC_PRICE_STATUS_LABELS
        if counts.get(code)
    ]
    if parts:
        checked = status.price_checked_count or sum(counts.values())
        return f"Preisprüfung: {checked} Modellmärkte geprüft · " + " · ".join(parts)
    if status.approved_candidates > 0:
        return (
            "Preisprüfung: Modellkandidaten sind vorhanden, aber aktuell liegt "
            "keine verwendbare exakte Marktquote vor."
        )
    return None


def _automatic_consumer_summary(
    status: AutomatedWettfinderStatus,
) -> tuple[str, str, bool]:
    """Describe the automatic result without claiming more than it verified."""

    found = status.fixtures_found
    modeled = status.fixtures_modeled
    approved = status.approved_candidates
    base_fixtures = status.base_fixture_count
    verified = status.context_verified_fixtures
    pending = status.context_unchecked_fixtures + status.deferred_context_fixtures
    unmodeled = max(found - modeled, 0)
    run_complete = (
        status.football_status == "completed"
        and int(
            getattr(status, "football_operational_error_count", 0) or 0
        )
        == 0
    )
    evidence_parts = [
        f"{found} {'Spiel' if found == 1 else 'Spiele'} gefunden",
        f"{modeled} modelliert",
    ]
    if base_fixtures > 0:
        evidence_parts.extend(
            (
                f"{base_fixtures} {'Spiel' if base_fixtures == 1 else 'Spiele'} "
                "in der engeren Auswahl",
                f"{verified} mit verfügbaren Kontextdaten geprüft",
            )
        )
    if run_complete:
        evidence_parts.append(
            f"{approved} "
            f"{'vollständig bestätigte Auswahl' if approved == 1 else 'vollständig bestätigte Auswahlen'}"
        )
    else:
        evidence_parts.append("Ergebnis nicht vollständig belegt")
    if run_complete and approved > 0:
        evidence_parts.append(
            f"{status.price_checked_count} "
            f"{'Preisprüfung' if status.price_checked_count == 1 else 'Preisprüfungen'}"
        )
    evidence = " · ".join(evidence_parts)

    if not run_complete:
        return (
            evidence,
            "Der automatische Lauf wurde nicht vollständig abgeschlossen. "
            "BetBoy gibt deshalb kein Qualitätsurteil ab.",
            True,
        )
    if found <= 0:
        return (
            evidence,
            "Für den gewählten Spieltag wurden keine anstehenden Fußballspiele "
            "gefunden.",
            False,
        )
    if modeled <= 0:
        return (
            evidence,
            "Die gefundenen Spiele konnten nicht belastbar modelliert werden. "
            "BetBoy gibt deshalb kein Qualitätsurteil ab.",
            True,
        )
    if approved > 0:
        if status.price_checked_count > 0:
            price_message = (
                f"Bei {status.price_checked_count} Preisprüfungen war keine "
                "aktuelle Vergleichsquote spielbar."
            )
        else:
            price_message = (
                "Für die bestätigten Auswahlen lag keine prüfbare aktuelle "
                "Vergleichsquote vor."
            )
        coverage_notes = []
        if unmodeled > 0:
            coverage_notes.append(
                f"{unmodeled} weitere gefundene "
                f"{'Spiel konnte' if unmodeled == 1 else 'Spiele konnten'} "
                "nicht modelliert werden."
            )
        if status.context_data_incomplete_fixtures > 0:
            coverage_notes.append(
                "Weitere Spiele konnten wegen unvollständiger Daten nicht "
                "abschließend geprüft werden."
            )
        if pending > 0:
            pending_label = (
                "1 weiteres Spiel"
                if pending == 1
                else f"{pending} weitere Spiele"
            )
            coverage_notes.append(
                f"Für {pending_label} "
                f"{'steht' if pending == 1 else 'stehen'} die vollständige "
                "Prüfung noch aus."
            )
        elif status.base_candidates > 0 and (
            not status.context_accounting_available
            or not status.context_scope_complete
        ):
            coverage_notes.append(
                "Der vollständige Prüfumfang dieses Laufs ist nicht belegt."
            )
        return (
            evidence,
            " ".join(
                [price_message, "Die Prognose bleibt davon unberührt."]
                + coverage_notes
            ),
            bool(coverage_notes),
        )
    if status.context_data_incomplete_fixtures > 0:
        return (
            evidence,
            "Ein Teil der benötigten Daten war nicht vollständig verfügbar. "
            "Die Datenprüfung ist deshalb nicht vollständig; das ist keine "
            "Aussage über den möglichen Spielausgang.",
            True,
        )
    if pending > 0:
        pending_label = (
            "1 weiteres Spiel"
            if pending == 1
            else f"{pending} weitere Spiele"
        )
        return (
            evidence,
            f"Unter den {verified} mit verfügbaren Kontextdaten geprüften "
            "Spielen wurde keine "
            f"Auswahl bestätigt. Für {pending_label} "
            f"{'steht' if pending == 1 else 'stehen'} weitere Prüfungen "
            "noch aus. Die Quote war nicht der Ablehnungsgrund.",
            True,
        )
    if status.base_candidates > 0 and (
        not getattr(status, "context_accounting_available", False)
        or not status.context_scope_complete
    ):
        return (
            evidence,
            "Der Umfang der vollständigen Kontextprüfung ist für diesen Lauf "
            "nicht vollständig belegt. Deshalb gibt BetBoy kein abschließendes "
            "Qualitätsurteil ab.",
            True,
        )
    if status.base_candidates <= 0:
        unmodeled_note = (
            f" {unmodeled} weitere gefundene "
            f"{'Spiel konnte' if unmodeled == 1 else 'Spiele konnten'} nicht "
            "modelliert werden."
            if unmodeled > 0
            else ""
        )
        return (
            evidence,
            "Kein Spiel kam in die engere Auswahl. "
            "Eine Quote wurde deshalb noch nicht geprüft."
            + unmodeled_note,
            unmodeled > 0,
        )
    return (
        evidence,
        f"Unter den {verified} mit verfügbaren Kontextdaten geprüften Spielen "
        "wurde keine Auswahl "
        "bestätigt. Die Quote war nicht der Ablehnungsgrund.",
        False,
    )


def _is_football_sport(value: object) -> bool:
    """Accept the canonical and legacy spelling used by persisted signals."""

    normalized = str(value or "").strip().casefold().replace("ß", "ss")
    return normalized == "fussball"


def _partition_automated_signals(signals: list) -> tuple[list, list]:
    football = [signal for signal in signals if _is_football_sport(signal.sport)]
    other = [signal for signal in signals if not _is_football_sport(signal.sport)]
    return football, other


def _automatic_partial_scope_notice(
    status: AutomatedWettfinderStatus,
    *,
    has_candidates: bool = True,
) -> Optional[str]:
    pending = (
        status.context_data_incomplete_fixtures
        + status.context_unchecked_fixtures
        + status.deferred_context_fixtures
    )
    unmodeled = max(status.fixtures_found - status.fixtures_modeled, 0)
    if (
        unmodeled <= 0
        and pending <= 0
        and status.context_accounting_available
        and status.context_scope_complete
    ):
        return None
    if has_candidates:
        return (
            "Ein Teil des Spieltags konnte wegen unvollständiger Daten nicht "
            "zuverlässig bewertet werden. Die angezeigten Auswahlen wurden "
            "vollständig geprüft."
        )
    return (
        "Ein Teil des Spieltags konnte wegen unvollständiger Daten nicht "
        "zuverlässig bewertet werden."
    )


def _automatic_release_overlay(evaluation) -> Optional[WettfinderReleaseOverlay]:
    """Build an overlay only from one validated executable BET snapshot."""

    decision = evaluation.decision
    status = evaluation.status
    quote = evaluation.quote
    if (
        decision is None
        or decision.status != "BET"
        or quote is None
        or status.code != "PLAYABLE"
        or status.usable_odds is None
        or not status.bookmaker_id
        or not status.observed_at
    ):
        return None
    return WettfinderReleaseOverlay(
        signal_key=evaluation.candidate.event_key,
        quote_candidate_id=quote.candidate_id,
        quote_market_key=quote.market_key,
        status=decision.status,
        quoted_odds=status.usable_odds,
        quote_source=quote.source,
        bookmaker_id=status.bookmaker_id,
        observed_at=status.observed_at,
    )


def _render_wettfinder_card_actions(signal, card, candidate, binding, evaluation) -> None:
    with st.container(key=f"wettfinder_v2_actions_{card.manual_quote_key}"):
        # The short analysis is already visible once inside the card markup.
        with st.container(
            key=f"wettfinder_v2_price_action_{card.manual_quote_key}"
        ):
            render_price_decision(
                candidate,
                key=f"wettfinder_v2_{card.manual_quote_key}",
                bankroll_key="automated_finder_bankroll",
                save_source="Automatischer Wettfinder",
                reference_quote=signal.reference_quote,
                reference_binding_candidate=binding,
                allow_manual_check=True,
                presentation="compact",
                manual_surface="popover",
                precomputed_reference_evaluation=evaluation,
            )


def _wettfinder_game_key(group) -> str:
    # Never key state by position, displayed names, odds or market count.
    identity = hashlib.sha256(group.fixture_identity.encode('utf-8')).hexdigest()
    return 'wettfinder_v2_game_' + identity


def _render_wettfinder_game(group, row_by_key, featured_keys, *, compound_records=None) -> None:
    """Render a proved model revision separately from unvalidated transfers."""
    suffix = _wettfinder_game_key(group).removeprefix('wettfinder_v2_game_')

    def render_market(card, *, comparison=False, event_lead=False):
        signal, card = row_by_key[card.key]
        with st.container(key=f'wettfinder_v2_game_market_{card.manual_quote_key}'):
            st.markdown(render_wettfinder_row_html(
                card, competition=getattr(signal, 'competition', None) or card.competition,
                featured=not comparison and card.key in featured_keys, show_context=comparison,
                event_lead=event_lead,
            ), unsafe_allow_html=True)
            if signal is not None and not card.display_only and not comparison:
                render_tip_bookmark(
                    _automated_signal_candidate(signal),
                    key=f"wettfinder_v2_{card.manual_quote_key}",
                    source="Wettfinder",
                )

    def render_comparison(cards):
        with st.expander(f'Modellvergleich ({len(cards)})', expanded=False,
                         key=f'wettfinder_game_comparison_{suffix}'):
            for card in cards:
                render_market(card, comparison=True)

    if group.comparison_only:
        from html import escape

        first = group.cards[0]
        meta = ' · '.join(filter(None, (first.sport, first.competition, first.scheduled_start_label)))
        with st.container(key=f'wettfinder_game_row_{suffix}'):
            st.markdown('<article class="rb-row wf-rb-row-comparison">'
                        f'<span class="rb-row-meta">{escape(meta)}</span>'
                        f'<strong>{escape(first.event_label)}</strong>'
                        '<p>Kein Haupttipp · Ligavergleich nicht ausreichend belegt.</p></article>',
                        unsafe_allow_html=True)
            render_comparison(group.cards)
        return

    comparisons = tuple(card for card in group.cards if card.unvalidated_league_transfer)
    first, *alternatives = (card for card in group.cards if not card.unvalidated_league_transfer)
    display_lead = group.visible_lead if group.lead is not None else first
    with st.container(key=f'wettfinder_game_row_{suffix}'):
        render_market(first, event_lead=group.visible_lead is not None and first.key == group.visible_lead.key)
        # Keep the original lead and filtered order; show each profile market exactly once.
        if first.fixture_source == "NHL":
            for card in alternatives:
                if card.nhl_underdog:
                    render_market(card)
            alternatives = [card for card in alternatives if not card.nhl_underdog]
        if alternatives:
            drawer = 'Modellalternativen' if first.sport == 'Volleyball' else 'Weitere Tipps'
            if first.fixture_source == "NHL" and any(
                    c.display_only and str(c.market_key).startswith("NHL_") for c in alternatives):
                drawer = "Weitere NHL-Märkte"
            if first.sport == 'Handball':
                drawer = 'Handicaps & Teamtore' if first.market_key == 'HANDBALL_1X2' else 'Modellalternativen'
            with st.expander(f'{drawer} ({len(alternatives)})', expanded=False,
                             key=f'wettfinder_game_alternatives_{suffix}'):
                for card in alternatives:
                    render_market(card)
        if comparisons:
            render_comparison(comparisons)
        compound_html = ''
        if compound_records and display_lead is not None and display_lead.sport == 'Fußball':
            from football_compound_publication import compound_fixture_identity, render_football_compound_html
            packet = compound_records.get(compound_fixture_identity(vars(display_lead)))
            if packet is not None and packet['model_version'] == display_lead.model_version:
                compound_html = render_football_compound_html(packet)
        from match_stakes import schedule_stakes
        schedule = schedule_stakes(first, (card for _, card in row_by_key.values()))
        _render_wettfinder_game_details(first, suffix, compound_html=compound_html, schedule=schedule)


def _render_wettfinder_game_details(card, suffix: str, *, compound_html: str = '', schedule=()) -> None:
    """One closed analysis surface for match evidence and the model-only compound table."""
    from forecast_compact import compact_analysis_alerts, compact_analysis_lines, compact_form_lines
    from sports_form import render_goal_history_html

    compact = card.compact_analysis
    history_html = (render_goal_history_html(compact.forms, instance_key=card.key)
                    if compact is not None and compact.football_goal_history else '')
    form_lines = compact_form_lines(compact) if compact is not None else ()
    alerts = compact_analysis_alerts(compact) if compact is not None else ()
    lines = compact_analysis_lines(compact) if compact is not None else ()
    context = card.context_label if card.context_label != 'ausstehend' else ''
    for line in (*card.stakes, *schedule):
        st.caption(plain_markdown(line), unsafe_allow_html=False)
    if not any((history_html, form_lines, alerts, lines, context, compound_html)):
        return
    with st.container(key=f'wettfinder_game_details_{suffix}'):
        with st.expander('Analyse anzeigen', expanded=False, key=f'wettfinder_game_analysis_{suffix}'):
            if history_html:
                st.markdown(history_html, unsafe_allow_html=True)
            for line in form_lines:
                st.caption(plain_markdown(line), unsafe_allow_html=False)
            if alerts:
                st.caption(plain_markdown(' · '.join(alerts)), unsafe_allow_html=False)
            if context:
                st.markdown(plain_markdown(f'Kontext: {context}'))
            if lines:
                st.markdown('\n\n'.join(plain_markdown(line) for line in lines))
            if compound_html:
                st.markdown(compound_html, unsafe_allow_html=True)


def _render_wettfinder_pager(page, pages, page_key, page_store, position):
    # Button callbacks run before the next render, including for the lower bar.
    def button(action, label, help_text, target, *, current=False):
        st.button(label, key=f'{page_key}_{position}_{action}', help=help_text,
                  disabled=target == page, type='primary' if current else 'secondary',
                  on_click=page_store.__setitem__, args=(page_key, target))

    first_number = max(1, min(page - 2, pages - 4))
    with st.container(key=f'wettfinder_pager_{position}', horizontal=True, gap='xxsmall',
                      horizontal_alignment='center', vertical_alignment='center'):
        button('first', '«', 'Erste Seite', 1)
        button('previous', '‹', 'Vorherige Seite', max(1, page - 1))
        for number in range(first_number, min(first_number + 4, pages) + 1):
            button(f'number_{number}', str(number),
                   f'Aktuelle Seite {number} von {pages}' if number == page else f'Seite {number} von {pages}',
                   number, current=number == page)
        button('next', '›', 'Nächste Seite', min(pages, page + 1))
        button('last', '»', 'Letzte Seite', pages)
        st.caption(f'Seite {page} von {pages}')


def _render_wettfinder_games(catalog, row_by_key, *, sport_filter: str, sort_mode=START_TIME, page_view=None,
                            compound_records=None, shown_card_keys=None):
    featured_keys = {card.key for card in catalog.featured}
    groups = ordered_wettfinder_games(catalog, sort_mode)
    # Highlight membership is independent of chronological game order.
    # Highlights stay attached to cards; opening defaults follow the
    # visible page, while clicked preferences stay attached to fixture keys.
    if groups:
        with st.container(key='wettfinder_v2_additional'):
            # The same heading element as „Risiko-Szenarien“ on the RisikoBet page.
            st.markdown('## Spiele')
            # Page complete games, never cut a game's markets across pages.
            page_size = WETTFINDER_GAMES_PER_PAGE
            pages = (len(groups) + page_size - 1) // page_size
            page_scope = sport_filter if page_view is None else f'{sport_filter}_{page_view}'
            page = 1
            if pages > 1:
                page_key = f'wettfinder_games_page_{page_scope}_{pages}'
                # Retain navigation per view even when its buttons are not rendered.
                page_store = st.session_state.setdefault('_wettfinder_pages_saved', {})
                saved_page = page_store.get(page_key, 1)
                if type(saved_page) is int and 1 <= saved_page <= pages:
                    page = saved_page
                _render_wettfinder_pager(page, pages, page_key, page_store, 'top')
            first = (page - 1) * page_size
            if pages > 1:
                st.caption(f'{first + 1}–{min(first + page_size, len(groups))} von {len(groups)} Spielen')
            # Owner 15.11.2026: every game open as a RisikoBet-style card. Owner 17.11.2026: in the RisikoBet
            # grid, two cards side by side. Row-oriented columns keep DOM and mobile order identical.
            visible = groups[first:first + page_size]
            with st.container(key='wettfinder_game_grid'):
                for row_start in range(0, len(visible), 2):
                    columns = st.columns(2)
                    for position, group in enumerate(visible[row_start:row_start + 2]):
                        with columns[position]:
                            _render_wettfinder_game(group, row_by_key, featured_keys,
                                **({'compound_records': compound_records} if compound_records else {}))
            if pages > 1:
                _render_wettfinder_pager(page, pages, page_key, page_store, 'bottom')
            if shown_card_keys is not None:
                # Only rows visible without opening a drawer are default exposures.
                # The Handball model reader publishes one card per game.
                shown_card_keys.extend(group.cards[0].key for group in visible)
            return page_event_lead_keys(visible)
    return ()


# Owner 30.11.2026: 70% stays as a separate view; it is not the overview's minimum.


def _wettfinder_min_chance_control(*, market_view=False, model_sport=None, high_view=False) -> int:
    """Keep each model-only sport independent of the overview and the 70% view."""
    key = ('wettfinder_high_min_chance' if high_view else f'wettfinder_{model_sport.lower()}_min_chance' if model_sport
           else 'wettfinder_market_min_chance' if market_view else 'wettfinder_overview_min_chance')
    default = WETTFINDER_MIN_CHANCE_DEFAULT if high_view else 0
    saved_key = '_' + key + '_saved'
    start = st.session_state.get(saved_key, default)
    with st.container(key='wettfinder_v2_min_chance'):
        value = st.slider(
            'Mindest-Modellchance (%)', default, 95, start, step=5, key=key,
            help=('Für diese Liste gilt mindestens 70 %. Die Übersicht hat einen eigenen Filter.' if high_view
                  else f'Gilt nur für {model_sport}. 0 % zeigt alle verfügbaren Modell-Auswahlen.'
                  if model_sport else '0 %: keine zusätzliche Anzeigegrenze. Modell- und Preisprüfung bleiben unverändert.'
                  if market_view else
                  'Zeigt nur Auswahlen, die laut Modell mindestens so wahrscheinlich eintreffen. '
                  'Gilt für die Spiele und die Tennisbox; Doublebet hat eine eigene Regel.'),
        )
    if isinstance(value, bool) or not isinstance(value, int) or not default <= value <= 95:
        value = default
    st.session_state[saved_key] = value
    return value


def _schedule_wettfinder_cutoff(deadline, source_run_id, *, archive_refresh=True) -> None:
    """Wake the open session at the next local display boundary; no market polling."""
    from streamlit import fragment
    # Float32 seconds on the wire, integer milliseconds in the browser. Round UP
    # to one eighth-second (exact in both), so an early tick cannot wait a whole match interval again.
    seconds = (deadline - datetime.now(timezone.utc)).total_seconds()
    delay = timedelta(milliseconds=125 * max(1, math.ceil(8 * seconds)))

    @fragment(run_every=delay)
    def check_deadline():
        if datetime.now(timezone.utc) >= deadline:
            if archive_refresh:
                st.session_state['_wettfinder_clock_refresh'] = source_run_id
            st.rerun()

    check_deadline()


def _render_automated_daily_selection() -> None:
    from handball_publication import read_handball_model_selections
    from volleyball_daily import read_volleyball
    from tip_display_order import _clock as event_start
    evaluation_now = datetime.now(timezone.utc)
    snapshot = automated_wettfinder_snapshot(now=evaluation_now)
    status = snapshot.status
    source_run_id = status.generated_at.isoformat() if status else None

    def view_control():
        return st.radio('Ansicht', ['Übersicht', 'Ab 70 %', 'Bester je Wettart', 'Promo-Filter'],
                        horizontal=True, key='wettfinder_market_view')

    # Own projection of the saved model pool, never the regular lead/rail log.
    if st.session_state.get('wettfinder_market_view') == 'Promo-Filter':
        from promo_filter_ui import render_promo_filter

        st.subheader('Promo-Filter')
        view_control()
        expires = render_promo_filter(st, snapshot.forecasts, now=evaluation_now)
        if expires is not None:
            _schedule_wettfinder_cutoff(expires, source_run_id, archive_refresh=False)
        return

    # A newer daily publication still takes its normal receipt path even when the clock woke the page.
    clock_only = st.session_state.pop('_wettfinder_clock_refresh', False) == source_run_id
    # Today's slips and next-day previews must also expire across Zurich midnight.
    local_tomorrow = (evaluation_now.astimezone(ZURICH_TIMEZONE) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    deadline = local_tomorrow.astimezone(timezone.utc)

    # Forecasts are the sole selection source; bookmaker prices cannot
    # replace their evidence stage or change their display order.
    rows = []
    for signal in (*snapshot.forecasts, *getattr(snapshot, 'tennis_previews', ())):
        start = event_start(signal.scheduled_start)
        if start is None or start <= evaluation_now:
            continue
        preview = signal.source == TENNIS_NEXT_DAY_PREVIEW_SOURCE
        if preview and not tennis_next_day_preview(signal, now=evaluation_now):
            continue
        deadline = min(deadline, start)
        card = build_wettfinder_card(signal, quote=signal.reference_quote, now=evaluation_now)
        if preview:
            # No quotation exists for this display-only source. It is not a
            # public tip, a money action, or a way around a known price floor.
            card = replace(card, display_only=True, next_day_preview=True,
                           quote_floor_excluded=False, highlight_eligible=False,
                           confirmed_tip=False, can_check_manual_quote=False)
        rows.append((signal, card))

    # Model cards stay outside recommendation inventories, including render evidence.
    model_cards = []
    if any(getattr(signal, "fixture_source", None) == "NHL" for signal, _ in rows):
        from ev_signal_sources import AUTOMATED_WETTFINDER_PATH
        from wettfinder_surface import build_nhl_line_cards
        try:
            model_cards.extend(build_nhl_line_cards(rows, AUTOMATED_WETTFINDER_PATH.parent, now=evaluation_now))
        except (OSError, ValueError, TypeError, sqlite3.Error, RuntimeError, KeyError) as exc:
            logging.getLogger(__name__).warning("NHL markets unavailable: %s", type(exc).__name__)
    handball_by_key = {}
    volleyball_by_key = {}
    model_tomorrow = False
    for selection in read_handball_model_selections(now=evaluation_now):
        if selection.starts_at <= evaluation_now:
            continue
        deadline = min(deadline, selection.starts_at)
        card = build_handball_wettfinder_card(selection)
        model_cards.append(card)
        model_cards.extend(build_handball_line_cards(card, getattr(selection, 'line_fit', None)))
        handball_by_key[card.key] = selection
        model_tomorrow |= selection.starts_at.astimezone(ZURICH_TIMEZONE).date() == local_tomorrow.date()
    for selection in read_volleyball(now=evaluation_now):
        alternatives = build_volleyball_cards(selection, now=evaluation_now)
        if alternatives:
            deadline = min(deadline, selection.game.kickoff)
            model_cards.extend(alternatives)
            if not alternatives[0].next_day_preview:
                volleyball_by_key[alternatives[0].key] = alternatives[0]
            model_tomorrow |= alternatives[0].next_day_preview

    target_label = _automatic_target_label(status.target_search_date) if status else 'Heute'
    # The tennis box keeps the match-day label even when the list includes previews.
    rail_label = target_label
    if model_tomorrow or any(listed_next_day_signal(signal, now=evaluation_now) for signal, _ in rows):
        target_label += ' und morgen'
    # Both columns exist even before the daily publication. No fictional
    # selection is added merely to fill the magazine layout.
    from daily3_selection import daily3_choices, doublebet_preview_choices
    daily3_allowed = _daily3_rail_allowed()
    choices = daily3_choices(snapshot.forecasts, now=evaluation_now) if daily3_allowed else ()
    # Owner 11.11.2026: tomorrow's Doublebet only as a read-only preview, never recorded.
    preview_choices = doublebet_preview_choices(snapshot.forecasts, now=evaluation_now) if daily3_allowed else ()
    regular_cards = [card for _signal, card in rows]
    cards = regular_cards + model_cards
    with st.container(key='editorial_auto_layout'):
        main_column, rail = st.columns([2.45, 1], gap='large')
        with main_column:
            st.markdown('<h1 class="se-day-title"><span class="se-title-desktop">Der Spieltag auf einen Blick.</span>'
                '<span class="se-title-mobile">Dein Spieltag.</span></h1>', unsafe_allow_html=True)
            time_parts = [target_label]
            if status:
                time_parts.append('Ergebnisstand: ' + _format_stand(status.generated_at))
            st.caption(' · '.join(time_parts))
            with st.container(key='wettfinder_v2_sports'):
                sport_filter = _segmented('Sportart', list(FINDER_AUTOMATIC_SPORT_OPTIONS),
                    'wettfinder_automatic_sport_v2', 'Alle')
            partial_scope = dict(getattr(status, 'partial_team_sport_days', ())).get(sport_filter)
            if partial_scope:
                st.caption(f'{partial_scope}: Spieldaten nur teilweise verfügbar.')
            model_view = sport_filter in ('Handball', 'Volleyball')
            view = view_control()
            market_view = view == 'Bester je Wettart'
            high_view = view == 'Ab 70 %'
            market_family = None
            if market_view:
                saved_family = st.session_state.get('_wettfinder_market_family_saved')
                families = wettfinder_market_families(sport_filter)
                market_family = st.selectbox('Wettart', families,
                                             index=(families.index(saved_family) if saved_family in families else 0),
                                             key='wettfinder_market_family')
                st.session_state['_wettfinder_market_family_saved'] = market_family
                if market_family in ('Alle Wettarten', 'Torbereiche') and not model_view:
                    st.caption('Torbereiche: je Spiel nach Team und Breite getrennt verglichen.')
            min_chance = _wettfinder_min_chance_control(
                market_view=market_view, model_sport=sport_filter if model_view else None, high_view=high_view)
            if sport_filter == 'Alle' and high_view:
                visible_handball = {card.provider_event_id for card in model_cards
                                    if card.sport == 'Handball' and meets_min_probability(card, min_chance / 100)}
                hidden_handball = sum(pick.event_id not in visible_handball for pick in handball_by_key.values())
                if hidden_handball:
                    label = 'Auswahl' if hidden_handball == 1 else 'Auswahlen'
                    st.caption(f'Handball: {hidden_handball} {label} unter {min_chance} %. Im Sportfilter „Handball“ ansehen.')
            sort_mode = display_order_control(st, key='wettfinder_automatic_order')
            # The viewer's minimum chance only narrows the view; the record keeps
            # the unfiltered catalog so evaluations do not depend on a slider.
            full_catalog = compose_wettfinder_catalog(cards, sport_filter=sport_filter)
            if market_view:
                catalog = best_wettfinder_by_market(full_catalog, family=market_family,
                                                    min_probability=min_chance / 100)
            else:
                catalog = (full_catalog if min_chance == 0 else
                           compose_wettfinder_catalog(cards, sport_filter=sport_filter, min_probability=min_chance / 100))
                if not high_view:
                    catalog = wettfinder_overview(catalog)
            shown_leads = ()
            shown_card_keys = []
            if not catalog.featured and not catalog.additional:
                message = (f'Für {sport_filter} gibt es aktuell keine Modell-Auswahl.'
                    if model_view and not full_catalog.additional else
                    'Aktuell ist noch kein automatisches Ergebnis verfügbar.'
                    if status is None and (not model_cards or not (model_view or sport_filter == 'Alle')) else
                    'Keine passende Auswahl für diese Wettart und den gewählten Filter.' if market_view else
                    f'Keine Auswahl ab {min_chance} % Modellchance. In der Übersicht findest du weitere Auswahlen.'
                    if high_view and (full_catalog.featured or full_catalog.additional) else
                    f'Keine Auswahl ab {min_chance} % Modellchance. Regler nach links schieben, um mehr zu sehen.'
                    if full_catalog.featured or full_catalog.additional else
                    'Für diesen Spieltag gibt es aktuell keine passende Auswahl.' if sport_filter == 'Alle' else
                    f'Für {sport_filter} gibt es aktuell keine passende Auswahl.')
                st.info(message)
            else:
                row_by_key = {card.key: (signal, card) for signal, card in rows}
                row_by_key.update((card.key, (None, card)) for card in model_cards)
                page_view = market_family if market_view else view if high_view else None
                compound_records = {}
                if status is not None and sport_filter in {'Alle', 'Fußball'}:
                    from ev_signal_sources import AUTOMATED_WETTFINDER_PATH
                    from football_compound_publication import FILENAME, load_football_compounds
                    compound_records = load_football_compounds(AUTOMATED_WETTFINDER_PATH.with_name(FILENAME),
                                                               status.generated_at, now=evaluation_now)
                shown_leads = _render_wettfinder_games(catalog, row_by_key, sport_filter=sport_filter, sort_mode=sort_mode,
                    **({'page_view': page_view} if page_view is not None else {}),
                    **({'compound_records': compound_records} if compound_records else {}),
                    **({'shown_card_keys': shown_card_keys} if handball_by_key or volleyball_by_key else {}))
            shown_volley = [volleyball_by_key[k] for k in shown_card_keys if k in volleyball_by_key]
            if shown_volley:
                from volleyball_history import mark_rendered
                try:
                    mark_rendered(shown_volley, datetime.now(timezone.utc))
                except (OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError, AttributeError) as exc:
                    logging.getLogger(__name__).warning('Volleyball display receipt skipped: %s', type(exc).__name__)
            shown_handball = tuple(handball_by_key[key] for key in shown_card_keys if key in handball_by_key)
            if shown_handball:
                from handball_display_history import record_handball_display

                try:
                    record_handball_display(shown_handball, as_of=datetime.now(timezone.utc))
                except (OSError, ValueError, sqlite3.Error) as exc:
                    logging.getLogger(__name__).warning(
                        'Handball display evidence skipped: %s', type(exc).__name__)
            if status is not None and not clock_only and not market_view and not model_view:
                from tip_publication import record_signal_catalog
                selected_signals = {card.key: signal for signal, card in rows if not card.display_only}
                selected_order = [card.key for card in (*full_catalog.featured, *full_catalog.additional)
                                  if card.key in selected_signals]
                ordinary_leads = (key for key in (shown_leads or ()) if key in selected_signals)
                record_signal_catalog("wettfinder_automatic",
                    (selected_signals[key] for key in selected_order),
                    as_of=evaluation_now,
                    event_lead_keys=(key for key in ordinary_leads if not listed_next_day_signal(
                        selected_signals[key], now=evaluation_now, decided_at=status.generated_at)),
                    featured_keys=(card.key for card in full_catalog.featured if card.key in selected_signals),
                    source_run_id=source_run_id)
            rail_min = (st.session_state.get('_wettfinder_overview_min_chance_saved', 0)
                        if market_view or model_view else min_chance)
            tennis_catalog = compose_wettfinder_catalog(
                (card for card in regular_cards if not card.next_day_preview),
                sport_filter='Tennis', min_probability=rail_min / 100)
            tennis_cards = tennis_catalog.featured + tennis_catalog.additional
        with rail:
            ordered_tennis = ordered_event_rows(tennis_cards, mode=sort_mode,
                event_key=lambda card: (card.sport, card.fixture_source, card.provider_event_id or card.fixture_id)
                    if card.provider_event_id or card.fixture_id else None,
                starts_at=lambda card: card.scheduled_start,
                probability=lambda card: card.model_probability)
            slip_deadline = _render_editorial_rail(choices, ordered_tennis, daily3_allowed=daily3_allowed, target_label=rail_label,
                as_of=evaluation_now, source_run_id=None if clock_only else source_run_id,
                preview_choices=preview_choices)
    if status is not None or rows or model_cards or slip_deadline is not None:
        _schedule_wettfinder_cutoff(min(deadline, slip_deadline) if slip_deadline is not None else deadline, source_run_id)


def _render_editorial_rail(choices, tennis_cards, *, daily3_allowed, target_label, as_of=None, source_run_id=None,
                           preview_choices=()):
    from editorial_rail_labels import rail_selection_label
    from html import escape
    from pathlib import Path
    assets = Path(__file__).parent / 'assets' / 'editorial'

    def selection_html(row):
        return escape(rail_selection_label(
            sport=row.sport, market_key=row.market_key, market=row.market, selection=row.selection,
            home=row.home_team or row.competitor_a, away=row.away_team or row.competitor_b,
            selected_competitor=row.selected_competitor))

    def render_choice(index, choice):
        signal = choice.signal
        st.markdown('<div class="se-rail-choice"><span class="se-choice-rank">' + str(index)
            + '</span><div><strong>' + escape(signal.event_label) + '</strong><span>'
            + selection_html(signal) + '</span></div></div>', unsafe_allow_html=True)

    with st.container(key='editorial_daily3_rail'):
        with st.container(key='editorial_daily3_cover'):
            st.image(str(assets / 'stadium-cover.png'), width='stretch', output_format='JPEG')
            st.markdown('<div class="se-cover-content"><span class="se-cover-tag">DOUBLEBET</span>'
                '<h2>Deine Tagesauswahl.</h2><p>CHF 50 Tagesbudget<br>Bis zu drei Einzelwetten um Quote 2,00.</p></div>', unsafe_allow_html=True)
        display_choices = ordered_event_rows(enumerate(choices, 1),
            event_key=lambda item: item[1].event_id, starts_at=lambda item: item[1].start,
            probability=lambda item: item[1].signal.probability)
        for index, choice in display_choices:
            render_choice(index, choice)
        if daily3_allowed and source_run_id is not None:
            from tip_publication import record_signal_catalog
            from daily3_selection import POLICY_VERSION as DAILY3_SELECTION_POLICY
            record_signal_catalog("daily3_rail", (choice.signal for choice in choices),
                as_of=as_of or datetime.now(timezone.utc), source_run_id=source_run_id,
                policy_version=DAILY3_SELECTION_POLICY)
        if not daily3_allowed:
            st.caption('Doublebet ist im Pro-Abo enthalten.')
        elif not choices:
            st.caption('Heute noch keine Auswahl um Quote 2,00.')
        if daily3_allowed and preview_choices:
            # Read-only preview (owner 11.11.2026): listed, never recorded or reserved.
            st.markdown('<p class="se-tennis-tag">DOUBLEBET <span>Morgen (Vorschau)</span></p>', unsafe_allow_html=True)
            for index, choice in ordered_event_rows(enumerate(preview_choices, 1),
                    event_key=lambda item: item[1].event_id, starts_at=lambda item: item[1].start,
                    probability=lambda item: item[1].signal.probability):
                render_choice(index, choice)
            st.caption('Vormerken erst am Spieltag.')
        def _open_daily3():
            _set_active_area("Doublebet")
        st.button('Doublebet öffnen', key='editorial_daily3_open', on_click=_open_daily3, use_container_width=True)
    with st.container(key='editorial_tennis_rail'):
        st.markdown('<p class="se-tennis-tag">TENNIS <span>' + escape(target_label) + '</span></p>', unsafe_allow_html=True)
        st.image(str(assets / 'tennis-cover.png'), width='stretch', output_format='JPEG')
        if tennis_cards:
            card = tennis_cards[0]
            st.markdown('<div class="se-tennis-copy"><h3>' + escape(card.event_label) + '</h3><p>'
                + selection_html(card) + ' · ' + escape(format_probability(card.model_probability))
                + '</p></div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="se-tennis-copy"><h3>Auf dem Court.</h3><p>Aktuell keine Tennis-Auswahl.</p></div>', unsafe_allow_html=True)
        def _open_tennis():
            st.session_state['wettfinder_automatic_sport_v2'] = 'Tennis'
        st.button('Tennis-Auswahlen', key='editorial_tennis_open', on_click=_open_tennis, use_container_width=True)
    if daily3_allowed:
        from daily_accumulator_surface import render_daily_accumulators
        return render_daily_accumulators(st, as_of=as_of)


def _render_selected_finder(
    sport: str,
    search_date: date,
    search_end_date: date,
    football_market_scope: str,
    search_filters: Optional[SearchFilters] = None,
) -> None:
    # The capability line prevents a timetable-only sport from looking like a
    # fully validated pre-match betting model.
    if sport in {"Fußball", "Tennis"}:
        st.caption(f"Abdeckung: {_sport_capability_text(sport)}")
    if sport == "Fußball":
        football_filters = search_filters
        if football_filters is not None:
            football_filters = replace(football_filters,
                                       market_kind=_alternative_markets.FOOTBALL_MARKET_SCOPES[football_market_scope])
        create_alternative_markets_tab_extended(
            market_scope="Beste Märkte" if search_filters is not None else football_market_scope,
            search_date=search_date,
            search_end_date=search_end_date,
            embedded=True,
            search_filters=football_filters,
        )
        return
    if sport == "Tennis":
        from tennis_tab import render_tennis_finder

        render_tennis_finder(search_date, search_end_date, search_filters=search_filters)
        return
    render_multi_sport(
        preselected_sport=sport,
        search_date=search_date,
        search_end_date=search_end_date,
        search_filters=search_filters,
    )


def render_wettfinder() -> None:
    """One sport-first entry point for every pre-match finder."""
    with st.container(key="wettfinder_v2_page"):
        mode = _area_for_workspace("Wettfinder")
        if mode == "Doublebet":
            require_feature(st, "daily3")
            from daily3_ui import render_daily3

            render_daily3(st)
            return
        if mode == "Automatisch":
            _render_automated_daily_selection()
            return

        with st.container(key="wettfinder_v2_custom"):
            require_feature(st, "search")
            st.subheader("Manuelle Suche")
            controls = st.columns(3)
            with controls[0]:
                sport = st.selectbox(
                    "Sport",
                    list(FINDER_SPORT_OPTIONS),
                    index=1,
                    key="finder_sport",
                    format_func=lambda value: (
                        "Alle Sportarten"
                        if value == "Alle"
                        else value
                    ),
                )

            with controls[1]:
                horizon_label = st.selectbox(
                    "Zeitraum",
                    list(SEARCH_HORIZONS),
                    index=2,
                    key="finder_search_horizon",
                )
            search_date = zurich_today()
            search_end_date = search_date + timedelta(
                days=SEARCH_HORIZONS[horizon_label]
            )
            selected_sports = _finder_sports_for_selection(sport)

            football_market_scope = "Beste Märkte"
            if "Fußball" in selected_sports:
                with controls[2]:
                    football_market_scope = st.selectbox(
                        "Wettart" if sport == "Fußball" else "Fußball-Wettart",
                        list(_alternative_markets.FOOTBALL_MARKET_SCOPES),
                        key="finder_football_market",
                    )

            market_kind = None
            if sport in {"Tennis", "E-Sport"}:
                with controls[2]:
                    market_label = st.selectbox("Wettart", ["Alle Wettarten", "Match-Sieger"],
                                               key="finder_manual_market")
                    if market_label == "Match-Sieger":
                        market_kind = "match_winner"
            search_filters = render_search_filters(st, key_prefix="finder_manual_filters",
                                                   market_kind=market_kind)
            if sport == "Alle":
                sport_tabs = st.tabs(list(selected_sports))
                for sport_tab, selected_sport in zip(sport_tabs, selected_sports):
                    with sport_tab:
                        _render_selected_finder(
                            selected_sport,
                            search_date,
                            search_end_date,
                            football_market_scope,
                            search_filters=search_filters,
                        )
                return

            _render_selected_finder(
                sport,
                search_date,
                search_end_date,
                football_market_scope,
                search_filters=search_filters,
            )


def _render_system_status(analyzer) -> None:
    st.subheader("Status")
    if analyzer and analyzer.model_trained:
        model_state = "Validiertes ML aktiv"
        model_class = "bb-dot"
    elif analyzer:
        model_state = "Statistikmodell aktiv; ML gesperrt"
        model_class = "bb-dot warn"
    else:
        model_state = "Analyzer nicht bereit"
        model_class = "bb-dot error"
    st.markdown(
        f'<div class="bb-status"><span class="{model_class}"></span>{model_state}</div>',
        unsafe_allow_html=True,
    )

    config = load_app_config(st)
    if config.api_football_key:
        api_class = "bb-dot warn"
        api_state = "API konfiguriert · Status nicht live geprüft"
    else:
        api_class = "bb-dot warn"
        api_state = "Live-API fehlt"
    st.markdown(
        f'<div class="bb-status"><span class="{api_class}"></span>{api_state}</div>',
        unsafe_allow_html=True,
    )
    stats_stand = _stats_freshness()
    if stats_stand is not None:
        st.caption(f"Datenstand: {_format_stand(stats_stand)}")
    if config.api_football_key and st.button(
        "API-Status prüfen", help="Manuelle Abfrage; verbraucht API-Kontingent."
    ):
        api_health = _api_football_health(config.api_football_key)
        st.caption(api_health["label"])
        if api_health.get("detail") and api_health["state"] in {"suspended", "error"}:
            st.caption(api_health["detail"])


def render_settings(analyzer) -> None:
    section = st.selectbox(
        "Bereich",
        ["Modellvalidierung", "Datenbestand", "15K Konto"],
        key="settings_section",
    )
    if section == "15K Konto":
        if not account_scope_ready(st.session_state):
            _render_account_storage_unavailable()
            return
        from challenge_15k import render_challenge_account

        render_challenge_account()
        return
    if analyzer is None:
        st.error("Analyzer nicht bereit. API-Schlüssel in Secrets oder Environment prüfen.")
        return
    if section == "Modellvalidierung":
        _render_model_validation(analyzer)
    else:
        _render_system_status(analyzer)
        _render_data_management(analyzer)


def _render_account_storage_unavailable() -> None:
    """Explain the fail-closed browser-storage boundary without mutating data."""
    st.info(
        "Dein persönlicher Speicher wird noch sicher verbunden. Bitte warte "
        "einen Moment. Falls diese Meldung bleibt, erlaube lokalen Website-"
        "Speicher für BetBoy und lade die Seite neu."
    )
    st.caption(
        "Ohne bestätigte dauerhafte Browser-ID werden weder Guthaben noch "
        "Tickets geöffnet oder gespeichert."
    )


def main() -> None:
    st.set_page_config(
        page_title="BetBoy",
        page_icon=":material/sports_soccer:",
        layout="wide",
        initial_sidebar_state="auto",
    )
    _apply_app_styles()
    if not bind_customer(st):
        ensure_account_scope(st)
    session_scope_id = _session_scope_id()

    try:
        analyzer = get_analyzer(
            _REQUIRED_ANALYZER_MODULE_VERSION,
            session_scope_id,
        )
        st.session_state.pop("analyzer_error", None)
    except Exception as exc:
        analyzer = None
        st.session_state["analyzer_error"] = str(exc)

    workspace = _render_sidebar(analyzer)
    if workspace != "Live":
        st.session_state.pop("live_selected_fixture_id", None)
        st.session_state.pop("_live_status", None)
    # Render the shared selector before any feature guard can stop the page.
    # A denied paid area must still let the customer choose another area.
    _render_editorial_header(workspace)
    require_feature(st, PAGE_FEATURES[workspace])
    title, caption = PAGE_INFO[workspace]
    if workspace != "Live":
        st.markdown(f'<div class="bb-context">BetBoy / {workspace}</div>', unsafe_allow_html=True)
    if workspace not in {"Wettfinder", "Live"}:
        st.title(title)
        st.caption(caption)

    if st.session_state.get("analyzer_error"):
        st.error("Die App konnte nicht vollständig gestartet werden.")

    account_storage_ready = account_scope_ready(st.session_state)
    if workspace in {"15K", "Meine Tipps"} and not account_storage_ready:
        _render_account_storage_unavailable()
    elif workspace == "Wettfinder":
        render_wettfinder()
    elif workspace == "RisikoBet":
        from riskobet_ui import render_riskobet

        render_riskobet()
    elif workspace == "Live":
        with st.container(key="live_page"):
            render_live(analyzer)
    elif workspace == "15K":
        render_challenge_15k()
    elif workspace == "Meine Tipps":
        from my_tips import render_my_tips

        render_my_tips()
    else:
        st.error("Dieser Bereich ist nicht verfügbar.")

    st.divider()
    # Pflichthinweise (18+, Risiko, Spielsucht-Hilfe, Rechtslinks) und der
    # Zugangsmodus: ohne erzwungenen Kundenzugang steht das sichtbar im Footer.
    render_legal_footer(st)


if __name__ == "__main__":
    main()
