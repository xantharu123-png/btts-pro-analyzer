"""Prospective DC and BTTS study; no real network or wagering."""

from datetime import timedelta
import json
import pytest
import challenge_engine as ce
import dc_btts_review as study
from tests.test_football_compound_offers import projection, fetch, event, STATE
from tests.test_football_compound_price_binding import BTTS, with_combo
from tests.test_football_quote_pagination import NOW, page
from tests.test_football_supplemental_market_math import _match
from wettfinder_automation import _publish_football_compounds

K, H, A = study.KEYS
P = {K: 0.455, H: 0.48, A: 0.40}
Q = {K: 0.454999, H: 0.46, A: 0.52}


def prep(folder, *, packet=None, now=NOW, six=None):
    packet = packet or projection(probabilities=P)
    return study.save(folder, [(packet, P, six or Q)], now=now)


def priced(folder, monkeypatch, *, odd="2.20", updated=NOW, model=None):
    packet = model or projection(probabilities=P)
    entries = [
        with_combo(BTTS, side + " & Yes", odd=odd, updated=updated)
        for side in ("12", "1X", "X2")
    ]
    batch = fetch(monkeypatch, {1: page(1, 1, *entries)}, model=packet)
    assert len(batch) == 3
    _publish_football_compounds(folder / STATE, NOW, [packet], batch, now=NOW)


def test_first_predictions_and_exact_same_match_quote_reused_for_both_arms(
    tmp_path, monkeypatch
):
    assert prep(tmp_path) == 1
    assert prep(tmp_path, six=P) == 0
    priced(tmp_path, monkeypatch)
    event(tmp_path, score=(1, 1))
    report = study.write_review(tmp_path, now=NOW + timedelta(hours=9))
    assert report == json.loads((tmp_path / study.REPORT).read_text())
    assert (report["paired"], report["settled"]) == (1, 1)
    markets = report["markets"]
    assert markets[K]["base"]["fresh"] == dict(n=1, hits=0, net=-1.0, roi=-1.0)
    assert markets[K]["six"]["selected"] == 0
    assert markets[K]["six"]["brier"] == pytest.approx(0.454999**2)
    assert markets[A]["base"]["selected"] == 0
    assert markets[A]["six"]["fresh"] == dict(n=1, hits=1, net=1.2, roi=1.2)
    for arm in ("base", "six"):
        assert markets[H][arm]["fresh"] == dict(n=1, hits=1, net=1.2, roi=1.2)
    assert markets[H]["shared"] == 1
    assert markets[K]["shared"] == 0
    assert markets[K]["roi_delta"]["fresh"] is None
    assert markets[H]["roi_delta"] == {"fresh": 0.0, "older": None}


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "preview",
        "mismatch",
        "floor",
        "older",
        "open",
        "wrong_teams",
        "rescheduled",
    ],
)
def test_no_invented_price_no_lookahead_no_assumed_losses(tmp_path, monkeypatch, case):
    prep(tmp_path)
    if case != "missing":
        packet = projection(probabilities=P)
        if case == "preview":
            packet["modeled_at"] = (NOW - timedelta(hours=14)).isoformat()
        if case == "mismatch":
            packet["probabilities"] = dict.fromkeys(P, 0.8)
        priced(
            tmp_path,
            monkeypatch,
            odd="1.19" if case == "floor" else "2.20",
            updated=NOW - timedelta(hours=2) if case == "older" else NOW,
            model=packet,
        )
    event(
        tmp_path,
        score=None if case == "open" else (2, 1),
        **({"home_id": 422, "away_id": 421} if case == "wrong_teams" else {}),
    )
    if case == "rescheduled":
        from football_form_comparison import append_pairs
        from tests.test_football_compound_offers import form_pair

        append_pairs(
            tmp_path / "football_form_comparison.db",
            [form_pair(kickoff=(NOW + timedelta(hours=8)).isoformat())],
            recorded_at=NOW,
        )
    report = study.review(tmp_path, now=NOW + timedelta(hours=9))
    b = report["markets"][K]["base"]
    assert b["fresh"] == dict(n=0, hits=0, net=0.0, roi=None)
    if case in ("wrong_teams", "open", "rescheduled"):
        assert report["settled"] == 0
        assert b["brier"] is None
    else:
        assert report["settled"] == 1 and b["hits"] == 1
        if case == "older":
            assert b["older"]["roi"] == 1.2
        else:
            assert b["floor" if case == "floor" else "missing"] == 1


def test_compute_both_before_prices_without_mutating_the_wettfinder(monkeypatch):
    match, history = _match()
    packets = []
    capture = study.Collector(packets)
    options = dict(
        candidate_profile=ce.CANDIDATE_PROFILE_WETTFINDER,
        goal_model=ce.PRODUCTION_GOAL_MODEL,
    )
    baseline = ce.build_fixture_candidates(match, history, {}, **options)

    def compare(f, rows, result, *, as_of):
        assert f == match and rows == history and as_of.utcoffset() is not None
        ps = ce.supplemental_goal_probabilities(result, keys=study.KEYS)
        return dict(base=ps, six=Q)

    monkeypatch.setattr(study, "predict", compare)
    result = ce.build_fixture_candidates(
        match, history, {}, supplemental_capture=capture, **options
    )
    assert result == baseline and len(packets) == 1 and len(capture.pending) == 1
    assert capture.pending[0][0] == packets[0]
    assert set(capture.pending[0][1]) == set(P)
    assert "six" not in packets[0]


def test_database_stays_absent_on_read_or_after_kickoff(tmp_path):
    assert study.review(tmp_path, now=NOW + timedelta(hours=9))["paired"] == 0
    assert prep(tmp_path, now=NOW + timedelta(hours=7)) == 0
    assert not (tmp_path / study.DB).exists()


def test_regular_quote_report_only_updates_when_a_comparison_exists(
    tmp_path, monkeypatch, capsys
):
    from tests.test_football_compound_offers import scheduled_job
    import wettfinder_automation as job

    class AfterResult(job.datetime):
        @classmethod
        def now(cls, tz=None):
            return (NOW + timedelta(hours=10)).astimezone(tz)

    monkeypatch.setattr(job, "datetime", AfterResult)
    assert "dc_btts_review" not in scheduled_job(
        monkeypatch, tmp_path, capsys, systemd=False
    )
    assert scheduled_job(monkeypatch, tmp_path, capsys)["dc_btts_review"] == {
        "paired": 0,
        "settled": 0,
    }
    assert not (tmp_path / study.REPORT).exists()
    prep(tmp_path)
    priced(tmp_path, monkeypatch)
    event(tmp_path)
    assert scheduled_job(monkeypatch, tmp_path, capsys)["dc_btts_review"] == {
        "paired": 1,
        "settled": 1,
    }
    data = json.loads((tmp_path / study.REPORT).read_text())
    assert data["markets"][K]["base"]["fresh"]["roi"] == 1.2


def test_report_uses_only_evidence_already_available_by_its_clock(
    tmp_path, monkeypatch
):
    prep(tmp_path, now=NOW - timedelta(minutes=1))
    priced(tmp_path, monkeypatch)
    event(tmp_path)

    def read(minutes):
        return study.write_review(tmp_path, now=NOW + timedelta(minutes=minutes))

    assert read(-2)["paired"] == 0
    before = read(-1)
    assert before["unbound"] == 1 and before["markets"][K]["coverage"]["missing"] == 1
    midway = read(35)
    assert midway["open"] == 1 and midway["settled"] == 0
    assert midway["markets"][K]["coverage"]["fresh"] == 1
    assert read(480)["settled"] == 1


def test_unbound_model_is_not_a_tracked_result_or_a_loss(tmp_path):
    prep(tmp_path)
    data = study.review(tmp_path, now=NOW + timedelta(hours=9))
    assert (data["unbound"], data["open"], data["settled"]) == (1, 0, 0)
    assert data["markets"][K]["base"]["rate"] is None
