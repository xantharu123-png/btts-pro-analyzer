from datetime import date

import pytest

from scripts.home_advantage_review import collect, measure, reduced_home


def pair(fid, kickoff, observed, scope="same_competition"):
    captured = "2026-11-25T16:00:00.000000+00:00"
    return (fid, 80, 44, 55, kickoff, captured,
            "challenge-engine:legacy-form-strength-joint-calibration-v1", scope,
            .5, .25, .25, .3, .3, .4, captured, 0, 1, observed)


def test_coherent_mass_changes_and_exact_1x():
    q = reduced_home((.5, .25, .25))
    assert sum(q) == pytest.approx(1)
    assert q[0] < .5 and q[2] > .25
    row = pair(1, "2026-12-05T23:00:00.000000+00:00", "2026-12-06T03:00:00.000000+00:00")
    data = collect([row], date(2026, 12, 6), date(2026, 12, 15))
    out = measure(data)
    assert out["n"] == 1 and out["hit_1x"] == 0
    assert out["brier_1x"]["base"] == pytest.approx(.75**2)
    assert out["brier_1x"]["trial"] == pytest.approx((1 - q[2])**2)
    assert out["brier_1x"]["ci"] is None


def test_local_midnight_late_score_duplicate_and_scope_are_excluded():
    kick = "2026-12-05T19:00:00.000000+00:00"
    end = "2026-12-05T23:00:00.000000+00:00"
    early = "2026-12-05T21:05:00.000000+00:00"
    rows = [pair(1, kick, end), pair(2, kick, early), pair(2, end, "2026-12-06T04:00:00.000000+00:00"),
            pair(3, kick, early, "cross_competition_unvalidated"), pair(4, kick, early)]
    selected = collect(rows, date(2026, 11, 27), date(2026, 12, 6))
    assert [r[0] for r in selected] == [4]
    assert measure([]) == {"n": 0}
