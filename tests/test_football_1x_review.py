from types import SimpleNamespace
import json
import sqlite3
from contextlib import closing

from tests.test_football_1x_receipts import freeze, NOW, START, VERSION


def test_explains_conflict_without_rewriting_either_market(tmp_path, monkeypatch):
    from football_1x_review import Trace
    _, dc = freeze(tmp_path, monkeypatch)
    away = dict(dc, market_key="RESULT_AWAY", selection="2", probability=.30)
    pair = dict(fixture_id=101, home_id=10, away_id=20, kickoff=START.isoformat(),
                model_version=VERSION, model_scope="same_competition",
                with_form=(.45, .25, .30), without_form=(.50, .30, .20))
    trace = Trace()
    seed = dict(dc)
    trace.publish(tmp_path, NOW, [pair], [dc], [away], {"model_candidates": [away]})
    def status():
        return json.loads((tmp_path / 'football_1x_review_latest.json').read_text())["diagnostics"]
    assert status() == {"101": "catalogue_conflict_away"}
    trace.publish(tmp_path, NOW, [pair], [dc], [dc], {"model_candidates": [dc]})
    assert status() == {"101": "archive_unverified"}
    with closing(sqlite3.connect(tmp_path / "forecast_evidence.db")) as db:
        run_id, = db.execute("SELECT run_id FROM forecast_runs").fetchone()
    receipt = {"model_candidates": [dc], "forecast_evidence": {"run_id": run_id}}
    trace.publish(tmp_path, NOW, [pair], [dc], [dc], receipt)
    assert status() == {"101": "archived"}
    trace.publish(tmp_path, NOW, [pair], [dc], [dict(away, away_id=99)], receipt)
    assert status() == {"101": "catalogue_missing"}
    trace.publish(tmp_path, NOW, [pair], [dc], [dc], {"model_candidates": []})
    assert status() == {"101": "ledger_missing"}
    assert dc == seed


def test_trace_safely_distinguishes_failed_gates_from_accepted_or_unknown():
    from football_1x_review import Trace
    def candidate(i, reasons=(), **context):
        return SimpleNamespace(fixture_id=i, market_key="DC_1X", blocked_reasons=list(reasons), context=context)
    ok = candidate(4)
    trace = Trace()
    trace.capture([candidate(1, ["Saison- und Formmodell widersprechen sich", "Evidenzscore unter 72"]),
                   candidate(2, h2h={"status":"blocked"}), candidate(3, ["private reason"]), ok], [ok])
    assert trace.gates == {1:"spread+evidence", 2:"context_h2h", 3:"other_model_gate", 4:"accepted"}
