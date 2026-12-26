"""One football live allowance even across workers, key rotation and UTC rollover."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

import api_budget


NOW = datetime(2026, 12, 26, 0, 0, 12, tzinfo=timezone.utc)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    path = tmp_path / "budget.db"
    monkeypatch.setenv("BETBOY_API_BUDGET_DB", str(path))
    return api_budget.APIBudgetGovernor(path)


def test_foreground_and_background_compete_for_last_call_even_after_key_rotation(ledger):
    ledger.reserve(api_key="old", endpoint="live-ticker:details", priority="background", cost=499, now=NOW)

    def reserve(label):
        governor = api_budget.APIBudgetGovernor(ledger.db_path)
        try:
            governor.reserve(api_key=label, endpoint=f"live-ticker:{label}", priority="critical", now=NOW)
        except api_budget.APIBudgetExceeded as error:
            return error.reason
        return "reserved"

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(reserve, ("discover", "background"))) == ["reserved", "ticker_limit"]
    assert api_budget.live_ticker_activity(NOW) == (500, NOW)


def test_activity_counts_failed_and_pending_not_blocked_or_unrelated_requests(ledger):
    before_midnight = NOW - timedelta(seconds=30)
    ledger.reserve(api_key="k", endpoint="live-ticker:discover", priority="background", now=before_midnight)
    background = dict(api_key="k", endpoint="live-ticker:background", priority="background", now=NOW)
    failed = ledger.reserve(**background)
    ledger.complete(failed, error="timeout", now=NOW)
    ledger.reserve(**background, cost=499)
    with pytest.raises(api_budget.APIBudgetExceeded):
        ledger.reserve(**{**background, "endpoint": "live-ticker:details"})
    ledger.reserve(**{**background, "endpoint": "fixtures"})
    ledger.reserve(**{**background, "endpoint": "live-ticker:details", "provider": "other"})
    assert api_budget.live_ticker_activity(NOW) == (500, before_midnight)
    assert api_budget.live_ticker_activity(NOW + timedelta(days=1)) == (0, before_midnight)


def test_activity_does_not_initialize_a_missing_ledger(tmp_path, monkeypatch):
    path = tmp_path / "missing.db"
    monkeypatch.setenv("BETBOY_API_BUDGET_DB", str(path))
    with pytest.raises(api_budget.APIBudgetUnavailable):
        api_budget.live_ticker_activity(NOW)
    assert not path.exists()
