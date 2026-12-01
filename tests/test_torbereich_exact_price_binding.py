"""A Torbereich must not borrow price evidence from another fixture revision."""

from dataclasses import replace
from datetime import datetime, timezone

import pytest

import market_consensus as mc
from tests.test_price_floor_policy import _line_row, _range_row
from wettfinder_automation import _attach_floor_price_bounds


pytestmark = pytest.mark.price_policy("floor")
NOW = datetime(2030, 1, 1, 11, tzinfo=timezone.utc)


def _range_and_lines():
    ids = {"home_id": 91, "away_id": 92}
    row = {**_range_row(9, "TOTAL_RANGE_1_3", probability=.72), **ids}
    lower = {**_line_row(9, "TOTAL_OVER_0_5", over=(1.35,) * 3, under=(3.3,) * 3), **ids}
    upper = {**_line_row(9, "TOTAL_OVER_3_5", over=(3.2,) * 3, under=(1.35,) * 3), **ids}
    return row, lower, upper


@pytest.mark.parametrize("changed", [
    {"scheduled_start": "2030-01-02T15:00:00+00:00"},
    {"home_id": 92, "away_id": 91},
    {"away_id": None},
])
def test_torbereich_does_not_borrow_sibling_prices_from_old_fixture_revision(changed):
    row, lower, upper = _range_and_lines()
    row.update(changed)

    _attach_floor_price_bounds([row, lower, upper], now=NOW)

    assert "reference_price_bound" not in row
    assert mc.wettfinder_reference_price_status(None, None, candidate=row, now=NOW).code == "BELOW_FLOOR"


@pytest.mark.parametrize("change", [
    {"scheduled_start": "2030-01-01T18:00:00+00:00"},
    {"fixture_id": 10}, {"home_id": 92, "away_id": 91},
])
def test_retained_bound_is_only_eligible_for_exact_fixture_and_ordered_teams(change):
    row, lower, upper = _range_and_lines()
    _attach_floor_price_bounds([row, lower, upper], now=NOW)
    assert mc.wettfinder_reference_price_status(None, None, candidate=row, now=NOW).code == "UNPRICED"

    assert mc.wettfinder_reference_price_status(None, None, candidate={**row, **change}, now=NOW).code == "BELOW_FLOOR"


def test_unbound_legacy_receipt_is_not_authority_for_a_range_price():
    row, _, _ = _range_and_lines()
    old_price_bound = {"market_key": row["market_key"], "probability": .55, "basis": "line_difference",
                       "sources": ["TOTAL_OVER_0_5", "TOTAL_OVER_3_5"], "observed_at": NOW.isoformat()}
    assert mc.valid_price_bound(old_price_bound, row["market_key"])

    assert mc.wettfinder_reference_price_status(None, None,
        candidate={**row, "reference_price_bound": old_price_bound}, now=NOW).code == "BELOW_FLOOR"


def test_sibling_offer_clock_must_match_exactly_not_just_within_quote_tolerance():
    row, lower, upper = _range_and_lines()
    quote = replace(mc.MarketConsensus.from_dict(lower["reference_quote"]),
                    scheduled_start="2030-01-01T15:03:00+00:00")
    assert mc.quote_matches_candidate(quote, lower)
    lower["reference_quote"] = quote.to_dict()

    _attach_floor_price_bounds([row, lower, upper], now=NOW)

    assert "reference_price_bound" not in row


def test_equivalent_utc_instant_keeps_exact_price_proof():
    row, lower, upper = _range_and_lines()
    row["scheduled_start"] = "2030-01-01T16:00:00+01:00"
    _attach_floor_price_bounds([row, lower, upper], now=NOW)

    assert row["reference_price_bound"]["fixture_binding"]["scheduled_start"] == "2030-01-01T15:00:00+00:00"
    assert mc.wettfinder_reference_price_status(None, None, candidate=row, now=NOW).code == "UNPRICED"
