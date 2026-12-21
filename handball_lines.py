"""Frozen, model-only team totals and handicaps for European handball."""

from dataclasses import asdict
from datetime import datetime, timedelta
from math import erfc, isfinite, sqrt

from handball_line_study import HOME_HANDICAPS, MIN_ROLE_GAMES, TEAM_LINES, _study_events, role_estimate
from handball_model_study import FORM_HALFLIFE_DAYS
from handball_pilot_model import MIN_LEAGUE_GAMES, ScoreDistribution, predict_score_distribution


def probabilities(fit):
    """P(home covers signed handicap) and P(team scores above half line)."""
    def tail(diff, sd):
        chance = .5 * erfc(-diff / (sqrt(2.) * sd))
        return .5 if abs(chance - .5) <= 1e-12 else chance

    return {
        **{f'home_{line:+.1f}': tail(fit.home - fit.away + line, fit.margin_sd) for line in HOME_HANDICAPS},
        **{f'{team}_over_{line:.1f}': tail(mean - line, sd)
           for team, mean, sd in (('home', fit.home, fit.home_sd), ('away', fit.away, fit.away_sd))
           for line in TEAM_LINES},
    }


def fit_pair(games, *, day, home, away):
    """Already validated single-league history; the local game day is held out."""
    earlier = [r for r in games if r[0] < day]
    weights = [2. ** (-(day - r[0]).days / FORM_HALFLIFE_DAYS) for r in earlier]
    scores = [r[3:] for r in earlier]
    fit = predict_score_distribution(scores, home_id=home, away_id=away, weights=weights)
    if fit is None or not all(0 < value < 1 for value in probabilities(fit).values()):
        return None
    events = [_study_events(h, a) for _, _, h, a in scores]
    roles = [[event for row, event in zip(scores, events, strict=True) if row[pos] == team]
             for pos, team in enumerate((home, away))]
    if min(map(len, roles)) < MIN_ROLE_GAMES:
        return None
    reference = {line: role_estimate(len(events), sum(e[line] for e in events),
                 ((len(role), sum(e[line] for e in role)) for role in roles))[1] for line in probabilities(fit)}
    return fit, reference


def freeze_pair(pair, *, profile, key, row):
    fit, reference = pair
    return dict(version=1, event=f'{profile.code}:{key}', fixture=row['fixture'], decided_at=row['decided_at'],
                fit=asdict(fit), reference=reference)


def validated_pair(profile, key, row):
    """An invalid optional line record cannot supply a fallback or change 1X2."""
    try:
        record = row['lines']
        fixture = row['fixture']
        if (not isinstance(record, dict)
                or set(record) != {'version', 'event', 'fixture', 'decided_at', 'fit', 'reference'}
                or type(record['version']) is not int or record['version'] != 1
                or record['event'] != f'{profile.code}:{key}' or record['fixture'] != fixture
                or not isinstance(fixture, list) or len(fixture) != 5
                or any(type(i) is not int or i <= 0 for i in fixture[:4] + record['fixture'][:4])
                or fixture[2] == fixture[3] or profile.pinned_id not in (None, fixture[0])
                or record['decided_at'] != row['decided_at']):
            return None
        decided = datetime.fromisoformat(row['decided_at'])
        start = datetime.fromisoformat(fixture[4])
        if (start.utcoffset() is None or decided.utcoffset() is None
                or not timedelta(0) < start - decided <= timedelta(hours=36)
                or ('revision_confirmed_at' in row and datetime.fromisoformat(row['revision_confirmed_at']) > decided)):
            return None
        fit = ScoreDistribution(**record['fit'])
        reference = record['reference']
        if (type(fit.games) is not int or not MIN_LEAGUE_GAMES <= fit.games <= 512
                or any(type(x) is not float or not isfinite(x) or abs(x) > 999 for x in
                       (fit.home, fit.away, fit.home_sd, fit.away_sd, fit.margin_sd, fit.home_edge))
                or min(fit.home, fit.away, fit.home_sd, fit.away_sd, fit.margin_sd) <= 0.
                or not isinstance(reference, dict) or reference.keys() != probabilities(fit).keys()
                or not all(0 < p < 1 for p in probabilities(fit).values())
                or any(type(p) is not float or not 0 < p < 1 for p in reference.values())):
            return None
        return fit, reference
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def compare_pairs(pairs, *, intervals=True):
    """One row per fixture; positive Brier change favours the new model."""
    from handball_line_study import MIN_REPORT_GAMES, MIN_REPORT_WEEKS, _line_scores

    pairs = sorted(pairs, key=lambda pair: pair[0])
    days = [row[0] for row in pairs]
    weeks = len({day.isocalendar()[:2] for day in days})
    sufficient = len(days) >= MIN_REPORT_GAMES and weeks >= MIN_REPORT_WEEKS
    lines = {}
    for line in pairs[0][1] if pairs else ():
        rows = [(reference[line], model[line], outcomes[line]) for _, reference, model, outcomes in pairs]
        score = _line_scores(rows, days, sufficient=sufficient and intervals)
        baseline = [(ref > .5) == y for ref, _, y in rows if ref != .5]
        lines[line] = {
            'model': score['directional'], 'reference': {'wins': sum(baseline), 'decided': len(baseline)},
            'reference_brier': score['league_brier'], 'model_brier': score['model_brier'],
            'brier_improvement': score['brier_improvement'],
            'interval_95': score['brier_improvement_interval_95'],
        }
    return {'status': 'descriptive' if sufficient else 'collecting', 'decided': len(pairs),
            'weeks': weeks, 'lines': lines}


def _comparison(profile, data, season, as_of, *, intervals=True):
    from handball_model_study import parse_season_results

    if not isinstance(data, dict) or data.get('version') != 3 or not isinstance(data.get('forecasts'), dict):
        return {'status': 'unavailable', 'decided': 0}
    parsed = parse_season_results(data.get('study_input'), as_of=as_of, season=season, league_clock=profile.clock)
    if parsed is None:
        return {'status': 'unavailable', 'decided': 0}
    by_game = {str(r[2]): r for r in parsed[1]}
    settled = []
    pending = rejected = 0
    for key, row in data['forecasts'].items():
        if not isinstance(row, dict) or 'lines' not in row:
            continue
        pair = validated_pair(profile, key, row)
        if pair is None or row['fixture'][1] != season:
            rejected += 1
            continue
        if datetime.fromisoformat(row['decided_at']) > as_of:
            continue
        if key not in by_game:
            pending += 1
            continue
        day, start, _, home, away, h, a = by_game[key]
        outcome = 'home' if h > a else 'away' if h < a else 'draw'
        if (row.get('result') != outcome or row['fixture'][2:4] != [home, away]
                or datetime.fromisoformat(row['fixture'][4]) != start):
            rejected += 1
            continue
        fit, reference = pair
        settled.append((day, reference, probabilities(fit), _study_events(h, a)))
    return dict(compare_pairs(settled, intervals=intervals), open=pending, rejected=rejected)


def daily_summary(profile, data, season, as_of):
    result = _comparison(profile, data, season, as_of, intervals=False)
    lines = result.pop('lines', {})
    if lines:
        result['better_brier'] = sum(r['brier_improvement'] > 0 for r in lines.values())
        result['worse_lines'] = [key for key, r in lines.items() if r['brier_improvement'] < 0]
    return result


def read_line_comparison(*, as_of, directory=None):
    """Only forecast-time pairs, never fitted retrospectively from the outcome file."""
    from handball_pilot import HANDBALL_LEAGUES, _path, _season
    from handball_publication import _league_snapshot

    if as_of.utcoffset() is None:
        raise ValueError('as_of_requires_timezone')
    return {lg.code: _comparison(lg, _league_snapshot(_path(as_of, lg.code, directory)), _season(as_of), as_of)
            for lg in HANDBALL_LEAGUES}
