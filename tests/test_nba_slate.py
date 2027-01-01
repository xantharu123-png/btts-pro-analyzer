"""Network-free contract for the scheduled NBA replacement."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import json

import pytest

NOW = datetime(2026, 12, 14, 2, 45, tzinfo=timezone.utc)


def game(identity="401937079", start="2026-12-14T03:00Z"):
    return dict(id=identity, start=start, state="pre", detail="Scheduled",
                home=dict(abbr="ATL", name="Hawks", score=0, winner=False),
                away=dict(abbr="BOS", name="Celtics", score=0, winner=False))


def final():
    g = game("401937080", "2026-12-13T02:00Z")
    g.update(state="post", detail="Final/OT")
    g["home"].update(score=108, winner=True)
    g["away"]["score"] = 106
    return g


def payload(day, games):
    return dict(source="BTL_DATA_PRIV", league="nba", date=day, generated_at=NOW.isoformat(),
                stale=False, count=len(games), games=games)


@pytest.mark.parametrize("defect", ["old", "future", "date", "league", "count", "double",
                                    "team", "invalid", "same", "unknown", "badclock"])
def test_reject_bad_identity_or_receipt(defect):
    from scanners.nba_slate import parse
    g = game()
    doc = payload("20261213", [g])
    if defect == "old":
        doc["stale"] = True
    if defect == "future":
        doc["generated_at"] = (NOW+timedelta(hours=1)).isoformat()
    if defect == "date":
        doc["date"] = "20261214"
    if defect == "league":
        doc["league"] = "wnba"
    if defect == "count":
        doc["count"] = 2
    if defect == "double":
        doc.update(count=2, games=[g, g])
    if defect == "team":
        g["home"]["abbr"] = "LA"
    if defect == "invalid":
        g["away"]["name"] = "Knicks"
    if defect == "same":
        g["away"] = g["home"]
    if defect == "unknown":
        g["state"] = "maybe"
    if defect == "badclock":
        g["start"] = "2026-12-14T03:00"
    with pytest.raises(ValueError):
        parse(doc, "20261213", NOW)


@pytest.mark.parametrize("condition", ["ok", "tampered", "late_run", "expired", "conflict"])
def test_portland_recovers_only_from_intact_prior_run_within_72_hours(tmp_path, monkeypatch, condition):
    import sqlite3
    from riskobet_candidates import adapt_research_matchwinner
    from riskobet_domain import RiskRunSnapshot, RunStatus
    from riskobet_store import RiskBetStore
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore

    tip = datetime(2026, 12, 16, 4, tzinfo=timezone.utc)
    frozen = tip-timedelta(hours=1)
    observed = tip+timedelta(hours=73 if condition == "expired" else 47)
    event = dict(binding(), game_id="401910116", provider_event_id="401910116",
                 home_team="Portland Trail Blazers", home_team_id="POR",
                 away_team="Denver Nuggets", away_team_id="DEN",
                 start_time=tip.isoformat(), source_observed_at=frozen.isoformat())
    snapshot = adapt_research_matchwinner("basketball", event, (), modeled_at=frozen).snapshot
    db = tmp_path/"riskobet.db"
    RiskBetStore(db).append_run(RiskRunSnapshot(
        frozen, tip if condition == "late_run" else frozen+timedelta(seconds=20),
        RunStatus.PARTIAL, snapshots=(snapshot,), errors=("unrelated",)))
    if condition == "tampered":
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE snapshots SET content_hash='bad'")
        conn.close()
    prior = [] if condition != "conflict" else [dict(event, start_time=(tip+timedelta(hours=1)).isoformat())]
    calls = []

    def page(url, params, limit):
        calls.append(url)
        if url == nba.LEAGUE_URL:
            # Synthetic score, not a recorded Portland result.
            return schedule(cdn_game(gameDateTimeUTC=tip.isoformat(),
                homeTeam=dict(teamId=1610612757, teamTricode="POR", score=110),
                awayTeam=dict(teamId=1610612743, teamTricode="DEN", score=107)))
        if len(calls) == 3:
            raise nba.requests.HTTPError(response=SimpleNamespace(status_code=429))
        return payload(params["date"], [])

    monkeypatch.setattr(nba, "_json_page", page)
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: observed)
    owner = nba.ScheduledNBA(observed.date(), store, previous_events=prior, archive_path=db)
    owner.load()
    assert len(calls) <= 4
    found = owner.history(observed)
    if condition != "ok":
        assert not found
        return
    assert [r["event_id"] for r in found] == ["401910116"]
    assert found[0]["source_event_id"] == "0022600512"
    assert not owner.history(observed-timedelta(seconds=1))
    assert calls == [nba.URL]*3+[nba.LEAGUE_URL]


def test_live_postponed_final_and_withdrawn_are_not_upcoming():
    from scanners.nba_slate import parse
    for state, detail in (("in", "Halftime"), ("pre", "Postponed"), ("post", "Canceled")):
        games, rows = parse(payload("20261212", [dict(final(), state=state, detail=detail)]), "20261212", NOW)
        assert games == [] and not any(r["status"] == "completed" for r in rows)
    g = final()
    games, rows = parse(payload("20261212", [g]), "20261212", NOW)
    assert not games and len(rows) == 1
    assert rows[0]["result_scope"] == "including_overtime"
    assert rows[0]["winner_side"] == "home"
    g["away"]["winner"] = True
    with pytest.raises(ValueError):
        parse(payload("20261212", [g]), "20261212", NOW)


def offline(monkeypatch, broken=False):
    from scanners import basketball_scanner
    calls = []

    def get(url, **options):
        if "euroleague.net" in url:
            return SimpleNamespace(status_code=200, json=lambda: {"data": []})
        assert url == "https://ballexclusives.com/wp-json/btl-data/v1/slate"
        assert options["allow_redirects"] is False and options["stream"]
        day = options["params"]["date"]
        assert options["params"] == {"league": "nba", "date": day}
        calls.append(day)
        data = {"20261212": [final()], "20261213": [game()],
                "20261214": [game("401937081", "2026-12-15T03:00Z")]}
        return SimpleNamespace(status_code=403 if broken else 200, history=[], url=url,
            iter_content=lambda **kw: [json.dumps(payload(day, data.get(day, []))).encode()],
            close=lambda: None)

    monkeypatch.setattr(basketball_scanner.requests, "get", get)
    monkeypatch.setattr(basketball_scanner.BasketballScanner, "get_completed_games",
                        lambda self, league, *args, **kw: [] if league == "Euroleague" else pytest.fail(league))
    return calls


def archive(store):
    from scanners.completed_history import result_row
    rows = []
    for i in range(60):
        start = NOW-timedelta(days=14+i)
        rows.append(result_row(provider="ESPN", event_id=str(400000000+i), start=start,
            home="BOS" if i % 2 else "ATL", away="ATL" if i % 2 else "BOS",
            home_id="2" if i % 2 else "1", away_id="1" if i % 2 else "2",
            sport="basketball", league="NBA", competition="NBA", result_scope="including_overtime",
            home_score=99+i%7, away_score=97+(i*4)%9 if i%7 != 1 else 98))
    rows = [r for r in rows if r]
    store.record("ESPN", "cache", rows)
    return len(rows)


def test_regular_source_uses_one_set_for_both_days_and_settles_exact_match(tmp_path, monkeypatch):
    from scanners.nba_slate import ScheduledNBA
    from scanners.completed_history import CompletedHistoryStore
    from wettfinder_automation import _riskobet_default_sources
    from team_sport_forecasts import team_sport_forecast_rows, valid_research_row
    from riskobet_domain import stable_event_key
    from riskobet_settlement_automation import SettlementRequest, basketball_result_loader
    calls = offline(monkeypatch)
    path = tmp_path/"history.db"
    store = CompletedHistoryStore(path, clock=lambda: NOW-timedelta(days=10))
    existing = archive(store)
    from itertools import count
    ticks = count()
    store.clock = lambda: NOW+timedelta(milliseconds=next(ticks))
    services, _ = _riskobet_default_sources({}, now=NOW, target_date=NOW.date(), research_due=True,
        clock=store.clock, nba=ScheduledNBA(NOW.date(), store))
    for group, offset in ((services["next_day"], 1), (services, 0)):
        run = group["basketball"]()
        assert not run.errors and len(run.snapshots) == 1
        snapshot = run.snapshots[0]
        assert snapshot.starts_at.date() == NOW.date()+timedelta(days=offset)
        forecast = snapshot.team_sport_forecast
        assert forecast.provider == "NBA-Slate"
        assert forecast.training_games == existing+1
        assert forecast.home == "Atlanta Hawks" and forecast.away == "Boston Celtics"
        rows = team_sport_forecast_rows(run, now=NOW+timedelta(seconds=2), target_date=snapshot.starts_at.date())
        assert len(rows) == 2 and all(valid_research_row(r) for r in rows)
        from scanners.nba_slate import previous_fixtures
        [prior] = previous_fixtures(rows)
        assert prior["home_team_id"] == "ATL" and prior["away_team_id"] == "BOS"
        assert prior["provider_event_id"] == forecast.provider_event_id
        assert not list(previous_fixtures([dict(rows[0], competitor_a_id="BOS")]))
        from tip_publication import compact_signal_row
        assert compact_signal_row(rows[0])["fixture_source"] == "NBA-Slate"
    assert sorted(calls) == ["20261212", "20261213", "20261214", "20261215"]
    assert len(store.read(("ESPN",), NOW.date()-timedelta(days=90), NOW.date())) == existing
    identity = dict(provider="NBA-Slate", provider_event_id="401937080", home="Atlanta Hawks",
                    away="Boston Celtics", home_id="ATL", away_id="BOS")
    key = stable_event_key("basketball", "NBA-Slate", "401937080")
    start = datetime.fromisoformat(final()["start"].replace("Z", "+00:00"))

    def settled(**overrides):
        req = SettlementRequest("basketball", key, start, "id", "game", (), (),
                                team_sport_identity={**identity, **overrides})
        return basketball_result_loader(path)((req,), store.clock())

    assert len(settled().results) == 1
    assert not settled(home_id="BOS", away_id="ATL").results
    assert not settled(provider="ESPN").results


def test_training_bridge_keeps_original_source_and_never_reuses_retracted_result():
    from scanners.nba_slate import _training_view
    old = dict(provider="ESPN", source="ESPN", league="NBA", competition="NBA", sport="basketball",
               status="completed", start_time="2026-11-01T03:00Z", event_id="456", provider_event_id="456",
               home_team="ATL", away_team="BOS", home_team_id="1", away_team_id="2")
    [mapped] = _training_view([old])
    assert mapped["source"] == "ESPN" and mapped["event_id"] == "espn-456"
    assert old["home_team_id"] == "1" and old["provider"] == "ESPN"
    assert not list(_training_view([dict(old, home_team_id="2")]))
    withdrawn = dict(mapped, provider="NBA-Slate", event_id="456", status="retracted")
    assert list(_training_view([old, withdrawn])) == [withdrawn]


def test_reject_untrusted_or_expired_schedule_timestamp():
    from scanners.nba_slate import parse
    doc = payload("20261213", [game()])
    doc["generated_at"] = (NOW-timedelta(days=2)).isoformat()
    with pytest.raises(ValueError):
        parse(doc, "20261213", NOW)


def test_deny_without_retries_and_without_espn_fallback(tmp_path, monkeypatch):
    from scanners.nba_slate import ScheduledNBA
    from scanners.completed_history import CompletedHistoryStore
    from wettfinder_automation import _riskobet_default_sources
    calls = offline(monkeypatch, broken=True)
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    sources, _ = _riskobet_default_sources({}, now=NOW, target_date=NOW.date(), research_due=True,
                                           nba=ScheduledNBA(NOW.date(), store))
    for group in (sources["next_day"], sources):
        with pytest.raises(RuntimeError, match="403"):
            group["basketball"]()
    assert len(calls) == 1


def test_regular_day_quarantines_bad_rows_and_all_duplicate_ids(tmp_path, monkeypatch, caplog):
    from scanners import nba_slate
    from scanners.completed_history import CompletedHistoryStore

    day = "20261213"
    complete = final()
    complete["start"] = "2026-12-14T00:00Z"
    bad = dict(complete, id="401937082", home=dict(complete["home"], winner=False))
    duplicate = game("401937083")
    games = [complete, bad, duplicate, game(), dict(duplicate, state="pre", detail="Private"), None]
    calls = []

    def download(key):
        calls.append(key)
        return payload(key, games if key == day else [])

    monkeypatch.setattr(nba_slate, "_download", download)
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    owner = nba_slate.ScheduledNBA(NOW.date(), store)
    assert [g["game_id"] for g in owner.upcoming(NOW.date())] == ["401937079"]
    assert [r["event_id"] for r in owner.history(NOW)] == ["401937080"]
    assert owner.errors == {day: "partial: duplicate_id=2, final_winner=1, game_shape=1"}
    assert store.request_error("NBA-Slate", day) == owner.errors[day]
    assert "Private" not in caplog.text and len(calls) == 4


@pytest.mark.parametrize(("change", "reason"), [
    ({"stale": True}, "slate_stale"), ({"count": 99}, "slate_count"),
    ({"date": "wrong"}, "slate_identity"), ({"generated_at": "private"}, "slate_clock"),
])
def test_bad_slate_never_salvages_games_or_logs_raw_fields(tmp_path, monkeypatch, change, reason, caplog):
    from scanners import nba_slate
    from scanners.completed_history import CompletedHistoryStore

    def download(day):
        return {**payload(day, [game()]), **change}

    monkeypatch.setattr(nba_slate, "_download", download)
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    owner = nba_slate.ScheduledNBA(NOW.date(), store)
    assert owner.upcoming(NOW.date()) == []
    assert set(owner.errors.values()) == {reason} and len(owner.errors) == 4
    assert "private" not in caplog.text


def test_unique_teams_accept_cosmetic_variations_but_not_wrong_id():
    from scanners.nba_slate import parse
    event = game()
    event["home"].update(abbr=" ATL ", name=" Atlanta  Hawks ")
    event["away"].update(abbr="bos", name="CELTICS")
    [scheduled], _ = parse(payload("20261213", [event]), "20261213", NOW)
    assert (scheduled["home_team_id"], scheduled["away_team_id"]) == ("ATL", "BOS")
    event["home"]["abbr"] = "NYK"
    with pytest.raises(ValueError):
        parse(payload("20261213", [event]), "20261213", NOW)


def cdn_game(**change):
    return {**dict(gameId="0022600512", gameStatus=3, gameStatusText="Final/OT",
                   gameDateTimeUTC="2026-12-13T02:00:00Z",
                   homeTeam=dict(teamId=1610612737, teamTricode="ATL", score=110),
                   awayTeam=dict(teamId=1610612738, teamTricode="BOS", score=107)), **change}


def schedule(*games):
    return {"leagueSchedule": {"leagueId": "00", "seasonYear": "2026-27",
                               "gameDates": [{"games": list(games)}]}}


def binding():
    from scanners.nba_slate import parse
    old = NOW-timedelta(days=2)
    event = game("401937080", "2026-12-13T02:00Z")
    payload_at = dict(payload("20261212", [event]), generated_at=old.isoformat())
    return parse(payload_at, "20261212", old)[0][0]


@pytest.mark.parametrize("defect", [None, "stale", "wrong_id", "wrong_start", "wrong_team", "duplicate"])
def test_fourth_slot_after_access_denial_uses_only_exact_frozen_finals(tmp_path, monkeypatch, defect):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore
    path = tmp_path / "history.db"
    old = CompletedHistoryStore(path, clock=lambda: NOW-timedelta(days=1))
    assert old.reserve(nba.PROVIDER, "nba.com-20261211", ttl=timedelta(hours=12), daily_limit=4)
    old.record(nba.PROVIDER, "nba.com-20261211", (), error="HTTP 403")
    store = CompletedHistoryStore(path, clock=lambda: NOW)
    calls = []

    def page(url, params, bound):
        assert url == nba.URL
        day = params["date"]
        calls.append(day)
        if day != "20261212":
            return payload(day, [])
        g = final()
        if defect == "wrong_id":
            g["id"] = "401937099"
        if defect == "wrong_start":
            g["start"] = "2026-12-13T01:00Z"
        if defect == "wrong_team":
            g["home"].update(abbr="NY", name="Knicks")
        return dict(payload(day, [g, g] if defect == "duplicate" else [g]), stale=defect == "stale")

    monkeypatch.setattr(nba, "_json_page", page)
    owner = nba.ScheduledNBA(NOW.date(), store, previous_events=[binding()])
    owner.load()
    assert len(calls) == 4 and calls[-1] == "20261212"
    assert [r["event_id"] for r in owner.history(NOW)] == ([] if defect else ["401937080"])


def test_independent_finals_replace_one_request_only_and_bind_without_backdating(tmp_path, monkeypatch):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore
    from riskobet_domain import stable_event_key
    from riskobet_settlement_automation import SettlementRequest, basketball_result_loader
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    calls = []

    def send(url, **kwargs):
        assert kwargs["stream"] and not kwargs["allow_redirects"]
        calls.append(url)
        if url == nba.URL:
            day = kwargs["params"]["date"]
            assert day != "20261212"
            data = payload(day, [game()] if day == "20261213" else [])
        else:
            assert url == "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json"
            data = schedule(cdn_game())
        return SimpleNamespace(status_code=200, history=[], url=url,
            iter_content=lambda **kw: [json.dumps(data).encode()], close=lambda: None)

    monkeypatch.setattr(nba.requests, "get", send)
    owner = nba.ScheduledNBA(NOW.date(), store, previous_events=[binding()])
    assert len(owner.upcoming(NOW.date())) == 1
    owner.upcoming(NOW.date()+timedelta(days=1))
    assert not owner.errors and len(calls) == 4
    [row] = owner.history(NOW)
    assert (row["source"], row["source_event_id"], row["event_id"]) == ("NBA.com", "0022600512", "401937080")
    assert row["winner_side"] == "home" and row["home_score"] == 110
    assert not owner.history(NOW-timedelta(seconds=1))
    key = stable_event_key("basketball", "NBA-Slate", "401937080")
    identity = dict(provider="NBA-Slate", provider_event_id="401937080", home="Atlanta Hawks",
                    away="Boston Celtics", home_id="ATL", away_id="BOS")
    req = SettlementRequest("basketball", key, datetime.fromisoformat(row["start_time"]),
                            "id", "game", (), (), team_sport_identity=identity)
    assert len(basketball_result_loader(store.path)((req,), NOW).results) == 1
    nba.ScheduledNBA(NOW.date(), store, previous_events=[binding()]).load()
    assert len(calls) == 4


@pytest.mark.parametrize("problem", ["moved", "swap", "wrongid", "ambiguous", "duplicate", "live", "score",
                                    "withdrawn", "conflict", "late", "wrongseason", "missing", "other_league"])
def test_independent_finals_never_guess(problem):
    from scanners.nba_slate import league_finals
    from collections import Counter
    g, slots, known = cdn_game(), [binding()], []
    if problem == "moved":
        g["gameDateTimeUTC"] = "2026-12-13T02:01:00Z"
    if problem == "swap":
        g["homeTeam"], g["awayTeam"] = g["awayTeam"], g["homeTeam"]
    if problem == "wrongid":
        g["homeTeam"]["teamId"] = 1610612742
    if problem == "ambiguous":
        slots.append(dict(slots[0], game_id="123", provider_event_id="123"))
    if problem == "live":
        g["gameStatus"] = 2
    if problem == "score":
        g["homeTeam"]["score"] = 107
    if problem in {"withdrawn", "conflict"}:
        known.append(dict(event_id="401937080", status="retracted" if problem == "withdrawn" else "completed"))
    if problem == "late":
        slots[0]["source_observed_at"] = NOW.isoformat()
    if problem == "missing":
        slots = []
    if problem == "wrongseason":
        g["gameId"] = "0022500512"
    if problem == "other_league":
        slots[0]["league"] = "Euroleague"
    doc = schedule(g, g) if problem == "duplicate" else schedule(g)
    assert not league_finals(doc, slots, known, NOW, Counter())


def test_next_service_can_finish_a_late_game_after_card_disappears(tmp_path, monkeypatch):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore
    path = tmp_path/"late.db"
    yesterday = NOW-timedelta(days=1)
    seen = []

    def get(url, params, bound):
        seen.append(url)
        if url == nba.LEAGUE_URL:
            return schedule(cdn_game())
        g = game("401937080", "2026-12-13T02:00Z")
        g.update(state="in", detail="Quarter 1")
        return dict(payload(params["date"], [g] if params["date"] == "20261212" else []),
                    generated_at=store.clock().isoformat())

    monkeypatch.setattr(nba, "_json_page", get)
    store = CompletedHistoryStore(path, clock=lambda: yesterday)
    first = nba.ScheduledNBA(yesterday.date(), store, previous_events=[binding()])
    first.load()
    assert seen == [nba.URL]*4 and not first.history(yesterday)
    store = CompletedHistoryStore(path, clock=lambda: NOW)
    second = nba.ScheduledNBA(NOW.date(), store)
    second.load()
    assert seen == [nba.URL]*7+[nba.LEAGUE_URL]
    assert [r["source_event_id"] for r in second.history(NOW)] == ["0022600512"]


@pytest.mark.parametrize("blocked", [401, 403, 429])
def test_refused_slate_still_settles_frozen_game_once(tmp_path, monkeypatch, blocked):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    calls = []

    def page(url, params, bound):
        calls.append(url)
        if url == nba.LEAGUE_URL:
            return schedule(cdn_game())
        raise nba.requests.HTTPError(response=SimpleNamespace(status_code=blocked))

    monkeypatch.setattr(nba, "_json_page", page)
    owner = nba.ScheduledNBA(NOW.date(), store, previous_events=[binding()])
    owner.load()
    assert calls == [nba.URL, nba.LEAGUE_URL]
    assert owner.errors == {"20261213": f"HTTP {blocked}"}
    assert [(r["event_id"], r["source"]) for r in owner.history(NOW)] == [("401937080", "NBA.com")]


def test_interruption_keeps_pregame_game_for_next_day(tmp_path, monkeypatch):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore
    day = NOW-timedelta(days=1, hours=1)
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: day)
    def denied(*args):
        raise nba.requests.HTTPError(response=SimpleNamespace(status_code=429))
    monkeypatch.setattr(nba, "_json_page", denied)
    nba.ScheduledNBA(day.date(), store, previous_events=[binding()]).load()
    store.clock = lambda: NOW
    monkeypatch.setattr(nba, "_json_page", lambda url, params, limit:
                        schedule(cdn_game()) if url == nba.LEAGUE_URL else payload(params["date"], []))
    owner = nba.ScheduledNBA(NOW.date(), store)
    owner.load()
    assert [r["event_id"] for r in owner.history(NOW)] == ["401937080"]


@pytest.mark.parametrize(("delta", "expected"), [(-24, "slate_clock_expired"), (1, "slate_clock_future")])
def test_clock_rejection_reason_is_safe_and_precise(delta, expected):
    from scanners.nba_slate import parse
    doc = dict(payload("20261213", [game()]), generated_at=(NOW+timedelta(hours=delta)).isoformat())
    with pytest.raises(ValueError, match=f"^{expected}$"):
        parse(doc, "20261213", NOW)


@pytest.mark.parametrize("wrong_day", [False, True])
def test_current_eastern_slate_after_expired_schedule_uses_one_live_date_slot(tmp_path, monkeypatch, wrong_day):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore

    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW-timedelta(days=1))
    assert store.reserve(nba.PROVIDER, "20261212", ttl=timedelta(hours=12), daily_limit=4)
    store.record(nba.PROVIDER, "20261212", [], error="slate_clock_expired")
    store.clock = lambda: NOW
    calls = []

    def page(url, params, bound):
        assert url == nba.URL
        calls.append(params)
        day = params.get("date", "20261214" if wrong_day else "20261213")
        return payload(day, [] if "date" in params else [game()])

    monkeypatch.setattr(nba, "_json_page", page)
    owner = nba.ScheduledNBA(NOW.date(), store)
    events = owner.upcoming(NOW.date())
    assert calls == [{"league": "nba"}, *[{"league": "nba", "date": d}
                                         for d in ("20261214", "20261215", "20261212")]]
    assert [e["game_id"] for e in events] == ([] if wrong_day else ["401937079"])
    assert owner.errors == ({"20261213": "slate_identity"} if wrong_day else {})
    assert not store.reserve(nba.PROVIDER, "fifth", ttl=timedelta(hours=12), daily_limit=4)


@pytest.mark.parametrize("expired", [False, True])
def test_dated_refresh_uses_documented_file_slot_for_previous_preview(tmp_path, monkeypatch, expired):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore

    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW-timedelta(days=1))
    assert store.reserve(nba.PROVIDER, "20261214", ttl=timedelta(hours=12), daily_limit=4)
    store.record(nba.PROVIDER, "20261214", [])
    store.clock = lambda: NOW
    calls = []

    def page(url, params, limit):
        calls.append(params)
        day = params["date"]
        if day != "20261214":
            return payload(day, [])
        assert params["download"] == 1
        doc = payload(day, [game(start="2026-12-14T20:00Z")])
        if expired:
            doc["generated_at"] = (NOW-timedelta(days=1)).isoformat()
        return doc

    monkeypatch.setattr(nba, "_json_page", page)
    owner = nba.ScheduledNBA(NOW.date(), store)
    assert len(owner.upcoming(NOW.date())) == int(not expired)
    assert len(calls) == 4
    assert ("slate_clock_expired" in owner.errors.values()) == expired


@pytest.mark.parametrize("bad_current", [None, "date", "clock"])
def test_successful_preview_must_not_reuse_yesterdays_file_as_live_slate(tmp_path, monkeypatch, bad_current):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore

    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW-timedelta(days=1))
    for day in ("20261212", "20261213", "20261214", "nba.com-20261211"):
        assert store.reserve(nba.PROVIDER, day, ttl=timedelta(hours=12), daily_limit=4)
        store.record(nba.PROVIDER, day, [], error="HTTP 403" if day.startswith("nba.") else None)
    store.clock = lambda: NOW
    calls = []

    def page(url, params, limit):
        assert url == nba.URL
        calls.append(params)
        day = params.get("date", "20261213")
        if day == "20261213":
            doc = payload(day, [game()])
            if "date" in params or bad_current == "clock":
                doc["generated_at"] = (NOW-timedelta(days=1, minutes=3)).isoformat()
            if bad_current == "date":
                doc["date"] = "20261214"
            return doc
        return payload(day, [final()] if day == "20261212" else [])

    monkeypatch.setattr(nba, "_json_page", page)
    owner = nba.ScheduledNBA(NOW.date(), store, previous_events=[binding()])
    events = owner.upcoming(NOW.date())
    assert calls[0] == {"league": "nba"}
    assert len(calls) == 4 and calls[-1]["date"] == "20261212"
    assert [e["game_id"] for e in events] == ([] if bad_current else ["401937079"])
    assert [r["event_id"] for r in owner.history(NOW)] == ["401937080"]
    assert bool(list(owner.schedule_errors(NOW.date()))) == bool(bad_current)


def test_frozen_final_does_not_repeat_expired_download_or_accept_another_id(tmp_path, monkeypatch):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore

    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW-timedelta(days=1))
    for day, reason in (("20261212", "slate_clock_expired"), ("nba.com-20261211", "HTTP 403")):
        assert store.reserve(nba.PROVIDER, day, ttl=timedelta(hours=12), daily_limit=4)
        store.record(nba.PROVIDER, day, [], error=reason)
    store.clock = lambda: NOW
    calls = []

    def page(url, params, limit):
        assert url == nba.URL
        calls.append(params)
        day = params.get("date", "20261213")
        if day == "20261212":
            doc = payload(day, [final(), dict(final(), id="401937082")])
            if params.get("download"):
                doc["generated_at"] = (NOW-timedelta(days=1)).isoformat()
            return doc
        return payload(day, [])

    monkeypatch.setattr(nba, "_json_page", page)
    owner = nba.ScheduledNBA(NOW.date(), store, previous_events=[binding()])
    owner.load()
    assert len(calls) == 4 and calls[-1] == {"date": "20261212", "league": "nba"}
    assert [r["event_id"] for r in owner.history(NOW)] == ["401937080"]


def test_daily_nba_errors_do_not_poison_another_zurich_day(tmp_path, monkeypatch):
    from scanners import nba_slate as nba
    from scanners.completed_history import CompletedHistoryStore
    from wettfinder_automation import _riskobet_default_sources

    offline(monkeypatch)
    store = CompletedHistoryStore(tmp_path/"history.db", clock=lambda: NOW)
    owner = nba.ScheduledNBA(NOW.date(), store)
    owner.started = True
    owner.errors = {"20261213": "slate_clock_expired", "nba.com-20261212": "HTTP 403"}
    sources, _ = _riskobet_default_sources({}, now=NOW, target_date=NOW.date(), research_due=True, nba=owner)
    assert not sources["next_day"]["basketball"]().errors
    with pytest.raises(RuntimeError, match="slate_clock_expired"):
        sources["basketball"]()
    # A refusal of the last results-only slot cannot cancel already read schedules.
    owner.errors = {"20261212": "HTTP 403"}
    assert not sources["basketball"]().errors and not sources["next_day"]["basketball"]().errors
    owner.errors = {"20261215": "slate_stale"}
    assert not sources["basketball"]().errors
    with pytest.raises(RuntimeError, match="slate_stale"):
        sources["next_day"]["basketball"]()
    owner.errors = {"20261214": "slate_stale"}
    for group in (sources, sources["next_day"]):
        with pytest.raises(RuntimeError, match="slate_stale"):
            group["basketball"]()
