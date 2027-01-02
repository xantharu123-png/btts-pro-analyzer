"""Bounded, shared pre-match odds from the existing API-Sports account.

Home/Away is the full-game two-way winner, including overtime/shootout.
Neither a regulation 3-way market nor a half/period market can substitute it.
The points are retrieval observations, never automatic execution evidence.
A separate NHL packet update, when supplied, is retained for the paper trial.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Mapping

import requests

from api_budget import APIBudgetError, APIBudgetGovernor, APIBudgetPriority, DEFAULT_DB_PATH
from market_consensus import (
    FLOOR_PRICE_MAX_AGE, MarketConsensus, QuotePoint, TEAM_PRICE_SOURCES, _identity_name,
    _parse_utc, _summary_prices, observed_consensus, quote_matches_candidate,
    native_partition,
)
from betting_math import validate_decimal_odds
from runtime_paths import atomic_write_text, prepare_trusted_runtime_database_path

CACHE_PATH = Path(__file__).resolve().parent / 'runtime_state' / 'team_sport_quotes.json'
REFRESH_AFTER = timedelta(hours=3)
MAX_EVENTS_PER_SPORT = 8
# Owner 18.11.2026 („Ja, reparieren“): the free API-Sports plans allow ten requests a minute per sport. In 12 of
# 19 minutes since 08.11.2026 in which the refresh reached ten API-Hockey requests, the provider rejected the next
# API-Football requests (HTTP 429); after nine or fewer never (0 of 15). On 18.11.2026 that cost the night run's
# search for tomorrow 34 of 66 leagues. Nine keeps one request of distance to the limit.
SIDE_REQUESTS_PER_MINUTE = 9
MAX_CACHE_BYTES = 2_000_000
SPORTS = {'basketball': 'basketball', 'eishockey': 'ice_hockey', 'ice_hockey': 'ice_hockey'}
HOSTS = {'basketball': 'https://v1.basketball.api-sports.io', 'ice_hockey': 'https://v1.hockey.api-sports.io'}
LEAGUES = {'basketball': {'nba': 'nba', 'euroleague': 'euroleague'}, 'ice_hockey': {'nhl': 'nhl'}}


def _sport(row):
    return SPORTS.get(str(row.get('sport') or '').casefold())


def _api_hockey_ids(row):
    """Closed native role IDs; names never substitute a missing participant."""
    values = tuple(row.get(name) for name in ('competitor_a_id', 'competitor_b_id'))
    if any(type(value) is not str or len(value) > 19 or re.fullmatch(r'[1-9][0-9]*', value) is None
           or int(value) >= 2**63 for value in values) or values[0] == values[1]:
        return None
    return values


def _binding(row):
    sport = _sport(row)
    start = _parse_utc(row.get('scheduled_start'))
    a, b, selected = (str(row.get(k) or '').strip() for k in ('competitor_a', 'competitor_b', 'selected_competitor'))
    origin, event = str(row.get('fixture_source') or '').strip(), str(row.get('provider_event_id') or '').strip()
    if (sport is None or start is None or row.get('market_key') != 'H2H'
            or not origin or not event or not a or not b or _identity_name(a) == _identity_name(b)
            or selected not in (a, b)):
        return None
    binding = sport, origin, event, start.isoformat(), a, b, selected
    if origin.casefold() == 'api-hockey':
        from scanners.api_hockey import supported_competition
        ids = _api_hockey_ids(row)
        if (sport != 'ice_hockey' or row.get('fixture_source') != 'API-Hockey' or ids is None
                or type(row.get('provider_event_id')) is not str or row['provider_event_id'] != event
                or len(event) > 19 or re.fullmatch(r'[1-9][0-9]*', event) is None or int(event) >= 2**63
                or not supported_competition(row.get('competition'))):
            return None
        # Only new native API rows extend the cache identity. Old provider
        # binding bytes/keys remain unchanged; replacement role IDs do not
        # inherit an older quote even if the display names happen to match.
        return (*binding, *ids, _identity_name(row['competition']))
    if _identity_name(row.get('competition')) not in LEAGUES[sport]:
        return None
    return binding


def _key(row):
    binding = _binding(row)
    return hashlib.sha256(json.dumps(binding, ensure_ascii=True).encode()).hexdigest() if binding else None


def _native_hockey_group_key(binding):
    if (isinstance(binding, (list, tuple)) and len(binding) >= 4
            and tuple(binding[:2]) == ('ice_hockey', 'API-Hockey')
            and all(isinstance(item, str) for item in binding[:4])):
        return '|'.join(binding[:4])
    return None


def _group_role_identity(row):
    binding = _binding(row)
    competition = row.get('competition')
    return binding[4:6], binding[7:], (_identity_name(competition)
        if _native_hockey_group_key(binding) is not None else competition)


def _native_role_conflict_keys(rows, current):
    roles = {}
    for row in rows:
        binding = _binding(row) if isinstance(row, Mapping) else None
        key = _native_hockey_group_key(binding)
        if key is not None and current < _parse_utc(binding[3]) <= current + timedelta(days=3):
            roles.setdefault(key, set()).add(_group_role_identity(row))
    return {key for key, identities in roles.items() if len(identities) > 1}


def snapshot_price_rows(snapshots):
    """Price existing event identities, even while the sporting model is incomplete."""
    result = []
    for snapshot in snapshots:
        forecast = snapshot.team_sport_forecast
        if forecast is None or forecast.sport not in HOSTS:
            continue
        for side, selected in (('home', forecast.home), ('away', forecast.away)):
            key = f'price:{snapshot.event_key}:{side}'
            result.append(dict(candidate_id=key,key=key,sport=forecast.sport,
                fixture_source=forecast.provider,provider_event_id=forecast.provider_event_id,
                scheduled_start=snapshot.starts_at.isoformat(),competition=snapshot.competition,
                competitor_a=forecast.home,competitor_b=forecast.away,selected_competitor=selected,
                market_key='H2H',selection=selected,
                **({'competitor_a_id': forecast.home_id, 'competitor_b_id': forecast.away_id}
                   if forecast.provider == 'API-Hockey' else {})))
    return result


def _read(path):
    try:
        if path.is_symlink() or path.stat().st_size > MAX_CACHE_BYTES:
            return {}
        doc = json.loads(path.read_text(encoding='utf-8'))
        if (doc.get('schema') != 1 or not isinstance(doc.get('quotes'), dict)
                or not isinstance(doc.get('attempts'), dict) or not isinstance(doc.get('identity_conflicts', {}), dict)):
            return {}
        return doc
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


@contextmanager
def _writer_lock(path):
    target = prepare_trusted_runtime_database_path(path)
    lock = prepare_trusted_runtime_database_path(target.with_suffix('.lock'))
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def load_cached_quote(row, *, now=None, path=CACHE_PATH, document=None):
    """Read-only exact origin/start/side lookup; no provider request on page load."""
    current = now or datetime.now(timezone.utc)
    binding = _binding(row) if isinstance(row, Mapping) else None
    if binding is None:
        return None
    doc = document if document is not None else _read(Path(path))
    entry = doc.get('quotes', {}).get(_key(row))
    if not isinstance(entry, dict) or entry.get('binding') != list(binding):
        return None
    quote = MarketConsensus.from_dict(entry.get('quote'))
    if quote is None or quote.candidate_id != _key(row):
        return None
    conflicts = doc.get('identity_conflicts', {})
    group_key = _native_hockey_group_key(binding)
    if group_key in conflicts:
        cutoff, fetched = _parse_utc(conflicts[group_key]), _parse_utc(quote.fetched_at)
        if cutoff is None or fetched is None or fetched <= cutoff:
            return None
    quote = replace(quote, candidate_id=str(row.get('candidate_id') or row.get('key') or ''))
    # Pre-match observations are not live prices and disappear at kickoff.
    start = _parse_utc(row.get('scheduled_start'))
    if start is None or start <= current or not quote_matches_candidate(quote, row):
        return None
    return observed_consensus(quote, candidate=row, now=current)


def _verified_nhl_id(group, doc, current):
    """Reuse a lookup id only, never an earlier price or game status."""
    sides = {}
    for row in group:
        if row.get('source') != 'team_sport_research':
            continue
        quote = load_cached_quote(row, now=current, document=doc)
        if not quote:
            return None
        identifier, stamp = quote.provider_event_id, _parse_utc(quote.fetched_at)
        if not (isinstance(identifier, str) and re.fullmatch(r'[1-9][0-9]{0,18}', identifier)
                and int(identifier) < 2**63 and stamp and current - FLOOR_PRICE_MAX_AGE <= stamp < current):
            return None
        sides[row['selected_competitor']] = (int(identifier), stamp)
    if len(sides) == 2 and len(set(sides.values())) == 1:
        return next(iter(sides.values()))[0]
    return None


def _bound_nhl_game(row, entries, names, api_id):
    """Require the new price response to repeat the exact, still pending fixture."""
    games = [e['game'] for e in entries if isinstance(e, dict)
             and isinstance(e.get('game'), dict) and e['game'].get('id') == api_id]
    return match_game(row, games, names) if len(games) == 1 else None


class _MinuteDeferred(Exception):
    """This event's API-Sports requests do not fit into the running minute; it stays due."""


def _minute_allowance(sport, api_key, governor):
    """Requests this sport's API may still take in the running minute, from the shared request ledger.

    The ledger sees every process and also the scanner of the same run. A governor without that ledger (a test
    double) or a ledger that cannot be read gives no bound here; the request itself then fails as before.
    """
    recent = getattr(governor, 'recent_request_count', None)
    if not callable(recent):
        return SIDE_REQUESTS_PER_MINUTE
    try:
        used = recent(api_key=api_key, provider=f'api-sports-{sport}', seconds=60)
    except APIBudgetError:
        return SIDE_REQUESTS_PER_MINUTE
    return SIDE_REQUESTS_PER_MINUTE - used


class _ProviderBodyError(ValueError):
    """Only fixed local codes may be persisted, never provider text or request URLs."""


_BODY_CODES = frozenset({
    'api_invalid_json', 'api_invalid_envelope', 'api_plan_error', 'api_reported_error',
    'api_invalid_response_list', 'api_invalid_paging', 'api_incomplete_page',
})


def safe_provider_error(exc):
    if type(exc) is _ProviderBodyError and len(exc.args) == 1:
        code = exc.args[0]
        if type(code) is str and code in _BODY_CODES:
            return code
    return type(exc).__name__


def _json_get(sport, endpoint, params, api_key, *, governor, get=requests.get, on_request=None):
    reservation = governor.reserve(api_key=api_key, provider=f'api-sports-{sport}',
        endpoint=endpoint, priority=APIBudgetPriority.BACKGROUND)
    response = None
    error = None
    try:
        if on_request is not None:
            on_request()
        response = get(HOSTS[sport] + '/' + endpoint, params=params,
            headers={'x-apisports-key': api_key}, timeout=10, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f'HTTP_{response.status_code}')
        try:
            payload = response.json()
        except ValueError:
            raise _ProviderBodyError('api_invalid_json') from None
        if not isinstance(payload, dict):
            raise _ProviderBodyError('api_invalid_envelope')
        if errors := payload.get('errors'):
            code = 'api_plan_error' if isinstance(errors, dict) and 'plan' in errors else 'api_reported_error'
            raise _ProviderBodyError(code)
        if not isinstance(payload.get('response'), list):
            raise _ProviderBodyError('api_invalid_response_list')
        paging = payload.get('paging') or {}
        if not isinstance(paging, dict):
            raise _ProviderBodyError('api_invalid_paging')
        if paging.get('total', 1) != 1:
            raise _ProviderBodyError('api_incomplete_page')
        return payload['response']
    except Exception as exc:
        error = safe_provider_error(exc)
        raise
    finally:
        governor.complete(reservation, response_headers=getattr(response, 'headers', None),
            http_status=getattr(response, 'status_code', None), error=error)


def _nhl_names(row, payload):
    """Resolve abbreviations using the original NHL event, not fuzzy names."""
    found = []
    for day in payload.get('gameWeek', []):
        for game in day.get('games', []):
            if str(game.get('id')) != row['provider_event_id']:
                continue
            if _parse_utc(game.get('startTimeUTC')) != _parse_utc(row['scheduled_start']):
                continue
            home, away = game.get('homeTeam', {}), game.get('awayTeam', {})
            if home.get('abbrev') != row['competitor_a'] or away.get('abbrev') != row['competitor_b']:
                continue
            names = []
            for team in (home, away):
                place, club = team.get('placeName', {}).get('default'), team.get('commonName', {}).get('default')
                if not isinstance(place, str) or not isinstance(club, str):
                    break
                names.append(place + ' ' + club)
            if len(names) == 2:
                found.append(tuple(names))
    return found[0] if len(found) == 1 else None


def match_game(row, games, names):
    sport = _sport(row)
    binding = _binding(row)
    if binding is None:
        return None
    native_hockey = row.get('fixture_source') == 'API-Hockey'
    found = []
    for game in games:
        if not isinstance(game, dict) or type(game.get('id')) is not int or game['id'] <= 0:
            continue
        if game.get('status', {}).get('short') != 'NS':
            continue
        league = game.get('league')
        if not isinstance(league, dict):
            continue
        if native_hockey:
            if str(game['id']) != binding[2] or league.get('name') != row.get('competition'):
                continue
        elif _identity_name(league.get('name')) != LEAGUES[sport].get(_identity_name(row.get('competition'))):
            continue
        if _parse_utc(game.get('date')) != _parse_utc(row.get('scheduled_start')):
            continue
        teams = game.get('teams', {})
        if native_hockey:
            if (not isinstance(teams, dict)
                    or any(not isinstance(teams.get(side), dict)
                           or type(teams[side].get('id')) is not int
                           or str(teams[side]['id']) != expected
                           for side, expected in zip(('home', 'away'), binding[7:9]))
                    or tuple(names) != (row['competitor_a'], row['competitor_b'])
                    or tuple(teams[side].get('name') for side in ('home', 'away')) != tuple(names)):
                continue
        pair = tuple(_identity_name(teams.get(side, {}).get('name')) for side in ('home', 'away'))
        if pair == tuple(_identity_name(n) for n in names):
            found.append(game)
    return found[0] if len(found) == 1 else None


def _odds_update(packet, fetched):
    """Update of the exact odds packet, never the game, response date or cache."""
    try:
        stamps = {_parse_utc(packet[k]) for k in ("update", "updated") if k in packet}
    except OverflowError:
        return None
    if len(stamps) == 1 and None not in stamps:
        stamp = stamps.pop()
        if stamp <= fetched:
            return stamp.isoformat()
    return None


def parse_game_quotes(entries, rows, game, *, fetched_at, names=None):
    """Exact game/side/market parsing of original API-Sports responses."""
    output = {}
    matching = [e for e in entries if isinstance(e, dict) and e.get('game') == game]
    if len(matching) != 1 or game.get('status', {}).get('short') != 'NS':
        return output
    updated = _odds_update(matching[0], fetched_at)
    for row in rows:
        if _binding(row) is None or _parse_utc(row['scheduled_start']) <= fetched_at:
            continue
        native_names = names or (row['competitor_a'], row['competitor_b'])
        if match_game(row, [game], native_names) is None:
            continue
        selected_side = 'Home' if row['selected_competitor'] == row['competitor_a'] else 'Away'
        points, conflicts, partitions, partition_conflicts = {}, set(), {}, set()
        for book in matching[0].get('bookmakers', []):
            if not isinstance(book, dict) or type(book.get('id')) is not int or book['id'] <= 0 or not str(book.get('name') or '').strip():
                continue
            book_id = f"api-sports-{_sport(row)}:{book['id']}"
            for market in book.get('bets', []):
                if not isinstance(market, dict) or type(market.get('id')) is not int or market['id'] != 2 or market.get('name') != 'Home/Away':
                    continue
                values = market.get('values', [])
                if not isinstance(values, list) or len(values) != 2 or {v.get('value') for v in values if isinstance(v, dict)} != {'Home', 'Away'}:
                    continue
                try:
                    # Invalid opposing odds reject a malformed two-way market, too.
                    pair = {v['value']: validate_decimal_odds(v['odd']) for v in values}
                except (TypeError, ValueError, KeyError):
                    continue
                point = QuotePoint(book['name'], pair[selected_side], book_id, fetched_at.isoformat())
                part = native_partition('H2H', 'including_overtime' if _sport(row) == 'basketball'
                    else 'including_overtime_shootout', book_id, fetched_at.isoformat(), fetched_at.isoformat(),
                    [(row['competitor_a'], pair['Home']), (row['competitor_b'], pair['Away'])])
                if updated and row['fixture_source'] == 'NHL' and _sport(row) == 'ice_hockey':
                    part['provider_updated_at'] = updated
                elif not updated and any(k in matching[0] for k in ("update", "updated")):
                    part['invalid_update'] = True
                if book_id in partitions and partitions[book_id] != part:
                    partition_conflicts.add(book_id)
                partitions[book_id] = part
                if book_id in points and points[book_id] != point:
                    conflicts.add(book_id)
                points[book_id] = point
        points = tuple(p for key, p in sorted(points.items()) if key not in conflicts)
        if not points:
            continue
        lowest, conservative, median, best = _summary_prices(sorted(p.odds for p in points))
        quote = MarketConsensus(None, str(row.get('candidate_id') or row.get('key')), 'H2H',
            'Home/Away including overtime', row['selected_competitor'], median, conservative,
            lowest, best, len(points), fetched_at.isoformat(), fetched_at.isoformat(),
            TEAM_PRICE_SOURCES[_sport(row)], points, str(game['id']), row['scheduled_start'],
            row['competitor_a'], row['competitor_b'], row['fixture_source'], row['provider_event_id'],
            native_market_partitions=tuple(partitions[point.bookmaker_id] for point in points
                if point.bookmaker_id not in partition_conflicts))
        if quote_matches_candidate(quote, row):
            output[quote.candidate_id] = quote
    return output


# Owner 25.10.2026 (Gesamtaudit D2): a native event without a bookmaker binding
# is a data gap of the provider pair, a spent budget is a deferral; neither is
# an operational error of the quotes run and neither fails the unit.
IDENTITY_GAP_REASONS = frozenset({
    'ambiguous_origin_events', 'conflicting_origin_identity',
    'native_identity_unavailable', 'native_identity_unbound',
})


def classify_refresh_error(sport, exc):
    """Return (bucket, label) for one per-event failure of the price refresh."""
    if isinstance(exc, APIBudgetError):
        return 'budget_deferred', f'{sport}:{type(exc).__name__}'
    if isinstance(exc, ValueError) and str(exc) in IDENTITY_GAP_REASONS:
        return 'identity_gaps', f'{sport}:{exc}'
    return 'errors', f'{sport}:{safe_provider_error(exc)}'


def refresh_team_sport_prices(rows, *, api_key, now=None, path=CACHE_PATH, governor=None, get=requests.get,
                             nhl_pages=None, min_gap=REFRESH_AFTER, capture_periods=False, nhl_regulation=()):
    """One bounded refresh in the existing worker; no new scheduler or database."""
    current = now or datetime.now(timezone.utc)
    if not api_key:
        return {'status': 'missing_key', 'quotes': 0}
    if current.tzinfo is None:
        raise ValueError('aware clock required')
    current = current.astimezone(timezone.utc)
    grouped = {}
    for row in rows:
        binding = _binding(row)
        if binding is not None and current < _parse_utc(binding[3]) <= current + timedelta(days=3):
            grouped.setdefault(binding[:4], []).append(row)
    if not grouped:
        return {'status': 'no_events', 'quotes': 0}
    identities = {}
    for group_id, group in grouped.items():
        row = group[0]
        identity = (_sport(row), row['scheduled_start'], _identity_name(row['competitor_a']),
                    _identity_name(row['competitor_b']), _identity_name(row['competition']))
        identities.setdefault(identity, set()).add(group_id)
    ambiguous = {key for keys in identities.values() if len(keys) > 1 for key in keys}
    target = Path(path)
    errors, checked, matched = [], 0, 0
    basketball_pages = []
    study, plans, outcomes, receipts = {}, {}, {}, {}
    if nhl_pages is not None:
        # Only the scheduled worker. Freeze all native projections before
        # opening any odds response, including events deferred by the budget.
        try:
            from nhl_markets import models, regulation_models
            from nhl_market_review import capture, observe_packet, run_coverage
            native = models(rows, current)
            # Attach only to existing target identities, never schedule a price
            # request or a winner row because a 60-minute projection exists.
            native += tuple(m for m in regulation_models(nhl_regulation, current)
                            if ('ice_hockey', 'NHL', m.event, m.start.isoformat()) in grouped)
            if native:
                outcomes = {m.event: 'deadline' for m in native}
                study.update(games=len(native), recorded=capture(target.parent, native, current),
                             packets=0, events=outcomes, odds_requests=0, requested=[],
                             reused_ids=0, both_2plus={})
                plans = {(m.event, m.start): m for m in native}
        except Exception as exc:
            study["capture_error"] = type(exc).__name__
    buckets = {'errors': errors, 'identity_gaps': [], 'budget_deferred': []}
    from time import monotonic
    deadline = monotonic() + 35
    try:
        with _writer_lock(target):
            doc = _read(target) or {'schema': 1, 'quotes': {}, 'attempts': {}}
            # Validate all native groups before the cooldown, per-sport cap, or
            # deadline can leave an old quote attached to a conflicting side.
            conflicts = {}
            for key, stamp in doc.get('identity_conflicts', {}).items():
                parts = key.split('|')
                start = _parse_utc(parts[-1]) if len(parts) == 4 and parts[:2] == ['ice_hockey', 'API-Hockey'] else None
                cutoff = _parse_utc(stamp)
                if start is not None and cutoff is not None and cutoff < start and current < start:
                    conflicts[key] = cutoff.isoformat()
            conflict_groups = {group_id for group_id, group in grouped.items()
                if group_id[:2] == ('ice_hockey', 'API-Hockey') and
                len({_group_role_identity(row) for row in group}) != 1}
            last_attempts = {key: last for key in map('|'.join, grouped)
                             if (last := _parse_utc(doc['attempts'].get(key))) is not None and last <= current}
            # Keep the genuine previous stamp even when the event cap or deadline skips a group.
            attempts = {key: last.isoformat() for key, last in last_attempts.items()}
            for group_id in sorted(conflict_groups):
                key = '|'.join(group_id)
                conflicts[key] = max(current, _parse_utc(conflicts.get(key)) or current).isoformat()
                buckets['identity_gaps'].append('ice_hockey:conflicting_origin_identity')
            # Current events only, one price per event/side; no accumulating history.
            wanted = {_key(r) for group_id, group in grouped.items() if group_id not in conflict_groups for r in group}
            doc['quotes'] = {k: v for k, v in doc['quotes'].items() if k in wanted}
            governor = governor or APIBudgetGovernor(DEFAULT_DB_PATH, daily_limit=100,
                critical_floor=5, recommendation_reserve=10, background_reserve=15)
            games_cache, nhl_cache, used = {}, {}, {}
            # Eight odds plus two UTC day lists do not fit in the nine-call window.
            # For scheduled multi-day NHL only, reuse a verified *lookup* id if available.
            split_nhl = len({start.date() for _, start in plans}) > 1
            # Events the minute limit left out before go first within their class (18.11.2026): the timer and
            # REFRESH_AFTER are both three hours, so the earlier games are often due again and would take the
            # minute in every run while the same late game waits. The stored order is the waiting order:
            # who waits longest goes first.
            waiting = doc.get('minute_deferred')
            order = {}
            for key in (waiting if isinstance(waiting, list) else ()):
                if isinstance(key, str):
                    order.setdefault(key, len(order))
            left_out = []
            resolved_wait = set()
            epoch = datetime.min.replace(tzinfo=timezone.utc)
            # Model rows (Wettfinder, Doublebet) first, then price-only snapshot rows (11.11.2026).
            # Within each class, keep minute deferrals first. Then prefer never/least recently
            # checked events so the cap and deadline cannot repeatedly pass over the same games.
            def priority(item):
                key = '|'.join(item[0])
                return (not any(r.get('source') == 'team_sport_research' for r in item[1]),
                        order.get(key, len(order)), last_attempts.get(key, epoch), item[0][3])
            for group_id, group in sorted(grouped.items(), key=priority):
                if group_id in conflict_groups:
                    continue
                if monotonic() >= deadline:
                    break
                sport, origin, event, start = group_id
                plan = plans.get((event, _parse_utc(start))) if origin == 'NHL' else None
                attempt_key = '|'.join(group_id)
                last = last_attempts.get(attempt_key)
                if last is not None and current - last < min_gap:
                    if plan:
                        outcomes[event] = 'cooldown'
                    resolved_wait.add(attempt_key)
                    continue
                if used.get(sport, 0) >= MAX_EVENTS_PER_SPORT:
                    if plan:
                        outcomes[event] = 'event_limit'
                    continue
                used[sport] = used.get(sport, 0) + 1
                date = _parse_utc(start).date().isoformat()
                try:
                    if group_id in ambiguous:
                        for r in group:
                            doc['quotes'].pop(_key(r), None)
                        raise ValueError('ambiguous_origin_events')
                    if len({_group_role_identity(row) for row in group}) != 1:
                        raise ValueError('conflicting_origin_identity')
                    names = (group[0]['competitor_a'], group[0]['competitor_b'])
                    if sport == 'ice_hockey' and origin == 'NHL':
                        # The NHL lists a game under its North American date, but an
                        # evening game starts after midnight UTC (10.11.2026). The week
                        # from the previous UTC day contains both possible dates.
                        # In the scheduled worker the same seven-day page also
                        # owns finals from the previous North American night.
                        lookback = 3 if nhl_pages is not None else 1
                        week = (_parse_utc(start) - timedelta(days=lookback)).date().isoformat()
                        if week not in nhl_cache:
                            native = get('https://api-web.nhle.com/v1/schedule/' + week, timeout=10, allow_redirects=False)
                            if native.status_code != 200:
                                raise ValueError('native_identity_unavailable')
                            nhl_cache[week] = native.json()
                            if nhl_pages is not None:
                                nhl_pages.append((current if now is not None else datetime.now(timezone.utc),
                                                  nhl_cache[week]))
                        names = _nhl_names(group[0], nhl_cache[week])
                    if names is None:
                        for r in group:
                            doc['quotes'].pop(_key(r), None)
                        raise ValueError('native_identity_unbound')
                    # The minute check stands directly before the API-Sports requests: the exits above need
                    # none and still drop a quote that lost its identity. A game list is only fetched when
                    # this game's odds request fits into the minute as well.
                    hint = (_verified_nhl_id(group, doc, current)
                            if plan and split_nhl and (sport, date) not in games_cache else None)
                    if hint is None and (sport, date) not in games_cache:
                        if _minute_allowance(sport, api_key, governor) < 2:
                            raise _MinuteDeferred()
                        games_cache[sport, date] = _json_get(sport, 'games', {'date': date}, api_key, governor=governor, get=get)
                        if capture_periods is True and sport == 'basketball':
                            observed = current if now is not None else datetime.now(timezone.utc)
                            basketball_pages.append((date, observed, games_cache[sport, date]))
                    game = None if hint else match_game(group[0], games_cache[sport, date], names)
                    if game is not None:
                        matched += 1
                    if hint or game is not None:
                        if _minute_allowance(sport, api_key, governor) < 1:
                            raise _MinuteDeferred()
                        def mark_request():
                            # A reservation denied by the daily budget is not a request.
                            study['odds_requests'] += 1
                            study['requested'].append(event)
                            study['reused_ids'] += int(hint is not None)

                        entries = _json_get(sport, 'odds', {'game': hint or game['id']}, api_key,
                                            governor=governor, get=get, on_request=mark_request if plan else None)
                        for r in group:
                            doc['quotes'].pop(_key(r), None)
                        if hint:
                            game = _bound_nhl_game(group[0], entries, names, hint)
                            matched += int(game is not None)
                    if game is not None:
                        # The recorded retrieval clock belongs to the actual completed call.
                        fetched = current if now is not None else datetime.now(timezone.utc)
                        native_valid = not plan
                        if plan and fetched >= plan.start:
                            outcomes[event] = 'already_started'
                        if plan and fetched < plan.start:
                            try:
                                from nhl_refresh import _games, _target
                                # Recheck native IDs, status and time, not only team names.
                                native_game = _games(nhl_pages, fetched+timedelta(microseconds=1)).get(event)
                                if plan.home_win is None:
                                    # Price-only identities have no winner row. Bind the exact
                                    # model team IDs and timestamp before accepting its lines.
                                    source_row = dict(group[0], competitor_a_id=plan.home_id,
                                                      competitor_b_id=plan.away_id, modeled_at=plan.modeled.isoformat())
                                    if any((r["competitor_a"], r["competitor_b"]) != (plan.home, plan.away)
                                           for r in group):
                                        native_game = None
                                else:
                                    source_row = next(r for r in group if r.get('source') == 'team_sport_research')
                                if native_game and _target(source_row, *native_game, fetched):
                                    native_valid = True
                                    outcomes[event] = observe_packet(
                                        target.parent, plan, game, entries, fetched, both_status=study['both_2plus'])
                                    if outcomes[event] == 'recorded':
                                        receipts[plan] = fetched
                                        study["packets"] += 1
                                else:
                                    outcomes[event] = 'native_mismatch'
                            except Exception as exc:
                                outcomes[event] = 'packet_error'
                                study["packet_error"] = type(exc).__name__
                        # A native status or role conflict also invalidates the H2H lookup id.
                        quotes = parse_game_quotes(entries, group, game, fetched_at=fetched, names=names) if native_valid else {}
                        for quote in quotes.values():
                            row = next(r for r in group if str(r.get('candidate_id') or r.get('key')) == quote.candidate_id)
                            key = _key(row)
                            doc['quotes'][key] = {'binding': list(_binding(row)), 'quote': replace(quote, candidate_id=key).to_dict()}
                    else:
                        if plan:
                            outcomes[event] = ('no_matching_game' if not hint else
                                               'game_mismatch' if entries else 'empty_response')
                        for r in group:
                            doc['quotes'].pop(_key(r), None)
                    checked += 1
                except _MinuteDeferred:
                    if plan:
                        outcomes[event] = 'minute_limit'
                    # Not an attempt: no stamp, no slot of the per-sport cap. The game keeps its cached quote
                    # and goes first within its class in the next run.
                    used[sport] -= 1
                    left_out.append(attempt_key)
                    if f'{sport}:minute_limit' not in buckets['budget_deferred']:
                        buckets['budget_deferred'].append(f'{sport}:minute_limit')
                    continue
                except Exception as exc:
                    bucket, label = classify_refresh_error(sport, exc)
                    if plan:
                        outcomes[event] = bucket
                    buckets[bucket].append(label)
                attempts[attempt_key] = current.isoformat()
                resolved_wait.add(attempt_key)
            # Still waiting, oldest first: left out before and again or not reached this time, then the
            # games left out in this run for the first time.
            due_keys = {'|'.join(group_id) for group_id in grouped if group_id not in conflict_groups}
            kept = [key for key in order if key in due_keys and key not in resolved_wait]
            left_out = kept + [key for key in left_out if key not in order]
            doc.update(attempts=attempts, updated_at=current.isoformat(), errors=errors,
                       identity_gaps=buckets['identity_gaps'], budget_deferred=buckets['budget_deferred'],
                       minute_deferred=left_out)
            if conflicts:
                doc['identity_conflicts'] = conflicts
            else:
                doc.pop('identity_conflicts', None)
            text = json.dumps(doc, ensure_ascii=False, separators=(',', ':'))
            if len(text.encode('utf-8')) > MAX_CACHE_BYTES:
                raise ValueError('bounded_quote_cache_exceeded')
            atomic_write_text(target, text)
            if plans:
                try:
                    study["coverage"] = run_coverage(target.parent, receipts)
                except Exception as exc:
                    study["coverage_error"] = type(exc).__name__
            if errors:
                status = 'partial'
            elif buckets['budget_deferred'] and not checked:
                status = 'budget_deferred'
            else:
                status = 'complete'
            report = {'status': status, 'checked': checked, 'matched_games': matched, 'quotes': len(doc['quotes']),
                      **({'nhl_lines': study} if study else {}),
                      'errors': errors, 'identity_gaps': buckets['identity_gaps'],
                      'budget_deferred': buckets['budget_deferred']}
    except OSError as exc:
        return {'status': 'unavailable', 'error_type': type(exc).__name__, 'quotes': 0}
    # Research only, after committing and unlocking the price cache. No extra
    # requests, no odds pages and no effects on the price status or attempts.
    if basketball_pages:
        try:
            from scanners.basketball_api_periods import capture
            report['basketball_periods'] = capture(target.parent / 'sports_completed_history.db', basketball_pages)
        except Exception:
            report['basketball_periods'] = {'pages': len(basketball_pages), 'errors': 1}
    return report


def attach_cached_team_prices(rows, *, now=None, path=CACHE_PATH):
    current = now or datetime.now(timezone.utc)
    rows = tuple(rows)
    doc = _read(Path(path))
    conflicts = _native_role_conflict_keys(rows, current)
    result = []
    for row in rows:
        native = (isinstance(row, Mapping) and _sport(row) == 'ice_hockey'
                  and str(row.get('fixture_source') or '').casefold() == 'api-hockey')
        group = _native_hockey_group_key(_binding(row)) if native else None
        quote = None if group in conflicts else load_cached_quote(row, now=current, document=doc)
        if quote is not None:
            result.append(dict(row, reference_quote=quote.to_dict()))
        elif native:
            # Native cached receipts own the roles and league. A legacy
            # embedded MarketConsensus alone cannot prove either participant ID.
            result.append(dict({k: v for k, v in row.items() if not k.startswith('reference_quote_')
                and k != 'reference_price_evaluated_at'}, reference_quote=None, reference_price_status='UNAVAILABLE'))
        else:
            result.append(row)
    return result


def quarantine_native_hockey_price_conflicts(rows, *, now=None, path=CACHE_PATH):
    """Keep the local identity decision even on a price-worker cooldown."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    keys = _native_role_conflict_keys(rows, current)
    if not keys:
        return 0
    target = Path(path)
    with _writer_lock(target):
        doc = _read(target) or {'schema': 1, 'quotes': {}, 'attempts': {}}
        cutoffs = doc.setdefault('identity_conflicts', {})
        for key in keys:
            cutoffs[key] = max(current, _parse_utc(cutoffs.get(key)) or current).isoformat()
        # Store only short-lived native scope keys and remove cached prices
        # for both sides, while leaving unrelated quotas/attempt clocks alone.
        doc['quotes'] = {k: v for k, v in doc['quotes'].items() if not isinstance(v, dict)
            or _native_hockey_group_key(v.get('binding')) not in keys}
        packed = json.dumps(doc, ensure_ascii=False, separators=(',', ':'))
        if len(packed.encode('utf-8')) > MAX_CACHE_BYTES:
            raise OSError('bounded_quote_cache_exceeded')
        atomic_write_text(target, packed)
    return len(keys)


if __name__ == '__main__':
    from config_loader import load_app_config
    from riskobet_ui import load_riskobet_view
    rows = snapshot_price_rows(load_riskobet_view().snapshots.values())
    print(json.dumps(refresh_team_sport_prices(rows, api_key=load_app_config().api_football_key)))
