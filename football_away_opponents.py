"""Offline only: opponent schedules known before each historical league game."""
from itertools import groupby, islice
from statistics import fmean

import football_opponent_strength as opp


def _mean(fixtures, ratings, index):
    # Limit the match window *before* checking the availability of old ratings.
    known = [ratings[fid][index] for fid in islice(fixtures, 12) if fid in ratings]
    return fmean(known) if len(known) >= 5 else None


def schedule_features(rows):
    """For each fixture: hosts' defensive weakness faced away, visitors' attack faced at home.

    One native domestic league at a time. Cache each earlier opponent rating at
    its own information date. No target score, odds, same-day result or imputed
    zero rating. Missing receipt clocks make this a retrospective study only.
    """
    indexed = [(opp._identity(row), row) for row in rows]
    if len({identity[0] for identity, _ in indexed}) != len(indexed):
        raise ValueError("duplicate fixture")
    if len({identity[1] for identity, _ in indexed}) > 1:
        raise ValueError("mixed leagues")
    indexed.sort(key=lambda item: (item[0][4], item[0][0]))
    ratings, features, prior = {}, {}, []
    for _, group in groupby(indexed, key=lambda item: item[0][4].date()):
        fixtures = [(ids, row) for ids, row in group if opp._home_effect_known(row)
                    and row["fixture"]["status"]["short"] == "FT"]
        if not fixtures:
            continue
        (_, league, _, _, start), _ = fixtures[0]
        midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
        matches = opp._matches(prior, league, midnight, 0)
        fit = None
        for (fid, _, home, away, _), _ in fixtures:
            try:
                opp._enough(matches, home, away)
            except opp.ComparisonUnavailable:
                continue
            if fit is None:
                fit = opp._fit(league, matches)
            coef = fit.coefficients
            ratings[fid] = (coef[len(fit.teams) + fit.teams.index(home)],
                            coef[fit.teams.index(away)])
            defence = _mean((m.fixture_id for m in reversed(matches) if m.away_id == away), ratings, 0)
            attack = _mean((m.fixture_id for m in reversed(matches) if m.home_id == home), ratings, 1)
            if defence is not None and attack is not None:
                features[fid] = defence, attack
        prior.extend(row for _, row in fixtures)
    return features
