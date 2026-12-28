"""Synthetic fixtures only; the real historical test is not run by pytest."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import log

import pytest

from scripts import volleyball_quality_study as study
from volleyball_model import Forecast, Game, calibrate_sets, scorelines, set_markets


def game(season=2023):
    return Game(1, 66, season, datetime(season, 10, 2, 14, tzinfo=UTC),
                11, 22, "Home", "Away", ((25, 15), (19, 25)) * 2 + ((15, 11),))


def fit(p):
    return Forecast(p, p, 0., 9, 12, 0, 0, game().day - timedelta(days=1),
                    scorelines(p), set_markets(p))


def test_walk_hides_target_and_same_zurich_day(monkeypatch):
    a = game(2022)
    b = replace(a, game_id=2, kickoff=a.kickoff + timedelta(hours=8))
    c = replace(b, game_id=3, kickoff=b.kickoff + timedelta(hours=3))
    monkeypatch.setattr(study, "archived_leagues", lambda _: [(66, [a, b, c])])

    def fake_forecast(target, history):
        assert not target.periods
        assert all(g.day < target.day for g in history)
        return fit(.65)

    def fake_features(target, history, base):
        assert not target.periods and base == fit(.65)
        return tuple(g.game_id for g in history)

    monkeypatch.setattr(study, "forecast", fake_forecast)
    assert [(g.game_id, fields) for g, _, fields in study.walk(None, fake_features)] == [
        (1, ()), (2, (1,)), (3, (1,))]


def test_compare_freezes_original_lead_and_scores_new_lead_separately():
    old, new = calibrate_sets(fit(.66)), calibrate_sets(fit(.34))
    row = study.compare(game(), old, new)
    p = sum(v for (h, _), v in new.scorelines.items() if h == 3)
    assert row.changed and row.old["lead_hit"] == 1 and row.new["lead_hit"] == 0
    assert row.new["winner_brier"] == pytest.approx((1-p)**2)
    assert row.new["winner_logloss"] == pytest.approx(-log(p))
    assert row.new["fixed_lead_brier"] == pytest.approx((1-p)**2)
    assert row.new["score_logloss"] == pytest.approx(-log(new.scorelines[3, 2]))
    assert row.new["score_brier"] == pytest.approx(
        sum((v - (key == (3, 2)))**2 for key, v in new.scorelines.items()))
    q = new.scorelines[3, 2] + new.scorelines[2, 3]
    assert row.new["fifth_p"] == pytest.approx(q)
    assert row.new["decider_brier"] == pytest.approx((1 - new.scorelines[3, 2]/q)**2)
    sweep = replace(game(), periods=((25, 16),) * 3)
    summary = study.summarize([row, study.compare(sweep, old, new)])
    assert summary["five_sets"] == 1
    assert summary["decider_brier"]["new"] == pytest.approx(row.new["decider_brier"])
    assert summary["winner_brier"]["ci95"] == pytest.approx([1-2*p, 1-2*p])
    assert summary["lead_changes"] == 2
    assert summary["swaps"] == {"saved": 0, "lost": 2, "same_outcome": 0}
    assert summary["transitions"] == {"winner -> winner": {"n": 2, "net": -2}}
    reverse = study.compare(game(), new, old)
    same = study.compare(game(), old, old)
    assert study.summarize([reverse, same])["swaps"] == {"saved": 1, "lost": 0, "same_outcome": 0}


def test_invalid_prediction_must_not_disappear_from_comparison():
    fit1 = calibrate_sets(fit(.60))
    with pytest.raises(ValueError):
        study.compare(game(), fit1, replace(fit1, scorelines=scorelines(.8)))
    with pytest.raises(ValueError):
        study.compare(game(), fit1, replace(fit1, markets=()))


@pytest.mark.parametrize("failed", [
    "winner_brier", "winner_logloss", "score_brier", "score_logloss", "fixed_lead_brier", "lead_hit",
])
def test_release_requires_both_seasons_and_negative_pooled_upper_bound(failed):
    a = study.compare(replace(game(), periods=((25, 17),)*3), fit(.6), fit(.7))
    b = study.compare(replace(game(2024), periods=((25, 17),)*3), fit(.6), fit(.7))
    first, second = study.summarize([a]), study.summarize([b])
    pooled = study.summarize([a, b])
    assert study.passes(first, second, pooled)
    pooled["winner_brier"]["ci95"][1] = 0
    assert not study.passes(first, second, pooled)
    pooled["winner_brier"]["ci95"][1] = -.001
    second[failed]["delta"] = 0. if failed.startswith("winner") else (-.01 if failed == "lead_hit" else .01)
    assert not study.passes(first, second, pooled)


def test_fit_once_without_later_games_and_replay_current_profile(monkeypatch):
    from dataclasses import dataclass

    @dataclass
    class Params:
        shift: float

    class Model:
        features = None

        @staticmethod
        def train(history):
            assert history == [(2022, game(2022))]
            return Params(.01)

        @staticmethod
        def predict(base, features, params):
            assert base == fit(.66) and features > 2022
            assert params == Params(.01)
            return calibrate_sets(base)

    fixtures = [(game(y), fit(.66), y) for y in (2022, 2023, 2024)]
    monkeypatch.setattr(study, "walk", lambda *_: fixtures)
    monkeypatch.setattr(study, "_COUNTS", {2022: 1, 2023: 1, 2024: 1})
    result = study.replay(None, Model)
    assert result["params"] == {"shift": .01}
    assert result["all"]["score_brier"]["delta"] == 0
    assert result["all"]["n"] == result["bundesliga"]["n"] == result["favourite_75_80"]["n"] == 2
    assert not result["release"]
    def hybrid(base, features, params):
        assert base == fit(.66) and features in (2023, 2024) and params == Params(.01)
        return fit(.32)

    monkeypatch.setattr(Model, "predict_hybrid", staticmethod(hybrid), raising=False)
    joint = study.replay(None, Model, hybrid=True)
    assert joint["candidate"] == result
    assert joint["all"]["hits"] == [2, 0]
    assert joint["all"]["winner_brier"]["old"] == result["all"]["winner_brier"]["old"]
    assert not joint["release"]
    fixtures.pop()
    with pytest.raises(ValueError):
        study.replay(None, Model)
