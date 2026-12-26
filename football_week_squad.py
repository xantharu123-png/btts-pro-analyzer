"""Football squad features from earlier team sheets and observed match minutes only."""

from collections import Counter, defaultdict
from datetime import timedelta
from math import isfinite

from context_sources.football import (
    _constant_false_substitute_flags,
    _detail_event,
    _id,
    _lineup_players,
)
from context_models.contracts import require_number
from football_week import HISTORY, WEEK, binding

NAMES = (
    "concentration",
    "depth_gap",
    "core_load",
    "starter_load",
    "changes",
    "lineup_loss",
    "load_concentration",
    "rotation_gap",
    "decision_pressure",
    "prior_decider_tempo",
    "next_decider_tempo",
)


def _eleven(detail, team):
    ev = _detail_event(detail)
    identifier = _id(team, "team")
    if identifier not in (ev["home_id"], ev["away_id"]):
        raise ValueError("wrong club")
    lineup = _lineup_players(detail, ev)
    return {
        int(k.rsplit(":", 1)[1])
        for k, p in lineup.items()
        if p["team_id"] == identifier and p["started"]
    }, lineup


def _mark(game):
    value = game.get("rating")
    if type(value) not in (float, int, str):
        return None
    try:
        grade = float(value)
    except (ValueError, OverflowError):
        return None
    return grade if isfinite(grade) and 0 < grade <= 10 else None


def _line(detail, team, source, cutoff):
    """Supplement sparse native rows only with a bound, consistent cohort."""
    fid, when, league, _, _ = binding(detail)
    xi, lineup = _eleven(detail, team)
    recorded = source.bound_team(fid, when, league, team, cutoff)
    if recorded == {}:
        return xi, {}, {}
    owner = _id(team, "team")
    status = detail["fixture"]["status"]["short"]
    starts, minutes, marks = {}, {}, {}
    for group in detail.get("players", []):
        if group["team"]["id"] != team:
            continue
        flags = _constant_false_substitute_flags(group["players"], lineup, owner)
        for row in group["players"]:
            pid = row["player"]["id"]
            code = _id(pid, "player")
            if pid in minutes or code in lineup and lineup[code]["team_id"] != owner:
                return xi, {}, {}
            (stats,) = row["statistics"]
            game = stats["games"]
            val = game.get("minutes")
            if val is not None:
                val = require_number(
                    val, "minutes", minimum=0, maximum=90 if status == "FT" else 120
                )
            minutes[pid] = val
            sub = game.get("substitute")
            if not flags and type(sub) is bool:
                starts[pid] = not sub
            mark, pos = _mark(game), game.get("position")
            if val and mark and pos in ("D", "M", "F"):
                marks[pid] = pos, mark, val
    if recorded and minutes and minutes.keys() != recorded.keys():
        return xi, {}, {}
    for pid, (started, mins) in (recorded or {}).items():
        if (pid in minutes and minutes[pid] != mins) or (
            started is not None and pid in starts and starts[pid] != started
        ):
            return xi, {}, {}
        if started is not None:
            starts[pid] = started
        minutes[pid] = mins
    if xi and any(flag != (pid in xi) for pid, flag in starts.items()):
        return set(), {}, {}
    if not xi:
        xi = {pid for pid, flag in starts.items() if flag}
        if len(xi) != 11:
            return set(), {}, {}
    return xi, minutes, marks


def _gap(samples, regulars):
    # Same-position comparison. Aggregate by reserve minutes, not fixture count.
    grades = defaultdict(lambda: [0.0, 0.0])
    for _, xi, _, marks in samples:
        if not xi:
            continue
        for pid, (pos, rating, minutes) in marks.items():
            group = grades[pos, pid in regulars]
            group[0] += rating * minutes
            group[1] += minutes
    diff = count = 0.0
    for pos in ("D", "M", "F"):
        total, main = grades[pos, True]
        reserve, used = grades[pos, False]
        if main and used:
            diff += total / main * used - reserve
            count += used
    return diff / count if count else None


def profile(team, history, current, start, cutoff, source):
    """Latest first. No current XI is estimated from historical regulars."""
    if cutoff >= start or len(history) > 10:
        raise ValueError("invalid squad window")
    today = set()
    if current:
        if (
            binding(current)[1] != start
            or current["fixture"]["status"]["short"] != "NS"
        ):
            raise ValueError("invalid target")
        today, _ = _eleven(current, team)
    values = dict.fromkeys(NAMES[:6])
    prior, seen, samples, counts = start, set(), [], Counter()
    for game in history:
        fid, at, *_ = binding(game)
        if (
            fid in seen
            or not start - HISTORY <= at < prior
            or at >= cutoff
            or _detail_event(game)["status"] != "completed"
        ):
            raise ValueError("unbound history")
        seen.add(fid)
        prior = at
        xi, playing, grades = _line(game, team, source, cutoff)
        samples.append((at, xi, playing, grades))
        counts.update(xi)
    eligible = sum(bool(xi) for _, xi, _, _ in samples)
    values["observed_xi"] = eligible
    week = [s for s in samples if start - s[0] <= WEEK]
    week_ids = {binding(g)[0] for g in history[: len(week)]}
    # Comparing lineups across a longer break measures rotation, not fatigue.
    # Never skip the latest match if its XI is missing.
    latest = samples[0][1] if samples else set()
    values["rotation_since_last"] = len(today - latest) if today and latest else None
    if week:
        values["changes"] = values["rotation_since_last"]

    extra_minutes = {}

    def workload(players, weighted):
        """Coverage only: never replace missing minutes with zero or extrapolate."""
        total = 0.0
        observed = 0
        for pid in sorted(players):
            if any(minutes.get(pid) is None for _, _, minutes, _ in week):
                continue
            key = pid, weighted
            if key not in extra_minutes:
                extra_minutes[key] = source.other_minutes(
                    pid,
                    team,
                    start,
                    cutoff,
                    weighted=weighted,
                    exclude_club_games=week_ids,
                )
            extra = extra_minutes[key]
            if extra is None or (not week and not extra):
                continue
            observed += 1
            for at, _, minutes, _ in week:
                distance = (start - at) / timedelta(days=1)
                total += minutes[pid] / (1 + distance if weighted else 1)
            total += extra
        return observed, total / (90 * observed) if observed else None

    # Partial averages remain separate from the strict, replayed model inputs.
    values["previous_xi_observed"], values["previous_xi_load"] = workload(
        latest if week else set(), True
    )
    count, load = workload(today, False)
    values.update(starter_observed=count, starter_observed_load=load)
    if count == len(today):
        values["starter_load"] = load
    values.update(core_size=None, core_observed=0, core_observed_load=None)
    if eligible >= 3:
        regulars = {p for p, n in counts.items() if n * 2 >= eligible}
        values["concentration"] = sum(n * n for n in counts.values()) / (
            11 * eligible**2
        )
        count, load = workload(regulars, True)
        values.update(
            core_size=len(regulars), core_observed=count, core_observed_load=load
        )
        if count == len(regulars):
            values["core_load"] = load
        values["depth_gap"] = _gap(samples, regulars)
        if values["changes"] is not None:
            previous = week[0][1]
            if today <= counts.keys():
                values["lineup_loss"] = (
                    sum(counts[p] for p in previous) - sum(counts[p] for p in today)
                ) / (11 * eligible)
    return values


def contrasts(home, away):
    def effect(s):
        def product(left, right):
            return left * right if left is not None and right is not None else None

        load = s["core_load"]
        changes = s["changes"] / 11 if s["changes"] is not None else None
        return (
            s["concentration"],
            s["depth_gap"],
            load,
            s["starter_load"],
            changes,
            s["lineup_loss"],
            product(load, s["concentration"]),
            product(changes, s["depth_gap"]),
            product(load, s["decider"]),
            s["prior_decider_tempo"],
            s["next_decider_tempo"],
        )

    return tuple(
        h - a if h is not None and a is not None else None
        for h, a in zip(effect(home), effect(away), strict=True)
    )
