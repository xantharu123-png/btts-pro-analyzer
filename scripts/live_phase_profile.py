"""Reproduce frozen half-goal and reported FT allowance counts. No provider calls."""
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


def records(fixtures):
    unique = {}
    for row in fixtures:
        try:
            f, scores, league = row["fixture"], row["score"], row["league"]["id"]
            fid, status = f["id"], f["status"]
            dt = datetime.fromisoformat(f["date"])
            if (status["short"] != "FT" or dt.tzinfo is None
                    or any(type(v) is not int or v < 1 for v in (league, fid))):
                continue
            half, end = scores["halftime"], scores["fulltime"]
            if not all(type(src[k]) is int for src in (half, end, row["goals"]) for k in ("home", "away")):
                continue
            if not all(0 <= half[k] <= end[k] == row["goals"][k] <= 30 for k in ("home", "away")):
                continue
            extra = status.get("extra")
            reported = type(extra) is int and 0 <= extra <= 45
            item = (dt.astimezone(timezone.utc).date().isoformat(), league, half["home"], half["away"],
                    end["home"] - half["home"], end["away"] - half["away"], int(reported), extra if reported else 0)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if unique.setdefault(fid, item) != item:
            unique[fid] = None
    return [item for item in unique.values() if item is not None]


def fit(fixtures):
    groups = defaultdict(lambda: [0] * 7)
    for day, league, *stats in records(fixtures):
        # Skip the entire last UTC day before holdout to avoid a match in progress.
        if day < "2026-10-31":
            for i, x in enumerate((1, *stats)):
                groups[league][i] += x
    return dict(sorted(groups.items()))


def histories(*, through="2026-10-31"):
    import pickle
    from runtime_paths import open_trusted_pickle

    paths = {}
    for path in Path(".shadow_cache").glob("history_*.pkl"):
        parts = path.stem.rsplit("_", 3)
        if len(parts) != 4:
            continue
        stem, league, season, day = parts
        if (not league.isdecimal() or not season.isdecimal() or "national-pooled" in stem
                or not "2026-08-01" <= day <= through):
            continue
        # Keep the last snapshot of each version/month. Some later feeds
        # supply final scores only. Fixture IDs, never filenames, deduplicate.
        key = (int(league), stem, season, day[:7])
        if key not in paths or day > paths[key][0]:
            paths[key] = day, path
    for (league, *_), (_, path) in sorted(paths.items()):
        with open_trusted_pickle(path) as stream:
            for row in pickle.load(stream):
                if row.get("league", {}).get("id") == league:
                    yield row


def check_halftime(fixtures):
    """Diagnostic only: at least one second-half goal, not a replay of live xG."""
    from math import exp
    from forecast_quality import add_score, empty_scores
    from live_phase_anchor import COUNTS, profile

    pooled = sum(s[3] + s[4] for s in COUNTS.values()) / sum(s[0] for s in COUNTS.values())
    result = {group: {arm: empty_scores() for arm in ("pooled", "anchor")} for group in ("all", "zero")}
    for day, league, home, away, dh, da, *_ in records(fixtures):
        if league not in COUNTS or not "2026-11-01" <= day < "2026-12-25":
            continue
        for arm, rate in (("pooled", pooled), ("anchor", sum(profile(league)[1]))):
            add_score(result["all"][arm], 1 - exp(-rate), dh + da > 0)
            if home + away == 0:
                add_score(result["zero"][arm], 1 - exp(-rate), dh + da > 0)
    return result


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-halftime", action="store_true")
    result = check_halftime(histories(through="2026-12-25")) if parser.parse_args().check_halftime else fit(histories())
    print(json.dumps(result, separators=(",", ":")))
