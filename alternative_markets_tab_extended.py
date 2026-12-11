"""Strict football-market bet finder with one shared price decision."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Optional

import streamlit as st

import scan_jobs
from bet_finder_ui import (
    coherent_consumer_forecasts,
    consumer_event_leads,
    group_consumer_markets_by_fixture,
    merge_consumer_forecast_catalog,
    partition_consumer_featured_forecasts,
    partition_consumer_forecasts,
    render_model_selection,
    render_price_decision,
)
from bet_finder_candidates import build_probability_candidate
from multi_sport_recommendations import EVIDENCE_SHADOW
from ui_components import scan_progress_fragment
from challenge_15k import (
    MAX_SCAN_FIXTURES,
    ChallengeDataProvider,
    scan_daily_challenge,
)
from challenge_engine import candidate_context_summary, market_specs, select_wettfinder_catalog
from config_loader import load_app_config
from date_context import format_zurich_time, german_day_label, zurich_today
from league_catalog import ALTERNATIVE_MARKET_LEAGUES
from manual_search_filters import SearchFilters
from quote_publication import publication_allowed, publication_quote, latest_reference_quotes, read_shared_quote_rows
from market_consensus import (
    deserialize_consensus_map,
    exact_market_target,
    fetch_football_consensus,
    floor_only_pricing,
    observed_consensus,
    quote_matches_candidate,
    quote_below_publication_floor,
    serialize_consensus_map,
    wettfinder_consensus,
    wettfinder_reference_price_status,
)


DEFAULT_LEAGUES = [78, 39, 140]
MARKET_WORKFLOW_VERSION = 14
MARKET_SNAPSHOT_VERSION = 18
MAX_CONSUMER_MARKET_SELECTIONS = 25
MAX_CONSUMER_MARKETS_PER_FIXTURE = 8
FEATURED_CONSUMER_MARKET_SELECTIONS = 3
MARKET_AUDIT_VERSION = 1
MARKET_MAX_AGE_MINUTES = 20
FOOTBALL_MARKET_SCOPES = {
    "Beste Märkte": None,
    "Ergebnis": frozenset({"result", "double_chance"}),
    "Tore": frozenset(
        {"total", "total_range", "team_total", "team_range", "result_total", "mixed_or"}
    ),
    "Beide treffen": frozenset({"btts"}),
    "Ecken": frozenset({"corner_total", "team_corners"}),
    "Karten": frozenset({"yellow_total", "team_yellow"}),
}
PRICE_STATUS_LABELS = {
    "TOO_LOW": "unter der Value-Grenze",
    "UNAVAILABLE": "ohne exakt passende Marktquote",
    "BORDERLINE": "nur bei einzelnen Anbietern ausreichend",
    "THIN": "mit zu wenigen Vergleichsanbietern",
    "STALE": "mit veraltetem Marktstand",
    "INVALID_MINIMUM": "mit ungültiger Value-Grenze",
    "PLAYABLE": "im Value-Bereich",
}


def _segmented(label: str, options: list[str], key: str, default: str) -> str:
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


def _market_scope_signature(
    leagues: list[int],
    search_date,
    search_end_date=None,
) -> dict:
    end_date = search_end_date or search_date
    return {
        "league_ids": sorted(int(league_id) for league_id in leagues),
        "date": search_date.isoformat(),
        "end_date": end_date.isoformat(),
    }


def _market_result_day_label(
    snapshot: dict,
    *,
    today=None,
) -> str:
    scope = snapshot.get("scope")
    raw_date = scope.get("date") if isinstance(scope, dict) else None
    raw_end_date = scope.get("end_date") if isinstance(scope, dict) else None
    try:
        start_date = datetime.fromisoformat(str(raw_date)).date()
        end_date = datetime.fromisoformat(str(raw_end_date or raw_date)).date()
    except (TypeError, ValueError):
        return german_day_label(raw_date, today=today or _zurich_today())
    if start_date == end_date:
        return german_day_label(start_date, today=today or _zurich_today())
    return f"{start_date:%d.%m.%Y} bis {end_date:%d.%m.%Y}"


def _format_snapshot_time(value: Optional[str]) -> str:
    # Zurich like the main app; the VPS runs in UTC (Audit 25.10.2026 U3).
    return format_zurich_time(value, seconds=True)


def _price_check_summary(snapshot: dict) -> Optional[str]:
    """Format internal scan diagnostics; never render this in consumer UI."""
    counts = snapshot.get("price_status_counts")
    counts = counts if isinstance(counts, dict) else {}
    parts = [
        f"{counts[code]} {label}"
        for code, label in PRICE_STATUS_LABELS.items()
        if isinstance(counts.get(code), int) and counts[code] > 0
    ]
    if not parts:
        return None
    checked = snapshot.get("price_checked_count")
    if isinstance(checked, bool) or not isinstance(checked, int) or checked < 1:
        checked = sum(counts.values())
    fixtures = snapshot.get("price_fixture_count")
    fixture_text = (
        f" aus {fixtures} {'Spiel' if fixtures == 1 else 'Spielen'}"
        if isinstance(fixtures, int) and not isinstance(fixtures, bool) and fixtures > 0
        else ""
    )
    return (
        f"Preisprüfung: {checked} Modellmärkte{fixture_text} geprüft · "
        + " · ".join(parts)
    )


def _consumer_no_tip_copy(
    snapshot: dict,
    *,
    day_label: str,
) -> tuple[str, str, bool]:
    """Return a consumer empty state without exposing pipeline diagnostics."""

    found = int(snapshot.get("fixtures_found") or 0)
    modeled = int(snapshot.get("fixtures_modeled") or 0)
    base_fixtures = int(snapshot.get("base_fixture_count") or 0)
    context_incomplete = int(
        snapshot.get("context_data_incomplete_fixtures") or 0
    )
    context_unchecked = int(snapshot.get("context_unchecked_fixtures") or 0)
    context_deferred = int(snapshot.get("deferred_context_fixtures") or 0)
    operational_errors = int(snapshot.get("operational_error_count") or 0)
    unmodeled = max(found - modeled, 0)
    incomplete = bool(
        operational_errors > 0
        or (found > 0 and modeled <= 0)
        or unmodeled > 0
        or context_incomplete > 0
        or context_unchecked > 0
        or context_deferred > 0
    )
    evidence = (
        f"{day_label} · "
        + ("Prüfung teilweise abgeschlossen" if incomplete else "Prüfung abgeschlossen")
    )
    if found <= 0 and operational_errors <= 0:
        message = "Im gewählten Zeitraum wurden keine anstehenden Spiele gefunden."
    elif incomplete:
        message = (
            "Ein Teil des gewählten Spieltags konnte wegen unvollständiger "
            "Daten nicht zuverlässig bewertet werden. Für die übrigen Spiele "
            "liegt aktuell keine passende Auswahl vor."
        )
    elif base_fixtures <= 0:
        message = "Aktuell erfüllt keine Auswahl alle Qualitätsregeln."
    else:
        message = (
            "Aktuell erfüllt keine vollständig geprüfte Auswahl alle "
            "Qualitätsregeln."
        )
    return evidence, message, incomplete


def _market_audit_payload(result: object) -> Optional[dict]:
    """Persist a server-only, sanitized proof of the latest manual scan."""

    if not isinstance(result, dict):
        return None
    challenge = result.get("challenge")
    if not isinstance(challenge, dict):
        return None

    def count(name: str) -> int:
        value = challenge.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    def count_map(name: str) -> dict[str, int]:
        value = challenge.get(name)
        if not isinstance(value, dict):
            return {}
        return {
            str(key): item
            for key, item in value.items()
            if isinstance(item, int) and not isinstance(item, bool) and item >= 0
        }

    operational_errors = challenge.get("operational_errors")
    operational_error_count = (
        len(operational_errors) if isinstance(operational_errors, list) else 0
    )
    context_scope_complete = challenge.get("context_scope_complete") is True
    if operational_error_count > 0 or count("context_data_incomplete_fixtures") > 0:
        audit_status = "data_incomplete"
    elif (
        not context_scope_complete
        or count("fixtures_modeled") < count("fixtures_found")
    ):
        audit_status = "partial"
    else:
        audit_status = "completed"
    return {
        "version": MARKET_AUDIT_VERSION,
        "scanned_at": challenge.get("scanned_at"),
        "scope": result.get("scope"),
        "status": audit_status,
        "fixtures_found": count("fixtures_found"),
        "fixtures_modeled": count("fixtures_modeled"),
        "base_candidates": count("base_candidates"),
        "base_fixture_count": count("base_fixture_count"),
        "context_fixtures": count("context_fixtures"),
        "context_verified_fixtures": count("context_verified_fixtures"),
        "context_data_incomplete_fixtures": count(
            "context_data_incomplete_fixtures"
        ),
        "context_unchecked_fixtures": count("context_unchecked_fixtures"),
        "deferred_context_fixtures": count("deferred_context_fixtures"),
        "context_scope_complete": context_scope_complete,
        "model_approved_candidates": count("model_approved_candidates"),
        "price_checked_count": count("price_checked_count"),
        "price_checked_at": challenge.get("price_checked_at"),
        "approved_candidates": count("approved_candidates"),
        "price_status_counts": count_map("price_status_counts"),
        "model_blocked_counts": count_map("model_blocked_counts"),
        "context_blocked_counts": count_map("context_blocked_counts"),
        "coverage_notice_count": len(challenge.get("coverage_notices") or []),
        "operational_error_count": operational_error_count,
    }


def _consumer_partial_scope_notice(
    snapshot: dict,
    *,
    has_candidates: bool,
) -> Optional[str]:
    """Return one safe warning when only part of the requested scope ran."""

    operational = int(snapshot.get("operational_error_count") or 0)
    unmodeled = max(
        int(snapshot.get("fixtures_found") or 0)
        - int(snapshot.get("fixtures_modeled") or 0),
        0,
    )
    pending = sum(
        int(snapshot.get(field) or 0)
        for field in (
            "context_data_incomplete_fixtures",
            "context_unchecked_fixtures",
            "deferred_context_fixtures",
        )
    )
    scope_incomplete = bool(
        operational > 0
        or unmodeled > 0
        or pending > 0
        or snapshot.get("context_scope_complete") is not True
    )
    if not has_candidates or not scope_incomplete:
        return None
    return (
        "Ein Teil des gewählten Spieltags konnte wegen unvollständiger Daten "
        "nicht zuverlässig bewertet werden. Die angezeigten Auswahlen wurden "
        "vollständig geprüft."
    )


def _render_consumer_no_tip(snapshot: dict, *, day_label: str) -> None:
    evidence, message, incomplete = _consumer_no_tip_copy(
        snapshot,
        day_label=day_label,
    )
    st.caption(evidence)
    if incomplete:
        st.warning(message)
    else:
        st.info(message)


def _zurich_today():
    return zurich_today()


def _snapshot_age_minutes(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if timestamp.tzinfo is None:
        return None
    return (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds() / 60.0


def _api_football_items(response, label: str) -> list[dict]:
    """Reject provider-level errors that API-Football returns with HTTP 200."""
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError(f"{label}: invalid provider payload")
    errors = payload.get("errors")
    if errors:
        detail = (
            "; ".join(f"{key}: {value}" for key, value in errors.items())
            if isinstance(errors, dict)
            else str(errors)
        )
        raise ValueError(f"{label}: {detail}")
    items = payload.get("response")
    if not isinstance(items, list):
        raise ValueError(f"{label}: response list missing")
    return items


def _strict_market_candidate(candidate):
    market = candidate.market
    selection = candidate.selection
    if market.startswith("Team 1"):
        market = market.replace("Team 1", candidate.home_team, 1)
    elif market.startswith("Team 2"):
        market = market.replace("Team 2", candidate.away_team, 1)
    selection = {
        "Heimsieg": candidate.home_team,
        "Auswärtssieg": candidate.away_team,
    }.get(selection, selection)
    context = candidate.context if isinstance(candidate.context, dict) else {}
    evidence = tuple(candidate.reasons) + (
        f"Evidenzscore {candidate.evidence_score:.1f} %, Modellspanne {candidate.model_spread_pp:.1f} PP.",
        candidate_context_summary(candidate),
        "Markt hat das liga- und marktbezogene Walk-forward-Kalibrierungsgate bestanden.",
    )
    model_probability = candidate.probability * 100.0
    effective_haircut = model_probability - candidate.conservative_probability * 100.0
    blockers = list(candidate.blocked_reasons) + list(context.get("blocked_reasons", []))
    try:
        kickoff = datetime.fromisoformat(str(candidate.kickoff).replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        kickoff = None
    if kickoff is None or kickoff.tzinfo is None:
        blockers.append("Die Anstoßzeit ist nicht eindeutig verifiziert.")
    elif kickoff.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        blockers.append("Das Spiel hat bereits begonnen.")
    rendered_candidate = build_probability_candidate(
        event_key=candidate.candidate_id,
        sport="Fußball",
        event_label=f"{candidate.home_team} vs {candidate.away_team}",
        market=market,
        selection=selection,
        model_probability=model_probability,
        probability_haircut=effective_haircut,
        model_name="Kalibriertes Marktmodell + Kontextprüfung",
        evidence=evidence,
        blockers=blockers,
        expected_total=candidate.expected_home_goals + candidate.expected_away_goals,
        evidence_stage=EVIDENCE_SHADOW,
    )
    validation = getattr(candidate, "validation", None)
    if (
        str(getattr(candidate, "model_scope", "")) == "same_competition"
        and getattr(validation, "statistical_release_passed", False) is not True
    ):
        rendered_candidate = replace(rendered_candidate, release_pending=True)
    return rendered_candidate


def _merge_consumer_market_rows(
    priced_rows,
    model_rows,
    *,
    limit: Optional[int] = MAX_CONSUMER_MARKET_SELECTIONS,
    coherent: bool = False,
    model_clock=None,
):
    """Keep the model-ranked display stable regardless of bookmaker price."""

    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
    ):
        raise ValueError("limit must be a positive integer or None")
    displayed = []
    seen_candidates = set()
    model_fixtures = set()
    # The model order is authoritative and may contain several auditable
    # markets for one fixture. Priced rows only fill compatibility gaps in
    # older snapshots and may never duplicate a model fixture.
    for raw_candidate in model_rows or []:
        candidate_id = str(getattr(raw_candidate, "candidate_id", "")).strip()
        identity = candidate_id or f"object:{id(raw_candidate)}"
        if identity in seen_candidates:
            continue
        displayed.append(raw_candidate)
        seen_candidates.add(identity)
        fixture_id = getattr(raw_candidate, "fixture_id", None)
        if isinstance(fixture_id, int) and not isinstance(fixture_id, bool):
            model_fixtures.add(fixture_id)
        if not coherent and limit is not None and len(displayed) >= limit:
            return displayed
    for raw_candidate in priced_rows or []:
        candidate_id = str(getattr(raw_candidate, "candidate_id", "")).strip()
        identity = candidate_id or f"object:{id(raw_candidate)}"
        fixture_id = getattr(raw_candidate, "fixture_id", None)
        if identity in seen_candidates or fixture_id in model_fixtures:
            continue
        displayed.append(raw_candidate)
        seen_candidates.add(identity)
        if not coherent and limit is not None and len(displayed) >= limit:
            break
    # Normal consumer views must resolve contradictions across the complete
    # pool before the display limit, featured cards or very-short-price group.
    # The default preserves legacy helper callers and historical 15K behavior.
    if coherent:
        displayed = coherent_consumer_forecasts(displayed, model_clock=model_clock)
    return displayed[:limit]


def _manual_observed_quote(row, reference_quotes, *, now):
    """Exact provider observations only; never the model's minimum odds."""
    observed = publication_quote(
        reference_quotes.get(getattr(row, "candidate_id", "")),
        candidate=row, now=now,
    )
    if observed is None:
        return None
    return wettfinder_consensus(observed, now=now) or observed


def _filter_manual_market_rows(rows, reference_quotes, *, search_filters, now):
    """Filter the complete coherent pool, then cap the rendered cards."""
    specs = {spec.key: spec for spec in market_specs()}
    matched = []
    for row in rows:
        if not publication_allowed(
            reference_quotes.get(getattr(row, "candidate_id", "")),
            candidate=row, now=now,
        ):
            continue
        observed = _manual_observed_quote(row, reference_quotes, now=now)
        price = max(point.odds for point in observed.points) if observed else None
        spec = specs.get(str(getattr(row, "market_key", "")).upper())
        if search_filters.matches(
            probability=getattr(row, "probability", None), quote=price,
            market_kind=spec.kind if spec else None,
        ):
            matched.append(row)
    displayed, per_fixture = [], {}
    for row in matched:
        identity = getattr(row, "fixture_id", None)
        count = per_fixture.get(identity, 0)
        if count >= MAX_CONSUMER_MARKETS_PER_FIXTURE:
            continue
        per_fixture[identity] = count + 1
        displayed.append(row)
        if len(displayed) >= MAX_CONSUMER_MARKET_SELECTIONS:
            break
    return displayed, len(matched)


def _run_market_scan_worker(
    api_football_key: str,
    weather_key: Optional[str],
    league_ids: list[int],
    search_date,
    search_end_date,
    max_fixtures: int,
    scope: dict,
    market_kinds: Optional[frozenset[str]] = None,
    progress_cb=None,
) -> dict:
    """Hintergrund-Worker für den Markt-Scan (thread-sicher, kein st.*).

    Der Scope wird beim Job-Start eingefroren und mit dem Ergebnis
    zurückgegeben — ändert der Nutzer die Auswahl während des Scans,
    erkennt die Seite das wie bisher am Scope-Vergleich.
    """
    provider = ChallengeDataProvider(api_football_key, weather_key)

    def model_progress(value: float, text: str) -> None:
        if progress_cb:
            progress_cb(min(0.90, max(0.0, float(value)) * 0.90), text)

    scan_kwargs = {
        "progress_cb": model_progress if progress_cb else None,
    }
    if market_kinds is not None:
        scan_kwargs["market_kinds"] = set(market_kinds)
    from context_sources.football_capture import capture_football_worker
    with capture_football_worker(provider) as capture:
        challenge_snapshot = scan_daily_challenge(
            provider,
            league_ids,
            search_date,
            max_fixtures,
            search_end_date=search_end_date,
            allow_above_challenge_probability=True,
            candidate_profile="wettfinder",
            **scan_kwargs,
        )
    if capture is not None:
        challenge_snapshot["context_capture"] = capture.report()
    if progress_cb:
        progress_cb(0.92, "Modell-Auswahlen werden zusammengestellt")
    # The calculated forecast is a separate axis from bookmaker price and
    # from the later release decision.  In particular, a provisional UEFA
    # forecast must remain visible even when it is not an Echtgeld tip.
    candidate_pool = []
    seen_candidate_ids = set()
    for field_name in (
        "wettfinder_candidates",
        "candidates",
        "forecast_shortlist",
        "basis_forecasts",
        "price_candidates",
        "shortlist",
        "base_shortlist",
    ):
        values = challenge_snapshot.get(field_name)
        if not isinstance(values, list):
            continue
        for candidate in values:
            candidate_id = str(getattr(candidate, "candidate_id", "")).strip()
            if not candidate_id or candidate_id in seen_candidate_ids:
                continue
            seen_candidate_ids.add(candidate_id)
            candidate_pool.append(candidate)
    model_shortlist = select_wettfinder_catalog(
        candidate_pool,
        avoid_conflicts=False,
    )
    # Cache the whole existing modeled catalog. Display filters must not be
    # starved by an earlier 25-card/eight-market cut; prices cannot reorder it.
    challenge_snapshot["model_shortlist"] = model_shortlist
    challenge_snapshot["model_approved_candidates"] = len(model_shortlist)
    challenge_snapshot["shortlist"] = list(model_shortlist)
    challenge_snapshot["approved_candidates"] = len(
        challenge_snapshot["shortlist"]
    )
    challenge_snapshot["price_candidates"] = []
    quote_candidates = [row for row in model_shortlist
                        if type(getattr(row, "fixture_id", None)) is int
                        and row.fixture_id > 0
                        and exact_market_target(getattr(row, "market_key", "")) is not None]
    price_checked_at = datetime.now(timezone.utc) if quote_candidates else None
    if progress_cb and quote_candidates:
        progress_cb(0.95, "Vorhandene Auswahlen erhalten Vergleichsquoten")
    # Only the explicit search worker fetches once. The existing provider
    # utility groups these bounded results by fixture and enforces API budget
    # reserves; changing filters only reads the returned snapshot.
    reference_quotes, quote_errors = (
        fetch_football_consensus(api_football_key, quote_candidates)
        if quote_candidates else ({}, [])
    )
    candidates_by_id = {row.candidate_id: row for row in quote_candidates}
    reference_quotes = {
        key: quote for key, quote in reference_quotes.items()
        if key in candidates_by_id and quote_matches_candidate(quote, candidates_by_id[key])
    }
    challenge_snapshot["reference_quotes"] = serialize_consensus_map(reference_quotes)
    challenge_snapshot["quote_errors"] = quote_errors
    challenge_snapshot["price_checked_at"] = price_checked_at.isoformat() if price_checked_at else None
    challenge_snapshot["price_annotation_candidates"] = list(quote_candidates)
    challenge_snapshot["price_checked_count"] = len(quote_candidates)
    challenge_snapshot["price_fixture_count"] = len({row.fixture_id for row in quote_candidates})
    challenge_snapshot["price_status_counts"] = {}
    challenge_snapshot["bookmaker_data_used"] = bool(reference_quotes)
    if progress_cb:
        progress_cb(1.0, "Modell-Auswahlen sind bereit")
    return {"scope": scope, "challenge": challenge_snapshot}


def create_alternative_markets_tab_extended(
    *,
    market_scope: str = "Beste Märkte",
    search_date=None,
    search_end_date=None,
    embedded: bool = False,
    search_filters: Optional[SearchFilters] = None,
) -> None:
    """Find a compact Top 3 plus further calculated football forecasts."""
    if market_scope not in FOOTBALL_MARKET_SCOPES:
        raise ValueError(f"Unbekannte Fußball-Wettart: {market_scope}")
    selected_market_kinds = FOOTBALL_MARKET_SCOPES[market_scope]
    search_filters = search_filters or SearchFilters()
    session_scope = scan_jobs.session_scope(st.session_state)
    job_key = scan_jobs.scoped_key("markets", session_scope)
    config = load_app_config(st)
    if not config.api_football_key:
        st.error("Die Fußball-Suche ist vorübergehend nicht verfügbar.")
        return

    if not embedded:
        st.subheader("Wett-Suche")
    available_ids = list(ALTERNATIVE_MARKET_LEAGUES)
    favorites = [league_id for league_id in DEFAULT_LEAGUES if league_id in available_ids]
    all_scope_label = f"Alle ({len(available_ids)})"
    favorite_scope_label = f"Favoriten ({len(favorites)})"
    league_scope = _segmented(
        "Ligen",
        [all_scope_label, favorite_scope_label, "Auswahl"],
        "market_league_scope_v2",
        all_scope_label,
    )
    if league_scope == favorite_scope_label:
        selected_leagues = favorites
        st.caption(", ".join(ALTERNATIVE_MARKET_LEAGUES[item] for item in selected_leagues))
    elif league_scope == all_scope_label:
        selected_leagues = available_ids
        st.caption("Alle verfügbaren Fußballligen")
    else:
        selected_leagues = st.multiselect(
            "Ligen auswählen",
            available_ids,
            default=favorites,
            format_func=lambda league_id: ALTERNATIVE_MARKET_LEAGUES.get(
                league_id, f"Liga {league_id}"
            ),
            key="market_selected_leagues",
        )

    if search_date is None:
        horizon_label = st.selectbox(
            "Zeitraum",
            ["Heute", "3 Tage voraus", "7 Tage voraus", "14 Tage voraus"],
            index=2,
            key="market_horizon",
        )
        horizon_days = {
            "Heute": 0,
            "3 Tage voraus": 3,
            "7 Tage voraus": 7,
            "14 Tage voraus": 14,
        }[horizon_label]
        search_date = _zurich_today()
        search_end_date = search_date + timedelta(days=horizon_days)
    elif search_end_date is None:
        search_end_date = search_date

    # Kein künstliches Limit mehr: Alle Spiele der gewählten Ligen werden
    # modelliert. Technische Scan- und Gate-Details bleiben serverintern.
    max_fixtures = MAX_SCAN_FIXTURES
    scope = _market_scope_signature(
        selected_leagues,
        search_date,
        search_end_date,
    )
    scope["max_fixtures"] = max_fixtures
    scope["market_scope"] = market_scope
    scope["market_kinds"] = (
        sorted(selected_market_kinds)
        if selected_market_kinds is not None
        else None
    )
    find_bets = st.button(
        "Tipps finden",
        type="primary",
        use_container_width=True,
        key="run_market_bet_finder",
    )
    if find_bets and not selected_leagues:
        st.warning("Mindestens eine Liga auswählen.")
    elif find_bets and search_date < _zurich_today():
        st.error("NICHT WETTEN: Das gewählte Datum liegt in der Vergangenheit.")
    elif find_bets and (
        search_end_date < search_date
        or search_end_date > search_date + timedelta(days=14)
    ):
        st.error("Der Suchzeitraum darf höchstens 14 Tage voraus reichen.")
    elif find_bets:
        if scan_jobs.get_job(job_key)["state"] == "running":
            st.info("Der Markt-Scan läuft bereits im Hintergrund.")
        else:
            started = scan_jobs.start_job(
                job_key,
                _run_market_scan_worker,
                args=(
                    config.api_football_key,
                    config.weather_key,
                    list(selected_leagues),
                    search_date,
                    search_end_date,
                    max_fixtures,
                    dict(scope),
                    selected_market_kinds,
                ),
                persist_name="market_latest",
                persist_fn=_market_audit_payload,
            )
            if started:
                st.session_state["market_pending_scope"] = dict(scope)

    job = scan_jobs.get_job(job_key)
    if job["state"] == "running":
        scan_progress_fragment(job_key, "Fußball-Suche")
    elif job["state"] == "done":
        result = job.get("result") or {}
        challenge_snapshot = result.get("challenge") or {}
        st.session_state.pop("market_pending_scope", None)
        st.session_state["market_bet_finder_snapshot"] = {
            "version": MARKET_SNAPSHOT_VERSION,
            "scanned_at": challenge_snapshot.get("scanned_at"),
            "scope": result.get("scope") or scope,
            "shortlist": challenge_snapshot.get("shortlist", []),
            "model_shortlist": challenge_snapshot.get("model_shortlist", []),
            "reference_quotes": challenge_snapshot.get("reference_quotes", {}),
            "quote_errors": challenge_snapshot.get("quote_errors", []),
            "price_checked_at": challenge_snapshot.get("price_checked_at"),
            "price_checked_count": challenge_snapshot.get(
                "price_checked_count", 0
            ),
            "price_fixture_count": challenge_snapshot.get(
                "price_fixture_count", 0
            ),
            "price_status_counts": challenge_snapshot.get(
                "price_status_counts", {}
            ),
            "bookmaker_data_used": challenge_snapshot.get(
                "bookmaker_data_used", False
            ),
            "model_approved_candidates": challenge_snapshot.get(
                "model_approved_candidates", 0
            ),
            "fixtures_found": challenge_snapshot.get("fixtures_found", 0),
            "fixtures_modeled": challenge_snapshot.get("fixtures_modeled", 0),
            "market_candidates": challenge_snapshot.get("market_candidates", 0),
            "base_candidates": challenge_snapshot.get("base_candidates", 0),
            "base_fixture_count": challenge_snapshot.get("base_fixture_count", 0),
            "context_fixtures": challenge_snapshot.get("context_fixtures", 0),
            "context_verified_fixtures": challenge_snapshot.get(
                "context_verified_fixtures",
                0,
            ),
            "context_data_incomplete_fixtures": challenge_snapshot.get(
                "context_data_incomplete_fixtures",
                0,
            ),
            "context_unchecked_fixtures": challenge_snapshot.get(
                "context_unchecked_fixtures",
                0,
            ),
            "context_scope_complete": challenge_snapshot.get(
                "context_scope_complete",
                False,
            ),
            "approved_candidates": challenge_snapshot.get("approved_candidates", 0),
            "deferred_context_fixtures": challenge_snapshot.get(
                "deferred_context_fixtures",
                0,
            ),
            "continental_fixtures_found": challenge_snapshot.get(
                "continental_fixtures_found", 0
            ),
            "continental_fallback_modeled": challenge_snapshot.get(
                "continental_fallback_modeled", 0
            ),
            "continental_fallback_failed": challenge_snapshot.get(
                "continental_fallback_failed", 0
            ),
            "configured_market_definitions": challenge_snapshot.get(
                "configured_market_definitions", 0
            ),
            "modeled_market_definitions": challenge_snapshot.get(
                "modeled_market_definitions", 0
            ),
            "market_coverage": challenge_snapshot.get("market_coverage", []),
            "model_blocked_counts": challenge_snapshot.get(
                "model_blocked_counts", {}
            ),
            "context_blocked_counts": challenge_snapshot.get(
                "context_blocked_counts", {}
            ),
            "blocked_counts": challenge_snapshot.get("blocked_counts", {}),
            "transfer_only_candidates": challenge_snapshot.get(
                "transfer_only_candidates", 0
            ),
            "transfer_only_fixtures": challenge_snapshot.get(
                "transfer_only_fixtures", 0
            ),
            "transfer_only_examples": challenge_snapshot.get(
                "transfer_only_examples", []
            ),
            "coverage_notices": challenge_snapshot.get("coverage_notices", []),
            "operational_errors": challenge_snapshot.get(
                "operational_errors", []
            ),
            "operational_error_count": len(
                challenge_snapshot.get("operational_errors") or []
            ),
            "errors": challenge_snapshot.get("errors", []),
            "football_recent_results": challenge_snapshot.get('football_recent_results', {}),
        }
        scan_jobs.clear_job(job_key)
    elif job["state"] == "error":
        st.session_state.pop("market_pending_scope", None)
        st.error("Die Suche konnte nicht abgeschlossen werden.")
        st.caption(
            "Es wurde kein unvollständiges Ergebnis übernommen. Bitte die Suche "
            "erneut starten."
        )
        scan_jobs.clear_job(job_key)

    snapshot = st.session_state.get("market_bet_finder_snapshot")
    if not isinstance(snapshot, dict):
        st.info(f"Noch keine Suche für {market_scope} in diesem Zeitraum.")
        return
    if snapshot.get("version") != MARKET_SNAPSHOT_VERSION:
        st.warning("Dieses Ergebnis stammt aus einer älteren App-Version. Wetten neu suchen.")
        return
    if snapshot.get("scope") != scope:
        st.warning("Liga, Datum oder Prüfumfang wurden geändert. Wetten neu suchen.")
        return

    snapshot_age = _snapshot_age_minutes(snapshot.get("scanned_at"))
    if (
        snapshot_age is None
        or snapshot_age < -1
        or snapshot_age > MARKET_MAX_AGE_MINUTES
    ):
        st.warning("Dieses Suchergebnis ist nicht mehr aktuell. Bitte erneut suchen.")
        return

    result_day = _market_result_day_label(snapshot)
    stand_parts = [
        f"Modellstand: {_format_snapshot_time(snapshot.get('scanned_at'))}",
    ]
    stand_parts.append(f"Zeitraum: {result_day}")
    st.caption(" · ".join(stand_parts))
    shortlist = snapshot.get("shortlist")
    shortlist = shortlist if isinstance(shortlist, list) else []
    model_shortlist = snapshot.get("model_shortlist")
    model_shortlist = model_shortlist if isinstance(model_shortlist, list) else []
    partial_scope_notice = _consumer_partial_scope_notice(
        snapshot,
        has_candidates=bool(shortlist or model_shortlist),
    )
    if partial_scope_notice:
        st.warning(partial_scope_notice)
    # Resolve opposing selections before any price-based presentation split.
    # A passing price never selects the primary direction for a game.
    displayed_rows = _merge_consumer_market_rows(
        shortlist, model_shortlist, coherent=True, limit=None,
        model_clock=snapshot.get('scanned_at'),
    )
    event_leads = consumer_event_leads(displayed_rows, model_clock=snapshot.get('scanned_at'))
    reference_quotes = deserialize_consensus_map(snapshot.get('reference_quotes'))
    price_now = datetime.now(timezone.utc)
    reference_quotes = latest_reference_quotes(displayed_rows, reference_quotes,
        shared_rows=read_shared_quote_rows(), now=price_now)
    stored_count = len(displayed_rows)
    displayed_rows, matched_count = _filter_manual_market_rows(
        displayed_rows, reference_quotes, search_filters=search_filters, now=price_now,
    )
    noun = "Auswahl" if matched_count == 1 else "Auswahlen"
    st.caption(
        f"{matched_count} passende {noun} aus {stored_count} gespeicherten "
        f"Modell-Auswahlen · {len(displayed_rows)} angezeigt"
    )
    primary_rows = displayed_rows
    from tip_display_order import display_order_control, ordered_event_rows
    sort_mode = display_order_control(st, key='manual_football_order')
    if event_leads:
        visible_ids = {row.candidate_id for row in primary_rows}
        featured_rows = [row for row in event_leads if row.candidate_id in visible_ids][
            :FEATURED_CONSUMER_MARKET_SELECTIONS]
        featured_ids = {row.candidate_id for row in featured_rows}
        more_rows = [row for row in primary_rows if row.candidate_id not in featured_ids]
    else:
        featured_rows, more_rows = partition_consumer_featured_forecasts(
            primary_rows, max_featured=FEATURED_CONSUMER_MARKET_SELECTIONS,
            allow_mixed_backfill=True,
        )
    displayed_rows = ordered_event_rows((*featured_rows, *more_rows), mode=sort_mode,
        event_key=lambda candidate: candidate.fixture_id, starts_at=lambda candidate: candidate.kickoff,
        probability=lambda candidate: candidate.probability)
    if event_leads:
        lead_by_fixture = {row.fixture_id: row for row in event_leads}
        groups = []
        for label, rows in group_consumer_markets_by_fixture(displayed_rows):
            lead = lead_by_fixture.get(rows[0].fixture_id)
            if lead is not None:
                rows = ([row for row in rows if row.candidate_id == lead.candidate_id]
                        + [row for row in rows if row.candidate_id != lead.candidate_id])
            groups.append((lead or rows[0], rows))
        groups = ordered_event_rows(groups, mode=sort_mode,
            event_key=lambda group: group[0].fixture_id, starts_at=lambda group: group[0].kickoff,
            probability=lambda group: group[0].probability)
        displayed_rows = [row for _lead, rows in groups for row in rows]
    if not displayed_rows:
        if stored_count and (search_filters.probability_active
                             or search_filters.quote_active
                             or search_filters.market_kind is not None):
            st.info("Keine gespeicherte Auswahl passt zu diesen Filtern. Filter erweitern.")
        else:
            _render_consumer_no_tip(snapshot, day_label=result_day)
    else:
        if not featured_rows:
            st.info(
                "Aktuell gibt es keine nützliche Hauptauswahl. Breite "
                "Basisprognosen und weitere miteinander vereinbare "
                "Auswahlen stehen unten."
            )
        shown_form_fixtures = set()
        def render_rows(rows, *, start_index: int) -> None:
            candidates = [_strict_market_candidate(candidate) for candidate in rows]
            for offset, (candidate, raw_candidate) in enumerate(
                zip(candidates, rows),
            ):
                index = start_index + offset
                lead = next((row for row in event_leads if row.fixture_id == raw_candidate.fixture_id), None)
                if lead is not None and raw_candidate.candidate_id != lead.candidate_id and (
                    offset == 0 or rows[offset - 1].candidate_id == lead.candidate_id
                ):
                    st.markdown('### Weitere Märkte')
                st.caption(f"Auswahl {index}")
                render_model_selection(candidate, presentation="fixture_first",
                    reference_quote=reference_quotes.get(raw_candidate.candidate_id),
                    reference_binding_candidate=raw_candidate, now=price_now)
                if not floor_only_pricing():
                    # Owner 23.10.2026: the floor policy names no bookmaker quote.
                    observed = _manual_observed_quote(raw_candidate, reference_quotes, now=price_now)
                    quote_value = max(point.odds for point in observed.points) if observed else None
                    st.caption(f"Quote {quote_value:.2f}" if quote_value is not None else "Quote —")
                from football_customer_facts import manual_football_customer_analysis
                from forecast_compact import CompactAnalysis, Fact, render_compact_analysis_html
                from forecast_analysis import format_model_clock
                recent = snapshot.get('football_recent_results')
                recent = recent if isinstance(recent, dict) else {}
                customer = manual_football_customer_analysis(raw_candidate,
                    recent_results=recent.get(str(raw_candidate.fixture_id)),
                    model_clock=snapshot.get('scanned_at'), now=price_now)
                if customer:
                    from sports_form import manual_football_forms
                    forms = manual_football_forms(raw_candidate, recent.get(str(raw_candidate.fixture_id)),
                        model_clock=snapshot.get('scanned_at'))
                    fact_details = dict(customer.fact_details)
                    counter = ((Fact('Gegenargument', 'Spielvergleich', (customer.counter_evidence,)),)
                               if customer.counter_evidence else ())
                    compact = CompactAnalysis(customer.summary,
                        (Fact('Gegenrisiko', customer.counter_risk),) + counter
                        + tuple(Fact(label, value, fact_details.get(label, ()))
                                for label, value in customer.facts),
                        (), (customer.counterargument, *customer.details),
                        format_model_clock(snapshot.get('scanned_at')), forms, football_goal_history=True)
                    st.markdown(render_compact_analysis_html(compact,
                        instance_key=raw_candidate.candidate_id,
                        show_form=raw_candidate.fixture_id not in shown_form_fixtures), unsafe_allow_html=True)
                    if forms:
                        shown_form_fixtures.add(raw_candidate.fixture_id)
                with st.popover("Kontextdaten"):
                    st.caption(candidate_context_summary(raw_candidate))
                if offset < len(candidates) - 1:
                    st.divider()

        next_index = 1
        featured_ids = {candidate.candidate_id for candidate in featured_rows}
        for event_label, event_rows in group_consumer_markets_by_fixture(displayed_rows):
            with st.expander(event_label,
                expanded=any(candidate.candidate_id in featured_ids for candidate in event_rows)):
                render_rows(event_rows, start_index=next_index)
            next_index += len(event_rows)


__all__ = [
    "FOOTBALL_MARKET_SCOPES",
    "_api_football_items",
    "_market_scope_signature",
    "_market_result_day_label",
    "create_alternative_markets_tab_extended",
]
