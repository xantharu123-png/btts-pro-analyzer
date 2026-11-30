from datetime import timedelta
import json
import sqlite3

import pytest

from live_market_comparison import catalog_sides, market_open
from test_live_tip_ledger import NOW, Provider, fixture, goal, record, settle, stats


START = NOW - timedelta(minutes=70)
SNAPSHOT = NOW - timedelta(seconds=30)


def _pairs(home=1, away=0):
    return [(market, side, .6, .7) for market, sides in catalog_sides().items() for side in sides
            if market_open(market, side, home, away)]


def _record(db, **changes):
    from live_pressure_study import record_live_pressure_pair

    fields = dict(fixture_id=123, home_id=10, away_id=20, scheduled_start=START, snapshot_at=SNAPSHOT,
                  minute=61, phase="2H", home_goals=1, away_goals=0, pairs=_pairs(), now=NOW)
    return record_live_pressure_pair(db_path=db, **(fields | changes))


def _end(**kw):
    frozen = fixture(**kw)
    frozen["fixture"].update(date=START.isoformat(), timestamp=int(START.timestamp()))
    return frozen


def _report(db, **kw):
    from live_pressure_study import live_pressure_study_report

    return live_pressure_study_report(db_path=db, **kw)


def test_first_comparable_window_is_frozen_and_no_research_queue(tmp_path):
    db = tmp_path / "live.db"
    assert _report(db)["overall"]["windows"] == 0
    assert not db.exists()
    assert _record(db)
    assert not _record(db, minute=63, pairs=[(m, s, .2, .8) for m, s, _, _ in _pairs()],
                       snapshot_at=SNAPSHOT + timedelta(seconds=10))
    assert _record(db, minute=76, snapshot_at=SNAPSHOT + timedelta(minutes=16), now=NOW + timedelta(minutes=16))
    assert not _record(db, minute=31, phase="1H", snapshot_at=SNAPSHOT - timedelta(minutes=31),
                       now=NOW - timedelta(minutes=31))
    with pytest.raises(ValueError, match="identity"):
        _record(db, home_id=11)
    api = Provider({123: _end()})
    assert settle(db, api)["fixtures_checked"] == 0
    assert api.calls == []
    report = _report(db)
    assert report["overall"]["windows"] == 2 and report["overall"]["games"] == 1
    assert report["overall"]["open"] == 2 * len(_pairs())
    assert report["overall"]["decided"] == 0
    assert stats(db)["btts"]["open"] == 0


@pytest.mark.parametrize("changes", [
    {"pairs": _pairs()[:-1]}, {"pairs": _pairs() + _pairs()[:1]},
    {"pairs": [(m, s, float("nan"), .2) for m, s, _, _ in _pairs()]},
    {"minute": 14}, {"minute": 90}, {"minute": 46, "phase": "1H"}, {"phase": "HT", "minute": 45},
    {"scheduled_start": START.replace(tzinfo=None)}, {"scheduled_start": SNAPSHOT},
    {"snapshot_at": NOW + timedelta(seconds=1)}, {"snapshot_at": NOW - timedelta(minutes=3)},
    {"home_id": True}, {"home_id": 20}, {"home_goals": 2},
])
def test_invalid_frozen_observations_never_touch_ledger(tmp_path, changes):
    db = tmp_path / "live.db"
    with pytest.raises(ValueError):
        _record(db, **changes)
    assert not db.exists()


def test_cap_is_a_stop_not_deletion(tmp_path, monkeypatch):
    import live_pressure_study as study

    db = tmp_path / "live.db"
    monkeypatch.setattr(study, "MAX_WINDOWS", 1)
    assert _record(db)
    assert not _record(db, fixture_id=124)
    assert _report(db)["overall"]["windows"] == 1


def test_earliest_full_catalogue_preserves_precise_probabilities_within_disk_bound(tmp_path):
    db = tmp_path / "live.db"
    tiny = 1.2345678901234567e-300
    pairs = [(m, s, tiny, tiny) for m, s, _, _ in _pairs(0, 0)]
    assert _record(db, minute=15, phase="1H", home_goals=0, away_goals=0, pairs=pairs,
                   scheduled_start=SNAPSHOT - timedelta(minutes=15))
    with sqlite3.connect(db) as conn:
        (raw,) = conn.execute("SELECT pairs_json FROM live_pressure_windows").fetchone()
    assert 0 < len(raw) <= 4096
    assert len(json.loads(raw)) == len(pairs)
    assert all((base, recent) == (tiny, tiny) for _, _, base, recent in json.loads(raw))


def test_existing_public_fixtures_settle_both_models_with_no_new_requests(tmp_path):
    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "btts", "yes")
    api = Provider({123: _end()})
    assert settle(db, api)["settled"] == 1
    assert api.calls == [("fixtures", {"id": 123})]
    report = _report(db)
    assert report["overall"]["games"] == report["overall"]["scored_games"] == 1
    assert report["overall"]["unscored"] == 6  # Next goal, team scores twice, next scorer three ways.
    assert report["overall"]["open"] == 0
    row = report["by_market"]["btts"]
    assert row["decided"] == 1
    assert row["baseline_brier"] == pytest.approx(.16)
    assert row["recent_brier"] == pytest.approx(.09)
    assert row["brier_delta_recent_minus_baseline"] == pytest.approx(-.07)
    assert row["brier_delta_fixture_ci95"] is None
    assert _report(db, as_of=NOW)["overall"]["open"] == len(_pairs())
    assert settle(db, api)["fixtures_checked"] == 0
    assert _report(db) == report


def test_research_result_is_visible_from_terminal_receipt_not_queue_start(tmp_path, monkeypatch):
    import live_tip_ledger as ledger

    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "team_scores", "away")
    queued_at = NOW + timedelta(minutes=8)
    captured_during_io = NOW + timedelta(minutes=16)
    terminal_received = NOW + timedelta(minutes=30)

    class LaterProvider(Provider):
        def _request(self, endpoint, params):
            if endpoint == "fixtures":
                assert _record(db, minute=76, snapshot_at=SNAPSHOT + timedelta(minutes=16), now=captured_during_io)
            return super()._request(endpoint, params)

    api = LaterProvider({123: _end()}, {"response": [goal(10, 15), goal(20, 83)]})
    times = iter([(queued_at, []), (terminal_received, ["fixtures", "fixtures/events"])])

    def clock(override):
        assert override is None
        clock_at, calls = next(times)
        assert [endpoint for endpoint, _ in api.calls] == calls
        return clock_at

    monkeypatch.setattr(ledger, "_now", clock)
    assert ledger.settle_displayed_live_tips(api, db_path=db, sleep_seconds=0)["settled"] == 1
    assert _report(db, as_of=queued_at + timedelta(seconds=1))["overall"]["decided"] == 0
    completed = _report(db, as_of=terminal_received)["overall"]
    assert completed["decided"] == len(_pairs())
    assert completed["open"] == len(_pairs())  # The new window was not in this check's starting cohort.
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT settled_at FROM live_tips").fetchone()[0] == queued_at.isoformat()
        assert conn.execute("SELECT settled_at FROM live_pressure_windows ORDER BY bucket").fetchall() == [
            (terminal_received.isoformat(),), (None,),
        ]


@pytest.mark.parametrize("change", ["missing", "naive", "different", "different_timestamp", "boolean_timestamp"])
def test_exact_native_kickoff_is_required_only_for_study(tmp_path, change):
    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "btts", "yes")
    end = _end()
    native = end["fixture"]
    if change == "missing":
        native.pop("date")
    elif change == "naive":
        native["date"] = START.replace(tzinfo=None).isoformat()
    elif change == "different":
        native["date"] = (START + timedelta(minutes=1)).isoformat()
        native.pop("timestamp")
    elif change == "different_timestamp":
        native["timestamp"] += 1
    else:
        native["timestamp"] = True
    api = Provider({123: end})
    assert settle(db, api)["settled"] == 1
    assert _report(db)["overall"]["open"] == len(_pairs())


def test_verified_regulation_timeline_is_reused_only_if_fetched_for_public_tip(tmp_path):
    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "team_scores", "away")
    api = Provider({123: _end(status="PEN", goals=(2, 1))},
                   {"response": [goal(10, 16), goal(20, 90, 4), goal(10, 100)]})
    assert settle(db, api)["settled"] == 1
    assert api.calls == [("fixtures", {"id": 123}), ("fixtures/events", {"fixture": 123})]
    report = _report(db)
    assert report["by_market"]["team_scores"]["decided"] == 2
    assert report["overall"]["decided"] == len(_pairs())
    assert report["overall"]["unscored"] == 0


def test_terminal_void_is_not_a_brier_loss(tmp_path):
    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "btts", "yes")
    api = Provider({123: _end(status="ABD", fulltime=(None, None))})
    assert settle(db, api)["void"] == 1
    report = _report(db)
    assert report["overall"]["void"] == len(_pairs())
    assert report["overall"]["baseline_brier"] is None


def test_corrupt_optional_study_can_not_block_public_settlement(tmp_path):
    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "btts", "yes")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE live_pressure_windows SET pairs_json='null'")
    assert settle(db, Provider({123: _end()}))["settled"] == 1
    assert stats(db)["btts"]["won"] == 1
    assert _report(db)["invalid_windows"] == 1


def test_report_does_not_score_a_verdict_contradicted_by_saved_regulation_score(tmp_path):
    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "btts", "yes")
    assert settle(db, Provider({123: _end()}))["settled"] == 1
    with sqlite3.connect(db) as conn:
        raw_pairs, raw_verdicts = conn.execute("SELECT pairs_json,verdicts_json FROM live_pressure_windows").fetchone()
        pairs, verdicts = json.loads(raw_pairs), json.loads(raw_verdicts)
        idx = next(i for i, row in enumerate(pairs) if row[:2] == ["btts", "yes"])
        assert verdicts[idx] == "won"
        verdicts[idx] = "lost"
        conn.execute("UPDATE live_pressure_windows SET verdicts_json=?", (json.dumps(verdicts),))
    report = _report(db)
    assert report["overall"]["decided"] == 0 and report["invalid_windows"] == 1


def test_unexpected_optional_settlement_error_leaves_public_commit_intact(tmp_path, monkeypatch):
    import live_pressure_study as study

    db = tmp_path / "live.db"
    assert _record(db)
    assert record(db, "btts", "yes")

    def failed(*a, **kw):
        raise RuntimeError("broken research path")

    monkeypatch.setattr(study, "settle_live_pressure_pairs", failed)
    assert settle(db, Provider({123: _end()}))["settled"] == 1
    assert stats(db)["btts"]["won"] == 1
    assert _report(db)["overall"]["open"] == len(_pairs())


def test_ci_and_losses_weight_each_fixture_once_not_each_window(tmp_path, monkeypatch):
    import live_pressure_study as study

    db = tmp_path / "live.db"
    monkeypatch.setattr(study, "MIN_INTERVAL_GAMES", 2)
    assert _record(db)
    assert _record(db, minute=76, snapshot_at=SNAPSHOT + timedelta(minutes=16), now=NOW + timedelta(minutes=16))
    assert _record(db, fixture_id=124, pairs=[(m, s, .8, .4) for m, s, _, _ in _pairs()])
    assert record(db, "btts", "yes")
    assert record(db, "btts", "yes", fixture_id=124)
    api = Provider({123: _end(), 124: _end(fulltime=(1, 0), fixture_id=124)})
    assert settle(db, api)["settled"] == 2
    result = _report(db)["by_market"]["btts"]
    assert (result["games"], result["windows"], result["decided"]) == (2, 3, 3)
    assert result["baseline_brier"] == pytest.approx((.16 + .64) / 2)
    assert result["recent_brier"] == pytest.approx((.09 + .16) / 2)
    low, high = result["brier_delta_fixture_ci95"]
    assert low < result["brier_delta_recent_minus_baseline"] < high
