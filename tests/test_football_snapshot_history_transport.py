"""Consumer explanations may reuse only this saved fixture's bounded history."""
from datetime import datetime, timedelta
import json

import pytest

from ev_signal_sources import _minimum_odds, automated_wettfinder_snapshot
from forecast_analysis import project_football_analysis
from test_ev_signal_sources import _automatic_document, _automatic_model_row
from test_football_recent_results import builder, game
from test_forecast_analysis import NOW, _basis, _row


@pytest.mark.parametrize('change', ['none', 'fixture', 'team', 'start', 'scope',
                                   'after_cutoff', 'bad_card_identity', 'own_evidence'])
def test_use_exact_recent_results_from_same_saved_document(tmp_path, monkeypatch, change):
    row = {**_automatic_model_row(81), **_row('AWAY_UNDER_2_5', probability=.673364),
           'model_scope': 'same_competition', 'probability_haircut': .08}
    row['minimum_odds'] = _minimum_odds(row['probability'], row['probability_haircut'])
    history = builder([game(20), game(21, home=40, away=12, score=(1, 4))], row)
    basis = _basis(row)
    own = builder([game(22)], row) if change == 'own_evidence' else None
    if own is not None:
        basis['customer_recent_results'] = own
    row['analysis_evidence'] = project_football_analysis(row, model_basis=basis)
    if change == 'fixture':
        history['fixture_id'] += 1
    elif change == 'team':
        history['away_id'] += 1
    elif change == 'start':
        history['scheduled_start'] = (datetime.fromisoformat(row['scheduled_start']) + timedelta(hours=1)).isoformat()
    elif change == 'scope':
        history['model_scope'] = 'senior_national_pooled'
    elif change == 'after_cutoff':
        history['as_of'] = row['modeled_at']
    elif change == 'bad_card_identity':
        row['analysis_evidence']['identity']['fixture_id'] += 1
    document = _automatic_document([row])
    document['football']['football_recent_results'] = {'81': history}
    path = tmp_path / 'wettfinder_latest.json'
    path.write_text(json.dumps(document), encoding='utf-8')
    original = path.read_bytes()

    def forbidden(*_args, **_kwargs):
        raise AssertionError('Presentation may not contact a provider')

    monkeypatch.setattr('requests.sessions.Session.request', forbidden)
    signal, = automated_wettfinder_snapshot(path, now=NOW).forecasts
    assert signal.probability == row['probability']
    assert signal.evidence_stage == row['evidence_stage']
    assert path.read_bytes() == original
    actual = (signal.analysis_evidence or {}).get('basis', {}).get('customer_recent_results')
    assert actual == (history if change == 'none' else own)
