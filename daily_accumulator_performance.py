"""Read-only results of the original public Tageskombis, not actual wagers."""

from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
import re
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from daily_accumulator_receipts import (
    PUBLIC_ARM, DEFAULT_POLICY, load_daily_picks, _capture_day_matches, _leg_day_matches,
)
from selection_performance import _causal, _forecast, _payload, _result, _utc, _verified_actual_start

_ZURICH = ZoneInfo("Europe/Zurich")
_RESULT_LIMIT = 1024


def _original(slip, day, cutoff, *, policy=DEFAULT_POLICY, arm=PUBLIC_ARM):
    decision, captured = _utc(slip["decision_at"]), _utc(slip["captured_at"])
    legs, size = slip["legs"], slip["size"]
    if (slip["policy"] != policy or slip["arm"] != arm or slip["day"] != day.isoformat()
            or type(size) is not int or not 3 <= size <= 6 or not isinstance(legs, list) or len(legs) != size
            or not decision <= captured <= cutoff or not _capture_day_matches(day, policy, arm, decision, captured)):
        raise ValueError("invalid public combo receipt")
    events, identifiers = set(), set()
    for leg in legs:
        event = leg["sport"], leg["event_key"]
        identifier, starts = leg["forecast_id"], _utc(leg["starts_at"])
        if (not all(isinstance(v, str) and v for v in event + (leg["market_key"], leg["selection"], leg["model_version"]))
                or not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{64}", identifier)
                or event in events or identifier in identifiers or not captured < starts
                or not _leg_day_matches(leg, day, policy, arm, decision, starts, slip.get("bookmaker_id"))
                or type(leg["probability"]) not in (int, float) or not 0 < leg["probability"] < 1):
            raise ValueError("invalid or repeated public combo leg")
        events.add(event)
        identifiers.add(identifier)
    return decision, captured


def _read_forecast(db, leg, decision, captured):
    raw = db.execute("SELECT * FROM forecast_rows WHERE forecast_id=?", (leg["forecast_id"],)).fetchone()
    if raw is None:
        return None
    run = db.execute("SELECT * FROM forecast_runs WHERE run_id=?", (raw["run_id"],)).fetchone()
    if run is None:
        return None
    f = _forecast(dict(raw), dict(run))
    if (any(f[name] != leg[name] for name in ("event_key", "sport", "market_key", "model_version", "probability"))
            or f["selection"] != leg.get("evidence_selection", leg["selection"])
            or _utc(f["starts_at"]) != _utc(leg["starts_at"])
            or (leg.get("fixture_id") is not None and f["quote_identity"].get("fixture_id") != leg["fixture_id"])
            or _utc(f["decision_at"]) > decision or _utc(f["recorded_at"]) > captured):
        return None
    return f


def _terminal(rows, forecast, captured, cutoff, *, exact_start=False):
    if len(rows) > _RESULT_LIMIT:
        return "UNRESOLVED", "result_limit"
    sport, provider, provider_id = forecast["native_event"]
    planned = _utc(forecast["starts_at"])
    # Follow the same verified actual-start rule as the ordinary performance audit.
    clocks = ({start for row in rows if (start := _verified_actual_start(row, cutoff)) is not None}
              if sport == "football" and provider == "api-football"
              and forecast["event_key"] == f"football:{provider_id}" else set())
    if len(clocks) > 1:
        return "UNRESOLVED", "conflicting_actual_start"
    bound = dict(forecast, starts_at=next(iter(clocks), planned).isoformat())
    proof = []
    for row in rows:
        if (row["market_key"], row["selection"]) != (forecast["market_key"], forecast["selection"]):
            continue
        if sport in {"basketball", "ice_hockey"}:
            # Verify but never borrow a native final from another schedule revision.
            actual = _payload(row, "result_id").get("provenance", {}).get("actual_starts_at")
            if actual is not None and _utc(actual) != planned:
                _result(row, dict(forecast, starts_at=actual), cutoff)
                continue
        proof.append(_result(row, bound, cutoff))
    if not proof:
        return "UNRESOLVED", "no_confirmed_result"
    outcomes = {(value["outcome"], value["effective_start"]) for value in proof}
    if len(outcomes) != 1:
        return "UNRESOLVED", "conflicting_result_evidence"
    (outcome, effective), = outcomes
    if (effective <= captured or _causal(forecast, effective) is not None
            or any(_utc(value["observed_at"]) <= captured for value in proof)):
        return "UNRESOLVED", "nonprospective_leg"
    if abs(effective - planned) > timedelta(hours=12):
        return "VOID", "rescheduled_over_12_hours"
    if exact_start and effective != planned:
        return "VOID", "rescheduled_chain_leg"
    return outcome, None


def _leg_result(db, leg, decision, captured, cutoff, result_rows, *, exact_start=False):
    outcome, reason = "UNRESOLVED", "missing_forecast_database"
    if db is not None:
        try:
            forecast = _read_forecast(db, leg, decision, captured)
            if forecast is None:
                reason = "missing_or_incompatible_forecast"
            else:
                event = forecast["event_key"]
                if event not in result_rows:
                    result_rows[event] = [dict(row) for row in db.execute(
                        "SELECT * FROM forecast_results WHERE event_key=? AND observed_at<=? LIMIT ?",
                        (event, cutoff.isoformat(), _RESULT_LIMIT + 1))]
                outcome, reason = _terminal(result_rows[event], forecast, captured, cutoff, exact_start=exact_start)
        except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
            outcome, reason = "UNRESOLVED", "invalid_archived_evidence"
    return {name: leg.get(name) for name in (
        "forecast_id", "event_key", "sport", "fixture_id", "event_label", "market_key", "selection", "starts_at",
        "model_version", "probability"
    )} | dict(outcome=outcome, reason=reason)


def _evaluate(originals, db, cutoff, *, exact_start=False):
    slips, events, totals, result_rows = [], defaultdict(set), Counter(), {}
    for slip, decision, captured in originals:
        legs = [_leg_result(db, leg, decision, captured, cutoff, result_rows, exact_start=exact_start)
                for leg in slip["legs"]]
        n = Counter(leg["outcome"] for leg in legs)
        if n["WIN"] + n["LOSS"] != len(legs):
            status = "INCOMPLETE_OR_VOID"
        else:
            status = "ALL_CORRECT" if n["LOSS"] == 0 else "EXACTLY_ONE_LOSS" if n["LOSS"] == 1 else "MULTIPLE_LOSSES"
        for leg in legs:
            events[leg["sport"], leg["event_key"]].add(slip["size"])
        # Completeness governs the exact number of mistakes, not whether a full win is possible.
        result = ("LOSS" if n["LOSS"] else "PENDING" if n["UNRESOLVED"] else
                  "VOID" if n["VOID"] else "WIN")
        slips.append(dict(size=slip["size"], captured_at=captured.isoformat(), status=status, sport_result=result,
                          wins=n["WIN"], losses=n["LOSS"], voids=n["VOID"], unresolved=n["UNRESOLVED"], legs=legs))
        totals.update(n)
        totals[status] += 1
    shared = [dict(sport=sport, event_key=event, sizes=sorted(sizes)) for (sport, event), sizes in sorted(events.items())
              if len(sizes) > 1]
    summary = dict(slips=len(slips), leg_occurrences=sum(len(s["legs"]) for s in slips), wins=totals["WIN"],
        losses=totals["LOSS"], voids=totals["VOID"], unresolved=totals["UNRESOLVED"],
        all_correct_slips=totals["ALL_CORRECT"], exactly_one_loss_slips=totals["EXACTLY_ONE_LOSS"],
        multiple_losses_slips=totals["MULTIPLE_LOSSES"], incomplete_or_void_slips=totals["INCOMPLETE_OR_VOID"],
        distinct_games=len(events), shared_games=len(shared))
    results = Counter(s["sport_result"] for s in slips)
    decided = results["WIN"] + results["LOSS"]
    sport_results = dict(wins=results["WIN"], losses=results["LOSS"], pending=results["PENDING"],
                         voids=results["VOID"], decided=decided,
                         hit_rate=results["WIN"]/decided if decided else None)
    return dict(summary=summary, sport_results=sport_results, slips=slips, shared_games=shared)


def build_public_combo_performance(receipt_db, forecast_db, *, day, as_of=None):
    """Match original public slip legs to verified frozen evidence for one completed day."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    cutoff = _utc(as_of or datetime.now(timezone.utc))
    if type(day) is not date or datetime.combine(day+timedelta(days=1), time.min, _ZURICH) > cutoff:
        raise ValueError("public combo report requires one completed Zurich calendar day")
    source, evidence = Path(receipt_db), Path(forecast_db)
    originals, rejected = [], 0
    for slip in load_daily_picks(source, day=day):
        try:
            originals.append((slip, *_original(slip, day, cutoff)))
        except (KeyError, ValueError, TypeError, OverflowError):
            rejected += 1
    if evidence.is_file() and originals:
        with closing(sqlite3.connect(evidence.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            data = _evaluate(originals, db, cutoff)
    else:
        data = _evaluate(originals, None, cutoff)
    return dict(schema_version="public-daily-combo-performance-v1", matchday=day.isoformat(), as_of=cutoff.isoformat(),
                receipt_database_present=source.is_file(), evidence_database_present=evidence.is_file(),
                rejected_receipts=rejected, **data)
