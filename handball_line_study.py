"""Offline descriptive replay of fixed handball lines, not an odds or release path."""

import argparse
from collections import Counter
from datetime import date, datetime, timezone
from itertools import groupby
import json
from math import fsum, log, log1p
from random import Random
from statistics import fmean, quantiles

from handball_model_study import STUDY_SEASON, _file_study_input, _parse_archive


TEST_FIRST_DAY = date(2026, 11, 1)
TOTAL_LINES = (56.5, 60.5, 64.5)
TEAM_LINES = (28.5, 30.5, 32.5)
HOME_HANDICAPS = (5.5, 2.5, -2.5, -5.5)
MIN_TRAIN_GAMES = 40
MIN_ROLE_GAMES = 4
PRIOR_GAMES = 8
MIN_REPORT_GAMES = 60
MIN_REPORT_WEEKS = 6
_BOOTSTRAP_DRAWS = 2_000
_BOOTSTRAP_SEED = 20261129


def regulation_line_events(home_goals, away_goals):
    """One side of each fixed half-line; its complement is the other side."""
    total = home_goals + away_goals
    margin = home_goals - away_goals
    return {
        **{f'over_{line:.1f}': total > line for line in TOTAL_LINES},
        **{f'home_{line:+.1f}': margin + line > 0 for line in HOME_HANDICAPS},
    }


def _study_events(home, away):
    return {**regulation_line_events(home, away),
            **{f'{side}_over_{line:.1f}': goals > line
               for side, goals in (('home', home), ('away', away)) for line in TEAM_LINES}}


def role_estimate(count, positives, roles):
    """Same baseline in historical replay and prospectively frozen pairs."""
    league_p = (positives + 1) / (count + 2)
    return league_p, fmean((hits + PRIOR_GAMES * league_p) / (n + PRIOR_GAMES) for n, hits in roles)


def _paired_interval(rows, days):
    blocks = []
    for _, block in groupby(zip(days, rows, strict=True), key=lambda pair: pair[0].isocalendar()[:2]):
        changes = [(base - y) ** 2 - (model - y) ** 2 for _, (base, model, y) in block]
        blocks.append((len(changes), fsum(changes)))
    rng = Random(_BOOTSTRAP_SEED)
    draws = []
    for _ in range(_BOOTSTRAP_DRAWS):
        sample = rng.choices(blocks, k=len(blocks))
        draws.append(fsum(delta for _, delta in sample) / sum(n for n, _ in sample))
    cuts = quantiles(draws, n=40, method='inclusive')
    return [cuts[0], cuts[-1]]


def _line_scores(rows, days, *, sufficient):
    if not rows:
        return None
    base, model, outcomes = zip(*rows)

    def brier(probabilities):
        return fmean((p - y) ** 2 for p, y in zip(probabilities, outcomes, strict=True))

    def log_loss(probabilities):
        return fmean(-log(p) if y else -log1p(-p) for p, y in zip(probabilities, outcomes, strict=True))

    league_brier, model_brier = brier(base), brier(model)
    # One binary choice per game/line. No double counting opposite sides.
    picks = [(p > .5) == y for _, p, y in rows if p != .5]
    return {
        'directional': {'decided': len(picks), 'wins': sum(picks)},
        'observed_rate': fmean(outcomes),
        'league_mean_probability': fmean(base),
        'model_mean_probability': fmean(model),
        'league_brier': league_brier,
        'model_brier': model_brier,
        'brier_improvement': league_brier - model_brier,
        'brier_improvement_interval_95': _paired_interval(rows, days) if sufficient else None,
        'league_log_loss': log_loss(base),
        'model_log_loss': log_loss(model),
    }


def evaluate_line_study(study_input, *, as_of, season, league_clock):
    """Compare smoothed venue-specific team frequencies to prior league frequencies."""
    parsed = _parse_archive(study_input, as_of=as_of, season=season, league_clock=league_clock)
    if parsed is None:
        return {'status': 'unavailable', 'reason': 'invalid_or_future_study_input'}
    observed, games = parsed
    cutoff_day = as_of.astimezone(league_clock).date()
    league_count = 0
    league_positive, role_counts, role_positive = Counter(), Counter(), Counter()
    fixtures = 0
    evaluated_days = []
    comparisons = {key: [] for key in _study_events(0, 0)}
    for day, group in groupby(games, key=lambda row: row[0]):
        if day >= cutoff_day:
            break
        batch = [(('home', home), ('away', away), _study_events(h, a))
                 for _, _, _, home, away, h, a in group]
        if day >= TEST_FIRST_DAY:
            fixtures += len(batch)
            if league_count >= MIN_TRAIN_GAMES:
                for home_role, away_role, outcomes in batch:
                    if min(role_counts[home_role], role_counts[away_role]) < MIN_ROLE_GAMES:
                        continue
                    evaluated_days.append(day)
                    for line, outcome in outcomes.items():
                        league_p, team_p = role_estimate(league_count, league_positive[line], (
                            (role_counts[role], role_positive[role, line]) for role in (home_role, away_role)))
                        comparisons[line].append((league_p, team_p, outcome))
        # Scores from the assessment day only become training data on the next league day.
        for home_role, away_role, outcomes in batch:
            league_count += 1
            role_counts.update((home_role, away_role))
            for line, outcome in outcomes.items():
                if outcome:
                    league_positive[line] += 1
                    role_positive[home_role, line] += 1
                    role_positive[away_role, line] += 1
    eligible = len(evaluated_days)
    weeks = len({day.isocalendar()[:2] for day in evaluated_days})
    sufficient = eligible >= MIN_REPORT_GAMES and weeks >= MIN_REPORT_WEEKS
    return {
        'status': 'descriptive' if sufficient else 'collecting',
        'input_games': len(games),
        'observed_at': observed.isoformat(),
        'test': {'fixtures': fixtures, 'eligible': eligible, 'weeks': weeks},
        'lines': {line: _line_scores(rows, evaluated_days, sufficient=sufficient) for line, rows in comparisons.items()},
        'quoted_market_pairs': 0,
    }


def read_line_study(*, as_of, directory=None):
    """Load only compact local score envelopes; never open a network or publish picks."""
    from handball_pilot import HANDBALL_LEAGUES, _path

    if as_of.utcoffset() is None:
        raise ValueError('as_of_requires_timezone')
    anchor = datetime(STUDY_SEASON, 11, 1, tzinfo=timezone.utc)
    leagues = {}
    for league in HANDBALL_LEAGUES:
        study_input, reason = _file_study_input(_path(anchor, league.code, directory))
        leagues[league.code] = (
            {'status': 'unavailable', 'reason': reason} if reason is not None else
            evaluate_line_study(study_input, as_of=as_of, season=STUDY_SEASON, league_clock=league.clock)
        )
    statuses = {report['status'] for report in leagues.values()}
    return {
        'status': next(status for status in ('descriptive', 'collecting', 'unavailable') if status in statuses),
        'scope': 'descriptive_regulation_half_lines_only',
        'assessment_from': TEST_FIRST_DAY.isoformat(),
        'as_of': as_of.astimezone(timezone.utc).isoformat(),
        'season': STUDY_SEASON,
        'leagues': leagues,
        'sample_source': 'stored_verified_regulation_season_scores',
        'limitations': ['retrospective_calendar_day_replay', 'fixed_probe_lines_not_bookmaker_markets',
                        'exploratory_intervals_not_adjusted_for_multiple_comparisons', 'no_market_prices_or_promotion'],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', metavar='ISO_UTC')
    parser.add_argument('--directory', help='Read existing study envelopes from this directory.')
    parser.add_argument('--prospective', action='store_true', help='Only actual pre-start model pairs.')
    args = parser.parse_args(argv)
    as_of = datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(timezone.utc)
    if as_of.utcoffset() is None:
        parser.error('--as-of requires a timezone')
    if args.prospective:
        from handball_lines import read_line_comparison
        report = {'scope': 'frozen_handball_lines_v1', 'as_of': as_of.isoformat(),
                  'leagues': read_line_comparison(as_of=as_of, directory=args.directory)}
    else:
        report = read_line_study(as_of=as_of, directory=args.directory)
    print(json.dumps(report, allow_nan=False, sort_keys=True))


if __name__ == '__main__':
    main()
