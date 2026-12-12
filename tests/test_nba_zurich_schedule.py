from datetime import date, datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from context_sources import team_sports_capture, team_sports_status
from scanners import basketball_scanner


def _espn_game(game_id, start):
    return {
        "id": game_id,
        "competitions": [{
            "id": game_id,
            "date": start,
            "status": {"type": {"state": "pre"}},
            "competitors": [
                {"homeAway": "home", "team": {"id": "10", "abbreviation": "BOS"}},
                {"homeAway": "away", "team": {"id": "20", "abbreviation": "NYK"}},
            ],
        }],
    }


def test_nba_zurich_day_includes_previous_espn_calendar_day_without_duplicates(monkeypatch, tmp_path):
    overnight = _espn_game("501", "2026-11-25T03:10:00Z")  # 04:10 Zürich, 22:10 ET on Tuesday
    evening = _espn_game("502", "2026-11-25T19:30:00Z")
    schedule = {
        "20261125": [evening, _espn_game("503", "2026-11-25T23:00:00Z")],
        "20261124-20261125": [overnight, evening, evening, _espn_game("500", "2026-11-24T22:59:00Z"),
                              _espn_game("503", "2026-11-25T23:00:00Z")],
    }
    requests = []

    def fetch(url, *, headers, params, timeout):
        assert url.endswith("/basketball/nba/scoreboard")
        bucket = params["dates"]
        requests.append(params)
        return SimpleNamespace(status_code=200, url=url+"?"+urlencode(params), history=[],
                               json=lambda: {"season":{"year":2027}, "events":schedule.get(bucket, [])})

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    observed = datetime(2026,11,24,12,tzinfo=timezone.utc)
    monkeypatch.setattr(team_sports_capture, "_receipt_now", lambda: observed)
    day = date(2026, 11, 25)
    path = tmp_path/"observations.db"
    with team_sports_capture.capture_team_sports_worker(path=path):
        games = basketball_scanner.BasketballScanner().get_upcoming_games("NBA", day, day)
    assert [(r["game_id"], r["home_team_id"], r["away_team_id"]) for r in games] == [
        ("501", "10", "20"), ("502", "10", "20")
    ]
    assert requests == [{"dates":"20261124-20261125","limit":1000}]
    records = team_sports_status.team_sport_observations_as_of(path, cutoff="2026-11-24T12:01:00+00:00")
    assert any(record["event_key"]=="espn:basketball:501" and
               record["payload"]["request"]["request_window"]=={"start":"2026-11-24","end":"2026-11-25"}
               for record in records)


def test_nba_keeps_other_day_out_even_if_espn_returns_night_games(monkeypatch):
    replies = {
        "20260307": [_espn_game("600", "2026-03-07T22:59:59Z")],
        "20260308": [_espn_game("601", "2026-03-08T23:01:00Z")],
    }
    replies["20260307-20260308"] = [*replies["20260307"], *replies["20260308"]]
    monkeypatch.setattr(basketball_scanner.requests, "get",
        lambda _url, **kw: SimpleNamespace(status_code=200, json=lambda: {"events": replies[kw["params"]["dates"]]}))
    day = date(2026, 3, 8)  # US daylight saving change, not a Zürich offset change.
    assert basketball_scanner.BasketballScanner().get_upcoming_games("NBA", day, day) == []


def test_nba_schedule_http400_falls_back_only_to_the_overlapping_public_days(monkeypatch):
    calls = []

    def fetch(_url, *, params, **_options):
        key = params["dates"]
        calls.append(key)
        if key == "20261124-20261125":
            return SimpleNamespace(status_code=400)
        return SimpleNamespace(status_code=200, json=lambda: {"events": (
            [_espn_game("504", "2026-11-25T04:00:00Z")] if key=="20261124" else []
        )})

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    scanner = basketball_scanner.BasketballScanner()
    day = date(2026,11,25)
    assert [r["game_id"] for r in scanner.get_upcoming_games("NBA",day,day)] == ["504"]
    assert calls == ["20261124-20261125", "20261124", "20261125"]
    assert "nba_schedule" not in scanner.errors


def test_basketball_schedule_failures_keep_provider_and_status_in_service_log(monkeypatch, caplog):
    calls = []

    def fetch(url, **_kwargs):
        calls.append(url)
        status = 403 if url.endswith("/basketball/nba/scoreboard") else 429
        return SimpleNamespace(status_code=status, text="private provider response")

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    scanner = basketball_scanner.BasketballScanner()
    day = date(2026, 12, 5)
    assert scanner.get_upcoming_games("All", day, day) == []
    assert len(calls) == 2
    assert "ESPN" in caplog.text and "HTTP 403" in caplog.text
    assert "EuroLeague" in caplog.text and "HTTP 429" in caplog.text
    assert "private provider response" not in caplog.text


@pytest.mark.parametrize("status", [401, 403, 429])
def test_nba_denial_is_not_retried_by_other_day_or_leaked_into_next_run(monkeypatch, status):
    from wettfinder_automation import _riskobet_default_sources

    now = datetime(2026, 12, 12, 3, tzinfo=timezone.utc)
    attempted = []

    def fetch(url, **kwargs):
        if url.endswith("/basketball/nba/scoreboard"):
            attempted.append("NBA")
            return SimpleNamespace(status_code=status)
        assert "euroleague.net" in url
        attempted.append("EuroLeague")
        return SimpleNamespace(status_code=200, json=lambda: {"data": []})

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    for _ in range(2):
        sources, _due = _riskobet_default_sources({}, now=now, target_date=now.date(), research_due=True)
        for group in (sources["next_day"], sources):
            with pytest.raises(RuntimeError, match=f"HTTP {status}"):
                group["basketball"]()
    assert attempted == ["NBA", "EuroLeague", "EuroLeague"] * 2


def test_espn_denial_does_not_discard_euroleague_or_backdate_receipts(monkeypatch):
    from wettfinder_automation import _riskobet_default_sources

    now = datetime(2026, 12, 12, 3, tzinfo=timezone.utc)
    after_fetch = now.replace(minute=12)
    calls, history = [], []

    def fetch(url, **kwargs):
        if "espn.com" in url:
            calls.append("NBA")
            return SimpleNamespace(status_code=403)
        calls.append("EuroLeague")
        games = [{"id": f"E2026_{day}", "played": False, "utcDate": f"2026-12-{day}T18:00:00Z",
                  "local": {"club": {"code": "MAD"}}, "road": {"club": {"code": "OLY"}},
                  "isNeutralVenue": False} for day in (12, 13)]
        return SimpleNamespace(status_code=200, json=lambda: {"data": games})

    def completed(self, league, start, end, *, as_of=None):
        history.append((league, as_of))
        return []

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    monkeypatch.setattr(basketball_scanner.BasketballScanner, "get_completed_games", completed)
    sources, _ = _riskobet_default_sources({}, now=now, target_date=now.date(), research_due=True,
                                           clock=lambda: after_fetch)
    for group, day in ((sources["next_day"], 13), (sources, 12)):
        batch = group["basketball"]()
        assert [s.starts_at.day for s in batch.snapshots] == [day]
        assert batch.errors and "403" in str(batch.errors)
        assert batch.snapshots[0].modeled_at == after_fetch
    assert history == [("Euroleague", after_fetch)] * 2
    assert calls == ["NBA", "EuroLeague", "EuroLeague"]


def test_unavailable_preview_is_not_an_espn_denial(monkeypatch):
    from wettfinder_automation import _riskobet_default_sources

    now = datetime(2026, 12, 12, 3, tzinfo=timezone.utc)
    attempts = []

    def fetch(url, **kwargs):
        if "espn.com" in url:
            attempts.append(kwargs["params"]["dates"])
            if len(attempts) == 1:
                return SimpleNamespace(status_code=503)
            game = _espn_game("501", "2026-12-12T18:00:00Z")
            return SimpleNamespace(status_code=200, json=lambda: {"events": [game]})
        return SimpleNamespace(status_code=200, json=lambda: {"data": []})

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    sources, _ = _riskobet_default_sources({}, now=now, target_date=now.date(), research_due=True,
                                           history_loaders={"basketball": lambda **_: ()})
    with pytest.raises(RuntimeError, match="503"):
        sources["next_day"]["basketball"]()
    assert len(sources["basketball"]().snapshots) == 1
    assert attempts == ["20261211-20261213", "20261211-20261212"]


def test_basketball_game_started_while_loading_history_is_not_published(monkeypatch):
    from wettfinder_automation import _riskobet_default_sources

    now = datetime(2026, 12, 12, 3, tzinfo=timezone.utc)
    clock = [now]

    def fetch(url, **kwargs):
        games = [_espn_game("510", "2026-12-12T03:05:00Z"), _espn_game("511", "2026-12-12T04:00:00Z")]
        return SimpleNamespace(status_code=200, json=lambda: {"events": games, "data": []})

    def history(**kwargs):
        clock[0] = now.replace(minute=6)
        return ()

    monkeypatch.setattr(basketball_scanner.requests, "get", fetch)
    sources, _ = _riskobet_default_sources({}, now=now, target_date=now.date(), research_due=True,
                                           history_loaders={"basketball": history}, clock=lambda: clock[0])
    batch = sources["basketball"]()
    assert [(s.starts_at, s.modeled_at) for s in batch.snapshots] == [(now.replace(hour=4), now.replace(minute=6))]


def test_espn_single_day_history_must_bind_to_exact_native_day():
    import pytest
    from context_models.contracts import ContextContractError

    url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
    params = {"dates":"20261124", "limit":100}
    response = SimpleNamespace(status_code=200, url=url+"?"+urlencode(params), history=[])
    contract = team_sports_status.response_request(
        "ESPN", url, params, phase="history", window=None, request_key="nba:day:2026-11-24", response=response)
    assert contract["request_window"]=={"start":"2026-11-24","end":"2026-11-24"}
    with pytest.raises(ContextContractError):
        team_sports_status.response_request(
            "ESPN", url, params, phase="history", window=None, request_key="nba:day:2026-11-23", response=response)


def test_espn_schedule_day_receipt_cannot_claim_unrelated_zurich_window():
    import pytest
    from context_models.contracts import ContextContractError

    url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
    params = {"dates":"20261124", "limit":100}
    response = SimpleNamespace(status_code=200, url=url+"?"+urlencode(params), history=[])
    day = date(2026,11,25)
    assert team_sports_status.response_request(
        "ESPN", url, params, phase="schedule", window=(day, day), request_key=None, response=response)
    with pytest.raises(ContextContractError):
        team_sports_status.response_request("ESPN", url, params, phase="schedule",
            window=(date(2026,12,1), date(2026,12,1)), request_key=None, response=response)
