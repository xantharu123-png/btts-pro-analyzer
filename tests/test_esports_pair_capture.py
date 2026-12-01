from contextlib import closing
import sqlite3

from esports_recency import RECENCY_VERSION
from esports_shadow import EsportsShadowLog
from test_esports_shadow import _match


def test_new_shadow_row_keeps_one_research_pair_from_the_same_model_call(tmp_path):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)

    assert log.log_predictions([_match()]) == 1
    with closing(sqlite3.connect(db)) as conn:
        first = conn.execute('''SELECT p.logged_at, p.source_input_hash, p.variant, p.probability,
                                      s.logged_at, f.source_input_hash, s.model_probability
                               FROM esports_shadow_pairs p JOIN esports_shadow_predictions s USING (match_id)
                               JOIN esports_shadow_form f USING (match_id)''').fetchone()
    assert first[:3] == (first[4], first[5], RECENCY_VERSION)
    assert 0 <= first[3] <= 1 and first[3] != first[6] / 100

    assert log.log_predictions([_match(team1_wins=6, team2_wins=14)]) == 0
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute('SELECT variant, probability FROM esports_shadow_pairs').fetchall() == [(first[2], first[3])]


def test_research_calculation_failure_cannot_suppress_original_forecast(tmp_path, monkeypatch):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)

    def invalid(_):
        raise ValueError('synthetic invalid research history')

    monkeypatch.setattr('esports_recency.recency_probability', invalid)
    assert log.log_predictions([_match()]) == 1
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM esports_shadow_pairs').fetchone() == (0,)
        assert conn.execute('SELECT COUNT(*) FROM esports_shadow_predictions').fetchone() == (1,)
