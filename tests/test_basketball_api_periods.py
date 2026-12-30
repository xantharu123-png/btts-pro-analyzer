"""Only completed, coherent games from already requested basketball UTC pages."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from types import SimpleNamespace

import pytest

import team_sport_prices as prices
from test_team_sport_prices import NOW, Governor, game, odds, row


def _final(*, euro=False, overtime=False):
    start = NOW - timedelta(hours=4)
    return {
        "id": 881 if euro else 880, "date": start.isoformat(), "timestamp": int(start.timestamp()),
        "status": {"short": "AOT" if overtime else "FT", "timer": None},
        "league": {"id": 456 if euro else 12, "name": "Euroleague" if euro else "NBA", "type": "League"},
        "country": {"id": 88, "name": "Europe"} if euro else {"id": 5, "name": "USA"},
        "teams": {"home": {"id": 71, "name": "Alpha"}, "away": {"id": 72, "name": "Beta"}},
        "scores": {
            "home": {"quarter_1": 21, "quarter_2": 26, "quarter_3": 17, "quarter_4": 22,
                     "over_time": 12 if overtime else None, "total": 98 if overtime else 86},
            "away": {"quarter_1": 28, "quarter_2": 18, "quarter_3": 19, "quarter_4": 21 if overtime else 23,
                     "over_time": 8 if overtime else None, "total": 94 if overtime else 88},
        },
    }


def _refresh(path, finals, *, planned=True, matching=True, **changes):
    calls = []
    def get(url, *, params, **kwargs):
        calls.append((url.rsplit("/", 1)[-1], params))
        response = [*finals, *([game()] if matching else [])] if url.endswith("/games") else odds()
        return SimpleNamespace(status_code=200, headers={}, json=lambda: {"errors": [], "response": response})

    if planned:
        changes["capture_periods"] = True
    report = prices.refresh_team_sport_prices(
        [row()], api_key="fixture", now=NOW, path=path, governor=Governor(), get=get, **changes)
    assert calls == [("games", {"date": "2026-09-05"}), *([("odds", {"game": 81})] if matching else [])]
    return report


def test_planned_capture_keeps_prices_and_attempts_identical_to_manual_refresh(tmp_path):
    finals = [_final(), _final(euro=True, overtime=True)]
    manual = _refresh(tmp_path / "manual.json", finals, planned=False, nhl_pages=[])
    assert "basketball_periods" not in manual
    assert not (tmp_path / "sports_completed_history.db").exists()
    path = tmp_path / "planned.json"
    scheduled = _refresh(path, finals)
    assert scheduled.pop("basketball_periods") == {"pages": 1, "finals": 2, "eligible": 2, "archived": 2, "errors": 0}
    assert scheduled == manual
    assert scheduled["quotes"] == 1
    assert path.read_bytes() == (tmp_path / "manual.json").read_bytes()
    history = tmp_path / "sports_completed_history.db"
    assert history.is_file()
    from scanners.basketball_periods import read_periods
    assert not read_periods(history, NOW - timedelta(seconds=1))
    rows = {r["event_id"]: r for r in read_periods(history, NOW + timedelta(seconds=1))}
    assert set(rows) == {"880", "881"}
    ft, aot = rows["880"], rows["881"]
    assert (ft["provider"], ft["league"], ft["start_time"]) == ("API-Basketball", "NBA", "2026-09-05T08:00:00+00:00")
    assert (ft["home_team_id"], ft["away_team_id"], ft["home_team"], ft["away_team"]) == ("71", "72", "Alpha", "Beta")
    assert (ft["home_score"], ft["away_score"]) == (86, 88)
    assert ft["quarters"] == [[21, 28], [26, 18], [17, 19], [22, 23]]
    assert ft["overtime_total"] is None
    assert (aot["league"], aot["home_score"], aot["away_score"]) == ("Euroleague", 98, 94)
    assert aot["quarters"][-1] == [22, 21]
    assert aot["overtime_total"] == [12, 8]


@pytest.mark.parametrize("field, value", [
    ("id", True), ("id", 0), ("league.id", 99), ("league.id", 12.0),
    ("league.name", "NBA - Las Vegas Summer League"), ("league.name", "NBA W"),
    ("league.name", "NBA U18"), ("country.name", "Europe"), ("country.id", 888),
    ("status.short", "Q4"), ("status.short", "ABD"), ("status.short", "AWD"),
    ("teams.home.id", -71), ("teams.away.id", 71), ("teams.away.name", "alpha"),
    ("teams.away.name", "  "), ("teams.home", None),
    ("date", "2026-09-05T08:00:00"), ("timestamp", 1234),
    ("scores.home.quarter_1", None), ("scores.home.quarter_1", True),
    ("scores.away.quarter_4", 23.0), ("scores.away.quarter_4", "23"),
    ("scores.home.total", 85), ("scores.home.over_time", 2), ("scores.away", []),
])
def test_unreliable_final_is_excluded_without_dropping_valid_neighbor(tmp_path, field, value):
    bad = _final()
    target, *attrs = field.split(".")
    owner = bad
    for attr in attrs:
        owner = owner[target]
        target = attr
    owner[target] = value
    report = _refresh(tmp_path / "prices.json", [bad, _final(euro=True)], matching=False)
    assert report["status"] == "complete"
    assert report["basketball_periods"]["eligible"] == 1
    assert report["basketball_periods"]["archived"] == 1


@pytest.mark.parametrize("case", [
    "duplicate_id", "alias_id", "conflicting_league", "conflicting_country", "wrong_day",
    "future", "missing_ot", "untied_ot", "tied_final", "ft_tied", "unknown_quarter", "zero_final",
])
def test_no_uncertain_periods_or_reconstructed_overtime(tmp_path, case):
    final = _final(euro=True, overtime=True)
    finals = [final]
    if case == "duplicate_id":
        finals.append(dict(final, status={"short": "NS"}))
    elif case == "alias_id":
        finals.append(dict(final, id=991))
    elif case in ("conflicting_league", "conflicting_country"):
        second = deepcopy(final)
        second["id"] = 991
        second["teams"]["home"]["id"] = 73
        second[case.split("_")[1]]["id"] = 8888
        finals.append(second)
    elif case in ("wrong_day", "future"):
        start = NOW + (timedelta(hours=1) if case == "future" else -timedelta(days=1))
        final.update(date=start.isoformat(), timestamp=int(start.timestamp()))
    elif case == "missing_ot":
        del final["scores"]["home"]["over_time"]
    elif case == "untied_ot":
        final["scores"]["home"].update(quarter_1=22, over_time=11)
    elif case == "tied_final":
        final["scores"]["home"].update(over_time=8, total=94)
    elif case == "ft_tied":
        final = _final()
        final["scores"]["away"].update(quarter_4=21, total=86)
        finals = [final]
    elif case == "unknown_quarter":
        final["scores"]["home"]["quarter_5"] = 9
    elif case == "zero_final":
        final = _final()
        final["scores"]["home"].update(quarter_1=0, quarter_2=0, quarter_3=0, quarter_4=0, total=0)
        finals = [final]
    report = _refresh(tmp_path / "prices.json", finals)
    assert report["quotes"] == 1
    assert report["basketball_periods"]["eligible"] == 0
    assert report["basketball_periods"]["archived"] == 0
    assert not (tmp_path / "sports_completed_history.db").exists()


def test_archive_failure_cannot_change_quotes_or_expose_messages(tmp_path, monkeypatch):
    from scanners import basketball_periods
    path = tmp_path / "quotes.json"
    def fail(*args):
        assert path.is_file()
        raise OSError("private message")
    monkeypatch.setattr(basketball_periods, "archive_external", fail)
    report = _refresh(path, [_final()])
    assert report["basketball_periods"] == {"pages": 1, "finals": 1, "eligible": 1, "archived": 0, "errors": 1}
    assert report["status"] == "complete" and not report["errors"]
    assert "private" not in json.dumps(report)
    assert prices.load_cached_quote(row(), now=NOW, path=path).best_odds == 1.75
    assert list(json.loads(path.read_text())["attempts"].values()) == [NOW.isoformat()]


def test_each_games_page_retains_own_retrieval_clock_and_failure_scope(tmp_path, monkeypatch):
    from scanners import basketball_periods
    # Two days across midnight UTC. The simulated second request returns only
    # after the early game on that page has finished.
    clock = NOW
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return clock.astimezone(tz)
    monkeypatch.setattr(prices, "datetime", Clock)

    def get(url, *, params, **kwargs):
        nonlocal clock
        next_day = params["date"] == "2026-09-06"
        clock = NOW + (timedelta(days=1) if next_day else timedelta(seconds=3))
        final = _final(euro=next_day)
        if next_day:
            start = clock - timedelta(hours=4)
            final.update(date=start.isoformat(), timestamp=int(start.timestamp()))
        return SimpleNamespace(status_code=200, headers={}, json=lambda: {"errors": [], "response": [final]})

    second = row(scheduled_start="2026-09-06T18:00:00+00:00", provider_event_id="native-2")
    def run(folder):
        return prices.refresh_team_sport_prices([row(), second], api_key="fixture", path=folder / "pages.json",
            capture_periods=True, governor=Governor(), get=get)
    report = run(tmp_path)
    assert report["basketball_periods"] == {"pages": 2, "finals": 2, "eligible": 2, "archived": 2, "errors": 0}
    history = tmp_path / "sports_completed_history.db"
    assert [r["observed_at"] for r in basketball_periods.read_periods(history, clock)] == [
        "2026-09-05T12:00:03+00:00", "2026-09-06T12:00:00+00:00"]
    clock = NOW
    original = basketball_periods.archive_external
    def write(path, observed, entries):
        if observed.date() == NOW.date():
            raise OSError("first page blocked")
        return original(path, observed, entries)
    monkeypatch.setattr(basketball_periods, "archive_external", write)
    report = run(tmp_path / "partial")
    assert report["status"] == "complete"
    assert report["basketball_periods"] == {"pages": 2, "finals": 2, "eligible": 2, "archived": 1, "errors": 1}
