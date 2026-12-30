"""Pre-kickoff shadow only: FT score outcome × corner margin × total corners.

The reduced, explicitly versioned head uses league, opponent-adjusted form
and season/venue counts. No odds, no cross, shot or game-state substitutions.
Frozen on 2019/20–2023/24; see scripts/corner_joint_replay.py --frozen.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "corner-joint-strength-counts-v1"
KEYS = tuple(
    f"{family}_{side}_{direction}_{line}"
    for family in ("GOALS", "CORNERS")
    for side in ("HOME", "AWAY")
    for line in ("9_5", "10_5")
    for direction in ("UNDER", "OVER")
)
_ZONE = ZoneInfo("Europe/Zurich")
_TRAINED_BEFORE = datetime(2024, 7, 1, tzinfo=_ZONE)
_SIDES = ("home", "away")


@lru_cache(maxsize=1)
def parameters():
    from football_data_history import FOOTBALL_DATA_DIVISIONS

    data = json.loads(
        Path(__file__)
        .with_name("corner_joint_weights.json")
        .read_text(encoding="utf-8")
    )
    dims = len(data["mean"])
    if (
        data["version"] != VERSION
        or data["training"] != 20453
        or data["divisions"] != sorted(FOOTBALL_DATA_DIVISIONS.values())
        or dims != 33
        or len(data["sd"]) != dims
        or len(data["weights"]) != dims + 1
        or not all(
            len(row) == 27 and all(math.isfinite(v) for v in row)
            for row in data["weights"]
        )
        or not all(math.isfinite(v) and v > 0 for v in data["sd"])
        or not all(math.isfinite(v) for v in data["mean"])
    ):
        raise ValueError("invalid frozen corner model")
    return data


def _features(rows, rating, side):
    same = [r for r in rows if r[0] == side]
    if len(rows) < 5 or len(same) < 2:
        raise ValueError("insufficient team observations")

    def avg(items, column):
        return math.fsum(r[column] for r in items) / len(items)

    strength = (
        rating,
        avg(rows, 1),
        avg(rows, 2),
        avg(rows, 3),
        avg(same, 2),
        avg(same, 3),
    )
    counts = (avg(rows, 4), avg(rows, 5), avg(same, 4), avg(same, 5))
    return strength, counts


def _teams(row, *, native):
    ids = tuple(row["teams"][s]["id"] for s in _SIDES)
    if ids[0] == ids[1] or any(
        type(v) is not int or not v or (native and v < 0) for v in ids
    ):
        raise ValueError("invalid team identity")
    return ids


def _kickoff(meta):
    dt = datetime.fromisoformat(meta["date"])
    if dt.utcoffset() is None or (
        "timestamp" in meta and dt.timestamp() != meta["timestamp"]
    ):
        raise ValueError("invalid start")
    return dt.astimezone(_ZONE)


def _prior(fixture, league_history, start, as_of):
    league = fixture["league"]
    events = {}
    teams_on_day = set()
    for g in league_history:
        if (
            g["league"]["id"] != league["id"]
            or g["league"].get("season") != league["season"]
        ):
            continue
        meta = g["fixture"]
        when = _kickoff(meta)
        if when.date() >= start.date() or when + timedelta(minutes=90) > as_of:
            continue
        csv = g.get("challenge_source") == "football-data-results-only"
        # Day-only CSV dates are midnight placeholders, never a completed
        # game on the decision day (e.g. when projecting tomorrow's schedule).
        if when.year not in (league["season"], league["season"] + 1) or (
            csv and when.date() >= as_of.astimezone(_ZONE).date()
        ):
            continue
        status = (meta.get("status") or {}).get("short")
        if status != "FT" and not (csv and status is None):
            continue
        event = meta["id"]
        if (
            type(event) is not int
            or event == 0
            or event == fixture["fixture"]["id"]
            or csv != (event < 0)
        ):
            raise ValueError("ambiguous prior match")
        teams = _teams(
            g, native=not csv and g.get("challenge_source") != "api-football-ft-tail"
        )
        stats = g.get("challenge_stats") or {}
        ft = tuple(g["goals"].get(s) for s in _SIDES)
        corners = tuple(stats.get("corners_" + s) for s in _SIDES)
        if (
            not all(type(v) is int and v >= 0 for v in ft + corners)
            or max(corners) > 40
        ):
            continue
        score = (g.get("score") or {}).get("fulltime")
        if score is not None and any(
            score.get(s) != ft[i] for i, s in enumerate(_SIDES)
        ):
            raise ValueError("ambiguous goals")
        keys = {(when.date(), t) for t in teams}
        if event in events or teams_on_day.intersection(keys):
            raise ValueError("duplicate fixture or team/day")
        teams_on_day.update(keys)
        events[event] = (when, teams, ft, corners)
    return sorted(events.values())


def _inputs(prior, teams, division, order):
    records = defaultdict(list)
    ratings = defaultdict(float)
    for _, pair, ft, cr in prior:
        h, a = (ratings[t] for t in pair)
        actual = 1.0 if ft[0] > ft[1] else 0.0 if ft[0] < ft[1] else 0.5
        update = 20 * (actual - 1 / (1 + 10 ** ((a - h) / 400)))
        for i, team in enumerate(pair):
            records[team].append((i, (a, h)[i], ft[i], ft[1 - i], cr[i], cr[1 - i]))
            ratings[team] += (-1) ** i * update
    (hs, hc), (gs, gc) = (
        _features(records[t], ratings[t], i) for i, t in enumerate(teams)
    )
    return hs + gs + hc + gc + tuple(int(division == lg) for lg in order[1:])


def _probabilities(x, params):
    z = (1.0,) + tuple(
        (a - b) / s for a, b, s in zip(x, params["mean"], params["sd"], strict=True)
    )
    logits = [
        math.fsum(v * w for v, w in zip(z, column, strict=True))
        for column in zip(*params["weights"])
    ]
    high = max(logits)
    masses = [math.exp(v - high) for v in logits]
    total = math.fsum(masses)
    # Sum admissible cells, never multiply marginal probabilities.
    values = (
        math.fsum(
            m
            for i, m in enumerate(masses)
            if (i // stride) % 3 == winner and ((i % 3 >= cut) == over)
        )
        / total
        for stride in (9, 3)
        for winner in (0, 2)
        for cut in (1, 2)
        for over in (False, True)
    )
    result = dict(zip(KEYS, values, strict=True))
    return result if all(0 < p < 1 for p in result.values()) else {}


def predict(fixture, league_history, *, as_of: datetime, input_sink=None) -> dict[str, float]:
    """Sixteen research probabilities or none. Never fetch missing history."""
    from football_data_history import FOOTBALL_DATA_DIVISIONS

    try:
        meta, league = fixture["fixture"], fixture["league"]
        status = meta["status"]
        start = _kickoff(meta)
        season = league["season"]
        if (
            not isinstance(as_of, datetime)
            or as_of.utcoffset() is None
            or not _TRAINED_BEFORE <= as_of < start
            or type(meta["id"]) is not int
            or meta["id"] <= 0
            or type(league["id"]) is not int
            or type(season) is not int
            or season < 2024
            or start.year not in (season, season + 1)
            or status.get("short") != "NS"
            or status.get("elapsed") is not None
            or any(fixture.get("goals", {}).get(s) is not None for s in _SIDES)
        ):
            return {}
        division = FOOTBALL_DATA_DIVISIONS[league["id"]]
        teams = _teams(fixture, native=True)
        prior = _prior(fixture, league_history, start, as_of)
        params = parameters()
        x = _inputs(prior, teams, division, params["divisions"])
        probabilities = _probabilities(x, params)
        if probabilities and input_sink is not None:
            input_sink(x)
        return probabilities
    except (AttributeError, KeyError, ValueError, TypeError, ArithmeticError):
        return {}
