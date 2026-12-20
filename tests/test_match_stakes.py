"""Sporting context is observed evidence, not a motivational probability adjustment."""
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta

import pytest

from ev_signal_sources import row_competition
from football_customer_facts import build_football_recent_results
from forecast_analysis import project_football_analysis
from test_forecast_analysis import NOW, _basis, _row, _signal
from test_football_recent_results import game
from wettfinder_surface import build_wettfinder_card


def _season(losses=2):
    """Alpha and Beta draw their reverse match, Alpha wins its other 32 games."""
    games = []
    for home in range(11, 29):
        for away in range(11, 29):
            if home == away or (home, away) == (11, 12):
                continue
            winner = min(home, away)
            if winner > 12 or (home, away) == (12, 11):
                winner = None
            if home == 12 and 13 <= away < 13 + losses:
                winner = away
            day = (2 * min(home, away) if max(home, away) == 28 else home + away) % 17
            age = 1 + 4 * (day + 17 * (home > away))
            result = game(1000 + len(games), home, away, (int(home == winner), int(away == winner)), age=age)
            result["league"] = {"id": 78, "season": 2029, "name": "Bundesliga"}
            games.append(result)
    games[0]["challenge_source"] = "football-data-results-only"
    games[0]["fixture"]["id"] = -7
    del games[0]["fixture"]["status"]
    return games


def _football(history, *, stage="Regular Season - 34", league=78, mutate=None):
    row = {**_row(), "model_scope": "same_competition"}
    fixture = {"fixture": {"id": 81, "date": row["scheduled_start"], "status": {"short": "NS"}},
               "teams": {"home": {"id": 11}, "away": {"id": 12}},
               "league": {"id": league, "round": stage, "season": 2029}}
    recent = build_football_recent_results(fixture, history, as_of=NOW - timedelta(hours=3),
                                           model_scope="same_competition")
    if mutate:
        mutate(recent)
    basis = {**_basis(row), "customer_recent_results": recent}
    row["analysis_evidence"] = project_football_analysis(row, model_basis=basis)
    return replace(_signal(row), competition=row_competition({"league_id": league}))


def _lines(signal, now=NOW):
    card = build_wettfinder_card(signal, now=now)
    assert card.model_probability == signal.probability
    assert hasattr(card, "stakes"), "Wettfinder lacks pre-match context"
    return " ".join(card.stakes)


def test_title_checks_all_rivals_including_games_in_hand_and_reachable_ties():
    games = _season()
    original = deepcopy(games)
    title = _lines(_football(games))
    assert "Alpha" in title and "Meister" in title and "rechnerisch" in title
    assert "97" in title and "94" in title and "Rotation" not in title
    assert games == original
    # One loss: Beta has 94 and can still reach 97.
    assert "Meister" not in _lines(_football(_season(losses=1)))
    # Low-ranked Gamma has only one recorded match. Its ceiling is above 97.
    sparse = [g for g in games if 13 not in [t["id"] for t in g["teams"].values()]]
    sparse.append(games[0])
    assert "Meister" not in _lines(_football(sparse))


def test_title_rejects_simultaneous_games_for_other_teams_even_across_venues():
    games = _season()
    fixtures = {(g["teams"]["home"]["id"], g["teams"]["away"]["id"]): g["fixture"] for g in games}
    fixtures[23, 19]["date"] = fixtures[19, 21]["date"]
    text = _lines(_football(games))
    assert "34. Spieltag" in text and "Meister" not in text


def test_title_rejects_reversed_result_contradicting_the_recorded_challenger_form():
    def flip_challenger_win(recent):
        assert any(r["opponent_id"] == 23 and r["venue"] == "home" and r["scored"] > r["conceded"]
                   for r in recent["away"])
        table = recent["stakes"]["table"]
        home, away = table["teams"].index(12), table["teams"].index(23)
        row = table["results"][home]
        assert row[away] == "H"
        table["results"][home] = row[:away] + "A" + row[away+1:]

    text = _lines(_football(_season(losses=1), mutate=flip_challenger_win))
    assert "34. Spieltag" in text and "Meister" not in text


@pytest.mark.parametrize("stage,league", [("Play-offs", 78), ("Final", 78), ("Regular Season - 34", 79)])
def test_format_phase_is_not_a_title(stage, league):
    text = _lines(_football(_season(), stage=stage, league=league))
    assert any(phase in text for phase in ("Play-off", "Finale", "34. Spieltag"))
    assert "Meister" not in text


@pytest.mark.parametrize("damage", ["future", "duplicate", "changed", "same_pair", "format", "wrong_league",
                                    "conflicting_season", "foreign_team_id"])
def test_no_leakage_or_ambiguous_standings(damage):
    history = _season()
    if damage == "future":
        history[0]["fixture"]["date"] = NOW.isoformat()
    elif damage == "format":
        history[1]["league"]["round"] = "Playoffs"
    elif damage == "foreign_team_id":
        for match in history:
            for team in match["teams"].values():
                if team["id"] == 22:
                    team["id"] = -22
    elif damage != "wrong_league":
        other = deepcopy(history[1])
        if damage == "changed":
            other["fixture"]["status"]["short"] = "PST"
        if damage == "conflicting_season":
            other["league"]["season"] = 2028
        if damage == "same_pair":
            other["fixture"]["id"] = 900
        history.append(other)
    signal = _football(history)
    if damage == "wrong_league":
        signal = replace(signal, competition=row_competition({"league_id": 79}))
    assert "Meister" not in _lines(signal)


def test_missing_or_invalid_standings_do_not_hide_the_model_or_fabricate_a_title():
    def corrupt(row):
        assert "stakes" in row
        row["stakes"]["table"]["teams"][0] = True

    assert "Meister" not in _lines(_football(_season(), mutate=corrupt))
    assert "Meister" not in _lines(_football([]))
    assert "Meister" not in _lines(_football(_season()), now=NOW + timedelta(hours=4))


def test_standings_survive_the_saved_wettfinder_loader_without_touching_the_publication(tmp_path):
    import json
    from ev_signal_sources import _minimum_odds, automated_wettfinder_snapshot
    from test_ev_signal_sources import _automatic_document, _automatic_model_row

    row = {**_automatic_model_row(81), **_row("AWAY_UNDER_2_5", probability=.673364),
           "league_id": 78, "model_scope": "same_competition", "probability_haircut": .08}
    row["minimum_odds"] = _minimum_odds(row["probability"], row["probability_haircut"])
    row["analysis_evidence"] = project_football_analysis(row, model_basis=_basis(row))
    document = _automatic_document([row])
    history = _football(_season()).analysis_evidence["basis"]["customer_recent_results"]
    document["football"]["football_recent_results"] = {"81": history}
    path = tmp_path / "wettfinder_latest.json"
    data = json.dumps(document)
    path.write_text(data, encoding="utf-8")
    signal, = automated_wettfinder_snapshot(path, now=NOW).forecasts
    assert "rechnerisch Meister" in _lines(signal)
    assert signal.probability == .673364 and path.read_text(encoding="utf-8") == data


def test_football_h2h_requires_opponent_id_and_current_absences_use_only_observed_counts():
    previous = game(92, home=12, away=11, score=(1, 3))
    same_name = game(93, home=11, away=999, score=(7, 2))
    same_name["teams"]["away"]["name"] = "Beta"
    signal = _football([previous, same_name, game(94, home=11, away=12, score=(5, 0), age=-1)])
    text = _lines(signal)
    assert "Direktes Duell" in text and "Alpha 3:1 Beta" in text
    assert "7:2" not in text and "5:0" not in text
    assert "Ausfälle" in text and "8" in text and "2" in text and "NEVER" not in text
    assert "Ausfälle" not in _lines(signal, now=NOW + timedelta(hours=2))


def test_mapped_statusless_csv_duel_keeps_its_negative_id_and_home_orientation():
    previous = game(-92, home=12, away=11, score=(1, 3))
    del previous["fixture"]["status"]
    previous["challenge_source"] = "football-data-results-only"
    previous["league"] = {"id": 78, "season": 2029, "name": "Football-Data 78"}
    signal = _football([previous])
    assert "Alpha 3:1 Beta" in _lines(signal)
    recent = signal.analysis_evidence["basis"]["customer_recent_results"]
    assert recent["home"][0]["fixture_id"] == recent["away"][0]["fixture_id"] == -92


def test_conflicting_absences_do_not_reach_the_short_card_even_when_fresh():
    signal = _football([])
    signal.analysis_evidence["context"]["conflicting"] = True
    text = _lines(signal)
    assert "34. Spieltag" in text and "Ausfälle" not in text


@pytest.mark.parametrize("home,away,show_summary", [(0, 0, False), (1, 0, True), (0, 1, True)])
def test_absence_summary_requires_a_reported_absence_but_details_keep_zero_counts(home, away, show_summary):
    signal = _football([])
    signal.analysis_evidence["context"]["injuries"].update(home_missing=home, away_missing=away)
    card = build_wettfinder_card(signal, now=NOW)

    counts = f"{home} Heim · {away} Gast"
    fact = next(f for f in card.compact_analysis.facts if f.label == "Ausfälle")
    assert not fact.warning and fact.value == counts
    assert "34. Spieltag" in card.stakes
    summaries = [line for line in card.stakes if "Ausfälle" in line]
    assert summaries == ([f"Gemeldete Ausfälle: {counts}"] if show_summary else [])


@pytest.mark.parametrize("sport,score", [("basketball", "127:100"), ("ice_hockey", "4:2")])
def test_sports_native_final_scores_with_identity_and_date(sport, score):
    from test_team_sport_forecasts import NOW as clock, _signal_and_input
    from test_wettfinder_surface import _hockey_signals

    signal = _hockey_signals()[1][0] if sport == "ice_hockey" else _signal_and_input()[0]
    text = _lines(signal, now=clock)
    assert "Direktes Duell" in text and "29.07.2026" in text and score in text
    assert "Meister" not in text


def test_sports_tennis_preserves_tournament_date_and_both_players_without_fake_meetings():
    from test_sports_editorial import editorial_tennis

    signal = editorial_tennis(now=NOW)
    assert "Duell" not in _lines(signal)
    players = signal.context_evidence["match_statistics"]["players"]
    players["a"]["surface_results"][0].update(opponent=signal.competitor_b, date_kind="tournament_date")
    players["b"]["surface_results"][0].update(opponent=signal.competitor_a, score="2:1",
                                             date_kind="tournament_date")
    text = _lines(signal)
    assert "Duell" in text and "Turnierdatum" in text and "1:2" in text
    players["b"]["surface_results"][0]["score"] = "2:0"
    assert "Duell" not in _lines(signal)


def test_sports_esports_bound_series_goal_not_guessed_from_sport_or_text():
    from test_wettfinder_surface import _signal as example

    signal = example("55", sport="E-Sport")
    assert not _lines(signal)
    signal.context_evidence["series_type"] = 3
    text = _lines(signal)
    assert "Best of 3" in text and "2" in text
    signal.context_evidence["provider_event_id"] = "56"
    assert not _lines(signal)
    assert not _lines(replace(signal, sport="Cricket"))


def test_sports_handball_reads_only_this_published_run_and_orients_the_score(tmp_path, monkeypatch):
    import json
    from handball_pilot import run_europe
    from handball_publication import read_handball_model_selections
    from test_handball_publication import NOW as clock, Feed
    from wettfinder_surface import build_handball_wettfinder_card

    monkeypatch.setenv("BETBOY_HANDBALL_PILOT", "1")
    run_europe(Feed(), directory=tmp_path, clock=lambda: clock)

    def selection():
        picks = read_handball_model_selections(now=clock, directory=tmp_path)
        return next(pick for pick in picks if pick.event_id.startswith("DE:"))

    pick = selection()
    text = " ".join(build_handball_wettfinder_card(pick).stakes)
    assert "Home DE 23:33 Away DE" in text and "07.11.2026" in text
    path = tmp_path / "handball_pilot_2026.json"
    data = json.loads(path.read_bytes())
    data["study_input"]["observed_at"] = (clock + timedelta(hours=1)).isoformat()
    path.write_text(json.dumps(data), encoding="utf-8")
    assert not build_handball_wettfinder_card(selection()).stakes
    assert selection().probability == pick.probability


def test_sports_volleyball_series_phase_and_next_league_date_without_title():
    import match_stakes
    from test_volleyball_model import history, raw
    from volleyball_daily import VolleyballCard
    from volleyball_model import forecast, parse_game

    assert hasattr(match_stakes, "volleyball_stakes")
    fixture = parse_game(raw())
    fit = forecast(fixture, history())
    later = replace(fixture, game_id=150, away_id=3, away_name="Milano", kickoff=fixture.kickoff+timedelta(days=2))
    card = VolleyballCard(fixture, fit, fit.markets, fixture.kickoff-timedelta(hours=2), later)
    text = " ".join(match_stakes.volleyball_stakes(card))
    assert "Viertelfinale" in text and "4:2" in text and "Milano" in text and "12.10." in text
    assert "Meister" not in text
    assert "Milano" not in " ".join(match_stakes.volleyball_stakes(replace(card, next_away=later, next_home=None)))
    assert not match_stakes.volleyball_stakes(replace(card, observed_at=fixture.kickoff))


def test_wettfinder_renders_stakes_once_and_follow_up_requires_a_single_native_fixture(monkeypatch):
    import app
    from test_workflow_integrity import _RecordingStreamlit
    from wettfinder_surface import WettfinderFixtureGroup

    first = build_wettfinder_card(_football(_season()), now=NOW)
    group = WettfinderFixtureGroup("pre", "Alpha vs Beta", (first,))
    later = replace(first, key="next", fixture_id=82, home_team="Later", home_team_id=99,
                    scheduled_start=(NOW + timedelta(hours=32)).isoformat())

    def render(*rows):
        view = _RecordingStreamlit()
        monkeypatch.setattr(app, "st", view)
        app._render_wettfinder_game(group, {c.key: (None, c) for c in (first, *rows)}, set())
        return " ".join(text for kind, text in view.messages if kind == "caption")

    text = render(later, replace(later, key="second-market"))
    assert text.count("rechnerisch Meister") == 1
    assert text.count("gegen Later") == 1 and "Beta" in text
    assert "gegen Later" not in render(replace(later, away_team_id=77))
    assert "gegen Later" not in render(replace(later, fixture_source="Other"))
    assert "gegen Later" not in render(replace(later, fixture_id=81))
    assert "gegen Later" not in render(later, replace(later, key="conflict", home_team_id=88))


def test_sports_cricket_only_scheduled_format_and_further_native_match(monkeypatch):
    from datetime import UTC, datetime
    import app
    from test_workflow_integrity import _RecordingStreamlit

    clock = datetime.now(UTC)
    day = app.zurich_today()
    scope = app._multi_sport_scope_key("Cricket", None, day, day + timedelta(days=2))
    game = dict(source="Cricbuzz", status="upcoming", team1="North", team2="West", match_id=7,
                team1_id="10", team2_id="11", start_time=(clock + timedelta(hours=3)).isoformat(), format="t20")
    later = dict(game, match_id=8, team1_id="15", team1="East",
                 start_time=(clock + timedelta(hours=27)).isoformat())
    snapshot = {"scanned_at": clock.isoformat(), "items": [game, later]}
    screen = _RecordingStreamlit({"multi_sport_snapshots": {scope: snapshot}})
    monkeypatch.setattr(app, "st", screen)
    monkeypatch.setattr(app, "_job_key", lambda name: name)
    monkeypatch.setattr(app.scan_jobs, "get_job", lambda key: {"state": "idle"})
    monkeypatch.setattr(app, "render_model_selection", lambda *args, **kwargs: None)

    def render():
        screen.messages.clear()
        app.render_multi_sport("Cricket", day, day + timedelta(days=2))
        return " ".join(text for kind, text in screen.messages if kind == "caption")

    text = render()
    assert "Nur Spielplan" in text and "T20" in text and "gegen East" in text
    later["team2_id"] = ""
    assert "gegen East" not in render()
    game["start_time"] = (clock - timedelta(hours=1)).isoformat()
    assert "T20" not in render()
