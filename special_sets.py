"""Read-only special-market projections. One previously validated fixture per call."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import math


def _row(rows: list[dict]) -> dict:
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return {}
    return rows[0]


def volleyball(rows: list[dict]) -> dict[str, float]:
    """Best of five. Conditional on a score, permitted paths have equal mass.

    All sweeps and 3:1 wins include a pair. Of the six paths per 3:2
    outcome only WLWLW lacks a winning pair, while three contain a losing
    pair. Keep the original v1 or calibrated v2 end-score distribution.
    """
    from volleyball_daily import VolleyballCard
    from volleyball_model import Forecast, Game, calibrate_sets, scorelines, set_markets

    card = _row(rows).get("volleyball_card")
    if (not isinstance(card, VolleyballCard) or not isinstance(card.forecast, Forecast)
            or not isinstance(card.game, Game) or card.game.status != "NS"
            or not isinstance(card.observed_at, datetime) or card.observed_at.utcoffset() is None
            or card.observed_at >= card.game.kickoff):
        return {}
    fit = card.forecast
    p, scores = fit.home_set_probability, fit.scorelines
    if (type(p) is not float or not 0 < p < 1 or not isinstance(scores, dict)
            or any(type(x) is not float or not 0 <= x <= 1 for x in scores.values())):
        return {}
    raw = replace(fit, scorelines=scorelines(p), markets=set_markets(p))
    if fit != raw and fit != calibrate_sets(raw):
        return {}
    result = {}
    for side in ("HOME", "AWAY"):
        def weight(won, lost):
            return scores[won, lost] if side == "HOME" else scores[lost, won]

        result[f"WIN_DROP_SET_{side}"] = weight(3, 1) + weight(3, 2)
        result[f"SET_STREAK2_{side}"] = math.fsum((
            weight(3, 0), weight(3, 1), 5/6 * weight(3, 2), .5 * weight(2, 3)))
    return result if all(0 <= v <= 1 for v in result.values()) else {}


def tennis(rows: list[dict]) -> dict[str, float]:
    """Display only a forecast-time ATP profile; no cache lookup in this path."""
    from tennis.double_faults import probability
    from tennis.workload import _instant

    row = _row(rows)
    ctx = row.get("context_evidence")
    cutoff, start = _instant(row.get("modeled_at")), _instant(row.get("scheduled_start"))
    if (row.get("source") not in ("tennis_shadow", "automated_wettfinder_forecast")
            or row.get("sport") != "Tennis" or row.get("market_key") != "H2H"
            or not str(row.get("competition")).startswith("ATP ")
            or not isinstance(ctx, dict) or cutoff is None or start is None or cutoff >= start
            or _instant(row.get("input_cutoff_at")) != cutoff):
        return {}
    p = probability(ctx, (row.get("competitor_a"), row.get("competitor_b")), cutoff)
    return {"BOTH_DOUBLE_FAULTS_2": p} if p is not None else {}
