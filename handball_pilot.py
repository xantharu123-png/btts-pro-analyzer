"""Internal European handball 1X2 pilot; default CLI is read-only."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import logging
from math import isclose, isfinite
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

from config_loader import load_handball_api_key
from handball_lines import daily_summary, fit_pair, freeze_pair
from handball_market_review import review_handball_market
from handball_model_study import parse_season_results
from handball_pilot_model import goal_margin_from_1x2, predict_with_breakdown
from handball_publication import (
    _display_row, _modal_side, _passes_floor, build_handball_model_publication, build_handball_publication,
    handball_1x2_median, validate_handball_model_publication, validated_split,
)
from runtime_paths import PROJECT_ROOT, RUNTIME_STATE_DIR, atomic_write_text, prepare_trusted_runtime_database_path
from scanners.api_handball import APIHandballClient, HANDBALL_LEAGUES, MAX_PRICE_AGE, HandballSourceError


_ZONE = ZoneInfo('Europe/Zurich')
_MAX_PRICE_CALLS = 4
_PROVIDER_STOP = {'api_rate_limit', 'api_rate_limit_deferred', 'api_budget_unavailable', 'api_access_denied'}
_HORIZON = timedelta(hours=36)
_ODDS_HORIZON = timedelta(days=7)
_RETRY_HORIZON = timedelta(hours=12)
_RETRY_INTERVAL = timedelta(hours=2, minutes=45)
_MAX_RETRY_GAMES = 2  # one exact fixture proof and at most one odds call per game
_RETRYABLE = frozenset({
    'provider_omitted_fixture', 'incomplete_1x2', 'price_stale', 'price_identity_mismatch',
    'price_timestamp_invalid', 'ambiguous_price_rows', 'ambiguous_bookmakers', 'invalid_receipt_clock',
    'price_predates_revision', 'api_transport_error', 'api_http_error', 'api_invalid_json',
    'api_rate_limit', 'api_rate_limit_deferred', 'api_budget_unavailable', 'api_incomplete_page',
    'attempt_incomplete',
})


def _utcnow():
    return datetime.now(timezone.utc)


def _season(now):
    local = now.astimezone(_ZONE)
    return local.year - int(local.month < 7)


def _path(now, country='DE', directory=None):
    # Keep the existing German receipt path; other leagues cannot share it.
    suffix = '' if country == 'DE' else f'_{country.lower()}'
    directory = Path(directory) if directory is not None else RUNTIME_STATE_DIR
    return directory / f'handball_pilot{suffix}_{_season(now)}.json'


def _finite_float(raw):
    value = float(raw)
    if not isfinite(value):
        raise ValueError('nonfinite_handball_state')
    return value


def _aware_clock(raw):
    if not isinstance(raw, str):
        raise ValueError('invalid_handball_clock')
    value = datetime.fromisoformat(raw)
    if value.utcoffset() is None:
        raise ValueError('invalid_handball_clock')
    return value


def _load(path):
    if not path.exists():
        return {'version': 2, 'forecasts': {}, 'run': {}}
    data = json.loads(path.read_text(encoding='utf-8'), parse_float=_finite_float, parse_constant=_finite_float)
    if (not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] not in {1, 2, 3}
            or not isinstance(data.get('forecasts'), dict) or not isinstance(data.get('run'), dict)):
        raise ValueError('unknown_handball_pilot_state')
    run = data['run']
    if (('status' in run and not isinstance(run['status'], str))
            or ('day' in run and (not isinstance(run['day'], str)
                                 or date.fromisoformat(run['day']).isoformat() != run['day']))
            or ('diagnostics' in run and not isinstance(run['diagnostics'], dict))):
        raise ValueError('invalid_handball_run')
    for row in data['forecasts'].values():
        if not isinstance(row, dict):
            raise ValueError('invalid_handball_forecast')
        fixture = row.get('fixture')
        p = row.get('p')
        if (not isinstance(fixture, list) or len(fixture) != 5
                or any(type(value) is not int or not 0 < value < 2**63 for value in fixture[:4])
                or fixture[2] == fixture[3] or not isinstance(p, dict) or p.keys() != {'home', 'draw', 'away'}
                or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in p.values())
                or not isclose(sum(p.values()), 1., rel_tol=0., abs_tol=1e-6)):
            raise ValueError('invalid_handball_forecast')
        if 'strength_split' in row:
            validated_split(row['strength_split'], p)
        decided = _aware_clock(row.get('decided_at'))
        if decided >= _aware_clock(fixture[4]):
            raise ValueError('invalid_handball_decision_clock')
        if 'price_source_at' in row:
            source = _aware_clock(row['price_source_at'])
            observed = _aware_clock(row.get('price_observed_at'))
            if source > observed:
                raise ValueError('invalid_handball_price_clock')
        if 'revision_confirmed_at' in row and _aware_clock(row['revision_confirmed_at']) > decided:
            raise ValueError('invalid_handball_revision_clock')
    if 'fixture_revisions' in data:
        archive = data['fixture_revisions']
        if (not isinstance(archive, dict) or type(archive.get('version')) is not int or archive['version'] != 1
                or not isinstance(archive.get('history'), dict)
                or not isinstance(archive.get('schedule', {}), dict)
                or any(not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
                       for rows in archive['history'].values())):
            raise ValueError('invalid_handball_fixture_revisions')
        for change in archive.get('schedule', {}).values():
            if (not isinstance(change, dict) or not isinstance(change.get('fixture'), list)
                    or len(change['fixture']) != 5):
                raise ValueError('invalid_handball_revision_schedule')
            _aware_clock(change.get('confirmed_at'))
    if 'price_checks' in data:
        checks = data['price_checks']
        if (not isinstance(checks, dict) or type(checks.get('version')) is not int or checks['version'] != 1
                or not isinstance(cases := checks.get('cases'), dict) or len(cases) > 512):
            raise ValueError('invalid_handball_price_checks')
        for key, case in cases.items():
            if (not re.fullmatch(r'[1-9][0-9]{0,18}', key) or key not in data['forecasts']
                    or not isinstance(case, dict) or case.keys() != {'reason', 'checked_at'}
                    or not isinstance(case['reason'], str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', case['reason'])):
                raise ValueError('invalid_handball_price_case')
            if not (_aware_clock(data['forecasts'][key]['decided_at']) <= _aware_clock(case['checked_at'])
                    < _aware_clock(data['forecasts'][key]['fixture'][4])):
                raise ValueError('invalid_handball_price_case_clock')
    if 'model_publication' in data:
        if data['version'] != 3:
            raise ValueError('invalid_handball_model_snapshot_version')
        validate_handball_model_publication(data['model_publication'], data['forecasts'])
    return data


def _write(path, data):
    data['version'] = 3 if 'publication' in data else 2
    atomic_write_text(path, json.dumps(data, allow_nan=False, sort_keys=True))


def _retain_chain_prices(path, league, data, markets, fetched):
    if not markets or os.getenv('BETBOY_HANDBALL_PILOT') != '1' or not os.getenv('INVOCATION_ID'):
        return
    try:
        from chain_handball import retain_prices
        retain_prices(path.parent, league, data, markets, fetched)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError, AttributeError) as exc:
        logging.getLogger(__name__).warning("Handball chain prices unavailable: %s", type(exc).__name__)


def _identity(game):
    return [game.league_id, game.season, game.home_id, game.away_id, game.starts_at.isoformat()]


def _note_revised_schedule(data, game, observed):
    if game.status != 'NS':
        return
    archive = data.get('fixture_revisions', {})
    key = str(game.game_id)
    if key not in archive.get('history', {}):
        return
    schedule = archive.setdefault('schedule', {})
    revised = _identity(game)
    if schedule.get(key, {}).get('fixture') != revised:
        schedule[key] = {'fixture': revised, 'confirmed_at': observed.isoformat()}


def _report(data):
    forecasts = data['forecasts'].values()
    return {
        'status': 'not_run', **data['run'],
        'modelled': len(forecasts), 'priced': sum(bool(row.get('odds')) for row in forecasts),
        'superseded': sum(map(len, data.get('fixture_revisions', {}).get('history', {}).values())),
        'settled': sum('result' in row for row in forecasts),
        **({'price_cases': {key: case['reason'] for key, case in data['price_checks']['cases'].items()}}
           if 'price_checks' in data else {}),
        **review_handball_market(forecasts),
    }


def read_report(path=None):
    """Read paired scores and the last attempt; never open the provider."""
    return _report(_load(Path(path) if path is not None else _path(_utcnow())))


def _collect_league_prices(client, league, season, *, games, forecasts, pending, run, clock):
    requested = clock()
    run['unpriced_pending'] = len(pending)
    eligible = {game.game_id: game for game in games
                if game.status == 'NS' and requested < game.starts_at <= requested + _ODDS_HORIZON}
    if not eligible:
        return {}, {}, {}, requested

    run['price_checks'] = 1
    try:
        fetch = getattr(client, 'league_prices_with_diagnostics', None)
        offers, reasons = (fetch(league, season, now=requested) if fetch is not None else
                           (client.league_prices(league, season, now=requested), {}))
    except HandballSourceError as exc:
        return {exc.code: 1}, {}, dict.fromkeys(eligible, exc.code), requested
    fetched = clock()
    matched = {game_id: offer for game_id, offer in offers.items()
               if game_id in eligible and requested <= fetched < eligible[game_id].starts_at
               and fetched - MAX_PRICE_AGE < offer.updated_at <= fetched and offer.bookmakers}
    before_revision = set()
    for game_id, offer in matched.items():
        confirmed = forecasts.get(str(game_id), {}).get('revision_confirmed_at')
        if confirmed is not None and offer.updated_at < datetime.fromisoformat(confirmed):
            before_revision.add(game_id)
    for game_id in before_revision:
        matched.pop(game_id)
        reasons[game_id] = 'price_predates_revision'
    for game_id, offer in offers.items():
        if game_id in eligible and game_id not in matched and game_id not in reasons:
            reasons[game_id] = ('invalid_receipt_clock' if fetched < requested else
                                'outside_prematch_window' if fetched >= eligible[game_id].starts_at else
                                'price_timestamp_invalid' if offer.updated_at > fetched else
                                'price_stale' if offer.updated_at <= fetched - MAX_PRICE_AGE else 'incomplete_1x2')
    run['quote_fixtures'] = len(matched)
    for game, row in pending:
        offer = matched.get(game.game_id)
        if offer is not None:
            row.update(odds=offer.bookmakers, price_source_at=offer.updated_at.isoformat(),
                       price_observed_at=fetched.isoformat())
            run['newly_priced'] += 1
            run['unpriced_pending'] -= 1
    if matched:
        diagnostics = ({'no_complete_1x2_for_pending': run['unpriced_pending']}
                       if run['unpriced_pending'] else {})
        if before_revision:
            diagnostics['price_predates_revision'] = len(before_revision)
        return diagnostics, matched, reasons, fetched
    if before_revision:
        return {'price_predates_revision': len(before_revision)}, {}, reasons, fetched
    if fetched < requested or any(game_id in eligible and fetched >= eligible[game_id].starts_at
                                    for game_id in offers):
        return {'outside_prematch_window': 1}, {}, reasons, max(fetched, requested)
    return {'no_complete_1x2': 1}, {}, reasons, fetched


def _price_reason(key, forecasts, markets, publication, reasons):
    if key in publication['rows']:
        return 'matched'
    if (market := markets.get(int(key))) is None:
        return reasons.get(int(key), 'provider_omitted_fixture')
    if (side := _modal_side(forecasts[key]['p'])) is None:
        return 'model_tie'
    median = handball_1x2_median(market, side)
    return 'incomplete_1x2' if median is None else 'below_floor' if not _passes_floor(median) else 'not_publishable'


def run_pilot(client, *, path=None, clock=_utcnow, league=None, started=None):
    """One attempted collection per Zurich day; the worker owns a separate lock."""
    started = clock() if started is None else started
    path = prepare_trusted_runtime_database_path(Path(path) if path is not None else
                                                 _path(started, league.code if league else 'DE'))
    data = _load(path)
    day = started.astimezone(_ZONE).date().isoformat()
    if data['run'].get('day') == day:
        return _report(data)

    run = {'day': day, 'status': 'started', 'scheduled': 0, 'training_games': 0,
           'unconfirmed_finals': 0, 'changed_fixture': 0, 'result_revisions': 0,
           'price_checks': 0, 'quote_fixtures': 0, 'newly_priced': 0,
           'unpriced_pending': 0, 'diagnostics': {}}
    data['run'] = run
    if league is not None:
        data['publication'] = {'league_code': league.code, 'rows': {}}
        data['price_checks'] = {'version': 1, 'cases': {}}
    # A failed or interrupted run also spends part of the request budget.
    _write(path, data)
    try:
        season = _season(started)
        games = client.league_games(league, season) if league else client.bundesliga_games(season)
    except HandballSourceError as exc:
        run.update(status='unavailable', diagnostics={exc.code: 1})
        _write(path, data)
        return _report(data)

    now = clock()
    completed = [game for game in games if game.status == 'FT' and game.starts_at < now
                 and game.home_score is not None and game.away_score is not None]
    completed.sort(key=lambda game: (game.starts_at, game.game_id))
    final_ids = {game.game_id for game in completed}
    run['unconfirmed_finals'] = sum(game.status == 'FT' and game.game_id not in final_ids for game in games)
    history = [(game.home_id, game.away_id, game.home_score, game.away_score) for game in completed]
    line_history = None
    if league is not None:
        # Store a compact, replaceable input from this existing request, not whole provider replies.
        data['study_input'] = {'version': 1, 'observed_at': now.isoformat(), 'games': [
            [game.game_id, game.starts_at.isoformat(), game.home_id, game.away_id, game.home_score, game.away_score]
            for game in completed
        ]}
        profile = next(p for p in HANDBALL_LEAGUES if p.code == league.code)
        line_history = parse_season_results(data['study_input'], as_of=now, season=season, league_clock=profile.clock)
    forecasts = data['forecasts']
    for game in games:
        key = str(game.game_id)
        row = forecasts.get(key)
        if row is None:
            _note_revised_schedule(data, game, now)
            continue
        previous = row.get('result')
        if row['fixture'] != _identity(game):
            archive = data.setdefault('fixture_revisions', {'version': 1, 'history': {}})['history']
            archive.setdefault(key, []).append(forecasts.pop(key))
            _note_revised_schedule(data, game, now)
            run['changed_fixture'] += 1
            run['result_revisions'] += int(previous is not None)
            continue
        if game.game_id in final_ids:
            row['result'] = ('home' if game.home_score > game.away_score else
                             'away' if game.home_score < game.away_score else 'draw')
        else:
            row.pop('result', None)
        if previous is not None and previous != row.get('result'):
            run['result_revisions'] += 1

    upcoming = sorted((game for game in games if game.status == 'NS' and now < game.starts_at <= now + _HORIZON),
                      key=lambda game: (game.starts_at, game.game_id))
    run.update(scheduled=len(upcoming), training_games=len(history))
    pending = []
    for game in upcoming:
        key = str(game.game_id)
        if key not in forecasts:
            fit = predict_with_breakdown(history, home_id=game.home_id, away_id=game.away_id)
            if fit is None:
                continue
            probability, split = fit
            pair = None
            if line_history is not None and game.game_id not in final_ids:
                pair = fit_pair(line_history[1], day=game.starts_at.astimezone(profile.clock).date(),
                                home=game.home_id, away=game.away_id)
            decided = clock()
            if not now <= decided < game.starts_at:
                continue
            forecasts[key] = {'fixture': _identity(game), 'p': probability, 'decided_at': decided.isoformat()}
            if pair is not None:
                forecasts[key]['lines'] = freeze_pair(pair, profile=league, key=key, row=forecasts[key])
            if split is not None:
                margin = goal_margin_from_1x2(tuple(probability[k] for k in ('home', 'draw', 'away')))
                if margin is not None and isclose(margin, split.attack + split.defence + split.home_edge,
                                                  rel_tol=0., abs_tol=1e-6):
                    forecasts[key]['strength_split'] = {'version': 1, 'attack': split.attack,
                                                        'defence': split.defence, 'home_edge': split.home_edge}
            changed = data.get('fixture_revisions', {}).get('schedule', {}).get(key, {})
            if changed.get('fixture') == _identity(game):
                forecasts[key]['revision_confirmed_at'] = changed['confirmed_at']
        row = forecasts[key]
        if row['fixture'] == _identity(game) and 'result' not in row and not row.get('odds'):
            pending.append((game, row))
    # Persist the independent prediction and its exact schedule names before
    # looking at the market. A failed price request cannot hide those cards.
    if league is not None:
        data['model_publication'] = build_handball_model_publication(
            league, season=season, games=upcoming, forecasts=forecasts, observed_at=now,
        )
    _write(path, data)

    if league is not None:
        diagnostics, matches, reasons, fetched = _collect_league_prices(
            client, league, season, games=games, forecasts=forecasts, pending=pending, run=run, clock=clock,
        )
        data['publication'] = build_handball_publication(
            league, games=upcoming, forecasts=forecasts, markets=matches, observed_at=fetched,
        )
        cases = data['price_checks']['cases']
        for game in upcoming:
            key = str(game.game_id)
            if (key in forecasts and forecasts[key]['fixture'] == _identity(game)
                    and _aware_clock(forecasts[key]['decided_at']) <= fetched < game.starts_at):
                cases[key] = {'checked_at': fetched.isoformat(), 'reason':
                              _price_reason(key, forecasts, matches, data['publication'], reasons)}
        run.update(status=('partial_prices' if diagnostics else 'completed') if games else 'empty_schedule',
                   diagnostics=diagnostics)
        _write(path, data)
        _retain_chain_prices(path, league, data, matches, fetched)
        return _report(data)

    diagnostics = Counter()
    pending.sort(key=lambda pair: (bool(pair[1].get('last_price_attempt')), pair[0].starts_at))
    for game, row in pending[:_MAX_PRICE_CALLS]:
        requested = clock()
        if requested >= game.starts_at:
            continue
        if 'revision_confirmed_at' in row:
            continue  # Legacy offers have no provider clock to bind to the new schedule.
        row['last_price_attempt'] = requested.isoformat()
        run['price_checks'] += 1
        try:
            books = client.prices(game, now=requested)
        except HandballSourceError as exc:
            diagnostics[exc.code] += 1
            break  # provider failures should not consume the remaining allowance
        fetched = clock()
        if fetched >= game.starts_at or fetched < requested:
            diagnostics['outside_prematch_window'] += 1
        elif books:
            row.update(odds=books, price_observed_at=fetched.isoformat())
        else:
            diagnostics['no_complete_1x2'] += 1
    run.update(status=('partial_prices' if diagnostics else 'completed') if games else 'empty_schedule',
               diagnostics=dict(diagnostics))
    _write(path, data)
    return _report(data)


def home_archive(directory, as_of):
    """Only model receipts reconciled with the same league's verified final."""
    from handball_market_review import home_win_review

    leagues, all_rows = {}, []
    season = _season(as_of)
    for league in HANDBALL_LEAGUES:
        path = _path(as_of, league.code, directory)
        if not path.is_file():
            leagues[league.code] = {"status": "missing"}
            continue
        try:
            data = _load(path)
            archive = parse_season_results(data.get("study_input"), as_of=as_of, season=season,
                                           league_clock=league.clock)
            if archive is None:
                leagues[league.code] = {"status": "no_verified_archive"}
                continue
            # A matchless day has no publication id. The archived fixtures
            # still carry the league id; never infer it from the game id.
            ids = {row["fixture"][0] for row in data["forecasts"].values()}
            if league.pinned_id is not None:
                ids.add(league.pinned_id)
            for panel in ("publication", "model_publication"):
                p = data.get(panel, {})
                if not isinstance(p, dict) or p.get("league_code", league.code) != league.code:
                    ids.add(None)
                elif p.get("league_id") is not None:
                    ids.add(p["league_id"] if type(p["league_id"]) is int else None)
            if len(ids) != 1 or None in ids:
                leagues[league.code] = {"status": "unknown_league"}
                continue
            league_id = next(iter(ids))
            rows = []
            for _, start, key, home, away, x, y in archive[1]:
                row = data["forecasts"].get(str(key))
                result = "home" if x > y else "away" if x < y else "draw"
                if (row and row.get("result") == result
                        and row["fixture"][:4] == [league_id, season, home, away]
                        and _aware_clock(row["fixture"][4]) == start):
                    rows.append(row)
            leagues[league.code] = dict(status="ok", **home_win_review(rows, as_of))
            all_rows.extend(rows)
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            leagues[league.code] = {"status": "invalid"}
    return dict(season=season, leagues=leagues, overall=home_win_review(all_rows, as_of))

def read_europe_report(*, directory=None, now=None):
    """Read independent league evidence without API requests or file writes."""
    now = _utcnow() if now is None else now
    day = now.astimezone(_ZONE).date().isoformat()
    leagues, comparisons = {}, {}
    for league in HANDBALL_LEAGUES:
        try:
            state = _load(_path(now, league.code, directory))
            leagues[league.code] = _report(state)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            leagues[league.code] = {'status': 'local_state_invalid', 'diagnostics': {'local_state_invalid': 1}}
            state = None
        comparisons[league.code] = daily_summary(league, state, _season(now), now)
    today = [r['status'] for r in leagues.values() if r.get('day') == day]
    invalid = sum(r['status'] == 'local_state_invalid' for r in leagues.values())
    if invalid:
        status = 'unavailable' if invalid == len(leagues) else 'partial'
    elif not today:
        status = 'stale' if any(r.get('day') for r in leagues.values()) else 'not_run'
    elif len(today) == len(leagues) and len(set(today)) == 1 and today[0] in {'completed', 'unavailable'}:
        status = today[0]
    else:
        status = 'partial'
    return {'status': status, 'day': day, 'leagues': leagues, 'line_comparison': comparisons}


def run_europe(client, *, directory=None, clock=_utcnow, started=None):
    """One catalogue, one schedule and at most one odds batch per league/day."""
    started = clock() if started is None else started
    existing = read_europe_report(directory=directory, now=started)
    # Each league stamps the date before its first provider request. Any current
    # stamp also guards the shared catalogue and all leagues after interruption.
    if any(r.get('day') == existing['day'] for r in existing['leagues'].values()):
        return existing
    # Rotate processing order so a provider-wide interruption cannot always
    # cost the same league its first daily attempt.
    offset = started.astimezone(_ZONE).date().toordinal() % len(HANDBALL_LEAGUES)
    rotation = HANDBALL_LEAGUES[offset:] + HANDBALL_LEAGUES[:offset]
    for league in rotation:
        if existing['leagues'][league.code]['status'] == 'local_state_invalid':
            continue  # Never reconstruct or overwrite a damaged league ledger.
        report = run_pilot(client, league=league, path=_path(started, league.code, directory), clock=clock,
                           started=started)
        if _PROVIDER_STOP.intersection(report.get('diagnostics', {})):
            break
    return read_europe_report(directory=directory, now=started)


def refresh_europe_prices(client, *, directory=None, clock=_utcnow):
    """Retry only already-modelled missing prices near kickoff, never a full scan."""
    started = clock()
    season = _season(started)
    summary = {'status': 'completed', 'attempted': 0, 'published': 0, 'deferred': 0, 'cases': []}
    due = []
    for league in HANDBALL_LEAGUES:
        path = _path(started, league.code, directory)
        try:
            data = _load(path)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            summary['cases'].append({'league': league.code, 'reason': 'local_state_invalid'})
            continue
        publication = data.get('publication', {})
        if not isinstance(publication, dict):
            summary['cases'].append({'league': league.code, 'reason': 'local_state_invalid'})
            continue
        league_id = publication.get('league_id')
        if (data['version'] != 3 or publication.get('league_code') != league.code or type(league_id) is not int
                or not 0 < league_id < 2**63 or not isinstance(publication.get('rows'), dict)):
            continue
        for key, case in data.get('price_checks', {}).get('cases', {}).items():
            checked_at = _aware_clock(case['checked_at'])
            row = data['forecasts'][key]
            fixture = row['fixture']
            start = _aware_clock(fixture[4])
            if (fixture[:2] != [league_id, season] or 'result' in row
                    or not started < start <= started + _RETRY_HORIZON
                    or start - _aware_clock(row['decided_at']) > _HORIZON
                    or not _RETRY_INTERVAL <= started - checked_at <= _HORIZON):
                continue
            reason = case['reason']
            if reason == 'matched':
                previous = publication['rows'].get(key)
                if _display_row(league, league_id, season, int(key), row, previous, started) is not None:
                    continue
            elif reason not in _RETRYABLE:
                continue
            due.append((checked_at, start, league.code, int(key), league, path, data))
    # Games starting before the next regular pass get priority; otherwise rotate
    # by the last real check so one persistently missing market cannot starve others.
    due.sort(key=lambda item: (item[1] > started + timedelta(hours=3), *item[:4]))
    for _, start, _, game_id, league, path, data in due[:_MAX_RETRY_GAMES]:
        attempt = clock()
        if not started <= attempt < start:
            continue
        key = str(game_id)
        row = data['forecasts'][key]
        cases = data['price_checks']['cases']
        previous_case = cases[key]
        league_id, _, home, away, _ = row['fixture']
        stored_path = prepare_trusted_runtime_database_path(path)
        cases[key] = {'reason': 'attempt_incomplete', 'checked_at': attempt.isoformat()}
        _write(stored_path, data)
        summary['attempted'] += 1
        confirmed = False
        retained = None
        try:
            game, reason = client.confirm_price_game(league, game_id=game_id, league_id=league_id,
                season=season, home_id=home, away_id=away, starts_at=start, now=attempt)
            confirmed = True
            request = clock()
            if game is not None and (game.game_id != game_id or _identity(game) != row['fixture'] or game.status != 'NS'):
                game, reason = None, 'fixture_identity_mismatch'
            if game is not None and attempt <= request < start:
                market, reason = client.price_with_diagnostic(game, now=request)
                received = clock()
                if market is not None:
                    revision = row.get('revision_confirmed_at')
                    if not request <= received < start:
                        market, reason = None, 'outside_prematch_window'
                    elif not received - MAX_PRICE_AGE < market.updated_at <= received:
                        market, reason = None, ('price_stale' if market.updated_at <= received - MAX_PRICE_AGE
                                                else 'price_timestamp_invalid')
                    elif revision is not None and market.updated_at < _aware_clock(revision):
                        market, reason = None, 'price_predates_revision'
                if market is not None:
                    current = build_handball_publication(league, games=[game], forecasts=data['forecasts'],
                                                        markets={game_id: market}, observed_at=received)
                    reason = _price_reason(key, data['forecasts'], {game_id: market}, current, {})
                    if reason in {'matched', 'below_floor'}:
                        retained = market
                    if reason in {'matched', 'below_floor', 'model_tie'} and market.bookmakers and not row.get('odds'):
                        row.update(odds=market.bookmakers, price_source_at=market.updated_at.isoformat(),
                                   price_observed_at=received.isoformat())
                    if reason == 'matched':
                        data['publication']['rows'][key] = current['rows'][key]
                        summary['published'] += 1
            elif game is not None:
                reason = 'outside_prematch_window'
        except HandballSourceError as exc:
            reason = exc.code
            if reason == 'api_rate_limit_deferred' and not confirmed:
                # The local minute governor rejected the first request before HTTP.
                cases[key] = previous_case
                _write(stored_path, data)
                summary['attempted'] -= 1
                summary['cases'].append({'league': league.code, 'game_id': game_id, 'reason': reason})
                break
        reason = reason or 'provider_omitted_fixture'
        cases[key]['reason'] = reason
        if reason != 'matched':
            data['publication']['rows'].pop(key, None)
        # Only new fixture evidence can retract a model card; no quote status
        # alone qualifies. The already frozen prediction/history stays intact.
        if reason in {'fixture_identity_mismatch', 'fixture_not_scheduled'} and 'model_publication' in data:
            data['model_publication']['rows'].pop(key, None)
        _write(stored_path, data)
        if retained is not None:
            _retain_chain_prices(stored_path, league, data, {game_id: retained}, received)
        summary['cases'].append({'league': league.code, 'game_id': game_id, 'reason': reason})
        if reason in _PROVIDER_STOP:
            break
    summary['deferred'] = len(due) - summary['attempted']
    summary['diagnostics'] = dict(Counter(case['reason'] for case in summary['cases'] if case['reason'] != 'matched'))
    if summary['diagnostics']:
        summary['status'] = 'partial'
    return summary


def scheduled_handball_price_refresh():
    if os.getenv('BETBOY_HANDBALL_PILOT') != '1':
        return {'status': 'disabled'}
    if not load_handball_api_key():
        return {'status': 'missing_api_key'}
    try:
        worker = subprocess.run([sys.executable, '-m', 'handball_pilot', '--refresh-prices'], cwd=PROJECT_ROOT,
                                timeout=55, check=True, capture_output=True)
        return json.loads(worker.stdout)
    except subprocess.TimeoutExpired:
        return {'status': 'timed_out'}


def scheduled_handball_pilot(*, canonical, forced):
    if not canonical or forced or os.getenv('BETBOY_HANDBALL_PILOT') != '1':
        return None
    if not load_handball_api_key():
        return {'status': 'missing_api_key'}
    try:
        worker = subprocess.run([sys.executable, '-m', 'handball_pilot', '--scheduled'], cwd=PROJECT_ROOT,
                                timeout=75, check=True, capture_output=True)
        return json.loads(worker.stdout)
    except subprocess.TimeoutExpired:
        return {'status': 'timed_out'}


def _scheduled_worker(*, refresh=False):
    if os.getenv('BETBOY_HANDBALL_PILOT') != '1':
        return {'status': 'disabled'}
    key = load_handball_api_key()
    if not key:
        return {'status': 'missing_api_key'}
    # Independent ownership: the core publication lock is already released.
    from wettfinder_automation import _quote_publication_lock

    now = _utcnow()
    path = prepare_trusted_runtime_database_path(_path(now))
    with _quote_publication_lock(path):
        client = APIHandballClient(key, clock=_utcnow)
        report = refresh_europe_prices(client) if refresh else run_europe(client, started=now)
        if os.getenv('INVOCATION_ID'):
            from handball_display_history import record_handball_offers
            from handball_publication import read_handball_model_selections
            try:
                observed = _utcnow()
                report['model_offers'] = record_handball_offers(
                    read_handball_model_selections(now=observed), as_of=observed)
            except (OSError, ValueError, TypeError, KeyError, OverflowError):
                report['model_offers'] = {'status': 'unavailable'}
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--scheduled', action='store_true', help=argparse.SUPPRESS)
    mode.add_argument('--refresh-prices', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    print(json.dumps(_scheduled_worker(refresh=args.refresh_prices) if args.scheduled or args.refresh_prices
                     else read_europe_report(), ensure_ascii=True))
