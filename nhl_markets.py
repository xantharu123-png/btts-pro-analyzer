"""Line projections of the native NHL regulation model. No price or result input."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import math

from scipy.optimize import root
from scipy.stats import poisson, skellam

from scanners.completed_history import utc_time
from sports_prematch import MODEL_VERSION
from team_sport_forecasts import SOURCE, valid_research_row


@dataclass(frozen=True)
class Line:
    key: str
    chance: float  # home, over, or yes, before the direction decision
    positive: bool

    @property
    def probability(self):
        return self.chance if self.positive else 1 - self.chance

    def occurred(self, score):
        h, a, home_won = score
        kind, _, number = self.key.partition(":")
        if kind == "winner":
            return home_won
        if kind == "double":
            return h >= a if self.positive else h > a
        if kind == "handicap":
            return h + float(number) > a
        if kind == "both":
            return min(h, a) >= 2
        return {"home": h, "away": a, "total": h + a}[kind] > float(number)

    def hit(self, score):
        return self.occurred(score) == self.positive


@dataclass(frozen=True)
class Forecast:
    event: str
    start: datetime
    home_id: str
    away_id: str
    home: str
    away: str
    modeled: datetime
    input_hash: str
    home_goals: float
    away_goals: float
    home_win: float

    @property
    def identity(self):
        return (
            self.event,
            self.start.isoformat(),
            self.home_id,
            self.away_id,
            self.home,
            self.away,
        )

    @lru_cache(maxsize=256)
    def markets(self):
        h, a = self.home_goals, self.away_goals
        probs = {}
        for team, mean in (("home", h), ("away", a)):
            for threshold in (1, 2, 3):
                probs[f"{team}:{threshold}.5"] = poisson.sf(threshold, mean)
        for threshold in range(4, 8):
            probs[f"total:{threshold}.5"] = poisson.sf(threshold, h + a)
        # A regulation tie always ends with a margin of one after OT/SO.
        probs["handicap:-1.5"] = skellam.sf(1, h, a)
        probs["handicap:+1.5"] = skellam.sf(-2, h, a)
        probs["both:2"] = poisson.sf(1, h) * poisson.sf(1, a)
        probs["winner"] = self.home_win
        result = [
            Line(k, float(p), bool(p > 0.5))
            for k, p in probs.items()
            if 0 < p < 1 and not math.isclose(p, 0.5, abs_tol=1e-12)
        ]
        # Compare the same model favourite to its 60-minute draw cover.
        if not math.isclose(self.home_win, 0.5, abs_tol=1e-12):
            fav = self.home_win > 0.5
            result.append(
                Line("double", float(skellam.sf(-1 if fav else 0, h, a)), fav)
            )
        return tuple(result)

    def score(self, row):
        if not row:
            return None
        seen = utc_time(row.get("result_observed_at"))
        if (
            row.get("provider") != "NHL"
            or row.get("sport") != "ice_hockey"
            or row.get("competition") != "NHL"
            or row.get("status") != "completed"
            or row.get("result_scope") != "including_overtime_shootout"
            or (
                row.get("event_id"),
                row.get("home_team_id"),
                row.get("away_team_id"),
                row.get("home_team"),
                row.get("away_team"),
            )
            != (self.event, self.home_id, self.away_id, self.home, self.away)
            or utc_time(row.get("start_time")) != self.start
            or not seen
            or seen <= self.start
        ):
            return None
        h, a = row.get("home_score"), row.get("away_score")
        period = row.get("last_period_type")
        if (
            not all(type(x) is int and x >= 0 for x in (h, a))
            or h == a
            or row.get("winner_side") != ("home" if h > a else "away")
        ):
            return None
        if period == "REG":
            return h, a, h > a
        if period in ("OT", "SO") and abs(h - a) == 1:
            return min(h, a), min(h, a), h > a
        return None


@lru_cache(maxsize=512)
def rates(home, draw):
    """Recover both unrounded Poisson means from the two saved Skellam masses.

    This is the inverse of sports_prematch._predict, not a new fit. Never
    parse the rounded display string or assume that a full-time win is REG.
    """
    if not 0 < home < 1 - draw < 1:
        raise ValueError("missing NHL regulation masses")

    def residual(log_rates):
        h, a = map(math.exp, log_rates)
        return skellam.sf(0, h, a) - home, skellam.pmf(0, h, a) - draw

    fit = root(residual, (1.0, 1.0), tol=1e-11)
    h, a = map(math.exp, fit.x)
    if (
        not fit.success
        or not (0 < h < 100 and 0 < a < 100)
        or not all(abs(v) < 1e-10 for v in residual(fit.x))
    ):
        raise ValueError("cannot verify NHL regulation model")
    return h, a


def models(rows, now):
    """One fully bound pregame forecast per native event, never a price-only row."""
    groups = defaultdict(list)
    for row in rows:
        if (
            row.get("source") == SOURCE
            and row.get("fixture_source") == "NHL"
            and row.get("competition") == "NHL"
            and isinstance(row.get("provider_event_id"), str)
        ):
            groups[row["provider_event_id"]].append(row)
    result = []
    for event, pair in groups.items():
        try:
            if (
                len(pair) != 2
                or not event.isdecimal()
                or not all(valid_research_row(r, now=now) for r in pair)
                or pair[0]["team_sport_snapshot"] != pair[1]["team_sport_snapshot"]
                or pair[0]["selection"] == pair[1]["selection"]
            ):
                continue
            f = pair[0]["team_sport_snapshot"]["team_sport_forecast"]
            start, modeled = utc_time(f["starts_at"]), utc_time(f["modeled_at"])
            if (
                f["provider"] != "NHL"
                or f["model_version"] != MODEL_VERSION
                or f["sport"] != "ice_hockey"
                or not all(f[k].isdecimal() for k in ("home_id", "away_id"))
                or not modeled <= now < start
            ):
                continue
            h, a = rates(f["p_home_regulation"], f["p_draw_regulation"])
            result.append(
                Forecast(
                    event,
                    start,
                    f["home_id"],
                    f["away_id"],
                    f["home"],
                    f["away"],
                    modeled,
                    f["model_input_hash"],
                    h,
                    a,
                    f["p_home"],
                )
            )
        except (ArithmeticError, KeyError, TypeError, ValueError, AttributeError):
            continue
    return tuple(result)
