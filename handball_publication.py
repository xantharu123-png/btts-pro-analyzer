"""Read-only Wettfinder bridge for exact, current handball model selections."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import json
from math import isclose, isfinite
import os
from statistics import median

from betting_math import BettingMathError, MINIMUM_RECOMMENDED_DECIMAL_ODDS, validate_decimal_odds
from handball_pilot_model import ScoreDistribution, StrengthSplit, goal_margin_from_1x2
from scanners.api_handball import HANDBALL_LEAGUES, MAX_PRICE_AGE


_OUTCOMES = ('home', 'draw', 'away')
_HORIZON = timedelta(hours=36)
_STATE_SIZE = 1024 * 1024
_MAX_MODEL_ROWS = 512


@dataclass(frozen=True)
class HandballSelection:
    event_id: str
    league: str
    home: str
    away: str
    starts_at: datetime
    side: str
    probability: float
    expires_at: datetime
    fixture: tuple[int, int, int, int, str] | None = None
    decided_at: datetime | None = None
    outcome_probabilities: tuple[float, float, float] | None = None
    strength_split: StrengthSplit | None = None
    stakes: tuple[str, ...] = ()
    line_fit: ScoreDistribution | None = None


def validated_split(record, probabilities):
    """Optional versioned explanation; its sum must reproduce this frozen margin."""
    if (not isinstance(record, dict) or record.keys() != {'version', 'attack', 'defence', 'home_edge'}
            or type(record['version']) is not int or record['version'] != 1):
        raise ValueError('invalid_handball_strength_split')
    values = tuple(record[key] for key in ('attack', 'defence', 'home_edge'))
    margin = goal_margin_from_1x2(tuple(probabilities[key] for key in _OUTCOMES))
    if (margin is None or any(type(v) is not float or not isfinite(v) for v in values)
            or not isclose(sum(values), margin, rel_tol=0., abs_tol=1e-6)):
        raise ValueError('invalid_handball_strength_split')
    return StrengthSplit(*values)


def _time(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _id(value):
    return type(value) is int and 0 < value < 2**63


def _name(value):
    return (isinstance(value, str) and 0 < len(value) <= 160 and value.strip() == value
            and value.isprintable())


def _modal_side(probability):
    if (not isinstance(probability, dict) or set(probability) != set(_OUTCOMES)
            or any(type(p) not in (float, int) or not 0 <= p <= 1 for p in probability.values())
            or not isclose(sum(probability.values()), 1., rel_tol=0., abs_tol=1e-6)):
        return None
    side = max(_OUTCOMES, key=probability.__getitem__)
    if sum(isclose(p, probability[side], rel_tol=0., abs_tol=1e-12) for p in probability.values()) > 1:
        return None
    return side


def _game_id(key):
    if not isinstance(key, str) or len(key) > 19 or not key.isascii() or not key.isdecimal():
        return None
    game_id = int(key)
    return game_id if _id(game_id) and key == str(game_id) else None


def _model_pick(profile, league_id, season, key, forecast, receipt, now=None):
    if (not isinstance(forecast, dict) or not isinstance(receipt, dict) or 'result' in forecast
            or (game_id := _game_id(key)) is None):
        return None
    fixture = receipt.get('fixture')
    home, away = receipt.get('home'), receipt.get('away')
    if (not isinstance(fixture, list) or len(fixture) != 5 or fixture != forecast.get('fixture')
            or not all(_id(value) for value in fixture[:4]) or fixture[:2] != [league_id, season]
            or fixture[2] == fixture[3] or (profile.pinned_id is not None and league_id != profile.pinned_id)
            or not _name(home) or not _name(away) or home.casefold() == away.casefold()):
        return None
    observed, decided, start = (_time(receipt.get('observed_at')), _time(forecast.get('decided_at')), _time(fixture[4]))
    if (None in (observed, decided, start) or not timedelta(0) < start - observed <= _HORIZON
            or not timedelta(0) < start - decided <= _HORIZON
            or (now is not None and not max(observed, decided) <= now < start)):
        return None
    if 'revision_confirmed_at' in forecast:
        revised = _time(forecast['revision_confirmed_at'])
        if revised is None or not revised <= min(observed, decided):
            return None
    probabilities = forecast.get('p')
    side = _modal_side(probabilities)
    if side is None:
        return None
    split = (validated_split(forecast['strength_split'], probabilities)
             if 'strength_split' in forecast else None)
    return HandballSelection(f'{profile.code}:{league_id}:{season}:{game_id}', profile.name, home, away,
                             start, side, probabilities[side], start, tuple(fixture), decided,
                             outcome_probabilities=(probabilities['home'], probabilities['draw'], probabilities['away']),
                             strength_split=split)


def build_handball_model_publication(league, *, season, games, forecasts, observed_at):
    """Bind display names to frozen forecasts using only the already-fetched schedule."""
    league_ids = {game.league_id for game in games}
    league_id = next(iter(league_ids)) if len(league_ids) == 1 else None
    rows = {}
    envelope = {'version': 1, 'league_code': league.code, 'league_id': league_id, 'season': season, 'rows': rows}
    profile = next(profile for profile in HANDBALL_LEAGUES if profile.code == league.code)
    if not _id(league_id) or (profile.pinned_id is not None and league_id != profile.pinned_id):
        envelope['league_id'] = None
        return envelope
    seen, ambiguous = set(), set()
    for game in games:
        key = str(game.game_id)
        if key in seen:
            ambiguous.add(key)
            continue
        seen.add(key)
        if game.status != 'NS':
            continue
        receipt = {'fixture': [game.league_id, game.season, game.home_id, game.away_id, game.starts_at.isoformat()],
                   'home': game.home, 'away': game.away, 'observed_at': observed_at.isoformat()}
        if _model_pick(profile, league_id, season, key, forecasts.get(key), receipt) is not None:
            rows[key] = receipt
    envelope['rows'] = {key: receipt for key, receipt in rows.items() if key not in ambiguous}
    if len(envelope['rows']) > _MAX_MODEL_ROWS:
        envelope['rows'] = {}
    return envelope


def validate_handball_model_publication(publication, forecasts):
    """Reject a malformed versioned model envelope; do not substitute older state."""
    if (not isinstance(publication, dict)
            or set(publication) != {'version', 'league_code', 'league_id', 'season', 'rows'}
            or type(publication['version']) is not int or publication['version'] != 1):
        raise ValueError('invalid_handball_model_publication')
    profile = next((profile for profile in HANDBALL_LEAGUES if profile.code == publication['league_code']), None)
    league_id, season, rows = publication['league_id'], publication['season'], publication['rows']
    if (profile is None or not _id(season) or not 1900 <= season <= 2100 or not isinstance(rows, dict)
            or len(rows) > _MAX_MODEL_ROWS or (league_id is None and rows) or (league_id is not None and
            (not _id(league_id) or (profile.pinned_id is not None and league_id != profile.pinned_id)))):
        raise ValueError('invalid_handball_model_publication')
    if any(not isinstance(receipt, dict) or set(receipt) != {'fixture', 'home', 'away', 'observed_at'}
           or _model_pick(profile, league_id, season, key, forecasts.get(key), receipt) is None
           for key, receipt in rows.items()):
        raise ValueError('invalid_handball_model_schedule_receipt')


def _passes_floor(value):
    if type(value) not in (float, int):
        return False
    try:
        return isfinite(value) and value >= MINIMUM_RECOMMENDED_DECIMAL_ODDS
    except OverflowError:
        return False


def _price_after_revision(forecast, source, decided):
    if 'revision_confirmed_at' not in forecast:
        return True
    revision = _time(forecast['revision_confirmed_at'])
    return revision is not None and revision <= decided and revision <= source


def handball_1x2_median(market, side):
    if side not in _OUTCOMES:
        return None
    prices = []
    for triplet in market.bookmakers.values():
        if not isinstance(triplet, (tuple, list)) or len(triplet) != 3:
            continue
        try:
            odds = tuple(validate_decimal_odds(value) for value in triplet)
        except (BettingMathError, OverflowError):
            continue
        prices.append(odds[_OUTCOMES.index(side)])
    return median(prices) if prices else None


def build_handball_publication(league, *, games, forecasts, markets, observed_at):
    """Build current receipts; neither update first odds nor choose a side by price."""
    rows = {}
    ids = {game.league_id for game in games}
    league_id = next(iter(ids)) if len(ids) == 1 else None
    envelope = {'league_code': league.code, 'league_id': league_id, 'rows': rows}
    if not _id(league_id):
        return envelope
    for game in games:
        key = str(game.game_id)
        row = forecasts.get(key)
        market = markets.get(game.game_id)
        fixture = [game.league_id, game.season, game.home_id, game.away_id, game.starts_at.isoformat()]
        if (row is None or market is None or row['fixture'] != fixture or 'result' in row
                or game.status != 'NS' or not _name(game.home) or not _name(game.away)
                or not observed_at < game.starts_at <= observed_at + _HORIZON
                or not observed_at - MAX_PRICE_AGE < market.updated_at <= observed_at):
            continue
        decided = _time(row.get('decided_at'))
        side = _modal_side(row.get('p'))
        if (side is None or decided is None or decided > observed_at or game.starts_at - decided > _HORIZON
                or not _price_after_revision(row, market.updated_at, decided)):
            continue
        if _passes_floor(consensus := handball_1x2_median(market, side)):
            rows[key] = {'fixture': fixture, 'home': game.home, 'away': game.away, 'side': side,
                         'median': consensus, 'source_at': market.updated_at.isoformat(),
                         'observed_at': observed_at.isoformat()}
    return envelope


def _display_row(profile, league_id, season, game_id, forecast, receipt, now):
    if not isinstance(forecast, dict) or not isinstance(receipt, dict) or 'result' in forecast:
        return None
    fixture = receipt.get('fixture')
    if (not isinstance(fixture, list) or len(fixture) != 5 or fixture != forecast.get('fixture')
            or not all(_id(value) for value in fixture[:4]) or fixture[:2] != [league_id, season]
            or fixture[2] == fixture[3] or (profile.pinned_id is not None and fixture[0] != profile.pinned_id)
            or not _name(receipt.get('home')) or not _name(receipt.get('away'))):
        return None
    source = _time(receipt.get('source_at'))
    observed = _time(receipt.get('observed_at'))
    decided = _time(forecast.get('decided_at'))
    start = _time(fixture[4])
    if (None in (source, observed, decided, start) or not decided <= observed <= now < start
            or not now - MAX_PRICE_AGE < source <= observed or start - decided > _HORIZON
            or not _price_after_revision(forecast, source, decided)):
        return None
    consensus = receipt.get('median')
    side = _modal_side(forecast.get('p'))
    if side is None or receipt.get('side') != side or not _passes_floor(consensus):
        return None
    return HandballSelection(
        f'{profile.code}:{fixture[0]}:{season}:{game_id}', profile.name, receipt['home'], receipt['away'],
        start, side, forecast['p'][side], min(start, source + MAX_PRICE_AGE),
    )


def _league_snapshot(path):
    try:
        if not path.is_file() or path.is_symlink():
            return None
        with path.open(encoding='utf-8') as handle:
            raw = handle.read(_STATE_SIZE + 1)
        if len(raw) <= _STATE_SIZE:
            return json.loads(raw)
    except (OSError, ValueError, RecursionError):
        pass
    return None


def read_handball_selections(*, now, directory=None) -> tuple[HandballSelection, ...]:
    """Read current league snapshots without modifying files or opening a provider."""
    if os.getenv('BETBOY_HANDBALL_PILOT') != '1' or now.utcoffset() is None:
        return ()
    from handball_pilot import _path, _season

    picks = []
    season = _season(now)
    for profile in HANDBALL_LEAGUES:
        data = _league_snapshot(_path(now, profile.code, directory))
        if not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != 3:
            continue
        forecasts, publication = data.get('forecasts'), data.get('publication')
        if (not isinstance(forecasts, dict) or not isinstance(publication, dict)
                or publication.get('league_code') != profile.code or not isinstance(publication.get('rows'), dict)
                or not _id(league_id := publication.get('league_id'))):
            continue
        for key, receipt in publication['rows'].items():
            if (game_id := _game_id(key)) is None:
                continue
            pick = _display_row(profile, league_id, season, game_id, forecasts.get(key), receipt, now)
            if pick is not None:
                picks.append(pick)
    return tuple(sorted(picks, key=lambda pick: (pick.starts_at, pick.event_id)))


def read_handball_model_selections(*, now, directory=None) -> tuple[HandballSelection, ...]:
    """Model-only display, independent of current price and closed at kickoff."""
    if os.getenv('BETBOY_HANDBALL_PILOT') != '1' or now.utcoffset() is None:
        return ()
    from handball_pilot import _path, _season
    from handball_model_study import parse_season_results
    from handball_lines import validated_pair
    from match_stakes import handball_stakes

    season, picks = _season(now), []
    for profile in HANDBALL_LEAGUES:
        data = _league_snapshot(_path(now, profile.code, directory))
        if (not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != 3
                or not isinstance(forecasts := data.get('forecasts'), dict)):
            continue
        legacy = 'model_publication' not in data
        publication = data.get('publication' if legacy else 'model_publication')
        if (not isinstance(publication, dict) or publication.get('league_code') != profile.code
                or not _id(league_id := publication.get('league_id'))
                or not isinstance(rows := publication.get('rows'), dict) or len(rows) > _MAX_MODEL_ROWS):
            continue
        if not legacy:
            if publication.get('season') != season:
                continue
            try:
                validate_handball_model_publication(publication, forecasts)
            except ValueError:
                continue
        results = parse_season_results(data.get('study_input'), as_of=now, season=season, league_clock=profile.clock)
        for key, receipt in rows.items():
            pick = _model_pick(profile, league_id, season, key, forecasts.get(key), receipt, now)
            if pick is not None and legacy:
                # Older snapshots can prove names from an exact publication;
                # its quoted price or freshness is not used by this reader.
                source, observed = _time(receipt.get('source_at')), _time(receipt.get('observed_at'))
                if (source is None or not source <= observed or receipt.get('side') != pick.side
                        or not _price_after_revision(forecasts[key], source, pick.decided_at)):
                    continue
            if pick is not None:
                if not legacy and results and results[0] == _time(receipt['observed_at']):
                    pick = replace(pick, stakes=handball_stakes(pick, results[1]))
                    if pair := validated_pair(profile, key, forecasts[key]):
                        pick = replace(pick, line_fit=pair[0])
                picks.append(pick)
    return tuple(sorted(picks, key=lambda pick: (pick.starts_at, pick.event_id)))
