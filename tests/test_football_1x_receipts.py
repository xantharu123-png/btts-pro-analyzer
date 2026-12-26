from datetime import datetime, timedelta, timezone

import pytest

import consumer_tip_history as history
import football_form_comparison as forms
import forecast_evidence as evidence

NOW = datetime(2030, 1, 1, 10, tzinfo=timezone.utc)
CAPTURE = NOW - timedelta(minutes=5)
START = NOW + timedelta(hours=4)
END = START + timedelta(hours=2)
VERSION = "challenge-engine:legacy-form-strength-joint-calibration-v1"


def report(root, since=CAPTURE, until=END + timedelta(minutes=5)):
    from football_1x_receipts import first_comparisons
    return first_comparisons(root, since=since, until=until)


def freeze(root, monkeypatch, *, active=(.45, .25, .30), season=(.51, .27, .22), **dc_changes):
    pair = dict(fixture_id=101, league_id=61, home_id=10, away_id=20,
                kickoff=START.isoformat(), captured_at=CAPTURE.isoformat(), model_version=VERSION,
                model_scope="same_competition", with_form=active, without_form=season)
    forms.append_pairs(root / 'football_form_comparison.db', [pair], recorded_at=NOW + timedelta(seconds=3))
    common = dict(fixture_id=101, home_id=10, away_id=20, event_identity="football:101",
                  sport="football", source="football_challenge", scheduled_start=START.isoformat(),
                  model_version=VERSION, policy_version="v1", modeled_at=NOW.isoformat(),
                  input_cutoff_at=NOW.isoformat())
    dc = dict(common, candidate_id="101:DC_1X", market_key="DC_1X", selection="1X", probability=.70)
    lead = dict(common, candidate_id="101:BTTS_YES", market_key="BTTS_YES", selection="Ja", probability=.78)
    dc.update(dc_changes)
    monkeypatch.setattr(evidence, "_now", lambda: NOW)
    data = dict(generated_at=NOW.isoformat(), selection_policy_version="v1", model_candidates=[lead, dc])
    evidence.record_forecast_run(data, root / 'forecast_evidence.db', VERSION)
    return lead, dc


def publish(root, monkeypatch, rows, *, ui=False, offset=0, inline=False):
    ts = NOW + timedelta(minutes=offset)
    monkeypatch.setattr(history, "_now", lambda: ts)
    surface = "wettfinder_automatic" if ui else "wettfinder_default_inventory"
    receipt = history.record_tip_publication(root / "consumer_tips.db", surface=surface, rows=rows,
        event_lead_candidates=[rows[0]["candidate_id"]], as_of=ts, leads_only=inline)
    assert receipt["new_event_leads"] == 1


def settle(root, monkeypatch, lead, outcome="LOSS", moved=False):
    score = {"home": 0, "away": 0}
    final = {"fixture": {"id": 101, "date": START.isoformat(), "status": {"short": "FT"}},
             "teams": {"home": {"id": 10}, "away": {"id": 20}}, "league": {"id": 61},
             "goals": score, "score": {"fulltime": score}}
    forms.settle_pairs(root / "football_form_comparison.db", final, observed_at=END)
    proof = dict(provider="api-football", provider_event_id="101", source_record_id="terminal:101",
                 payload_sha256="a"*64, settlement_rule="football-fulltime-v1")
    if moved:
        proof["actual_starts_at"] = (START + timedelta(hours=1)).isoformat()
    monkeypatch.setattr(evidence, "_now", lambda: END)
    evidence.append_result("football:101", lead["market_key"], lead["selection"], outcome,
                           observed_at=END, provenance=proof, db_path=root / "forecast_evidence.db")


def test_missing_is_not_a_loss_and_does_not_create_artifacts(tmp_path):
    assert report(tmp_path)["status"] == "missing"
    assert not list(tmp_path.iterdir())


def test_bound_first_lead_settles_once_only_after_both_finals(tmp_path, monkeypatch):
    lead, dc = freeze(tmp_path, monkeypatch)
    publish(tmp_path, monkeypatch, [lead, dc])
    publish(tmp_path, monkeypatch, [dc, lead], ui=True, offset=10)
    assert report(tmp_path)["open"] == 1
    settle(tmp_path, monkeypatch, lead)
    assert report(tmp_path, until=END)["open"] == 1
    result = report(tmp_path)
    assert result["eligible"] == result["settled"] == result["compared"] == 1
    assert result["only_one_x"] == result["one_x_wins"] == 1
    assert result["only_lead"] == result["lead_wins"] == result["same"] == result["open"] == 0
    assert report(tmp_path, since=NOW+timedelta(minutes=1))["compared"] == 0


def test_unchanged_dc_is_a_pair_not_an_extra_success(tmp_path, monkeypatch):
    lead, dc = freeze(tmp_path, monkeypatch)
    publish(tmp_path, monkeypatch, [dc, lead], ui=True, offset=10)
    settle(tmp_path, monkeypatch, dc, outcome="WIN")
    result = report(tmp_path)
    assert result["settled"] == result["same"] == result["one_x_wins"] == result["lead_wins"] == 1
    assert result["only_lead"] == result["only_one_x"] == 0


def test_later_visibility_does_not_replace_first_catalogue(tmp_path, monkeypatch):
    lead, dc = freeze(tmp_path, monkeypatch)
    publish(tmp_path, monkeypatch, [lead])
    publish(tmp_path, monkeypatch, [lead, dc], ui=True, offset=5)
    assert report(tmp_path)["no_offer"] == 1


def test_inline_without_inventory_is_not_a_market_comparison(tmp_path, monkeypatch):
    lead, dc = freeze(tmp_path, monkeypatch)
    publish(tmp_path, monkeypatch, [lead], inline=True)
    first = report(tmp_path)
    assert first["no_inventory"] == 1 and first["invalid"] == first["compared"] == 0
    # The historical comparison used the first verifiable *catalogue*.
    publish(tmp_path, monkeypatch, [lead, dc], ui=True, offset=5)
    settle(tmp_path, monkeypatch, lead)
    result = report(tmp_path)
    assert result["earlier_inline"] == result["settled"] == result["only_one_x"] == 1
    assert result["no_inventory"] == result["invalid"] == 0


@pytest.mark.parametrize("change", [
    dict(active=(.45, .24, .31), probability=.69), dict(season=(.36, .38, .26)),
    dict(active=(.35, .35, .30)), dict(probability=.74), dict(away_id=99),
    dict(modeled_at=CAPTURE.isoformat(), input_cutoff_at=CAPTURE.isoformat()),
    dict(policy_version="other"), dict(forecast_id="a"*64),
])
def test_requires_identical_frozen_eligible_revision(tmp_path, monkeypatch, change):
    rows = freeze(tmp_path, monkeypatch, **change)
    publish(tmp_path, monkeypatch, rows)
    assert report(tmp_path)["compared"] == 0


@pytest.mark.parametrize("outcome,moved", [("VOID", False), ("WIN", True)])
def test_do_not_score_void_or_rescheduled(tmp_path, monkeypatch, outcome, moved):
    rows = freeze(tmp_path, monkeypatch)
    publish(tmp_path, monkeypatch, rows)
    settle(tmp_path, monkeypatch, rows[0], outcome, moved)
    assert report(tmp_path)["settled"] == 0
