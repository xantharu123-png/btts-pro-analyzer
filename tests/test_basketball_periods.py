"""Offline checks: section evidence must never become a forecast input."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from scanners import completed_history as history, nba_slate

NOW = datetime(2026, 12, 14, 2, 45, tzinfo=timezone.utc)
START = "2026-12-13T02:00:00Z"
H, A = [24, 25, 28, 23, 10], [19, 31, 19, 31, 7]
PAIRS = [[24, 19], [25, 31], [28, 19], [23, 31]]


def espn():
    def side(label, points):
        return dict(homeAway=label, team=dict(abbreviation=label, id=label),
                    score=str(sum(points)), linescores=[
                        dict(value=float(v), displayValue=str(v), period=i)
                        for i, v in enumerate(points, 1)])
    return dict(id="42", date=START, status=dict(period=5, type=dict(completed=True, state="post")),
                competitors=[side("away", A), side("home", H)])


def save(store, game):
    [row] = history.parse_espn_results(dict(events=[dict(competitions=[game])]))
    store.record("ESPN", "day", [row])
    return row


def read(store, at=NOW):
    from scanners.basketball_periods import read_periods
    return read_periods(store.path, at)


@pytest.fixture
def store(tmp_path):
    return history.CompletedHistoryStore(tmp_path / "history.db", clock=lambda: NOW)


def test_espn_scores_separate_from_final_and_as_of(store):
    row = save(store, espn())
    with closing(sqlite3.connect(store.path)) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='basketball_periods_v1'").fetchone()
        payload, = conn.execute("SELECT payload FROM history_result_revisions").fetchone()
    assert '"quarters"' not in payload and json.loads(payload) == row
    assert read(store, NOW-timedelta(seconds=1)) == []
    [r] = read(store)
    assert r["quarters"] == PAIRS and r["overtime"] == [[10, 7]] and r["status"] == "complete"
    assert r["period_count"] == 5 and r["provider"] == "ESPN" and r["event_id"] == "42"
    assert r["home_score"] == 110 and r["away_score"] == 107


@pytest.mark.parametrize("fault", ["sum", "short", "period", "number", "tie", "fraction", "bool",
                                   "impossible_ot", "multiple", "mixed", "null", "disagree"])
def test_malformed_periods_never_damage_the_final(store, fault):
    g = espn()
    away, home = g["competitors"]
    lines = home["linescores"]
    if fault == "sum":
        lines[0].update(value=23, displayValue="23")
    if fault == "short":
        lines.pop()
    if fault == "period":
        g["status"]["period"] = 4
    if fault == "number":
        lines[1]["period"] = 1
    if fault == "tie":
        lines[3].update(value=24, displayValue="24")
        lines[4].update(value=9, displayValue="9")
    if fault == "fraction":
        lines[2]["value"] = 28.01
    if fault == "bool":
        lines[0]["period"] = True
    if fault == "impossible_ot":
        g["status"]["period"] = 6
        lines.append(dict(value=0, period=6))
        away["linescores"].append(dict(value=0, period=6))
    if fault == "multiple":
        home["periods"] = H
    if fault == "mixed":
        del lines[1]["period"]
    if fault == "null":
        lines[1] = None
    if fault == "disagree":
        lines[3]["displayValue"] = "99"
    save(store, g)
    [final] = store.read(["ESPN"], NOW.date()-timedelta(days=2), NOW.date())
    assert final["home_score"] == 110
    [r] = read(store)
    assert r["status"] == "invalid" and not r["quarters"] and not r["overtime"]


def test_later_detail_does_not_retimestamp_final_or_survive_withdrawal(store):
    game = espn()
    for team in game["competitors"]:
        team.pop("linescores")
    save(store, game)
    t = NOW+timedelta(hours=1)
    store.clock = lambda: t
    save(store, espn())
    assert read(store)[0]["status"] == "count_only"
    assert read(store, t)[0]["quarters"] == PAIRS
    assert store.read(["ESPN"], NOW.date()-timedelta(days=2), NOW.date())[0]["result_observed_at"] == NOW.isoformat()
    t += timedelta(hours=1)
    save(store, game)
    assert read(store, t)[0]["quarters"] == PAIRS
    t += timedelta(hours=1)
    store.record("ESPN", "day", [dict(provider="ESPN", event_id="42", status="retracted",
                                      retraction_reason="native")])
    assert not read(store, t)
    t += timedelta(hours=1)
    save(store, game)
    assert read(store, t)[0]["status"] == "count_only"


def test_same_time_other_score_cannot_attach(store):
    save(store, espn())
    game = espn()
    game["competitors"][1]["score"] = "111"
    save(store, game)
    [r] = read(store)
    assert r["home_score"] == 110 and r["quarters"] == PAIRS


def test_league_finals_have_ot_and_exact_event_binding(store):
    def team(code, ident, points):
        return dict(teamId=ident, teamTricode=code, score=sum(points),
                    periods=[dict(period=i, score=v, periodType="REGULAR" if i <= 4 else "OVERTIME")
                             for i, v in enumerate(points, 1)])
    g = dict(gameId="0022600512", gameStatus=3, gameStatusText="Final/OT", gameDateTimeUTC=START,
             homeTeam=team("ATL", 1610612737, H), awayTeam=team("BOS", 1610612738, A))
    binding = dict(start_time=START, home_team_id="ATL", away_team_id="BOS", event_id="401937080",
                   game_id="401937080", provider_event_id="401937080", provider="NBA-Slate",
                   source_observed_at=(NOW-timedelta(days=2)).isoformat(), sport="basketball",
                   competition="NBA", league="NBA", home_team=nba_slate.TEAMS["ATL"][1],
                   away_team=nba_slate.TEAMS["BOS"][1])
    doc = dict(leagueSchedule=dict(leagueId="00", seasonYear="2026-27", gameDates=[dict(games=[g])]))
    [row] = nba_slate.league_finals(doc, [binding], [], NOW, Counter())
    store.record("NBA-Slate", "day", [row])
    [r] = read(store)
    assert r["quarters"] == PAIRS and r["source"] == "NBA.com" and r["event_id"] == "401937080"


def test_ballextended_without_quarters_does_not_invent_them(store):
    g = dict(id="401937080", start=START, state="post", detail="Final/2OT",
             home=dict(abbr="ATL", name="Hawks", score=110, winner=True),
             away=dict(abbr="BOS", name="Celtics", score=107, winner=False))
    doc = dict(source="BTL_DATA_PRIV", league="nba", date="20261212", generated_at=NOW.isoformat(),
               stale=False, count=1, games=[g])
    _, rows = nba_slate.parse(doc, "20261212", NOW)
    store.record("NBA-Slate", "day", rows)
    [r] = read(store)
    assert r["period_count"] == 6 and not r["quarters"] and r["source"] == "BallExclusives"


def test_euroleague_zeros_are_real_no_periods_are_missing(store):
    for key, fill in (("a", True), ("b", False)):
        h, a = dict(club=dict(code="BAR"), score=62), dict(club=dict(code="PAR"), score=61)
        if fill:
            h.update(quarters=[22, 20, 0, 20])
            a.update(quarters=[20, 20, 11, 10])
        result = dict(id=key, utcDate=START, played=True, local=h, road=a)
        store.record("EuroLeague", key, history.parse_euroleague_results(dict(data=[result])))
    first, second = sorted(read(store), key=lambda x: x["event_id"])
    assert first["quarters"][2] == [0, 11] and first["overtime"] == []
    assert second["status"] == "missing" and second["period_count"] is None


def test_external_is_not_a_second_training_result(store):
    from scanners.basketball_periods import archive_external
    row = dict(provider="API-Basketball", event_id="27", league="NBA", start_time=START,
               home_team_id="1", away_team_id="2", home_team="H", away_team="A", home_score=110,
               away_score=107, quarters=PAIRS, overtime_total=(10, 7))
    assert archive_external(store.path, NOW, [row]) == 1
    assert archive_external(store.path, NOW, [dict(row, event_id="28", away_score=108)]) == 0
    assert store.read(["API-Basketball"], NOW.date()-timedelta(days=2), NOW.date()) == []
    [r] = read(store)
    assert r["overtime_total"] == [10, 7] and r["period_count"] is None and not r["overtime"]


@pytest.mark.parametrize("detail", ["Final/0OT", "Final/2OT", "Final/OT?", "Final/11OT"])
def test_explicit_contradictory_overtime_is_not_accepted(store, detail):
    game = espn()
    game["status"]["type"]["shortDetail"] = detail
    save(store, game)
    assert read(store)[0]["status"] == "invalid"


def test_two_conflicting_copies_block_period_evidence_only(store):
    g1, g2 = espn(), espn()
    a, b, *_ = g2["competitors"][0]["linescores"]
    a.update(value=20, displayValue="20")
    b.update(value=30, displayValue="30")
    parsed = history.parse_espn_results(dict(events=[dict(competitions=[g1, g2])]))
    store.record("ESPN", "day", parsed)
    [r] = read(store)
    assert r["status"] == "invalid" and not r["quarters"]
    assert len(store.read(["ESPN"], NOW.date()-timedelta(days=2), NOW.date())) == 1


def test_bad_auxiliary_json_cannot_rollback_a_new_neighbor(store):
    save(store, espn())
    with closing(sqlite3.connect(store.path)) as conn, conn:
        conn.execute("UPDATE basketball_periods_v1 SET payload='bad-json'")
    store.clock = lambda: NOW+timedelta(hours=1)
    g1, g2 = espn(), espn()
    for side in g1["competitors"]:
        del side["linescores"]
    g2["id"] = "50"
    store.record("ESPN", "later", history.parse_espn_results(dict(events=[dict(competitions=[g1, g2])])))
    assert len(store.read(["ESPN"], NOW.date()-timedelta(days=2), NOW.date())) == 2
    assert {r["event_id"] for r in read(store, store.clock())} == {"50"}


def test_aware_local_clock_preserves_asof_binding(store):
    store.clock = lambda: NOW.astimezone(timezone(timedelta(hours=2)))
    save(store, espn())
    [r] = read(store)
    assert r["observed_at"] == NOW.isoformat()
    assert not read(store, NOW-timedelta(microseconds=1))
