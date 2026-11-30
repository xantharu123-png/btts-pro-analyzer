"""Recent football counter deltas from already received native details only."""

from dataclasses import dataclass

from live_football_board import native_stat_pairs
from live_football_feed import _schedule_identity, _sides
from live_football_source import _card_counts, _corroborate
from redcard_events import period_clock, regulation_clock, score_pair, scoring_goal


_MIN_MINUTES, _MAX_MINUTES = 5, 10
_METRICS = ("xg", "on_target", "shots", "corners")


@dataclass(frozen=True)
class _Sample:
    fixture_id: int
    roles: tuple
    schedule: tuple
    clock: tuple
    regime: tuple
    pairs: dict


def _sample(row):
    if not isinstance(row, dict) or not isinstance(native := row.get("fixture"), dict):
        return None
    status = native.get("status")
    if not isinstance(status, dict) or status.get("short") not in ("1H", "2H"):
        return None
    phase, extra = status["short"], status.get("extra")
    clock = period_clock(phase, status.get("elapsed"), 0 if extra is None else extra)
    fid, roles, schedule = native.get("id"), _sides(row), _schedule_identity(row)
    if clock is None or roles is None or schedule is None or None in schedule[:2]:
        return None
    pairs = native_stat_pairs(row, fid)
    if pairs is None:
        return None
    names = {team: row["teams"][side]["name"] for side, team in zip(("home", "away"), roles)}
    counts = _card_counts(row.get("statistics"), fid, names)
    if counts is None or counts.keys() != names.keys():
        return None
    consistent, dismissal = _corroborate(row, names, clock, {
        "red_cards_home": counts[roles[0]], "red_cards_away": counts[roles[1]],
    })
    if not consistent:
        return None
    goals = tuple(sorted((regulation_clock(event, phase), event["team"]["id"])
                         for event in row["events"] if scoring_goal(event)))
    red = (dismissal[1], dismissal[0]["team"]["id"], dismissal[0]["player"]["id"]) if dismissal else None
    return _Sample(fid, roles, schedule, clock, (score_pair(row["goals"]), goals, red), pairs)


def _compatible(prior, after):
    return (prior is not None and prior.fixture_id == after.fixture_id and prior.roles == after.roles
            and prior.schedule[:2] == after.schedule[:2]
            and (None in (prior.schedule[2], after.schedule[2]) or prior.schedule[2] == after.schedule[2])
            and prior.clock[0] == after.clock[0] and prior.clock <= after.clock
            and prior.regime == after.regime)


def _observed_deltas(samples):
    result = {}
    for metric in _METRICS:
        paired = [sample.pairs[metric] for sample in samples]
        if all(None not in pair for pair in paired) and all(
                a <= b for before, after in zip(paired, paired[1:]) for a, b in zip(before, after)):
            result[metric] = tuple(b - a for a, b in zip(paired[0], paired[-1]))

    # On-target shots are a subset, not a separate larger cumulative counter.
    def incompatible(counters):
        return any(on is not None and all_shots is not None and on > all_shots
                   for on, all_shots in zip(counters["on_target"], counters["shots"]))

    def shot_increments(prior, after):
        return {key: tuple(y - x if x is not None and y is not None and y >= x else None
                           for x, y in zip(prior.pairs[key], after.pairs[key])) for key in ("on_target", "shots")}

    if (any(incompatible(sample.pairs) for sample in samples)
            or any(incompatible(shot_increments(prior, after)) for prior, after in zip(samples, samples[1:]))):
        result.pop("on_target", None)
        result.pop("shots", None)
    return result


def recent_pressure(current, history):
    """Use the nearest 5–10 playing-minute baseline in ordered, previously received details.

    The shared feed owns receipt freshness and continuity. A missing/regressed native counter
    discards that metric, not a separate valid pair. A new playing regime discards the window.
    """
    if not isinstance(history, (list, tuple)) or not history or (latest := _sample(current)) is None:
        return None
    path = [latest]
    for detail in reversed(history):
        prior = _sample(detail)
        if not _compatible(prior, path[-1]) or not _compatible(prior, latest):
            return None
        span = sum(latest.clock[1:]) - sum(prior.clock[1:])
        if span > _MAX_MINUTES:
            return None
        path.append(prior)
        if span < _MIN_MINUTES:
            continue
        _, goals, red = latest.regime
        if any(prior.clock <= goal[0] for goal in goals) or red is not None and prior.clock <= red[0]:
            return None  # A start-minute event and its counter update need not share a provider turn.
        deltas = _observed_deltas(path[::-1])
        if deltas:
            return {"minutes": span, "from_minute": prior.clock[1], "from_extra": prior.clock[2],
                    "to_minute": latest.clock[1], "to_extra": latest.clock[2], "deltas": deltas}
        return None
    return None
