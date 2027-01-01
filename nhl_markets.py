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
    home_win: float | None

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
        if self.home_win is not None:
            # A regulation tie always ends with a margin of one after OT/SO.
            probs["handicap:-1.5"] = skellam.sf(1, h, a)
            probs["handicap:+1.5"] = skellam.sf(-2, h, a)
        probs["both:2"] = poisson.sf(1, h) * poisson.sf(1, a)
        if self.home_win is not None:
            probs["winner"] = self.home_win
        result = [
            Line(k, float(p), bool(p > 0.5))
            for k, p in probs.items()
            if 0 < p < 1 and not math.isclose(p, 0.5, abs_tol=1e-12)
        ]
        # Compare the same model favourite to its 60-minute draw cover.
        if self.home_win is not None and not math.isclose(self.home_win, 0.5, abs_tol=1e-12):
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


def regulation_snapshots(snapshots, now, target_date):
    """Only projections without a full-game contract. Keep original evidence intact."""
    from team_sport_forecasts import automatic_team_sport_day

    return [s.to_dict() for s in snapshots
            if (f := s.team_sport_forecast) is not None and f.provider == "NHL"
            and f.sport == "ice_hockey" and s.competition == "NHL"
            and f.p_home is None and f.p_home_regulation is not None
            and automatic_team_sport_day(starts_at=s.starts_at, now=now,
                                         target_date=target_date, sport=f.sport, provider=f.provider)]


def regulation_models(raw, now):
    """Read the separate nhl_regulation_v1 list, never synthesize H2H candidates."""
    from riskobet_automation import snapshot_from_dict
    from riskobet_domain import FactorRole
    from sports_prematch import MIN_TRAINING_GAMES, MIN_TEAM_GAMES

    if not isinstance(raw, (list, tuple)):
        return ()
    groups = defaultdict(list)
    for row in raw:
        try:
            snapshot = snapshot_from_dict(row)
            f = snapshot.team_sport_forecast
            if (not f or row.get("snapshot_id") != snapshot.snapshot_id
                    or f.provider != "NHL" or f.sport != "ice_hockey" or snapshot.competition != "NHL"
                    or f.model_version != MODEL_VERSION or f.p_home is not None or not f.missing
                    or not all(k.isdecimal() for k in (f.provider_event_id, f.home_id, f.away_id))
                    or f.training_games < MIN_TRAINING_GAMES or min(f.home_games, f.away_games) < MIN_TEAM_GAMES
                    or not f.modeled_at <= now < f.starts_at or f.latest_result_observed_at is None
                    or not any(factor.role == FactorRole.MODEL for factor in snapshot.factors)
                    or any(factor.fresh_until < now for factor in snapshot.factors)):
                continue
            h, a = rates(f.p_home_regulation, f.p_draw_regulation)
            groups[f.provider_event_id].append(Forecast(
                f.provider_event_id, f.starts_at, f.home_id, f.away_id, f.home, f.away,
                f.modeled_at, f.model_input_hash, h, a, None))
        except (ArithmeticError, KeyError, TypeError, ValueError, AttributeError):
            continue
    return tuple(items[0] for items in groups.values() if len(items) == 1)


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
