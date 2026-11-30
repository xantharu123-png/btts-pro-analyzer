from datetime import datetime, timezone
from types import SimpleNamespace

from esports_shadow import run_shadow_scan
from scanners.esports_scanner import EsportsScanner
from test_esports_shadow import _match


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
    matches = [dict(row, status='not_started', number_of_games=3) for row in matches]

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


def test_existing_shadow_worker_consumes_only_wettfinder_upcoming_discovery(tmp_path):
    calls = []

    def get_wettfinder_matches(game='all'):
        calls.append(game)
        return [_match()]

    scanner = SimpleNamespace(api_key='offline-fixture', errors={}, get_wettfinder_matches=get_wettfinder_matches)
    summary = run_shadow_scan(tmp_path / 'esports.db', scanner=scanner, max_settle_calls=0)

    assert calls == ['all']
    assert summary['scanned_matches'] == summary['logged_new'] == 1
