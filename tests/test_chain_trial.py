from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

import chain_trial as trial


def slip():
    return dict(bookmaker_id="A", legs=[
        dict(event_key=str(i), probability=p, starts_at=f"2027-01-02T{hour}:00:00+00:00",
             offers={"A": {"odds": price}})
        for i, (hour, p, price) in enumerate([(14, .85, 1.5), (12, .8, 1.8), (14, .75, 2), (11, .7, 3)])
    ])


def test_first_three_only_then_order_by_kickoff_and_four_by_model():
    # A loss first stops the 3. On the 4, the 0.5 left after step 2
    # earns 1.0 then 3.0. Singles use 1/3 or 1/4 of the same one unit.
    assert trial.returns_for_day(slip(), ["WIN", "LOSS", "WIN", "WIN"]) == {
        "chain3_kickoff": -1, "chain4_model": 2, "singles3": Decimal(".5") / 3,
        "singles4": Decimal(".625"), "accumulator4": -1,
    }


def test_tied_kickoff_uses_model_order_and_fixed_maximum_stake():
    got = trial.returns_for_day(slip(), ["LOSS", "WIN", "WIN", "WIN"])
    assert got["chain4_model"] == -1
    assert got["chain3_kickoff"] == Decimal(".6")
    wins = trial.returns_for_day(slip(), ["WIN"] * 4)
    assert wins["chain4_model"] == Decimal("4.3")
    assert wins["accumulator4"] == Decimal("15.2")
    assert wins["chain3_kickoff"] == Decimal("2.3")


@pytest.mark.parametrize("outcome", ["VOID", "UNRESOLVED", None])
def test_no_partial_day_even_if_an_early_loss_decides_the_chain(outcome):
    with pytest.raises(ValueError):
        trial.returns_for_day(slip(), ["LOSS", "WIN", "WIN", outcome])


def test_loss_runs_use_net_not_missed_legs_and_zero_breaks_sequence():
    assert trial.summarize([])["roi"] is None
    stats = trial.summarize([Decimal(x) for x in ("-1", "-0.5", "0", "-0.2", "1", "-0.2")])
    assert stats["n"] == 6 and stats["loss_days"] == 4
    assert stats["current_loss_streak"] == 1 and stats["max_loss_streak"] == 2
    assert stats["wipeouts"] == 1
    assert stats["roi"] == -.15 and stats["net_units"] == -.9
    assert stats["max_drawdown_units"] == 1.7
