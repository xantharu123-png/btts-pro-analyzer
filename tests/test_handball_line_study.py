from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
from zoneinfo import ZoneInfo

import pytest

from handball_line_study import evaluate_line_study, main, regulation_line_events


ZONE = ZoneInfo('Europe/Zurich')
NOW = datetime(2026, 11, 3, 12, tzinfo=timezone.utc)


def _row(idx, day, home, away, home_goals, away_goals, *, hour=15):
    start = datetime(day.year, day.month, day.day, hour, tzinfo=ZONE)
    return [idx, start.astimezone(timezone.utc).isoformat(), home, away, home_goals, away_goals]


def _training():
    start = date(2026, 10, 1)
    return [_row(i + 1, start + timedelta(days=i // 2), *((1, 2, 36, 24) if i < 10 else (3, 4, 24, 28)))
            for i in range(40)]


def _evaluate(games, *, observed=NOW):
    return evaluate_line_study({'version': 1, 'observed_at': observed.isoformat(), 'games': games},
                               as_of=NOW, season=2026, league_clock=ZONE)


def test_half_lines_use_total_or_signed_home_margin():
    assert regulation_line_events(31, 29) == {
        'over_56.5': True, 'over_60.5': False, 'over_64.5': False,
        'home_+5.5': True, 'home_+2.5': True, 'home_-2.5': False, 'home_-5.5': False,
    }
    assert regulation_line_events(28, 31)['home_+2.5'] is False
    assert regulation_line_events(28, 31)['home_+5.5'] is True
    assert regulation_line_events(29, 28)['over_56.5'] is True


def test_frozen_same_day_predictions_and_paired_baseline_scores():
    day = date(2026, 11, 1)
    report = _evaluate(_training() + [_row(41, day, 1, 2, 35, 27, hour=12),
                                     _row(42, day, 1, 2, 20, 20, hour=21)])
    assert report['test'] == {'fixtures': 2, 'eligible': 2, 'weeks': 1}
    line = report['lines']['over_56.5']
    baseline = 11 / 42
    model = (10 + 8 * baseline) / 18
    assert line['observed_rate'] == .5
    assert line['league_mean_probability'] == pytest.approx(baseline)
    assert line['model_mean_probability'] == pytest.approx(model)
    assert line['model_brier'] == pytest.approx(((model - 1) ** 2 + model ** 2) / 2)
    assert line['model_brier'] < line['league_brier']
    assert line['brier_improvement_interval_95'] is None
    assert report['status'] == 'collecting'
    assert report['quoted_market_pairs'] == 0


def test_team_lines_are_directional_and_pushless_including_away_under():
    day = date(2026, 11, 1)
    report = _evaluate(_training() + [_row(41, day, 1, 2, 31, 28), _row(42, day, 1, 2, 30, 29)])
    lines = report['lines']
    assert lines['home_over_30.5']['observed_rate'] == .5
    assert lines['away_over_28.5']['observed_rate'] == .5
    assert lines['away_over_28.5']['directional'] == dict(decided=2, wins=1)
    assert lines['home_-2.5']['directional'] == dict(decided=2, wins=1)
    assert lines['away_over_32.5']['directional'] == dict(decided=2, wins=2)


def test_no_leakage_from_future_same_day_or_unseen_team():
    games = _training() + [_row(41, date(2026, 11, 1), 9, 2, 30, 25),
                           _row(42, date(2026, 11, 2), 1, 2, 31, 31),
                           _row(43, date(2026, 11, 3), 1, 2, 31, 31, hour=8)]
    report = _evaluate(games)
    assert report['test'] == {'fixtures': 2, 'eligible': 1, 'weeks': 1}
    assert report['lines']['over_60.5']['observed_rate'] == 1.
    assert report['lines']['over_60.5']['league_mean_probability'] == pytest.approx(1 / 43)
    assert _evaluate(games + [games[-1]])['status'] == 'unavailable'
    assert _evaluate(games, observed=NOW + timedelta(minutes=1))['status'] == 'unavailable'


def test_cli_absent_store_is_read_only_and_never_promotes(tmp_path, monkeypatch):
    stream = StringIO()
    monkeypatch.setattr('sys.stdout', stream)
    main(['--directory', str(tmp_path), '--as-of', NOW.isoformat()])
    report = json.loads(stream.getvalue())
    assert report['status'] == 'unavailable'
    assert set(report['leagues']) == {'ES', 'DE', 'DK', 'FR', 'HU'}
    assert report['scope'] == 'descriptive_regulation_half_lines_only'
    assert list(tmp_path.iterdir()) == []


def test_weekly_interval_is_descriptive_and_requires_enough_test_weeks():
    observed = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)
    first = date(2026, 11, 1)
    games = _training() + [_row(41 + i, first + timedelta(weeks=i // 9), 1, 2, 35, 27) for i in range(63)]

    def replay(rows):
        return evaluate_line_study({'version': 1, 'observed_at': observed.isoformat(), 'games': rows},
                                   as_of=observed, season=2026, league_clock=ZONE)

    report = replay(games)
    line = report['lines']['over_56.5']
    low, high = line['brier_improvement_interval_95']
    assert 0 < low <= line['brier_improvement'] <= high < 1
    assert line['brier_improvement_interval_95'] == replay(games)['lines']['over_56.5']['brier_improvement_interval_95']
    assert report['status'] == 'descriptive'
    assert report['quoted_market_pairs'] == 0
