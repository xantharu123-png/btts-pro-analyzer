"""Read-only paired study; no candidate generation, fallback or changes to the UI."""

from contextlib import ExitStack, closing
from datetime import timedelta
from pathlib import Path
import sqlite3

import consumer_tip_history as receipts
import football_form_comparison as forms
from selection_performance import _result, _verified_actual_start
from tip_publication import _clock, _matching_forecast_id


_VERSION = "challenge-engine:legacy-form-strength-joint-calibration-v1"
_SURFACES = tuple(receipts.EVENT_LEAD_SURFACES[name] for name in
                  ("wettfinder_automatic", "wettfinder_default_inventory"))


def qualifies(version, scope, active, season):
    return (version == _VERSION and scope == "same_competition" and 1-active[2] >= .70
            and active[0] > max(active[1:]) and season[0] > max(season[1:]))


def _cohort(db, since, until):
    forms._check_schema(db)
    rows = db.execute(
        "SELECT * FROM form_pairs f WHERE captured_at>=? AND recorded_at<? "
        "AND (SELECT COUNT(*) FROM form_pairs s WHERE s.fixture_id=f.fixture_id AND s.recorded_at<?)=1 "
        "ORDER BY captured_at,fixture_id LIMIT ?", (forms._clock(since), forms._clock(until),
                                                 forms._clock(until), forms.MAX_PAIRS + 1))
    for index, row in enumerate(rows):
        if index >= forms.MAX_PAIRS:
            raise ValueError("too many 1X pairs")
        forms._verify_stored_row(row)
        if qualifies(row[6], row[7], row[8:11], row[11:14]):
            yield row


def _linked(db, tip, row, stamp):
    if (tip["sport"] != "football" or tip["event_key"] != f"football:{row[0]}"
            or tip.get("fixture_id") != row[0] or tip["model_version"] != row[6]
            or (tip.get("home_team_id", tip.get("home_id")),
                tip.get("away_team_id", tip.get("away_id"))) != row[2:4]
            or forms._clock(tip["starts_at"]) != row[4] or not tip.get("modeled_at")
            or forms._clock(tip["modeled_at"]) < row[5] or not tip.get("policy_version")):
        return False
    # Hash-check the forecast, its immutable run, clocks, probability and participant roles.
    bound = _matching_forecast_id(db, tip, stamp)
    return bound is not None and tip.get("forecast_id") in (None, bound)


def _outcome(db, row, lead, dc, until):
    # Check moved kickoffs across sibling markets, scoped to this one event.
    results = db.execute("SELECT * FROM forecast_results WHERE event_key=? AND observed_at<? LIMIT 501",
                         (lead["event_key"], until.isoformat()))
    native = {"native_event": ("football", "api-football", str(row[0])), "starts_at": row[4]}
    outcome, dc_result = set(), set()
    for index, value in enumerate(results):
        item = dict(value)
        if index >= 500 or _verified_actual_start(item, until) not in (None, _clock(row[4])):
            return "invalid"
        for tip, found in ((lead, outcome), (dc, dc_result)):
            if (item["market_key"], item["selection"]) == (tip["market_key"], tip["selection"]):
                found.add(_result(item, native, until)["outcome"])
    if any(len(values) > 1 or "VOID" in values for values in (outcome, dc_result)):
        return "invalid"
    if not outcome or row[17] is None or _clock(row[17]) >= until:
        return "open"
    won = row[15] >= row[16]
    if dc_result and ("WIN" in dc_result) != won:
        return "invalid"
    return "WIN" in outcome, won


def _first(history, evidence, row, until, cache, report):
    # Same as the archive audit: first inventory-backed lead, even if that
    # inventory has no 1X. A quote-only receipt never proves the alternatives.
    records = history.execute(
        "SELECT * FROM consumer_tip_publications WHERE surface IN (?,?) "
        "AND json_extract(payload_json,'$.first_lead_event') IS NOT NULL "
        "AND json_extract(payload_json,'$.first_lead_event')=? AND first_observed_at<? "
        "ORDER BY first_observed_at LIMIT 2",
        (*_SURFACES, receipts._json(["football", f"football:{row[0]}"]), until.isoformat())).fetchall()
    if not records:
        return "no_lead"
    if len(records) > 1 and _clock(records[0][4]) == _clock(records[1][4]):
        return "invalid"
    if len(cache) >= 3:
        cache.clear()
    for index, record in enumerate(records):
        pub = receipts._validate_publication(history, record, cache)
        if not pub["complete"]:
            return "invalid"
        if pub.get("inventory_id"):
            report["earlier_inline"] += int(index > 0)
            break
    else:
        return "no_inventory"
    lead, = pub["tips"]
    stamp = _clock(pub["first_observed_at"])
    candidates = [t for t in cache[pub["inventory_id"]]["tips"]
                  if t["event_key"] == lead["event_key"] and t["market_key"] == "DC_1X"]
    if not candidates:
        return "no_offer"
    dc = candidates[0]
    same = dc["tip_id"] == lead["tip_id"]
    if (len(candidates) != 1 or dc["selection"] != "1X" or abs(dc["probability"] - (1-row[10])) >= 1e-5
            or any(dc[k] != lead[k] for k in ("policy_version", "modeled_at", "input_cutoff_at"))
            or not _linked(evidence, lead, row, stamp) or (not same and not _linked(evidence, dc, row, stamp))):
        return "invalid"
    outcome = _outcome(evidence, row, lead, dc, until)
    if isinstance(outcome, str):
        return outcome
    current, proposed = outcome
    report["same"] += int(same)
    report["lead_wins"] += int(current)
    report["one_x_wins"] += int(proposed)
    report["only_lead"] += int(current and not proposed)
    report["only_one_x"] += int(proposed and not current)
    return "settled"


def first_comparisons(root, *, since, until):
    """Measure form pairs first captured in [since, until); outcomes strictly before until.

    Counts are per fixture. Only settled pairs enter the hit counts and 'same'.
    Errors in archive integrity propagate; they must never stand for losses.
    """
    since, until = _clock(since), _clock(until)
    if not since < until <= since + timedelta(days=31):
        raise ValueError("expected a positive study window of at most 31 days")
    result = dict(status="missing", eligible=0, no_lead=0, no_inventory=0, earlier_inline=0,
                  no_offer=0, invalid=0,
                  compared=0, open=0, settled=0, same=0, lead_wins=0, one_x_wins=0,
                  only_lead=0, only_one_x=0)
    with ExitStack() as stack:
        def reader(name):
            path = Path(root, name).resolve()
            db = stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=.25)))
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return db

        path = forms._path(Path(root, "football_form_comparison.db"))
        if path is None or not all(Path(root, n).is_file() for n in ("consumer_tips.db", "forecast_evidence.db")):
            return result
        db = stack.enter_context(closing(forms._open(path, "ro", timeout=.25)))
        db.execute("BEGIN")
        history = reader("consumer_tips.db")
        evidence = reader("forecast_evidence.db")
        evidence.row_factory = sqlite3.Row
        receipts._validate_schema(history)
        cache = {}
        for pair in _cohort(db, since, until):
            result["eligible"] += 1
            result[_first(history, evidence, pair, until, cache, result)] += 1
        result.update(status="ok", compared=result["open"]+result["settled"])
        return result
