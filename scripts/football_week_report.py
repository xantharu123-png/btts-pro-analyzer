"""Offline, read-only replay of the predeclared 2026 football week test."""

from collections import Counter
from contextlib import closing
from datetime import timedelta
from itertools import groupby
import json
from pathlib import Path

from context_models.dataset import _reader
from context_observations import _SELECT, _decode_receipt
import football_form_comparison as pairs
from football_week import Calendar, FEATURES, WEEK, inputs, utc
from football_week_fit import fit, compare

START = utc("2026-11-27T00:00:00Z")
SPLIT = utc("2026-12-12T00:00:00Z")
END = utc("2026-12-26T00:00:00Z")
BASIS = "challenge-engine:legacy-form-strength-joint-calibration-v1"


def load_calendar(path, start, end):
    """Bound by football key range, receipt time and actual fixture day. No full DB copies."""
    from context_models.contracts import canonical_timestamp

    calendar = Calendar()
    with _reader(Path(path).resolve()) as db:
        sql = (
            _SELECT
            + """ WHERE r.event_key >= ? AND r.event_key < ?
            AND r.kind='base_fixture' AND r.source='api-football'
            AND r.observed_at >= ? AND r.observed_at < ? ORDER BY r.event_key"""
        )
        clocks = canonical_timestamp(start - WEEK), canonical_timestamp(end)
        stream = db.execute(
            sql, ("api-football:football:", "api-football:football;", *clocks)
        )
        for key, revisions in groupby(stream, key=lambda row: row[2]):
            group = list(revisions)
            # Keep superseding revisions even when moved outside the horizon.
            if not any(
                start - WEEK
                <= utc(json.loads(r[-1])["payload"]["detail"]["fixture"]["date"])
                < end + WEEK
                for r in group
            ):
                continue
            for row in group:
                record = _decode_receipt(row)
                detail = record["payload"]["detail"]
                if key != "api-football:football:" + str(detail["fixture"]["id"]):
                    raise ValueError("unbound calendar receipt")
                calendar.add(detail, record["observed_at"])
    return calendar


def partition(captured, start, result, *, window=(START, SPLIT, END)):
    first, split, end = window
    if not first < split < end:
        raise ValueError("invalid study clocks")
    if first <= captured < start < result < split:
        return "train"
    if split <= captured < start < result < end:
        return "test"


def approved(metrics, support):
    return (
        metrics["n"] >= 200
        and metrics["days"] >= 10
        and all(
            metrics[name]["high"] is not None and metrics[name]["high"] < 0
            for name in ("brier", "log_loss")
        )
        and all(support[key] >= 30 for key in ("next", "rotation", "cross"))
    )


def candidates(path):
    with closing(pairs._open(pairs._path(path), "ro")) as db:
        db.execute("BEGIN")
        pairs._check_schema(db)
        rows = db.execute(
            "SELECT * FROM form_pairs WHERE model_version=? LIMIT ?",
            (BASIS, pairs.MAX_PAIRS + 1),
        ).fetchall()
        if len(rows) > pairs.MAX_PAIRS:
            raise ValueError("comparison capacity exceeded")
        for row in rows:
            pairs._verify_stored_row(row)
    return rows


def evaluate(directory, *, last_minute=False, window=(START, SPLIT, END)):
    first, split, end = window
    rows = candidates(directory / "football_form_comparison.db")
    duplicates = Counter(row[0] for row in rows)
    calendar = load_calendar(directory / "context_models.db", first, end)
    train, test, tags = [], [], []
    coverage, exclusions = Counter(), Counter()
    support = dict.fromkeys(("next", "rotation", "cross"), 0)
    training_support = support.copy()
    teams = Counter()
    leagues = set()
    for row in rows:
        if duplicates[row[0]] != 1:
            exclusions["revisions"] += 1
            continue
        if not row[17] or utc(row[17]) >= end:
            exclusions["unsettled"] += 1
            continue
        arm = partition(utc(row[5]), utc(row[4]), utc(row[17]), window=window)
        if not arm:
            exclusions["boundary"] += 1
            continue
        try:
            target = dict(zip(pairs._IDENTITY_FIELDS, row[:8]))
            if last_minute:
                decision = utc(row[4]) - timedelta(minutes=1)
                if decision < utc(row[14]) or (arm == "test" and decision < split):
                    exclusions["not_yet_recorded"] += 1
                    continue
                target["captured_at"] = decision
            h, a = calendar.sides(target)
        except ValueError:
            exclusions["conflict"] += 1
            continue
        x = inputs(h, a)
        result = 0 if row[15] > row[16] else 2 if row[15] < row[16] else 1
        case = row[8:11], x, result
        flags = {
            "next": x[2] is not None,
            "rotation": x[5] is not None and max(h["changes"], a["changes"]) > 0,
            "cross": any(
                x[i] is not None and (h[key] or a[key])
                for i, key in ((1, "prior_switch"), (3, "next_switch"))
            ),
            "different": any(v is not None and v != 0 for v in x),
        }
        if arm == "train":
            for k in training_support:
                training_support[k] += int(flags[k])
            train.append(case)
            continue
        leagues.add(row[1])
        for side in (h, a):
            teams["total"] += 1
            for key in (
                "changes",
                "minutes",
                "previous_changes",
                "decider",
                "next_hours",
                "last_hours",
            ):
                if side[key] is not None:
                    teams[key.removesuffix("_hours")] += 1
        coverage.update(k for k, v in zip(FEATURES, x) if v is not None)
        for k in support:
            support[k] += int(flags[k])
        tags.append(flags)
        test.append((*case, row[4][:10]))
    beta = fit(train)
    summary = compare(test, beta)
    return dict(
        train=len(train),
        leagues=len(leagues),
        test=summary,
        support=support,
        coverage=dict(coverage),
        excluded=dict(exclusions),
        coefficients=dict(zip(FEATURES, beta)),
        affected=compare([v for v, flag in zip(test, tags) if flag["different"]], beta),
        decision="kickoff_minus_1min" if last_minute else "original",
        teams=dict(teams),
        training_support=training_support,
        approved=not last_minute
        and window == (START, SPLIT, END)
        and all(training_support.values())
        and approved(summary, support),
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--last-minute",
        action="store_true",
        help="Diagnostic only: one minute before kickoff",
    )
    parser.add_argument(
        "--window",
        nargs=3,
        type=utc,
        metavar=("START", "SPLIT", "END"),
        help="Explicit UTC clocks for later diagnostic cohorts",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            evaluate(
                Path("runtime_state").resolve(),
                last_minute=args.last_minute,
                window=tuple(args.window or (START, SPLIT, END)),
            ),
            allow_nan=False,
            sort_keys=True,
        )
    )
