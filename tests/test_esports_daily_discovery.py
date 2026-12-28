from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from esports_shadow import run_shadow_scan
from scanners.esports_scanner import EsportsScanner
from test_esports_shadow import _match


def _opponents(*ids):
    return [{'opponent': {'id': team, 'name': f'Team {team}'}} for team in ids]


def test_wettfinder_day_and_tomorrow_share_one_bounded_upcoming_page(monkeypatch):
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.api_key = 'offline-fixture'
    scanner.pandascore_base = 'https://api.pandascore.co'
    scanner.headers = {}
    calls = []
    processed = []
    matches = [
        {'id': 99, 'begin_at': '2026-11-30T02:10:00Z'},
        {'id': 98, 'begin_at': '2026-11-30T08:00:00'},
        *[{'id': i, 'begin_at': f'2026-11-30T{8+i:02d}:00:00Z'} for i in range(1, 9)],
        {'id': 20, 'begin_at': '2026-11-30T23:00:00Z'},
        *[{'id': i, 'begin_at': f'2026-12-01T{i-12:02d}:00:00Z'} for i in range(21, 28)],
        *[{'id': i, 'begin_at': '2026-12-01T22:00:00Z'} for i in range(100, 200)],
    ]
    matches = [dict(row, status='not_started', number_of_games=3,
                    opponents=_opponents(row['id'], 1000 + row['id'])) for row in matches]

    def get(url, *, headers, params, timeout):
        calls.append((url, params))
        return SimpleNamespace(status_code=200, json=lambda: matches[:params['per_page']])

    def format_match(match, label, *, status, enrich_history=True):
        processed.append((match['id'], label, status, enrich_history))
        return dict(match, model_context_loaded=enrich_history)

    monkeypatch.setattr('scanners.esports_scanner.requests.get', get)
    monkeypatch.setattr(scanner, '_format_match', format_match)

    rows = scanner.get_wettfinder_matches('cs2', now=datetime(2026, 11, 30, 2, 10, tzinfo=timezone.utc))

    assert [r['id'] for r in rows] == [1, 2, 3, 4, 5, 6, 20, 21, 22, 23, 24, 25]
    assert len(calls) == 1
    assert calls[0][0].endswith('/csgo/matches/upcoming')
    assert calls[0][1] == {'per_page': 100, 'page': 1, 'sort': 'begin_at'}
    assert processed == [(r['id'], 'CS2', 'upcoming', True) for r in rows]


def test_failed_history_enrichment_still_consumes_a_daily_slot(monkeypatch):
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.api_key = 'offline-fixture'
    scanner.pandascore_base = 'https://api.pandascore.co'
    scanner.headers = {}
    attempts = []

    def match(match_id, *, status='not_started', games=3):
        return {
            'id': match_id, 'begin_at': '2026-12-01T10:00:00Z',
            'status': status, 'number_of_games': games,
            'opponents': [{'opponent': {'id': team, 'name': f'Team {team}'}}
                          for team in (match_id, 100 + match_id)],
        }

    raw = [match(21, status='finished'), match(22, games=2), *[match(i) for i in range(1, 21)]]
    monkeypatch.setattr('scanners.esports_scanner.requests.get', lambda *a, **kw:
                        SimpleNamespace(status_code=200, json=lambda: raw))

    def failed_after_request(team_id, game):
        attempts.append(team_id)
        raise ValueError('malformed response after requesting team history')

    monkeypatch.setattr(scanner, '_get_team_history', failed_after_request)

    assert scanner.get_wettfinder_matches('cs2', now=datetime(2026, 11, 30, 2, 10, tzinfo=timezone.utc)) == []
    assert attempts == [1, 2, 3, 4, 5, 6]


def test_invalid_fixture_identities_do_not_consume_history_slots(monkeypatch):
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.api_key = 'offline-fixture'
    scanner.pandascore_base = 'https://pandascore.test'
    scanner.headers = {}
    scanner._stats_cache = {}
    valid = dict(id=7, begin_at='2026-12-01T10:00:00Z', status='not_started',
                 number_of_games=3, opponents=_opponents(70, 71))
    invalid = [
        dict(valid, id=1, opponents=[]),
        dict(valid, id=2, opponents=_opponents(3, 3)),
        dict(valid, id=3, opponents=_opponents(3, True)),
        dict(valid, id=4, opponents=_opponents(-3, 4)),
        dict(valid, id=5, opponents=[{'opponent': None}, *_opponents(4)]),
        dict(valid, id=False),
        dict(valid, id=6, opponents=[{'opponent': {'id': 6, 'name': ['Not a name']}}, *_opponents(7)]),
    ]
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        rows = [*invalid, valid] if url.endswith('/upcoming') else []
        return SimpleNamespace(status_code=200, json=lambda: rows)

    monkeypatch.setattr('scanners.esports_scanner.requests.get', get)
    rows = scanner.get_wettfinder_matches('cs2', now=datetime(2026, 12, 1, 2, tzinfo=timezone.utc))

    assert [row['id'] for row in rows] == [7]
    assert calls == [f'https://pandascore.test/{path}' for path in
                     ('csgo/matches/upcoming', 'teams/70/matches', 'teams/71/matches')]


@pytest.mark.parametrize('malformed', [
    {'opponents': [{'opponent': {'id': 7}}] * 2},
    {'opponents': [{'opponent': {'id': 7}}, {'opponent': {'id': 0}}]},
    {'opponents': [{'opponent': {'id': 7}}, {'opponent': {'id': 8}}, None]},
    {'opponents': 12},
    {'winner': {'id': True}, 'opponents': _opponents(7, 1)},
    {'forfeit': True},
    {'forfeit': 'false'},
    {'results': [{'team_id': 7, 'score': 0}, {'team_id': 8, 'score': 2}]},
    {'results': [{'team_id': 7, 'score': 3}, {'team_id': 8, 'score': 3}]},
    {'results': [{'team_id': 7, 'score': 2}, {'team_id': 7, 'score': 0}]},
    {'results': [{'team_id': 7, 'score': True}, {'team_id': 8, 'score': 0}]},
    {'results': [{'team_id': 7, 'score': 2}]},
])
def test_bad_historical_result_does_not_enter_elo_or_drop_adjacent_valid_results(monkeypatch, malformed):
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.pandascore_base = 'https://pandascore.test'
    scanner.headers = {}
    scanner.errors = {}
    scanner._stats_cache = {}
    normal = dict(id=100, status='finished', opponents=_opponents(7, 8), winner={'id': 7},
                  number_of_games=3, begin_at='2026-11-28T08:00:00Z', end_at='2026-11-28T10:00:00Z')
    bad = {**normal, **malformed}
    legacy = dict(normal, id=101)
    verified = dict(normal, id=102, forfeit=False,
                    results=[{'team_id': 7, 'score': 2}, {'team_id': 8, 'score': 0}])
    monkeypatch.setattr('scanners.esports_scanner.requests.get', lambda *a, **kw:
                        SimpleNamespace(status_code=200, json=lambda: [bad, legacy, verified]))

    history = scanner._get_team_history(7, 'csgo')

    assert [(row['match_id'], row['opponent_id'], row['won']) for row in history] == [
        (101, 8, True), (102, 8, True),
    ]
    assert scanner._get_team_stats(7, 'csgo')['matches'] == 2


@pytest.mark.parametrize('schedule,expected', [
    ('2026-12-01T12:00:00+01:00', '2026-12-01T11:00:00+00:00'),
    ('2026-12-01T12:00:00', None),
    (None, None),
])
def test_upcoming_and_result_preserve_only_explicit_provider_schedule(monkeypatch, schedule, expected):
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.api_key = 'offline-fixture'
    scanner.pandascore_base = 'https://pandascore.test'
    scanner.headers = {}
    scanner.errors = {}
    raw = dict(id=7, status='not_started', begin_at='2026-12-01T11:15:00Z',
               number_of_games=3, opponents=_opponents(70, 71))
    if schedule is not None:
        raw['scheduled_at'] = schedule
    formatted = scanner._format_match(raw, 'CS2', status='upcoming', enrich_history=False)
    assert formatted['begin_at'] == '2026-12-01T11:15:00Z'
    assert formatted.get('provider_scheduled_at') == expected
    result = dict(raw, status='finished', forfeit=False, winner={'id': 71},
                  results=[{'team_id': 70, 'score': 0}, {'team_id': 71, 'score': 2}])
    monkeypatch.setattr('scanners.esports_scanner.requests.get', lambda *a, **kw:
                        SimpleNamespace(status_code=200, json=lambda: result))

    settled = scanner.get_match_result(7)

    assert settled.get('scheduled_at') == expected
    assert settled['series_type'] == 3
    assert settled['match_id'] == 7
    assert settled['begin_at'] == '2026-12-01T11:15:00+00:00'
    assert settled['end_at'] is None


def test_verified_finished_forfeit_is_a_void_not_a_played_result(monkeypatch):
    scanner = EsportsScanner.__new__(EsportsScanner)
    scanner.api_key = 'offline-fixture'
    scanner.pandascore_base = 'https://pandascore.test'
    scanner.headers = {}
    scanner.errors = {}
    raw = dict(id=7, status='finished', forfeit=True, opponents=_opponents(70, 71),
               winner={'id': 71}, results=[{'team_id': 70, 'score': 0}, {'team_id': 71, 'score': 2}])
    monkeypatch.setattr('scanners.esports_scanner.requests.get', lambda *a, **kw:
                        SimpleNamespace(status_code=200, json=lambda: raw))

    assert scanner.get_match_result(7) == dict(void=True, status='finished', termination='forfeit',
                                              winner_team_id=71, team1_id=70, team2_id=71)
    assert 'result:7' not in scanner.errors
    for winner in (None, {'id': 72}, {'id': '71'}):
        raw['winner'] = winner
        assert scanner.get_match_result(7) is None
    raw['winner'] = {'id': 71}
    for uncertain in ({}, {'forfeit': 'true'}, {'forfeit': None}):
        raw.pop('forfeit', None)
        raw.update(uncertain)
        assert scanner.get_match_result(7) is None


def test_existing_shadow_worker_consumes_only_wettfinder_upcoming_discovery(tmp_path):
    calls = []

    def get_wettfinder_matches(game='all'):
        calls.append(game)
        return [_match()]

    scanner = SimpleNamespace(api_key='offline-fixture', errors={}, get_wettfinder_matches=get_wettfinder_matches)
    summary = run_shadow_scan(tmp_path / 'esports.db', scanner=scanner, max_settle_calls=0)

    assert calls == ['all']
    assert summary['scanned_matches'] == summary['logged_new'] == 1
