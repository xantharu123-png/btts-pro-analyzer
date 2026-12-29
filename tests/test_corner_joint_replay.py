from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from scripts.corner_joint_replay import (
    Game,
    build,
    cell,
    marginals,
    fit,
    parse,
    intervals,
)


def fixture(i):
    return Game(
        "2526",
        "D1",
        date(2025, 9, 1) + timedelta(days=i),
        ("A", "B") if i % 2 else ("B", "A"),
        (1, 0),
        (2, 1),
        (8, 2),
        (16, 10),
        (7, 3),
    )


def test_result_is_not_more_corners_and_ties_lose():
    for goals, corners in [
        ((2, 0), (3, 7)),
        ((0, 2), (7, 2)),
        ((1, 1), (5, 5)),
        ((1, 2), (5, 6)),
    ]:
        x = np.eye(27)[[cell(goals, corners)]]
        for table, result in zip(marginals(x), (goals, corners)):
            assert table[0].tolist() == [
                int(result[s] > result[1 - s] and ((sum(corners) > line) == over))
                for s in (0, 1)
                for line in (9.5, 10.5)
                for over in (False, True)
            ]


def test_dependent_joint():
    weights = np.zeros((1, 27))
    weights[0, cell((3, 0), (7, 5))] = 0.5
    weights[0, cell((1, 2), (1, 2))] = 0.5
    goals, corners = marginals(weights)
    assert goals[0, 1] == corners[0, 1] == 0.5  # not 0.25
    assert goals[0, 0] == 0


def test_no_hindsight_or_cross_season():
    xs = [fixture(i) for i in range(7)]
    before = build(xs)
    other = replace(xs[-1], corners=(0, 15), shots=(40, 41), ft=(1, 8))
    after = build([other] + xs[:-1])
    assert before[-1].features == after[-1].features
    assert before[-1].label != after[-1].label
    assert not build(xs[:4] + [replace(x, season="2425") for x in xs[4:]])
    assert not build(xs[:4] + [replace(x, league="F1") for x in xs[4:]])
    assert not build([replace(x, ht=(0, 0)) for x in xs])


def test_stats_are_valid_and_prices_ignored():
    row = dict(
        Div="D1",
        Date="30/09/2025",
        HomeTeam="A",
        AwayTeam="B",
        FTHG="3",
        FTAG="1",
        HTHG="1",
        HTAG="0",
        FTR="H",
        HTR="H",
        HS="13",
        AS="9",
        HST="7",
        AST="3",
        HC="5",
        AC="5",
    )
    g = parse(row, "2526", "D1")
    assert g is not None and g == parse(dict(row, B365H="9.01"), "2526", "D1")
    for k, val in [
        ("HC", ""),
        ("AC", "-1"),
        ("HST", "14"),
        ("HTAG", "2"),
        ("FTR", "A"),
    ]:
        assert parse(dict(row, **{k: val}), "2526", "D1") is None


def test_probabilities_fitted_only_on_train():
    x = np.random.default_rng(10).normal(size=(270, 4))
    y = np.tile(np.arange(27), 10)
    p = fit(x, y, x[:10])
    assert p.shape == (10, 27)
    np.testing.assert_allclose(p.sum(axis=1), 1)
    np.testing.assert_allclose(p[:1], fit(x, y, x[:1]), atol=1e-8)
    with pytest.raises(ValueError):
        fit(x[:4], y[:4], x)


def test_paired_interval_constant():
    assert np.allclose(
        intervals(np.full(20, 0.01), np.repeat(np.arange(10), 2)), (0.01, 0.01)
    )


def test_unusable_shots_do_not_select_target_or_remove_corners():
    row = dict(
        Div="D1",
        Date="30/09/2025",
        HomeTeam="A",
        AwayTeam="B",
        FTHG="3",
        FTAG="1",
        HTHG="1",
        HTAG="0",
        FTR="H",
        HTR="H",
        HS="13",
        AS="9",
        HST="14",
        AST="3",
        HC="5",
        AC="5",
    )
    g = parse(row, "2526", "D1", keep_target=True)
    assert g is not None and g.shots is None and g.on is None
    rows = build(
        [fixture(i) for i in range(6)] + [g, replace(fixture(31), teams=("A", "B"))]
    )
    assert rows[-2].label == cell((3, 1), (5, 5))
    assert rows[-1].features[1][0] == pytest.approx(35 / 7)
    assert rows[-1].features[2][:2] == (13.0, 13.0)


def test_mirrored_venue_and_no_repeat_team():
    games = [fixture(i) for i in range(7)]
    assert build(games)[-1].features[1][2:4] == (8, 2)
    assert build(games)[-1].features[1][-2:] == (2, 8)
    with pytest.raises(ValueError):
        build(games + games[-1:])


def test_paired_top_is_per_fixture_not_per_market():
    from scripts.corner_joint_replay import results

    y = np.eye(8)[[0, 0, 0, 0]]
    p = np.full((4, 8), 0.1)
    p[:, 0] = 0.2
    q = p[:, ::-1]
    models = dict(strength=(q, p), with_corners=(p, q), extended=(p, p))
    out = results((y, y), models, np.arange(4))
    assert out["goals"]["strength"]["top_gain_ci"] == [1, 1]
    assert out["goals"]["with_corners"]["top_gain_ci"] == [0, 0]
