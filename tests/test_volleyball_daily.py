"""Offline contracts for the isolated, regular-only API-Volleyball publication."""

from datetime import UTC, datetime, timedelta
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
import requests

from api_budget import APIBudgetGovernor


NOW = datetime(2026, 12, 20, 3, tzinfo=UTC)


def test_regular_only(tmp_path, monkeypatch, capsys):
    import wettfinder_automation as automation

    target = tmp_path / "runtime_state" / "wettfinder_latest.json"
    monkeypatch.setattr(automation, "ROOT", tmp_path)
    monkeypatch.setattr(automation, "STATE_PATH", target)
    monkeypatch.setattr(automation, "_scheduled_nhl_reports", lambda *_: None)
    monkeypatch.setattr(automation, "refresh_prices_only", lambda **kw: {"errors": 0})
    monkeypatch.delenv("BETBOY_HANDBALL_PILOT", raising=False)
    monkeypatch.setenv("INVOCATION_ID", "a"*32)
    calls = []

    def publish(**kwargs):
        return dict(generated_at=NOW.isoformat(), candidates=[], model_candidates=[], run_status="completed",
                    sources={"football": dict(status="ok", due_reason="scheduled", context_status="ok",
                                              discovery_scope="all")}, bookmaker_data_used=False)

    def worker():
        with automation._quote_publication_lock(target):
            calls.append("volleyball")
        raise OSError("private transport detail")

    monkeypatch.setattr(automation, "run_wettfinder", publish)
    monkeypatch.setitem(sys.modules, "volleyball_daily", SimpleNamespace(scheduled_volleyball=worker))
    for args in (["--force-football"], ["--quotes-only"], ["--quotes-only", "--quote-sport", "all"],
                 ["--state-path", str(tmp_path/"other.json")]):
        monkeypatch.setattr(sys, "argv", ["wettfinder_automation.py", *args])
        assert automation.main() == 0
    monkeypatch.setattr(sys, "argv", ["wettfinder_automation.py"])
    assert automation.main([]) == 0
    monkeypatch.delenv("INVOCATION_ID")
    assert automation.main() == 0
    assert calls == []
    capsys.readouterr()

    monkeypatch.setenv("INVOCATION_ID", "b"*32)
    assert automation.main() == 0
    assert calls == ["volleyball"]
    message = capsys.readouterr().out
    assert "private transport detail" not in message
    assert json.loads(message)["volleyball"] == {"status": "unavailable", "error_type": "OSError"}
    times = iter([0, 56*60])
    monkeypatch.setattr(automation, "monotonic", lambda: next(times))
    assert automation.main() == 0
    assert json.loads(capsys.readouterr().out)["volleyball"]["status"] == "skipped_service_deadline"
    assert calls == ["volleyball"]


def test_worker_timeout_is_isolated(monkeypatch):
    import volleyball_daily as daily

    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert daily.scheduled_volleyball() == {"status": "not_scheduled"}
    monkeypatch.setenv("INVOCATION_ID", "c"*32)

    def timeout(command, **kwargs):
        assert 0 < kwargs["timeout"] < 200
        assert command == [sys.executable, "-m", "volleyball_daily", "--scheduled"]
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    assert daily.scheduled_volleyball() == {"status": "timed_out"}


class Provider:
    """Synthetic HTTP boundary; retain a real SQLite quota ledger and real clock arithmetic."""

    def __init__(self, path):
        self.responses = {}
        self.calls = []
        self.waits = []
        self.now = NOW
        self.path = path / "volleyball.json"
        self.governor = APIBudgetGovernor(path / "ledger.db", daily_limit=100, critical_floor=5,
                                          recommendation_reserve=10, background_reserve=15)

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)

    def get(self, url, *, params, timeout, allow_redirects, headers):
        endpoint = url.rsplit("/", 1)[-1]
        assert url == "https://v1.volleyball.api-sports.io/" + endpoint
        assert set(params) == {"league", "season"}
        assert timeout <= 10 and not allow_redirects
        key = endpoint, params["league"], params["season"]
        self.calls.append(key)
        rows = self.responses.get(key, [])
        if isinstance(rows, Exception):
            raise rows
        if isinstance(rows, int):
            return SimpleNamespace(status_code=rows, headers={})
        payload = (rows if isinstance(rows, dict) else
                   dict(get=endpoint, parameters=params, errors=[], results=len(rows), response=rows))
        return SimpleNamespace(status_code=200, headers={}, json=lambda: payload)

    def client(self):
        from volleyball_daily import VolleyballSource

        return VolleyballSource("synthetic", governor=self.governor, clock=self.clock,
                                get=self.get, sleep=self.sleep)


@pytest.fixture
def provider(tmp_path):
    return Provider(tmp_path)


def test_transient_timeout_can_recover_inside_same_worker_and_budget(provider):
    source = provider.client()
    requests_seen = []
    def flaky(url, **kw):
        requests_seen.append(kw["timeout"])
        if len(requests_seen) in (1, 3):
            raise requests.ReadTimeout("private detail")
        return provider.get(url, **kw)
    source.get = flaky
    assert source.rows("games", 63, 2026) == []
    assert source.rows("odds", 66, 2026) == []
    assert len(requests_seen) == 4
    assert provider.governor.recent_request_count(api_key="synthetic", provider="api-sports-volleyball",
                                                  seconds=60, now=provider.now) == 4


def test_nine_calls_per_minute_and_protected_daily_reserve(provider):
    source = provider.client()
    for year in (2026, 2025):
        for league in (63, 66, 97, 113, 162, 172):
            source.rows("games", league, year)
    assert len(provider.calls) == 12
    assert provider.waits == [61]
    assert provider.governor.recent_request_count(api_key="synthetic", provider="api-sports-volleyball",
                                                 seconds=60, now=provider.now) == 3
    provider.responses["odds", 97, 2026] = {"errors": {"plan": "private detail"}}
    from volleyball_daily import SourceError

    with pytest.raises(SourceError, match="plan_denied"):
        source.rows("odds", 97, 2026)
    with pytest.raises(SourceError):
        source.rows("odds", 63, 2026)
    assert len(provider.calls) == 13


def test_budget_blocks_without_an_http_call(provider):
    from api_budget import APIBudgetPriority
    from volleyball_daily import SourceError

    provider.governor.reserve(api_key="synthetic", provider="api-sports-volleyball", endpoint="games",
                              priority=APIBudgetPriority.BACKGROUND, now=NOW, cost=85)
    with pytest.raises(SourceError, match="budget"):
        provider.client().rows("games", 97, 2026)
    assert not provider.calls


def fixture(number, at, *, league=97, season=2026, home=1, away=2, finished=False):
    score = (3, 0) if finished else (None, None)
    played = {"home": 25, "away": 20}
    return {
        "id": number, "league": {"id": league, "season": season, "type": "League"}, "week": "12",
        "timestamp": int(at.timestamp()), "date": at.isoformat(), "timezone": "UTC",
        "teams": {"home": {"id": home, "name": f"Team {home}"}, "away": {"id": away, "name": f"Team {away}"}},
        "status": {"short": "FT" if finished else "NS"},
        "scores": {"home": score[0], "away": score[1]},
        "periods": {key: played if finished and i < 3 else {"home": None, "away": None}
                    for i, key in enumerate(("first", "second", "third", "fourth", "fifth"))},
    }


START = NOW + timedelta(hours=14)


def schedule(provider, league=97):
    offset = 100 * league
    previous = [fixture(offset+i, NOW-timedelta(days=i+180), league=league, season=2025, finished=True)
                for i in range(1, 5)]
    current = [fixture(offset+i, NOW-timedelta(days=i), league=league, finished=True) for i in range(5, 9)]
    current.append(fixture(offset+10, START, league=league))
    provider.responses["games", league, 2026] = current
    provider.responses["games", league, 2025] = previous
    return current


def run(provider):
    from volleyball_daily import publish, read_volleyball

    report = publish(provider.client(), path=provider.path)
    return report, read_volleyball(path=provider.path, now=provider.now)


def write_checked(provider, doc):
    from hashlib import sha256

    row, = doc["cards"]
    row.pop("checksum", None)
    plain = json.dumps([doc["schema"], doc["generated_at"], row], sort_keys=True, allow_nan=False)
    row["checksum"] = sha256(plain.encode()).hexdigest()
    provider.path.write_text(json.dumps(doc), encoding="utf-8")


@pytest.mark.parametrize("schema", ["volleyball-daily-v1", "volleyball-daily-v2"])
def test_calibrated_publication_keeps_v1_v2_probabilities_and_binds_revision(provider, schema):
    from volleyball_daily import _snapshot, read_volleyball
    from volleyball_model import calibrate_sets, forecast, parse_game, scorelines

    current = schedule(provider)
    target = parse_game(current[-1])
    history = [parse_game(r) for r in provider.responses["games", 97, 2025] + current[:-1]]
    base = forecast(target, history, observed_at=NOW)
    expected = base if schema.endswith("v1") else calibrate_sets(base)
    doc = dict(schema=schema, generated_at=NOW.isoformat(), cards=[_snapshot(target, expected, [], NOW)])
    write_checked(provider, doc)
    card, = read_volleyball(path=provider.path, now=provider.now)
    assert card.forecast == expected
    assert set(card.markets) == set(expected.markets)
    p = base.home_set_probability
    if schema.endswith("v1"):
        assert card.forecast.scorelines == scorelines(p)
    else:
        assert card.forecast.scorelines[3, 0] > p**3
    for other in ("volleyball-daily-v1", "volleyball-daily-v2", "volleyball-daily-v3"):
        if other != schema:
            provider.path.write_text(json.dumps({**doc, "schema": other}), encoding="utf-8")
            assert not read_volleyball(path=provider.path, now=provider.now)
    # A valid checksum must never allow a hybrid input on an older format.
    doc["cards"][0]["fit"]["prior_home_set_probability"] = p
    write_checked(provider, doc)
    assert not read_volleyball(path=provider.path, now=provider.now)


def test_v3_roundtrip_price_blind_and_recorded_as_published(provider):
    from volleyball_daily import publish, read_volleyball
    from volleyball_history import performance
    from volleyball_model import forecast, lead_markets, parse_game
    from volleyball_quality import hybrid_forecast

    current = schedule(provider)
    history = [parse_game(r) for r in provider.responses["games", 97, 2025] + current[:-1]]
    target = parse_game(current[-1])
    expected = hybrid_forecast(target, history, observed_at=NOW)
    base = forecast(target, history, observed_at=NOW)
    provider.responses["odds", 97, 2026] = [price(offer(1, "Home +1.5", "1.12"))]
    receipt = provider.path.with_name("history.json")
    report = publish(provider.client(), path=provider.path, history_path=receipt)
    assert report["model_offers"] == {"new": 1, "linked": 0}
    doc = json.loads(provider.path.read_bytes())
    assert doc["schema"] == "volleyball-daily-v3"
    assert doc["cards"][0]["fit"]["prior_home_set_probability"] == base.home_set_probability
    card, = read_volleyball(path=provider.path, now=NOW)
    assert card.forecast == expected
    assert len(card.markets) == 15
    lead = lead_markets(expected, card.markets)[0]
    logged, = performance(receipt, NOW.date(), NOW.date(), NOW)
    assert logged["market"] == [lead.kind, lead.side, lead.line]
    assert logged["probability"] == lead.probability
    assert provider.calls == [("games", i, 2026) for i in [63, 66, 97, 113, 162, 172]] + [
        ("games", 97, 2025), ("odds", 97, 2026)]


def test_v3_rejects_invalid_hybrid_inputs_even_with_matching_checksum(provider):
    from volleyball_daily import read_volleyball

    schedule(provider)
    run(provider)
    doc = json.loads(provider.path.read_bytes())
    assert doc["schema"] == "volleyball-daily-v3"
    row = doc["cards"][0]
    fields = row["fit"].copy()
    del fields["prior_home_set_probability"]
    for bad in [fields, dict(row["fit"], home_games=7), dict(row["fit"], home_logit=99.),
                *(dict(fields, prior_home_set_probability=p) for p in [None, "0.5", True, 0., 1., 1.2])]:
        row["fit"] = bad
        write_checked(provider, doc)
        assert not read_volleyball(path=provider.path, now=provider.now)


def test_two_zurich_days_boundaries_and_following_games(provider):
    from volleyball_daily import read_volleyball

    games = schedule(provider)
    games.extend([fixture(9711, NOW, home=3, away=4), fixture(9712, NOW + timedelta(hours=20)),
                  fixture(9713, NOW + timedelta(hours=44)), fixture(9714, START+timedelta(days=4), away=4)])
    report, cards = run(provider)
    assert report["status"] == "completed"
    assert [card.game.game_id for card in cards] == [9710, 9712]
    assert cards[0].forecast.home_games == cards[0].forecast.h2h_home_wins == 8
    assert cards[0].observed_at == NOW
    assert cards[0].next_home.game_id == cards[0].next_away.game_id == 9712
    assert cards[1].next_home.game_id == 9713
    assert len(cards[0].markets) == 16
    assert all(a.probability >= b.probability for a, b in zip(cards[0].markets, cards[0].markets[1:]))
    assert len(read_volleyball(path=provider.path, now=START)) == 1
    assert not read_volleyball(path=provider.path, now=NOW-timedelta(seconds=1))
    assert not read_volleyball(path=provider.path, now=NOW+timedelta(hours=20))
    assert sorted(provider.calls) == sorted([("games", i, 2026) for i in [63, 66, 97, 113, 162, 172]]
                                             + [("games", 97, 2025), ("odds", 97, 2026)])


def test_preview_expires_at_zurich_midnight_before_its_kickoff(provider):
    from volleyball_daily import read_volleyball

    midnight = datetime(2026, 12, 20, 23, tzinfo=UTC)
    schedule(provider).append(fixture(9711, midnight + timedelta(hours=1)))
    run(provider)
    preview = read_volleyball(path=provider.path, now=midnight - timedelta(minutes=1))
    assert [c.game.game_id for c in preview] == [9711]
    assert not read_volleyball(path=provider.path, now=midnight)


@pytest.mark.parametrize("fault", ["revision", "duplicate_pair", "simultaneous_team", "cancelled", "foreign",
                                   "timeout", "paging"])
def test_revision(provider, fault):
    games = schedule(provider)
    schedule(provider, 162)
    if fault == "revision":
        games.append(fixture(9710, START + timedelta(days=2)))
    elif fault == "duplicate_pair":
        games.append(fixture(9711, START + timedelta(minutes=1), home=2, away=1))
    elif fault == "simultaneous_team":
        games.append(fixture(9711, START, home=3, away=1))  # team 3 has no history of its own
    elif fault == "cancelled":
        games.append({**games[-1], "status": {"short": "PST"}})
    elif fault == "foreign":
        games[-1]["league"]["id"] = 63
    elif fault == "timeout":
        provider.responses["games", 97, 2026] = requests.Timeout("private detail")
    elif fault == "paging":
        provider.responses["games", 97, 2026] = dict(get="games", results=5, response=games,
                                                    paging={"current": 1, "total": 2})
    report, cards = run(provider)
    assert [card.game.game_id for card in cards] == [16210]
    assert "private detail" not in json.dumps(report)
    assert ("odds", 97, 2026) not in provider.calls


def test_simultaneous_followups_are_both_skipped_even_without_a_forecast(provider):
    games = schedule(provider)
    later = START + timedelta(days=3)
    games.extend([fixture(9711, later, away=3), fixture(9712, later, home=4, away=1),
                  fixture(9713, later + timedelta(days=1), away=5)])
    _, (card,) = run(provider)
    assert card.next_home.game_id == 9713
    assert card.next_away is None


def test_reader_rejects_simultaneous_cards_and_their_followup_references(provider):
    from volleyball_daily import _checksum, read_volleyball

    schedule(provider).append(fixture(9711, START + timedelta(days=1)))
    schedule(provider, 162)
    _, cards = run(provider)
    assert [c.game.game_id for c in cards] == [9710, 16210, 9711]
    data = json.loads(provider.path.read_text(encoding="utf-8"))
    # Simulate two independently checksummed revisions of tomorrow's schedule.
    other = next(row.copy() for row in data["cards"] if row["game"]["game_id"] == 9711)
    other.pop("checksum")
    other["game"] = dict(other["game"], game_id=9712, home_id=3, home_name="Team 3")
    other["checksum"] = _checksum(other, datetime.fromisoformat(data["generated_at"]))
    data["cards"].append(other)
    provider.path.write_text(json.dumps(data), encoding="utf-8")
    actual = read_volleyball(path=provider.path, now=provider.now)
    assert [c.game.game_id for c in actual] == [9710, 16210]
    assert actual[0].next_home is actual[0].next_away is None


@pytest.mark.parametrize("denied", [401, 403, 429, {"errors": {"plan": "forbidden season"}},
                                   {"errors": {"access": "inactive"}}])
def test_denied_stops_immediately(provider, denied):
    provider.responses["games", 63, 2026] = denied
    schedule(provider)
    report, cards = run(provider)
    assert not cards
    assert report["status"] in {"access_denied", "plan_denied", "rate_denied"}
    assert provider.calls == [("games", 63, 2026)]


def test_personal_volleyball_access_and_safe_diagnostics(provider, monkeypatch):
    import config_loader
    monkeypatch.setenv("API_FOOTBALL_KEY", "shared-test")
    monkeypatch.delenv("API_VOLLEYBALL_KEY", raising=False)
    assert config_loader.load_volleyball_api_key() == "shared-test"
    monkeypatch.setenv("API_VOLLEYBALL_KEY", "")
    assert config_loader.load_volleyball_api_key() is None
    monkeypatch.setenv("API_VOLLEYBALL_KEY", "dedicated-test")
    assert config_loader.load_volleyball_api_key() == "dedicated-test"
    provider.responses["games", 63, 2026] = {"errors": {"requests": "private quota detail"}}
    report, _ = run(provider)
    assert report["status"] == "rate_denied"
    assert report["leagues"] == {63: "rate_denied", **{i: "not_requested" for i in (66, 97, 113, 162, 172)}}
    assert "private" not in json.dumps(report) and len(provider.calls) == 1


def test_volleyball_model_receipt_exact_settlement_only(provider):
    from volleyball_history import capture, performance, mark_rendered
    from wettfinder_surface import build_volleyball_cards
    from volleyball_daily import _games
    games = schedule(provider)
    games.append(fixture(9712, NOW + timedelta(hours=20)))
    _, cards = run(provider)
    path = provider.path.with_name("offers.json")
    assert capture(path, cards, [], NOW)["new"] == 1
    assert capture(path, cards, [], NOW)["new"] == 0
    options = build_volleyball_cards(cards[0], now=NOW)
    mark_rendered([options[-1]], NOW, path=path)
    assert not performance(path, NOW.date(), NOW.date(), NOW)[0]["rendered"]
    mark_rendered([options[0]], NOW, path=path)
    assert performance(path, NOW.date(), NOW.date(), NOW)[0]["rendered"]
    cutoff = NOW + timedelta(days=1)
    for time in [START + timedelta(hours=1), START]:
        finals = _games([fixture(9710, time, finished=True)], 97, 2026)
        capture(path, [], finals, cutoff)
        rows = performance(path, NOW.date(), NOW.date(), cutoff)
        assert len(rows) == 1
        assert rows[0]["result"] == ("win" if time == START else "open")
    assert performance(path, NOW.date(), NOW.date(), START)[0]["result"] == "open"


def test_corrupt_publication_is_not_read(provider):
    from volleyball_daily import read_volleyball

    schedule(provider)
    _, cards = run(provider)
    assert len(cards) == 1
    data = json.loads(provider.path.read_text(encoding="utf-8"))
    for invalid in ("{", json.dumps({**data, "schema": "changed"}),
                    json.dumps(data).replace(START.isoformat(), (START+timedelta(hours=1)).isoformat()),
                    json.dumps({**data, "cards": data["cards"]*2})):
        provider.path.write_text(invalid, encoding="utf-8")
        assert not read_volleyball(path=provider.path, now=provider.now)


def test_midyear_season_rollover(provider):
    for when in [datetime(2027, 6, 30, 21, 59, tzinfo=UTC), datetime(2027, 6, 30, 22, tzinfo=UTC)]:
        provider.now = when
        run(provider)
    assert [year for endpoint, league, year in provider.calls if league == 66] == [2026, 2027]


def offer(number, value, odd, market="Set Handicap"):
    return {"id": number, "name": f"Book {number}", "bets": [
        {"name": market, "values": [{"value": value, "odd": odd}]}]}


def price(*books):
    game = fixture(9710, START)
    return {"game": {k: game[k] for k in ("id", "date", "timestamp", "teams")},
            "league": game["league"], "update": NOW.isoformat(), "bookmakers": list(books)}


def test_set_price_first_packet_real_book_render_and_settlement_cutoffs(provider):
    from volleyball_daily import publish, read_volleyball
    import volleyball_history as history
    from volleyball_model import parse_game
    from wettfinder_surface import build_volleyball_cards

    schedule(provider)
    path = provider.path.with_name("volleyball_offers.json")
    # Median 1.30 allows the line; lowest eligible book 5 actually offered 1.20.
    provider.responses["odds", 97, 2026] = [price(
        offer(8, "Home -2.5", "3.40"), offer(1, "Home -2.5", "1.10"),
        offer(6, "Home -2.5", "1.40"), offer(5, "Home -2.5", "1.20"),
        offer(2, "Home +2.5", "5.00"), offer(3, "Away -2.5", "5.00"))]
    first = publish(provider.client(), path=provider.path, history_path=path)
    assert [c for c in provider.calls if c[0] == "odds"] == [("odds", 97, 2026)]
    card, = read_volleyball(path=provider.path, now=NOW)
    lead = build_volleyball_cards(card, now=NOW)[0]
    assert lead.key.endswith("set_handicap:home:-2.5")
    assert first["set_handicap_prices"]["offered"]["quoted"] == 1
    assert first["set_handicap_prices"]["offered"]["priced"] == 0
    assert first["set_handicap_prices"]["shown"]["open"] == 0
    history.mark_rendered([lead], NOW + timedelta(minutes=10), path=path)
    provider.responses["odds", 97, 2026] = [price(offer(1, "Home -2.5", "2.50"))]
    publish(provider.client(), path=provider.path, history_path=path)
    final = NOW + timedelta(days=1)
    history.capture(path, [], [parse_game(fixture(9710, START, finished=True))], final)
    before = history.set_handicap_review(path, NOW.date(), NOW.date(), START)
    assert before["shown"]["open"] == 1 and before["shown"]["roi"] is None
    report = history.set_handicap_review(path, NOW.date(), NOW.date(), final)
    assert report["shown"] == report["offered"]
    summary = report["shown"]["by_line"]["home:-2.5"]
    assert summary["n"] == summary["hits"] == summary["priced"] == summary["priced_hits"] == 1
    assert summary["net"] == summary["roi"] == .20
    assert summary["priced_hit_wilson95"] == [pytest.approx(.206549, abs=.000001), 1.]
    assert report["as_of"] == final.isoformat()
    assert report["source"] == "api-sports-volleyball"


def test_set_price_away_loss_from_native_league_id(provider):
    from volleyball_daily import publish
    import volleyball_history as history
    from volleyball_model import parse_game

    games = schedule(provider)
    games[-1] = fixture(9710, START, home=2, away=1)
    row = price(offer(5, "Away -1.5", "2.30"))
    row["game_id"] = row.pop("game")["id"]
    provider.responses["odds", 97, 2026] = [row]
    path = provider.path.with_name("volleyball_offers.json")
    publish(provider.client(), path=provider.path, history_path=path)
    final = NOW + timedelta(days=1)
    result = parse_game(fixture(9710, START, home=2, away=1, finished=True))
    history.capture(path, [], [result], final)
    report = history.set_handicap_review(path, NOW.date(), NOW.date(), final)
    loss = report["offered"]["by_line"]["away:-1.5"]
    assert loss["priced"] == 1 and loss["priced_hits"] == 0
    assert loss["net"] == loss["roi"] == -1
    assert report["shown"]["n"] == 0 and report["shown"]["roi"] is None


@pytest.mark.parametrize("fault", [
    "missing", "other_game", "wrong_side", "wrong_sign", "wrong_line", "points", "unsigned",
    "duplicate_book", "duplicate_offer", "invalid", "stale", "future", "partial_identity",
])
def test_set_price_never_substitutes_unrelated_or_unusable_offer(provider, fault):
    from volleyball_daily import publish
    import volleyball_history as history
    from volleyball_model import parse_game

    schedule(provider)
    row = price(offer(1, "Home -2.5", "1.60"))
    book = row["bookmakers"][0]
    bet = book["bets"][0]
    if fault == "missing":
        row["bookmakers"] = []
    elif fault == "other_game":
        row["game"]["id"] = 123456
    elif fault in {"wrong_side", "wrong_sign", "wrong_line", "unsigned"}:
        bet["values"][0]["value"] = dict(wrong_side="Away -2.5", wrong_sign="Home +2.5",
                                         wrong_line="Home -1.5", unsigned="Home 2.5")[fault]
    elif fault == "points":
        bet["name"] = "Point Handicap"
    elif fault == "duplicate_book":
        row["bookmakers"].append(book)
    elif fault == "duplicate_offer":
        bet["values"].append({"value": "Home -2.5", "odd": "1.60"})
    elif fault == "invalid":
        bet["values"][0]["odd"] = "NaN"
    elif fault == "stale":
        row["update"] = (NOW - timedelta(hours=24, seconds=1)).isoformat()
    elif fault == "future":
        row["update"] = (NOW + timedelta(seconds=1)).isoformat()
    else:
        del row["game"]["teams"]
    provider.responses["odds", 97, 2026] = [row]
    path = provider.path.with_name("volleyball_offers.json")
    publish(provider.client(), path=provider.path, history_path=path)
    final = NOW + timedelta(days=1)
    history.capture(path, [], [parse_game(fixture(9710, START, finished=True))], final)
    stats = history.set_handicap_review(path, NOW.date(), NOW.date(), final)["offered"]
    assert stats["hits"] == stats["n"] == stats["missing"] == 1
    assert stats["priced"] == 0 and stats["roi"] is None and stats["net"] is None
    assert stats["priced_hit_wilson95"] is None


def test_v1_model_only_receipt_does_not_acquire_price_from_later_run(provider):
    from volleyball_daily import publish
    import volleyball_history as history

    schedule(provider)
    path = provider.path.with_name("volleyball_offers.json")
    _, cards = run(provider)
    history.capture(path, cards, [], NOW)
    original = path.read_bytes()
    provider.responses["odds", 97, 2026] = [price(offer(1, "Home -2.5", "1.45"))]
    report = publish(provider.client(), path=provider.path, history_path=path)
    assert report["set_handicap_prices"]["offered"]["missing"] == 1
    assert path.read_bytes() == original


@pytest.mark.parametrize("fault", ["wrong_revision", "changed_price", "unknown_schema", "damaged_archive"])
def test_set_price_corrupt_evidence_keeps_model_only_settlement(provider, fault):
    from volleyball_daily import publish
    import volleyball_history as history
    from volleyball_model import parse_game

    schedule(provider)
    path = provider.path.with_name("volleyball_offers.json")
    provider.responses["odds", 97, 2026] = [price(offer(5, "Home -2.5", "1.45"))]
    publish(provider.client(), path=provider.path, history_path=path)
    evidence = path.with_suffix(".set_prices.json")
    packet = json.loads(evidence.read_bytes())
    if fault == "wrong_revision":
        model = json.loads(path.read_bytes())
        model["rows"]["9710"]["market"] = ["set_handicap", "home", -1.5]
        path.write_text(json.dumps(model), encoding="utf-8")
    elif fault == "changed_price":
        packet["rows"]["9710"]["record"]["books"] = [[5, "9.99"]]
        evidence.write_text(json.dumps(packet), encoding="utf-8")
    elif fault == "unknown_schema":
        evidence.write_text(json.dumps(dict(packet, schema="future")), encoding="utf-8")
    else:
        evidence.write_text("{", encoding="utf-8")
    final = NOW + timedelta(days=1)
    history.capture(path, [], [parse_game(fixture(9710, START, finished=True))], final)
    stats = history.set_handicap_review(path, NOW.date(), NOW.date(), final)["offered"]
    reason = "archive_unavailable" if fault in {"unknown_schema", "damaged_archive"} else "invalid_receipt"
    assert stats["coverage"] == {reason: 1}
    assert stats["hits"] == stats["missing"] == 1
    assert stats["priced"] == 0 and stats["roi"] is None


def test_floor(provider):
    schedule(provider)
    provider.responses["odds", 97, 2026] = [price(
        offer(1, "Home +1.5", "1.19"), offer(2, "Home +1.5", "1.14"), offer(3, "Home +1.5", "3.4"),
        offer(4, "Away -1.5", "1.20"), offer(5, "Home -1.5", "1.19", "Point Handicap"),
        offer(6, "Over 3.5", "1.14", "Total Sets"), offer(7, "Away", "1.12", "1st Set Winner"),
        offer(8, "Home", "1.19", "Match Winner"), offer(9, "Home", "1.21", "Match Winner"),
    )]
    _, (card,) = run(provider)
    allowed = {(m.kind, m.side, m.line) for m in card.markets}
    all_markets = {(m.kind, m.side, m.line) for m in card.forecast.markets}
    assert len(all_markets) == 16
    assert all_markets - allowed == {("set_handicap", "home", 1.5),
                                     ("total_sets", "over", 3.5), ("first_set", "away", None)}
    assert ("set_handicap", "home", -1.5) in allowed
    assert ("set_handicap", "away", -1.5) in allowed
    assert ("winner", "home", None) in allowed
    provider.responses["odds", 97, 2026] = []
    _, (unpriced,) = run(provider)
    assert unpriced.forecast == card.forecast


@pytest.mark.parametrize("bad", ["missing", "future", "stale", "nonfinite", "ambiguous", "unsigned", "unbound"])
def test_no_false_price_exclusion(provider, bad):
    schedule(provider)
    row = price(offer(1, "Home +1.5", "1.02"))
    if bad == "missing":
        del row["update"]
    elif bad == "future":
        row["update"] = (NOW+timedelta(seconds=1)).isoformat()
    elif bad == "stale":
        row["update"] = (NOW-timedelta(days=3)).isoformat()
    elif bad == "nonfinite":
        row["bookmakers"] = [offer(1, "Home +1.5", "NaN")]
    elif bad == "ambiguous":
        row["bookmakers"].append(offer(1, "Home +1.5", "1.7"))
    elif bad == "unsigned":
        row["bookmakers"] = [offer(1, "Home 1.5", "1.02")]
    else:
        del row["game"]["teams"]
    provider.responses["odds", 97, 2026] = [row]
    _, (card,) = run(provider)
    assert len(card.markets) == 16


@pytest.mark.parametrize("fault", ["date", "teams", "status", "duplicate"])
def test_new_fixture_evidence_withdraws_revision(provider, fault):
    schedule(provider)
    row = price(offer(1, "Home +1.5", "1.02"))
    if fault == "date":
        row["game"]["date"] = (START + timedelta(hours=1)).isoformat()
    elif fault == "teams":
        row["game"]["teams"]["home"]["id"] = 999
    elif fault == "status":
        row["game"]["status"] = {"short": "PST"}
    provider.responses["odds", 97, 2026] = [row] * (2 if fault == "duplicate" else 1)
    _, cards = run(provider)
    assert not cards


@pytest.mark.parametrize("opponent", [2, 3], ids=["with_fit", "no_fit"])
@pytest.mark.parametrize("fault", ["postponed", "swap", "changed_start", "duplicate"])
def test_following_game_revision(provider, opponent, fault):
    games = schedule(provider)
    next_day = START + timedelta(days=1)
    second = fixture(9711, next_day, away=opponent)
    games.extend([second, fixture(9712, START + timedelta(days=4), away=4)])
    _, before = run(provider)
    assert before[0].next_home.game_id == 9711
    assert [card.game.game_id for card in before] == ([9710, 9711] if opponent == 2 else [9710])

    changed = second.copy()
    if fault == "postponed":
        changed["status"] = {"short": "PST"}
    elif fault == "swap":
        changed = fixture(9711, next_day, home=opponent, away=1)
    elif fault == "changed_start":
        changed = fixture(9711, next_day + timedelta(hours=2), away=opponent)
    row = {**price(), "game": changed}
    provider.responses["odds", 97, 2026] = [row] * (2 if fault == "duplicate" else 1)
    _, (card,) = run(provider)
    assert card.game.game_id == 9710
    assert card.forecast == before[0].forecast
    assert card.next_home.game_id == 9712
    assert card.next_away is None


def test_actual_empty_envelope_shape(provider):
    from volleyball_daily import SourceError

    page = dict(get="odds", parameters={"league": "97", "season": "2026"},
                errors=[], results=0, paging=None, response=[])
    provider.responses["odds", 97, 2026] = page
    assert provider.client().rows("odds", 97, 2026) == []
    page["parameters"]["league"] = "63"
    with pytest.raises(SourceError):
        provider.client().rows("odds", 97, 2026)


def test_native_id_only_price_requires_the_unique_league_game(provider):
    schedule(provider)
    row = price(offer(5, "Home +1.5", "1.10"))
    row["game_id"] = row.pop("game")["id"]
    provider.responses["odds", 97, 2026] = [row]
    _, (card,) = run(provider)
    assert len(card.markets) == 15
    row["game_id"] = 123456
    _, (card,) = run(provider)
    assert len(card.markets) == 16


def test_worker_requires_service_and_environment_key(monkeypatch, provider):
    import api_budget
    import config_loader
    import volleyball_daily as daily

    monkeypatch.setattr(daily, "_PATH", provider.path)
    monkeypatch.setattr(api_budget, "DEFAULT_DB_PATH", provider.governor.db_path)
    monkeypatch.setattr(requests, "get", provider.get)
    monkeypatch.setattr(config_loader, "_load_env_config", lambda: ({"api_football_key": None}, []))
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert daily._scheduled_worker()["status"] == "not_scheduled"
    monkeypatch.setenv("INVOCATION_ID", "c"*32)
    assert daily._scheduled_worker()["status"] == "missing_api_key"
    assert not provider.calls
    monkeypatch.setattr(config_loader, "_load_env_config", lambda: ({"api_football_key": "synthetic"}, []))
    report = daily._scheduled_worker()
    assert report["status"] == "completed"
    assert provider.path.exists()
    assert len(provider.calls) == 6
    assert "synthetic" not in provider.path.read_text(encoding="utf-8") + json.dumps(report)


@pytest.mark.parametrize("change", ["swap", "kickoff", "price", "counts", "p", "prior_p"])
def test_revision_data_remains_bound_to_forecast(provider, change):
    from volleyball_daily import read_volleyball

    schedule(provider)
    schedule(provider, 162)
    provider.responses["odds", 97, 2026] = [price(offer(1, "Home +1.5", "1.05"))]
    _, cards = run(provider)
    assert len(cards) == 2
    data = json.loads(provider.path.read_text(encoding="utf-8"))
    row = next(item for item in data["cards"] if item["game"]["game_id"] == 9710)
    if change == "swap":
        row["game"].update(home_id=2, away_id=1)
    elif change == "kickoff":
        kickoff = START + timedelta(minutes=35)
        row["game"].update(kickoff=kickoff.isoformat(), timestamp=int(kickoff.timestamp()))
    elif change == "price":
        row["blocked"] = []
    elif change == "counts":
        row["fit"]["home_games"] = 5
    elif change == "prior_p":
        row["fit"]["prior_home_set_probability"] = 0.3
    else:
        row["fit"]["home_set_probability"] = 0.3
    provider.path.write_text(json.dumps(data), encoding="utf-8")
    actual = read_volleyball(path=provider.path, now=provider.now)
    assert [card.game.game_id for card in actual] == [16210]


def test_bad_league_or_empty_history_must_not_manufacture_evidence(provider):
    schedule(provider)
    schedule(provider, 162)
    provider.responses["games", 97, 2025] = []
    _, cards = run(provider)
    assert [card.game.game_id for card in cards] == [16210]
    assert ("odds", 97, 2026) not in provider.calls


def test_exclusion_is_bound_to_side_and_line_not_market_position(monkeypatch, provider):
    import volleyball_daily as daily

    schedule(provider)
    provider.responses["odds", 97, 2026] = [price(offer(1, "Home +1.5", "1.11"))]
    run(provider)
    original = daily.set_markets
    monkeypatch.setattr(daily, "set_markets", lambda p: original(p)[::-1])
    card, = daily.read_volleyball(path=provider.path, now=provider.now)
    excluded = set(card.forecast.markets) - set(card.markets)
    assert {(m.kind, m.side, m.line) for m in excluded} == {("set_handicap", "home", 1.5)}


def test_schedule_denial_names_only_the_affected_step_and_never_invents_empty_days(provider):
    provider.responses["games", 63, 2026] = {"errors": {"plan": "sensitive provider text"}}
    report, cards = run(provider)
    assert not cards and provider.calls == [("games", 63, 2026)]
    assert report["season"] == 2026
    assert report["stages"][63] == {"schedule": "plan_denied", "history": "not_requested",
                                    "odds": "not_requested", "models": 0, "cards": 0}
    assert report["stages"][66]["schedule"] == "not_requested"
    assert "sensitive" not in json.dumps(report)


def test_optional_price_refusal_does_not_claim_later_calls_or_invalidate_valid_models(provider):
    schedule(provider, 63)
    schedule(provider, 66)
    provider.responses["odds", 63, 2026] = {"errors": {"requests": "private"}}
    report, cards = run(provider)
    assert len(cards) == 2
    assert report["failures"] == {63: "rate_denied"}
    assert report["stages"][63]["odds"] == "rate_denied"
    assert report["stages"][66] == {"schedule": "ok", "history": "ok", "odds": "not_requested",
                                    "models": 1, "cards": 1}
    assert [c for c in provider.calls if c[0] == "odds"] == [("odds", 63, 2026)]
