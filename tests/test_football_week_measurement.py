"""Offline production comparison: original cutoff and near-kickoff are never pooled."""

from datetime import datetime, timedelta, timezone
import json

import pytest

from context_training_helpers import detail
from context_observations import append_observation
from context_sources.outcomes import normalize_football_base_input
from context_sources.football_appearances import _pending_identities
import football_form_comparison as pairs
from test_football_form_comparison import pair

START = datetime(2027, 1, 4, 18, tzinfo=timezone.utc)
EARLY = START - timedelta(hours=13)
LATE = START - timedelta(minutes=40)
AFTER = START + timedelta(hours=4)


def archive(root, *, withdrawn=False):
    path = root / "football_form_comparison.db"
    info = pair(
        fixture_id=101,
        league_id=39,
        home_id=1,
        away_id=2,
        kickoff=START.isoformat(),
        captured_at=EARLY.isoformat(),
    )
    pairs.append_pairs(path, [info], recorded_at=EARLY + timedelta(minutes=5))
    final = detail(101, START)
    final["score"] = {"fulltime": final["goals"]}
    pairs.settle_pairs(path, final, observed_at=AFTER - timedelta(minutes=2))
    ctx = root / "context_models.db"

    def add(row, received):
        append_observation(
            ctx,
            normalize_football_base_input(row, observed_at=received),
            observed_at=received,
        )

    for back in (2, 9, 14):
        add(
            detail(200 + back, START - timedelta(days=back)),
            EARLY - timedelta(minutes=10),
        )
    ns = detail(101, START, terminal="NS")
    ns.pop("lineups")
    add(ns, EARLY)
    xi = detail(101, START, terminal="NS")
    xi["lineups"][0]["startXI"][0]["player"]["id"] = 99
    add(xi, LATE)
    if withdrawn:
        xi["lineups"] = []
        add(xi, LATE + timedelta(minutes=1))
    add(detail(101, START, terminal="NS"), START - timedelta(seconds=30))
    add(final, AFTER - timedelta(minutes=2))
    return ctx


def measure(root, now):
    from football_week_measurement import Collector

    ctx = root / "context_models.db"
    c = Collector(root, now)
    _pending_identities(ctx, now=now, on_fixture=c.observe)
    c.publish(ctx)
    return json.loads((root / "football_week_latest.json").read_text(encoding="utf-8"))


def test_regular_collection_compares_same_game_without_backdating_late_evidence(
    tmp_path,
):
    ctx = archive(tmp_path)
    before = ctx.stat().st_mtime_ns
    early = measure(tmp_path, EARLY + timedelta(minutes=20))
    assert early["original"]["score"]["n"] == 0
    assert early["lineup"]["cases"] == []
    report = measure(tmp_path, AFTER)
    assert report["approved"] is False
    assert report["original"]["score"]["n"] == report["lineup"]["score"]["n"] == 1
    (morning,) = report["original"]["cases"]
    (late,) = report["lineup"]["cases"]
    assert morning == early["original"]["cases"][0]
    assert morning["home"]["rotation_since_last"] is None
    assert morning["home"]["core_observed"] == 11
    assert morning["features"]["core_load"] is not None
    assert late["home"]["rotation_since_last"] == 1
    assert late["away"]["rotation_since_last"] == 0
    assert late["features"]["changes"] == pytest.approx(1 / 11)
    assert late["features"]["starter_load"] is None
    assert late["home"]["starter_observed"] == 10
    assert late["fixture_id"] == morning["fixture_id"] == 101
    assert late["production"] == morning["production"] == [0.6, 0.3, 0.1]
    assert sum(morning["candidate"]) == pytest.approx(1)
    assert morning["candidate"] != morning["production"]
    assert report["lineup"]["paired_rotation"] == 1
    assert report["lineup"]["paired_load"] == 1
    assert report["lineup"]["settled_support"]["changes"] == {
        "known": 1,
        "different": 1,
    }
    assert report["original"]["settled_support"]["changes"] == {
        "known": 0,
        "different": 0,
    }
    assert report["original"]["prospective_score"]["n"] == 1
    assert report["lineup"]["prospective_score"]["n"] == 0
    assert before == ctx.stat().st_mtime_ns


def test_withdrawn_lineup_no_revival_or_using_final_xi(tmp_path):
    archive(tmp_path, withdrawn=True)
    result = measure(tmp_path, AFTER)
    assert result["lineup"]["paired_rotation"] == 0
    assert result["lineup"]["cases"][0]["features"]["changes"] is None


def test_cumulative_late_result_joins_frozen_pair_once_after_recent_window(tmp_path):
    archive(tmp_path)
    report = measure(tmp_path, START + timedelta(minutes=1))
    assert report["original"]["score"]["n"] == 0
    for days in (5, 6):
        report = measure(tmp_path, AFTER + timedelta(days=days))
        for name in ("original", "lineup"):
            assert not report[name]["cases"]
            assert report[name]["score"]["n"] == 1
            assert report[name]["score"]["hits_old"] == 1
            assert report[name]["score"]["hits_new"] == 1
            assert report[name]["prospective_score"]["n"] == 0
            assert report[name]["settled_support"]["core_load"]["known"] == 1


def test_cannot_mix_calendar_and_exposure_from_different_stores(tmp_path):
    from football_week_measurement import Collector

    ctx = archive(tmp_path)
    c = Collector(tmp_path, AFTER)
    _pending_identities(ctx, now=AFTER, on_fixture=c.observe)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="identity"):
        c.publish(archive(other))
    assert not (tmp_path / "football_week_latest.json").exists()


def test_measurement_does_not_trust_edited_projection(tmp_path):
    archive(tmp_path)
    first = measure(tmp_path, AFTER)
    first["original"]["vectors"] = {}
    (tmp_path / "football_week_latest.json").write_text(
        json.dumps(first), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="integrity"):
        measure(tmp_path, AFTER + timedelta(days=4))


def test_revision_never_double_counts_or_overwrites_first_case(tmp_path):
    archive(tmp_path)
    info = pair(
        fixture_id=101,
        league_id=39,
        home_id=1,
        away_id=2,
        kickoff=(START + timedelta(hours=2)).isoformat(),
        captured_at=LATE.isoformat(),
    )
    pairs.append_pairs(
        tmp_path / "football_form_comparison.db",
        [info],
        recorded_at=LATE + timedelta(minutes=1),
    )
    result = measure(tmp_path, AFTER)
    assert not result["original"]["cases"] and not result["lineup"]["cases"]
    assert result["duplicates"] == 1


@pytest.mark.parametrize(
    "regular,forced", [(True, False), (False, False), (True, True)]
)
def test_nightly_hook_isolated_and_does_not_repeat_requests(
    tmp_path, monkeypatch, regular, forced
):
    import forecast_evidence
    import wettfinder_automation as worker
    from config_loader import AppConfig
    from tests.test_wettfinder_next_day import NOW, _today_snapshot
    from unittest.mock import Mock

    state = tmp_path / "wettfinder_latest.json"
    if regular:
        monkeypatch.setenv("INVOCATION_ID", "night")
    else:
        monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setattr(worker, "STATE_PATH", state)
    monkeypatch.setattr(forecast_evidence, "_now", lambda: NOW)
    monkeypatch.setattr(
        worker, "_default_football_scan", lambda day, *_a, **_kw: _today_snapshot()
    )
    loader = Mock(return_value={"status": "no_request_due"})
    monkeypatch.setattr(
        "context_sources.football_appearances.refresh_football_appearances", loader
    )
    study = Mock()
    study.publish.side_effect = OSError("isolated")
    factory = Mock(return_value=study)
    monkeypatch.setattr("football_week_measurement.Collector", factory)
    result = worker.run_wettfinder(
        now=NOW,
        state_path=state,
        clock=lambda: NOW,
        config=AppConfig(api_football_key="test"),
        force_football=forced,
        football_next_day=False,
        team_esports_next_day=False,
        riskobet_enabled=False,
        football_context_refresher=lambda *_args: {},
        football_quote_loader=lambda _rows: ({}, []),
        tennis_loader=lambda **_kwargs: [],
        esports_loader=lambda **_kwargs: [],
        evidence_db_path=tmp_path / "evidence.db",
        evidence_settlement_runner=lambda **_kwargs: {},
    )
    assert (
        state.is_file()
        and result["football_context_history"]["status"] == "no_request_due"
    )
    assert loader.call_count == 1
    if regular and not forced:
        assert loader.call_args.kwargs["on_fixture"] == study.observe
        assert study.publish.call_count == 1
    else:
        assert "on_fixture" not in loader.call_args.kwargs and not factory.called
