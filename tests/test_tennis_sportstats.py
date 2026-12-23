"""No real network: exercise the regular scan and its native result join."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json

import pytest
import requests

from scripts import tennis_daily as daily


DAY = "2026-12-19"
START = "2026-12-18T23:45:00Z"
NOW = datetime(2026, 12, 20, 1, tzinfo=timezone.utc)


def event(**edits):
    return dict({
        "sport": "tennis", "tour": "atp", "discipline": "singles", "stage": "main",
        "category_name": "Basel", "category_id": 24, "match_id": 789, "id": 654,
        "status": "NS", "status_code": "scheduled", "surface": "hard (indoor)",
        "start_at": START, "competitor1": {"id": 10, "name": "Player Alpha"},
        "competitor2": {"id": 20, "name": "Player Beta"},
    }, **edits)


@contextmanager
def regular(monkeypatch, matches, *, enabled=True, failure=None, more=False):
    def get(url, **options):
        response = requests.Response()
        response.status_code = 403
        response._content_consumed = True
        if url.startswith("https://api.sportstatsapi.com/"):
            assert enabled
            assert options["allow_redirects"] is False
            assert "Authorization" in options["headers"]
            assert "?" not in url
            response.status_code = failure or 200
            if isinstance(matches, dict):
                rows = matches[options["params"]["tour"]]
            else:
                rows = matches if options["params"]["tour"] == "atp" else []
            response._content = json.dumps({"success": True, "data": rows,
                                            "meta": {"has_more": more}}).encode()
        return response

    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "0")
    monkeypatch.setattr("config_loader.load_sportstatsapi_key", lambda: "offline" if enabled else None,
                        raising=False)
    monkeypatch.setattr(daily.requests, "get", get)
    monkeypatch.setattr(daily, "_refresh_now", lambda: NOW)
    token = daily._DAILY_SOURCES.set(daily._DailySources())
    try:
        yield
    finally:
        daily._DAILY_SOURCES.reset(token)


def test_three_denials_use_only_dated_singles_in_zurich_and_native_identity(monkeypatch):
    from wettfinder_automation import _signal_event_identity
    from riskobet_domain import stable_event_key
    rows = [event(), event(match_id=790, start_at="2026-12-19T23:15:00Z")]
    with regular(monkeypatch, rows):
        matches = daily.fetch_fixtures(DAY)
    assert len(matches) == 1
    fx = matches[0]
    assert (fx["provider_event_id"], fx["fixture_source"]) == ("789", "SportStatsAPI")
    assert (fx["surface"], fx["indoor"], fx["tour"]) == ("Hard", True, "ATP")
    assert fx["match_date"] == DAY
    assert fx["sportstats_players_v1"] == ["10", "20"]
    assert _signal_event_identity("Tennis", "key", "Player Alpha", "Player Beta", NOW,
        fixture_source="SportStatsAPI", provider_event_id="789") == stable_event_key("tennis", "sportstatsapi", "789")


@pytest.mark.parametrize("change", [
    {"start_at": None}, {"start_at": "2026-12-19T12:00:00"},
    {"match_id": True}, {"tour": "itf men"}, {"discipline": "doubles"},
    {"stage": None}, {"surface": "unknown"}, {"status": None}, {"status": "mystery"},
    {"competitor2": {"id": 10, "name": "Player Alpha"}},
])
def test_bad_scheduled_match_is_not_a_successful_empty_day(monkeypatch, change):
    with regular(monkeypatch, [event(**change)]), pytest.raises(daily.ProviderFetchError) as failure:
        daily.fetch_fixtures(DAY)
    assert not failure.value.fixtures
    assert "SportStatsAPI" in str(failure.value)


@pytest.mark.parametrize("options", [{"failure": 403}, {"more": True}, {"enabled": False}])
def test_unavailable_or_incomplete_replacement_does_not_hide_the_original_failure(monkeypatch, options):
    with regular(monkeypatch, [event()], **options), pytest.raises(daily.ProviderFetchError) as failure:
        run = daily._DAILY_SOURCES.get()
        daily.fetch_fixtures(DAY)
    assert run.counts["fixtures:SportStatsAPI:not_configured"] == int(options.get("enabled") is False)
    assert not failure.value.fixtures
    assert "ESPN atp: HTTP 403" in str(failure.value)
    assert "offline" not in str(failure.value)


def test_large_response_is_rejected_before_json_decode(monkeypatch):
    with regular(monkeypatch, [event(ignored="x" * (1024 * 1024))]):
        with pytest.raises(daily.ProviderFetchError, match="too large"):
            daily.fetch_fixtures(DAY)


def test_private_scoreboards_obey_minute_and_run_limits(monkeypatch):
    import time
    tick = [0.]
    with regular(monkeypatch, []):
        monkeypatch.setattr(time, "monotonic", lambda: tick[0])
        monkeypatch.setattr(time, "sleep", lambda delta: tick.__setitem__(0, tick[0] + delta))
        run = daily._DAILY_SOURCES.get()
        times = []
        for _ in range(12):
            assert daily._private_matches(run, DAY, "ATP", results=True) == []
            times.append(tick[0])
        assert all(times[i + 5] - t >= 60 for i, t in enumerate(times[:-5]))
        with pytest.raises(daily.ProviderFetchError, match="deferred"):
            daily._private_matches(run, DAY, "ATP", results=True)


def test_failure_of_one_tour_keeps_other_observed_tour_with_incomplete_status(monkeypatch):
    observed = []
    data = {"atp": [event(surface=None)], "wta": [event(tour="wta", match_id=800)]}
    with regular(monkeypatch, data), pytest.raises(daily.ProviderFetchError) as failure:
        daily.fetch_fixtures(DAY, observe_status=lambda **kw: observed.append(kw))
    assert [fx["provider_event_id"] for fx in failure.value.fixtures] == ["800"]
    assert [row["provider_event_id"] for row in observed] == ["800"]


def test_only_same_tour_players_time_and_completed_score_may_settle(monkeypatch):
    finished = event(status="Finished", status_code="final")
    finished["competitor1"].update(sets_won=2, winner=True)
    finished["competitor2"].update(sets_won=1, winner=False)
    row = dict(id=1, match_date=DAY, scheduled_start_utc=START, player_a="Player Beta", player_b="Player Alpha",
               fixture_source="SportStatsAPI", provider_event_id="789", tour="ATP", best_of=3,
               sportstats_players_v1=["20", "10"])
    pending = [row, dict(row, id=2, scheduled_start_utc="2026-12-19T05:00:00Z"),
               dict(row, id=3, player_b="Player Gamma"), dict(row, id=4, tour="WTA"),
               dict(row, id=5, player_b="Patrick Alpha"), dict(row, id=6, sportstats_players_v1=["20", "50"]),
               dict(row, id=7, sportstats_players_v1=["10", "20"]), dict(row, id=8, sportstats_players_v1=None)]
    settled = []
    monkeypatch.setattr(daily.shadow, "recover_open_side_settlements", lambda: 0)
    monkeypatch.setattr(daily.shadow, "pending_predictions", lambda: pending)
    monkeypatch.setattr(daily.shadow, "settle", lambda i, w, **kw: settled.append(
        (i, w, kw["player_a_sets"], kw["player_b_sets"])))
    with regular(monkeypatch, [finished]):
        assert daily.auto_settle_completed("2026-12-20") == 1
    assert settled == [(1, "Player Alpha", 1, 2)]
    with regular(monkeypatch, [dict(finished, status="Retired", status_code="retired")]):
        assert daily.auto_settle_completed("2026-12-20") == 0


def test_native_ids_are_frozen_with_initial_revision_and_cannot_change(tmp_path, monkeypatch):
    from tests.test_tennis_prediction_revisions import prediction, NOW as at, START as starts
    from datetime import timedelta
    monkeypatch.setattr(daily.shadow, "DB_PATH", tmp_path / "tennis.db")
    pred = prediction()
    pred.context_evidence["sportstats_players_v1"] = ["p10", "p20"]
    def store(when):
        return daily.shadow.store_prediction("2030-01-02", "ATP", "Test Open", pred,
            provider_event_id="m123", fixture_source="SportStatsAPI",
            scheduled_start_utc=starts.isoformat(), modeled_at=when)
    assert store(at) > 0
    assert daily.shadow.pending_predictions()[0]["sportstats_players_v1"] == ["p10", "p20"]
    pred.context_evidence["sportstats_players_v1"] = ["p10", "p30"]
    with pytest.raises(daily.shadow.FixtureIdentityConflict):
        store(at + timedelta(minutes=20))


def test_source_survives_publication_and_never_takes_an_espn_result(tmp_path, monkeypatch):
    from tests.test_forecast_evidence_settlement import h2h_row, record, tennis_db, run, results
    from riskobet_domain import stable_event_key
    from tip_publication import compact_signal_row
    row = dict(h2h_row(), fixture_source="SportStatsAPI")
    row.pop("event_identity")
    key = stable_event_key("tennis", "sportstatsapi", "55")
    assert compact_signal_row(row)["event_key"] == key
    row.update(event_identity=key)
    db = tmp_path / "evidence.db"
    record(db, monkeypatch, [row])
    espn, native = tmp_path / "espn.db", tmp_path / "native.db"
    tennis_db(espn, provider="ESPN")
    tennis_db(native, provider="SportStatsAPI")
    assert run(db, tennis_db_path=espn)["terminal_results"] == 0
    assert run(db, tennis_db_path=native)["terminal_results"] == 1
    assert results(db)[0]["outcome"] == "WIN"


def test_only_private_use_with_visible_attribution(monkeypatch):
    from config_loader import load_sportstatsapi_key
    from legal_notice import footer_html
    monkeypatch.setenv("SPORTSTATSAPI_KEY", "offline")
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "1")
    assert load_sportstatsapi_key() is None
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "0")
    assert load_sportstatsapi_key() is not None
    assert 'href="https://sportstatsapi.com/"' in footer_html({}, "personal_explicit")
    assert "Data: SportStatsAPI" in footer_html({}, "personal_explicit")


def test_valid_next_day_event_does_not_drop_its_source(tmp_path, monkeypatch):
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "0")
    monkeypatch.setenv("SPORTSTATSAPI_KEY", "offline")
    from tests.test_wettfinder_tennis_next_day import _run, _saved_prediction
    saved = dict(_saved_prediction(17), fixture_source="SportStatsAPI")
    _, doc, *_ = _run(tmp_path, monkeypatch, [saved])
    assert doc["tennis_next_day"]["candidates"][0]["fixture_source"] == "SportStatsAPI"


def test_provider_codes_instead_of_numeric_ids_are_preserved_without_relabelling(monkeypatch):
    match = event(code="mza0u", competitor1={"code": "p3box", "name": "A. Zverev"},
                  competitor2={"code": "p3bte", "name": "C. Alcaraz"})
    del match["match_id"], match["id"]
    with regular(monkeypatch, [match]):
        fx, = daily.fetch_fixtures(DAY)
    assert fx["provider_event_id"] == "mza0u"


def test_code_only_next_day_record_is_accepted_for_sportstats_only(tmp_path, monkeypatch):
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "0")
    monkeypatch.setenv("SPORTSTATSAPI_KEY", "offline")
    from tests.test_wettfinder_tennis_next_day import _run, _saved_prediction
    saved = dict(_saved_prediction(18, provider_event_id="mza0u"), fixture_source="SportStatsAPI")
    _, doc, *_ = _run(tmp_path, monkeypatch, [saved])
    assert doc["tennis_next_day"]["candidates"][0]["provider_event_id"] == "mza0u"


@pytest.mark.parametrize("switch", ["customer", "no_key"])
def test_private_source_is_not_visible_after_access_change(tmp_path, monkeypatch, switch):
    from tests.test_wettfinder_tennis_next_day import _run, _saved_prediction, TODAY, NOW as now
    from tennis.fixture_availability import current_native_forecasts
    from ev_signal_sources import automated_wettfinder_snapshot
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "0")
    monkeypatch.setenv("SPORTSTATSAPI_KEY", "offline")
    rows = [dict(_saved_prediction(17, day=TODAY, probability=.61), fixture_source="SportStatsAPI"),
            dict(_saved_prediction(18), fixture_source="SportStatsAPI"), _saved_prediction(19)]
    path, doc, *_ = _run(tmp_path, monkeypatch, rows)
    snapshot = automated_wettfinder_snapshot(path, now=now)
    assert len(snapshot.tennis_previews) == 2
    assert any(s.fixture_source == "SportStatsAPI" for s in snapshot.forecasts)
    if switch == "customer":
        monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "1")
    else:
        monkeypatch.delenv("SPORTSTATSAPI_KEY")
    snapshot = automated_wettfinder_snapshot(path, now=now)
    assert [s.fixture_source for s in snapshot.tennis_previews] == ["ESPN"]
    assert not any(s.fixture_source == "SportStatsAPI" for s in (*snapshot.forecasts, *snapshot.signals))
    assert current_native_forecasts(rows, as_of=now) == [rows[2]]


def test_private_provider_rows_not_in_anonymous_risk_export_or_public_history(tmp_path, monkeypatch):
    import tennis_tab
    from riskobet_candidates import adapt_tennis_shadow
    from tests.test_tennis_prediction_revisions import prediction, NOW as at, START as starts
    path = tmp_path / "tennis.db"
    monkeypatch.setattr(daily.shadow, "DB_PATH", path)
    monkeypatch.setattr(tennis_tab, "DB_PATH", path)
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "0")
    monkeypatch.setenv("SPORTSTATSAPI_KEY", "offline")
    pred = prediction()
    pred.context_evidence["sportstats_players_v1"] = ["p10", "p20"]
    daily.shadow.store_prediction("2030-01-02", "ATP", "Test Open", pred,
        provider_event_id="m123", fixture_source="SportStatsAPI",
        scheduled_start_utc=starts.isoformat(), modeled_at=at)
    assert len(tennis_tab._load_predictions()) == 1
    assert adapt_tennis_shadow(path, as_of=at) == ()
    monkeypatch.setenv("BETBOY_CUSTOMER_ACCESS_REQUIRED", "1")
    assert not tennis_tab._load_predictions()


def test_verified_set_score_recovery_recognizes_its_own_native_source():
    row = dict(fixture_source="SportStatsAPI", provider_event_id="789", best_of=3,
               scheduled_start_utc=START, result_observed_at=NOW.isoformat(),
               player_a="Player Alpha", player_b="Player Beta", created_utc=NOW.timestamp()-110000,
               side_created_utc=NOW.timestamp()-100000, termination="normal", actual_winner="Player Alpha",
               ret_flag=0, ret_set=None, player_a_sets=2, player_b_sets=1)
    assert daily.shadow._read_set_result_from_parent(row, as_of=NOW) == "2:1"
