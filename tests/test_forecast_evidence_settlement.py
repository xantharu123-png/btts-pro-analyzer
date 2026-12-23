from datetime import datetime, timedelta, timezone
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest

import forecast_evidence as evidence
from challenge_engine import MARKET_SPECS, MARKET_BY_KEY


DECISION = datetime(2030, 1, 1, 10, tzinfo=timezone.utc)
START = DECISION + timedelta(hours=2)
NOW = START + timedelta(hours=3)


def football_row(fixture_id=1, market="BTTS_YES"):
    return {
        "candidate_id": f"{fixture_id}:{market}", "fixture_id": fixture_id,
        "event_identity": f"football:{fixture_id}", "sport": "football",
        "fixture_source": "api-football", "provider_event_id": str(fixture_id),
        "home_id": 10, "away_id": 20, "home_team": "Alpha", "away_team": "Beta",
        "market_key": market, "selection": MARKET_BY_KEY[market].selection,
        "scheduled_start": START.isoformat(), "probability": .6,
        "modeled_at": DECISION.isoformat(), "input_cutoff_at": DECISION.isoformat(),
    }


def record(db, monkeypatch, rows):
    monkeypatch.setattr(evidence, "_now", lambda: DECISION)
    saved = evidence.record_forecast_run({"generated_at": DECISION.isoformat(),
        "selection_policy_version": "policy-v1", "model_candidates": rows}, db, "model-v1")
    assert saved["recorded"] == len(rows)
    monkeypatch.setattr(evidence, "_now", lambda: NOW)


def results(db):
    with sqlite3.connect(db) as connection:
        return [json.loads(row[0]) for row in connection.execute(
            "SELECT payload_json FROM forecast_results ORDER BY event_key,market_key,selection")]


class FootballProvider:
    def __init__(self, *, status="FT", missing_counts=False):
        self.calls = []
        self.status = status
        self.missing_counts = missing_counts

    def details_by_fixture(self, ids):
        self.calls.append(("details", tuple(ids)))
        return {fixture_id: {"fixture": {"id": fixture_id, "date": START.isoformat(),
            "status": {"short": self.status}}, "teams": {
                "home": {"id": 10, "name": "Alpha"}, "away": {"id": 20, "name": "Beta"}},
            "goals": {"home": 2, "away": 1}, "score": {"fulltime": {"home": 2, "away": 1}}}
            for fixture_id in ids}

    def statistics_by_fixture(self, fixture_id):
        self.calls.append(("statistics", fixture_id))
        if self.missing_counts:
            return None
        return [{"team": {"id": team_id}, "statistics": [
            {"type": "Corner Kicks", "value": corners},
            {"type": "Yellow Cards", "value": yellow}]}
            for team_id, corners, yellow in ((10, 6, 1), (20, 2, 3))]


def run(db, **kwargs):
    from forecast_evidence_settlement import run_forecast_evidence_settlements
    return run_forecast_evidence_settlements(db_path=db, now=NOW, **kwargs)


def test_all_football_markets_settle_from_one_event_and_statistics_observation(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(market=spec.key) for spec in MARKET_SPECS])
    provider = FootballProvider()
    summary = run(db, football_provider=provider)
    assert summary["terminal_results"] == len(MARKET_SPECS)
    assert summary["unresolved_forecasts"] == 0
    by_market = {item["market_key"]: item["outcome"] for item in results(db)}
    assert {key: by_market[key] for key in (
        "BTTS_YES", "CORNERS_OVER_7_5", "CORNERS_OVER_8_5", "HOME_YELLOW_OVER_1_5"
    )} == {"BTTS_YES": "WIN", "CORNERS_OVER_7_5": "WIN",
          "CORNERS_OVER_8_5": "LOSS", "HOME_YELLOW_OVER_1_5": "LOSS"}
    assert provider.calls == [("details", (1,)), ("statistics", 1)]
    summary = run(db, football_provider=provider)
    assert summary["terminal_results"] == 0
    assert summary["operational_error_count"] == 0
    assert len(provider.calls) == 2
    assert evidence.build_quality_report(db, as_of=NOW)["groups"][0]["scored"] == 1


@pytest.mark.parametrize("with_count_market", [False, True])
def test_live_archive_reuses_existing_native_receipts_once_at_actual_receipt_time(
    tmp_path, monkeypatch, with_count_market,
):
    import forecast_evidence_settlement as settlement

    db = tmp_path / "evidence.db"
    rows = [football_row(), {**football_row(market="DC_12"), "event_identity": "football:api-football:1"}]
    if with_count_market:
        rows += [football_row(market="CORNERS_OVER_7_5"),
                 {**football_row(market="CORNERS_OVER_8_5"), "event_identity": "football:api-football:1"}]
    record(db, monkeypatch, rows)
    clock = [NOW]
    detail_at = NOW + timedelta(seconds=2)
    statistics_at = NOW + timedelta(seconds=5)
    monkeypatch.setattr(evidence, "_now", lambda: clock[0])
    monkeypatch.setattr(settlement, "datetime", SimpleNamespace(now=lambda tz: clock[0]))
    inline = [{"team": {"id": 10}, "statistics": [{"type": "Corner Kicks", "value": 6}]},
              {"team": {"id": 20}, "statistics": [{"type": "Corner Kicks", "value": 2}]}]

    class ReceiptProvider(FootballProvider):
        def details_by_fixture(self, ids):
            details = super().details_by_fixture(ids)
            details[1]["statistics"] = inline
            clock[0] = detail_at
            return details

        def statistics_by_fixture(self, fixture_id):
            statistics = super().statistics_by_fixture(fixture_id)
            clock[0] = statistics_at
            return statistics

    observed = []

    def archive(fixture, received_at, *, statistics=None):
        observed.append((fixture["fixture"]["id"], fixture["fixture"]["status"]["short"],
                         fixture["statistics"], received_at, statistics))

    monkeypatch.setitem(sys.modules, "live_stat_archive", SimpleNamespace(record_terminal_fixture=archive))
    provider = ReceiptProvider()
    summary = settlement.run_forecast_evidence_settlements(db_path=db, football_provider=provider)

    assert summary["terminal_results"] == len(rows)
    assert summary["errors"] == []
    assert provider.calls == [("details", (1,))] + ([("statistics", 1)] if with_count_market else [])
    expected = [(1, "FT", inline, detail_at, None)]
    if with_count_market:
        dedicated = [{"team": {"id": 10}, "statistics": [{"type": "Corner Kicks", "value": 6},
                      {"type": "Yellow Cards", "value": 1}]},
                     {"team": {"id": 20}, "statistics": [{"type": "Corner Kicks", "value": 2},
                      {"type": "Yellow Cards", "value": 3}]}]
        expected.append((1, "FT", inline, statistics_at, dedicated))
    assert observed == expected


@pytest.mark.parametrize("status,forecast_exists", [("FT", False), ("AET", True), ("PEN", True)])
def test_live_archive_does_not_add_fixtures_or_relax_fulltime_status(
    tmp_path, monkeypatch, status, forecast_exists,
):
    db = tmp_path / "evidence.db"
    if forecast_exists:
        record(db, monkeypatch, [football_row()])
    archive_calls = []
    monkeypatch.setitem(sys.modules, "live_stat_archive", SimpleNamespace(
        record_terminal_fixture=lambda *args, **kwargs: archive_calls.append(args),
    ))
    provider = FootballProvider(status=status)

    summary = run(db, football_provider=provider)

    assert archive_calls == []
    assert provider.calls == ([("details", (1,))] if forecast_exists else [])
    assert summary["terminal_results"] == int(forecast_exists)


def test_live_archive_storage_failure_leaves_public_settlement_untouched(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(), football_row(market="CORNERS_OVER_7_5")])
    attempts = []

    def unavailable(fixture, received_at, *, statistics=None):
        attempts.append(fixture["fixture"]["id"])
        raise sqlite3.OperationalError("database locked")

    monkeypatch.setitem(sys.modules, "live_stat_archive", SimpleNamespace(record_terminal_fixture=unavailable))
    provider = FootballProvider()

    summary = run(db, football_provider=provider)

    assert attempts
    assert summary["errors"] == []
    assert {item["market_key"]: item["outcome"] for item in results(db)} == {
        "BTTS_YES": "WIN", "CORNERS_OVER_7_5": "WIN",
    }
    assert provider.calls == [("details", (1,)), ("statistics", 1)]


def test_forecast_settlement_joins_already_observed_live_fixture_using_real_archive(tmp_path, monkeypatch):
    import live_stat_archive as archive

    db = tmp_path / "evidence.db"
    archive_db = tmp_path / "archive.db"
    monkeypatch.setattr(archive, "DB_PATH", archive_db)
    record(db, monkeypatch, [football_row(market="CORNERS_OVER_7_5")])

    class LeagueProvider(FootballProvider):
        def details_by_fixture(self, ids):
            details = super().details_by_fixture(ids)
            details[1]["league"] = {"id": 39, "season": 2029}
            return details

    native = LeagueProvider().details_by_fixture([1])[1]
    fixture = native["fixture"]
    live = {**native, "fixture": {**fixture, "status": {"short": "2H", "elapsed": 59}},
            "goals": {"home": 0, "away": 0}, "score": {}, "events": [], "statistics": [
                {"team": {"id": 10}, "statistics": [{"type": "Corner Kicks", "value": 2}]},
                {"team": {"id": 20}, "statistics": [{"type": "Corner Kicks", "value": 0}]},
            ]}
    assert archive.record_live_batch([live], received_at=START + timedelta(minutes=74))
    provider = LeagueProvider()

    assert run(db, football_provider=provider)["terminal_results"] == 1

    with sqlite3.connect(archive_db) as conn:
        assert conn.execute("SELECT final_home,final_away,final_home_corners,final_away_corners "
                            "FROM fixtures WHERE id=1").fetchone() == (2, 1, 6, 2)
    assert provider.calls == [("details", (1,)), ("statistics", 1)]


@pytest.mark.parametrize("status", ["1H", "NS", "AET", "PEN", "CANC", "PST", "AWD", "WO"])
def test_elapsed_time_and_non_regulation_statuses_never_make_result(tmp_path, monkeypatch, status):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row()])
    provider = FootballProvider(status=status)
    native = provider.details_by_fixture([1])
    native[1].pop('score')  # No period proof; the total might include extra time.
    provider.details_by_fixture = lambda ids: native
    assert run(db, football_provider=provider)["terminal_results"] == 0
    assert results(db) == []


@pytest.mark.parametrize('status', ['AET', 'PEN'])
def test_extra_time_proves_only_regulation_goal_and_result_markets(tmp_path, monkeypatch, status):
    db = tmp_path / 'evidence.db'
    record(db, monkeypatch, [football_row(market=key) for key in (
        'RESULT_DRAW', 'BTTS_YES', 'CORNERS_OVER_7_5', 'HOME_YELLOW_OVER_1_5')])

    class Provider(FootballProvider):
        def details_by_fixture(self, ids):
            data = super().details_by_fixture(ids)
            data[1]['goals'] = {'home': 1, 'away': 2}
            data[1]['score'] = {'fulltime': {'home': 0, 'away': 0}, 'extratime': {'home': 1, 'away': 1},
                                'penalty': {'home': 3, 'away': 4}}
            return data

    provider = Provider(status=status)
    summary = run(db, football_provider=provider)
    assert summary['terminal_results'] == 2 and summary['unresolved_forecasts'] == 2
    assert summary['operational_error_count'] == 0
    assert provider.calls == [('details', (1,))]
    assert {r['market_key']: r['outcome'] for r in results(db)} == {'RESULT_DRAW': 'WIN', 'BTTS_YES': 'LOSS'}
    assert all(r['provenance']['source_record_id'].endswith(':'+status) for r in results(db))


def test_missing_counts_leave_only_count_markets_open(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(), football_row(market="CORNERS_OVER_7_5")])
    summary = run(db, football_provider=FootballProvider(missing_counts=True))
    assert summary["terminal_results"] == summary["unresolved_forecasts"] == 1
    assert results(db)[0]["market_key"] == "BTTS_YES"


@pytest.mark.parametrize("mutation", ["event", "team", "invalid_start", "bool_score", "selection"])
def test_mismatched_native_football_identity_or_invalid_score_fails_closed(tmp_path, monkeypatch, mutation):
    db = tmp_path / "evidence.db"
    row = football_row()
    if mutation == "selection":
        row["selection"] = "Nein"
    record(db, monkeypatch, [row])
    provider = FootballProvider()
    original = provider.details_by_fixture
    def details(ids):
        data = original(ids)
        if mutation == "event": data[1]["fixture"]["id"] = 2
        if mutation == "team": data[1]["teams"]["home"]["id"] = 99
        if mutation == "invalid_start": data[1]["fixture"]["date"] = "not a timestamp"
        if mutation == "bool_score": data[1]["goals"]["home"] = True
        return data
    provider.details_by_fixture = details
    summary = run(db, football_provider=provider)
    assert summary["terminal_results"] == 0
    assert summary["operational_error_count"] == 1


@pytest.mark.parametrize("change", [
    {"provider_event_id": "2"}, {"event_identity": "football:2"},
    {"event_identity": "football:api-football:2"}, {"fixture_id": 0},
    {"event_identity": "api-football:football:2"},
])
def test_disagreeing_frozen_fixture_ids_never_start_settlement(tmp_path, monkeypatch, change):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [{**football_row(market="DC_X2"), **change}])
    provider = FootballProvider()
    summary = run(db, football_provider=provider)
    assert provider.calls == []
    assert summary["terminal_results"] == 0 and summary["unresolved_forecasts"] == 1
    assert summary["errors"] == ["football:event_identity_ambiguous"]
    assert results(db) == []


@pytest.mark.parametrize("key, optional_id", [("football:1", "provider_event_id"),
    ("football:api-football:1", "provider_event_id"), ("api-football:football:1", "provider_event_id"),
    ("legacy-opaque-match", "fixture_id")])
def test_agreeing_legacy_alias_and_single_native_id_can_settle(tmp_path, monkeypatch, key, optional_id):
    db = tmp_path / "evidence.db"
    row = {**football_row(market="DC_1X"), "event_identity": key}
    row.pop(optional_id)
    record(db, monkeypatch, [row])
    provider = FootballProvider()
    summary = run(db, football_provider=provider)
    result, = results(db)
    assert provider.calls == [("details", (1,))]
    assert summary["terminal_results"] == 1
    assert result["event_key"] == key and result["outcome"] == "WIN"


@pytest.mark.parametrize("score", [
    {"fulltime": {"home": 1, "away": 1}},
    {"fulltime": {"home": 2}},
    {"fulltime": {"home": 2, "away": True}},
    [2, 1],
    {"extratime": {"home": 0, "away": 0}},
    {"penalty": {"home": 0, "away": 0}},
    {"penalty": {}},
])
def test_conflicting_or_malformed_ft_scores_withhold_both_settlement_paths(tmp_path, monkeypatch, score):
    import football_form_comparison

    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(market=key) for key in ("DC_X2", "DC_12", "CORNERS_OVER_7_5")])
    provider = FootballProvider()
    original = provider.details_by_fixture

    def details(ids):
        batch = original(ids)
        batch[1]["score"] = score
        return batch

    study_calls = []
    monkeypatch.setattr(provider, "details_by_fixture", details)
    monkeypatch.setattr(football_form_comparison, "settle_pairs", lambda *args, **kwargs: study_calls.append(args))
    summary = run(db, football_provider=provider, form_comparison_path=tmp_path / "comparison.db")
    assert summary["terminal_results"] == 0 and summary["unresolved_forecasts"] == 3
    assert summary["errors"] == ["football:regulation_score_invalid"]
    assert provider.calls == [("details", (1,))] and not study_calls
    assert results(db) == []


@pytest.mark.parametrize("score", [None, {}, {"fulltime": None}, {
    "fulltime": {"home": 0, "away": 0}, "extratime": {"home": None, "away": None}, "penalty": None,
}])
def test_valid_zero_zero_ft_with_optional_redundant_fields_still_settles(tmp_path, monkeypatch, score):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(market=key) for key in ("DC_1X", "DC_X2", "DC_12")])
    provider = FootballProvider()
    original = provider.details_by_fixture

    def details(ids):
        batch = original(ids)
        batch[1].update(goals={"home": 0, "away": 0}, score=score)
        return batch

    monkeypatch.setattr(provider, "details_by_fixture", details)
    assert run(db, football_provider=provider)["terminal_results"] == 3
    assert {row["market_key"]: row["outcome"] for row in results(db)} == {
        "DC_1X": "WIN", "DC_X2": "WIN", "DC_12": "LOSS",
    }


@pytest.mark.parametrize("status,new_start", [
    ("NS", NOW + timedelta(days=1)),
    ("NS", NOW + timedelta(days=19)),
    ("PST", NOW + timedelta(days=1)),
    ("TBD", NOW + timedelta(days=1)),
    ("1H", START + timedelta(hours=1)),
])
def test_rescheduled_fixture_stays_unresolved_without_failing_unrelated_checks(
    tmp_path, monkeypatch, status, new_start,
):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(), football_row(market="CORNERS_OVER_7_5")])
    before = db.read_bytes()
    provider = FootballProvider(status=status)
    original = provider.details_by_fixture
    def changed(ids):
        data = original(ids)
        data[1]["fixture"]["date"] = new_start.isoformat()
        return data
    provider.details_by_fixture = changed
    for _ in range(2):
        summary = run(db, football_provider=provider)
        assert summary["errors"] == ["football:schedule_revision_unresolved"]
        assert summary["operational_error_count"] == 0
        assert summary["terminal_results"] == 0
        assert summary["unresolved_forecasts"] == 2
        assert results(db) == []
        assert db.read_bytes() == before
    assert provider.calls == [("details", (1,)), ("details", (1,))]


@pytest.mark.parametrize("mutation", ["fixture_id", "home", "away", "status", "future_result"])
def test_rescheduling_never_hides_mismatched_teams_ids_or_malformed_status(tmp_path, monkeypatch, mutation):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row()])
    provider = FootballProvider(status="NS")
    original = provider.details_by_fixture
    def changed(ids):
        data = original(ids)
        data[1]["fixture"]["date"] = (NOW + timedelta(days=1)).isoformat()
        if mutation == "fixture_id": data[1]["fixture"]["id"] = 2
        if mutation == "home": data[1]["teams"]["home"]["id"] = 99
        if mutation == "away": data[1]["teams"]["away"]["id"] = 99
        if mutation == "status": data[1]["fixture"]["status"] = None
        if mutation == "future_result": data[1]["fixture"]["status"] = {"short": "FT"}
        return data
    provider.details_by_fixture = changed
    summary = run(db, football_provider=provider)
    assert summary["operational_error_count"] == 1
    assert "football:schedule_revision_unresolved" not in summary["errors"]
    assert summary["terminal_results"] == 0
    assert results(db) == []


def test_rescheduled_event_does_not_prevent_exact_unrelated_football_result(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(1), football_row(2)])
    provider = FootballProvider()
    original = provider.details_by_fixture
    def changed(ids):
        data = original(ids)
        data[1]["fixture"].update(date=(NOW + timedelta(days=1)).isoformat(), status={"short": "NS"})
        return data
    provider.details_by_fixture = changed
    summary = run(db, football_provider=provider)
    assert summary["errors"] == ["football:schedule_revision_unresolved"]
    assert summary["operational_error_count"] == 0
    assert summary["terminal_results"] == summary["unresolved_forecasts"] == 1
    assert results(db)[0]["provenance"]["provider_event_id"] == "2"
    assert provider.calls == [("details", (1, 2))]


def test_multiple_recorded_start_times_reconcile_without_rewriting_forecasts(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    second = football_row(market="CORNERS_OVER_7_5")
    second["scheduled_start"] = (START + timedelta(hours=1)).isoformat()
    record(db, monkeypatch, [football_row(), second])
    with sqlite3.connect(db) as connection:
        before = connection.execute('SELECT * FROM forecast_rows').fetchall()
    provider = FootballProvider()
    for expected_new in (2, 0):
        summary = run(db, football_provider=provider)
        assert summary["errors"] == []
        assert summary["operational_error_count"] == 0
        assert summary["terminal_results"] == expected_new
        assert summary["unresolved_forecasts"] == 0
    with sqlite3.connect(db) as connection:
        assert connection.execute('SELECT * FROM forecast_rows').fetchall() == before
    assert provider.calls == [('details', (1,)), ('statistics', 1)]
    assert all(r['provenance']['actual_starts_at'] == START.isoformat() for r in results(db))


def test_multiple_recorded_start_times_do_not_block_an_unrelated_exact_result(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    second = football_row(market="CORNERS_OVER_7_5")
    second["scheduled_start"] = (START + timedelta(hours=1)).isoformat()
    record(db, monkeypatch, [football_row(), second, football_row(2)])
    provider = FootballProvider()
    summary = run(db, football_provider=provider)
    assert summary["errors"] == []
    assert summary["operational_error_count"] == 0
    assert summary["terminal_results"] == 3
    assert summary["unresolved_forecasts"] == 0
    assert {r['provenance']['provider_event_id'] for r in results(db)} == {'1', '2'}
    assert provider.calls == [("details", (1, 2)), ('statistics', 1)]


@pytest.mark.parametrize('new_start, expected_scored', [
    (START+timedelta(hours=1), 1), (START-timedelta(hours=1), 1),
    (DECISION-timedelta(minutes=1), 0),
])
def test_terminal_rescheduling_keeps_causal_decision_and_result_proof(tmp_path, monkeypatch, new_start, expected_scored):
    db = tmp_path/'evidence.db'
    record(db, monkeypatch, [football_row()])
    provider = FootballProvider()
    original = provider.details_by_fixture
    def changed(ids):
        data = original(ids)
        data[1]['fixture']['date'] = new_start.isoformat()
        return data
    provider.details_by_fixture = changed
    assert run(db, football_provider=provider)['terminal_results'] == 1
    assert results(db)[0]['provenance']['actual_starts_at'] == new_start.isoformat()
    assert evidence.build_quality_report(db, as_of=NOW)['groups'][0]['scored'] == expected_scored
    assert run(db, football_provider=provider)['terminal_results'] == 0


@pytest.mark.parametrize("mutation", ["home", "away", "provider_id", "orientation"])
def test_recorded_schedule_changes_do_not_hide_different_native_identities(tmp_path, monkeypatch, mutation):
    db = tmp_path / "evidence.db"
    second = football_row(market="CORNERS_OVER_7_5")
    second["scheduled_start"] = (START + timedelta(hours=1)).isoformat()
    if mutation == "home": second["home_id"] = 99
    if mutation == "away": second["away_id"] = 99
    if mutation == "provider_id": second["provider_event_id"] = "2"
    if mutation == "orientation": second.update(home_id=20, away_id=10)
    record(db, monkeypatch, [football_row(), second])
    before = db.read_bytes()
    provider = FootballProvider()
    summary = run(db, football_provider=provider)
    assert summary["errors"] == ["football:event_identity_ambiguous"]
    assert summary["operational_error_count"] == 1
    assert summary["terminal_results"] == 0
    assert summary["unresolved_forecasts"] == 2
    assert provider.calls == []
    assert db.read_bytes() == before


def test_finite_budget_rotates_and_missing_causal_clocks_never_trigger_provider(tmp_path, monkeypatch):
    from forecast_evidence_settlement import run_forecast_evidence_settlements
    db = tmp_path / "evidence.db"
    rows = [football_row(i) for i in range(1, 4)]
    rows.append(football_row(4)); rows[-1].pop("input_cutoff_at")
    record(db, monkeypatch, rows)
    provider = FootballProvider(status="NS")
    for step in range(3):
        summary = run_forecast_evidence_settlements(db_path=db, now=NOW+timedelta(minutes=30*step),
            football_provider=provider, max_events_per_sport=1)
        assert summary["checked_events"] == 1
    assert {call[1][0] for call in provider.calls} == {1, 2, 3}



def _recent_and_stale_events(db, monkeypatch):
    """Events 1-3 kicked off four days before event 9; all still unresolved."""
    later = START + timedelta(days=4)
    recent = football_row(9)
    recent["scheduled_start"] = later.isoformat()
    record(db, monkeypatch, [football_row(i) for i in range(1, 4)] + [recent])
    return later + timedelta(hours=3)


def test_recent_kickoffs_are_checked_before_long_unresolved_events(tmp_path, monkeypatch):
    from forecast_evidence_settlement import run_forecast_evidence_settlements
    db = tmp_path / "evidence.db"
    current = _recent_and_stale_events(db, monkeypatch)
    provider = FootballProvider(status="NS")
    for step in range(4):
        summary = run_forecast_evidence_settlements(db_path=db, now=current + timedelta(minutes=30 * step),
            football_provider=provider, max_events_per_sport=1)
        assert summary["checked_events"] == 1
        assert "football:event_budget_reached" in summary["errors"]
    assert {call[1] for call in provider.calls if call[0] == "details"} == {(9,)}


def test_long_unresolved_events_still_use_the_remaining_budget(tmp_path, monkeypatch):
    from forecast_evidence_settlement import run_forecast_evidence_settlements
    db = tmp_path / "evidence.db"
    current = _recent_and_stale_events(db, monkeypatch)
    provider = FootballProvider(status="NS")
    for step in range(3):
        run_forecast_evidence_settlements(db_path=db, now=current + timedelta(minutes=30 * step),
            football_provider=provider, max_events_per_sport=2)
    batches = [set(call[1]) for call in provider.calls if call[0] == "details"]
    assert len(batches) == 3 and all(9 in batch and len(batch) == 2 for batch in batches)
    assert set().union(*batches) == {1, 2, 3, 9}

def h2h_row(sport="tennis"):
    row = football_row()
    row.update(candidate_id=f"{sport}:55", sport=sport, event_identity=f"native-model-{sport}:55",
        provider_event_id="55", fixture_source="ESPN" if sport == "tennis" else "pandascore",
        market_key="H2H", selection="Beta", competitor_a="Alpha", competitor_b="Beta",
        selected_competitor="Beta", competitor_a_id="10", competitor_b_id="20")
    return row


def tennis_db(path, *, observed=NOW, termination="normal", winner="Beta", provider="ESPN"):
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE predictions (id INTEGER PRIMARY KEY, settled INTEGER, "
            "player_a TEXT, player_b TEXT, provider_event_id TEXT, fixture_source TEXT, "
            "actual_winner TEXT, ret_flag INTEGER, result_observed_at TEXT, termination TEXT, "
            "player_a_sets INTEGER, player_b_sets INTEGER, scheduled_start_utc TEXT)")
        connection.execute("INSERT INTO predictions VALUES (7,1,'Alpha','Beta','55',?,?,0,?,?,1,2,?)",
            (provider, winner, observed.isoformat() if observed else None, termination, START.isoformat()))


def test_tennis_native_identity_result_time_and_source_db_are_preserved(tmp_path, monkeypatch):
    db, source = tmp_path / "evidence.db", tmp_path / "tennis.db"
    record(db, monkeypatch, [h2h_row()])
    tennis_db(source)
    before = source.read_bytes()
    summary = run(db, tennis_db_path=source)
    assert summary["terminal_results"] == 1
    assert results(db)[0]["outcome"] == "WIN"
    assert results(db)[0]["provenance"]["provider_event_id"] == "55"
    assert source.read_bytes() == before


@pytest.mark.parametrize("change", ["missing_time", "future_time", "before_start", "unknown_termination", "wrong_provider"])
def test_tennis_missing_or_mismatched_real_observation_stays_unresolved(tmp_path, monkeypatch, change):
    db, source = tmp_path / "evidence.db", tmp_path / "tennis.db"
    record(db, monkeypatch, [h2h_row()])
    tennis_db(source, observed={"missing_time": None, "future_time": NOW+timedelta(seconds=1),
        "before_start": START-timedelta(seconds=1)}.get(change, NOW),
        termination="unknown" if change == "unknown_termination" else "normal",
        provider="Sofascore" if change == "wrong_provider" else "ESPN")
    assert run(db, tennis_db_path=source)["terminal_results"] == 0


def test_changed_esport_schedule_not_in_pending_budget_or_hit_rate(tmp_path, monkeypatch):
    from esports_shadow import _INVALIDATION_SCHEMA
    from sport_page_report import counts, _esports_statuses
    db, source = tmp_path / "evidence.db", tmp_path / "esports_shadow.db"
    record(db, monkeypatch, [h2h_row("esports")])
    with sqlite3.connect(source) as con:
        con.execute(_INVALIDATION_SCHEMA)
        con.execute("insert into esports_shadow_fixture_invalidations values (55,?,'kickoff')",
                    (NOW.isoformat(),))
    summary = run(db, esports_db_path=source)
    assert summary["checked_events"] == 0 and not results(db)
    assert summary["superseded_esports"] == 1
    tip = dict(fixture_source="pandascore", provider_event_id="55", tip_id="t")
    rows = [dict(sport="esports", status="UNRESOLVED", publication_id="p", tip_id="t")]
    monkeypatch.setattr("sport_page_report.read_tip_publications", lambda *a, **kw: [
        dict(publication_id="p", tips=[tip])])
    def states(asof):
        return counts(_esports_statuses(tmp_path/"runtime_state", rows, "test", START, NOW, asof))
    assert states(NOW-timedelta(seconds=1))["open"] == 1
    assert states(NOW)["superseded"] == 1 and states(NOW)["open"] == states(NOW)["decided"] == 0
    assert rows[0]["status"] == "UNRESOLVED"


def test_esports_h2h_uses_real_winner_and_exact_competitor_ids(tmp_path, monkeypatch):
    db, source = tmp_path / "evidence.db", tmp_path / "esports.db"
    record(db, monkeypatch, [h2h_row("esports")])
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE esports_shadow_predictions (match_id INTEGER PRIMARY KEY, "
            "settled INTEGER, winner_team_id INTEGER, settled_at TEXT, selected_team_id INTEGER, "
            "selection TEXT, team1 TEXT, team2 TEXT, team1_id INTEGER, team2_id INTEGER, "
            "termination TEXT, final_score1 INTEGER, final_score2 INTEGER, scheduled_at TEXT)")
        connection.execute("INSERT INTO esports_shadow_predictions VALUES "
            "(55,1,10,?,20,'Beta','Alpha','Beta',10,20,'normal',2,1,?)", (NOW.isoformat(), START.isoformat()))
    before = source.read_bytes()
    assert run(db, esports_db_path=source)["terminal_results"] == 1
    assert results(db)[0]["outcome"] == "LOSS"
    assert source.read_bytes() == before


def test_missing_evidence_database_is_not_created(tmp_path):
    path = tmp_path / "missing.db"
    assert run(path)["terminal_results"] == 0
    assert not path.exists()


def test_aliases_for_one_native_event_reuse_statistics_observation(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    first = football_row(market="CORNERS_OVER_7_5")
    second = {**football_row(market="CORNERS_OVER_8_5"), "event_identity": "football:api-football:1"}
    record(db, monkeypatch, [first, second])
    provider = FootballProvider()
    assert run(db, football_provider=provider)["terminal_results"] == 2
    assert provider.calls == [("details", (1,)), ("statistics", 1)]


def test_native_event_budget_is_not_consumed_by_internal_aliases(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    first = football_row(market="CORNERS_OVER_7_5")
    second = {**football_row(market="CORNERS_OVER_8_5"), "event_identity": "football:api-football:1"}
    record(db, monkeypatch, [first, second])
    assert run(db, football_provider=FootballProvider(), max_events_per_sport=1)["terminal_results"] == 2


@pytest.mark.parametrize("mutation", ["teams_list", "team_list", "float_fixture", "bool_team", "duplicate_stat"])
def test_malformed_football_payload_does_not_crash_or_score(tmp_path, monkeypatch, mutation):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(market="CORNERS_OVER_7_5")])
    provider = FootballProvider()
    original = provider.details_by_fixture
    def details(ids):
        data = original(ids)
        if mutation == "teams_list": data[1]["teams"] = ["bad"]
        if mutation == "team_list": data[1]["teams"]["home"] = ["bad"]
        if mutation == "float_fixture": data[1]["fixture"]["id"] = 1.0
        if mutation == "bool_team": data[1]["teams"]["home"]["id"] = True
        return data
    provider.details_by_fixture = details
    stats = provider.statistics_by_fixture
    def statistics(fixture_id):
        data = stats(fixture_id)
        if mutation == "duplicate_stat":
            data[0]["statistics"].append({"type": "Corner Kicks", "value": 10})
        return data
    provider.statistics_by_fixture = statistics
    summary = run(db, football_provider=provider)
    assert summary["terminal_results"] == 0
    assert summary["operational_error_count"] == 1


def test_football_source_failure_is_reported_without_fabricated_outcome(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row()])
    class Failing:
        def details_by_fixture(self, _ids):
            raise RuntimeError("token=private-provider-message")
    summary = run(db, football_provider=Failing())
    assert summary["terminal_results"] == 0
    assert summary["unresolved_forecasts"] == 1
    assert "football:result_source_failed" in summary["errors"]
    assert "private-provider-message" not in json.dumps(summary)
    assert summary["operational_error_count"] == 1


def test_conflicting_tennis_result_revisions_never_choose_a_convenient_winner(tmp_path, monkeypatch):
    db, source = tmp_path / "evidence.db", tmp_path / "tennis.db"
    record(db, monkeypatch, [h2h_row()])
    tennis_db(source)
    with sqlite3.connect(source) as connection:
        connection.execute("INSERT INTO predictions SELECT 8,settled,player_a,player_b,provider_event_id,"
            "fixture_source,'Alpha',ret_flag,result_observed_at,termination,2,1,scheduled_start_utc "
            "FROM predictions WHERE id=7")
    summary = run(db, tennis_db_path=source)
    assert summary["terminal_results"] == 0
    assert summary["operational_error_count"] == 1


def test_tennis_walkover_is_explicit_void_not_a_loss(tmp_path, monkeypatch):
    db, source = tmp_path / "evidence.db", tmp_path / "tennis.db"
    record(db, monkeypatch, [h2h_row()])
    tennis_db(source, termination="walkover", winner=None)
    with sqlite3.connect(source) as connection:
        connection.execute("UPDATE predictions SET player_a_sets=NULL,player_b_sets=NULL")
    assert run(db, tennis_db_path=source)["terminal_results"] == 1
    assert results(db)[0]["outcome"] == "VOID"
    assert evidence.build_quality_report(db, as_of=NOW)["groups"][0]["scored"] == 0


def test_source_update_during_native_read_cannot_be_bound_to_old_payload_hash(tmp_path, monkeypatch):
    import forecast_evidence_settlement as settlement
    db, source = tmp_path / "evidence.db", tmp_path / "tennis.db"
    record(db, monkeypatch, [h2h_row()])
    tennis_db(source)
    original = settlement.tennis_result_loader
    def changed_loader(path):
        loader = original(path)
        def load(requests, now):
            answer = loader(requests, now)
            with sqlite3.connect(path) as connection:
                connection.execute("UPDATE predictions SET actual_winner='Alpha',player_a_sets=2,player_b_sets=1")
            return answer
        return load
    monkeypatch.setattr(settlement, "tennis_result_loader", changed_loader)
    assert run(db, tennis_db_path=source)["terminal_results"] == 0


def test_expected_result_coverage_is_not_an_operational_failure(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row(1), football_row(2)])
    unconfigured = run(db)
    assert unconfigured["errors"] == ["football:result_source_unconfigured"]
    assert unconfigured["operational_error_count"] == 0
    bounded = run(db, football_provider=FootballProvider(status="NS"), max_events_per_sport=1)
    assert "football:event_budget_reached" in bounded["errors"]
    assert bounded["unresolved_forecasts"] == 2
    assert bounded["operational_error_count"] == 0


def test_wrong_provider_result_identity_is_an_operational_failure(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row()])
    provider = FootballProvider()
    original = provider.details_by_fixture
    def wrong(ids):
        result = original(ids)
        result[1]["fixture"]["id"] = 123
        return result
    provider.details_by_fixture = wrong
    summary = run(db, football_provider=provider)
    assert summary["terminal_results"] == 0
    assert summary["errors"] == ["football:result_identity_mismatch"]
    assert summary["operational_error_count"] == 1


def test_native_database_corruption_is_not_reported_as_normal_coverage(tmp_path, monkeypatch):
    db, source = tmp_path / "evidence.db", tmp_path / "tennis.db"
    record(db, monkeypatch, [h2h_row()])
    missing = run(db, tennis_db_path=source)
    assert missing["operational_error_count"] == 0
    source.write_bytes(b"not a SQLite database")
    corrupted = run(db, tennis_db_path=source)
    assert "tennis:native_result_unavailable" in corrupted["errors"]
    assert corrupted["operational_error_count"] == 1
    assert corrupted["unresolved_forecasts"] == 1


def test_evidence_write_failure_is_counted_without_claiming_a_result(tmp_path, monkeypatch):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row()])
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("write failure")
    monkeypatch.setattr(evidence, "append_result", broken)
    summary = run(db, football_provider=FootballProvider())
    assert summary["terminal_results"] == 0
    assert summary["unresolved_forecasts"] == 1
    assert summary["operational_error_count"] == 1


@pytest.mark.parametrize("kind,expected", [("no_observation", 0), ("batch_shape", 1), ("event_shape", 1), ("missing_status", 1)])
def test_absent_provider_observation_is_distinct_from_corrupt_result_payload(tmp_path, monkeypatch, kind, expected):
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [football_row()])
    provider = FootballProvider()
    original = provider.details_by_fixture
    def details(ids):
        if kind == "no_observation": return None
        if kind == "batch_shape": return ["invalid batch"]
        if kind == "event_shape": return {1: "invalid event"}
        answer = original(ids)
        answer[1]["fixture"].pop("status")
        return answer
    provider.details_by_fixture = details
    summary = run(db, football_provider=provider)
    assert summary["terminal_results"] == 0
    assert summary["operational_error_count"] == expected
