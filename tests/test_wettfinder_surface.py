from __future__ import annotations

from dataclasses import replace
import math
from datetime import datetime, timedelta, timezone
from zlib import crc32

import pytest
import wettfinder_surface as surface
from challenge_engine import MARKET_BY_KEY
from ev_signal_sources import ModelSignal
from forecast_analysis import project_football_analysis
from highlight_fixtures import football_checks
from market_consensus import (
    MarketConsensus,
    QuotePoint,
    REFERENCE_SOURCE,
    ODDS_API_REFERENCE_SOURCE,
    ESPORTS_PRICE_SOURCE,
    WETTFINDER_FETCH_MAX_AGE,
    exact_market_target,
    wettfinder_consensus,
)


NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize('value, expected', [
    (0.999999, '>99.9 %'), (0.000001, '<0.1 %'),
    (0.999, '99.9 %'), (0.001, '0.1 %'),
    (1.0, '100.0 %'), (0.0, '0.0 %'),
])
def test_probability_display_does_not_round_uncertainty_to_certainty(value, expected):
    assert surface.format_probability(value) == expected


def _signal(
    key: str = "football-main",
    *,
    sport: str = "Fussball",
    event: str = "Alpha vs Beta",
    market: str = "Doppelte Chance",
    selection: str = "1X",
    market_key: str = "DC_1X",
    stage: str = "SHADOW",
    context_complete: bool | None = True,
    statistical_release_passed: bool | None = False,
    detail: str = "Modell mit Form- und Kaderdaten",
    context_summary: str | None = "Kader geprüft",
) -> ModelSignal:
    signal = ModelSignal(
        key=key,
        label=f"{event} · {selection}",
        probability=0.68,
        probability_haircut=0.08,
        evidence_stage=stage,
        policy_version="surface-test",
        detail=detail,
        scheduled_start="2030-01-01T15:00:00+00:00",
        minimum_odds=1.70,
        source="football_challenge" if sport == "Fussball" else "tennis_shadow",
        sport=sport,
        event_label=event,
        market=market,
        selection=selection,
        market_key=market_key,
        candidate_id=f"candidate:{key}",
        # Distinct test events must not reuse the same provider fixture ID.
        fixture_id=(123 if event == "Alpha vs Beta" else 10_000 + crc32(event.encode("utf-8"))) if sport == "Fussball" else None,
        home_team="Alpha" if sport == "Fussball" else None,
        away_team="Beta" if sport == "Fussball" else None,
        context_summary=context_summary if context_complete is not None else None,
        context_complete=context_complete,
        statistical_release_passed=statistical_release_passed,
        modeled_at=NOW.isoformat(), input_cutoff_at=NOW.isoformat(),
        model_scope='same_competition', home_team_id=10 if sport == 'Fussball' else None,
        away_team_id=11 if sport == 'Fussball' else None,
        model_version='surface-model-v1',
        price_checked_at=NOW.isoformat(),
    )
    # Catalog/diversity fixtures explicitly carry current exact-bound evidence.
    # Legacy unknown-clock/evidence behavior has dedicated neutral-card tests.
    if sport == 'Fussball':
        raw = {**vars(signal), 'context': football_checks(NOW)}
        comparison = dict(schema='league-market-comparison-v1', fixture_id=signal.fixture_id,
            home_id=10, away_id=11, league_id=39, market_key=market_key,
            scheduled_start=signal.scheduled_start, prediction_version=signal.model_version,
            validation_prediction_version=signal.model_version, model_skill_supported=True,
            samples=400, successes=200, latest_kickoff=(NOW-timedelta(days=1)).isoformat(),
            probabilities=[.68, .63, .78])
        return replace(signal, analysis_evidence=project_football_analysis(raw, model_basis={
            **raw, 'expected_home_goals': 1.8, 'expected_away_goals': .9,
            'venue_samples': [12, 12], 'form_samples': [6, 6], 'market_comparison': comparison}))
    signal = replace(signal, competitor_a='A', competitor_b='B', selected_competitor='A',
                     fixture_source='test', provider_event_id=key)
    if sport == 'Tennis':
        return replace(signal, context_evidence={'observed_at': NOW.isoformat(),
            'players': {'a': {'player': 'A'}, 'b': {'player': 'B'}},
            'model_inputs': {'surface': 'Clay', 'surface_in_model': True,
                'stats_through': NOW.date().isoformat(), 'stats_through_kind': 'result_date'}})
    if sport == 'E-Sport':
        return replace(signal, context_evidence={'schema': 'esports-card-basis-v1',
            'provider_event_id': key, 'competitor_a': 'A', 'competitor_b': 'B',
            'modeled_at': NOW.isoformat(), 'elo_a': 1700, 'elo_b': 1500})
    return signal


def _quote(
    signal: ModelSignal,
    odds: tuple[float, ...] = (1.76, 1.80, 1.84),
    *,
    fetched_at: datetime = NOW,
) -> MarketConsensus:
    return MarketConsensus(
        fixture_id=signal.fixture_id,
        candidate_id=signal.candidate_id or signal.key,
        market_key=signal.market_key or "DC_1X",
        bet_name="Double Chance",
        value_name="Home/Draw",
        consensus_odds=odds[len(odds) // 2],
        conservative_odds=odds[0],
        lowest_odds=odds[0],
        best_odds=odds[-1],
        bookmaker_count=len(odds),
        quoted_at=fetched_at.isoformat(),
        fetched_at=fetched_at.isoformat(),
        source=REFERENCE_SOURCE,
        points=tuple(
            QuotePoint(
                bookmaker=f"Book <{index}>",
                odds=value,
                bookmaker_id=f"api-football:{index}",
                observed_at=fetched_at.isoformat(),
            )
            for index, value in enumerate(odds, 1)
        ),
        scheduled_start=signal.scheduled_start,
        event_home=signal.home_team,
        event_away=signal.away_team,
    )


def _card(signal: ModelSignal, quote: MarketConsensus | None = None):
    return surface.build_wettfinder_card(signal, quote, now=NOW)


def _admitted_card(signal: ModelSignal):
    """Real, exact-bound quote fixture for catalog ordering/coherence tests."""
    quote = _quote(signal, (1.8,)*3)
    if signal.sport == 'Fussball':
        bet_name, value_name = exact_market_target(signal.market_key)
        quote = replace(quote, bet_name=bet_name, value_name=value_name)
    elif signal.sport == 'Tennis':
        quote = replace(quote, source=ODDS_API_REFERENCE_SOURCE, bet_name='h2h',
            value_name=signal.selected_competitor, provider_event_id=f'quote-{signal.key}',
            event_home=signal.competitor_a, event_away=signal.competitor_b,
            points=tuple(replace(point, bookmaker_id=f'odds-api:{index}')
                         for index, point in enumerate(quote.points)))
    else:
        assert signal.sport == 'E-Sport'
        signal = replace(signal, source='esports_shadow', fixture_source='pandascore', competition='CS2')
        quote = replace(quote, source=ESPORTS_PRICE_SOURCE, bet_name='Series Winner',
            value_name=signal.selected_competitor, provider_event_id=f'quote-{signal.key}',
            event_home=signal.competitor_a, event_away=signal.competitor_b,
            origin_provider=signal.fixture_source, origin_event_id=signal.provider_event_id,
            event_discipline=17, points=tuple(replace(point, bookmaker_id=f'oddspapi:{index}')
                                            for index, point in enumerate(quote.points)))
    from quote_publication import publication_allowed
    assert publication_allowed(quote, candidate=signal, now=NOW)
    return _card(signal, quote)


def _overlay(
    signal: ModelSignal,
    quote: MarketConsensus,
    *,
    status: str = "BET",
    quoted_odds: float = 1.80,
):
    current = wettfinder_consensus(quote, now=NOW)
    assert current is not None
    executable = current.executable_point
    assert executable is not None
    return surface.WettfinderReleaseOverlay(
        signal_key=signal.key,
        quote_candidate_id=quote.candidate_id,
        quote_market_key=quote.market_key,
        status=status,
        quoted_odds=quoted_odds,
        quote_source=quote.source,
        bookmaker_id=executable.bookmaker_id or "",
        observed_at=executable.observed_at or "",
    )


def _hockey_signals(*, european=False):
    from types import SimpleNamespace

    from team_sport_forecasts import team_sport_forecast_rows
    from test_team_sport_forecasts import NOW as clock, _snapshot

    if european:
        from test_api_hockey_integration import adapt_ice_hockey_research, api_event, api_history
        snapshot = adapt_ice_hockey_research(api_event(), api_history(), modeled_at=clock).snapshot
    else:
        snapshot = _snapshot("ice_hockey")
    rows = team_sport_forecast_rows(SimpleNamespace(snapshots=(snapshot,)), now=clock, target_date=clock.date())
    signals = [
        ModelSignal(event_label=row["event"], **{
            k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__
        })
        for row in rows
    ]
    return clock, signals


@pytest.mark.price_policy("floor")
@pytest.mark.parametrize("price, expected", [(None, "UNPRICED"), ("1.19", "BELOW_FLOOR"), ("1.20", "PLAYABLE")])
def test_nhl_favourite_display_distinguishes_missing_and_low_price(price, expected):
    from test_team_sport_prices import game, odds, prices

    clock, signals = _hockey_signals()
    favourite, opponent = signals
    assert favourite.probability > .70
    quote = None
    if price is not None:
        native = game("ice_hockey")
        binding = surface.wettfinder_quote_binding_candidate(favourite)
        offers = odds(native, home=price)
        # One better offer cannot override a median below the floor.
        offers[0]["bookmakers"][0]["bets"][0]["values"][0]["odd"] = "1.35"
        quote = prices.parse_game_quotes(offers, [binding], native, fetched_at=clock)[favourite.candidate_id]
    card = surface.build_wettfinder_card(favourite, quote=quote, now=clock)
    cards = [surface.build_wettfinder_card(opponent, now=clock), card]
    for sport in ("Alle", "Eishockey"):
        catalog = surface.compose_wettfinder_catalog(cards, sport_filter=sport)
        view = surface.wettfinder_overview(catalog)
        assert view.featured + view.additional == (() if price == "1.19" else (card,))
        by_market = surface.best_wettfinder_by_market(catalog)
        assert by_market.featured + by_market.additional == view.featured + view.additional
    assert card.price_code == expected
    assert card.model_probability == favourite.probability and not card.confirmed_tip
    if price is None:
        assert card.display_only and not card.can_check_manual_quote and not card.highlight_eligible
        assert card.reference_quote is None and card.observed_odds is None


@pytest.mark.price_policy("floor")
def test_no_unpriced_nhl_exception_for_european_hockey():
    clock, (favourite, _) = _hockey_signals(european=True)
    assert favourite.probability > .70
    assert surface.build_wettfinder_card(favourite, now=clock).quote_floor_excluded


@pytest.mark.price_policy("gate")
def test_unpriced_nhl_exception_does_not_relax_execution_gate():
    clock, (favourite, _) = _hockey_signals()
    assert surface.build_wettfinder_card(favourite, now=clock).quote_floor_excluded


@pytest.mark.price_policy("gate")
def test_card_maps_model_and_exact_consensus_without_changing_probabilities():
    signal = _signal()

    card = _card(signal, _quote(signal))

    assert card.event_label == "Alpha vs Beta"
    assert card.sport == "Fussball"
    assert card.scheduled_start_label == "01.01. 16:00"
    assert card.market == "Doppelte Chance"
    assert card.selection == "1X"
    assert card.model_probability == 0.68
    assert math.isclose(card.cautious_probability, 0.60)
    assert card.value_threshold == 1.70
    assert card.observed_odds == 1.80
    assert card.bookmaker == "Book <2>"
    assert card.price_code == "PLAYABLE"
    assert card.price_label == "Quote im Value-Bereich"
    assert card.price_tone == "neutral"


def test_public_quote_binding_adapter_preserves_loader_identity():
    legacy = _signal(
        context_summary="Kontext: Kontext: H2H geprüft · Aufstellungen offen"
    )
    legacy_card = _card(legacy)
    legacy_markup = surface.render_top_card_html(legacy_card)
    assert legacy_card.context_label == "H2H geprüft · Aufstellungen offen"
    assert "Kontext: Kontext:" not in legacy_markup
    for raw in (None, "Kontext ausstehend", "Kontext: ausstehend"):
        fallback_card = _card(_signal(context_summary=raw))
        fallback_markup = surface.render_top_card_html(fallback_card)
        assert fallback_card.context_label == "ausstehend"
        assert "Kontext: Kontext" not in fallback_markup

    signal = replace(
        _signal("binding"),
        candidate_id="provider-candidate",
        fixture_id=321,
        home_team="Alpha",
        away_team="Beta",
        home_team_id=3211,
        away_team_id=3212,
        quote_provider_event_id="event-77",
        competitor_a="Alpha",
        competitor_b="Beta",
        selected_competitor="Alpha",
    )

    assert surface.wettfinder_quote_binding_candidate(signal) == {
        "candidate_id": "provider-candidate",
        "market_key": signal.market_key,
        "sport": signal.sport,
        "source": signal.source,
        "fixture_id": 321,
        "scheduled_start": signal.scheduled_start,
        "selection": signal.selection,
        "home_team": "Alpha",
        "away_team": "Beta",
        "home_id": 3211,
        "away_id": 3212,
        "quote_provider_event_id": "event-77",
        "competition": None,
        "fixture_source": None,
        "provider_event_id": None,
        "competitor_a": "Alpha",
        "competitor_b": "Beta",
        "selected_competitor": "Alpha",
        # Floor stages 2 and 3 (owner 25.10.2026) read the probability and the derived bound.
        "probability": signal.probability,
        "reference_price_bound": None,
    }


def test_card_uses_precomputed_price_snapshot_at_age_boundary(monkeypatch):
    from app import _automated_signal_candidate
    from bet_finder_ui import evaluate_reference_price

    signal = _signal()
    quote = _quote(signal)
    candidate = _automated_signal_candidate(signal)
    boundary_now = NOW + WETTFINDER_FETCH_MAX_AGE
    evaluation = evaluate_reference_price(
        candidate,
        quote,
        bankroll=100.0,
        reference_binding_candidate=surface.wettfinder_quote_binding_candidate(
            signal
        ),
        now=boundary_now,
    )
    assert evaluation.status.code == "PLAYABLE"
    assert evaluation.quote is not None
    monkeypatch.setattr(
        surface,
        "wettfinder_reference_price_status",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("price status was recomputed")
        ),
    )
    monkeypatch.setattr(
        surface,
        "wettfinder_consensus",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("effective quote was recomputed")
        ),
    )

    card = surface.build_wettfinder_card(
        signal,
        quote,
        now=boundary_now,
        price_evaluation=evaluation,
    )

    assert card.price_code == evaluation.status.code
    assert card.observed_odds == evaluation.status.usable_odds
    assert card.reference_quote is evaluation.quote


def test_precomputed_price_rejects_same_key_with_different_candidate_content():
    from app import _automated_signal_candidate
    from bet_finder_ui import evaluate_reference_price

    signal = _signal(
        stage="RELEASED",
        statistical_release_passed=True,
    )
    quote = _quote(signal)
    candidate = _automated_signal_candidate(signal)
    evaluation = evaluate_reference_price(
        candidate,
        quote,
        bankroll=100.0,
        reference_binding_candidate=surface.wettfinder_quote_binding_candidate(
            signal
        ),
        now=NOW,
    )
    overlay = _overlay(signal, quote)
    assert evaluation.decision is not None
    assert evaluation.decision.status == "BET"

    for altered in (
        replace(signal, market="Manipulierter Markt"),
        replace(signal, selection="Manipulierte Auswahl"),
        replace(signal, probability=0.72),
        replace(signal, minimum_odds=1.90),
    ):
        with pytest.raises(ValueError, match="candidate"):
            surface.build_wettfinder_card(
                altered,
                quote,
                now=NOW,
                release_overlay=overlay,
                price_evaluation=evaluation,
            )


@pytest.mark.price_policy("gate")
def test_price_states_keep_last_observation_distinct_from_current_prices():
    signal = _signal()
    cases = {
        "TOO_LOW": (_quote(signal, (1.30, 1.40, 1.50)), "Unter Value", 1.50),
        "BORDERLINE": (_quote(signal, (1.50, 1.60, 1.80)), "Quote offen", 1.80),
        "THIN": (_quote(signal, (1.80, 1.82)), "Quote zu dünn", 1.82),
        "STALE": (
            replace(_quote(signal, fetched_at=NOW - timedelta(hours=2)), conservative_odds=1.78),
            "Veraltet",
            1.84,
        ),
        "UNAVAILABLE": (None, "Quote fehlt", None),
        "PLAYABLE": (_quote(signal), "Quote im Value-Bereich", 1.80),
    }

    for expected_code, (quote, label, visible_odds) in cases.items():
        card = _card(signal, quote)
        assert card.price_code == expected_code
        assert card.price_label == label
        assert card.observed_odds == visible_odds
        if expected_code == 'UNAVAILABLE':
            catalog = surface.compose_wettfinder_catalog([card])
            assert not catalog.featured and not catalog.additional


@pytest.mark.price_policy("gate")
def test_too_low_price_uses_only_the_current_consensus_points():
    signal = _signal()
    quote = _quote(signal, (1.40, 1.45, 1.50, 2.00))
    stale_point = replace(
        quote.points[-1],
        observed_at=(NOW - timedelta(hours=2)).isoformat(),
    )
    quote = replace(quote, points=(*quote.points[:-1], stale_point))

    card = _card(signal, quote)

    assert card.price_code == "TOO_LOW"
    assert card.observed_odds == 1.50
    assert card.bookmaker == "Book <3>"


def test_evidence_labels_do_not_invent_confirmation_or_context():
    released = _card(
        _signal(stage="RELEASED", statistical_release_passed=True),
        _quote(_signal(stage="RELEASED", statistical_release_passed=True)),
    )
    fully_checked = _card(_signal(context_complete=True))
    partial = _card(_signal(context_complete=False))
    research = _card(_signal(context_complete=True, stage="RESEARCH"))
    pending = _card(_signal(context_complete=None, stage="RELEASED"))

    assert released.evidence_label == "Modell geprüft"
    assert fully_checked.evidence_label == "Evidenzprüfung"
    assert partial.evidence_label == "Evidenzprüfung"
    assert research.evidence_label == "Forschungsmodell"
    assert pending.evidence_label == "Modellprüfung offen"


@pytest.mark.parametrize("stage", ("SHADOW", "RESEARCH"))
@pytest.mark.price_policy("gate")
def test_unreleased_evidence_with_playable_price_never_looks_released(stage):
    signal = _signal(stage=stage, context_complete=True)

    card = _card(signal, _quote(signal))
    markup = surface.render_top_card_html(card)

    assert card.confirmed_tip is False
    assert card.price_code == "PLAYABLE"
    assert card.price_label == "Quote im Value-Bereich"
    assert card.price_tone == "neutral"
    assert card.evidence_label != "Vollständig geprüft"
    assert "Bestätigter Tipp" not in markup
    assert ">Spielbar</span>" not in markup
    assert "Quote im Value-Bereich." in markup
    assert "freigegebener Tipp" not in markup


@pytest.mark.price_policy("gate")
def test_confirmed_tip_requires_all_four_release_and_price_conditions():
    signal = _signal(stage="RELEASED", statistical_release_passed=True)
    quote = _quote(signal)

    assert _card(signal, quote).confirmed_tip is False
    confirmed = surface.build_wettfinder_card(
        signal, quote, now=NOW, release_overlay=_overlay(signal, quote)
    )
    assert confirmed.confirmed_tip is True
    assert confirmed.evidence_label == "Modell geprüft"
    assert confirmed.price_label == "Quote im Value-Bereich"
    assert confirmed.price_tone == "neutral"
    assert surface.build_wettfinder_card(
        replace(signal, statistical_release_passed=False),
        quote,
        now=NOW,
        release_overlay=_overlay(signal, quote),
    ).confirmed_tip is False
    assert surface.build_wettfinder_card(
        signal,
        _quote(signal, (1.30, 1.40, 1.50)),
        now=NOW,
        release_overlay=_overlay(signal, quote),
    ).confirmed_tip is False


@pytest.mark.price_policy("gate")
def test_same_key_and_market_but_wrong_fixture_cannot_become_confirmed_tip():
    signal = _signal(stage="RELEASED", statistical_release_passed=True)
    quote = replace(_quote(signal), fixture_id=999)

    card = surface.build_wettfinder_card(
        signal,
        quote,
        now=NOW,
        release_overlay=_overlay(signal, quote),
    )

    assert card.price_code == "UNAVAILABLE"
    assert card.observed_odds is None
    catalog = surface.compose_wettfinder_catalog([card])
    assert not catalog.featured and not catalog.additional
    assert card.confirmed_tip is False


@pytest.mark.price_policy("gate")
def test_confirmed_tip_requires_exact_executable_offer_provenance():
    signal = _signal(stage="RELEASED", statistical_release_passed=True)
    quote = _quote(signal)
    exact = _overlay(signal, quote)

    assert surface.build_wettfinder_card(
        signal, quote, now=NOW, release_overlay=exact
    ).confirmed_tip is True

    for different_same_price_offer in (
        replace(exact, bookmaker_id="api-football:other"),
        replace(exact, observed_at="2030-01-01T12:01:00+00:00"),
        replace(exact, quote_source="other-current-source"),
    ):
        card = surface.build_wettfinder_card(
            signal,
            quote,
            now=NOW,
            release_overlay=different_same_price_offer,
        )
        assert card.price_code == "PLAYABLE"
        assert card.observed_odds == exact.quoted_odds
        assert card.confirmed_tip is False


def test_card_keeps_legacy_direct_constructor_shape():
    card = surface.WettfinderCard(
        "key",
        "Fussball",
        "01.01. 16:00",
        "Alpha vs Beta",
        "Doppelte Chance",
        "1X",
        0.68,
        0.60,
        1.70,
        None,
        None,
        "UNAVAILABLE",
        "Quote fehlt",
        "muted",
        "Teilprüfung",
        "warning",
        "Kontext",
        "Detail",
        False,
        None,
        "key",
    )

    assert card.market_key is None


@pytest.mark.price_policy("gate")
def test_html_card_and_row_escape_all_visible_provider_text_and_hide_detail():
    signal = _signal(
        event="<Alpha & Beta>",
        market='Markt <b>',
        selection='Auswahl "x"',
        detail="Detail <script>",
        context_summary="Kontext <img src=x onerror=alert(1)>",
    )
    card = _card(signal, _quote(signal))

    top = surface.render_top_card_html(card)
    row = surface.render_compact_row_html(card)
    bookmaker_markup = surface.render_top_card_html(
        _card(_signal(), _quote(_signal()))
    )

    for markup in (top, row):
        assert "<script>" not in markup
        assert "&lt;Alpha &amp; Beta&gt;" in markup
        assert "Markt &lt;b&gt;" in markup
        assert "Auswahl &quot;x&quot;" in markup
        assert "Detail &lt;script&gt;" not in markup
        assert "<button" not in markup
    assert "onerror" not in top and "onerror" not in row
    assert "Book &lt;2&gt;" in bookmaker_markup


@pytest.mark.price_policy("gate")
def test_top_card_markup_exposes_the_decision_hierarchy_in_reading_order():
    signal = _signal(
        event="Rosenborg – Viking",
        context_summary="Kontext teilweise · Aufstellungen offen",
    )
    card = _card(signal, _quote(signal))

    markup = surface.render_top_card_html(card)

    expected_fragments = (
        'class="wf-badge wf-badge-top" aria-label="Aktuelle Modell-Auswahl">MODELL-AUSWAHL</span>',
        'class="wf-badge wf-badge-price wf-price-neutral"',
        'class="wf-meta"',
        'class="wf-event"',
        'class="wf-market"',
        'class="wf-selection"',
        'class="wf-primary-probability"',
        'class="wf-analysis"',
        'class="wf-metric-grid"',
        'data-price-code="PLAYABLE"',
    )
    positions = [markup.index(fragment) for fragment in expected_fragments]
    assert positions == sorted(positions)
    assert '<article class="wf-top-card"' in markup
    assert "Modellwahrscheinlichkeit" in markup
    assert "Sicherheitswert" not in markup
    assert "keine statistisch bestätigte Mindestchance" not in markup
    assert "keine erwartete Buchmacherquote" not in markup
    assert "wf-badge-evidence" not in markup
    assert "Vorsichtige Trefferchance" not in markup
    assert "Risikopreis ab" in markup
    assert "Aktuell" in markup
    assert "Quote im Value-Bereich." in markup
    assert "freigegebener Tipp" not in markup
    assert "Modell mit Form- und Kaderdaten" not in markup


@pytest.mark.price_policy("gate")
def test_featured_and_compact_analysis_is_visible_once_and_escapes_all_copy():
    from forecast_analysis import project_football_analysis

    signal = replace(_signal(market_key="RESULT_HOME", market="Endergebnis", selection="Heimsieg"),
                     home_team='<Alpha & "home">', home_team_id=10, away_team_id=11,
                     event_label='<Alpha & "home"> vs Beta',
                     model_scope="same_competition", modeled_at="2030-01-01T10:00:00+00:00",
                     input_cutoff_at="2030-01-01T09:59:00+00:00",
                     context_summary="H2H geprüft · kein Veto · Wirkung nicht modelliert · Wetter geprüft")
    raw = vars(signal)
    signal = replace(signal, analysis_evidence=project_football_analysis(raw, model_basis={
        **raw, "expected_home_goals": 1.527, "expected_away_goals": 1.133,
        "venue_samples": [12, 12], "form_samples": [6, 6],
    }))
    card = _card(signal)
    for renderer in (surface.render_top_card_html, surface.render_compact_row_html):
        markup = renderer(card)
        assert markup.count('class="wf-analysis"') == 1
        assert markup.count('class="wf-analysis-short"') == 1
        assert 'Erwartete Tore: 1,53 : 1,13' in markup
        assert "&lt;Alpha &amp; &quot;home&quot;&gt;" in markup
        assert '<Alpha' not in markup
        assert "H2H geprüft" not in markup and "kein Veto" not in markup
        assert "Wetter geprüft" not in markup and "Wirkung nicht modelliert" not in markup
        # Only individual facts expand; the selection and short analysis stay
        # visible without opening a whole-card container.
        assert '<details class="wf-fact' in markup
        assert markup.index('class="wf-analysis-short"') < markup.index('<details')
    cards = [_card(signal, quote) for quote in (
        None, replace(_quote(signal), bet_name="Match Winner", value_name="Home"),
        replace(_quote(signal, (1.40, 1.45, 1.50)), bet_name="Match Winner", value_name="Home"),
    )]
    assert {card.analysis_basis for card in cards} == {card.analysis_basis}
    assert {card.analysis_caution for card in cards} == {card.analysis_caution}
    assert {card.price_code for card in cards} == {"UNAVAILABLE", "PLAYABLE", "TOO_LOW"}


@pytest.mark.parametrize(
    ("odds", "price_code", "expected_note"),
    (
        (
            (1.40, 1.45, 1.50),
            "TOO_LOW",
            "Quote unter Value.",
        ),
        (
            None,
            "UNAVAILABLE",
            "Quote fehlt · eigene Quote prüfen.",
        ),
    ),
)
@pytest.mark.price_policy("gate")
def test_price_note_is_short_and_keeps_forecast_separate_from_price(
    odds,
    price_code,
    expected_note,
):
    signal = _signal()
    quote = None if odds is None else _quote(signal, odds)
    card = _card(signal, quote)

    markup = surface.render_top_card_html(card)

    assert f'data-price-code="{price_code}"' in markup
    assert expected_note in markup
    assert "Mindestquote" not in markup


def test_compact_row_is_semantic_flat_and_keeps_the_same_decision_fields():
    signal = _signal(
        key="additional-row",
        event="Stabaek – Ranheim",
        market="Doppelte Chance",
        selection="1X",
    )
    card = _card(signal, _quote(signal))

    markup = surface.render_compact_row_html(card)

    assert '<article class="wf-row"' in markup
    assert 'class="wf-badge wf-badge-top"' not in markup
    assert 'class="wf-badge wf-badge-evidence' not in markup
    assert 'class="wf-badge wf-badge-price' in markup
    assert 'class="wf-row-event"' in markup
    assert 'class="wf-row-pick"' in markup
    assert markup.count('class="wf-row-value"') == 3
    assert '>Modell</span>' in markup
    assert '>Sicherheitswert</span>' not in markup
    assert '>Risikopreis ab</span>' in markup
    assert '>Aktuell</span>' in markup
    assert 'class="wf-primary-probability"' not in markup
    assert 'class="wf-metric-grid"' not in markup
    assert 'class="wf-price-note' not in markup
    assert 'class="wf-context"' not in markup
    assert "Modell mit Form- und Kaderdaten" not in markup


def test_catalog_round_robins_sports_uses_no_price_order_and_keeps_fixture_rows_adjacent():
    football_broad = _admitted_card(
        _signal(
            "football-broad",
            event="Alpha vs Beta",
            market="Team 1 Gesamttore",
            selection="Über 0.5",
            market_key="HOME_OVER_0_5",
        )
    )
    tennis = _admitted_card(
        _signal(
            "tennis-h2h",
            sport="Tennis",
            event="Alpha vs Beta",
            market="Match Winner",
            selection="Sieg Alpha",
            market_key="H2H",
        )
    )
    football_useful = _admitted_card(
        _signal(
            "football-useful",
            event="Gamma vs Delta",
            market="Doppelte Chance",
            selection="1X",
            market_key="DC_1X",
        )
    )
    same_fixture_one = _admitted_card(
        _signal(
            "same-fixture-one",
            event="Epsilon vs Zeta",
            market="Beide Teams treffen",
            selection="Ja",
            market_key="BTTS_YES",
        )
    )
    unrelated = _admitted_card(
        _signal(
            "unrelated",
            event="Eta vs Theta",
            market="Endergebnis",
            selection="Heimsieg",
            market_key="RESULT_HOME",
        )
    )
    same_fixture_two = _admitted_card(
        _signal(
            "same-fixture-two",
            event="Epsilon vs Zeta",
            market="Gesamttore",
            selection="Über 2.5",
            market_key="TOTAL_OVER_2_5",
        )
    )
    same_fixture_three = _admitted_card(
        _signal(
            "same-fixture-three",
            event="Epsilon vs Zeta",
            market="Team 1 Gesamttore",
            selection="Über 1.5",
            market_key="HOME_OVER_1_5",
        )
    )
    cards = [
        football_broad,
        football_useful,
        same_fixture_one,
        unrelated,
        same_fixture_two,
        same_fixture_three,
        tennis,
    ]

    catalog = surface.compose_wettfinder_catalog(cards, sport_filter="Alle")
    repriced = [replace(card, observed_odds=9.99) for card in cards]
    repriced_catalog = surface.compose_wettfinder_catalog(
        repriced, sport_filter="Alle"
    )

    assert len(catalog.featured) == 3
    assert {card.sport for card in catalog.featured} == {'Fussball', 'Tennis'}
    assert len({card.market_key for card in catalog.featured}) == 3
    assert [card.key for card in catalog.featured] == [
        card.key for card in repriced_catalog.featured
    ]
    assert {card.key for card in catalog.featured + catalog.additional} == {
        card.key for card in cards
    }
    assert 'football-broad' in {card.key for card in catalog.featured + catalog.additional}
    group = next(group for group in catalog.additional_groups if group.label == 'Epsilon vs Zeta')
    assert {'same-fixture-two', 'same-fixture-three'} <= {card.key for card in group.cards}
    assert tuple(card for group in catalog.additional_groups for card in group.cards) == catalog.additional


def test_repeated_broad_team_totals_stay_visible_without_monopolizing_featured_cards():
    broad = [
        _admitted_card(
            _signal(
                f"broad-{index}",
                event=f"Team {index} vs Gegner {index}",
                market="Team 1 Gesamttore",
                selection="Über 0.5",
                market_key="HOME_OVER_0_5",
            )
        )
        for index in range(1, 4)
    ]
    useful = [
        _admitted_card(
            _signal(
                "useful-result",
                event="Omega vs Sigma",
                market="Doppelte Chance",
                selection="1X",
                market_key="DC_1X",
            )
        ),
        _admitted_card(
            _signal(
                "useful-btts",
                event="Iota vs Kappa",
                market="Beide Teams treffen",
                selection="Ja",
                market_key="BTTS_YES",
            )
        ),
    ]

    catalog = surface.compose_wettfinder_catalog([*broad, *useful])

    assert {"useful-result", "useful-btts"} <= {card.key for card in catalog.featured}
    assert sum(card.market_key == 'HOME_OVER_0_5' for card in catalog.featured) == 1
    assert len(catalog.featured) == 3
    assert len(catalog.additional) == 2
    assert {card.key for card in catalog.featured + catalog.additional} == {
        'broad-1', 'broad-2', 'broad-3', 'useful-result', 'useful-btts'}


@pytest.mark.parametrize("opposite", ["RESULT_AWAY", "DC_X2"])
def test_same_event_opposition_cannot_escape_into_additional_cards(opposite):
    home = _admitted_card(replace(_signal(
        "porto-home", event="Porto vs City", market="Endergebnis",
        market_key="RESULT_HOME", selection="Heimsieg",
    ), fixture_id=1635654, probability=.46361))
    away = _admitted_card(replace(_signal(
        "porto-opposite", event="Porto vs City", market="Endergebnis",
        market_key=opposite, selection="Auswärtssieg" if opposite == "RESULT_AWAY" else "X2",
    ), fixture_id=1635654, probability=.211739))
    catalog = surface.compose_wettfinder_catalog([home, away])
    assert [card.key for card in catalog.featured + catalog.additional] == [home.key]
    assert home.model_probability == .46361
    assert away.model_probability == .211739


def test_conflicts_are_resolved_before_pagination_and_independent_of_prices():
    unrelated = [_admitted_card(replace(_signal(
        f"separate-{index}", event=f"A{index} vs B{index}",
        market="Endergebnis", market_key="RESULT_HOME", selection="Heimsieg",
    ), fixture_id=1000 + index)) for index in range(45)]
    home = _admitted_card(replace(_signal(
        "late-home", event="Porto vs City", market="Endergebnis",
        market_key="RESULT_HOME", selection="Heimsieg",
    ), fixture_id=1635654))
    away = _admitted_card(replace(_signal(
        "late-away", event="Porto vs City", market="Endergebnis",
        market_key="RESULT_AWAY", selection="Auswärtssieg",
    ), fixture_id=1635654))
    rows = [*unrelated[:20], home, *unrelated[20:], away]
    catalog = surface.compose_wettfinder_catalog(rows)
    visible = catalog.featured + catalog.additional
    assert home in visible and away not in visible
    assert len(visible) == 46
    repriced = surface.compose_wettfinder_catalog([
        replace(row, observed_odds=99.0 if row.key == away.key else None,
                price_code="PLAYABLE" if row.key == away.key else "UNAVAILABLE")
        for row in rows
    ])
    assert [row.key for row in repriced.featured + repriced.additional] == [row.key for row in visible]
    assert len(rows) == 47  # Presentation never deletes a stored model row.


def test_compatible_cross_market_forecasts_stay_visible_but_collective_conflicts_do_not():
    def outcome(key):
        return _admitted_card(replace(_signal(
            key, market="Auswahl", market_key=key, selection=MARKET_BY_KEY[key].selection,
        ), fixture_id=1635654))
    btts, home_under, total_over = map(outcome, ["BTTS_YES", "HOME_UNDER_1_5", "TOTAL_OVER_2_5"])
    away_under = outcome("AWAY_UNDER_1_5")
    # Each pair can win, but both teams exactly one goal cannot also total >2.5.
    catalog = surface.compose_wettfinder_catalog([btts, home_under, total_over, away_under])
    visible = catalog.featured + catalog.additional
    assert len(visible) == 3
    # Canonical order replaces source-order anchoring; either coherent scenario
    # is valid, but the four collectively impossible predicates are not.
    assert {card.key for card in visible} == {away_under.key, btts.key, home_under.key}


def test_event_identity_is_native_and_does_not_merge_same_named_distinct_fixtures():
    first_signal = replace(_signal(
        "first-event", event="Same Name vs Same Opponent", market="Endergebnis",
        market_key="RESULT_HOME", selection="Heimsieg",
    ), fixture_id=101)
    separate_signal = replace(first_signal, key="second-event", candidate_id="second-event",
                              fixture_id=102, market_key="RESULT_AWAY", selection="Auswärtssieg")
    renamed_same_event = replace(first_signal, key="renamed-event", candidate_id="renamed-event",
                                 event_label="Changed display spelling", market_key="RESULT_AWAY", selection="Auswärtssieg")
    cards = [_admitted_card(signal) for signal in (first_signal, separate_signal, renamed_same_event)]
    catalog = surface.compose_wettfinder_catalog(cards)
    assert {card.key for card in catalog.featured + catalog.additional} == {"first-event", "second-event"}


def test_card_keeps_native_team_roles_when_display_names_change():
    first = replace(_signal(
        "team-over", market="Team 1 Gesamttore", market_key="HOME_OVER_1_5", selection="Über 1.5",
    ), fixture_id=1635654, home_team_id=1, away_team_id=2, home_team="Alpha", away_team="Zulu")
    renamed = replace(first, key="team-under", candidate_id="team-under", market_key="HOME_UNDER_1_5",
                      selection="Unter 1.5", home_team="Zulu", away_team="Alpha")
    cards = [_admitted_card(first), _admitted_card(renamed)]
    assert [(card.home_team_id, card.away_team_id) for card in cards] == [(1, 2), (1, 2)]
    catalog = surface.compose_wettfinder_catalog(cards)
    assert [card.key for card in catalog.featured + catalog.additional] == [first.key]


def test_sixteenth_different_market_survives_repeated_markets_and_90_event_catalog():
    cards = [
        _admitted_card(_signal(
            f"basic-{index}", event=f"Home {index} vs Away {index}",
            market="Team 1 Gesamttore", selection="Über 0.5",
            market_key="HOME_OVER_0_5",
        ))
        for index in range(1, 16)
    ]
    cards.append(_admitted_card(_signal(
        "btts-at-sixteen", event="Home 16 vs Away 16",
        market="Beide Teams treffen", selection="Ja", market_key="BTTS_YES",
    )))
    cards.extend(
        _admitted_card(_signal(
            f"later-{index}", event=f"Home {index} vs Away {index}",
            market="Beide Teams treffen", selection="Ja", market_key="BTTS_YES",
        ))
        for index in range(17, 91)
    )
    catalog = surface.compose_wettfinder_catalog(cards)
    assert any(card.market_key == 'BTTS_YES' for card in catalog.featured)
    assert "btts-at-sixteen" in {card.key for card in catalog.featured + catalog.additional}
    assert len(catalog.featured) + len(catalog.additional) == 90
    assert {card.key for card in catalog.featured + catalog.additional} == {card.key for card in cards}
    repriced = surface.compose_wettfinder_catalog([
        replace(card, observed_odds=1.01 if index % 2 else None,
                quote_floor_excluded=bool(index % 2))
        for index, card in enumerate(cards)
    ])
    assert {card.key for card in repriced.featured + repriced.additional} == {
        card.key for index, card in enumerate(cards) if not index % 2
    }
    assert 'later-17' in {card.key for card in repriced.featured}


def test_production_renderer_pages_20_complete_games_without_splitting_markets(monkeypatch):
    import app
    from test_workflow_integrity import _RecordingStreamlit

    # More than two full pages, three selections in every game.
    cards = [_card(_signal(
        f'page-{game}-{key}', event=f'Home {game} vs Away {game}', market_key=key,
    )) for game in range(41) for key in ('DC_1X', 'TOTAL_OVER_2_5', 'HOME_OVER_1_5')]
    catalog = surface.WettfinderCatalog((), tuple(cards), ())
    row_by_key = {card.key: (None, card) for card in cards}
    seen, groups_per_page = [], []
    original_render = app.render_wettfinder_row_html
    def record_render(card, **kwargs):
        seen.append(card.key)
        return original_render(card, **kwargs)
    monkeypatch.setattr(app, 'render_wettfinder_row_html', record_render)
    for page in (1, 2, 3):
        recording = _RecordingStreamlit(
            session_state={'_wettfinder_pages_saved': {'wettfinder_games_page_Alle_3': page}},
        )
        monkeypatch.setattr(app, 'st', recording)
        before = len(seen)
        app._render_wettfinder_games(catalog, row_by_key, sport_filter='Alle')
        games = [key for key in recording.containers if str(key).startswith('wettfinder_game_row_')]
        groups_per_page.append(len(games))
        assert all(not expanded for _label, expanded in recording.expanders)
        assert [label for label, _ in recording.expanders if label != 'Analyse anzeigen'] == [
            'Weitere Tipps (2)'] * len(games)
        assert len(seen) - before == 3 * len(games)
        assert not recording.selectboxes
        assert recording.containers.index('wettfinder_pager_top') < recording.containers.index('wettfinder_game_grid')
        assert recording.containers.index('wettfinder_pager_bottom') > recording.containers.index(games[-1])
    assert groups_per_page == [20, 20, 1]
    assert seen == [card.key for card in cards]
    assert len(set(seen)) == 123


def test_market_key_drives_basis_treatment_for_corners_and_yellow_markets():
    basic_keys = ("HOME_CORNERS_OVER_2_5", "YELLOW_UNDER_4_5")
    basic = [
        _admitted_card(
            _signal(
                key,
                event=f"{key} Event",
                market="Nichtssagender Markttext",
                selection=MARKET_BY_KEY[key].selection,
                market_key=key,
            )
        )
        for key in basic_keys
    ]
    useful = _admitted_card(
        _signal(
            "useful-btts-market-key",
            event="Useful vs Market",
            market="Beide Teams treffen",
            selection="Ja",
            market_key="BTTS_YES",
        )
    )

    catalog = surface.compose_wettfinder_catalog([*basic, useful])

    assert useful.market_key == "BTTS_YES"
    assert [card.key for card in catalog.featured] == ["useful-btts-market-key"]
    assert {card.key for card in catalog.additional} == set(basic_keys)


def test_same_market_family_can_feature_once_per_sport():
    tennis = _admitted_card(
        _signal(
            "tennis-winner",
            sport="Tennis",
            event="Tennis A vs B",
            market="Match Winner",
            selection="Sieg A",
            market_key="H2H",
        )
    )
    esports = _admitted_card(
        _signal(
            "esports-winner",
            sport="E-Sport",
            event="E-Sport A vs B",
            market="Match Winner",
            selection="Sieg A",
            market_key="H2H",
        )
    )

    catalog = surface.compose_wettfinder_catalog(
        [tennis, esports], max_featured=2
    )

    assert {card.key for card in catalog.featured} == {"tennis-winner", "esports-winner"}
