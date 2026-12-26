"""Cross-competition football calendar. All inputs must carry original receipt clocks."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import groupby
from zoneinfo import ZoneInfo
import re

from context_sources.football import _detail_event
from football_week_roster import roster_features


WEEK = timedelta(days=7)
HISTORY = timedelta(days=70)
ZURICH = ZoneInfo("Europe/Zurich")
FEATURES = (
    "recent_tempo",
    "previous_switch",
    "next_tempo",
    "next_switch",
    "minutes",
    "rotation",
    "previous_rotation",
    "following_decider",
    "preceding_decider",
    "decider_load",
    "decider_rotation",
)


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("calendar needs an aware observation clock")
    return value.astimezone(timezone.utc)


def phase(stage):
    """Observable tournament stage, not inferred motivation or an assertion of must-win."""
    if not isinstance(stage, str):
        return None
    if re.fullmatch(
        r"(?:Regular Season|Group Stage|League Stage) - [1-9][0-9]?", stage
    ):
        return False
    if re.fullmatch(
        r"(?:Final|Semi-finals|Quarter-finals|Round of (?:16|32|64)|Play-?offs"
        r"|Relegation Round|Championship Round)(?: - [1-9][0-9]?)?",
        stage,
        re.I,
    ):
        return True
    return None


def binding(d):
    f = d["fixture"]
    return (
        f["id"],
        utc(f["date"]),
        d["league"]["id"],
        d["teams"]["home"]["id"],
        d["teams"]["away"]["id"],
    )


class Calendar:
    def __init__(self):
        self.by_team = defaultdict(set)
        self.revisions = defaultdict(list)

    def add(self, detail, received):
        event = _detail_event(detail)
        key = binding(detail)
        when = utc(received)
        if event["status"] == "completed" and when <= key[1]:
            raise ValueError("early final")
        if detail["fixture"]["status"]["short"] == "NS" and any(
            detail["goals"].get(side) is not None for side in ("home", "away")
        ):
            raise ValueError("future score")
        for team in key[3:]:
            self.by_team[team].add(key[0])
        self.revisions[key[0]].append((when, key, detail))

    def _at(self, fid, cutoff):
        known = [x for x in self.revisions.get(fid, ()) if x[0] <= cutoff]
        if not known:
            return None
        known.sort(key=lambda x: x[0], reverse=True)
        when, key, current = known[0]
        status = current["fixture"]["status"]["short"]
        # Preserve richer evidence only within the same uninterrupted revision.
        for at, entries in groupby(known, key=lambda item: item[0]):
            batch = list(entries)
            if any(
                k != key
                or d["fixture"]["status"]["short"] != status
                or d["goals"] != current["goals"]
                or d["league"].get("season") != current["league"].get("season")
                or d["league"].get("round") != current["league"].get("round")
                for _, k, d in batch
            ):
                if at == when:
                    raise ValueError("conflicting calendar revision")
                break
            # A schedule row omits the key; an explicit [] withdraws both XIs.
            roster = [d for _, _, d in batch if "lineups" in d]
            if roster:
                first = roster[0]
                if any(
                    d["lineups"] != first["lineups"]
                    or d.get("players") != first.get("players")
                    for d in roster[1:]
                ):
                    raise ValueError("conflicting starting XI")
                return first
        return current

    def sides(self, target, *, squad=False):
        start, cutoff = utc(target["kickoff"]), utc(target["captured_at"])
        fid, league = target["fixture_id"], target["league_id"]
        home, away = target["home_id"], target["away_id"]
        if (
            cutoff >= start
            or home == away
            or any(type(x) is not int or x <= 0 for x in (fid, league, home, away))
        ):
            raise ValueError("unbound target")
        current = self._at(fid, cutoff)
        if current and (
            binding(current) != (fid, start, league, home, away)
            or current["fixture"]["status"]["short"] != "NS"
        ):
            raise ValueError("target changed")
        today = phase(current["league"].get("round")) if current else None

        def side(team):
            past, future = [], []
            history = {}
            # A gap truncates the roster history, not just the disputed row.
            blocked_through = datetime.min.replace(tzinfo=timezone.utc)
            unresolved = False
            unknown_next = False
            seen = {start}
            for other in self.by_team.get(team, set()) - {fid}:
                try:
                    d = self._at(other, cutoff)
                except ValueError:
                    # Never promote a different appointment over a disputed one.
                    for when, key, _ in self.revisions[other]:
                        if when > cutoff or team not in key[3:]:
                            continue
                        if squad and key[1] <= start:
                            blocked_through = max(blocked_through, key[1])
                        if abs(key[1] - start) <= WEEK:
                            unresolved |= key[1] <= start
                            unknown_next |= key[1] >= start
                    continue
                if d is None:
                    continue
                _, at, _, h, a = binding(d)
                if team not in (h, a):
                    continue
                short = d["fixture"]["status"]["short"]
                completed = short in ("FT", "PEN", "AET")
                if squad and start - HISTORY <= at < start:
                    if completed and at not in history:
                        history[at] = d
                    elif short != "CANC":
                        blocked_through = max(blocked_through, at)
                if abs(at - start) > WEEK:
                    continue
                if at < start and completed:
                    past.append((at, d))
                elif at < start and short not in ("PST", "TBD", "CANC"):
                    unresolved = True
                    continue
                elif at >= start and short == "NS":
                    # Discovery runs daily. A fixture from an older report may
                    # have vanished from today's NS list after a postponement.
                    if not any(
                        when <= cutoff
                        and when.astimezone(ZURICH).date()
                        == cutoff.astimezone(ZURICH).date()
                        and key == binding(d)
                        for when, key, _ in self.revisions[other]
                    ):
                        unknown_next = True
                        continue
                    future.append((at, d))
                else:
                    continue
                if at in seen:
                    raise ValueError("simultaneous fixtures for team")
                seen.add(at)
            past.sort(reverse=True)
            if unresolved:
                past = []
            future.sort()
            if unknown_next:
                future = []
            result = roster_features(team, [d for _, d in past], current)
            result.update(past=len(past), future=len(future), decider=today)
            if squad:
                result["history"] = [
                    history[at]
                    for at in sorted(history, reverse=True)[:10]
                    if at > blocked_through
                ]
            for games, label, prefix in (
                (past, "last", "prior"),
                (future, "next", "next"),
            ):
                result[label + "_hours"] = (
                    abs(games[0][0] - start).total_seconds() / 3600 if games else None
                )
                result[prefix + "_switch"] = (
                    games[0][1]["league"]["id"] != league if games else None
                )
                stages = [phase(d["league"].get("round")) for _, d in games]
                result[prefix + "_decider"] = stages[0] if stages else None
                # Additional games count, with closer appointments weighted more.
                weights = [
                    1 / (1 + abs(at - start) / timedelta(days=1)) for at, _ in games
                ]
                result[prefix + "_tempo"] = sum(weights) if weights else None
                result[prefix + "_decider_tempo"] = (
                    sum(w for w, stage in zip(weights, stages, strict=True) if stage)
                    if stages and None not in stages
                    else None
                )
            return result

        return side(home), side(away)


def inputs(home, away):
    """Symmetric contrasts only where both sides have comparable evidence."""

    def vector(r):
        def ratio(key, scale):
            return r[key] / scale if r[key] is not None else None

        def interaction(key, x):
            return float(r[key]) * x if r[key] is not None and x is not None else None

        rotation = ratio("changes", 11)
        return (
            r["prior_tempo"],
            r["prior_switch"],
            r["next_tempo"],
            r["next_switch"],
            ratio("minutes", 90),
            rotation,
            ratio("previous_changes", 11),
            interaction("next_decider", r["next_tempo"]),
            interaction("prior_decider", r["prior_tempo"]),
            interaction("decider", r["prior_tempo"]),
            interaction("decider", rotation),
        )

    return tuple(
        h - a if h is not None and a is not None else None
        for h, a in zip(vector(home), vector(away), strict=True)
    )
