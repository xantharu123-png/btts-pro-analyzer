from datetime import datetime, timezone

import pytest
from scripts.audit_model_pairs import paired_binary, guest_bins, reliability, price_delta

CUT = datetime(2026, 12, 1, tzinfo=timezone.utc)


def pair(i, *, day=0, p=.8, y=0):
    return dict(event=str(i), day="2026-12-01" if day else "2026-11-20",
                decision=CUT.timestamp()+(1 if day else -600), resolved=CUT.timestamp()+(600 if day else -1),
                probability=p, hit=y, group="ES")


def test_only_prior_observed_results_train_and_events_count_once():
    late = dict(pair(1, y=1), resolved=CUT.timestamp()+1)
    train = pair(2)
    test = pair(3, day=1, y=1)
    report = paired_binary([late, train, train, test, test], CUT)
    assert report["n"] == report["train"] == 1
    assert report["new_brier"] == .25
    assert report["old_brier"] == pytest.approx(.04)
    assert report["constant_brier"] == .25


def test_untrained_is_not_a_prediction():
    assert paired_binary([pair(1, day=1)], CUT)["n"] == 0


def test_guest_distribution_exact_and_inconsistent_cdf_rejected():
    assert guest_bins([.2, .5, .75]) == pytest.approx([.2, .3, .25, .25])
    with pytest.raises(ValueError):
        guest_bins([.5, .4, .75])


def test_display_not_offer_and_open_not_a_loss():
    out = reliability([dict(probability=.7, result=o) for o in ("win", "open")])
    assert out["n"] == out["open"] == 1
    assert out["brier"] == pytest.approx(.09)


def test_paired_prices_cluster_by_day_and_require_both_legs():
    assert price_delta([("a", None, 1), ("a", 1, 0), ("a", 0, 0)]) == dict(
        n=2, days=1, delta=.5, delta_ci95=None)
