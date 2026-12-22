from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from volleyball_model import forecast, parse_game, scorelines, set_markets


START = datetime(2026, 10, 10, 17, tzinfo=UTC)
PERIODS = ("first", "second", "third", "fourth", "fifth")


def raw(day=0, home=1, away=2, wins=None, losses=None, game_id=100):
    kickoff = START - timedelta(days=day)
    sets = []
    if wins is not None:
        # Put the losing side's sets first; the winner clinches only in the last set.
        for i in range(wins + losses):
            score = (15, 11) if i == 4 else (25, 19)
            sets.append(score if (wins == 3) == (i >= min(wins, losses)) else score[::-1])
    sets.extend([(None, None)] * (5 - len(sets)))
    return {
        "id": game_id, "date": kickoff.isoformat(), "timestamp": int(kickoff.timestamp()),
        "league": {"id": 97, "season": 2026}, "week": "  Quarter-finals  ",
        "teams": {"home": {"id": home, "name": "Civitanova"}, "away": {"id": away, "name": "Padova"}},
        "status": {"short": "FT" if wins is not None else "NS"},
        "scores": {"home": wins, "away": losses},
        "periods": {key: {"home": h, "away": a} for key, (h, a) in zip(PERIODS, sets, strict=True)},
    }


def history():
    rows = [
        (1, 1, 2, 3, 1), (2, 2, 1, 0, 3), (3, 1, 2, 2, 3), (5, 1, 3, 0, 3),
        (5, 2, 4, 3, 1), (6, 4, 1, 3, 2), (9, 3, 2, 3, 1), (23, 2, 1, 3, 0),
        (75, 1, 2, 3, 0), (365, 1, 2, 3, 2),
    ]
    return [parse_game(raw(*row, game_id=i)) for i, row in enumerate(rows, start=1)]


@pytest.mark.parametrize("p", [.4, .6])
def test_previous_plus_cohort_and_paired_settlement(p):
    from scripts.volleyball_lead_replay import plus_pair
    from volleyball_history import _won

    assert plus_pair(set_markets(.5)) is None
    assert plus_pair(set_markets(.64)) is None
    dog, winner = plus_pair(set_markets(p)[::-1])
    assert winner.side == ("home" if p > .5 else "away") and dog.side != winner.side
    for a, b in scorelines(p):
        game = parse_game(raw(wins=a, losses=b))
        fav, other = (a, b) if p > .5 else (b, a)
        assert _won(game, dog.kind, dog.side, dog.line) == (other >= 2)
        assert _won(game, winner.kind, winner.side, winner.line) == (fav == 3)


def test_adjust_sweeps_keeps_sides_symmetric_and_preserves_win_probabilities():
    from scripts.volleyball_score_study import sweep_scores, path_markets
    for p in (0, .01, .25, .45, .5, .65, .9, .99, 1):
        base = scorelines(p)
        alt = sweep_scores(p, 2.)
        other = sweep_scores(1-p, 2.)
        assert set(alt) == set(base)
        assert sum(alt.values()) == pytest.approx(1)
        for (a, b), v in alt.items():
            assert 0 <= v <= 1 and v == pytest.approx(other[b, a])
        assert alt[3, 1] == base[3, 1] and alt[1, 3] == base[1, 3]
        assert alt[3, 0] + alt[3, 2] == pytest.approx(base[3, 0] + base[3, 2])
        assert alt[3, 0] <= p and alt[0, 3] <= 1-p
        if 0 < p < 1:
            assert alt[3, 0] / alt[3, 2] == pytest.approx(2 * base[3, 0] / base[3, 2])
        for m, ref in zip(path_markets(set_markets(p), alt, hold_winner=True), set_markets(p), strict=True):
            if m.kind in ("winner", "first_set"):
                assert m == ref
            else:
                if m.kind == "total_sets":
                    expected = sum(w for (h,a), w in alt.items() if (h+a > m.line) == (m.side == "over"))
                else:
                    expected = sum(w for (h,a), w in alt.items() if (h-a if m.side == "home" else a-h)+m.line > 0)
                assert m.probability == pytest.approx(expected)
    for bad in (True, -1., 0, None, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            sweep_scores(.5, bad)


def test_sweep_factor_fits_only_decisive_scores_in_training_year():
    from scripts.volleyball_score_study import fit_factor
    data = [(2022, .5, 3, 0), (2022, .5, 3, 0), (2022, .5, 0, 3),
            (2022, .5, 3, 2), (2022, .5, 2, 3)]
    assert fit_factor(data + [(2022, .95, 1, 3), (2024, .05, 3, 0)]) == pytest.approx(2.25)
    assert fit_factor([(2022, .6, 3, 0), (2022, .4, 2, 3)]) == pytest.approx(6 * .4**2)
    with pytest.raises(ValueError):
        fit_factor(data[:2] + [(2023, .8, 3, 2)])


def test_score_paths_stop_at_three_and_respect_the_leading_side():
    from scripts.volleyball_score_study import path_scores
    for p in (.2, .5, .65, .95):
        assert path_scores(p, (0., 0.)) == pytest.approx(scorelines(p))
        boosted = path_scores(p, (.1, .25))
        assert sum(boosted.values()) == pytest.approx(1.)
        assert set(boosted) == set(scorelines(p))
        assert boosted[3, 0] > p**3 and boosted[0, 3] > (1-p)**3
        mirrored = path_scores(1-p, (.1, .25))
        assert all(mirrored[a, h] == pytest.approx(v) for (h, a), v in boosted.items())


@pytest.mark.parametrize("p", [.4, .6])
def test_fixed_score_study_never_reselects_or_counts_the_opposite_twice(p):
    from math import log
    from scripts.volleyball_score_study import fixed_losses, sweep_scores
    from volleyball_model import lead_markets

    fit = replace(forecast(parse_game(raw()), history()), home_set_probability=p,
                  scorelines=scorelines(p), markets=set_markets(p))
    lead, *_ = lead_markets(fit, fit.markets)
    assert lead.kind == "winner"
    scores = sweep_scores(p, 4.)
    for h, a in scores:
        g = parse_game(raw(wins=h, losses=a))
        losses = fixed_losses(g, fit, scores, lead)
        assert losses["score"] == pytest.approx(1 - 2 * scores[h, a] + sum(v*v for v in scores.values()))
        assert losses["nll"] == pytest.approx(-log(scores[h, a]))
        fav, dog = (h, a) if p > .5 else (a, h)
        assert losses["main"] == pytest.approx((lead.probability - (fav == 3))**2)
        assert losses["winner"] == pytest.approx(losses["main"])
        assert losses["fav-2.5"] == pytest.approx((scores[3, 0] - (fav-dog == 3))**2 if p > .5
                                                else (scores[0, 3] - (fav-dog == 3))**2)
        assert losses["over3.5"] == pytest.approx((1 - scores[3, 0] - scores[0, 3] - (a+h > 3))**2)
        assert losses["over4.5"] == pytest.approx((scores[3, 2] + scores[2, 3] - (a+h == 5))**2)


def test_fixed_score_study_rejects_missing_or_unscaled_probabilities():
    from scripts.volleyball_score_study import fixed_losses
    fit = forecast(parse_game(raw()), history())
    g = parse_game(raw(wins=3, losses=0))
    for bad in ({(3, 0): 1.}, {**fit.scorelines, (3, 0): .9}, {**fit.scorelines, (3, 0): float("nan")}):
        with pytest.raises(ValueError):
            fixed_losses(g, fit, bad, fit.markets[0])


def test_production_calibration_matches_offline_distribution_and_profile():
    from scripts.volleyball_score_study import sweep_scores, path_markets
    from volleyball_model import calibrate_sets, lead_markets
    template = forecast(parse_game(raw()), history())
    for i in range(1, 100):
        p = i / 100
        original = replace(template, home_set_probability=p, scorelines=scorelines(p), markets=set_markets(p))
        calibrated = calibrate_sets(original)
        reference = sweep_scores(p, 2.1559687233433844)
        assert calibrated.scorelines == pytest.approx(reference)
        assert sum(calibrated.scorelines.values()) == pytest.approx(1)
        for new, old, ref in zip(calibrated.markets, original.markets,
                                 path_markets(original.markets, reference, hold_winner=True), strict=True):
            assert (new.kind, new.side, new.line) == (old.kind, old.side, old.line)
            assert new.probability == pytest.approx(ref.probability)
            if new.kind in ("winner", "first_set"):
                assert new == old
        old, *_ = lead_markets(original, original.markets)
        new, *_ = lead_markets(calibrated, calibrated.markets)
        assert (old.kind, old.side, old.line) == (new.kind, new.side, new.line)
        assert new.probability > .5
        assert new.kind == "total_sets" or new.probability >= .60


def test_set_lines():
    assert scorelines(0.5) == {
        (3, 0): 0.125, (3, 1): 0.1875, (3, 2): 0.1875,
        (0, 3): 0.125, (1, 3): 0.1875, (2, 3): 0.1875,
    }
    markets = {(m.kind, m.side, m.line): m.probability for m in set_markets(0.5)}
    assert len(markets) == 16
    for side in ("home", "away"):
        assert markets["winner", side, None] == markets["first_set", side, None] == 0.5
        assert markets["set_handicap", side, 1.5] == 0.6875
        assert markets["set_handicap", side, -1.5] == 0.3125
        assert markets["set_handicap", side, 2.5] == 0.875
        assert markets["set_handicap", side, -2.5] == 0.125
    assert markets["total_sets", "over", 3.5] == 0.75
    assert markets["total_sets", "under", 3.5] == 0.25
    assert markets["total_sets", "over", 4.5] == 0.375
    assert markets["total_sets", "under", 4.5] == 0.625


def test_study_reference_and_head_to_head_in_target_orientation():
    # Fixed synthetic schedule run independently through study.py (20.12.2026).
    f = forecast(parse_game(raw()), history())
    assert (f.home_games, f.away_games, f.latest_day) == (8, 8, (START - timedelta(days=1)).date())
    assert (f.h2h_home_wins, f.h2h_away_wins) == (4, 2)
    assert f.home_logit == pytest.approx(0.19144789145172295, abs=1e-12)
    assert f.neutral_home_set_probability == pytest.approx(0.5210720184687548, abs=1e-12)
    assert f.home_set_probability == pytest.approx(0.5685127848578648, abs=1e-12)
    assert sum(f.scorelines.values()) == pytest.approx(1.0)
    assert f.scorelines[3, 0] == pytest.approx(0.18374719030470826)
    p = {(m.kind, m.side, m.line): m.probability for m in f.markets}
    assert p["winner", "home", None] == pytest.approx(0.6268625334903943)
    assert p["set_handicap", "home", 1.5] == pytest.approx(0.7826510774532165)
    assert p["set_handicap", "home", -1.5] == pytest.approx(0.4216008806090198)
    assert p["set_handicap", "away", -1.5] == pytest.approx(0.2173489225467835)
    assert p["set_handicap", "away", 1.5] == pytest.approx(0.5783991193909802)
    assert p["total_sets", "over", 3.5] == pytest.approx(0.7359179949330598)
    assert p["total_sets", "under", 4.5] == pytest.approx(0.6389498031558034)


def test_cutoff():
    game, past = parse_game(raw()), history()
    assert forecast(game, past[:-1]) is None
    assert forecast(game, past[:3] + past[4:]) is None  # home only seven
    assert forecast(game, past[:4] + past[5:]) is None  # away only seven
    for extra in (
        replace(past[-1], kickoff=START - timedelta(hours=18)),  # prior UTC day, same Zurich day
        replace(past[-1], kickoff=START + timedelta(days=1)),
        replace(past[-1], kickoff=START - timedelta(days=366)),
        replace(past[-1], league_id=66),
        replace(past[-1], periods=()),
        parse_game(raw(40, 1, 2, 3, 0, 1)),  # repeated ID, different day
        parse_game(raw(1, 2, 1, 3, 1, 70)),  # reversed pairing on same day
    ):
        assert forecast(game, [*past[:-1], extra]) is None
    assert forecast(game, past + [past[-1]]) is None  # discard both copies
    assert forecast(game, past, observed_at=past[0].kickoff) is None
    assert forecast(game, past, observed_at=START) is None
    assert forecast(game, past, observed_at=START.replace(tzinfo=None)) is None
    assert forecast(game, past, observed_at=START - timedelta(minutes=1)) is not None


@pytest.mark.parametrize("revision", [
    pytest.param({"periods": ()}, id="ns-same-id"),
    pytest.param({"periods": (), "game_id": 23}, id="ns-same-pair-only"),
    pytest.param({"game_id": 23, "home_id": 3, "away_id": 1}, id="ft-simultaneous-team"),
    pytest.param({"game_id": 23, "home_id": 2, "away_id": 3, "periods": ()}, id="ns-simultaneous-team"),
    pytest.param({"kickoff": START - timedelta(days=366)}, id="ft-before-window"),
    pytest.param({"kickoff": START - timedelta(hours=21)}, id="ft-after-observation"),
])
def test_conflicting_revision_invalidates_eighth_game_before_cutoff(revision):
    game, past = parse_game(raw()), history()
    conflict = replace(past[-1], **revision)
    observed = START - timedelta(hours=22)
    assert forecast(game, [*past, conflict], observed_at=observed) is None
    # A different league's identity namespace must not affect these eight games.
    other = replace(conflict, league_id=66)
    assert forecast(game, [other, *past], observed_at=observed) is not None


def test_simultaneous_target_against_another_opponent_is_ambiguous_in_its_league_only():
    game, past = parse_game(raw()), history()
    other = parse_game(raw(home=2, away=3, game_id=11))
    assert forecast(game, [other, *past]) is None
    assert forecast(game, [replace(other, league_id=66), *past]) == forecast(game, past)


def test_conflicting_fixture_or_disconnected_teams():
    game, past = parse_game(raw()), history()
    assert forecast(game, [*past, replace(past[-1], game_id=game.game_id)]) is None
    assert forecast(game, [*past, replace(game, game_id=11)]) is None
    disconnected = [
        parse_game(raw(i, team, team + 10, 3, 1, 20 * team + i))
        for team in (1, 2) for i in range(1, 9)
    ]
    assert forecast(game, disconnected) is None


def test_parse_api_and_bo5_tiebreak_deuce():
    data = raw(wins=2, losses=3)
    data["periods"]["first"] = {"home": 26, "away": 24}
    data["periods"]["fifth"] = {"home": 16, "away": 18}
    data["league"]["season"] = "2026"
    g = parse_game(data)
    assert (g.status, g.week, g.season, g.league_id, g.kickoff) == ("FT", "Quarter-finals", 2026, 97, START)
    assert (g.home_id, g.away_id, g.home_name, g.away_name) == (1, 2, "Civitanova", "Padova")
    assert (g.home_sets, g.away_sets, g.periods[-1]) == (2, 3, (16, 18))
    ns = parse_game(raw())
    assert ns.status == "NS" and not ns.periods and ns.home_sets is None and ns.away_sets is None


@pytest.mark.parametrize("path,value", [
    ("periods.first.home", None), ("periods.first.home", True),
    ("periods.first.home", 24), ("periods.first.away", 26),
    ("periods.fifth.home", 25), ("periods.fifth.away", 14),
    ("periods.third.away", -1), ("periods.second", None),
    ("scores.home", 2), ("scores.away", 1), ("scores.home", 3.0),
    ("status.short", "PST"), ("status.short", "NS"), ("timestamp", 1),
    ("date", START.replace(tzinfo=None).isoformat()), ("id", False), ("id", -1),
    ("teams.home.id", 2), ("teams.home.id", True), ("teams.away.name", " "),
    ("league.id", 12), ("league.season", None),
])
def test_bad_game_not_evidence(path, value):
    data = raw(4, 1, 2, 3, 2, 95)
    field = data
    *parents, key = path.split(".")
    for parent in parents:
        field = field[parent]
    field[key] = value
    assert parse_game(data) is None


def test_no_spurious_or_post_clinch_sets_or_started_ns():
    data = raw(wins=3, losses=0)
    data["periods"]["fourth"] = {"home": 25, "away": 0}
    assert parse_game(data) is None
    data["scores"]["away"] = 1
    data["periods"]["fourth"] = {"home": 0, "away": 25}
    assert parse_game(data) is None
    data = raw()
    data["periods"]["first"]["home"] = 1
    assert parse_game(data) is None
    data = raw()
    data["scores"]["home"] = 1
    assert parse_game(data) is None
