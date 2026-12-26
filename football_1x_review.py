"""Optional 1X diagnostic on the existing regular run. Never supplies tips or requests."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import logging
import sqlite3
import sys

from football_1x_receipts import first_comparisons, qualifies
from football_form_comparison import _clock
from runtime_paths import atomic_write_text
from selection_coherence import _count_masks


_START = datetime(2026, 12, 26, 23, tzinfo=timezone.utc)  # 27 Dec in Zurich
_REASONS = {
    "Markt hat das Walk-forward-Gate nicht bestanden": "validation",
    "Saison- und Formmodell widersprechen sich": "spread",
    "Evidenzscore unter 72": "evidence",
    "Letzte Formbeobachtung ist zu alt": "form_age",
    "Gemeinsame Kalibrierung fehlgeschlagen; kohärente Rohverteilung ohne Freigabe": "calibration",
}


def _gate(candidate, accepted):
    if candidate.blocked_reasons:
        return "+".join(dict.fromkeys(_REASONS.get(r, "other_model_gate") for r in candidate.blocked_reasons))
    if accepted:
        return "accepted"
    context = candidate.context or {}
    blocked = [axis for axis in ("h2h", "injuries", "weather", "lineups", "model_transfer")
               if (context.get(axis) or {}).get("status") == "blocked"]
    if blocked:
        return "context_" + "+".join(blocked)
    return "contract" if context.get("forecast_passed") is True else "context_incomplete"


def _group(rows):
    grouped = defaultdict(list)
    for row in rows:
        if row.get("source") == "football_challenge":
            grouped[row["fixture_id"]].append(row)
    return grouped


def _revision(pair, row):
    return ((row.get("home_id"), row.get("away_id")) == (pair["home_id"], pair["away_id"])
            and row.get("model_version") == pair["model_version"]
            and _clock(row["scheduled_start"]) == _clock(pair["kickoff"]))


def _conflict(row, accepted):
    masks = _count_masks()
    domain, mask = masks["DC_1X", False]
    for other in accepted:
        if any(row.get(k) != other.get(k) for k in ("home_id", "away_id", "scheduled_start",
                "modeled_at", "input_cutoff_at", "model_version", "policy_version", "model_scope")):
            continue
        key = other["market_key"]
        if key == "RESULT_AWAY":
            return "catalogue_conflict_away"
        axis, other_mask = masks.get((key, False), (None, None))
        if axis == domain:
            mask &= other_mask
    return "catalogue_conflict" if not mask else "catalogue_missing"

def _archived(root, run_id, items):
    # Only the current run, never infer acceptance from another market or price.
    if not run_id:
        return set()
    url = (root / "forecast_evidence.db").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True, timeout=.25)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        return {fid for fid, row in items.items() if db.execute(
            "SELECT 1 FROM forecast_rows WHERE event_key=? AND market_key='DC_1X' AND selection='1X' "
            "AND run_id=? AND model_version=? AND starts_at=? AND json_extract(payload_json,'$.candidate_id')=? "
            "AND json_extract(payload_json,'$.probability')=? LIMIT 1",
            (f"football:{fid}", run_id, row["model_version"], row["scheduled_start"], row["candidate_id"],
             row["probability"])).fetchone()}


class Trace:
    def __init__(self):
        self.gates = {}

    def capture(self, candidates, accepted):
        approved = {c.fixture_id for c in accepted if c.market_key == "DC_1X"}
        for c in candidates:
            if c.market_key == "DC_1X":
                fid = c.fixture_id
                self.gates[fid] = "ambiguous" if fid in self.gates else _gate(c, fid in approved)

    def publish(self, root, now, pairs, model_rows, catalog_rows, document):
        # Independent of the application snapshots. Invoked only after the final write.
        raw, catalog, ledger = map(_group, (model_rows, catalog_rows, document["model_candidates"]))
        diagnostics, pending = {}, {}
        for pair in pairs:
            if not qualifies(pair["model_version"], pair["model_scope"], pair["with_form"], pair["without_form"]):
                continue
            fid = pair["fixture_id"]
            def matching(group):
                return [r for r in group[fid] if r["market_key"] == "DC_1X" and _revision(pair, r)
                        and abs(r["probability"] - (1-pair["with_form"][2])) < 1e-5]
            source = matching(raw)
            if fid in pending or fid in diagnostics or len(source) > 1:
                diagnostics[fid] = "ambiguous"
                pending.pop(fid, None)
            elif not source:
                why = self.gates.get(fid, "no_candidate")
                diagnostics[fid] = "context_or_transport" if why == "accepted" else why
            elif not matching(catalog):
                diagnostics[fid] = _conflict(source[0], catalog[fid])
            elif not matching(ledger):
                diagnostics[fid] = "ledger_missing"
            else:
                pending[fid] = matching(ledger)[0]

        run_id = (document.get("forecast_evidence") or {}).get("run_id")
        archived = _archived(root, run_id, pending) if pending else set()
        for fid in pending:
            diagnostics[fid] = "archived" if fid in archived else "archive_unverified"
        for fid, reason in diagnostics.items():
            if reason != "archived":
                print(json.dumps(dict(diagnostic="football_1x", fixture_id=fid, reason=reason)), file=sys.stderr)
        since = max(_START, now - timedelta(days=28))
        try:
            comparison = first_comparisons(root, since=since, until=now)
        except Exception as exc:
            logging.getLogger(__name__).warning("1X comparison unavailable: %s", type(exc).__name__)
            comparison = {"status": "unavailable"}
        result = dict(schema=1, generated_at=now.isoformat(), since=since.isoformat(),
                      diagnostics=diagnostics, comparison=comparison)
        atomic_write_text(root / "football_1x_review_latest.json",
                          json.dumps(result, sort_keys=True, allow_nan=False) + "\n")
