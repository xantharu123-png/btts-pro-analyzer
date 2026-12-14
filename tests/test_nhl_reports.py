"""Provider-shaped samples, real B1 and comparison; no HTTP."""
from datetime import timedelta
import json

import pytest

from context_observations import append_bounded_observation_batch
from context_sources.nhl import append_nhl_boxscore_batch
from test_nhl_capture import NOW, body, event
from test_nhl_comparison import full_box
from nhl_comparison import measure

START = NOW + timedelta(hours=4)
GAME = 2026020045
DAY = "2026-10-16"  # New York, not the UTC start date.


def availability(game=str(GAME), home="13", away="16"):
    return [dict(game_id=game, game_date=DAY, season="20262027", team_id=team, team="club",
                 captured_at=(NOW-timedelta(minutes=5)).isoformat(), capture_type="live",
                 eligible_pregame="1", review_required="false", player_id=pid, player_name="Private",
                 reported_category=status, injury_detail="Diagnosis", player_id_resolved="true")
            for team, pid, status in [(home, "88", "projected"), (home, "48", "suspended"),
                                      (away, "44", "projected"), (away, "12", "injured"),
                                      (away, "11", "scratched")]]


def test_independent_team_captures_must_be_coherent_per_team():
    from context_sources.nhl_reports import receipts
    feed = availability()
    for row in feed[:2]:
        row["captured_at"] = (NOW-timedelta(minutes=4)).isoformat()
    args = ([reports()[0]], None, feed, NOW)
    assert len(receipts(*args, injury_source="playerwon")) == 1
    feed[0]["captured_at"] = NOW.isoformat()
    assert not receipts(*args, injury_source="playerwon")


def test_availability_receipt_scoped_and_separate_from_puck(context):
    from context_sources.nhl_reports import receipts
    path, read = context
    batch = receipts([reports()[0]], None, availability()+availability("2026020001"), NOW,
                     injury_source="playerwon")
    assert len(batch) == 1 and batch[0][0]["payload"]["values"] == [[48], [12]]
    assert not any(w in str(batch) for w in ("Private", "Diagnosis"))
    append_bounded_observation_batch(path, batch, max_new_payload_bytes=100_000)
    assert read()["reported_absence_share"] == pytest.approx(1/18)
    assert read()["listed_out_share"] is None
    assert read(NOW)["reported_absence_share"] is None
    assert read(away_team_id="27")["reported_absence_share"] is None


@pytest.mark.parametrize("bad", [dict(review_required="1"), dict(eligible_pregame="0"),
    dict(player_id_resolved="no"), dict(player_id="44"), dict(team_id="72"),
    dict(capture_type="backfill"), dict(captured_at=START.isoformat()), dict(season="20252026"),
    dict(game_date="2026-10-15"), dict(reported_category="maybe"), None])
def test_unusable_report_does_not_mean_healthy(bad):
    from context_sources.nhl_reports import receipts
    people = availability()
    if bad is None:
        people = people[2:]
    else:
        people[3].update(bad)
    assert not receipts([reports()[0]], None, people, NOW, injury_source="playerwon")


def reports():
    row = dict(provider_event_id=str(GAME), scheduled_start=START.isoformat(),
               competitor_a="FLA", competitor_b="CHI", competitor_a_id="13", competitor_b_id="16")
    starter = dict(nhl_player_id=900, name="A Goalie", externally_confirmed=True,
                   start_probability=1.0, last_start_date="2026-10-14")
    game = dict(nhl_game_id=GAME, start_time=START.isoformat(), home_team="FLA", away_team="CHI",
                game_projection={"home_win_probability": .01},
                goalies=dict(home=dict(starter=None, alternatives=[], starter_projection=None),
                             away=dict(starter=starter, alternatives=[], starter_projection=None)))
    goalies = dict(schema_version="1.0", projection_source="nhl_fantasy_data_models", date=DAY,
                   generated_at=(NOW-timedelta(minutes=1)).isoformat(), games=[game])
    player = dict(player_id=12, team="CHI", status="Out", injury="Lower Body", entry_date=DAY,
                  expected_return="2026-10-18", name="Private", status_since=DAY)
    injuries = dict(date=DAY, captured_at="2026-10-16T10:07:39Z", count=2,
                    injuries=[player, dict(player, player_id=11, status="Day-To-Day")])
    return row, goalies, injuries


def emit(path, row, goalies, injuries, at=NOW):
    from context_sources import nhl_reports
    batch = nhl_reports.receipts([row], goalies, injuries, at)
    if batch:
        append_bounded_observation_batch(path, batch, max_new_payload_bytes=100_000)
    return json.dumps([r for r, _ in batch])


@pytest.fixture
def context(tmp_path):
    path = tmp_path/"context.db"
    past = [full_box(21, 2), full_box(22, 1, keeper=901)]
    append_nhl_boxscore_batch(path, tuple((p, p["id"], NOW-timedelta(minutes=4)) for p in past),
                              max_new_payload_bytes=100_000)
    target = dict(event(body(45)), start_time=START.isoformat())
    history = [event(p, completed=True) for p in past]
    return path, lambda at=NOW+timedelta(seconds=1), **kw: measure(path, dict(target, **kw), history, at)["away"]


def test_real_factors_from_exact_teams_before_puck_drop_only(context):
    path, read = context
    payload = emit(path, *reports())
    assert not any(k in payload for k in ("Private", "Lower Body", "A Goalie", "home_win_probability"))
    facts = read()
    assert facts["starter_save_rate"] == .9
    assert facts["starter_seconds_72h"] == 3600
    assert facts["listed_out_share"] == pytest.approx(1/18)
    assert facts["out_share"] is None
    assert read(NOW)["starter_save_rate"] is None
    assert read(away_team_id="27")["listed_out_share"] is None
    assert read(start_time=(START+timedelta(minutes=15)).isoformat())["starter_save_rate"] is None


def test_new_unconfirmed_notice_withdraws_old_starter(context):
    path, read = context
    row, goalies, injuries = reports()
    emit(path, row, goalies, injuries)
    goalies["games"][0]["goalies"]["away"]["starter"]["externally_confirmed"] = False
    goalies["generated_at"] = (NOW+timedelta(seconds=2)).isoformat()
    emit(path, row, goalies, None, NOW+timedelta(seconds=3))
    assert read()["starter_save_rate"] == .9
    assert read(NOW+timedelta(minutes=1))["starter_save_rate"] is None


@pytest.mark.parametrize("conflict", ["moved", "swapped", "withdrawal_replayed"])
def test_new_conflict_invalidates_an_earlier_confirmed_starter(context, conflict):
    path, read = context
    row, goalies, _ = reports()
    emit(path, row, goalies, None)
    g = goalies["games"][0]
    if conflict == "moved":
        g["start_time"] = (START+timedelta(minutes=20)).isoformat()
    elif conflict == "swapped":
        g["home_team"], g["away_team"] = g["away_team"], g["home_team"]
    else:
        g["goalies"]["away"]["starter"]["externally_confirmed"] = False
    emit(path, row, goalies, None, NOW+timedelta(minutes=1))
    if conflict == "withdrawal_replayed":
        emit(path, row, reports()[1], None, NOW+timedelta(minutes=2))
    assert read()["starter_save_rate"] == .9
    assert read(NOW+timedelta(minutes=3))["starter_save_rate"] is None
    corrected = reports()[1]
    corrected["generated_at"] = (NOW+timedelta(minutes=4)).isoformat()
    emit(path, row, corrected, None, NOW+timedelta(minutes=5))
    assert read(NOW+timedelta(minutes=6))["starter_save_rate"] == .9


@pytest.mark.parametrize("change", ["flag", "probability", "id", "side", "opponent", "start", "late", "game", "dup"])
def test_ambiguous_or_unconfirmed_keeper_does_not_suppress_injuries(context, change):
    path, read = context
    row, goalies, injuries = reports()
    game = goalies["games"][0]
    starter = game["goalies"]["away"]["starter"]
    if change == "flag":
        starter["externally_confirmed"] = 1
    elif change == "probability":
        starter["start_probability"] = .8
    elif change == "id":
        starter["nhl_player_id"] = None
    elif change == "side":
        game["away_team"] = "CAR"
    elif change == "opponent":
        game["goalies"]["home"]["starter"] = starter
    elif change == "start":
        game["start_time"] = NOW.isoformat()
    elif change == "late":
        goalies["generated_at"] = START.isoformat()
    elif change == "game":
        game["nhl_game_id"] += 1
    else:
        goalies["games"].append(game)
    emit(path, row, goalies, injuries)
    assert read()["starter_save_rate"] is None
    assert read()["listed_out_share"] == pytest.approx(1/18)


@pytest.mark.parametrize("mode", ["yesterday", "partial", "unknown", "future", "dup", "empty", "no_feed"])
def test_incomplete_reports_are_not_zero_absences(context, mode):
    path, read = context
    row, goalies, injuries = reports()
    if mode == "yesterday":
        injuries.update(date="2026-10-15", captured_at="2026-10-15T10:00:00Z")
    elif mode == "partial":
        injuries["count"] = 3
    elif mode == "unknown":
        injuries["injuries"][0]["status"] = "Unclear"
    elif mode == "future":
        injuries["captured_at"] = START.isoformat()
    elif mode == "dup":
        injuries["injuries"][1]["player_id"] = 12
    elif mode == "empty":
        injuries.update(count=0, injuries=[])
    else:
        injuries = None
    emit(path, row, goalies, injuries)
    assert read()["listed_out_share"] is None
    assert read()["starter_save_rate"] == .9


def test_reported_keeper_out_no_longer_treated_as_confirmed(context):
    path, read = context
    row, goalies, injuries = reports()
    injuries["injuries"][0].update(player_id=900)
    emit(path, row, goalies, injuries)
    assert read()["starter_save_rate"] is None
    assert read()["listed_out_share"] == 0


def test_after_start_rejected(context):
    path, _ = context
    assert emit(path, *reports(), at=START) == "[]"
