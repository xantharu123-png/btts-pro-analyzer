"""A shadow history is cached per league/day, not per upcoming team pair."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

import football_data_history as history
import shadow_clv_automation as shadow


@pytest.fixture(autouse=True)
def _short_cache_version(monkeypatch):
    # Leave room for the Windows sandbox's long per-test temporary directory.
    monkeypatch.setattr(shadow, "HISTORY_CACHE_VERSION", "v1")


def _fixture(league, event, home, away):
    return {
        "fixture": {
            "id": event,
            "date": "2025-12-29T20:00:00+00:00",
            "status": {"short": "NS"},
        },
        "league": {"id": league, "season": 2025},
        "teams": {
            "home": {"id": event + 100, "name": home},
            "away": {"id": event + 101, "name": away},
        },
    }


@pytest.mark.parametrize(
    ("league", "csv_name", "api_name"),
    [
        (39, "Hull", "Hull City"),
        (40, "Stoke", "Stoke City"),
        (41, "Peterboro", "Peterborough"),
        (42, "Bristol Rvs", "Bristol Rovers"),
        (40, "Norwich", "Norwich"),
    ],
)
def test_cached_history_binds_the_second_pair_without_rewriting_or_refetching(
    tmp_path,
    monkeypatch,
    league,
    csv_name,
    api_name,
):
    day = "2025-12-29"
    first = _fixture(league, 10, "First", "Second")
    later = _fixture(league, 20, api_name, "Rotherham")
    raw = (
        "Date,HomeTeam,AwayTeam,FTHG,FTAG,HC,AC\n"
        f"12/11/2025,{csv_name},First,2,1,7,2\n"
        "13/11/2025,Second,Rotherham,1,1,5,6\n"
    ).encode()
    monkeypatch.setattr(shadow, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(shadow, "MIN_HISTORY_GAMES", 2)
    monkeypatch.setattr(
        shadow,
        "fetch_stat_history",
        lambda league_id, season, events: history.parse_history_csv(
            raw, league_id, season, events
        ),
    )
    monkeypatch.setattr(shadow, "_annotate_xg", lambda *args, **kwargs: None)
    provider = Mock()
    provider.ft_tail.return_value = []
    seeds = shadow._cached_history(provider, league, 2025, first, day)
    assert seeds[0]["teams"]["home"]["id"] < 0 and seeds[1]["teams"]["away"]["id"] < 0
    # The cold path already passes the right fixture to the CSV parser.
    with monkeypatch.context() as cold:
        cold.setattr(shadow, "CACHE_DIR", tmp_path / "cold")
        direct = shadow._cached_history(provider, league, 2025, later, day)
    assert direct[0]["teams"]["home"]["id"] == 120
    assert direct[1]["teams"]["away"]["id"] == 121
    prior = deepcopy(seeds)
    path = shadow._cache_path(
        "history", league, 2025, day, shadow.HISTORY_CACHE_VERSION
    )
    original = path.read_bytes()

    def unexpected(*args, **kwargs):
        pytest.fail("A cache hit must not write or request data")

    for call in ("fetch_stat_history", "_annotate_xg", "atomic_write_bytes"):
        monkeypatch.setattr(shadow, call, unexpected)
    provider.reset_mock()
    original_fixture = deepcopy(later)
    result = shadow._cached_history(provider, league, 2025, later, day)
    assert result[0]["teams"]["home"]["id"] == 120
    assert result[1]["teams"]["away"]["id"] == 121
    assert result[0]["fixture"] == prior[0]["fixture"]
    assert result[0]["challenge_stats"] == prior[0]["challenge_stats"]
    assert result[0]["challenge_source"] == "football-data-results-only"
    assert result[0]["teams"]["home"]["name"] == csv_name
    assert seeds == prior and later == original_fixture
    assert path.read_bytes() == original and not provider.mock_calls


def test_non_english_history_is_not_rebound(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow, "CACHE_DIR", tmp_path)
    day = "2025-12-29"
    sample = [{"fixture": {"id": 1}}]
    path = shadow._cache_path("history", 78, 2025, day, shadow.HISTORY_CACHE_VERSION)
    shadow.atomic_write_bytes(path, shadow.pickle.dumps(sample))
    monkeypatch.setattr(
        history,
        "bind_cached_history",
        lambda *a: pytest.fail("wrong league"),
        raising=False,
    )
    assert (
        shadow._cached_history(
            Mock(), 78, 2025, _fixture(78, 10, "First", "Second"), day
        )
        == sample
    )


def test_binding_error_never_marks_a_good_pickle_as_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow, "CACHE_DIR", tmp_path)
    day = "2025-12-29"
    path = shadow._cache_path("history", 39, 2025, day, shadow.HISTORY_CACHE_VERSION)
    original = shadow.pickle.dumps([])
    shadow.atomic_write_bytes(path, original)

    def fail(*args):
        raise OSError("binding error")

    monkeypatch.setattr(history, "bind_cached_history", fail, raising=False)
    monkeypatch.setattr(
        shadow, "fetch_stat_history", lambda *a: pytest.fail("unexpected provider call")
    )
    with pytest.raises(OSError, match="binding error"):
        shadow._cached_history(
            Mock(), 39, 2025, _fixture(39, 10, "First", "Second"), day
        )
    assert path.read_bytes() == original


def test_reuse_raw_cache_but_not_derived_values_from_duplicate_results(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow, "CACHE_DIR", tmp_path)
    for kind in ("validation", "calibration", "history"):
        for league in (39, 40, 41, 42, 94):
            p = shadow._cache_path(kind, league, 2026, "2026-12-29", "base")
            old = f"{kind}_base_{league}_2026_2026-12-29.pkl"
            assert (p.name != old) == (kind != "history" and league != 94)
