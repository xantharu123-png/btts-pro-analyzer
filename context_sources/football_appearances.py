"""One bounded detail batch for observed completed games missing player data.

The ordinary league result list has no player minutes. Waiting for unsettled
recommendations to request details misses most of that history. This worker
reuses its secured native result archive to select at most twenty IDs, makes
one BACKGROUND request, and preserves the actual new reception. It neither
backdates training evidence nor estimates or activates a player effect.
"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from context_models.contracts import ContextContractError, ContextIntegrityError, canonical_timestamp, digest, require_digest
from context_models.dataset import _reader
from context_observations import _SELECT, _decode_receipt
from context_sources.football_capture import capture_football_worker
from context_sources.outcomes import validate_football_base_input
from runtime_paths import atomic_write_bytes


MAX_FIXTURES = 20
DETAIL_RECHECK = timedelta(days=1)
ROTATION_SECONDS = 30 * 60


def _identity(detail):
    """Bind an enrichment attempt to the exact native result revision."""
    return (detail['fixture']['id'], canonical_timestamp(detail['fixture']['date']),
        detail['league']['id'], detail['league']['season'],
        detail['teams']['home']['id'], detail['teams']['away']['id'],
        detail['fixture']['status']['short'], detail['goals']['home'], detail['goals']['away'])


def _receipts(path, decision):
    """Freeze the append-only upper bound; release SQLite before each decode."""
    if not os.path.lexists(path):
        return
    with _reader(path) as connection:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('context_observations','context_contents')")}
        if not tables:
            return
        if tables != {'context_observations', 'context_contents'}:
            raise ContextIntegrityError('incomplete context observation tables')
        identity = connection._verified_reader_identity
        end = connection.execute("SELECT MAX(rowid) FROM context_observations").fetchone()[0]
    after = 0
    query = _SELECT.replace("SELECT ", "SELECT r.rowid, ", 1) + """
        WHERE r.rowid > ? AND r.rowid <= ? AND r.observed_at <= ?
        AND r.source='api-football' AND r.kind='base_fixture'
        ORDER BY r.rowid LIMIT 512"""
    while end and after < end:
        with _reader(path) as connection:
            if connection._verified_reader_identity != identity:
                raise ContextIntegrityError('appearance source identity changed between batches')
            batch = connection.execute(query, (after, end, decision)).fetchall()
        if not batch:
            return
        for row in batch:
            yield row[1:]
        after = batch[-1][0]


def _starter_minutes(raw):
    """Recheck priority only. Never fill unknown bench minutes or certify load."""
    reported = {group['team']['id']: {p['player']['id'] for p in group['players']
                if p['statistics'][0]['games'].get('minutes') is not None}
                for group in raw['players']}
    lineups = raw.get('lineups', [])
    return len(lineups) == 2 and all(
        all(p['player']['id'] in reported.get(group['team']['id'], ()) for p in group['startXI'])
        for group in lineups)


def _pending_identities(path: Path, *, now: datetime, on_fixture=None):
    """Validate source identity before scheduling, independently of price or picks."""
    decision = canonical_timestamp(now)
    latest, details = {}, {}
    for stored in _receipts(Path(path), decision):
        row = _decode_receipt(stored)
        if row['observed_at'] > decision:
            continue
        row.update(evidence_class='prospective', effective_at=row['observed_at'], publication_resolution=None)
        try:
            validate_football_base_input(row)
        except ContextContractError as exc:
            raise ContextIntegrityError('invalid native appearance source receipt') from exc
        raw = row['payload']['detail']
        key, clock = row['event_key'], row['observed_at']
        if on_fixture is not None:
            on_fixture(raw, clock)
        identity = _identity(raw)
        previous = latest.get(key)
        if previous is None or clock > previous[0]:
            latest[key] = (clock, {identity})
        elif clock == previous[0]:
            previous[1].add(identity)
        if identity[6] == 'FT' and 'players' in raw:
            stamp, covered = details.get(identity, ('', False))
            if clock >= stamp:
                details[identity] = clock, _starter_minutes(raw) and (clock > stamp or covered)
    cutoff = canonical_timestamp(datetime.fromisoformat(decision) - DETAIL_RECHECK)
    pending, rechecks, upcoming = [], [], []
    zone = ZoneInfo('Europe/Zurich')
    today = now.astimezone(zone).date()
    until = canonical_timestamp(now + timedelta(days=7))
    for clock, identities in latest.values():
        if len(identities) != 1:
            continue  # Unresolved concurrent native identities are not a fetch plan.
        identity = next(iter(identities))
        if (identity[6] == 'NS' and decision < identity[1] <= until
                and datetime.fromisoformat(clock).astimezone(zone).date() == today):
            upcoming.append(identity)
        if identity[6] != 'FT' or identity[1] >= decision:
            continue
        stamp, covered = details.get(identity, ('', False))
        if stamp > cutoff:
            continue  # Empty supplied players are a checked gap, not a healthy squad.
        (rechecks if covered else pending).append(identity)
    for pool in (pending, rechecks, upcoming):
        pool.sort(key=lambda item: (item[1], item[0]))
    return pending, rechecks, upcoming


def _plan(pending, rechecks, upcoming, attempts, *, now, limit):
    """First cover both sides of imminent games, then use the old rotating pool."""
    from collections import defaultdict
    from itertools import zip_longest

    chosen = _choose(pending, attempts, now=now, limit=limit)
    if len(chosen) < limit:
        return chosen + _choose(rechecks, attempts, now=now, limit=limit-len(chosen))
    if not upcoming or len(pending) <= limit:
        return chosen
    # Replace only recent slots. Do not starve the historical rotation.
    recent_since = canonical_timestamp(now - timedelta(days=14))
    selected = {item[0]: item for item in chosen if item[1] < recent_since}
    if len(selected) == limit:
        return chosen
    prior = defaultdict(list)
    earliest = canonical_timestamp(now - timedelta(days=7))
    for item in reversed(pending):
        if item[1] < earliest:
            break
        if not attempts or _attempt_key(item) not in attempts:
            for team in item[4:6]:
                prior[team].append(item)
    for future in upcoming:
        lower = canonical_timestamp(datetime.fromisoformat(future[1]) - timedelta(days=7))
        for pair in zip_longest(prior[future[4]], prior[future[5]]):
            for item in pair:
                if item and item[1] >= lower:
                    selected[item[0]] = item
                    if len(selected) == limit:
                        return list(selected.values())
    selected.update((item[0], item) for item in chosen)
    return list(selected.values())[:limit]


def _attempt_state_path(path):
    return Path(path).with_name(Path(path).name + '.football-appearance-attempts.json')


def _attempt_key(identity):
    return digest(list(identity))


def _recent_attempts(path, *, now):
    """Internal scheduling only: never a source receipt or coverage claim."""
    if not os.path.lexists(path):
        return {}
    from runtime_paths import open_trusted_pickle
    # The existing regular-file/owner/no-symlink reader is format independent;
    # JSON bytes below are never deserialized as executable pickle input.
    with open_trusted_pickle(path) as stream:
        raw = stream.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ContextIntegrityError('appearance attempt state exceeds its bound')
    try:
        state = json.loads(raw)
        if (type(state) is not dict or set(state) != {'schema', 'purpose', 'reservations'}
                or type(state['schema']) is not int or state['schema'] != 1
                or state['purpose'] != 'football-appearance-request-reservations'
                or type(state['reservations']) is not dict):
            raise ValueError('invalid attempt state')
        cutoff = canonical_timestamp(now - DETAIL_RECHECK)
        recent = {}
        for key, clock in state['reservations'].items():
            require_digest(key, 'attempt identity')
            if type(clock) is not str or canonical_timestamp(clock) != clock:
                raise ValueError('invalid attempt clock')
            # A worker with an older entry clock may reach the lock after a
            # newer worker. Its reservation is not expired (nor source data).
            if cutoff < clock:
                recent[key] = clock
        return recent
    except (ValueError, TypeError, OverflowError, KeyError) as exc:
        raise ContextIntegrityError('invalid appearance request reservation state') from exc


def _choose(pending, attempts, *, now, limit):
    if type(limit) is not int or not 1 <= limit <= MAX_FIXTURES:
        raise ValueError('appearance batch limit must be an integer from 1 to 20')
    pending = [item for item in pending if _attempt_key(item) not in attempts]
    lower = canonical_timestamp(now - timedelta(days=14))
    recent = [item for item in pending if item[1] >= lower]
    if recent and len(pending) > limit:
        # Reserve at most half of the SAME detail batch for recent exposure;
        # historical role/reference capture continues in the remaining slots.
        def rotate(items, count):
            if len(items) <= count:
                return items
            offset = (int(now.timestamp()) // ROTATION_SECONDS * count) % len(items)
            return [items[(offset + i) % len(items)] for i in range(count)]
        chosen = rotate(recent, max(1, limit // 2))
        selected = {_attempt_key(item) for item in chosen}
        older = [item for item in pending if item[1] < lower]
        chosen += rotate(older, limit - len(chosen))
        selected.update(_attempt_key(item) for item in chosen)
        if len(chosen) < limit:
            chosen += rotate([item for item in recent if _attempt_key(item) not in selected], limit - len(chosen))
        return chosen
    if len(pending) > limit:
        offset = (int(now.timestamp()) // ROTATION_SECONDS * limit) % len(pending)
        pending = [pending[(offset + index) % len(pending)] for index in range(limit)]
    return pending


def pending_appearance_ids(path: Path, *, now: datetime, limit: int = MAX_FIXTURES) -> tuple[int, ...]:
    _choose([], {}, now=now, limit=limit)
    pending = _pending_identities(path, now=now)
    chosen = _plan(*pending, _recent_attempts(_attempt_state_path(path), now=now), now=now, limit=limit)
    return tuple(sorted(item[0] for item in chosen))


def refresh_football_appearances(provider, *, path: Path | None = None,
                               now: datetime | None = None, limit: int = MAX_FIXTURES,
                               on_fixture=None) -> dict:
    """No fallback fan-out, no extra timer, no database read during the GET."""
    if path is None:
        from runtime_paths import CONTEXT_MODEL_DB_PATH
        path = CONTEXT_MODEL_DB_PATH
    now = now or datetime.now(timezone.utc)
    _choose([], {}, now=now, limit=limit)
    pending = _pending_identities(path, now=now, on_fixture=on_fixture)
    report = {'schema': 1, 'scope': 'observed-football-result-player-details',
              'status': 'no_request_due', 'requested_count': 0, 'capture': None,
              'player_fixture_count': 0, 'player_record_count': 0}
    if not pending[0] and not pending[1]:
        return report
    from context_snapshots import _compute_lock
    # Reserve BEFORE networking, while holding only a short local file lock.
    # A crash, empty reply, malformed body or HTTP error still backs off; no
    # fake provider receipt is appended, and concurrent workers cannot retry.
    with _compute_lock(_attempt_state_path(path)) as (attempt_path, check):
        attempts = _recent_attempts(attempt_path, now=now)
        chosen = _plan(*pending, attempts, now=now, limit=limit)
        if not chosen:
            return report
        for item in chosen:
            attempts[_attempt_key(item)] = canonical_timestamp(now)
        check()
        atomic_write_bytes(attempt_path, json.dumps({'schema': 1,
            'purpose': 'football-appearance-request-reservations',
            'reservations': attempts}, sort_keys=True).encode('utf-8'))
    ids = tuple(sorted(item[0] for item in chosen))
    report['requested_count'] = len(ids)
    with capture_football_worker(provider, path=path) as capture:
        response = provider._background_football_get('fixtures',
            {'ids': '-'.join(str(value) for value in ids)}, 'Kontext Einsatzhistorie')
    report['capture'] = capture.report()
    if response is None and getattr(provider, 'last_request_budget_deferred', False) is True:
        # No HTTP request was sent. Do not suppress these games for another
        # 24 hours after quota resets. Remove only this call's reservations;
        # a later concurrent reservation is never overwritten.
        with _compute_lock(_attempt_state_path(path)) as (attempt_path, check):
            attempts = _recent_attempts(attempt_path, now=now)
            for item in chosen:
                key = _attempt_key(item)
                if attempts.get(key) == canonical_timestamp(now):
                    attempts.pop(key)
            check()
            atomic_write_bytes(attempt_path, json.dumps({'schema': 1,
                'purpose': 'football-appearance-request-reservations',
                'reservations': attempts}, sort_keys=True).encode('utf-8'))
        report['status'] = 'budget_deferred'
        return report
    if report['capture']['receipt_refs']:
        from context_sources.football import _detail_event, normalize_football_context
        with_minutes = set()
        persisted = set(report['capture']['receipt_refs'])
        for receipt in capture.receipts:
            for raw in receipt['rows']:
                try:
                    rows = normalize_football_context(_detail_event(raw), injuries=[], lineups=[],
                        appearances=[raw], observed_at=datetime.fromisoformat(receipt['observed_at']))
                except (ContextContractError, KeyError, TypeError, ValueError, OverflowError):
                    continue  # Capture already reported this rejected fixture.
                players = [row for row in rows if row['kind'] == 'appearance'
                    and row['subject_id'].startswith('api-football:player:')
                    and digest({'content_digest': digest(row), 'observed_at': receipt['observed_at']}) in persisted]
                report['player_record_count'] += len(players)
                if any(row['payload']['minutes'] is not None for row in players):
                    with_minutes.add(raw['fixture']['id'])
        report['player_fixture_count'] = len(with_minutes)
    report['status'] = ('unavailable' if response is None else
        'player_data_captured' if report['player_fixture_count'] == len(ids)
            and report['capture']['status'] == 'captured' else 'partial')
    return report
