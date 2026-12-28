"""Read-only special-market projections. One previously validated fixture per call."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from itertools import pairwise
import math


def _row(rows: list[dict]) -> dict:
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return {}
    return rows[0]


def volleyball(rows: list[dict]) -> dict[str, float]:
    """Best of five. V3 path weights account for the score before each set.

    Only v1/v2 use equal mass conditional on the final score: all sweeps and
    3:1 wins include a pair. Of six paths per 3:2 outcome only WLWLW lacks
    a winning pair, while three contain a losing pair.
    """
    from volleyball_daily import VolleyballCard
    from volleyball_model import Forecast, Game, calibrate_sets, scorelines, set_markets
    from volleyball_quality import HybridForecast, hybrid_paths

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
    paths = None
    if isinstance(fit, HybridForecast):
        try:
            paths = hybrid_paths(fit)
        except ValueError:
            return {}
    else:
        raw = replace(fit, scorelines=scorelines(p), markets=set_markets(p))
        if fit != raw and fit != calibrate_sets(raw):
            return {}
    result = {}
    for side, home in (("HOME", True), ("AWAY", False)):
        def weight(won, lost):
            return scores[won, lost] if home else scores[lost, won]

        result[f"WIN_DROP_SET_{side}"] = weight(3, 1) + weight(3, 2)
        if paths is not None:
            result[f"SET_STREAK2_{side}"] = math.fsum(
                mass for path, mass in paths.items() if (home, home) in pairwise(path))
        else:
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
