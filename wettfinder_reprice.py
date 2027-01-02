"""First fresh *later* public offer, independent of opening, CLV and ranking."""
from collections import Counter
from datetime import timedelta
from math import fsum
from pathlib import Path
import sqlite3

from consumer_tip_history import (
    _utc, normalize_publication_tip, read_tip_publications, record_tip_publication,
)
from market_consensus import SCHEDULED_PRICE_MIN_GAP, WETTFINDER_FETCH_MAX_AGE, WETTFINDER_QUOTE_MAX_AGE


SURFACE = "wettfinder_regular_price_v1"
DB = "wettfinder_regular_price.db"


def reason(quote, captured_at, status):
    if status != "stale":
        return status
    try:
        fetch = captured_at - _utc(quote["fetched_at"]) > WETTFINDER_FETCH_MAX_AGE
        source = captured_at - _utc(quote["observed_at"]) > WETTFINDER_QUOTE_MAX_AGE
    except (KeyError, ValueError, TypeError, OverflowError):
        return "stale_unknown"
    if fetch and source:
        return "stale_both"
    return "stale_source" if source else "stale_fetch" if fetch else "stale_unknown"


def capture(signals, now, history_path, evidence_path):
    """Use the worker's already assembled cards. No request, no new prediction."""
    from consumer_tip_performance import _published_quote
    from tip_publication import bind_forecast_ids, compact_signal_row

    counts = Counter()
    offers = []
    for signal in signals:
        try:
            row = compact_signal_row(signal)
            tip = normalize_publication_tip(row, as_of=now)
            status, _ = _published_quote(tip, now, _utc(tip["starts_at"]))
            counts[reason(tip["quote"], now, status)] += 1
            if status == "fresh" and tip.get("modeled_at") and (
                _utc(tip["modeled_at"]) <= _utc(tip["quote"]["fetched_at"])
            ):
                offers.append(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            counts["invalid_row"] += 1
    bound = bind_forecast_ids(offers, as_of=now, db_path=evidence_path)
    rows = [r for r in bound if r.get("forecast_id")]
    info = dict(reasons=dict(counts), unbound=len(bound)-len(rows), stored=0)
    if not rows:
        return dict(info, status="no_eligible_offers")
    receipt = record_tip_publication(
        Path(history_path).with_name(DB), surface=SURFACE, rows=rows, as_of=now
    )
    if receipt["status"] == "recorded":
        info["stored"] = receipt["recorded_tips"]
    return dict(info, status=receipt["status"])


def regular_price_window(history_path, cutoff):
    """Report recent verified offers, without extending freshness or changing ROI."""
    from consumer_tip_performance import _published_quote

    cutoff = _utc(cutoff)
    lower = cutoff - SCHEDULED_PRICE_MIN_GAP
    latest = {}
    for publication in read_tip_publications(
        Path(history_path).with_name(DB), surface=SURFACE, since=lower, until=cutoff + timedelta(microseconds=1)
    ):
        captured = _utc(publication["first_observed_at"])
        for tip in publication["tips"]:
            fid = tip.get("forecast_id")
            start = _utc(tip["starts_at"])
            if not fid or start <= cutoff or not tip.get("modeled_at"):
                continue
            if _published_quote(tip, captured, start)[0] != "fresh":
                continue
            fetched = _utc(tip["quote"]["fetched_at"])
            if fetched < max(lower, _utc(tip["modeled_at"])) or (fid in latest and latest[fid][0] >= fetched):
                continue
            current = _published_quote(tip, cutoff, start)[0] == "fresh"
            latest[fid] = (fetched, tip["sport"], tip["market_key"], current)
    counts = Counter((sport, market, current) for _, sport, market, current in latest.values())
    fresh = sum(current for _, _, _, current in latest.values())
    return dict(fresh_now=fresh, last_verified_only=len(latest)-fresh,
                by_market=[dict(sport=s, market_key=m, clock=price_clock(s), fresh_now=counts[s, m, True],
                                last_verified_only=counts[s, m, False])
                           for s, m in sorted({key[:2] for key in counts})])


def first_offers(history_path, lower, cutoff):
    """Chronological, hash-verified receipts. Bind to the same immutable model."""
    from consumer_tip_performance import _published_quote

    offers = {}
    for publication in read_tip_publications(
        Path(history_path).with_name(DB), surface=SURFACE, since=lower, until=cutoff
    ):
        captured = _utc(publication["first_observed_at"])
        for tip in publication["tips"]:
            fid = tip.get("forecast_id")
            if not fid or fid in offers:
                continue
            status, odds = _published_quote(tip, captured, _utc(tip["starts_at"]))
            if status == "fresh":
                offers[fid] = (tip, captured, odds)
    return offers


def same_decision(tip, other):
    # No cross-revision borrowing. Quote/provider fields may be absent at opening.
    return all(tip.get(k) == other.get(k) for k in (
        "sport", "event_key", "candidate_id", "starts_at", "market_key", "selection",
        "probability", "modeled_at", "input_cutoff_at", "model_version", "policy_version",
        "fixture_id", "fixture_source", "provider_event_id", "home_id", "away_id",
        "competitor_a_id", "competitor_b_id",
    )) and (not tip.get("quote_provider_event_id") or
            tip["quote_provider_event_id"] == other.get("quote_provider_event_id"))


def price_clock(sport):
    # Team sports have a packet retrieval time, not a native bookmaker clock.
    return "provider" if sport in {"football", "tennis"} else "retrieval_only"


def _summary(pnl):
    net = fsum(pnl)
    return dict(priced=len(pnl), won=sum(x > 0 for x in pnl),
                profit=net if pnl else None, roi=net/len(pnl) if pnl else None)


def followup(history_path, joined, selections, lower, cutoff):
    rows = [s for s in selections if s["causal"] and s["outcome"] in {"WIN", "LOSS"}
            and s.get("forecast_id") in joined]
    since = min((_utc(s["first_observed_at"]) for s in rows), default=lower)
    try:
        offers = first_offers(history_path, since, cutoff)
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError, OverflowError):
        return {"status": "unavailable"}
    opening = {"provider": [], "retrieval_only": []}
    later = {"provider": [], "retrieval_only": []}
    reasons = Counter()
    for row in rows:
        fid = row["forecast_id"]
        _, tip = joined[fid]
        opened = _utc(row["first_observed_at"])
        status = row["quote_status"]
        basis = price_clock(tip["sport"])
        if status == "fresh":
            opening[basis].append(row["entry_odds"] - 1 if row["outcome"] == "WIN" else -1.)
        reasons[reason(tip["quote"], opened, status)] += 1
        if status not in {"missing", "stale"} or fid not in offers:
            continue
        other, captured, odds = offers[fid]
        if (same_decision(tip, other) and _utc(tip["starts_at"]) == _utc(row["effective_start"])
                and opened < _utc(other["quote"]["fetched_at"]) <= captured < _utc(row["effective_start"])):
            row["later_fresh_odds"] = odds
            row["later_observed_at"] = captured.isoformat()
            row["later_clock"] = basis
            later[basis].append(odds - 1 if row["outcome"] == "WIN" else -1.)
    provider = _summary(later["provider"])
    return dict(status="ok", opening_reasons=dict(reasons),
                opening_by_clock={k: _summary(v) for k, v in opening.items()},
                later_by_clock={k: _summary(v) for k, v in later.items()},
                additional_priced=provider.pop("priced"), **provider)
