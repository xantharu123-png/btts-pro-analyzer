"""On-demand, read-only follow-up; no scheduler, providers, or model switches.

python -m scripts.market_followup DIRECTORY 2026-11-28 2026-12-27
The date range applies to football/volleyball. Handball and NHL comparisons
retain their own prospective windows; they are not a 30-day P&L.
"""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo


MARKETS = {"DC_12": "12", "AWAY_UNDER_1_5": "Unter 1.5"}
DECIDED = {"WIN", "LOSS"}
REVISION = ("event_key", "modeled_at", "input_cutoff_at", "model_version", "policy_version")


def windows(first, last):
    while first <= last:
        end = min(first + timedelta(days=3), last)
        yield first, end
        first = end + timedelta(days=1)


def _summary(rows):
    settled = [r for r in rows if r["status"] in DECIDED]
    return dict(wins=sum(r["status"] == "WIN" for r in settled), decided=len(settled),
                other=len(rows)-len(settled),
                expected=round(sum(r["probability"] for r in settled), 3),
                fresh=sum(r["quote_status"] == "fresh" for r in settled))


def football_comparison(primary, available):
    """Compare alternatives with actual first leads, not retrospective maxima."""
    leads = {r["event_key"]: r for r in primary}
    if len(leads) != len(primary):
        raise ValueError("duplicate main event")
    membership = {(r["publication_id"], r["event_key"], r["forecast_id"])
                  for r in available if r["forecast_id"] and r["status"] in DECIDED}
    result = {}
    for key, selection in MARKETS.items():
        main = [r for r in primary if r["market_key"] == key]
        rows = [r for r in available if r["market_key"] == key]
        if len({r["event_key"] for r in rows}) != len(rows):
            raise ValueError("duplicate market event")
        if any(r["selection"] != selection for r in main + rows):
            raise ValueError("market/selection mismatch")
        pairs = []
        for row in rows:
            lead = leads.get(row["event_key"])
            if (row["status"] in DECIDED and lead and lead["status"] in DECIDED
                    and row["forecast_id"] and lead["market_key"] != key
                    and (row["publication_id"], row["event_key"], lead["forecast_id"]) in membership
                    and all(row[f] and row[f] == lead[f] for f in REVISION)):
                pairs.append((row, lead))
        result[key] = dict(primary=_summary(main), available=_summary(rows),
                           paired=len(pairs), alternative=_summary([a for a, _ in pairs]),
                           previous=_summary([b for _, b in pairs]),
                           alternative_only=sum(a["status"] == "WIN" and b["status"] == "LOSS" for a, b in pairs),
                           primary_only=sum(a["status"] == "LOSS" and b["status"] == "WIN" for a, b in pairs))
    return result


def volleyball_summary(rows):
    groups = defaultdict(list)
    for row in rows:
        kind, side, line = row["market"]
        key = kind if line is None else f"{kind}:{line}" if kind == "set_handicap" else f"{kind}:{side}:{line}"
        groups[key].append(row)

    def count(items):
        n = sum(r["result"] in ("win", "loss") for r in items)
        return dict(wins=sum(r["result"] == "win" for r in items), decided=n, other=len(items)-n)
    return {k: dict(offered=count(g), shown=count([r for r in g if r["rendered"]]))
            for k, g in groups.items()}


def price_summary(panels):
    """Aggregate disjoint days by unit stake, without mixing clock types or entry times."""
    from collections import Counter
    from math import fsum

    if not panels or any(p.get("status") != "ok" for p in panels):
        return {"status": "unavailable"}
    totals = Counter()
    for panel in panels:
        totals.update(panel["opening_reasons"])
    out = dict(status="ok", opening_reasons=dict(totals))
    for stage in ("opening_by_clock", "later_by_clock"):
        out[stage] = {}
        for key in ("provider", "retrieval_only"):
            rows = [p[stage][key] for p in panels]
            n = sum(r["priced"] for r in rows)
            profit = fsum(r["profit"] for r in rows if r["priced"])
            out[stage][key] = dict(priced=n, won=sum(r["won"] for r in rows),
                                   profit=round(profit, 6) if n else None,
                                   roi=round(profit/n, 6) if n else None)
    return out

def review(folder, first, last, cutoff):
    if (cutoff.utcoffset() is None or last < first
            or last >= cutoff.astimezone(ZoneInfo("Europe/Zurich")).date()):
        raise ValueError("completed Zurich days and an aware cutoff required")
    from consumer_tip_performance import build_consumer_tip_performance_report
    from handball_lines import read_line_comparison
    from nhl_market_review import UNDERDOG_LINES, report
    from volleyball_history import performance, set_handicap_review
    from handball_pilot import home_archive
    from wettfinder_reprice import regular_price_window

    primary, available, prices = [], [], []
    for start, end in windows(first, last):
        batch = build_consumer_tip_performance_report(
            folder/"consumer_tips.db", folder/"forecast_evidence.db", from_day=str(start),
            through_day=str(end), as_of=cutoff, surface="wettfinder_default_inventory"
        )
        prices.append(batch["price_followup"])
        batch = batch["matchday"]
        for target, field in ((primary, "first_main_card"), (available, "all_distinct_markets")):
            target.extend(r for r in batch[field]["rows"] if r["sport"] == "football")
    nhl = report(folder, cutoff)
    return dict(first=str(first), last=str(last), as_of=cutoff.isoformat(),
                football=football_comparison(primary, available),
                price_followup=price_summary(prices),
                regular_price_window=regular_price_window(folder/"consumer_tips.db", cutoff),
                handball_home=home_archive(folder, cutoff),
                volleyball_set_prices=set_handicap_review(folder/"volleyball_offers.json", first, last, cutoff),
                volleyball=volleyball_summary(performance(folder/"volleyball_offers.json", first, last, cutoff)),
                handball_season=read_line_comparison(directory=folder, as_of=cutoff),
                nhl_since_launch={k: nhl["by_pick"].get(k) for k in
                                  ("winner", *UNDERDOG_LINES, "total:under:6.5")},
                nhl_profile=nhl["underdog_profile"],
                nhl_underdog_totals=nhl["underdog_totals"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("first", type=date.fromisoformat)
    parser.add_argument("last", type=date.fromisoformat)
    parser.add_argument("--as-of", type=datetime.fromisoformat)
    args = parser.parse_args()
    print(json.dumps(review(args.folder, args.first, args.last, args.as_of or datetime.now(timezone.utc)), indent=2))
