"""Prospective mixed-model read-only report."""
import json
import math
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import challenge_engine as ce
import football_away_shadow as study
import football_form_comparison as form
from scripts.away_zero_study import paired_summary
from scripts.form_strength_measurement import league_losses, verdict

SIZE = 1000
GRACE = timedelta(days=7)


def unpack(row, receipts):
    fid, text, digest = row
    if study.digest(text) != digest:
        raise ValueError("damaged study record")
    data = json.loads(text)
    pair, x = data["pair"], data["x"]
    receipt = study.lookup(receipts, pair)
    if (data["version"] != study.VERSION or pair["fixture_id"] != fid
            or pair["league_id"] not in study.LEAGUES or receipt is None
            or not receipt[14] <= form._clock(data["written"]) < receipt[4]):
        raise ValueError("unbound study pair")
    kickoff = datetime.fromisoformat(receipt[4])
    day = kickoff.astimezone(study.ZONE).date()
    if (not study.START <= day <= study.END
            or datetime.fromisoformat(receipt[5]).astimezone(study.ZONE).date() != day):
        raise ValueError("non-prospective pair")
    old, new = data["base"], data["mixed"]
    keys = {s.key for s in ce.GOAL_MARKET_SPECS}
    for arm in (old, new):
        if (set(arm) != keys or any(not 0 <= p <= 1 for p in arm.values())
                or not math.isclose(math.fsum(arm[k] for k in ("RESULT_HOME", "RESULT_DRAW", "RESULT_AWAY")),
                                    1., abs_tol=1e-9)):
            raise ValueError("bad forecast")
    keep = old["RESULT_HOME"] > .5
    expected = 1 - study.zero_chance(1-old[study.TARGET], x, study.WEIGHTS)
    if (keep and old != new) or (not keep and abs(expected-new[study.TARGET]) > 1e-9):
        raise ValueError("routing mismatch")
    return kickoff, fid, receipt, old, new


def score(selected):
    by_league = defaultdict(lambda: (defaultdict(dict), defaultdict(dict)))
    pairs = []
    for start, fid, receipt, old, mixed in selected:
        goals = receipt[15:17]
        pairs.append((start.date(), old[study.TARGET], mixed[study.TARGET], int(goals[1] >= 1)))
        baseline, candidate = by_league[receipt[1]]
        for spec in ce.GOAL_MARKET_SPECS:
            y = int(ce.market_outcome(spec, *goals))
            baseline[spec.key][fid] = old[spec.key], y
            candidate[spec.key][fid] = mixed[spec.key], y
    bands = {arm: defaultdict(lambda: [0, 0., 0]) for arm in ("live", "form")}
    per = {}
    for league, arms in by_league.items():
        per[league], buckets = league_losses(*arms)
        for arm in bands:
            for band, values in buckets[arm].items():
                for i, v in enumerate(values):
                    bands[arm][band][i] += v
    return {"guest": paired_summary(pairs), "all_markets": verdict(per, bands)}


def review(root, now):
    now = datetime.fromisoformat(form._clock(now))
    db = form._path(Path(root) / study.DB)
    expired = now.astimezone(study.ZONE).date() > study.END + GRACE
    out = dict(status="insufficient" if expired else "collecting", version=study.VERSION,
               stored=0, eligible=0, required=SIZE)
    if db is None:
        return out
    with closing(form._open(db, "ro")) as records, closing(
            form._open(form._path(Path(root) / study.FORM), "ro")) as receipts:
        records.execute("BEGIN")
        receipts.execute("BEGIN")
        study.check_schema(records)
        form._check_schema(receipts)
        rows = sorted(unpack(row, receipts) for row in records.execute(
            "SELECT * FROM away_pairs LIMIT ?", (study.MAX_PAIRS+1,)))
    if len(rows) > study.MAX_PAIRS:
        raise ValueError("capacity exceeded")
    selected = []
    missing = 0
    for row in rows:
        due = row[0] + GRACE
        if due > now or len(selected) == SIZE:
            break
        observed = row[2][17]
        if observed is None or datetime.fromisoformat(observed) > due:
            missing += 1
            continue
        selected.append(row)
    n = len(selected)
    days = len({r[0].date() for r in selected})
    leagues = len({r[2][1] for r in selected})
    retained = sum(r[3]["RESULT_HOME"] > .5 for r in selected)
    out.update(stored=len(rows), eligible=n, days=days, leagues=leagues,
               retained=retained, adjusted=n-retained, missing_or_late=missing,
               linked=sum(r[2][17] is not None for r in rows))
    if n < SIZE:
        if len(rows) == study.MAX_PAIRS and rows[-1][0] + GRACE <= now:
            out["status"] = "insufficient"
        return out
    if days < 20 or leagues < 15 or retained < 200 or n-retained < 500 or n < .60*(n+missing):
        return dict(out, status="insufficient")
    metrics = score(selected)
    passed = metrics["guest"]["passed"] and metrics["all_markets"]["status"] == "passed"
    return dict(out, status="passed" if passed else "not_passed", metrics=metrics)


if __name__ == "__main__":
    from runtime_paths import RUNTIME_STATE_DIR
    print(json.dumps(review(RUNTIME_STATE_DIR, datetime.now(timezone.utc)), allow_nan=False))
