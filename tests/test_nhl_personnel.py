"""Operator attestation from an official pregame report, never an NHL HTTP receipt."""
from datetime import timedelta

import pytest

from test_nhl_capture import NOW, body, event


@pytest.fixture
def prepared(tmp_path, request):
    from context_sources.nhl import append_nhl_boxscore_batch
    path = tmp_path/"context.db"
    past, future = body(33, completed=True), body(45)
    if getattr(request, "param", "") == "full":
        from test_nhl_comparison import complete_skater_sample
        complete_skater_sample(past)
    future.update(startTimeUTC=(NOW+timedelta(minutes=20)).isoformat(), neutralSite=False)
    append_nhl_boxscore_batch(path, tuple((r, r["id"], NOW-timedelta(minutes=3))
                              for r in (past, future)), max_new_payload_bytes=1_000_000)
    notice = dict(game_id=future["id"], start=future["startTimeUTC"], neutral_site=False,
                  official_url="https://www.nhl.com/news/test-fixture", verified=True,
                  home=dict(team_id=13, confirmed_goalie=None, available=None, out=[]),
                  away=dict(team_id=16, confirmed_goalie=8481519, available=[8476473], out=[8477987]))
    return path, event(future), event(past, completed=True), notice


@pytest.mark.parametrize("prepared", ["full"], indirect=True)
def test_receive_before_game_and_see_it_only_after_ingestion(prepared):
    from nhl_personnel import ingest
    from nhl_comparison import _receipts, measure
    path, target, past, notice = prepared
    notice["away"]["out"].extend(range(100, 116, 2))
    notice["away"]["available"].extend(range(101, 116, 2))
    assert ingest(path, notice, NOW)["stored"] == 2
    assert measure(path, target, [past], NOW)["away"]["out_share"] is None
    cutoff = NOW+timedelta(seconds=1)
    facts = measure(path, target, [past], cutoff)
    assert facts["away"]["out_share"] == pytest.approx(960/2073)
    assert facts["away"]["starter_save_rate"] == pytest.approx(34/37)
    assert facts["home"]["out_share"] is None
    assert facts["home"]["starter_save_rate"] is None
    records = _receipts(path, [str(notice["game_id"])], cutoff)[str(notice["game_id"])]
    for row in records[:2]:
        assert row["publication_proof"]["official_url"] == notice["official_url"]
        assert row["published_at"] is None
    notice["away"].update(confirmed_goalie=None, available=None, out=[])
    ingest(path, notice, cutoff)
    revised = measure(path, target, [past], cutoff+timedelta(seconds=1))
    assert revised["away"]["starter_save_rate"] is revised["away"]["out_share"] is None


@pytest.mark.parametrize("change", [
    {"game_id": 2026020033}, {"game_id": 2026020044}, {"verified": False},
    {"start": (NOW+timedelta(minutes=21)).isoformat()}, {"neutral_site": True},
    {"official_url": "https://www.nhl.com.example.org/news/item"},
    {"price": 1.5}, {"observed_at": "2026-10-01"}, {"late": True},
    {"away": {"team_id": 13}}, {"away": {"out": [8481519]}}, {"away": {"out": [8476473]}},
    {"away": {"confirmed_goalie": True}}, {"away": {"out": [0]}},
    {"home": {"confirmed_goalie": 8477987}}, {"home": {"confirmed_goalie": 8476473}}
])
def test_wrong_or_late_confirmation_is_atomic(prepared, change):
    from nhl_personnel import ingest
    from nhl_comparison import _receipts
    path, _, _, notice = prepared
    when = NOW
    if "away" in change:
        notice["away"].update(change["away"])
    elif "home" in change:
        notice["home"].update(change["home"])
    elif "late" in change:
        when += timedelta(minutes=20)
    else:
        notice.update(change)
    with pytest.raises(ValueError):
        ingest(path, notice, when)
    assert len(_receipts(path, ["2026020045"], NOW+timedelta(hours=1))["2026020045"]) == 1


def test_operator_entry_uses_server_clock_and_rejects_duplicate_fields(prepared, monkeypatch):
    import json
    from io import StringIO
    import nhl_personnel
    path, _, _, notice = prepared
    monkeypatch.setattr("runtime_paths.CONTEXT_MODEL_DB_PATH", path)
    monkeypatch.setattr("wettfinder_automation.STATE_PATH", path.with_name("wettfinder_latest.json"))
    monkeypatch.setattr(nhl_personnel, "_now", lambda: NOW)
    monkeypatch.setattr("sys.stdin", StringIO('{"verified":false,'+json.dumps(notice)[1:]))
    with pytest.raises(ValueError):
        nhl_personnel.main()
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps(notice)))
    assert nhl_personnel.main() == 0


def test_partial_box_is_not_a_team_denominator(prepared):
    from nhl_personnel import ingest
    from nhl_comparison import measure
    path, target, past, notice = prepared
    ingest(path, notice, NOW)
    facts = measure(path, target, [past], NOW+timedelta(seconds=1))
    assert facts["away"]["out_share"] is None


def test_operator_uses_same_configured_database_as_daily_owner(prepared, monkeypatch):
    from io import StringIO
    import json
    import nhl_personnel
    import runtime_paths
    path, _, _, notice = prepared
    monkeypatch.setattr(runtime_paths, "CONTEXT_MODEL_DB_PATH", path)
    monkeypatch.setattr("wettfinder_automation.STATE_PATH", path.with_name("wettfinder_latest.json"))
    monkeypatch.setattr(nhl_personnel, "_now", lambda: NOW)
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps(notice)))
    assert nhl_personnel.main() == 0
