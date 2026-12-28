"""Price-blind projections of one admitted, frozen pre-match forecast.

The caller supplies vars(HandballSelection) from read_handball_model_selections
or an original E-Sport forecast. No synthetic fixtures, scores or price lookups.
For historical replay the source is already time-filtered; a caller rendering
a live snapshot can pass its evaluation clock as now to recheck the window.
"""

from datetime import datetime, timedelta, timezone
from math import erfc, isclose, isfinite, sqrt
import re


def _clock(value):
    try:
        if isinstance(value, str) and len(value) <= 40:
            value = datetime.fromisoformat(value)
        if isinstance(value, datetime) and value.utcoffset() is not None:
            return value.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    return None


def _in_window(decision, start, now):
    if decision is None or start is None or not decision < start:
        return False
    if now is None:
        return True
    at = _clock(now)
    return at is not None and decision <= at < start


def _single(rows):
    if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
        return rows[0]
    return {}


def _teams(left, right):
    return (all(isinstance(name, str) and name and name == name.strip() and name.isprintable()
                for name in (left, right)) and left.casefold() != right.casefold())


def _id(value):
    return (isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,18}', value) is not None
            and int(value) < 2**63)


def _handball_fixture(row, now):
    from scanners.api_handball import HANDBALL_LEAGUES

    fixture = row.get('fixture')
    if (not isinstance(fixture, tuple) or len(fixture) != 5
            or any(type(i) is not int or not 0 < i < 2**63 for i in fixture[:4])
            or fixture[2] == fixture[3] or not _teams(row.get('home'), row.get('away'))):
        return False
    league_id, season, _, _, kickoff = fixture
    league = next((lg for lg in HANDBALL_LEAGUES if lg.name == row.get('league')), None)
    event_id = row.get('event_id')
    if (league is None or league.pinned_id not in (None, league_id) or not isinstance(event_id, str)
            or not event_id.startswith(f'{league.code}:{league_id}:{season}:')
            or event_id.count(':') != 3 or not _id(event_id.rsplit(':', 1)[1])):
        return False
    decision, start = _clock(row.get('decided_at')), _clock(row.get('starts_at'))
    return (_in_window(decision, start, now) and start == _clock(kickoff) == _clock(row.get('expires_at'))
            and start - decision <= timedelta(hours=36))


def handball(rows: list[dict], *, now: datetime | None = None) -> dict[str, float]:
    """At least N regulation goals = over N−0.5 in the existing weighted score fit.

    The reader has already matched the fit to the event, fixture and decision
    via handball_lines.validated_pair. Its two role-specific means incorporate
    pace, opponent strength and home advantage. Never add a second home bonus.
    """
    from handball_pilot_model import MIN_LEAGUE_GAMES, ScoreDistribution

    row = _single(rows)
    fit = row.get('line_fit')
    if (not isinstance(fit, ScoreDistribution) or not _handball_fixture(row, now)
            or type(fit.games) is not int or not MIN_LEAGUE_GAMES <= fit.games <= 512
            or any(type(x) is not float or not isfinite(x) or abs(x) > 999 for x in
                   (fit.home, fit.away, fit.home_sd, fit.away_sd, fit.margin_sd, fit.home_edge))
            or min(fit.home, fit.away, fit.home_sd, fit.away_sd, fit.margin_sd) <= 0):
        return {}

    result = {}
    for side, mean, sd in (('HOME', fit.home, fit.home_sd), ('AWAY', fit.away, fit.away_sd)):
        for n in (30, 33):
            p = .5 * erfc((n - .5 - mean) / (sqrt(2.) * sd))
            if not 0 < p < 1:
                return {}
            result[f'{side}_{n}'] = .5 if abs(p - .5) <= 1e-12 else p
    return result


def esports(rows: list[dict], *, now: datetime | None = None) -> dict[str, float]:
    """Map handicaps, not match-winner prices. HOME = first listed competitor.

    Use the regular pre-match model's i.i.d. assumption. No veto, live score
    adjustment or map-specific ability is inferred from the series forecast.
    """
    from esports_elo import expected_score
    from multi_sport_recommendations import (
        ESPORTS_MODEL_VERSION, _map_probability_from_series_probability, _series_win_probability,
    )

    row = _single(rows)
    event = row.get('provider_event_id')
    left, right = row.get('competitor_a'), row.get('competitor_b')
    ids = row.get('competitor_a_id'), row.get('competitor_b_id')
    selected, chance = row.get('selected_competitor'), row.get('probability')
    evidence = row.get('context_evidence')
    decision = _clock(row.get('modeled_at'))
    if (row.get('source') not in ('esports_shadow', 'automated_wettfinder_forecast')
            or row.get('sport') != 'E-Sport' or row.get('market_key') != 'H2H'
            or row.get('fixture_source') != 'pandascore' or row.get('model_version') != ESPORTS_MODEL_VERSION
            or not _id(event) or row.get('key') != f'esports-{event}'
            or not _teams(left, right) or selected not in (left, right)
            or not all(map(_id, ids)) or ids[0] == ids[1]
            or not _in_window(decision, _clock(row.get('scheduled_start')), now)
            or _clock(row.get('input_cutoff_at')) != decision
            or type(chance) not in (int, float) or not .5 <= chance < 1
            or not isinstance(evidence, dict) or evidence.get('schema') != 'esports-card-basis-v1'
            or evidence.get('provider_event_id') != event or _clock(evidence.get('modeled_at')) != decision
            or evidence.get('competitor_a') != left or evidence.get('competitor_b') != right):
        return {}

    length = evidence.get('series_type')
    a, b = evidence.get('elo_a'), evidence.get('elo_b')
    if (type(length) is not int or length not in (3, 5)
            or any(type(v) not in (int, float) or not 0 < v < 10000 for v in (a, b))):
        return {}
    # The source stores the selected side rounded to two percentage decimals.
    home = chance if selected == left else 1. - chance
    if ((a != b and (a > b) != (selected == left))
            or not isclose(expected_score(a, b), home, rel_tol=0., abs_tol=.00005 + 1e-12)):
        return {}
    needed = length // 2 + 1
    q = _map_probability_from_series_probability(home, needed)
    if not isclose(_series_win_probability(q, 0, 0, needed), home, rel_tol=0., abs_tol=1e-12):
        return {}

    result = {}
    for side, own in (('HOME', q), ('AWAY', 1. - q)):
        # A Bo3 +1.5 loses only 0:2. In a Bo5, +2.5 loses only 0:3;
        # +1.5 additionally loses 1:3 (one win among the first three maps).
        sweep_loss = (1. - own) ** needed
        if length == 5:
            result[f'MAP_PLUS_2_5_{side}'] = 1. - sweep_loss
            result[f'MAP_PLUS_1_5_{side}'] = 1. - sweep_loss * (1. + 3. * own)
        else:
            result[f'MAP_PLUS_1_5_{side}'] = 1. - sweep_loss
    return result if all(0 < value < 1 for value in result.values()) else {}
