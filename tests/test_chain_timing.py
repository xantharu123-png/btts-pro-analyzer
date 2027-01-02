"""A scheduled chain observes the side sports once, after their own publication."""
from datetime import datetime, timedelta
import json
import sys
from types import SimpleNamespace

import pytest

import tip_publication as publication
import wettfinder_automation as worker
from test_daily_accumulators import NOW, model


@pytest.fixture
def scheduled(tmp_path, monkeypatch):
    path = tmp_path / "runtime_state" / "wettfinder_latest.json"
    path.parent.mkdir()
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(worker, "ROOT", tmp_path)
    monkeypatch.setattr(worker, "STATE_PATH", path)
    monkeypatch.setattr(worker, "_scheduled_nhl_reports", lambda *a: None)
    monkeypatch.setattr(worker, "_require_price_worker_idle", lambda: None)
    monkeypatch.setattr(worker, "_refresh_scheduled_prices", lambda *a, **k: {"errors": 0})
    monkeypatch.setattr("forecast_evidence.record_current_closing_quotes", lambda *a, **k: {})
    monkeypatch.setattr("football_compound_publication.load_football_compounds", lambda *a, **k: {})
    monkeypatch.setattr("daily_accumulator_publication.record_worker_combos", lambda *a, **k: None)
    monkeypatch.setattr("daily3_selection.daily3_choices", lambda *a, **k: [])
    monkeypatch.setattr("scripts.market_lab.daily.scheduled", lambda *a: {})
    monkeypatch.setenv("BETBOY_HANDBALL_PILOT", "1")
    monkeypatch.setenv("INVOCATION_ID", "1" * 32)
    monkeypatch.setattr(sys, "argv", ["wettfinder_automation.py"])
    state = SimpleNamespace(events=[], trials=[], clock=NOW, path=path, incomplete=False, replace=False,
                            overnight=False, fail=False, change_day=False)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.fromtimestamp(state.clock.timestamp(), tz)

    monkeypatch.setattr(publication, "datetime", Clock)
    monkeypatch.setattr(worker, "datetime", Clock)
    monkeypatch.setattr(publication, "DEFAULT_HISTORY_DB", path.with_name("history.db"))
    monkeypatch.setattr(publication, "DEFAULT_FORECAST_DB", path.with_name("evidence.db"))
    monkeypatch.setattr(publication, "_regular_prices", lambda *a: {"stored": 2})

    def snapshot(*a, **kw):
        state.events.append("leads")
        return SimpleNamespace(status=None if state.overnight else SimpleNamespace(generated_at=NOW),
                               overnight=state.overnight, forecasts=[model(state.events.count("leads"))])

    def store(*a, **kw):
        partial = state.incomplete and state.events.count("leads") == 2
        return {"status": "recorded", "skipped_tips": int(partial)}

    def publish(**kwargs):
        publication.record_automatic_publication(path)
        worker._record_visible_default_leads(path)
        return dict(generated_at=NOW.isoformat(), candidates=[], model_candidates=[], run_status="completed",
                    sources={"football": dict(status="ok", due_reason="scheduled", context_status="ok",
                                              discovery_scope="all")}, bookmaker_data_used=False)

    def settle(*a, **kw):
        state.events.append("settle")
        return {"status": "completed"}

    def handball(**kw):
        with worker._quote_publication_lock(path):
            state.events.append("handball")
            if state.replace:
                path.write_text('{"changed":true}', encoding="utf-8")
            state.clock += timedelta(days=1) if state.change_day else timedelta(minutes=1)
        return {"status": "completed"}

    def volleyball():
        with worker._quote_publication_lock(path):
            state.events.append("volleyball")
            state.clock += timedelta(minutes=2)
        return {"status": "completed"}

    def trial(signals, **kw):
        state.events.append("chain")
        state.trials.append(([s.fixture_id for s in signals], kw["as_of"], kw["overnight"]))
        if state.fail:
            raise ValueError("private message")
        return {"status": "waiting", "candidates": {"eligible": 1}}

    monkeypatch.setattr("ev_signal_sources.automated_wettfinder_snapshot", snapshot)
    monkeypatch.setattr(publication, "record_signal_catalog", store)
    monkeypatch.setattr(worker, "run_wettfinder", publish)
    monkeypatch.setattr(worker, "_quotes_run_settlement", settle)
    monkeypatch.setattr("handball_pilot.scheduled_handball_pilot", handball)
    monkeypatch.setattr("handball_pilot.scheduled_handball_price_refresh", handball)
    monkeypatch.setattr("volleyball_daily.scheduled_volleyball", volleyball)
    monkeypatch.setattr("chain_trial.record_trial", trial)
    return state


def test_daily_follows_both_jobs_once_using_the_final_leads(scheduled, capsys):
    assert worker.main() == 0
    assert scheduled.events == ["leads", "leads", "handball", "volleyball", "chain"]
    assert scheduled.trials == [([2], NOW + timedelta(minutes=3), False)]
    summary = json.loads(capsys.readouterr().out)
    assert summary["lead_receipt"]["chain_trial"]["candidates"]["eligible"] == 1


def test_incomplete_final_receipt_never_reuses_the_first(scheduled, capsys):
    scheduled.incomplete = True
    assert worker.main() == 0
    assert scheduled.trials == []
    assert json.loads(capsys.readouterr().out)["lead_receipt"]["chain_trial"]["status"] == "incomplete_leads"


@pytest.mark.parametrize("overnight", [True, False])
def test_prices_keep_early_receipts_but_capture_after_handball(scheduled, overnight):
    scheduled.overnight = overnight
    result = worker.refresh_prices_only(state_path=scheduled.path, quote_sport="all")
    assert scheduled.events == ["leads", "settle", "handball", "chain"]
    assert scheduled.trials == [([1], NOW + timedelta(minutes=1), overnight)]
    assert result["lead_receipt"]["price_followup"] == {"stored": 2}
    assert result["lead_receipt"]["chain_trial"]["status"] == "waiting"


@pytest.mark.parametrize("problem", ["replace", "change_day", "fail"])
def test_never_capture_a_superseded_snapshot_or_suppress_core_result(scheduled, problem):
    setattr(scheduled, problem, True)
    result = worker.refresh_prices_only(state_path=scheduled.path, quote_sport="all")
    assert result["errors"] == 0
    assert result["lead_receipt"]["chain_trial"]["status"] == "unavailable"
    assert "private message" not in str(result)
    assert len(scheduled.trials) == int(problem == "fail")
