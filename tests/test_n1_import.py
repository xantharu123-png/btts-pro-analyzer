from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import zipfile

import pytest
from streamlit.testing.v1 import AppTest

from n1_import import (
    N1ImportError,
    N1ImportTarget,
    N1WidgetBinding,
    apply_imported_widget_value,
    match_imported_quotes,
    parse_import_snapshot,
)
from n1_import_component import extension_archive


NOW = datetime(2026, 8, 6, 18, 30, tzinfo=timezone.utc)


def test_bridge_accepts_current_streamlit_render_protocol():
    source = (
        Path(__file__).resolve().parents[1]
        / "n1_import_component"
        / "index.html"
    ).read_text(encoding="utf-8")

    assert 'event.source === window.parent && message.type === "streamlit:render"' in source


def _payload(*records, captured_at: datetime = NOW):
    return {
        "version": 1,
        "bookmaker": "N1Bet",
        "capturedAt": captured_at.isoformat(),
        "pageUrl": "https://bet.n1bet.com/sportsbook/football",
        "records": list(records),
        "diagnostics": {"pages": 1, "scannedElements": 12},
    }


def _record(
    *,
    record_id="quote-1",
    odds=2.05,
    event="France vs Spain",
    market="Both Teams To Score",
    selection="Yes",
    context="France vs Spain Both Teams To Score Yes 2.05 No 1.70",
    captured_at: datetime = NOW,
    line=None,
    live=False,
):
    return {
        "id": record_id,
        "odds": odds,
        "event": event,
        "market": market,
        "selection": selection,
        "context": context,
        "capturedAt": captured_at.isoformat(),
        "sourcePage": "https://bet.n1bet.com/sportsbook/football/event/123",
        "line": line,
        "live": live,
    }


def test_snapshot_accepts_only_valid_n1_records():
    snapshot = parse_import_snapshot(
        _payload(
            _record(),
            _record(record_id="bad", odds=1.0),
            {**_record(record_id="wrong-host"), "sourcePage": "https://example.com"},
        ),
        now=NOW,
    )
    assert len(snapshot.quotes) == 1
    assert snapshot.quotes[0].decimal_odds == 2.05
    assert snapshot.page_count == 1


def test_snapshot_rejects_wrong_bookmaker_and_future_timestamp():
    wrong = _payload(_record())
    wrong["bookmaker"] = "OtherBet"
    with pytest.raises(N1ImportError):
        parse_import_snapshot(wrong, now=NOW)

    with pytest.raises(N1ImportError):
        parse_import_snapshot(
            _payload(_record(), captured_at=NOW + timedelta(minutes=5)),
            now=NOW,
        )


def test_matches_exact_football_event_market_and_selection():
    snapshot = parse_import_snapshot(_payload(_record()), now=NOW)
    target = N1ImportTarget(
        key="fr-es-btts",
        sport="Fußball",
        event_name="Frankreich vs Spanien",
        market="Beide Teams treffen",
        selection="Ja",
        participants=("France", "Spain"),
    )
    matches = match_imported_quotes((target,), snapshot, now=NOW)
    assert matches[target.key].quote.decimal_odds == 2.05


def test_matches_tennis_winner_by_both_players_and_exact_selection():
    snapshot = parse_import_snapshot(
        _payload(
            _record(
                odds=2.60,
                event="Shang Juncheng vs Luciano Darderi",
                market="Match Winner",
                selection="Luciano Darderi",
                context="Shang Juncheng vs Luciano Darderi Match Winner Luciano Darderi 2.60",
            )
        ),
        now=NOW,
    )
    target = N1ImportTarget(
        key="tennis-darderi",
        sport="Tennis",
        event_name="Shang Juncheng vs Luciano Darderi",
        market="Match-Sieger",
        selection="Luciano Darderi",
        participants=("Shang Juncheng", "Luciano Darderi"),
    )
    assert match_imported_quotes((target,), snapshot, now=NOW)[target.key].quote.decimal_odds == 2.60


def test_total_line_must_match_exactly():
    snapshot = parse_import_snapshot(
        _payload(
            _record(
                odds=1.91,
                market="Total Goals",
                selection="Over 3.5",
                context="France vs Spain Total Goals Over 3.5 1.91",
                line=3.5,
            )
        ),
        now=NOW,
    )
    target = N1ImportTarget(
        key="total-25",
        sport="Fußball",
        event_name="France vs Spain",
        market="Gesamttore",
        selection="Über 2,5",
        participants=("France", "Spain"),
        line=2.5,
    )
    assert match_imported_quotes((target,), snapshot, now=NOW) == {}


def test_team_total_requires_the_correct_team_scope():
    snapshot = parse_import_snapshot(
        _payload(
            _record(
                odds=1.83,
                market="France Total Goals",
                selection="Over 1.5",
                context="France vs Spain France Total Goals Over 1.5 1.83",
                line=1.5,
            )
        ),
        now=NOW,
    )
    home_target = N1ImportTarget(
        key="france-total",
        sport="Fußball",
        event_name="France vs Spain",
        market="Team 1 Gesamttore",
        selection="Über 1,5",
        participants=("France", "Spain"),
        line=1.5,
    )
    away_target = N1ImportTarget(
        key="spain-total",
        sport="Fußball",
        event_name="France vs Spain",
        market="Team 2 Gesamttore",
        selection="Über 1,5",
        participants=("France", "Spain"),
        line=1.5,
    )
    matches = match_imported_quotes((home_target, away_target), snapshot, now=NOW)
    assert home_target.key in matches
    assert away_target.key not in matches


def test_combined_market_cannot_match_a_plain_total_price():
    snapshot = parse_import_snapshot(
        _payload(
            _record(
                odds=1.70,
                market="Total Goals",
                selection="Under 3.5",
                context="France vs Spain Total Goals Under 3.5 1.70",
                line=3.5,
            )
        ),
        now=NOW,
    )
    target = N1ImportTarget(
        key="combined",
        sport="Fußball",
        event_name="France vs Spain",
        market="Resultat & Gesamttore 3,5",
        selection="1X und Unter 3,5",
        participants=("France", "Spain"),
        line=3.5,
    )
    assert match_imported_quotes((target,), snapshot, now=NOW) == {}


@pytest.mark.parametrize(('market', 'selection'), [
    ('Resultat & beide Teams treffen', 'W1 und Ja'),
    ('Doppelte Chance und beide Teams treffen', '1X und Ja'),
    ('Beide Teams treffen', 'W1 und Ja'),
    ('1. Halbzeit – Beide Teams treffen', 'Ja'),
])
def test_btts_cannot_use_result_and_btts_offer(market, selection):
    target = N1ImportTarget(key='btts', sport='Fußball', event_name='France vs Spain',
        market='Beide Teams treffen', selection='Ja', participants=('France', 'Spain'))
    snapshot = parse_import_snapshot(_payload(_record(market=market, selection=selection,
        context=f'France vs Spain {market} {selection}', odds=4.50)), now=NOW)

    assert match_imported_quotes((target,), snapshot, now=NOW) == {}


def test_result_total_accepts_only_exact_compound_selection_and_decimal_line():
    target = N1ImportTarget(key='result_total', sport='Fußball', event_name='France vs Spain',
        market='Resultat & Gesamttore 3,5', selection='1X und Unter 3,5',
        participants=('France', 'Spain'), line=3.5)
    examples = [
        ('Resultat & Gesamttore 3,5', '1X und Unter 3.5', 2.16, True),
        ('Resultat & Gesamttore 3,5', 'X2 und Unter 3,5', 2.12, False),
        ('Resultat & Gesamttore 3,5', '1X oder Unter 3,5', 1.23, False),
        ('Resultat & Gesamttore 3,5', '1X und Unter 2,5', 2.85, False),
        ('1. Halbzeit: Resultat & Gesamttore 3,5', '1X und Unter 3,5', 2.40, False),
        ('Resultat & Gesamttore 3,5 inkl. Verlängerung', '1X und Unter 3,5', 2.40, False),
        ('Erste 15 Min.: Resultat & Gesamttore 3,5', '1X und Unter 3,5', 2.40, False),
        ('Resultat & Gesamttore 3,5 inklusive Verl.', '1X und Unter 3,5', 2.40, False),
        ('Resultat & Gesamttore 3', '1X und Unter 3,5', 2.40, False),
        ('Resultat & Gesamttore 3,5 (Reguläre Spielzeit)', '1X und Unter 3,5', 2.16, True),
        ('Resultat & Gesamttore (Verlängertes Intervall)', 'W1 und 1–3', 3.55, False),
        ('Gesamttore', 'Unter 3,5', 1.45, False),
    ]
    for market, selection, odds, expected in examples:
        snapshot = parse_import_snapshot(_payload(_record(market=market, selection=selection,
            context=f'France vs Spain {market} {selection}', odds=odds)), now=NOW)
        matches = match_imported_quotes((target,), snapshot, now=NOW)
        assert bool(matches) is expected, (market, selection)
        if expected:
            assert matches[target.key].quote.decimal_odds == odds


_KICKOFF = (NOW + timedelta(hours=2)).isoformat()


def _compound_matches(market, selection, *, offer_market=None, offer_selection=None,
                      event='France vs Spain', context=None, start=_KICKOFF, line=None, offer_line=None):
    target = N1ImportTarget(key='compound', sport='Fußball', event_name='France vs Spain',
        market=market, selection=selection, participants=('France', 'Spain'),
        scheduled_start=start, line=line)
    heading, label = offer_market or market, offer_selection or selection
    snapshot = parse_import_snapshot(_payload(_record(event=event, market=heading, selection=label,
        context=context if context is not None else f'{event} {_KICKOFF} {heading} {label}',
        line=offer_line, odds=2.82)), now=NOW)
    return match_imported_quotes((target,), snapshot, now=NOW)


@pytest.mark.parametrize('market,selection,offer_market,offer_selection', [
    ('Resultat & Beide Teams treffen', 'W1 und Ja', 'Resultat & beide Teams treffen', '1 und Ja'),
    ('Resultat & Beide Teams treffen', 'X und Nein', 'Resultat & beide Teams treffen (Reguläre Spielzeit)', 'X und Nein'),
    ('Resultat & Beide Teams treffen', 'X2 und Ja', 'Doppelte Chance und beide Teams treffen', 'X2 und Ja'),
    ('Resultat & Beide Teams treffen', '12 und Nein', 'Doppelte Chance und beide Teams treffen', '12 und Nein'),
    ('Resultat & Gesamttore 4,5', 'W2 und Über 4,5', 'Resultat & Gesamttore 4.5', 'W2 und Über 4.5'),
    ('Resultat & Gesamttore 2,5', 'X und Unter 2,5', 'Resultat und Gesamttore 2,5', 'X und Unter 2,5'),
    ('Resultat & Gesamttore 1,5', 'W1 und Über 1,5', 'Resultat & Gesamttore 1,5', 'W1 und Über 1,5'),
    ('Resultat & Gesamttore 2,5', '1X und Über 2,5', 'Doppelte Chance und Gesamttore 2,5', '1X und Über 2,5'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'W1 und 1–2 Tore', None, 'W1 und 1-2'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'W2 und 2–6 Tore', None, 'W2 und 2-6'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'X und 4–6 Tore', None, 'X und 4-6'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'X und genau 2 Tore', None, 'X und 2'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'X und genau 4 Tore', None, 'X und 4'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'X und genau 6 Tore', None, 'X und 6'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'W1 und 7+ Tore', None, 'W1 und Jede andere Anzahl (7+ Tore)'),
    ('Resultat & Gesamttore (Verlängertes Intervall)', 'W2 und 7+ Tore', None, 'W2 und Jede andere Anzahl (7+ Tore)'),
])
def test_n1_compound_exact_heading_outcome_and_range(market, selection, offer_market, offer_selection):
    found = _compound_matches(market, selection, offer_market=offer_market, offer_selection=offer_selection)
    assert found['compound'].quote.decimal_odds == 2.82


@pytest.mark.parametrize('override', [
    {'offer_selection': 'W1 oder Ja'}, {'offer_selection': 'W1 und Nein'}, {'offer_selection': 'X und Ja'},
    {'offer_selection': 'W1 und Ja oder X'}, {'offer_market': 'Beide Teams treffen'},
    {'offer_market': 'Doppelte Chance und beide Teams treffen'},
    {'offer_market': 'Erste Halbzeit: Resultat & beide Teams treffen'},
    {'offer_market': 'Resultat & beide Teams treffen inkl. Verlängerung'},
    {'event': 'Spain vs France'}, {'event': 'France Women vs Spain Women'}, {'event': ''}, {'start': None},
    {'context': 'France vs Spain Resultat & beide Teams treffen W1 und Ja'},
    {'context': 'France vs Spain 2026-08-06T20:31:00+00:00'},
    {'context': 'France vs Spain 2026-08-06T20:30:00'},
    {'context': f'France vs Spain {_KICKOFF} and another 2026-08-06T20:31:00+00:00'},
])
def test_new_compound_requires_exact_fixture_scope_connector_and_selection(override):
    assert _compound_matches('Resultat & beide Teams treffen', 'W1 und Ja', **override) == {}


def test_compound_accepts_equal_kickoff_in_different_timezone_and_explicit_team_separator():
    matches = _compound_matches('Resultat & beide Teams treffen', 'W1 und Ja',
        event='France – Spain', context='France – Spain 2026-08-06T22:30:00+02:00')
    assert matches['compound'].quote.decimal_odds == 2.82


def test_bound_legacy_result_total_cannot_match_reversed_teams_or_missing_clock():
    market, selection = 'Resultat & Gesamttore 3,5', '1X und Unter 3,5'
    assert _compound_matches(market, selection, event='Spain vs France') == {}
    assert _compound_matches(market, selection, context='France vs Spain') == {}
    assert _compound_matches(market, selection)['compound'].quote.decimal_odds == 2.82


@pytest.mark.parametrize('offer_market,offer_selection,offer_line', [
    ('Resultat & Gesamttore 3,5', 'W2 und Über 4,5', None),
    ('Resultat & Gesamttore 4,5', 'W2 und Über 3,5', None),
    ('Resultat & Gesamttore 4,5', 'W2 und Über 4,5', 3.5),
    ('Resultat & Gesamttore 4,5', 'W2 oder Über 4,5', None),
    ('Gesamttore 4,5', 'Über 4,5', None),
])
def test_n1_result_total_rejects_mismatched_scope_and_line(offer_market, offer_selection, offer_line):
    assert _compound_matches('Resultat & Gesamttore 4,5', 'W2 und Über 4,5',
        offer_market=offer_market, offer_selection=offer_selection, line=4.5, offer_line=offer_line) == {}


@pytest.mark.parametrize('selection,offer_selection', [
    ('X und genau 2 Tore', 'X und Jede andere Anzahl'),
    ('X und genau 2 Tore', 'X und 2–4'), ('X und 2–4 Tore', 'X und 2'),
    ('X und genau 4 Tore', 'X und 4-6'),
    ('W1 und 7+ Tore', 'W1 und Jede andere Anzahl'),
    ('W2 und 7+ Tore', 'W2 und Jede andere Anzahl (6+ Tore)'),
    ('W1 und 1–2 Tore', 'W1 und 1:2'),
    ('W1 und 1–2 Tore', 'W2 und 1-2'),
])
def test_n1_result_range_rejects_ambiguous_bucket_or_other_score_rule(selection, offer_selection):
    assert _compound_matches('Resultat & Gesamttore (Verlängertes Intervall)', selection,
        offer_selection=offer_selection) == {}


def test_live_and_stale_prices_do_not_fill_prematch_target():
    target = N1ImportTarget(
        key="prematch",
        sport="Fußball",
        event_name="France vs Spain",
        market="Beide Teams treffen",
        selection="Ja",
        participants=("France", "Spain"),
    )
    live_snapshot = parse_import_snapshot(_payload(_record(live=True)), now=NOW)
    assert match_imported_quotes((target,), live_snapshot, now=NOW) == {}

    stale_time = NOW - timedelta(minutes=11)
    stale_snapshot = parse_import_snapshot(
        _payload(_record(captured_at=stale_time), captured_at=stale_time),
        now=NOW,
    )
    assert match_imported_quotes((target,), stale_snapshot, now=NOW) == {}


def test_conflicting_equal_matches_are_rejected():
    snapshot = parse_import_snapshot(
        _payload(
            _record(record_id="a", odds=1.90),
            _record(record_id="b", odds=2.10),
        ),
        now=NOW,
    )
    target = N1ImportTarget(
        key="ambiguous",
        sport="Fußball",
        event_name="France vs Spain",
        market="Beide Teams treffen",
        selection="Ja",
        participants=("France", "Spain"),
    )
    assert match_imported_quotes((target,), snapshot, now=NOW) == {}


def test_import_never_overwrites_manual_widget_value():
    snapshot = parse_import_snapshot(_payload(_record()), now=NOW)
    target = N1ImportTarget(
        key="target",
        sport="Fußball",
        event_name="France vs Spain",
        market="Beide Teams treffen",
        selection="Ja",
        participants=("France", "Spain"),
    )
    match = match_imported_quotes((target,), snapshot, now=NOW)[target.key]
    binding = N1WidgetBinding(target, "odds", "text")
    state = {"odds": "1.88"}
    assert apply_imported_widget_value(state, binding, match) is False
    assert state["odds"] == "1.88"

    empty_state = {}
    assert apply_imported_widget_value(empty_state, binding, match) is True
    assert empty_state["odds"] == "2.05"


def test_download_archive_contains_a_valid_manifest_and_bridge_scripts():
    with zipfile.ZipFile(io.BytesIO(extension_archive())) as archive:
        names = set(archive.namelist())
    prefix = "betboy-n1bet-importer/"
    assert prefix + "manifest.json" in names
    assert prefix + "n1bet-content.js" in names
    assert prefix + "betboy-content.js" in names
    assert prefix + "background.js" in names


def _run_imported_price_card() -> None:
    from datetime import datetime, timedelta, timezone

    import n1_import_ui
    from bet_finder_ui import render_price_decision
    from multi_sport_recommendations import RecommendationCandidate

    captured_at = datetime.now(timezone.utc)
    n1_import_ui.render_bridge = lambda **_kwargs: {
        "status": "OK",
        "syncNonce": 0,
        "snapshot": {
            "version": 1,
            "bookmaker": "N1Bet",
            "capturedAt": captured_at.isoformat(),
            "pageUrl": "https://bet.n1bet.com/sportsbook/tennis",
            "records": [
                {
                    "id": "darderi",
                    "odds": 2.60,
                    "event": "Shang Juncheng vs Luciano Darderi",
                    "market": "Match Winner",
                    "selection": "Luciano Darderi",
                    "context": (
                        "Shang Juncheng vs Luciano Darderi Match Winner "
                        "Luciano Darderi 2.60"
                    ),
                    "capturedAt": captured_at.isoformat(),
                    "sourcePage": "https://bet.n1bet.com/sportsbook/tennis/event/1",
                    "live": False,
                }
            ],
        },
    }
    candidate = RecommendationCandidate(
        event_key="tennis-1",
        sport="Tennis",
        event_label="Shang Juncheng vs Luciano Darderi",
        market="Match-Sieger",
        selection="Luciano Darderi",
        line=None,
        model_probability=61.0,
        risk_adjusted_probability=56.0,
        probability_haircut=5.0,
        fair_odds=1.639,
        minimum_odds=1.84,
        model_name="Testmodell",
        expected_total=None,
        evidence=("Test",),
        blockers=(),
    )
    render_price_decision(candidate, key="imported_test")


def test_shared_tip_ui_no_longer_depends_on_browser_import():
    app = AppTest.from_function(_run_imported_price_card)
    app.run(timeout=30)
    assert len(app.exception) == 0
    assert len(app.text_input) == 0
    # Missing public prices hide the proposal; importing a browser snapshot is
    # still neither required nor used by this shared renderer.
    assert any("Keine passende Quote ab 1,20." in item.value for item in app.caption)
    assert len(app.metric) == 0
    assert all("KEINE WETTFREIGABE" not in info.value for info in app.info)
    visible_text = " ".join(
        element.value
        for collection in (app.caption, app.info, app.success, app.warning)
        for element in collection
    )
    assert "N1Bet" not in visible_text
