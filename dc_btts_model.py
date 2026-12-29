"""Prospective, price-blind DC & BTTS comparison, never an alternate public pick."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import exp, fsum, isclose, isfinite, log
from zoneinfo import ZoneInfo

from dc_btts_weights import MEAN, SCALE, WEIGHTS

KEYS = tuple(f"RESULT_BTTS_{s}_YES" for s in ("12", "1X", "X2"))
_LEAGUES = frozenset({39, 40, 41, 42, 61, 78, 79, 88, 94, 135, 140, 144, 197, 203})
_ZONE = ZoneInfo("Europe/Zurich")
_TRAINED_BEFORE = datetime(2024, 7, 1, tzinfo=_ZONE)
_SIDES = ("home", "away")
_CSV = "football-data-results-only"


@dataclass
class _Team:
    played: int = 0
    points: int = 0
    goals: int = 0
    scored: int = 0
    conceded: int = 0

    def add(self, x, y):
        self.played += 1
        self.points += 3 if x > y else int(x == y)
        self.goals += x
        self.scored += int(x > 0)
        self.conceded += int(y > 0)


def _clock(meta):
    value = datetime.fromisoformat(meta["date"])
    if value.utcoffset() is None or (
        "timestamp" in meta and value.timestamp() != meta["timestamp"]
    ):
        raise ValueError("ambiguous game clock")
    return value.astimezone(_ZONE)


def _pair(g, *, target=False):
    from challenge_15k import _history_team_identity

    sides = [g["teams"][s] for s in _SIDES]
    source = None if target else g.get("challenge_source")
    if (
        not all(_history_team_identity(t, source) for t in sides)
        or sides[0]["id"] == sides[1]["id"]
    ):
        raise ValueError("ambiguous team identity")
    return tuple(t["id"] for t in sides)


def _table(fixture, history, start, as_of):
    """Earlier days only, through the first repeated ordered pair as in the study."""
    league = fixture["league"]
    season = league["season"]
    events = {fixture["fixture"]["id"]}
    pairs = {_pair(fixture, target=True)}
    appearances = set()
    table = defaultdict(_Team)
    for game in history:
        group = game["league"]
        if group["id"] != league["id"]:
            raise ValueError("mixed competition")
        when = _clock(game["fixture"])
        if when >= start:
            continue
        if group["season"] == season - 1 and when.year in (season - 1, season):
            continue
        meta = game["fixture"]
        event = meta["id"]
        csv = game.get("challenge_source") == _CSV
        status = (meta.get("status") or {}).get("short")
        # The supplied effective law may already include earlier starts today:
        # rejecting is safer than dropping those rows only from the extra features.
        if (
            type(group["season"]) is not int
            or group["season"] != season
            or when.year not in (season, season + 1)
            or when.date() >= start.date()
            or when + timedelta(minutes=90) > as_of
            or (csv and when.date() >= as_of.astimezone(_ZONE).date())
            or type(event) is not int
            or not event
            or event in events
            or csv != (event < 0)
            or not (status == "FT" or csv and status is None)
        ):
            raise ValueError("unverified history")
        pair = _pair(game)
        scores = tuple(game["goals"][s] for s in _SIDES)
        ft = (game.get("score") or {}).get("fulltime")
        keys = {(when.date(), t) for t in pair}
        if (
            pair in pairs
            or keys & appearances
            or any(type(v) is not int or not 0 <= v <= 30 for v in scores)
            or ft is not None
            and tuple(ft[s] for s in _SIDES) != scores
        ):
            raise ValueError("repeated or contradictory result")
        events.add(event)
        pairs.add(pair)
        appearances.update(keys)
        table[pair[0]].add(*scores)
        table[pair[1]].add(*scores[::-1])
    return table


def _features(table, pair, home, away, expected):
    if abs(home - away) < 1e-12 or any(
        i not in table or table[i].played < 5 for i in pair
    ):
        raise ValueError("ambiguous favourite or short season")
    n = sum(t.played for t in table.values())
    mean = sum(t.goals for t in table.values()) / n
    rate = sum(t.scored for t in table.values()) / n
    fav, dog = (table[i] for i in (pair if home > away else pair[::-1]))
    # A third club, level on games and 2-3 points ahead, for each side.
    pressure = all(
        any(
            k not in pair
            and t.played == side.played
            and 2 <= t.points - side.points <= 3
            for k, t in table.items()
        )
        for side in (fav, dog)
    )
    return (
        min((t.goals + 5 * mean) / (t.played + 5) for t in (fav, dog)),
        (fav.conceded + 5 * rate) / (fav.played + 5),
        (dog.scored + 5 * rate) / (dog.played + 5),
        home + away,
        expected,
        min(1.0, min(fav.played, dog.played) / (2 * (len(table) - 1)))
        if pressure
        else 0.0,
    )


def _adjust(raw, x):
    z = [1.0] + [(v - m) / s for v, m, s in zip(x, MEAN, SCALE, strict=True)]
    logits = [
        log(p) + fsum(t * w for t, w in zip(z, coeff, strict=True))
        for p, coeff in zip(raw, zip(*WEIGHTS, strict=True), strict=True)
    ]
    masses = [exp(x - max(logits)) for x in logits]
    total = fsum(masses)
    h, d, a, other = (x / total for x in masses)
    if not all(0 < v < 1 for v in (h, d, a, other)):
        raise ValueError("invalid adjusted law")
    return dict(zip(KEYS, (h + a, h + d, d + a), strict=True))


def predict(fixture, history, result, *, as_of=None):
    """Return the matched incumbent and candidate only if both are available."""
    import challenge_engine as ce
    from football_joint_calibration import ACTIVE_LAW_VERSION

    try:
        if as_of is None:
            as_of = datetime.now(timezone.utc)
        meta, league = fixture["fixture"], fixture["league"]
        start = _clock(meta)
        season = league["season"]
        status = meta["status"]
        if (
            not isinstance(as_of, datetime)
            or as_of.utcoffset() is None
            or not _TRAINED_BEFORE <= as_of < start
            or type(meta["id"]) is not int
            or meta["id"] <= 0
            or type(league["id"]) is not int
            or league["id"] not in _LEAGUES
            or type(season) is not int
            or season < 2024
            or start.year not in (season, season + 1)
            or status.get("short") != "NS"
            or status.get("elapsed") is not None
            or any(fixture.get("goals", {}).get(s) is not None for s in _SIDES)
            or ce._venue_home_edge_unknown(fixture)
            or fixture.get("challenge_senior_national_team")
            or "national_samples" in result
            or "league_strength" in result
            or result.get("model_scope", ce.MODEL_SCOPE_SAME_COMPETITION)
            != ce.MODEL_SCOPE_SAME_COMPETITION
            or result["goal_model"] != ce.GOAL_MODEL_FORM_STRENGTH
            or result["distribution_capture"]["law_version"] != ACTIVE_LAW_VERSION
        ):
            return None
        # This production projector validates calibration, cells and total mass.
        base = ce.supplemental_goal_probabilities(result, keys=KEYS)
        if set(base) != set(KEYS):
            return None
        cells = result["distribution_capture"]["families"]["goals"]["active"][
            "effective_cells"
        ]
        raw = [0.0] * 4
        home = away = 0.0
        for h, a, p in cells:
            raw[3 if not h or not a else 0 if h > a else 1 if h == a else 2] += p
            if h > a:
                home += p
            elif h < a:
                away += p
        means = result["active_lambdas"]
        for i, v in zip((0, 1), means, strict=True):
            if (
                type(v) not in (float, int)
                or not isfinite(v)
                or not isclose(
                    v, fsum(c[i] * c[2] for c in cells), rel_tol=0, abs_tol=1e-10
                )
            ):
                return None
        table = _table(fixture, history, start, as_of)
        x = _features(table, _pair(fixture, target=True), home, away, sum(means))
        return {"base": base, "six": _adjust(raw, x)}
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        ArithmeticError,
        IndexError,
    ):
        return None
