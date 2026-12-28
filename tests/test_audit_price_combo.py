import pytest

from daily_accumulator_performance import build_public_combo_performance
from tests.test_daily_accumulator_performance import _fixtures, _save, NOW, AS_OF
from tests.test_tip_store import _decision


@pytest.mark.price_policy("floor")
def test_floor_does_not_claim_ev_or_staking_checks_passed():
    decision = _decision(1.20)
    assert decision.price_passed and decision.status == "BET"
    assert not decision.stake_amount and decision.metrics.risk_adjusted_expected_roi < 0
    assert "Preisgrenze" in decision.reasons[0]
    assert "Einsatz-Gates bestanden" not in decision.reasons[0]
    assert _decision(1.19).status == "NO_BET"


@pytest.mark.parametrize(("outcomes", "expected"), [
    (["LOSS", "WIN", None], "LOSS"),
    (["VOID", "LOSS", "LOSS"], "LOSS"),
    (["WIN", "WIN", "VOID"], "VOID"),
    (["WIN", "WIN", None], "PENDING"),
    (["WIN", "WIN", "WIN"], "WIN"),
])
def test_combo_result_is_independent_of_error_count(tmp_path, monkeypatch, outcomes, expected):
    ev, combos = tmp_path / "forecast.db", tmp_path / "combos.db"
    _save(combos, [_fixtures(ev, monkeypatch, outcomes)])
    report = build_public_combo_performance(combos, ev, day=NOW.date(), as_of=AS_OF)
    assert report["slips"][0]["sport_result"] == expected
    assert report["sport_results"]["decided"] == int(expected in {"WIN", "LOSS"})
    if None in outcomes or "VOID" in outcomes:
        assert report["summary"]["exactly_one_loss_slips"] == 0
