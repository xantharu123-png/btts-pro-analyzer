"""Paired paper-only comparison of prospective default leads. No provider I/O."""
from datetime import datetime
from decimal import Decimal
from math import prod

STRATEGIES = ("chain3_kickoff", "singles3", "chain4_model", "singles4", "accumulator4")
ONE = Decimal(1)


def _rank(leg):
    return -leg["probability"], datetime.fromisoformat(leg["starts_at"]), leg["event_key"]


def _chain(payouts):
    balance = ONE
    for payout in payouts:
        balance += min(balance, ONE) * (payout - ONE)
        if not balance:
            break
    return balance - ONE


def returns_for_day(slip, outcomes):
    """Net units on the same four selections; chronological order only after truncation."""
    if len(slip["legs"]) != 4 or len(outcomes) != 4 or not all(x in ("WIN", "LOSS") for x in outcomes):
        raise ValueError("four verified decisions required")
    pairs = sorted(zip(slip["legs"], outcomes), key=lambda pair: _rank(pair[0]))
    payouts = [Decimal(str(leg["offers"][slip["bookmaker_id"]]["odds"])) if result == "WIN" else Decimal(0)
               for leg, result in pairs]
    first = sorted(range(3), key=lambda i: _rank(pairs[i][0])[1])
    return dict(chain3_kickoff=_chain(payouts[i] for i in first), chain4_model=_chain(payouts),
                singles3=(sum(payouts[:3]) - 3) / 3, singles4=(sum(payouts) - 4) / 4,
                accumulator4=prod(payouts) - ONE)


def summarize(days):
    """Chronological settled net returns, not individual legs or staked turnover."""
    net = peak = drawdown = Decimal(0)
    streak = longest = losses = wipeouts = 0
    for value in days:
        net += value
        peak = max(peak, net)
        drawdown = max(drawdown, peak - net)
        losses += value < 0
        wipeouts += value == -1
        streak = streak + 1 if value < 0 else 0
        longest = max(longest, streak)
    n = len(days)
    return dict(n=n, roi=float(net / n) if n else None, net_units=float(net), loss_days=losses,
                wipeouts=wipeouts, max_drawdown_units=float(drawdown),
                current_loss_streak=streak, max_loss_streak=longest)
