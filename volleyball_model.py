"""Price-blind best-of-five set model from the 2026-12-20 volleyball study."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import numpy as np
from scipy.special import expit

LEAGUE_IDS = frozenset({63, 66, 97, 113, 162, 172})
_ZURICH = ZoneInfo("Europe/Zurich")
_PERIODS = ("first", "second", "third", "fourth", "fifth")
_MIN_TEAM_GAMES = 8
_WINDOW_DAYS = 365
_HALF_LIFE_DAYS = 180
_TEAM_RIDGE = 2.0
_HOME_RIDGE = 4.0
# Fit on 2022/23 alone. See docs/audits/2026-12-22-volleyball-feste-maerkte.md.
_SWEEP_FACTOR = 2.1559687233433844


@dataclass(frozen=True)
class Game:
    game_id: int
    league_id: int
    season: int
    kickoff: datetime
    home_id: int
    away_id: int
    home_name: str
    away_name: str
    periods: tuple[tuple[int, int], ...] = ()
    week: str | None = None

    @property
    def day(self) -> date:
        return self.kickoff.astimezone(_ZURICH).date()

    @property
    def status(self) -> str:
        return "FT" if self.periods else "NS"

    @property
    def home_sets(self) -> int | None:
        return sum(h > a for h, a in self.periods) if self.periods else None

    @property
    def away_sets(self) -> int | None:
        return sum(a > h for h, a in self.periods) if self.periods else None

    @property
    def pairing(self) -> tuple[date, int, int]:
        return self.day, min(self.home_id, self.away_id), max(self.home_id, self.away_id)

    def __post_init__(self):
        ids = self.game_id, self.league_id, self.home_id, self.away_id, self.season
        if (any(type(i) is not int or i <= 0 for i in ids)
                or self.home_id == self.away_id or self.league_id not in LEAGUE_IDS
                or not 1000 <= self.season <= 9999
                or not isinstance(self.kickoff, datetime) or self.kickoff.utcoffset() is None
                or not all(isinstance(n, str) and n.strip() for n in (self.home_name, self.away_name))):
            raise ValueError("Invalid volleyball fixture")
        if not isinstance(self.periods, tuple) or len(self.periods) not in (0, 3, 4, 5):
            raise ValueError("Not a best-of-five match")
        home = away = 0
        for i, period in enumerate(self.periods):
            if (not isinstance(period, tuple) or len(period) != 2
                    or any(type(n) is not int or n < 0 for n in period)
                    or max(home, away) >= 3
                    or max(period) != max(15 if i == 4 else 25, min(period) + 2)):
                raise ValueError("Invalid volleyball set")
            home += period[0] > period[1]
            away += period[0] < period[1]
        if self.periods and max(home, away) != 3:
            raise ValueError("Unfinished volleyball match")


def unambiguous_games(games: list[Game], *, ids: Counter[int] | None = None) -> list[Game]:
    """Reject every conflicting fixture before filtering by status or model eligibility."""
    if ids is None:
        ids = Counter(g.game_id for g in games)
    pairs = Counter((g.league_id, g.pairing) for g in games)

    def appearances(g):
        at = g.kickoff.astimezone(UTC)
        return (g.league_id, at, g.home_id), (g.league_id, at, g.away_id)

    slots = Counter(slot for g in games for slot in appearances(g))
    return [g for g in games if ids[g.game_id] == pairs[g.league_id, g.pairing] == 1
            and all(slots[slot] == 1 for slot in appearances(g))]


def _text(value) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def parse_game(raw: dict) -> Game | None:
    """Validate a scheduled or completed API-Volleyball game, never partial results."""
    try:
        status = raw["status"]["short"]
        if status not in ("NS", "FT"):
            return None
        kickoff = datetime.fromisoformat(raw["date"])
        if (kickoff.utcoffset() is None or type(raw["timestamp"]) is not int
                or kickoff.timestamp() != raw["timestamp"]):
            return None
        league = raw["league"]
        season = league["season"]
        if isinstance(season, str) and len(season) == 4 and season.isascii() and season.isdecimal():
            season = int(season)
        teams = raw["teams"]
        home, away = teams["home"], teams["away"]
        scores = raw["scores"]
        result = scores["home"], scores["away"]
        if status == "FT" and any(type(n) is not int for n in result):
            return None
        if status == "NS" and result != (None, None):
            return None
        periods = []
        for key in _PERIODS:
            period = raw["periods"][key]
            points = period["home"], period["away"]
            if status == "FT" and len(periods) < sum(result):
                periods.append(points)
            elif points != (None, None):
                return None
        game = Game(raw["id"], league["id"], season, kickoff, home["id"], away["id"],
                    _text(home["name"]), _text(away["name"]), tuple(periods), _text(raw.get("week")) or None)
        return game if (game.home_sets, game.away_sets) == result else None
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


@dataclass(frozen=True)
class Market:
    kind: str
    side: str
    line: float | None
    probability: float


@dataclass(frozen=True)
class Forecast:
    home_set_probability: float
    neutral_home_set_probability: float
    home_logit: float
    home_games: int
    away_games: int
    h2h_home_wins: int
    h2h_away_wins: int
    latest_day: date
    scorelines: dict[tuple[int, int], float]
    markets: tuple[Market, ...]


def scorelines(p: float) -> dict[tuple[int, int], float]:
    """Exact stopped-match distribution for one common home set probability."""
    if not 0 <= p <= 1:
        raise ValueError("Invalid set probability")
    q = 1 - p
    return {
        (3, 0): p**3, (3, 1): 3 * p**3 * q, (3, 2): 6 * p**3 * q**2,
        (0, 3): q**3, (1, 3): 3 * q**3 * p, (2, 3): 6 * q**3 * p**2,
    }


def set_markets(p: float) -> tuple[Market, ...]:
    return _markets(p, scorelines(p))


def _markets(p, scores):
    markets = []
    for side, prob in (("home", p), ("away", 1 - p)):
        # Handicap belongs to the named side: +1.5 covers a 2:3 loss.
        margins = {(h - a if side == "home" else a - h): weight for (h, a), weight in scores.items()}
        markets.append(Market("winner", side, None, sum(w for m, w in margins.items() if m > 0)))
        markets.append(Market("first_set", side, None, prob))
        for line in (-2.5, -1.5, 1.5, 2.5):
            covered = sum(w for m, w in margins.items() if m + line > 0)
            markets.append(Market("set_handicap", side, line, covered))
    for line in (3.5, 4.5):
        over = sum(w for (h, a), w in scores.items() if h + a > line)
        markets.append(Market("total_sets", "over", line, over))
        markets.append(Market("total_sets", "under", line, 1.0 - over))
    return tuple(markets)


def calibrate_sets(fit: Forecast) -> Forecast:
    """Reallocate 3:0 vs 3:2 within each winner, preserving 3:1 and win probabilities."""
    p = fit.home_set_probability
    scores = scorelines(p)
    for sweep, fifth, loss in (((3, 0), (3, 2), 1 - p), ((0, 3), (2, 3), p)):
        mass = scores[sweep] + scores[fifth]
        # Conditional on these two outcomes the old weights are 1 : 6*loss².
        ratio = 6 * loss**2
        scores[sweep] = mass * (_SWEEP_FACTOR / (_SWEEP_FACTOR + ratio))
        scores[fifth] = mass * (ratio / (_SWEEP_FACTOR + ratio))
    # Preserve exact winner probabilities (including at the 60% boundary)
    # and the original ordering; never bind a line by array position.
    updated = {(m.kind, m.side, m.line): m for m in _markets(p, scores)}
    markets = tuple(m if m.kind in ("winner", "first_set") else updated[m.kind, m.side, m.line]
                    for m in fit.markets)
    return replace(fit, scorelines=scores, markets=markets)


_PROFILE_THRESHOLD = .60


def lead_markets(fit: Forecast, available: Iterable[Market]) -> tuple[Market, ...]:
    """Keep the #232 profile fixed; show only available, still-majority calibrated lines."""
    if {m.side for m in fit.markets if m.kind == "winner"} != {"home", "away"}:
        return ()
    profile = set_markets(fit.home_set_probability)
    eligible = {(m.kind, m.side, m.line): m for m in available
                if .5 < m.probability <= 1 and m in fit.markets}
    return tuple(eligible[key] for m in profile_order(profile)
                 if (key := (m.kind, m.side, m.line)) in eligible)


def profile_order(markets: tuple[Market, ...]) -> tuple[Market, ...]:
    """Rank model leads by matchup, never by price or by the easiest superset.

    The complete distribution determines the favourite even when a winner
    was removed by the price floor. Only surviving majority lines can lead.
    """
    winners = {m.side: m.probability for m in markets if m.kind == "winner"}
    if set(winners) != {"home", "away"}:
        return ()
    favorite = max(winners, key=winners.get)
    other = "away" if favorite == "home" else "home"
    eligible = {(m.kind, m.side, m.line): m for m in markets if .5 < m.probability <= 1}
    if winners[favorite] < _PROFILE_THRESHOLD:
        return tuple(sorted((m for m in eligible.values() if m.kind == "total_sets"),
                            key=lambda m: (-m.probability, m.line)))
    order = (
        ("set_handicap", favorite, -2.5),
        ("set_handicap", favorite, -1.5),
        # On the same matches the outright win beat underdog +1.5 in both
        # archived seasons. Keep the handicap available for comparisons.
        ("winner", favorite, None),
        ("set_handicap", other, 1.5),
        ("set_handicap", other, 2.5),
    )
    return tuple(eligible[key] for key in order if key in eligible
                 and (key[1] != favorite or eligible[key].probability >= _PROFILE_THRESHOLD))


def _eligible(game: Game, prior: list[Game], counts: Counter) -> bool:
    if min(counts[game.home_id], counts[game.away_id]) < _MIN_TEAM_GAMES:
        return False
    opponents = defaultdict(set)
    for g in prior:
        opponents[g.home_id].add(g.away_id)
        opponents[g.away_id].add(g.home_id)
    # Two disconnected competitions give no observed comparison.
    seen = {game.home_id}
    pending = [game.home_id]
    while pending:
        new = opponents[pending.pop()] - seen
        seen.update(new)
        pending.extend(new)
    return game.away_id in seen


def _fit(game: Game, prior: list[Game], counts: Counter) -> tuple[float, float] | None:
    index = {team: i for i, team in enumerate(sorted(counts))}
    design = np.zeros((len(prior), len(index) + 1))
    wins = np.empty(len(prior))
    totals = np.empty(len(prior))
    for i, row in enumerate(prior):
        weight = 2 ** (-(game.day - row.day).days / _HALF_LIFE_DAYS)
        design[i, index[row.home_id]] = 1
        design[i, index[row.away_id]] = -1
        design[i, -1] = 1
        wins[i] = weight * row.home_sets
        totals[i] = weight * len(row.periods)
    ridge = np.array([_TEAM_RIDGE] * len(index) + [_HOME_RIDGE])
    theta = np.zeros(len(ridge))
    for _ in range(50):
        p = expit(design @ theta)
        gradient = design.T @ (wins - totals * p) - ridge * theta
        information = design.T @ ((totals * p * (1 - p))[:, None] * design) + np.diag(ridge)
        try:
            delta = np.linalg.solve(information, gradient)
        except np.linalg.LinAlgError:
            return None
        theta += delta
        if np.max(np.abs(delta)) < 1e-10:
            return float(theta[index[game.home_id]] - theta[index[game.away_id]]), float(theta[-1])
    return None


def forecast(game: Game, history: Iterable[Game], *, observed_at: datetime | None = None) -> Forecast | None:
    """Use only earlier Zurich match days. For archive replays ignore the target score."""
    if not isinstance(game, Game):
        return None
    if observed_at is not None and (not isinstance(observed_at, datetime)
                                    or observed_at.utcoffset() is None or observed_at >= game.kickoff):
        return None
    fixtures = [game]
    fixtures.extend(g for g in history if isinstance(g, Game) and g.league_id == game.league_id)
    valid = unambiguous_games(fixtures)
    if game not in valid:
        return None
    prior = [g for g in valid if g.status == "FT" and 1 <= (game.day - g.day).days <= _WINDOW_DAYS
             and (observed_at is None or g.kickoff < observed_at)]
    prior.sort(key=lambda g: (g.day, g.game_id))
    counts = Counter(t for g in prior for t in (g.home_id, g.away_id))
    if not _eligible(game, prior, counts):
        return None
    fit = _fit(game, prior, counts)
    if fit is None:
        return None
    strength_gap, home_effect = fit
    p = float(expit(strength_gap + home_effect))
    meetings = [g for g in prior if {g.home_id, g.away_id} == {game.home_id, game.away_id}]
    home_wins = sum((g.home_id == game.home_id) == (g.home_sets > g.away_sets) for g in meetings)
    return Forecast(
        home_set_probability=p, neutral_home_set_probability=float(expit(strength_gap)), home_logit=home_effect,
        home_games=counts[game.home_id], away_games=counts[game.away_id],
        h2h_home_wins=home_wins, h2h_away_wins=len(meetings) - home_wins, latest_day=prior[-1].day,
        scorelines=scorelines(p), markets=set_markets(p),
    )
