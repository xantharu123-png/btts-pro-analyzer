"""Recent football counter deltas from already received native details only."""

from dataclasses import dataclass

from live_football_board import _STAT_KEYS, _stat_number, native_stat_pairs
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
    malformed: bool


def _malformed_counter(groups):
    """Differentiate a withheld value from one rejected by the native parser."""
    for group in groups:
        seen = set()
        for field in group["statistics"]:
            label = field.get("type") if isinstance(field, dict) else None
            key = _STAT_KEYS.get(label.strip().casefold()) if isinstance(label, str) else None
            if key in _METRICS:
                value = field.get("value")
                if key in seen or (value is not None and _stat_number(key, value) is None):
                    return True
                seen.add(key)
    return False


def _sample(row):
    if not isinstance(row, dict) or not isinstance(native := row.get("fixture"), dict):
        return None, "inconsistent"
    status = native.get("status")
    if not isinstance(status, dict) or status.get("short") not in ("1H", "2H"):
        return None, "inconsistent"
    phase, extra = status["short"], status.get("extra")
    clock = period_clock(phase, status.get("elapsed"), 0 if extra is None else extra)
    fid, roles, schedule = native.get("id"), _sides(row), _schedule_identity(row)
    if clock is None or roles is None or schedule is None or None in schedule[:2]:
        return None, "inconsistent"
    pairs = native_stat_pairs(row, fid)
    if pairs is None:
        return None, "missing_stats" if row.get("statistics") == [] else "inconsistent"
    names = {team: row["teams"][side]["name"] for side, team in zip(("home", "away"), roles)}
    counts = _card_counts(row.get("statistics"), fid, names)
    if counts is None:
        return None, "inconsistent"
    if counts.keys() != names.keys():
        return None, "missing_stats"
    consistent, dismissal = _corroborate(row, names, clock, {
        "red_cards_home": counts[roles[0]], "red_cards_away": counts[roles[1]],
    })
    if not consistent:
        return None, "inconsistent"
    goals = tuple(sorted((regulation_clock(event, phase), event["team"]["id"])
                         for event in row["events"] if scoring_goal(event)))
    red = (dismissal[1], dismissal[0]["team"]["id"], dismissal[0]["player"]["id"]) if dismissal else None
    malformed = any(None in pairs[key] for key in _METRICS) and _malformed_counter(row["statistics"])
    return _Sample(fid, roles, schedule, clock, (score_pair(row["goals"]), goals, red), pairs, malformed), None


def _same_identity(prior, after):
    return (prior.fixture_id == after.fixture_id and prior.roles == after.roles
            and prior.schedule[:2] == after.schedule[:2]
            and (None in (prior.schedule[2], after.schedule[2]) or prior.schedule[2] == after.schedule[2]))


def _observed_deltas(samples):
    result = {}
    inconsistent = False
    for metric in _METRICS:
        paired = [sample[metric] for sample in samples]
        decreases = any(a is not None and b is not None and a > b
                        for before, after in zip(paired, paired[1:]) for a, b in zip(before, after))
        inconsistent |= decreases
        if not decreases and all(None not in pair for pair in paired):
            result[metric] = tuple(b - a for a, b in zip(paired[0], paired[-1]))

    # On-target shots are a subset, not a separate larger cumulative counter.
    def incompatible(counters):
        return any(on is not None and all_shots is not None and on > all_shots
                   for on, all_shots in zip(counters["on_target"], counters["shots"]))

    def shot_increments(prior, after):
        return {key: tuple(y - x if x is not None and y is not None and y >= x else None
                           for x, y in zip(prior[key], after[key])) for key in ("on_target", "shots")}

    if (any(incompatible(sample) for sample in samples)
            or any(incompatible(shot_increments(prior, after)) for prior, after in zip(samples, samples[1:]))):
        result.pop("on_target", None)
        result.pop("shots", None)
        inconsistent = True
    return result, inconsistent


def measured_window(latest, start, counters):
    """A verified same-regime path, counters in chronological order, including both ends."""
    span = sum(latest.clock[1:]) - sum(start[1:])
    _, goals, red = latest.regime
    if (start[0] != latest.clock[0] or not _MIN_MINUTES <= span <= _MAX_MINUTES
            or any(start <= goal[0] for goal in goals) or red is not None and start <= red[0]):
        return None, "collecting"  # Start-minute events may precede their counter update.
    deltas, inconsistent = _observed_deltas(counters)
    window = ({"minutes": span, "from_minute": start[1], "from_extra": start[2],
               "to_minute": latest.clock[1], "to_extra": latest.clock[2], "deltas": deltas}
              if deltas else None)
    return window, ("inconsistent" if inconsistent else "ready" if len(deltas) == len(_METRICS) else "missing_stats")


def _recent_pressure(current, history):
    if not isinstance(history, (list, tuple)):
        return None, "inconsistent"
    latest, issue = _sample(current)
    if issue is not None:
        return None, issue
    path = [latest]
    for detail in reversed(history):
        prior, issue = _sample(detail)
        if issue is not None:
            return None, issue
        if any(not _same_identity(prior, after) or prior.clock > after.clock for after in (path[-1], latest)):
            return None, "inconsistent"
        if prior.clock[0] != latest.clock[0] or prior.regime != latest.regime:
            return None, "collecting"
        span = sum(latest.clock[1:]) - sum(prior.clock[1:])
        if span > _MAX_MINUTES:
            break
        path.append(prior)
        if span < _MIN_MINUTES:
            continue
        window, status = measured_window(latest, prior.clock, [s.pairs for s in reversed(path)])
        if status != "collecting" and any(s.malformed for s in path):
            status = "inconsistent"
        return window, status
    _, inconsistent = _observed_deltas([s.pairs for s in reversed(path)])
    if inconsistent or any(s.malformed for s in path):
        return None, "inconsistent"
    return None, "missing_stats" if any(None in latest.pairs[key] for key in _METRICS) else "collecting"


def recent_pressure(current, history):
    """V2 research input: preserve the nearest 5–10 minute window, even when partial."""
    return _recent_pressure(current, history)[0]


def assess_recent_pressure(current, history):
    """V3: distinguish waiting from conflicting or missing recent statistics."""
    window, status = _recent_pressure(current, history)
    return (window if status == "ready" else None), status
