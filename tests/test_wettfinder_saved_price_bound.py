"""A recovered automatic catalog must not lose or invent range price evidence."""

from copy import deepcopy
from datetime import datetime, timezone
import json

import pytest

from ev_signal_sources import automated_wettfinder_snapshot
from forecast_analysis import project_football_analysis
from tests.test_price_floor_policy import _line_row, _range_row, _refreshed_document
from wettfinder_automation import _attach_floor_price_bounds
from wettfinder_surface import build_wettfinder_card, compose_wettfinder_catalog


pytestmark = pytest.mark.price_policy("floor")
NOW = datetime(2030, 1, 1, 11, 0, tzinfo=timezone.utc)
APPROVED_MARKET = "TOTAL_RANGE_1_3"
WITHHELD_MARKET = "AWAY_RANGE_1_4"


def _bind_model(row, **overrides):
    row = {**row, "home_id": row["fixture_id"] * 10 + 1, "away_id": row["fixture_id"] * 10 + 2,
           "modeled_at": "2030-01-01T09:59:00+00:00", "input_cutoff_at": "2030-01-01T09:58:00+00:00",
           "selection_rank": [.05, 80., .0625, -1., -8., row["conservative_probability"]], **overrides}
    row["analysis_evidence"] = project_football_analysis(row, model_basis={
        **row, "expected_home_goals": 1.8, "expected_away_goals": .9,
        "venue_samples": [12, 12], "form_samples": [6, 6],
    })
    assert row["analysis_evidence"] is not None
    return row


def _document(*, raw_changes=None, bound_changes=None, raw_only=False):
    approved = _range_row(1, APPROVED_MARKET, probability=.72)
    withheld = _range_row(2, WITHHELD_MARKET, probability=.60)
    # Bind fresh quotes to their true over/under line; do not price either range directly.
    over = _line_row(1, "TOTAL_OVER_0_5", over=(1.35,) * 3, under=(3.3,) * 3)
    under = _line_row(1, "TOTAL_UNDER_3_5", over=(3.2,) * 3, under=(1.35,) * 3)
    near_certain = _line_row(2, "AWAY_OVER_0_5", over=(1.10,) * 3, under=(7.0,) * 3)
    for row in (approved, withheld):
        row["reference_price_status"] = "UNAVAILABLE"
    ledger = [_bind_model(row) for row in (approved, withheld, over, under, near_certain)]
    _attach_floor_price_bounds(ledger, now=NOW)
    for row in ledger[:2]:
        assert row["reference_price_bound"]
    if bound_changes:
        ledger[0]["reference_price_bound"].update(bound_changes)

    raw = []
    for row in ledger:
        raw_row = {k: v for k, v in row.items() if not k.startswith("reference_")}
        changes = raw_changes if row is ledger[0] and raw_changes else {}
        raw.append(_bind_model(raw_row, status="PRICE_REQUIRED", **changes))
    if raw_only:
        raw[0]["reference_price_bound"] = ledger[0].pop("reference_price_bound")
    # This existing, supported result is only in the raw pool. Its presence after reading
    # proves the compatibility recovery path ran instead of falling back to the ledger.
    extra = _bind_model(_range_row(2, "RESULT_HOME", probability=.54), status="PRICE_REQUIRED")
    document = _refreshed_document(ledger, published=[])
    document["football"].update(discovery_model_version=raw[0]["prediction_version"], candidates=[*raw, extra])
    return document


def _read_cards(path, document):
    original = deepcopy(document)
    path.write_text(json.dumps(document), encoding="utf-8")
    snapshot = automated_wettfinder_snapshot(path, now=NOW)
    assert snapshot.status is not None
    assert not snapshot.signals
    assert document == original == json.loads(path.read_text(encoding="utf-8"))
    forecasts = {signal.market_key: signal for signal in snapshot.forecasts}
    assert "RESULT_HOME" in forecasts
    assert forecasts[APPROVED_MARKET].probability == .72
    assert forecasts[WITHHELD_MARKET].probability == .60
    assert forecasts[APPROVED_MARKET].reference_quote is None
    cards = {key: build_wettfinder_card(signal, signal.reference_quote, now=NOW) for key, signal in forecasts.items()}
    return forecasts, cards


def test_recovered_catalog_retains_both_passing_and_failing_derived_bounds(tmp_path):
    document = _document()
    forecasts, cards = _read_cards(tmp_path / "wettfinder_latest.json", document)
    assert forecasts[APPROVED_MARKET].reference_price_bound == document["model_candidates"][0]["reference_price_bound"]
    assert forecasts[WITHHELD_MARKET].reference_price_bound == document["model_candidates"][1]["reference_price_bound"]
    assert cards[APPROVED_MARKET].price_code == "UNPRICED"
    assert cards[APPROVED_MARKET].observed_odds is None
    assert not cards[APPROVED_MARKET].quote_floor_excluded
    assert cards[WITHHELD_MARKET].quote_floor_excluded
    catalog = compose_wettfinder_catalog(cards.values())
    offered = {card.market_key for card in (*catalog.featured, *catalog.additional)}
    assert APPROVED_MARKET in offered and WITHHELD_MARKET not in offered


@pytest.mark.parametrize("raw_changes", [
    {"scheduled_start": "2030-01-01T16:00:00+00:00"},
    {"home_id": 1234},
    {"away_team": "Other away team"},
    {"modeled_at": "2030-01-01T10:01:00+00:00"},
    {"selection": "1-4 Tore"},
])
def test_derived_bound_is_not_transferred_to_a_different_fixture_revision(tmp_path, raw_changes):
    forecasts, cards = _read_cards(tmp_path / "wettfinder_latest.json", _document(raw_changes=raw_changes))
    assert forecasts[APPROVED_MARKET].reference_price_bound is None
    assert cards[APPROVED_MARKET].quote_floor_excluded


@pytest.mark.parametrize("bound_changes", [
    {"market_key": "TOTAL_RANGE_1_4"},
    {"observed_at": "2030-01-01T11:00:01+00:00"},
    {"observed_at": "2029-12-31T10:00:00+00:00"},
])
def test_mismatched_or_out_of_window_derived_proof_is_not_recovered(tmp_path, bound_changes):
    forecasts, cards = _read_cards(tmp_path / "wettfinder_latest.json", _document(bound_changes=bound_changes))
    assert forecasts[APPROVED_MARKET].reference_price_bound is None
    assert cards[APPROVED_MARKET].quote_floor_excluded


def test_unvalidated_raw_row_cannot_supply_its_own_derived_price_proof(tmp_path):
    forecasts, cards = _read_cards(tmp_path / "wettfinder_latest.json", _document(raw_only=True))
    assert forecasts[APPROVED_MARKET].reference_price_bound is None
    assert cards[APPROVED_MARKET].quote_floor_excluded


def test_old_unbound_price_proof_is_ignored_without_rejecting_catalog(tmp_path):
    document = _document()
    bound = document["model_candidates"][0]["reference_price_bound"]
    assert bound.pop("fixture_binding")
    forecasts, cards = _read_cards(tmp_path / "wettfinder_latest.json", document)
    assert forecasts[APPROVED_MARKET].reference_price_bound is None
    assert cards[APPROVED_MARKET].quote_floor_excluded
