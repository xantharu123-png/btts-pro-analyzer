"""Offline replays. Store only derived probabilities; never ingest prices."""

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
import json
import math
from pathlib import Path
import sys

import challenge_engine as ce
import football_data_history as fd

SIDES = ("12", "1X", "X2")
KEYS = tuple(f"RESULT_BTTS_{s}_YES" for s in SIDES)
LEAGUES = fd.FOOTBALL_DATA_DIVISIONS
SEASONS = tuple(range(2019, 2026))


def joint(law):
    h, d, a, _ = law
    return (h + a, h + d, d + a)


def category(h, a):
    if not h or not a:
        return 3
    return 0 if h > a else 1 if h == a else 2


def onehot(h, a):
    return tuple(int(i == category(h, a)) for i in range(4))


def from_matrix(matrix):
    out = [0.0] * 4
    for (h, a), p in matrix.items():
        out[category(h, a)] += p
    if not math.isclose(sum(out), 1, abs_tol=1e-10):
        raise ValueError("invalid law")
    return out


def games(root, lid, year):
    path = Path(root) / f"{year % 100:02d}{(year + 1) % 100:02d}_{LEAGUES[lid]}.csv"
    raw = path.read_bytes()
    try:
        raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raw = raw.decode("latin1").encode()
    rows = fd.parse_history_csv(raw, lid, year, [])
    for r in rows:
        r["challenge_stats"] = {}
    assert len({r["fixture"]["id"] for r in rows}) == len(rows)
    return sorted(rows, key=lambda x: (x["fixture"]["date"], x["fixture"]["id"]))


def replay(previous, current):
    prior = []
    records = {s.key: ([], []) for s in ce.GOAL_MARKET_SPECS}
    prod = ce.PRODUCTION_GOAL_MODEL
    assert prod == ce.GOAL_MODEL_FORM_STRENGTH
    out = {}
    for predict, batch in [(False, previous), (True, current)]:
        for day, rows in groupby(batch, key=lambda g: g["fixture"]["date"][:10]):
            fixtures = list(rows)
            if prior and prior[-1]["fixture"]["date"][:10] >= day:
                raise ValueError("unsorted or overlapping history")
            calibration = {}
            if predict:
                for k, training in records.items():
                    curve = ce._fit_calibration_map(*training)
                    if curve is not None:
                        calibration[k] = curve
            for g in fixtures:
                if ce._venue_home_edge_unknown(g):
                    continue
                target = {k: g[k] for k in ("teams", "league", "fixture")}
                if predict:
                    result = ce.fixture_market_probabilities(
                        target,
                        prior,
                        calibration,
                        _validation_only=True,
                        goal_model=prod,
                    )
                    if result is None:
                        continue
                    raw = {
                        s.key: result["raw_probabilities"][s.key][0]
                        for s in ce.GOAL_MARKET_SPECS
                    }
                    active = result["distribution_capture"]["families"]["goals"][
                        "active"
                    ]
                    if active["diagnostics"]["success"] is True:
                        cells = {(h, a): p for h, a, p in active["effective_cells"]}
                        law = from_matrix(cells)
                        check = ce.supplemental_goal_probabilities(result, keys=KEYS)
                        assert all(
                            abs(check[k] - p) < 1e-10 for k, p in zip(KEYS, joint(law))
                        )
                        home = sum(p for (h, a), p in cells.items() if h > a)
                        away = sum(p for (h, a), p in cells.items() if h < a)
                        out[str(g["fixture"]["id"])] = [
                            law,
                            home,
                            away,
                            sum(result["active_lambdas"]),
                        ]
                else:
                    m = ce._fixture_model(target, prior, goal_model=prod)
                    if m is None:
                        continue
                    assert "goal_matrix_override" not in m and not m.get("rho")
                    raw = ce._market_probabilities(
                        ce.score_matrix(*m["active_lambdas"]), ce.GOAL_MARKET_SPECS
                    )
                for s in ce.GOAL_MARKET_SPECS:
                    x, y = records[s.key]
                    x.append(raw[s.key])
                    y.append(int(ce._fixture_market_outcome(s, g)))
            prior.extend(fixtures)
    return out


def run(job):
    root, folder, lid, year = job
    current = games(root, lid, year)
    old = games(root, lid, year - 1) if year > 2020 else []
    path = Path(folder) / f"base_{lid}_{year}.json"
    if path.exists():
        raise FileExistsError(path)
    predictions = replay(old, current)
    if not predictions:
        raise ValueError("no comparable fixtures")
    with path.open("x", encoding="utf-8") as handle:
        json.dump(predictions, handle, separators=(",", ":"), allow_nan=False)
    print(lid, year, len(current), len(predictions), flush=True)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError(event)


def install_guard():
    sys.addaudithook(offline)


if __name__ == "__main__":
    source, dest = sys.argv[1:3]
    Path(dest).mkdir(exist_ok=True, parents=True)
    jobs = [(source, dest, i, y) for i in LEAGUES for y in SEASONS]
    if len(sys.argv) > 3:
        jobs = jobs[: int(sys.argv[3])]
    with ProcessPoolExecutor(
        max_workers=min(6, len(jobs)), initializer=install_guard
    ) as pool:
        list(pool.map(run, jobs))
