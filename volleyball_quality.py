"""Score-aware volleyball. Fixed daily hybrid, training only in the offline replay."""
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from math import isclose, isfinite, sqrt

import numpy as np
from scipy.special import expit, logit

from volleyball_model import (
    Forecast, Game, _HALF_LIFE_DAYS, _WINDOW_DAYS, _markets, calibrate_sets, forecast,
    scorelines, set_markets, unambiguous_games,
)


@dataclass(frozen=True)
class Record:
    close_wins: int
    close_losses: int
    fifth_wins: int
    fifth_losses: int
    balance: float
    frequency: float
    deciding_balance: float


@dataclass(frozen=True)
class Features:
    fixture: Game
    base: Forecast
    home: Record
    away: Record
    points: float
    league_home: float
    team_home: float

    @property
    def close_balance(self):
        return self.home.balance - self.away.balance

    @property
    def close_frequency(self):
        return self.home.frequency - self.away.frequency

    @property
    def deciders(self):
        return self.home.deciding_balance - self.away.deciding_balance

    def inputs(self, *, neutral=False):
        strength = self.base.neutral_home_set_probability if neutral else self.base.home_set_probability
        return (float(logit(strength)), self.points if neutral else self.points + self.league_home,
                0. if neutral else self.team_home, self.close_balance, self.close_frequency)


@dataclass(frozen=True)
class Params:
    normal: tuple[float, ...]
    fifth: tuple[float, float]

    def __post_init__(self):
        if (len(self.normal) != 7 or len(self.fifth) != 2
                or not all(isfinite(w) for w in (*self.normal, *self.fifth))):
            raise ValueError("Invalid set model coefficients")


# Fitted once on 796 matches in 2022/23. The hybrid only uses normal;
# fifth is recorded exclusively to reproduce the rejected first candidate.
HYBRID_PARAMS = Params(
    (0.5107151673263224, 0.7431457922823327, 0.4598133804314237, 0.3519811196319982,
     -0.3946733912542649, 0.33810912379606445, 0.4766999635999962),
    (-0.7634124336879529, 0.4985802862360738),
)


@dataclass(frozen=True)
class HybridForecast(Forecast):
    prior_home_set_probability: float


def _record(team, rows, weights):
    wins = losses = tie_wins = tie_losses = 0
    balance = frequency = deciding = 0.
    sets, fifths = 12., 8.
    for row, w in zip(rows, weights, strict=True):
        if team not in (row.home_id, row.away_id):
            continue
        sets += w * len(row.periods)
        for i, (h, a) in enumerate(row.periods):
            won = (h > a) == (team == row.home_id)
            if abs(h - a) == 2:
                wins += won
                losses += not won
                balance += w if won else -w
                frequency += w
            if i == 4:
                tie_wins += won
                tie_losses += not won
                deciding += w if won else -w
                fifths += w
    return Record(wins, losses, tie_wins, tie_losses, balance / sets,
                  frequency / sets, deciding / fifths)


def features(game: Game, history: Iterable[Game], base: Forecast) -> Features:
    """Ridge point ratings against opponents, with a pooled and team venue term."""
    if game.periods or not isinstance(base, Forecast):
        raise ValueError("Expected a scheduled game with its raw forecast")
    rows = [g for g in history if g.league_id == game.league_id and g.periods
            and 1 <= (game.day - g.day).days <= _WINDOW_DAYS]
    rows.sort(key=lambda g: (g.day, g.game_id))
    counts = Counter(t for g in rows for t in (g.home_id, g.away_id))
    if (not rows or len(unambiguous_games([game, *rows])) != len(rows) + 1
            or (counts[game.home_id], counts[game.away_id], rows[-1].day) !=
               (base.home_games, base.away_games, base.latest_day)):
        raise ValueError("History does not match baseline")
    index = {t: i for i, t in enumerate(sorted(counts))}
    n = len(index)
    design = np.zeros((len(rows), 2*n+1))
    point_diff = np.empty(len(rows))
    rallies = np.empty(len(rows))
    weights = []
    for i, g in enumerate(rows):
        weights.append(2 ** (-(game.day - g.day).days / _HALF_LIFE_DAYS))
        design[i, index[g.home_id]] = 1.
        design[i, index[g.away_id]] = -1.
        design[i, n + index[g.home_id]] = 1.
        design[i, -1] = 1.
        point_diff[i] = sum(h - a for h, a in g.periods)
        rallies[i] = sum(h + a for h, a in g.periods)
    ridge = np.diag([12.]*n + [100.]*n + [24.])
    weighted = design.T * (rallies * weights / 45.)
    theta = np.linalg.solve(weighted @ design + ridge, weighted @ (10. * point_diff / rallies))
    h, a = index[game.home_id], index[game.away_id]
    return Features(game, base, _record(game.home_id, rows, weights),
                    _record(game.away_id, rows, weights), float(theta[h]-theta[a]),
                    float(theta[-1]), float(theta[n+h]))


def _state(gap):
    return int(gap == 1) - int(gap == -1), int(gap == 2) - int(gap == -2)


def _fit(rows, prior):
    """Penalized binomial likelihood, with an optional fixed logit offset."""
    design, outcome, offset = map(np.asarray, zip(*rows, strict=True))
    if not 0 < outcome.sum() < len(rows):
        raise ValueError("Both outcomes required")
    beta = np.array(prior, dtype=float)
    for _ in range(50):
        p = expit(offset + design @ beta)
        gradient = design.T @ (outcome - p) - 4. * (beta - prior)
        info = (design.T * (p * (1. - p))) @ design + 4. * np.eye(len(prior))
        step = np.linalg.solve(info, gradient)
        beta += step
        if np.max(np.abs(step)) < 1e-10:
            return tuple(map(float, beta))
    raise ValueError("Set fit did not converge")


def train(samples: list[tuple[Features, Game]]) -> Params:
    """Only the first season can train coefficients. Set state is pre-set."""
    normal = []
    fifths = []
    seen = set()
    for f, game in samples:
        if (game.season != 2022 or not game.periods or game.game_id in seen
                or replace(game, periods=()) != f.fixture):
            raise ValueError("Unexpected or duplicate training match")
        seen.add(game.game_id)
        gap = 0
        for i, (h, a) in enumerate(game.periods):
            if i == 4:
                fifths.append((f, h > a))
            else:
                normal.append(((*f.inputs(), *_state(gap)), h > a, 0.))
            gap += 1 if h > a else -1
    if not fifths:
        raise ValueError("No training deciders")
    coeff = _fit(normal, (1., 0., 0., 0., 0., 0., 0.))
    last = []
    for f, won in fifths:
        z = float(np.dot(f.inputs(), coeff[:5]))
        last.append(((z, f.deciders), won, sqrt(15/25) * z))
    return Params(coeff, _fit(last, (0., 0.)))


def _chance(h, a, z, fifth, params):
    return (fifth if h == a == 2 else
            float(expit(z + np.dot(params.normal[5:], _state(h-a)))))


def _distribution(z, fifth, params):
    """Integrate the possible set states, never the actual match trajectory."""
    if not 0. < fifth < 1.:
        raise ValueError("Invalid decider probability")
    final = Counter()
    pending = {(0, 0): 1.}
    for _ in range(5):
        following = Counter()
        for (h, a), mass in pending.items():
            q = _chance(h, a, z, fifth, params)
            for pair, weight in (((h+1, a), q), ((h, a+1), 1-q)):
                bucket = final if 3 in pair else following
                bucket[pair] += mass * weight
        pending = following
    if (len(final) != 6 or not all(0 < p < 1 for p in final.values())
            or not isclose(sum(final.values()), 1., abs_tol=1e-12, rel_tol=0)):
        raise ValueError("Invalid match probabilities")
    return dict(final)


def predict(base: Forecast, f: Features, params: Params) -> Forecast:
    return _predict(base, f, params, use_prior_decider=False)


def predict_hybrid(base: Forecast, f: Features, params: Params) -> Forecast:
    """Keep the previous model's conditional split at 2:2, never its frequency."""
    return _predict(base, f, params, use_prior_decider=True)


def _predict(base, f, params, *, use_prior_decider):
    if base != f.base:
        raise ValueError("Unrelated baseline forecast")
    z = float(np.dot(f.inputs(), params.normal[:5]))
    neutral = float(np.dot(f.inputs(neutral=True), params.normal[:5]))
    p = float(expit(z))
    if use_prior_decider:
        fit = replace(base, home_set_probability=p, neutral_home_set_probability=float(expit(neutral)),
                      home_logit=z-neutral)
        return _hybrid(fit, base.home_set_probability, params)
    fifth = float(expit((sqrt(15/25) + params.fifth[0])*z + params.fifth[1]*f.deciders))
    # Match v3 on the same opening probability after float serialization.
    scores = _distribution(float(logit(p)), fifth, params)
    return replace(base, home_set_probability=p, neutral_home_set_probability=float(expit(neutral)),
                   home_logit=z-neutral, scorelines=scores, markets=_markets(p, scores))


def _decider(fit, prior):
    if type(prior) is not float or not 0 < prior < 1:
        raise ValueError("Missing prior set probability")
    raw = replace(fit, home_set_probability=prior, markets=set_markets(prior), scorelines=scorelines(prior))
    old = calibrate_sets(raw).scorelines
    if min(old[3, 2], old[2, 3]) <= 0:
        raise ValueError("Missing baseline decider probabilities")
    return old[3, 2] / (old[3, 2] + old[2, 3])


def _hybrid(fit, prior, params):
    p = fit.home_set_probability
    if type(p) is not float or not 0 < p < 1:
        raise ValueError("Invalid opening probability")
    scores = _distribution(float(logit(p)), _decider(fit, prior), params)
    return HybridForecast(**{**vars(fit), "prior_home_set_probability": prior,
                             "scorelines": scores, "markets": _markets(p, scores)})


def rebuild_hybrid(fit: Forecast, prior_home_set_probability: float) -> HybridForecast:
    """V3 cards store both probabilities. No remodelling or external data on read."""
    return _hybrid(fit, prior_home_set_probability, HYBRID_PARAMS)


def hybrid_paths(fit: HybridForecast) -> dict[tuple[bool, ...], float]:
    if not isinstance(fit, HybridForecast) or fit != rebuild_hybrid(fit, fit.prior_home_set_probability):
        raise ValueError("Inconsistent hybrid forecast")
    z = float(logit(fit.home_set_probability))
    fifth = _decider(fit, fit.prior_home_set_probability)
    paths = {}

    def visit(h, a, path, mass):
        if h == 3 or a == 3:
            paths[path] = mass
            return
        p = _chance(h, a, z, fifth, HYBRID_PARAMS)
        visit(h+1, a, (*path, True), mass*p)
        visit(h, a+1, (*path, False), mass*(1-p))

    visit(0, 0, (), 1.)
    return paths


def hybrid_forecast(game: Game, history: Iterable[Game], *, observed_at: datetime) -> HybridForecast | None:
    """No fallback to a previous model when an input or a fit is missing."""
    if (not isinstance(game, Game) or game.periods or not isinstance(observed_at, datetime)
            or observed_at.utcoffset() is None or observed_at >= game.kickoff):
        return None
    rows = [g for g in history if isinstance(g, Game) and g.league_id == game.league_id]
    base = forecast(game, rows, observed_at=observed_at)
    if base is None:
        return None
    try:
        known = [g for g in rows if g.kickoff < observed_at]
        return predict_hybrid(base, features(game, known, base), HYBRID_PARAMS)
    except (ValueError, ArithmeticError, np.linalg.LinAlgError):
        return None
