from datetime import datetime, timezone

from ev_signal_sources import automated_wettfinder_status


def test_team_source_partial_status_is_separate_from_successful_core_run():
    now = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    document = {
        'bookmaker_data_used': False,
        'operational_error_count': 0,
        'sources': {
            'basketball': {'operational_error_count': 1, 'next_day': {'partial_errors': 2}},
            'ice_hockey': {'operational_error_count': 0, 'next_day': {'partial_errors': 1}},
            'cricket': {'operational_error_count': 1},
        },
    }

    status = automated_wettfinder_status(_loaded=(document, now, []))

    assert status.operational_error_count == 0
    assert dict(status.partial_team_sport_days) == {'Basketball': 'Tageslauf und Vorschau', 'Eishockey': 'Vorschau'}


def test_empty_team_schedule_is_not_reported_as_a_partial_error():
    now = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    document = {'bookmaker_data_used': False, 'sources': {
        'basketball': {'status': 'research_coverage_missing', 'operational_error_count': 0},
        'ice_hockey': {'next_day': {'status': 'empty', 'partial_errors': 0}},
    }}

    status = automated_wettfinder_status(_loaded=(document, now, []))

    assert status.partial_team_sport_days == ()
