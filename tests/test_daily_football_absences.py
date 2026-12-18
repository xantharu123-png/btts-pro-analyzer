"""Offline integration: real provider normalization, archive and selection, no name joins."""
from dataclasses import replace
from datetime import timedelta

import pytest

from context_observations import append_observation_batch
from context_sources.football import _detail_event, normalize_football_context
from daily3_selection import daily3_choices
from daily_accumulators import eligible_combo_legs
from test_daily3_selection import NOW, _admitted_football


@pytest.fixture
def archive(tmp_path, monkeypatch):
    path = tmp_path / "context_models.db"
    monkeypatch.setattr("runtime_paths.CONTEXT_MODEL_DB_PATH", path)
    return path


def detail(fid, kickoff, *, past=False):
    return dict(fixture=dict(id=fid, date=kickoff.isoformat(), status=dict(short="FT" if past else "NS")),
                teams=dict(home=dict(id=2), away=dict(id=4 if past else 3)), league=dict(id=39))


def store(db, fixture, when, *, injuries=(), past=False, lineup=False):
    rows = normalize_football_context(_detail_event(fixture), injuries=list(injuries),
        lineups=[fixture] if lineup else [], appearances=[fixture] if past else [], observed_at=when)
    append_observation_batch(db, tuple((row, when) for row in rows))


def absence(db, *, status="Missing Fixture", when=NOW, player=10, start=3, team=2):
    fixture = detail(1, NOW+timedelta(hours=start))
    rows = [] if status is None else [dict(fixture=fixture["fixture"], league=fixture["league"],
        team=dict(id=team), player=dict(id=player, type=status, reason="Injury"))]
    store(db, fixture, when, injuries=rows)


def pick(key):
    s = _admitted_football(1, key, probability=.55)
    ev = s.analysis_evidence
    ev["context"]["injuries"]["home_missing"] = 1
    ev["basis"]["customer_recent_results"] = dict(
        schema="football-recent-results-v1", fixture_id=1, home_id=2, away_id=3,
        model_scope="same_competition", scheduled_start=s.scheduled_start, as_of=s.input_cutoff_at,
        home=[dict(fixture_id=100+i, played_at=(NOW-timedelta(days=7*i)).isoformat(),
                   opponent_id=4, opponent="Anderes Team", competition="Liga", venue="home",
                   scored=1, conceded=0) for i in (1, 2, 3)], away=[])
    return replace(s, source="automated_wettfinder_forecast")


def history(db, roles, *, player=10, goals=None):
    for i, role in enumerate(roles, 1):
        started = NOW-timedelta(days=7*i)
        fixture = detail(100+i, started, past=True)
        fixture["players"] = [dict(team=dict(id=2), players=[
            dict(player=dict(id=player), statistics=[dict(goals=goals, games=dict(
                substitute=False, minutes=90, position=role))])])]
        store(db, fixture, started+timedelta(hours=2), past=True)


def check(key, *, accepted):
    s = pick(key)
    singles = daily3_choices([s], now=NOW)
    legs = eligible_combo_legs([s], as_of=NOW, target_day=NOW.date(), public=True)
    assert [item.signal.probability for item in singles] == ([.55] if accepted else [])
    assert [item['probability'] for item in legs] == ([.55] if accepted else [])
    assert s.probability == .55


@pytest.mark.parametrize("role, market, accepted", [
    ("F", "HOME_OVER_0_5", False), ("F", "AWAY_OVER_0_5", True),
    ("F", "HOME_UNDER_1_5", True), ("F", "RESULT_HOME", False),
    ("F", "RESULT_AWAY", True), ("F", "DC_1X", False), ("F", "DC_X2", True),
    ("F", "BTTS_YES", False), ("F", "BTTS_NO", True),
    ("G", "AWAY_UNDER_1_5", False), ("G", "HOME_OVER_0_5", True),
    ("D", "TOTAL_UNDER_2_5", False), ("D", "TOTAL_OVER_2_5", True),
    ("D", "RESULT_AWAY", True), ("G", "RESULT_HOME", False),
])
def test_regular_absence_depends_on_side_and_market(archive, role, market, accepted):
    history(archive, [role, role])
    absence(archive)
    check(market, accepted=accepted)


@pytest.mark.parametrize("options", [
    dict(player=11), dict(team=3), dict(status="Questionable"), dict(status="Doubtful"),
    dict(start=4), dict(when=NOW+timedelta(seconds=1)), dict(when=NOW-timedelta(days=2)),
])
def test_wrong_identity_clock_and_unconfirmed_absences_do_not_count(archive, options):
    history(archive, ["F", "F"])
    absence(archive, **options)
    check("RESULT_HOME", accepted=True)


def test_latest_team_report_can_withdraw_a_player(archive):
    history(archive, ["F", "F"])
    absence(archive, when=NOW-timedelta(minutes=2))
    check("HOME_OVER_0_5", accepted=False)
    absence(archive, status=None)
    check("HOME_OVER_0_5", accepted=True)


def test_one_start_is_not_a_regular_role(archive):
    history(archive, ["F"])
    absence(archive)
    check("RESULT_HOME", accepted=True)


def test_confirmed_lineup_overrules_older_absence_for_same_player(archive):
    history(archive, ["F", "F"])
    absence(archive, when=NOW-timedelta(minutes=3))
    check("HOME_OVER_0_5", accepted=False)
    fixture = detail(1, NOW+timedelta(hours=3))
    fixture["lineups"] = [dict(team=dict(id=2), substitutes=[],
        startXI=[dict(player=dict(id=n, pos="F")) for n in range(10, 21)])]
    rows = normalize_football_context(_detail_event(fixture), injuries=[],
        lineups=[fixture], appearances=[], observed_at=NOW)
    append_observation_batch(archive, tuple((r, NOW) for r in rows if r["kind"] == "confirmed_lineup"))
    check("HOME_OVER_0_5", accepted=True)


@pytest.mark.parametrize("goals, accepted", [
    (None, True), ({"total": 0, "assists": 0}, True),
    ({"total": 1}, False), ({"assists": 1}, False), ({"assists": True}, True),
])
def test_midfield_needs_actual_contributions_not_just_position(archive, goals, accepted):
    history(archive, ["M", "M"], goals=goals)
    absence(archive)
    check("HOME_OVER_0_5", accepted=accepted)
    check("AWAY_UNDER_1_5", accepted=True)


def test_absent_archive_schema_is_not_an_injury_veto(archive):
    archive.touch()
    check("HOME_OVER_0_5", accepted=True)


def test_missing_card_form_does_not_hide_native_roster_evidence(archive):
    history(archive, ["F", "F"])
    absence(archive)
    signal = pick("HOME_OVER_0_5")
    signal.analysis_evidence["basis"].pop("customer_recent_results")
    assert not daily3_choices([signal], now=NOW)
    assert not eligible_combo_legs([signal], as_of=NOW, target_day=NOW.date(), public=True)


def test_no_cross_provider_joins_even_with_identical_numeric_ids(archive):
    from daily_football_absences import daily_football_allowed
    history(archive, ["F", "F"])
    absence(archive)
    signal = pick("RESULT_HOME")
    assert not daily_football_allowed(signal, NOW, {})
    assert not daily_football_allowed(replace(signal, fixture_source="api-football"), NOW, {})
    assert daily_football_allowed(replace(signal, fixture_source="other-provider"), NOW, {})


@pytest.mark.parametrize("key", ["CORNERS_OVER_9_5", "YELLOW_OVER_3_5", "TOTAL_RANGE_1_3", "DC_12"])
def test_non_directional_or_unrelated_markets_have_no_injury_adjustment(key):
    from daily_football_absences import _adverse_axes, market_spec_for_projection
    assert market_spec_for_projection(key) is not None
    assert not _adverse_axes(key)


def test_native_history_lookup_uses_the_partial_index(archive):
    import sqlite3
    from contextlib import closing
    history(archive, ["G"])
    with closing(sqlite3.connect(archive)) as db:
        plan = db.execute("""EXPLAIN QUERY PLAN SELECT event_key FROM context_observations
            WHERE source='api-football' AND kind='appearance' AND subject_id=? AND observed_at>=?""",
            ("api-football:player:10", NOW.isoformat())).fetchall()
    assert any("SEARCH" in row[-1] and "context_football_player_games" in row[-1] for row in plan)


def test_lone_current_start_does_not_reuse_two_stale_starts(archive):
    for i in (1, 5, 6):
        started = NOW-timedelta(days=7*i)
        fixture = detail(100+i, started, past=True)
        fixture["players"] = [dict(team=dict(id=2), players=[
            dict(player=dict(id=10), statistics=[dict(games=dict(
                substitute=False, minutes=90, position="F"))])])]
        store(archive, fixture, started+timedelta(hours=2), past=True)
    absence(archive)
    check("HOME_OVER_0_5", accepted=True)


@pytest.mark.parametrize("hours, automatic, accepted", [
    (12, True, True), (24, True, True), (24.01, True, False),
    (12, False, False), (-.1, True, False),
])
def test_public_daily_legs_share_automatic_doublebet_context_clock_only(archive, hours, automatic, accepted):
    signal = pick("RESULT_HOME")
    ctx = signal.analysis_evidence["context"]
    ctx.pop("injuries")
    for axis in ("weather", "h2h"):
        ctx[axis]["checked_at"] = (NOW-timedelta(hours=hours)).isoformat()
    if not automatic:
        signal = replace(signal, source="persisted_model")
    assert bool(daily3_choices([signal], now=NOW)) is accepted
    assert bool(eligible_combo_legs([signal], as_of=NOW, target_day=NOW.date(), public=True)) is accepted
    assert not eligible_combo_legs([signal], as_of=NOW, target_day=NOW.date(), public=False)


@pytest.mark.parametrize("axis", ["weather", "h2h"])
def test_daily_leg_does_not_relax_missing_weather_or_h2h(archive, axis):
    signal = pick("RESULT_HOME")
    ctx = signal.analysis_evidence["context"]
    ctx.pop("injuries")
    ctx.pop(axis)
    assert not daily3_choices([signal], now=NOW)
    assert not eligible_combo_legs([signal], as_of=NOW, target_day=NOW.date(), public=True)


def test_no_blanket_veto_or_bonus_for_missing_injury_data(archive):
    for market in ("RESULT_HOME", "HOME_OVER_0_5", "TOTAL_UNDER_2_5"):
        check(market, accepted=True)
    assert not archive.exists()


@pytest.mark.parametrize("record", [None, {}, {"status":"unavailable", "availability":"provider_unavailable"}])
def test_null_report_is_neutral_not_a_clean_bill_of_health(archive, record):
    signal = pick("RESULT_HOME")
    signal.analysis_evidence["context"]["injuries"] = record
    choice, = daily3_choices([signal], now=NOW)
    assert '0/0' not in choice.caution
    leg, = eligible_combo_legs([signal], as_of=NOW, target_day=NOW.date(), public=True)
    assert leg["probability"] == .55


@pytest.mark.parametrize("record", [
    {"availability":"invalid", "status":"unavailable"},
    {"coverage_available":False, "status":"blocked"},
    {"availability":"not_covered", "coverage_available":True},
    {"coverage_available":False, "home_missing":2, "away_missing":0},
    {"status":"unavailable", "availability":"not_covered", "material_vetoes":["player"]},
])
def test_malformed_or_vetoed_is_not_absent(archive, record):
    signal = pick("RESULT_HOME")
    signal.analysis_evidence["context"]["injuries"] = record
    assert not daily3_choices([signal], now=NOW)
    assert not eligible_combo_legs([signal], as_of=NOW, target_day=NOW.date(), public=True)
