"""Non-level corner tempo for the two prospective v1 comparisons, without prices."""

from datetime import datetime
from math import isfinite
from typing import NamedTuple
from zoneinfo import ZoneInfo

from football_data_history import FOOTBALL_DATA_DIVISIONS
from football_form_comparison import _clock, _path
from live_corner_profile import report

_ZONE = ZoneInfo("Europe/Zurich")


class _Interval(NamedTuple):
    league: int
    season: int | None
    home: int
    away: int
    minutes: int
    home_gain: int
    away_gain: int
    sign: int


def _identity(league, home, away):
    return (all(type(v) is int and 0 < v < 2**63 for v in (league, home, away))
            and league in FOOTBALL_DATA_DIVISIONS and home != away)


def load_profiles(path, *, as_of: datetime) -> tuple[_Interval, ...]:
    """One read-only snapshot, completed and confirmed before the decision."""
    if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("as_of must have a timezone")
    day = as_of.astimezone(_ZONE).date()
    cutoff = _clock(as_of)
    path = _path(path)
    if path is None:
        return ()
    games = {}

    def collect(f, minutes, lead, hc, ac):
        if not lead or not _identity(f["league"], f["home_id"], f["away_id"]):
            return
        # SQL orders the archive's UTC stamps lexically. Check actual instants
        # as well, so a malformed offset cannot move a late result backwards.
        kickoff = datetime.fromisoformat(f["kickoff"])
        if (kickoff.utcoffset() is None or kickoff.astimezone(_ZONE).date() >= day
                or not _clock(kickoff) < _clock(f["result_at"]) <= _clock(f["corners_at"]) < cutoff):
            return
        key = (kickoff, f["id"])
        games.setdefault(key, []).append(_Interval(
            f["league"], f["season"], f["home_id"], f["away_id"],
            minutes, hc, ac, 1 if lead > 0 else -1,
        ))

    report(path, as_of=as_of, on_interval=collect)
    # Match the pilot's addition order, independent of SQLite's fixture order.
    return tuple(row for key in sorted(games) for row in games[key])


def variants(profiles, inputs, *, league: int, season: int, home: int, away: int):
    """Return (raw tempo, role-normalised tempo) v1 features, or no pair."""
    if (not _identity(league, home, away) or type(season) is not int or season <= 0
            or not isinstance(inputs, (tuple, list)) or len(inputs) != 33
            or not all(type(v) in (int, float) and isfinite(v) for v in inputs)):
        return None
    records = {home: [], away: []}
    exposure = 0
    corners = {-1: 0, 1: 0}
    for r in profiles:
        if r.home not in records and r.away not in records:
            exposure += r.minutes
            corners[r.sign] += r.home_gain
            corners[-r.sign] += r.away_gain
        elif r.league == league and r.season == season:
            if r.home in records:
                records[r.home].append((r.minutes, r.home_gain, r.away_gain, r.sign))
            if r.away in records:
                records[r.away].append((r.minutes, r.away_gain, r.home_gain, -r.sign))
    if not exposure or not min(corners.values()) or not all(records.values()):
        return None

    pace = sum(corners.values()) / (2 * exposure)
    factors = {s: pace / (n / exposure) for s, n in corners.items()}
    raw, state = list(inputs), list(inputs)
    # v1: adjust only season for/against, never the adjacent venue fields.
    for team, offset in ((home, 12), (away, 16)):
        samples = records[team]
        duration = sum(row[0] for row in samples)
        for j in (0, 1):
            total = adjusted = 0.
            for _, own, against, sign in samples:
                n = (own, against)[j]
                total += n
                adjusted += n * factors[sign if j == 0 else -sign]
            slot = offset + j
            raw[slot] = (90 * inputs[slot] + 90 * total) / (90 + duration)
            state[slot] = (90 * inputs[slot] + 90 * adjusted) / (90 + duration)
    return tuple(raw), tuple(state)
