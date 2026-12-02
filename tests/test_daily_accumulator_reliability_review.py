from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from daily_accumulator_reliability_review import SCHEMA, build_reliability_review, fit_for_publication


def test_training_freezes_observations_before_untouched_holdout(monkeypatch, tmp_path):
    calls = []
    now = datetime(2026, 12, 2, 8, tzinfo=timezone.utc)
    later = {"size": 3, "legs": []}
    observed = {"causal": True, "invalid_result_evidence": False, "outcome": "WIN"}
    prospective = {"causal": False, "invalid_result_evidence": False, "outcome": "WIN"}

    def historical(_history, _evidence, **options):
        calls.append(("fit_source", options))
        return {"selections": [observed, prospective]}

    def slips(_slips, _evidence, *, day, as_of):
        calls.append(("test_source", day, as_of))
        return {"slips": [later]}

    import consumer_tip_performance as c
    import daily_accumulator_performance as a
    import daily_accumulator_reliability as model
    monkeypatch.setattr(c, "build_consumer_tip_performance_report", historical)
    monkeypatch.setattr(a, "build_public_combo_performance", slips)
    monkeypatch.setattr(model, "fit_reliability",
        lambda rows, **options: calls.append(("fit", rows, options)) or "fit")
    monkeypatch.setattr(model, "fit_payload", lambda fit: {"fit": fit})
    monkeypatch.setattr(model, "compare_reliability_holdout",
        lambda fit, rows, **options: calls.append(("holdout", fit, rows, options)) or {"activation_eligible": False})
    result = build_reliability_review(tmp_path/"archive", tmp_path/"evidence", tmp_path/"combos",
        train_from="2026-11-08", test_from="2026-11-25", test_through="2026-11-26", as_of=now)
    assert calls[0][1]["as_of"].astimezone(timezone.utc).isoformat() == "2026-11-24T23:00:00+00:00"
    assert calls[0][1]["through_day"] == date(2026,11,24)
    assert calls[1][1] == [observed]
    assert calls[-1][2] == [dict(later, day="2026-11-25"), dict(later, day="2026-11-26")]
    assert result["training_rows"] == 1 and not result["holdout"]["activation_eligible"]


@pytest.mark.parametrize("defect,accepted", [
    (None, True), ("unproven", False), ("overlap", False), ("same_day_as_test", False), ("forged_counts", False),
    ("future_issue", False), ("expired", False), ("schema", False), ("missing_cells", False),
])
def test_only_approved_earlier_snapshot_activates_policy(monkeypatch, defect, accepted):
    import daily_accumulator_reliability as model
    fit = SimpleNamespace(through_day=date(2026,10,31))
    monkeypatch.setattr(model, "fit_from_payload", lambda p: fit if p == {"valid":True} else None)
    artifact = dict(schema_version=SCHEMA, issued_at="2026-12-01T12:00:00+00:00", fit={"valid":True},
        known_before="2026-11-01T00:00:00+01:00",
        holdout={"activation_eligible":True,"reasons":[],"from_day":"2026-11-01","through_day":"2026-11-25",
                 "policy":model.POLICY,"training_through_day":"2026-10-31",
                 "baseline":{"slips":30,"available_days":25,"decided_days":25,"decided":30,"all_correct":12},
                 "filtered":{"slips":15,"available_days":13,"decided_days":13,"decided":15,"all_correct":12}})
    now=datetime(2026,12,2,9,tzinfo=timezone.utc)
    if defect == "unproven":
        artifact["holdout"]["activation_eligible"] = False
    elif defect == "overlap":
        artifact["holdout"]["from_day"] = "2026-10-31"
    elif defect == "same_day_as_test":
        artifact["holdout"]["through_day"] = "2026-12-01"
    elif defect == "future_issue":
        artifact["issued_at"] = "2026-12-03T00:00:00+00:00"
    elif defect == "expired":
        now = datetime(2027,1,4,tzinfo=timezone.utc)
    elif defect == "schema":
        artifact["schema_version"] = "something-else"
    elif defect == "missing_cells":
        artifact["fit"] = {}
    elif defect == "forged_counts":
        artifact["holdout"]["filtered"]["all_correct"] = 11
    assert (fit_for_publication(artifact, as_of=now) is fit) == accepted
