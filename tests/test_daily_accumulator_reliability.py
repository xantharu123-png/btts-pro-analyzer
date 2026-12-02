from datetime import date, timedelta
import json

import pytest

from daily_accumulator_reliability import compare_reliability_holdout, fit_reliability, reliability_verdict


TRAIN = date(2030, 1, 31)
FIRST = TRAIN + timedelta(days=1)


def row(i, *, market="DC_1X", p=.74, outcome="WIN", **extras):
    return dict(day=TRAIN, event_key=f"train:{i}", sport="football", market_key=market,
                model_version="v1", probability=p, outcome=outcome) | extras


def base_fit():
    rows = [row(i, outcome="WIN" if i < 19 else "LOSS") for i in range(25)]
    rows.extend(row(i + 25, market="DC_X2", outcome="WIN" if i < 8 else "LOSS") for i in range(25))
    return fit_reliability(rows, through_day=TRAIN.isoformat())


def test_market_model_probability_band_and_distinct_game_support_cannot_mix():
    rows = [row(i) for i in range(24)] + [row(23)] * 4
    rows += [row(24, market="DC_X2"), row(24, sport="tennis"), row(24, model_version="v0"), row(24, p=.69)]
    too_few = fit_reliability(rows, through_day=TRAIN)
    assert reliability_verdict(too_few, row(100)) is None
    fit = fit_reliability(rows + [row(24, p=.70, odds=100)], through_day=TRAIN)
    cell = fit.cells["football", "DC_1X", "v1", 7]
    assert (cell.games, cell.wins, cell.conflicts, cell.verdict) == (25, 25, 0, True)
    assert reliability_verdict(fit, row(100, p=.799999999)) is True
    assert reliability_verdict(fit, row(100, p=.80)) is None


def test_only_clear_overconfidence_or_conflicting_event_is_blocked():
    fit = base_fit()
    accepted = fit.cells["football", "DC_1X", "v1", 7]
    rejected = fit.cells["football", "DC_X2", "v1", 7]
    assert accepted.mean_probability <= accepted.wilson_upper
    assert rejected.mean_probability > rejected.wilson_upper
    assert reliability_verdict(fit, row(100, market="DC_X2")) is False
    assert reliability_verdict(fit, row(100, market="DC_1X")) is True

    conflicted = [row(i) for i in range(26)] + [row(25, outcome="LOSS")]
    fit = fit_reliability(conflicted, through_day=TRAIN)
    assert fit.cells["football", "DC_1X", "v1", 7].conflicts == 1
    assert fit.cells["football", "DC_1X", "v1", 7].games == 25
    assert reliability_verdict(fit, row(100)) is False


def slip(day, *, hits, market="DC_1X", size=3, suffix="test"):
    return dict(day=day, size=size, legs=[
        row(i, market=market, outcome=result, day=day, event_key=f"{suffix}:{day}:{size}:{i}")
        for i, result in enumerate(hits)
    ])


def test_holdout_compares_same_original_slips_and_keeps_half_the_days():
    fit = base_fit()
    records = [slip(FIRST + timedelta(days=i), hits=["WIN"]*3) for i in range(10)]
    records += [slip(FIRST + timedelta(days=i), hits=["WIN","WIN","LOSS"], market="DC_X2")
                for i in range(10, 20)]
    records[10]["legs"][0]["odds"] = 1.20
    report = compare_reliability_holdout(fit, records, from_day=FIRST, through_day=FIRST+timedelta(days=19))
    assert report["activation_eligible"] is True
    assert report["baseline"]["decided"] == report["baseline"]["available_days"] == 20
    assert report["baseline"]["all_correct"] == report["baseline"]["exactly_one_loss"] == 10
    assert report["filtered"]["decided"] == report["filtered"]["all_correct"] == 10
    assert report["filtered"]["exactly_one_loss"] == 0
    assert report["day_retention"] == .50
    assert report["complete_hit_rate_gain_pp"] == 50


def test_nonterminal_void_and_missed_good_slips_cannot_produce_a_pass():
    retained = [slip(FIRST + timedelta(days=i), hits=["WIN"]*3) for i in range(8)]
    unknown = [slip(FIRST + timedelta(days=i), hits=["WIN"]*3, market="RESULT_HOME") for i in range(8, 10)]
    losses = [slip(FIRST + timedelta(days=i), hits=["WIN","WIN","LOSS"], market="DC_X2") for i in range(10, 19)]
    pending = [slip(FIRST + timedelta(days=19), hits=["LOSS","WIN","UNRESOLVED"]),
               slip(FIRST + timedelta(days=19), size=4, hits=["WIN","WIN","WIN","VOID"])]
    report = compare_reliability_holdout(base_fit(), retained+unknown+losses+pending,
                                        from_day=FIRST, through_day=FIRST+timedelta(days=19))
    assert not report["activation_eligible"]
    assert report["baseline"]["decided"] == 19
    assert report["baseline"]["exactly_one_loss"] == 9
    assert report["filtered"]["available_days"] == 9 and report["filtered"]["decided"] == 8
    assert report["filtered"]["incomplete_or_void"] == 2
    assert set(report["reasons"]) == {
        "insufficient_test_days", "insufficient_decided_baseline_tickets",
        "insufficient_day_retention", "fewer_all_correct_tickets",
    }


def test_holdout_cannot_overlap_training_days_events_or_repeat_receipts():
    fit = base_fit()
    item = slip(FIRST, hits=["WIN"]*3)
    with pytest.raises(ValueError, match="training days"):
        compare_reliability_holdout(fit, [], from_day=TRAIN, through_day=FIRST)
    with pytest.raises(ValueError, match="duplicate"):
        compare_reliability_holdout(fit, [item,item], from_day=FIRST, through_day=FIRST)
    item["legs"][0]["event_key"] = "train:0"
    with pytest.raises(ValueError, match="training event"):
        compare_reliability_holdout(fit, [item], from_day=FIRST, through_day=FIRST)
    with pytest.raises(ValueError, match="cutoff"):
        fit_reliability([row(99, day=FIRST)], through_day=TRAIN)


def test_artifact_roundtrip_keeps_strict_model_identity_and_recomputes_verdicts():
    from daily_accumulator_reliability import fit_from_payload, fit_payload

    original = base_fit()
    serialized = json.loads(json.dumps(fit_payload(original), allow_nan=False))
    assert fit_from_payload(serialized) == original
    assert fit_from_payload(fit_payload(fit_reliability([row(1), row(1, outcome="LOSS")], through_day=TRAIN)
                                       )).cells["football", "DC_1X", "v1", 7].verdict is False


@pytest.mark.parametrize("defect", ["duplicate_cell", "wrong_band", "nonfinite_mean", "bool_count", "impossible_wins",
                                    "missing_events", "duplicate_event", "injected_verdict"])
def test_artifact_rejects_inconsistent_cells(defect):
    from daily_accumulator_reliability import fit_from_payload, fit_payload

    payload = fit_payload(base_fit())
    cell = payload["cells"][0]
    if defect == "duplicate_cell":
        payload["cells"].append(cell.copy())
    elif defect == "wrong_band":
        cell["band"] = 5
    elif defect == "nonfinite_mean":
        cell["mean_probability"] = float("nan")
    elif defect == "bool_count":
        cell["games"] = True
    elif defect == "impossible_wins":
        cell["wins"] = 26
    elif defect == "missing_events":
        payload["events"] = []
    elif defect == "duplicate_event":
        payload["events"].append(payload["events"][0])
    elif defect == "injected_verdict":
        cell["verdict"] = True
    with pytest.raises(ValueError):
        fit_from_payload(payload)
