from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import ev_signal_sources as sources


NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


@pytest.mark.parametrize('bad_context', ['{"context_model":{}}', '{invalid-json', '[]'])
@pytest.mark.parametrize('day_offset', [0, 1])
def test_broken_context_removes_only_its_own_forecast(monkeypatch, bad_context, day_offset):
    day = NOW + timedelta(days=day_offset)
    valid = dict(id=1, scheduled_start_utc=(day + timedelta(hours=1)).isoformat(), p_cal=.71,
                 gates_json='{"Belag":{"passed":true}}', context_json='{}', tour='ATP',
                 fixture_source='ESPN', provider_event_id='42', player_a='Test Alpha', player_b='Test Beta',
                 verdict='WETTE', recommended_side='A', tournament='Fixture', match_date=day.date().isoformat())
    invalid = valid | {'id': 2, 'provider_event_id': '43', 'player_a': 'Invalid Context', 'context_json': bad_context}
    monkeypatch.setattr(sources, '_latest_tennis_rows', lambda *_: [invalid, valid])
    diagnostics = {}

    signals = sources.tennis_model_signals(now=NOW, today=valid['match_date'], diagnostics=diagnostics)

    assert [signal.selection for signal in signals] == ['Sieg Test Alpha']
    assert diagnostics['saved_model_rows'] == 2
    assert diagnostics['invalid_model_rows'] == diagnostics['invalid_context_rows'] == 1
    assert [signal.selection for signal in sources.tennis_signals(now=NOW, today=valid['match_date'])] == ['Sieg Test Alpha']


def test_riskobet_keeps_independent_match_when_tennis_context_is_invalid(monkeypatch, caplog):
    from riskobet_candidates import adapt_tennis_shadow
    from tennis import fixture_availability, shadow

    valid = dict(id=1, scheduled_start_utc=(NOW+timedelta(hours=1)).isoformat(), created_utc=NOW.timestamp(),
                 p_cal=.71, context_json='{}', tour='ATP', markets_json='{}', fixture_source='ESPN',
                 provider_event_id='42', player_a='Test Alpha', player_b='Test Beta', tournament='Fixture')
    invalid = valid | {'id': 2, 'provider_event_id': '43', 'player_a': 'Invalid Context', 'context_json': '{"context_model":{}}'}
    monkeypatch.setattr(shadow, 'latest_predictions', lambda *_args, **_kwargs: [invalid, valid])
    monkeypatch.setattr(fixture_availability, 'current_native_forecasts', lambda rows, **_kwargs: rows)

    projections = adapt_tennis_shadow(Path(__file__), as_of=NOW)

    assert [entry.snapshot.event_label for entry in projections] == ['Test Alpha vs Test Beta']
    assert 'Tennis shadow row 2 context rejected' in caplog.text
