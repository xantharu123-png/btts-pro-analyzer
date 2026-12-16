"""Blind shadow test: no scan, no changes to the candidate list."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

import challenge_engine as ce
import football_form_comparison as form
import football_away_shadow as shadow
from scripts import away_shadow_report as report
from tests.test_football_away_opponents import games

START = datetime(2026, 12, 28, 17, tzinfo=timezone.utc)
NOW = START - timedelta(hours=10)


def sample(start=START):
    rows = games()
    for r in rows:
        r["fixture"]["date"] = (start - timedelta(days=59-r["fixture"]["id"])).isoformat()
        r["league"]["season"] = 2026
    match = rows.pop()
    match["fixture"]["status"]["short"] = "NS"
    match["goals"] = {"home": None, "away": None}
    return match, rows


def test_same_features_as_offline_for_next_fixture_no_inputs_modified():
    from football_away_opponents import schedule_features
    from football_away_zero import venue_features

    fixture, rows = sample()
    old = deepcopy(rows)
    result = dict(fixture, fixture=dict(fixture["fixture"], status={"short": "FT"}),
                  goals={"home": 0, "away": 7})
    want = venue_features(fixture, rows) + schedule_features(rows + [result])[59]
    assert shadow.features(fixture, rows, NOW) == pytest.approx(want, abs=1e-10)
    assert old == rows
    assert shadow.features(fixture, rows[:15], NOW) is None


def test_csv_identities_are_local_only_and_must_match_source():
    from football_data_history import _pseudo_fixture_id, _pseudo_team_id

    fixture, rows = sample()
    expected = shadow.features(fixture, rows, NOW)
    for r in rows:
        r["challenge_source"] = "football-data-results-only"
        for side in r["teams"].values():
            side["name"] = "Club " + str(side["id"] + 10)
            if side["id"] == 3:
                side["id"] = _pseudo_team_id("club 13")
        event = r["fixture"]
        event.pop("status")
        event["id"] = _pseudo_fixture_id(39, event["date"], r["teams"]["home"]["name"],
                                         r["teams"]["away"]["name"])
    assert shadow.features(fixture, rows, NOW) == pytest.approx(expected, abs=1e-5)
    rows[0]["fixture"]["id"] -= 1
    with pytest.raises(ValueError):
        shadow.features(fixture, rows, NOW)


@pytest.mark.parametrize("home", [.5, .51])
def test_whole_market_vector_and_exact_routing(home):
    from football_away_zero import zero_chance
    matrix = {(1, 0): home, (0, 1): 1-home}
    x = (.1, .2, -.3, .4)
    base, alt = shadow.project(matrix, x)
    assert len(base) == len(alt) == 40
    if home > .5:
        assert base == alt
    else:
        assert base != alt
        assert alt["AWAY_OVER_0_5"] == pytest.approx(1-zero_chance(home, x, shadow.WEIGHTS))
        assert sum(alt[k] for k in ("RESULT_HOME", "RESULT_DRAW", "RESULT_AWAY")) == pytest.approx(1)


def capture(tmp_path, monkeypatch, when=NOW):
    fixture, rows = sample()
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(ce, "datetime", Clock)
    opts = dict(goal_model=ce.PRODUCTION_GOAL_MODEL, candidate_profile=ce.CANDIDATE_PROFILE_WETTFINDER)
    original = ce.build_fixture_candidates(fixture, rows, {}, **opts)
    pairs = []
    collect = shadow.Collector(pairs)
    result = ce.build_fixture_candidates(fixture, rows, {}, form_comparison_capture=collect, **opts)
    assert original == result
    assert len(pairs) == 1
    form.append_pairs(tmp_path / shadow.FORM, pairs, recorded_at=NOW)
    return fixture, collect.publish(tmp_path, lambda: when)


def test_real_hook_first_pair_only_pre_kickoff_and_not_scored_until_mature(tmp_path, monkeypatch):
    match, counts = capture(tmp_path, monkeypatch)
    assert counts["inserted"] == 1
    assert capture(tmp_path, monkeypatch)[1]["duplicates"] == 1
    match.update(goals={"home": 2, "away": 0})
    match["fixture"]["status"]["short"] = "FT"
    observed = START + timedelta(hours=2)
    form.settle_pairs(tmp_path / shadow.FORM, match, observed_at=observed)
    assert report.review(tmp_path, observed)["eligible"] == 0
    summary = report.review(tmp_path, START + timedelta(days=8))
    assert summary["stored"] == summary["eligible"] == 1
    assert summary["status"] == "collecting" and "metrics" not in summary
    # An inconsistent experimental record cannot become evidence.
    with sqlite3.connect(tmp_path / shadow.DB) as db:
        db.execute("UPDATE away_pairs SET payload='{}'")
    with pytest.raises(ValueError):
        report.review(tmp_path, START + timedelta(days=8))


def test_late_publish_never_creates_a_pair(tmp_path, monkeypatch):
    assert capture(tmp_path, monkeypatch, START)[1]["inserted"] == 0
    assert not (tmp_path / shadow.DB).exists()


def test_late_results_and_unmatched_teams_never_count(tmp_path, monkeypatch):
    match, _ = capture(tmp_path, monkeypatch)
    match.update(goals={"home": 0, "away": 1})
    match["fixture"]["status"]["short"] = "FT"
    other = deepcopy(match)
    other["teams"]["away"]["id"] = 88
    form.settle_pairs(tmp_path / shadow.FORM, other, observed_at=START + timedelta(hours=3))
    when = START + timedelta(days=9)
    assert report.review(tmp_path, when)["linked"] == 0
    form.settle_pairs(tmp_path / shadow.FORM, match, observed_at=when)
    data = report.review(tmp_path, when)
    assert data["linked"] == data["missing_or_late"] == 1
    assert data["eligible"] == 0 and "metrics" not in data


def test_shadow_results_scores_all_markets_and_no_advantage_on_identical_pairs():
    old, new = shadow.project(ce.score_matrix(2., .65), (.1, .2, .3, .4))
    assert old == new
    rows = []
    for i in range(25):
        receipt = [None] * 18
        receipt[1], receipt[15], receipt[16] = (39 if i % 2 else 78), 2, i % 2
        rows.append((START + timedelta(days=i), i, receipt, old, new))
    scored = report.score(rows)
    assert scored["all_markets"]["forecasts"] == 1000
    assert scored["all_markets"]["status"] == "not_passed"
    assert scored["guest"]["hits"] == 12
    assert not scored["guest"]["passed"]


def test_fixed_cohort_not_opened_early_or_extended_after_failure(tmp_path, monkeypatch):
    class FakeDB:
        def __init__(self, count):
            self.count = count

        def execute(self, *args):
            return range(self.count)

        def close(self):
            pass

    # Use the real clock, coverage checks and selection in review(), not production data.
    source = FakeDB(999)
    monkeypatch.setattr(form, "_path", lambda path: path)
    monkeypatch.setattr(form, "_open", lambda *_: source)
    monkeypatch.setattr(shadow, "check_schema", lambda db: None)
    monkeypatch.setattr(form, "_check_schema", lambda db: None)
    def unpack(i, _):
        receipt = [None] * 18
        start = START + timedelta(days=i//25)
        receipt[1], receipt[17] = (i % 20) + 1, (start + timedelta(hours=3)).isoformat()
        return start, i, receipt, {"RESULT_HOME": .65 if i % 3 == 0 else .4}, {}

    seen = []
    def score(selected):
        seen.append([r[1] for r in selected])
        return {"guest": {"passed": True}, "all_markets": {"status": "not_passed"}}

    monkeypatch.setattr(report, "unpack", unpack)
    monkeypatch.setattr(report, "score", score)
    when = START + timedelta(days=62)
    assert report.review(tmp_path, when)["status"] == "collecting"
    assert not seen
    source.count = 1080
    assert report.review(tmp_path, when)["status"] == "not_passed"
    assert seen == [list(range(1000))]
