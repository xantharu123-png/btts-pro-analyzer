from math import isclose

import pytest
import challenge_engine as ce
from scripts import dc_btts_replay as replay


def test_partition_and_actual_market_keys():
    assert replay.SIDES == ("12", "1X", "X2")
    for h, a, hits in (
        (0, 0, (0, 0, 0)),
        (1, 0, (0, 0, 0)),
        (1, 1, (0, 1, 1)),
        (2, 1, (1, 1, 0)),
        (1, 3, (1, 0, 1)),
    ):
        assert (
            tuple(
                ce.market_outcome(ce.market_spec_for_projection(k), h, a)
                for k in replay.KEYS
            )
            == hits
        )
        assert tuple(replay.joint(replay.onehot(h, a))) == hits


def test_active_distribution_matches_engine():
    mat = ce.score_matrix(1.9, 1.3)
    probs = replay.from_matrix(mat)
    assert isclose(sum(probs), 1)
    assert replay.joint(probs) == pytest.approx(
        [
            ce.market_probability(mat, ce.market_spec_for_projection(k))
            for k in replay.KEYS
        ]
    )
    assert isclose(sum(replay.joint(probs)), 2 * (1 - probs[-1]))


def test_no_future_day_can_change_prior_predictions():
    from datetime import date, timedelta
    import football_data_history as fd

    records = ["Date,HomeTeam,AwayTeam,FTHG,FTAG"]
    for day in range(30):
        d = (date(2024, 8, 1) + timedelta(days=day)).strftime("%d/%m/%Y")
        names = "City,Borough" if day % 2 else "Borough,City"
        records.append(f"{d},{names},1,2")
    raw = fd.parse_history_csv(("\n".join(records)).encode(), 39, 2024, [])
    expected = replay.replay([], raw[:-1])
    assert expected
    raw[-2]["goals"] = {"home": 3, "away": 0}
    actual = replay.replay([], raw)
    assert actual.keys() > expected.keys()
    assert all(actual[i] == p for i, p in expected.items())


def test_pressure_can_neither_count_direct_rival_nor_use_games_in_hand():
    from scripts.dc_btts_study import pressure, Stats

    teams = {
        1: Stats(played=10, points=11),
        2: Stats(played=10, points=13),
        3: Stats(played=10, points=16),
        4: Stats(played=9, points=14),
    }
    assert pressure(teams, 1, 2) == 0.0
    teams[4].played = 10
    assert pressure(teams, 1, 2) > 0
    teams[3].points = 17
    assert pressure(teams, 1, 2) == 0


def test_selection_is_decided_before_rounding_and_ties_do_not_win_12():
    from scripts.dc_btts_study import counts
    import numpy as np

    x = counts(np.array([0.45499, 0.455, 0.48]), np.array([1, 0, 1]))
    assert (x["n"], x["wins"]) == (2, 1)


def test_paired_resampling_counts_whole_blocks():
    from scripts.dc_btts_study import paired
    import numpy as np

    lo, hi = paired(np.array([1, 1, 2, 2]), np.array([0.0, 1.0, 0.0, 1.0]), np.ones(4))
    assert (lo, hi) == (0.5, 0.5)


def test_equal_volume_control_uses_scores_not_results_to_break_ties():
    from scripts.dc_btts_study import matched_volume
    import numpy as np

    p = np.array([0.7, 0.5, 0.5, 0.1])
    q = np.array([0.455, 0.41, 0.6, 0.1])
    y = np.array([1.0, 1.0, 0.0, 0.0])
    assert matched_volume(p, q, y) == dict(n=2, base=2, six=1, overlap=1)
    assert matched_volume(p, q, 1 - y) == dict(n=2, base=0, six=1, overlap=1)
    assert matched_volume(p, q * 0, y) == dict(n=0, base=0, six=0, overlap=0)


def test_later_results_cannot_change_fitted_correction():
    import numpy as np
    from scripts.dc_btts_study import fit

    rng = np.random.default_rng(2)
    laws = rng.dirichlet(np.ones(4), 100)
    x = rng.normal(size=(100, 6))
    y = np.eye(4)[np.arange(100) % 4]
    train = np.arange(100) < 70
    a, coef = fit(laws, x, y, train)
    y[~train] = y[~train, ::-1]
    b, new_coef = fit(laws, x, y, train)
    np.testing.assert_allclose(a, b)
    np.testing.assert_allclose(coef, new_coef)
    np.testing.assert_allclose(b.sum(axis=1), 1)
