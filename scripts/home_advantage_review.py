"""Offline paired check, 2026-12-22 protocol. Never used for a published probability."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, time
import json
import math
from random import Random
from zoneinfo import ZoneInfo

from football_form_comparison import MAX_PAIRS, _check_schema, _clock, _open, _path, _verify_stored_row

ZONE = ZoneInfo("Europe/Zurich")
VERSION = "challenge-engine:legacy-form-strength-joint-calibration-v1"
DATES = (date(2026, 11, 27), date(2026, 12, 6), date(2026, 12, 15), date(2026, 12, 22))


def reduced_home(p):
    weights = (p[0] * math.exp(-.10), p[1], p[2] * math.exp(.10))
    return tuple(w / sum(weights) for w in weights)


def collect(rows, first, stop):
    lo, hi = (_clock(datetime.combine(day, time.min, ZONE)) for day in (first, stop))
    counts = Counter(row[0] for row in rows)
    selected = []
    for r in rows:
        if not lo <= r[4] < hi or r[6:8] != (VERSION, "same_competition"):
            continue
        _verify_stored_row(r)
        if counts[r[0]] == 1 and r[17] and r[17] < hi:
            selected.append(r)
    return selected


def _scores(p, outcome):
    return (sum((v - (k == outcome))**2 for k, v in enumerate(p)),
            ((1 - p[2]) - (outcome != 2))**2, -math.log(max(p[outcome], 1e-15)))


def measure(rows):
    if not rows:
        return {"n": 0}
    n = len(rows)
    target = Counter()
    totals = [[0.] * 3, [0.] * 3]
    days = defaultdict(lambda: [0, 0., 0., 0.])
    for r in rows:
        day = datetime.fromisoformat(r[4]).astimezone(ZONE).date()
        outcome = 0 if r[15] > r[16] else 1 if r[15] == r[16] else 2
        target[outcome] += 1
        sums = days[day]
        sums[0] += 1
        for arm, p in enumerate((r[8:11], reduced_home(r[8:11]))):
            for k, value in enumerate(_scores(p, outcome)):
                totals[arm][k] += value
                sums[k + 1] += value if arm else -value
    result = dict(n=n, days=len(days), home=target[0], hit_1x=n-target[2],
                  expected_home=sum(r[8] for r in rows), expected_1x=sum(1-r[10] for r in rows),
                  trial_1x=sum(1-reduced_home(r[8:11])[2] for r in rows),
                  home_goals_2_4=sum(2 <= r[15] <= 4 for r in rows))
    samples = [[], [], []]
    if len(days) > 1:
        rng = Random(20261222)
        blocks = [days[d] for d in sorted(days)]
        for _ in range(10_000):
            count, *diffs = map(sum, zip(*rng.choices(blocks, k=len(days))))
            for sample, delta in zip(samples, diffs):
                sample.append(delta / count)
    for k, key in enumerate(("brier_1x2", "brier_1x", "log_loss")):
        values = sorted(samples[k])
        result[key] = dict(base=totals[0][k]/n, trial=totals[1][k]/n,
                           ci=[values[249], values[9749]] if values else None)
    return result


def review(path):
    with closing(_open(_path(path), "ro")) as conn:
        conn.execute("BEGIN")
        _check_schema(conn)
        rows = conn.execute("SELECT * FROM form_pairs ORDER BY fixture_id LIMIT ?", (MAX_PAIRS + 1,)).fetchall()
    if len(rows) > MAX_PAIRS:
        raise ValueError("review requires an untruncated archive")
    return {first.isoformat(): measure(collect(rows, first, stop)) for first, stop in zip(DATES, DATES[1:])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("form_db")
    print(json.dumps(review(parser.parse_args().form_db), allow_nan=False, indent=2))
