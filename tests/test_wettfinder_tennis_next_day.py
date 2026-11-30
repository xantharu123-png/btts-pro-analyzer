"""Tennis tomorrow uses existing model receipts, never the recommendation pool."""
from datetime import timedelta
import json

import pytest

import ev_signal_sources as signals
import wettfinder_automation as worker
from config_loader import AppConfig
from tests.test_wettfinder_next_day import NOW, TODAY, TOMORROW, _today_snapshot


def _saved_prediction(pid, *, day=TOMORROW, probability=.79, failed=(), provider_event_id=None):
    return {
        'id': pid, 'match_date': day.isoformat(), 'tour': 'WTA' if failed else 'ATP',
        'tournament': 'Example Open', 'player_a': f'Player A{pid}', 'player_b': f'Player B{pid}',
        'scheduled_start_utc': f'{day.isoformat()}T16:00:00+00:00',
        'fixture_source': 'ESPN', 'provider_event_id': str(provider_event_id or pid),
        'p_cal': probability, 'created_utc': (NOW-timedelta(hours=1)).timestamp(),
        'gates_json': json.dumps({name: {'passed': passed} for name, passed in (
            ('Erfahrung', 'Erfahrung' not in failed), ('Belag', True),
            ('WTA-Freigabe', 'WTA-Freigabe' not in failed), ('Quote/Risiko-EV', False))}),
    }


def _run(tmp_path, monkeypatch, tennis_rows):
    dispatch = []
    quoted = []
    recorded = []

    def load(_db, day, _now):
        dispatch.append(day)
        return [row for row in tennis_rows if row['match_date'] == day]

    def quote(rows):
        quoted.extend(row['key'] for row in rows)
        return {}, []

    def record(document, *args, **kwargs):
        recorded.extend(row['key'] for row in document['model_candidates'])
        return {'run_id': 'today-only', 'recorded': len(recorded), 'rejected': [], 'quotes_rejected': []}

    monkeypatch.setattr(signals, '_latest_tennis_rows', load)
    monkeypatch.setattr(worker, '_record_wettfinder_evidence', record)
    path = tmp_path / 'wettfinder.json'
    document = worker.run_wettfinder(
        now=NOW, state_path=path, config=AppConfig(api_football_key='test'),
        football_scanner=lambda day: _today_snapshot(), football_next_day=False,
        football_quote_loader=lambda rows: ({}, []), tennis_quote_loader=quote,
        esports_loader=lambda **kwargs: [], riskobet_enabled=False, team_esports_next_day=True,
        evidence_db_path=tmp_path / 'events.db',
    )
    return path, document, dispatch, quoted, recorded


def test_worker_serves_tomorrow_atp_from_saves_without_quote_or_evidence(tmp_path, monkeypatch):
    path, document, dispatch, quoted, recorded = _run(tmp_path, monkeypatch, [
        _saved_prediction(1, day=TODAY, probability=.61),
        _saved_prediction(2),
        _saved_prediction(3, probability=.90, failed=('WTA-Freigabe', 'Erfahrung')),
        _saved_prediction(4, probability=.57),
    ])
    assert dispatch == [TODAY.isoformat(), TOMORROW.isoformat()]
    assert document['next_day_search_date'] == TOMORROW.isoformat()
    assert document['sources']['tennis']['next_day']['status'] == 'listed'
    assert document['sources']['tennis']['next_day']['candidate_count'] == 1
    assert document['sources']['tennis']['next_day']['blocked_model_checks'] == 1
    assert document['sources']['tennis']['next_day']['below_minimum_probability'] == 1
    key = 'tennis-model-2-A'
    assert all(key not in {row['key'] for row in document[k]} for k in (
        'model_candidates', 'candidates', 'challenge_release_candidates'))
    assert 'tennis-model-1-A' in quoted and key not in quoted and key not in recorded
    snapshot = signals.automated_wettfinder_snapshot(path, now=NOW)
    assert snapshot.status is not None and all(s.key != key for s in (*snapshot.forecasts, *snapshot.signals))
    preview, = snapshot.tennis_previews
    assert signals.tennis_next_day_preview(preview, now=NOW)
    assert preview.key == key and preview.probability == .79 and preview.reference_quote is None
    assert preview.price_checked_at is None


def test_stored_but_model_blocked_tennis_tomorrow_is_reported_not_published(tmp_path, monkeypatch):
    path, document, *_ = _run(tmp_path, monkeypatch, [
        _saved_prediction(6, probability=.91, failed=('WTA-Freigabe', 'Erfahrung')),
    ])
    summary = document['sources']['tennis']['next_day']
    assert summary['status'] == 'no_eligible_model' and summary['saved_model_rows'] == 1
    assert summary['failed_model_checks'] == {'Erfahrung': 1, 'WTA-Freigabe': 1}
    assert signals.automated_wettfinder_snapshot(path, now=NOW).tennis_previews == ()
    assert not any(s.sport == 'Tennis' for s in signals.automated_wettfinder_forecasts(path, now=NOW))


@pytest.mark.parametrize('changes', [
    {'scheduled_start': f'{TODAY.isoformat()}T19:00:00+00:00'},
    {'reference_quote': {'malformed': True}},
    {'provider_event_id': '100'},
    {'selected_competitor': 'Player B2', 'selection_key': 'Player B2', 'selection': 'Sieg Player B2'},
    {'modeled_at': (NOW+timedelta(minutes=1)).isoformat()},
])
def test_corrupt_preview_row_never_hides_todays_other_sports(tmp_path, monkeypatch, changes):
    path, document, *_ = _run(tmp_path, monkeypatch, [_saved_prediction(2), _saved_prediction(7)])
    row = document['tennis_next_day']['candidates'][0]
    row.update(changes)
    path.write_text(json.dumps(document), encoding='utf-8')
    snapshot = signals.automated_wettfinder_snapshot(path, now=NOW)
    assert snapshot.status is not None
    assert any(s.sport == 'Fußball' for s in snapshot.forecasts)
    assert [s.key for s in snapshot.tennis_previews] == ['tennis-model-7-A']


def test_next_day_tennis_never_enters_regular_price_refresh(tmp_path, monkeypatch):
    _path, document, *_ = _run(tmp_path, monkeypatch, [_saved_prediction(2)])
    def unexpected(_rows):
        pytest.fail('A quote lookup was initiated for a preview')

    summary = worker._refresh_price_document(document, quote_sport='tennis',
        config=AppConfig(), now=NOW+timedelta(minutes=5), quote_loader=unexpected, scheduled=True)
    assert summary['checked'] == 0
    assert [row['key'] for row in document['tennis_next_day']['candidates']] == ['tennis-model-2-A']
