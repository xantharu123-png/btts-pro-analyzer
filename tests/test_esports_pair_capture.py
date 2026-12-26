from contextlib import closing
import sqlite3

from esports_recency import RECENCY_VERSION
from esports_pair_capture import CALIBRATION_VERSION, shrink_probability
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
                               JOIN esports_shadow_form f USING (match_id) WHERE p.variant=?''', (RECENCY_VERSION,)).fetchone()
    assert first[:3] == (first[4], first[5], RECENCY_VERSION)
    assert 0 <= first[3] <= 1 and first[3] != first[6] / 100

    assert log.log_predictions([_match(team1_wins=6, team2_wins=14)]) == 0
    with closing(sqlite3.connect(db)) as conn:
        pairs = conn.execute('SELECT variant, probability FROM esports_shadow_pairs').fetchall()
        assert len(pairs) == 2 and dict(pairs) == {
            first[2]: first[3], CALIBRATION_VERSION: shrink_probability(first[6] / 100)}


def test_research_calculation_failure_cannot_suppress_original_forecast(tmp_path, monkeypatch):
    db = tmp_path / 'esports.db'
    log = EsportsShadowLog(db)

    def invalid(_):
        raise ValueError('synthetic invalid research history')

    monkeypatch.setattr('esports_recency.recency_probability', invalid)
    assert log.log_predictions([_match()]) == 1
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute('SELECT variant FROM esports_shadow_pairs').fetchall() == [(CALIBRATION_VERSION,)]
        assert conn.execute('SELECT COUNT(*) FROM esports_shadow_predictions').fetchone() == (1,)


def test_shared_shrink_does_not_pick_by_position():
    assert shrink_probability(.5) == .5
    assert .5 < shrink_probability(.8) < .8
    assert abs(1 - shrink_probability(.8) - shrink_probability(.2)) < 1e-12
