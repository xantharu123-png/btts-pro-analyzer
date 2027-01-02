"""Scheduled observations never regenerate or reorder sporting forecasts."""
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import json
from types import SimpleNamespace

import pytest

from config_loader import AppConfig
import wettfinder_automation as automation
from test_shared_quote_observations import _tennis_price_fixture
from test_wettfinder_surface import NOW, _signal, _quote
from wettfinder_surface import wettfinder_quote_binding_candidate


def _state(tmp_path, rows):
    path = tmp_path / "wettfinder.json"
    document = dict(generated_at=(NOW-timedelta(hours=1)).isoformat(),
                    model_candidates=rows, candidates=deepcopy(rows),
                    challenge_release_candidates=deepcopy(rows),
                    football={"last_discovery_at": "unchanged"}, sources={})
    path.write_text(json.dumps(document), encoding="utf-8")
    return path, deepcopy(document)


def _football():
    signal = _signal()
    row = {**automation._signal_record(signal), **wettfinder_quote_binding_candidate(signal),
           "status": "MODEL_SELECTION"}
    return row, _quote(signal)


@pytest.mark.parametrize("change,age,reuse", [
    ({}, 152, True), ({}, 35, False), ({}, 36, True),
    ({"fixture_id": 999}, 152, False), ({"home_team": "Other"}, 152, False),
    ({"scheduled_start": (NOW + timedelta(hours=4)).isoformat()}, 152, False),
])
def test_due_risk_packet_reads_only_matching_old_models_without_moving_their_timer(
        tmp_path, change, age, reuse):
    row, quote = _football()
    _, document = _state(tmp_path, [row])
    previous = (NOW - timedelta(minutes=age)).isoformat()
    document["price_check_attempts"] = {row["key"]: previous}
    risk = {**row, "market_key": "BTTS_YES", "key": "risk-only",
            "candidate_id": "risk-only", "status": "PRICE_REQUIRED", **change}
    seen = []

    def prices(selected):
        seen.append([r["candidate_id"] for r in selected])
        return ({quote.candidate_id: quote} if reuse else {}), []

    result = automation._refresh_price_document(
        document, quote_sport="football", config=None, now=NOW, scheduled=True,
        quote_loader=prices, extra_rows=[risk])
    assert seen == [["risk-only"] + ([quote.candidate_id] if reuse else [])]
    assert result["quotes"] == int(reuse)
    assert document["price_check_attempts"] == {row["key"]: previous, "risk-only": NOW.isoformat()}
    final = document["model_candidates"][0]
    assert bool(final.get("reference_quote")) is reuse
    assert final["probability"] == row["probability"]


@pytest.mark.parametrize("status", ["overnight", "source_unavailable"])
def test_night_receipt_reason_reaches_worker_summary(tmp_path, monkeypatch, status):
    receipt = {"status": status}
    if status == "overnight":
        receipt["price_followup"] = {"status": "no_eligible_offers", "stored": 0}
    monkeypatch.setattr("tip_publication.record_default_lead_publication", lambda *a, **kw: receipt)
    assert automation._record_visible_default_leads(tmp_path/"day.json", now=NOW) == receipt


def test_shared_football_price_uses_only_native_pages_already_due(tmp_path, monkeypatch):
    from tests.test_football_quote_pagination import entry, page, serve
    row, _ = _football()
    row.update(fixture_id=42, market_key="BTTS_YES", selection="Ja")
    _, document = _state(tmp_path, [row])
    document["price_check_attempts"] = {row["key"]: (NOW - timedelta(minutes=152)).isoformat()}
    risk = {**row, "market_key": "TOTAL_RANGE_1_4", "key": "price:risk",
            "candidate_id": "price:risk", "status": "PRICE_REQUIRED",
            "event_identity": "riskobet:alternative-event-label"}
    calls = serve(monkeypatch, {
        1: page(1, 2, entry(start=row["scheduled_start"], updated=NOW)),
        2: page(2, 2, entry(start=row["scheduled_start"], updated=NOW, market="btts")),
    })
    result = automation._refresh_price_document(document, quote_sport="football",
        config=AppConfig(api_football_key="fixture"), now=NOW, scheduled=True, extra_rows=[risk])
    assert calls == [{"fixture": 42}, {"fixture": 42, "page": 2}]
    assert result["fixtures"] == 1
    assert result["shared_markets"] == result["shared_quotes"] == 1
    assert document["model_candidates"][0]["reference_quote"]["market_key"] == "BTTS_YES"


@pytest.mark.parametrize("crashed", [False, True])
def test_canonical_price_write_records_offered_leads_even_without_browser(tmp_path, monkeypatch, crashed):
    from contextlib import nullcontext
    import tip_publication
    row, quote = _football()
    path, original = _state(tmp_path, [row])
    monkeypatch.setattr(automation, 'STATE_PATH', path)
    monkeypatch.setattr(automation, '_quote_publication_lock', lambda path: nullcontext())
    monkeypatch.setattr(automation, '_require_price_worker_idle', lambda: None)
    monkeypatch.setattr('forecast_evidence.record_current_closing_quotes', lambda *a, **k: {'status': 'completed'})
    events = []
    def capture(target, **kwargs):
        disk = json.loads(target.read_text(encoding='utf-8'))
        assert disk['model_candidates'][0]['reference_quote'] is not None
        assert disk['generated_at'] == original['generated_at']
        events.append('lead')
        if crashed:
            raise RuntimeError('never render provider details')
        return {'status': 'unchanged'}
    def settle(*args, **kwargs):
        events.append('settlement')
        return {'status': 'completed'}
    monkeypatch.setattr(tip_publication, 'record_default_lead_publication', capture)
    monkeypatch.setattr(automation, '_quotes_run_settlement', settle)
    summary = automation.refresh_prices_only(state_path=path, now=NOW,
        quote_loader=lambda *args, **kwargs: ({quote.candidate_id: quote}, []))
    assert events == ['lead', 'settlement']
    assert summary['lead_receipt']['status'] == ('unavailable' if crashed else 'unchanged')
    assert 'never render' not in str(summary)


@pytest.mark.parametrize('failed', [False, True])
def test_price_refresh_hands_received_quotes_to_evidence_without_model_run(tmp_path, monkeypatch, failed):
    row, quote = _football()
    path, original = _state(tmp_path, [row])
    seen = []
    def capture(document, *, db_path, model_version):
        seen.append((document['generated_at'], document['model_candidates'][0]['reference_quote'], db_path))
        if failed:
            raise ValueError('not-for-publication')
        return {'status': 'completed', 'recorded': 3, 'rejected': 0}
    monkeypatch.setattr('forecast_evidence.record_current_closing_quotes', capture)
    monkeypatch.setattr(automation, 'run_wettfinder', lambda **kw: pytest.fail('model run'))
    evidence_path = tmp_path/'evidence.db'
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        quote_loader=lambda *args, **kw: ({quote.candidate_id: quote}, []), evidence_db_path=evidence_path)
    assert len(seen) == 1
    assert seen[0][0] == original['generated_at']
    assert seen[0][1] is not None
    assert seen[0][2] == evidence_path
    assert result['closing_evidence']['status'] == ('failed' if failed else 'completed')
    assert int(result.get('operational_errors', 0)) == int(failed)
    assert json.loads(path.read_text())['generated_at'] == original['generated_at']
    assert 'not-for-publication' not in path.read_text()



@pytest.mark.parametrize("outcome", ["completed", "crashed"])
def test_every_quotes_run_also_collects_results(tmp_path, monkeypatch, outcome):
    row, quote = _football()
    path, _original = _state(tmp_path, [row])
    monkeypatch.setattr('forecast_evidence.record_current_closing_quotes',
                        lambda *args, **kwargs: {'status': 'completed', 'recorded': 0, 'rejected': 0})
    calls = []
    def settle(**kwargs):
        calls.append(kwargs)
        if outcome == "crashed":
            raise RuntimeError("database is locked")
        return {"due_forecasts": 5, "checked_events": 2, "terminal_results": 4, "unresolved_forecasts": 1,
                "errors": ["football:event_budget_reached", "football:result_source_failed"],
                "operational_error_count": 1}
    evidence_path = tmp_path/'evidence.db'
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        quote_loader=lambda *args, **kw: ({quote.candidate_id: quote}, []),
        evidence_db_path=evidence_path, evidence_settlement_runner=settle)
    assert len(calls) == 1
    assert calls[0]["db_path"] == evidence_path and calls[0]["football_provider"] is None
    assert calls[0]["now"] == NOW
    if outcome == "completed":
        assert result["evidence_settlement"] == {
            "status": "completed", "due_forecasts": 5, "checked_events": 2, "terminal_results": 4,
            "unresolved_forecasts": 1, "operational_error_count": 1,
            "diagnostics": {"football:event_budget_reached": 1, "football:result_source_failed": 1}}
        # Result gaps are reported; like team prices they never fail the quotes unit.
        assert int(result.get("operational_errors", 0)) == 0
    else:
        assert result["evidence_settlement"] == {"status": "failed", "error_type": "RuntimeError"}
        assert int(result.get("operational_errors", 0)) == 1
    assert "evidence_settlement" not in json.loads(path.read_text())


def test_test_snapshot_without_injected_runner_collects_no_results(tmp_path, monkeypatch):
    row, quote = _football()
    path, _original = _state(tmp_path, [row])
    monkeypatch.setattr('forecast_evidence_settlement.run_forecast_evidence_settlements',
                        lambda **kwargs: pytest.fail('results outside the production snapshot'))
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        quote_loader=lambda *args, **kw: ({quote.candidate_id: quote}, []))
    assert "evidence_settlement" not in result

def _native_loaders(monkeypatch, football, tennis, *, outcome="quotes"):
    calls = []
    def receive(sport, quote, rows, kwargs):
        calls.append((sport, deepcopy(rows)))
        if outcome == "failure":
            raise RuntimeError("credential-not-for-publication")
        if outcome == "empty":
            return {}, []
        for row in rows:
            kwargs["diagnostics"][row["candidate_id"]] = {
                "reason_code": "OBSERVED", "fetched_at": NOW.isoformat()}
        return {quote.candidate_id: quote} if quote else {}, []
    monkeypatch.setattr(automation, "fetch_football_consensus",
        lambda key, rows, **kwargs: receive("football", football, rows, kwargs))
    monkeypatch.setattr(automation, "fetch_tennis_h2h_consensus",
        lambda key, rows, **kwargs: receive("tennis", tennis, rows, kwargs))
    return calls


@pytest.mark.parametrize("outcome", ["quotes", "empty", "failure"])
def test_scheduled_all_refresh_throttles_every_attempt_without_model_changes(tmp_path, monkeypatch, outcome):
    football, fq = _football()
    _, tennis, tq = _tennis_price_fixture()
    start = (NOW+timedelta(hours=8)).isoformat()
    football['scheduled_start'] = tennis['scheduled_start'] = start
    fq, tq = replace(fq, scheduled_start=start), replace(tq, scheduled_start=start)
    path, original = _state(tmp_path, [football, tennis])
    calls = _native_loaders(monkeypatch, fq, tq, outcome=outcome)
    monkeypatch.setattr(automation, "run_wettfinder", lambda **kw: pytest.fail("model run"))
    config = AppConfig(api_football_key="fixture", odds_api_key="fixture")
    first = automation.refresh_prices_only(state_path=path, now=NOW, config=config, quote_sport="all")
    after = json.loads(path.read_text(encoding="utf-8"))
    assert [sport for sport, rows in calls] == ["football", "tennis"]
    assert first["checked"] == 2
    assert first["operational_errors"] == (2 if outcome == "failure" else 0)
    assert after["generated_at"] == original["generated_at"]
    assert after["football"] == original["football"]
    assert [r["key"] for r in after["model_candidates"]] == [football["key"], tennis["key"]]
    for before, row in zip(original["model_candidates"], after["model_candidates"]):
        for field, value in before.items():
            if not field.startswith(("reference_", "quote_")):
                assert row[field] == value
    assert after["candidates"] == after["challenge_release_candidates"] == []
    assert "credential-not-for-publication" not in path.read_text(encoding="utf-8")
    automation.refresh_prices_only(state_path=path, now=NOW+timedelta(minutes=164),
                                   config=config, quote_sport="all")
    assert len(calls) == 2  # Empty/failure is a real attempt too.
    # Owner 25.10.2026: the three-hour timer fires with jitter; due 15 minutes early.
    automation.refresh_prices_only(state_path=path, now=NOW+timedelta(minutes=166),
                                   config=config, quote_sport="all")
    assert len(calls) == 4


def test_scheduled_due_rule_tolerates_the_timer_jitter_for_every_sport(tmp_path, monkeypatch):
    """Gesamtaudit D2: stamps written ~30 s after the timer made every second run find nothing due."""
    from test_team_sport_prices import row as team_row
    from test_esports_prices import row as esports_row
    football, fq = _football()
    _, tennis, tq = _tennis_price_fixture()
    start = (NOW+timedelta(hours=8)).isoformat()
    football['scheduled_start'] = tennis['scheduled_start'] = start
    fq, tq = replace(fq, scheduled_start=start), replace(tq, scheduled_start=start)
    team = team_row(source='team_sport_research', scheduled_start=start)
    esports = esports_row(scheduled_start=start)
    path, _ = _state(tmp_path, [football, tennis, team, esports])
    calls = _native_loaders(monkeypatch, fq, tq, outcome="quotes")
    monkeypatch.setattr('team_sport_prices.refresh_team_sport_prices',
                        lambda rows, **kwargs: calls.append(('team', rows)) or {'status': 'cached', 'checked': 0, 'quotes': 0})
    monkeypatch.setattr('esports_prices.refresh_esports_prices',
                        lambda **kwargs: calls.append(('esports', [])) or {'status': 'cached', 'events': 1})
    monkeypatch.setattr(automation, "run_wettfinder", lambda **kw: pytest.fail("model run"))
    config = AppConfig(api_football_key="fixture", odds_api_key="fixture", oddspapi_key="fixture")
    assert automation.SCHEDULED_PRICE_DUE_GAP == timedelta(hours=2, minutes=45)
    automation.refresh_prices_only(state_path=path, now=NOW, config=config, quote_sport="all")
    assert [sport for sport, _ in calls] == ["football", "tennis", "team", "esports"]
    # The real pattern of 25.10.: the stamp sits 31 s after the timer, the next run comes 3 h after the timer.
    late_stamp = NOW + timedelta(hours=3) - timedelta(seconds=31)
    automation.refresh_prices_only(state_path=path, now=late_stamp, config=config, quote_sport="all")
    assert len(calls) == 8
    automation.refresh_prices_only(state_path=path, now=late_stamp + timedelta(hours=2, minutes=44),
                                   config=config, quote_sport="all")
    assert len(calls) == 8  # inside the tolerated gap nothing is requested again


def test_scheduled_empty_catalog_never_calls_any_provider(tmp_path, monkeypatch):
    path, original = _state(tmp_path, [])
    def forbidden(*args, **kwargs):
        pytest.fail("empty catalog must not request provider")
    monkeypatch.setattr(automation, "fetch_football_consensus", forbidden)
    monkeypatch.setattr(automation, "fetch_tennis_h2h_consensus", forbidden)
    monkeypatch.setattr("team_sport_prices.refresh_team_sport_prices", forbidden)
    monkeypatch.setattr("esports_prices.refresh_esports_prices", forbidden)
    result = automation.refresh_prices_only(state_path=path, now=NOW, config=AppConfig(), quote_sport="all")
    assert result["checked"] == result["errors"] == 0


def test_scheduled_refresh_does_not_overwrite_concurrent_snapshot(tmp_path, monkeypatch):
    row, quote = _football()
    path, _ = _state(tmp_path, [row])
    def changed(*args, **kwargs):
        path.write_text('{"newer":true}', encoding="utf-8")
        return {}, []
    monkeypatch.setattr(automation, "fetch_football_consensus", changed)
    with pytest.raises(RuntimeError, match="snapshot changed"):
        automation.refresh_prices_only(state_path=path, now=NOW,
            config=AppConfig(api_football_key="fixture"), quote_sport="all")
    assert json.loads(path.read_text()) == {"newer": True}


@pytest.mark.parametrize("busy_check", [1, 2])
def test_scheduled_canonical_refresh_checks_daily_worker_before_fetch_and_publish(tmp_path, monkeypatch, busy_check):
    import subprocess
    row, quote = _football()
    path, _ = _state(tmp_path, [row])
    original = path.read_bytes()
    monkeypatch.setattr(automation, "STATE_PATH", path)
    checks, calls = [], []
    def state(*args, **kwargs):
        checks.append(True)
        return SimpleNamespace(stdout="active" if len(checks) == busy_check else "inactive")
    monkeypatch.setattr(subprocess, "run", state)
    monkeypatch.setattr(automation, "fetch_football_consensus", lambda *a, **k: calls.append(True) or ({}, []))
    with pytest.raises(RuntimeError, match="must be idle"):
        automation.refresh_prices_only(state_path=path, now=NOW,
            config=AppConfig(api_football_key="fixture"), quote_sport="all")
    assert path.read_bytes() == original
    assert len(calls) == busy_check-1


def test_scheduled_lock_rejects_competing_publication_before_provider(tmp_path, monkeypatch):
    row, _ = _football()
    path, _ = _state(tmp_path, [row])
    original = path.read_bytes()
    with automation._quote_publication_lock(path):
        with pytest.raises(RuntimeError, match="publication.*locked"):
            automation.refresh_prices_only(state_path=path, now=NOW, quote_sport="all")
    assert path.read_bytes() == original


def test_cli_all_refresh_never_dispatches_models(monkeypatch, capsys):
    monkeypatch.setattr(automation, "run_wettfinder", lambda **kw: pytest.fail("model scan"))
    calls = []
    monkeypatch.setattr(automation, "refresh_prices_only", lambda **kw:
        calls.append(kw) or dict(errors=0, operational_errors=0))
    assert automation.main(["--quotes-only", "--quote-sport", "all", "--state-path", "fixture.json"]) == 0
    assert calls == [{"state_path": "fixture.json", "quote_sport": "all"}]


@pytest.mark.parametrize('scenario', ['completed', 'provider_failure', 'disabled', 'alternate', 'single', 'injected',
                                      'deadline'])
def test_handball_retry_is_isolated_after_the_durable_canonical_quotes_write(tmp_path, monkeypatch, scenario):
    from contextlib import contextmanager

    row, _ = _football()
    path, original = _state(tmp_path, [row])
    monkeypatch.setattr(automation, 'STATE_PATH', tmp_path/'real.json' if scenario == 'alternate' else path)
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '0' if scenario == 'disabled' else '1')
    monkeypatch.setattr(automation, '_require_price_worker_idle', lambda: None)
    monkeypatch.setattr('forecast_evidence.record_current_closing_quotes', lambda *a, **kw: {})
    monkeypatch.setattr(automation, '_record_visible_default_leads', lambda *a, **kw: {})
    monkeypatch.setattr(automation, '_quotes_run_settlement', lambda *a, **kw: {'status': 'completed'})
    monkeypatch.setattr(automation, 'run_wettfinder', lambda **kw: pytest.fail('unexpected model scan'))

    events = []
    @contextmanager
    def lock(target):
        assert target == path
        events.append('lock')
        yield
        events.append('release')

    def core(document, **kwargs):
        document['price_only_test_receipt'] = 'written'
        return {'errors': 0, 'operational_errors': 0}

    def handball():
        assert events == ['lock', 'release']
        saved = json.loads(path.read_text(encoding='utf-8'))
        assert saved['price_only_test_receipt'] == 'written'
        assert saved['generated_at'] == original['generated_at']
        assert saved['model_candidates'] == original['model_candidates']
        events.append('handball')
        if scenario == 'provider_failure':
            raise OSError('private upstream response')
        return {'status': 'completed', 'quotes': 1}

    monkeypatch.setattr(automation, '_quote_publication_lock', lock)
    monkeypatch.setattr(automation, '_refresh_scheduled_prices', core)
    monkeypatch.setattr(automation, '_refresh_price_document', core)
    monkeypatch.setattr('handball_pilot.scheduled_handball_price_refresh', handball, raising=False)
    if scenario == 'deadline':
        times = iter((0, 646))
        monkeypatch.setattr(automation, 'monotonic', lambda: next(times))
    kwargs = {'now': NOW} if scenario == 'injected' else {}
    result = automation.refresh_prices_only(state_path=path,
        quote_sport='football' if scenario == 'single' else 'all', **kwargs)

    assert result['operational_errors'] == result['errors'] == 0
    if scenario in {'completed', 'provider_failure'}:
        assert events == ['lock', 'release', 'handball']
        assert result['handball_prices'] == ({'status': 'completed', 'quotes': 1} if scenario == 'completed'
                                             else {'status': 'unavailable', 'error_type': 'OSError'})
        assert 'private upstream response' not in str(result)
    else:
        assert events == ['lock', 'release']
        if scenario == 'deadline':
            assert result['handball_prices'] == {'status': 'skipped_service_deadline'}
        else:
            assert 'handball_prices' not in result


def test_scheduled_uses_stored_riskobet_football_market_without_changing_immutable_run(tmp_path, monkeypatch):
    from riskobet_domain import FactorEvidence, RiskRunSnapshot, RunStatus, stable_event_key
    from test_riskobet_ui import _bundle
    row, quote = _football()
    snapshot, candidate = _bundle("stored")
    start = __import__("datetime").datetime.fromisoformat(row["scheduled_start"])
    snapshot = replace(snapshot, event_key=stable_event_key("football", "api-football", str(row["fixture_id"])),
        event_label=f"{row['home_team']} vs {row['away_team']}", starts_at=start,
        modeled_at=NOW-timedelta(hours=1), input_cutoff_at=NOW-timedelta(hours=2),
        factors=(FactorEvidence(f"football_fixture_id:{row['fixture_id']}", "Native identity", "api-football",
            NOW-timedelta(hours=2), NOW-timedelta(hours=1), start),))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id, event_key=snapshot.event_key,
        event_label=snapshot.event_label, starts_at=start, market_key="double_chance_90_minutes",
        selection_key="home_or_draw", selection_label=row["home_team"],
        settlement_contract="riskobet-settlement-v1:football:double_chance_90_minutes:home_or_draw")
    run = RiskRunSnapshot(NOW-timedelta(hours=1), NOW-timedelta(minutes=50), RunStatus.COMPLETE,
        (snapshot,), (candidate,))
    risk_path = tmp_path / "riskobet_latest.json"
    risk_path.write_text(json.dumps(run.to_dict()), encoding="utf-8")
    risk_original = risk_path.read_bytes()
    path, _ = _state(tmp_path, [])
    def provider(key, rows, **kwargs):
        assert len(rows) == 1 and rows[0]["fixture_id"] == row["fixture_id"]
        assert rows[0]["market_key"] == "DC_1X"
        return {rows[0]["candidate_id"]: replace(quote, candidate_id=rows[0]["candidate_id"])}, []
    monkeypatch.setattr(automation, "fetch_football_consensus", provider)
    summary = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key="fixture"), quote_sport="all")
    after = json.loads(path.read_text())
    assert summary["checked"] == summary["quotes"] == 1
    assert after["model_candidates"] == []
    assert after["riskobet_price_observations"][0]["reference_quote"]["best_odds"] == quote.best_odds
    assert risk_path.read_bytes() == risk_original


def test_native_manual_refresh_replaces_diagnostic_but_injected_loader_stays_one_argument(tmp_path, monkeypatch):
    row, quote = _football()
    row['reference_price_diagnostic'] = {'reason_code': 'REQUEST_FAILED'}
    path, _ = _state(tmp_path, [row])
    def native(key, rows, **kwargs):
        kwargs['diagnostics'][row['candidate_id']] = dict(reason_code='MARKET_ABSENT',
            fetched_at=NOW.isoformat(), untrusted_body={'private': True})
        return {}, []
    monkeypatch.setattr(automation, 'fetch_football_consensus', native)
    automation.refresh_prices_only(state_path=path, now=NOW, config=AppConfig(api_football_key='fixture'))
    after = json.loads(path.read_text())
    assert after['model_candidates'][0]['reference_price_diagnostic'] == {
        'reason_code': 'MARKET_ABSENT', 'fetched_at': NOW.isoformat()}
    def injected(rows):
        return {quote.candidate_id: quote}, []
    result = automation.refresh_prices_only(state_path=path, now=NOW, quote_loader=injected)
    assert result['quotes'] == 1


def test_missing_tennis_credential_is_not_misreported_as_received_empty_market(tmp_path):
    _, row, _ = _tennis_price_fixture()
    path, _ = _state(tmp_path, [row])
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(), quote_sport='tennis')
    diagnostic = json.loads(path.read_text())['model_candidates'][0]['reference_price_diagnostic']
    assert diagnostic == dict(reason_code='REQUEST_FAILED', error_type='MISSING_CREDENTIAL',
                             checked_at=NOW.isoformat())
    assert result['operational_errors'] == 1


def test_daily_native_price_wrapper_persists_diagnostics_without_refetching_models(tmp_path, monkeypatch):
    """The shared attachment boundary is also the daily-worker integration."""
    row, _ = _football()
    checked = dict(row)
    diagnostics = {row['candidate_id']: dict(reason_code='REQUEST_FAILED',
        checked_at=NOW.isoformat(), error_type='Timeout', http_status=503,
        url='private-request-url')}
    automation._persist_quote_diagnostics([row], [checked], diagnostics, now=NOW, errors=['safe error'])
    assert row['reference_price_diagnostic'] == dict(reason_code='REQUEST_FAILED',
        checked_at=NOW.isoformat(), error_type='Timeout', http_status=503)
    assert checked['reference_price_diagnostic'] == row['reference_price_diagnostic']


def test_pagination_failure_receipt_survives_storage_without_provider_payload():
    row, _ = _football()
    checked = dict(row)
    expected = dict(reason_code='REQUEST_FAILED', error_type='INCOMPLETE_PAGINATION',
        checked_at=NOW.isoformat(), pagination_complete=False,
        pagination_pages_received=1, pagination_total_pages=2,
        pagination_failure='REQUEST_FAILED')
    diagnostics = {row['candidate_id']: {**expected,
        'raw_response': {'credential': 'never-store'}, 'url': 'private-request-url'}}
    automation._persist_quote_diagnostics([row], [checked], diagnostics, now=NOW)
    assert row['reference_price_diagnostic'] == expected
    assert checked['reference_price_diagnostic'] == expected
    assert 'never-store' not in str(row['reference_price_diagnostic'])


def test_team_and_esports_schedule_reuse_existing_caches_and_do_not_claim_execution(tmp_path, monkeypatch):
    from test_team_sport_prices import row as team_row
    from test_esports_prices import row as esports_row
    start = (NOW+timedelta(hours=6)).isoformat()
    team = team_row(source='team_sport_research', scheduled_start=start)
    esports = esports_row(scheduled_start=start)
    path, original = _state(tmp_path, [team, esports])
    calls = []
    def teams(rows, **kwargs):
        calls.append(('team', rows, kwargs))
        return {'status': 'cached', 'checked': 0, 'quotes': 0}
    def esports_refresh(**kwargs):
        calls.append(('esports', [], kwargs))
        return {'status': 'cached', 'events': 2}
    monkeypatch.setattr('team_sport_prices.refresh_team_sport_prices', teams)
    monkeypatch.setattr('esports_prices.refresh_esports_prices', esports_refresh)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture', oddspapi_key='fixture'), quote_sport='all')
    assert [c[0] for c in calls] == ['team', 'esports']
    assert calls[0][2]['now'] == calls[1][2]['now'] == NOW
    assert calls[0][2]['min_gap'] == automation.SCHEDULED_PRICE_DUE_GAP
    assert calls[0][2]['capture_periods'] is True
    assert 'capture_periods' not in calls[1][2]
    assert 'min_gap' not in calls[1][2]
    after = json.loads(path.read_text())
    assert after['generated_at'] == original['generated_at']
    assert all(r['reference_price_status'] == 'UNAVAILABLE' for r in after['model_candidates'])
    assert all('reference_quote_executable_odds' not in r for r in after['model_candidates'])
    assert all('reference_price_evaluated_at' not in r for r in after['model_candidates'])
    automation.refresh_prices_only(state_path=path, now=NOW+timedelta(hours=1),
        config=AppConfig(api_football_key='fixture', oddspapi_key='fixture'), quote_sport='all')
    assert len(calls) == 2


def test_scheduled_full_football_pool_does_not_reintroduce_ten_fixture_eight_market_cutoff(tmp_path, monkeypatch):
    base, quote = _football()
    rows = []
    for fixture in range(1, 17):
        for market in range(10):
            rows.append(dict(base, fixture_id=fixture, key=f'{fixture}-{market}',
                candidate_id=f'{fixture}-{market}', event_identity=f'event-{fixture}'))
    path, _ = _state(tmp_path, rows)
    received = []
    def native(key, selected, **kwargs):
        received.extend(selected)
        return {}, []
    monkeypatch.setattr(automation, 'fetch_football_consensus', native)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture'), quote_sport='all')
    assert len(received) == result['checked'] == 160
    assert len({r['fixture_id'] for r in received}) == 16


def test_received_foreign_kickoff_is_diagnosed_as_identity_mismatch(tmp_path, monkeypatch):
    row, quote = _football()
    path, _ = _state(tmp_path, [row])
    quote = replace(quote, scheduled_start=(NOW+timedelta(hours=20)).isoformat())
    def received(key, selected, **kwargs):
        kwargs['diagnostics'][row['candidate_id']] = dict(reason_code='OBSERVED',
            fetched_at=NOW.isoformat(), provider_updated_at=NOW.isoformat(), bookmaker_count=3)
        return {row['candidate_id']: quote}, []
    monkeypatch.setattr(automation, 'fetch_football_consensus', received)
    automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture'))
    saved = json.loads(path.read_text())['model_candidates'][0]
    assert saved.get('reference_quote') is None
    assert saved['reference_price_diagnostic'] == dict(reason_code='IDENTITY_MISMATCH',
        fetched_at=NOW.isoformat(), provider_updated_at=NOW.isoformat(), bookmaker_count=3)


def test_deadline_deferred_rows_have_no_attempt_stamp_and_remain_due(tmp_path, monkeypatch):
    first, _ = _football()
    second = dict(first, key='later', candidate_id='later', fixture_id=2, event_identity='later')
    path, _ = _state(tmp_path, [first, second])
    def native(key, rows, **kwargs):
        assert kwargs['deadline'] > 0
        kwargs['diagnostics'][first['candidate_id']] = dict(reason_code='MARKET_ABSENT', fetched_at=NOW.isoformat())
        kwargs['diagnostics'][second['candidate_id']] = dict(reason_code='DEFERRED')
        return {}, []
    monkeypatch.setattr(automation, 'fetch_football_consensus', native)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture'), quote_sport='all')
    after = json.loads(path.read_text())
    assert after['price_check_attempts'] == {first['key']: NOW.isoformat()}
    assert result['checked'] == 1
    assert after['model_candidates'][1]['reference_price_diagnostic'] == {'reason_code': 'DEFERRED'}


@pytest.mark.parametrize('sport', ['team_sports', 'esports'])
def test_partial_cached_provider_errors_are_side_operational_and_old_execution_fields_are_cleared(tmp_path, monkeypatch, sport):
    from test_team_sport_prices import row as team_row
    from test_esports_prices import row as esports_row
    row = team_row(source='team_sport_research') if sport == 'team_sports' else esports_row()
    row['scheduled_start'] = (NOW+timedelta(hours=6)).isoformat()
    row['reference_quote_executable_odds'] = 2.5
    row['reference_quote_bookmaker_id'] = 'old-proof'
    path, _ = _state(tmp_path, [row])
    def partial(*args, **kwargs):
        return {'status': 'partial', 'errors': ['Timeout']}
    monkeypatch.setattr('team_sport_prices.refresh_team_sport_prices', partial)
    monkeypatch.setattr('esports_prices.refresh_esports_prices', partial)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture', oddspapi_key='fixture'), quote_sport='all')
    # Owner 25.10.2026 (Gesamtaudit D2): side sports never decide the exit code of the quotes run.
    assert result['operational_errors'] == 0 and result['side_operational_errors'] == 1
    after = json.loads(path.read_text())
    assert all(not k.startswith('reference_quote_') for k in after['model_candidates'][0])


@pytest.mark.parametrize('sport', ['team_sports', 'esports'])
def test_spent_side_budget_is_a_deferral_not_an_error(tmp_path, monkeypatch, sport):
    from api_budget import APIBudgetExceeded
    from test_team_sport_prices import row as team_row
    from test_esports_prices import row as esports_row
    row = team_row(source='team_sport_research') if sport == 'team_sports' else esports_row()
    row['scheduled_start'] = (NOW+timedelta(hours=6)).isoformat()
    path, _ = _state(tmp_path, [row])

    def spent(*args, **kwargs):
        raise APIBudgetExceeded('spent')

    def deferred(*args, **kwargs):
        return {'status': 'budget_deferred', 'errors': [], 'budget_deferred': ['APIBudgetExceeded'], 'events': 3}

    monkeypatch.setattr('team_sport_prices.refresh_team_sport_prices', spent)
    monkeypatch.setattr('esports_prices.refresh_esports_prices', deferred)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture', oddspapi_key='fixture'), quote_sport='all')
    assert result['sources'][sport]['status'] == 'budget_deferred'
    assert result['sources'][sport]['operational_errors'] == 0
    assert result['operational_errors'] == 0 and result['side_operational_errors'] == 0
    assert result['budget_deferred'] >= 1


def test_cli_exit_code_follows_only_the_football_and_tennis_core(monkeypatch, capsys):
    monkeypatch.setattr(automation, "refresh_prices_only", lambda **kw: dict(
        errors=2, operational_errors=0, side_operational_errors=2))
    assert automation.main(['--quotes-only', '--quote-sport', 'all']) == 0
    monkeypatch.setattr(automation, "refresh_prices_only", lambda **kw: dict(
        errors=1, operational_errors=1, side_operational_errors=0))
    assert automation.main(['--quotes-only', '--quote-sport', 'all']) == 1
    capsys.readouterr()


def test_scheduled_daily_attempt_age_prevents_an_immediate_second_paid_query(tmp_path, monkeypatch):
    row, quote = _football()
    path, _ = _state(tmp_path, [row])
    document = json.loads(path.read_text())
    document['price_check_attempts'] = {row['key']: (NOW-timedelta(hours=1)).isoformat()}
    path.write_text(json.dumps(document))
    def forbidden(*args, **kwargs):
        pytest.fail('daily worker already checked this event within3h')
    monkeypatch.setattr(automation, 'fetch_football_consensus', forbidden)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(api_football_key='fixture'), quote_sport='all')
    assert result['checked'] == 0


def test_started_esports_model_does_not_trigger_global_price_catalog_call(tmp_path, monkeypatch):
    from test_esports_prices import row as esports_row
    path, _ = _state(tmp_path, [esports_row(scheduled_start=NOW.isoformat())])
    def forbidden(*args, **kwargs):
        pytest.fail('started model must not trigger global esports price request')
    monkeypatch.setattr('esports_prices.refresh_esports_prices', forbidden)
    automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(oddspapi_key='fixture'), quote_sport='all')


@pytest.mark.parametrize('foreign', [False, True])
def test_stored_riskobet_tennis_uses_only_exact_readonly_prediction_identity(tmp_path, monkeypatch, foreign):
    import sqlite3
    from datetime import datetime
    from riskobet_domain import FactorEvidence, RiskRunSnapshot, RunStatus, stable_event_key
    from test_riskobet_ui import _bundle
    _, row, quote = _tennis_price_fixture()
    snapshot, candidate = _bundle('stored-tennis', sport='tennis')
    start = datetime.fromisoformat(row['scheduled_start'])
    event_key = stable_event_key('tennis', 'ESPN', 'native-tennis')
    snapshot = replace(snapshot, event_key=event_key, event_label='A vs B', starts_at=start,
        modeled_at=NOW-timedelta(hours=1), input_cutoff_at=NOW-timedelta(hours=2),
        factors=(FactorEvidence('tennis_prediction_id:7', 'Native prediction identity', 'tennis_shadow.predictions',
            NOW-timedelta(hours=2), NOW-timedelta(hours=1), start),))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id, event_key=event_key,
        event_label='A vs B', starts_at=start, market_key='match_winner', selection_key='home',
        selection_label='A', settlement_contract='riskobet-settlement-v1:tennis:match_winner:home')
    run = RiskRunSnapshot(NOW-timedelta(hours=1), NOW-timedelta(minutes=50), RunStatus.COMPLETE,
        (snapshot,), (candidate,))
    risk_path = tmp_path/'riskobet_latest.json'
    risk_path.write_text(json.dumps(run.to_dict()))
    db_path = tmp_path/'tennis.sqlite'
    with sqlite3.connect(db_path) as connection:
        connection.execute('CREATE TABLE predictions (id INTEGER PRIMARY KEY, fixture_source TEXT, '
            'provider_event_id TEXT, player_a TEXT, player_b TEXT, scheduled_start_utc TEXT)')
        connection.execute('INSERT INTO predictions VALUES (7, ?, ?, ?, ?, ?)',
            ('Other' if foreign else 'ESPN', 'native-tennis', 'A', 'B', row['scheduled_start']))
    monkeypatch.setattr(automation, 'TENNIS_DB', db_path)
    original = db_path.read_bytes()
    path, _ = _state(tmp_path, [])
    calls = []
    def native(key, rows, **kwargs):
        calls.extend(rows)
        return {r['candidate_id']: replace(quote, candidate_id=r['candidate_id'], origin_provider='ESPN',
            origin_event_id='native-tennis') for r in rows}, []
    monkeypatch.setattr(automation, 'fetch_tennis_h2h_consensus', native)
    result = automation.refresh_prices_only(state_path=path, now=NOW,
        config=AppConfig(odds_api_key='fixture'), quote_sport='all')
    assert len(calls) == (0 if foreign else 1)
    assert result['checked'] == (0 if foreign else 1)
    assert db_path.read_bytes() == original
