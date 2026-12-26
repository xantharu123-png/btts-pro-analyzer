import json
import math

import pytest

import football_week_fit as model


P = (0.25, 0.25, 0.5)
BETA = (math.log(2),)
DAY = "2026-12-12"


def test_symmetric_offset_missing_contributes_nothing_and_swap_reverses():
    assert model.predict(P, (1, None), (*BETA, 123)) == pytest.approx((0.5, 0.25, 0.25))
    assert model.predict(P[::-1], (-1,), BETA) == pytest.approx((0.25, 0.25, 0.5))
    assert model.predict(P, (None,), BETA) == P
    assert model.predict(P, (0,), BETA) == P


def test_fit_uses_fixed_penalty_and_conditional_probabilities_no_intercept():
    rows = [(P, (1, None), y) for y in (0, 0, 1, 2)]
    beta = model.fit(rows)
    assert isinstance(beta, tuple) and beta[0] > 0 and beta[1] == 0
    home, _, away = model.predict(P, (1, None), beta)
    # At optimum: score of the home-minus-away contrast minus the L2 gradient.
    assert 4 * (home - away) + 10 * beta[0] == pytest.approx(2 - 1, abs=1e-6)
    assert model.fit(rows + [(P, (None, None), 2)] * 10) == pytest.approx(beta)
    assert model.fit([(P, (None,), 0)]) == (0.0,)


def test_compare_scores_all_outcomes_grouping_paired_errors_by_utc_day():
    a, b = (P, (1,), 0, DAY), (P, (1,), 2, "2026-12-13")
    report = model.compare([a, b, a], BETA)
    json.dumps(report, allow_nan=False)
    assert (report["n"], report["days"], report["hits_old"], report["hits_new"]) == (
        3,
        2,
        1,
        2,
    )
    # Error differences are (-u, +u, -u). Centered day sums = ±4u/3.
    for name, u, old in (
        ("brier", 0.5, 2.125 / 3),
        ("log_loss", math.log(2), 5 * math.log(2) / 3),
    ):
        delta = -u / 3
        radius = 1.96 * 8 * u / 9
        assert report[name] == pytest.approx(
            dict(
                old=old,
                new=old + delta,
                delta=delta,
                low=delta - radius,
                high=delta + radius,
            )
        )


def test_no_confidence_interval_with_fewer_than_two_utc_days():
    empty = model.compare([], BETA)
    assert empty["days"] == empty["n"] == empty["hits_new"] == empty["hits_old"] == 0
    assert all(x is None for x in empty["brier"].values())
    report = model.compare([(P, (None,), 1, DAY)] * 2, BETA)
    for metric in ("brier", "log_loss"):
        assert report[metric]["delta"] == 0
        assert report[metric]["low"] is report[metric]["high"] is None


@pytest.mark.parametrize(
    "p, x, y",
    [
        ((0.5, 0.25), (1,), 1),
        ((0.5, 0.5, 0.0), (1,), 1),
        ((0.45, 0.15, 0.45), (1,), 1),
        ((math.nan, 0.25, 0.75), (1,), 0),
        (P, (), 2),
        (P, (True,), 0),
        (P, (math.inf,), 0),
        (P, (1,), False),
        (P, (1,), 3),
        (P, (1,), -1),
    ],
)
def test_invalid_training_or_scoring_row_invalidates_entire_sample(p, x, y):
    with pytest.raises(ValueError):
        model.fit([(P, (1,), 2), (p, x, y)])
    with pytest.raises(ValueError):
        model.compare([(p, x, y, DAY)], BETA)


def test_bad_shapes_beta_and_days_rejected():
    with pytest.raises(ValueError):
        model.fit([])
    with pytest.raises(ValueError):
        model.fit([(P, (1,), 2), (P, (2, 3), 0)])
    for beta in ((None,), (math.nan,), (1, 2)):
        with pytest.raises(ValueError):
            model.predict(P, (1,), beta)
    for day in ("2026-12-32", "20261212", DAY + "T00:00:00Z", None):
        with pytest.raises(ValueError):
            model.compare([(P, (1,), 2, day)], BETA)
