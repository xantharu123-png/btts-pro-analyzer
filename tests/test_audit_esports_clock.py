from contextlib import closing
import sqlite3
from datetime import timedelta

import pytest

from esports_shadow import EsportsShadowLog
from tests.test_esports_fixture_revisions import _SETTLE_AT
from tests.test_esports_shadow import _match


def terminal():
    return dict(match_id=55, team1_id=7, team2_id=8, series_type=3,
                winner_team_id=7, score1=2, score2=0, termination="normal",
                scheduled_at="2099-08-01T18:05:00Z", begin_at="2099-08-01T18:08:00Z",
                end_at="2099-08-01T19:44:00Z")


def logged(tmp_path):
    path = tmp_path / "esports_shadow.db"
    log = EsportsShadowLog(path)
    assert log.log_predictions([_match() | {"provider_scheduled_at": _match()["begin_at"]}]) == 1
    return log, path


def test_terminal_delay_has_own_clock_receipt_and_preserves_forecast(tmp_path):
    log, path = logged(tmp_path)
    assert log.settle_open(lambda _: terminal(), now=_SETTLE_AT) == 1
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT scheduled_at,hit FROM esports_shadow_predictions").fetchone()[1] == 1
        assert db.execute("SELECT old_plan,new_plan,actual_start,actual_end,source FROM "
                          "esports_shadow_clock_receipts WHERE match_id=55").fetchone() == (
            "2099-08-01T18:00:00+00:00", "2099-08-01T18:05:00+00:00",
            "2099-08-01T18:08:00+00:00", "2099-08-01T19:44:00+00:00", "terminal")


@pytest.mark.parametrize("change", [
    {"match_id": 2}, {"begin_at": None}, {"series_type": None},
    {"series_type": 5}, {"team1_id": 9}, {"begin_at": "2099-08-01T17:58:00Z"},
    {"end_at": "2099-08-01T18:00:00Z"}, {"end_at": "2100-01-01T00:00:00Z"},
])
def test_ambiguous_delay_never_paid(tmp_path, change):
    log, path = logged(tmp_path)
    assert log.settle_open(lambda _: terminal() | change, now=_SETTLE_AT) == 0
    assert log.superseded_fixture_count() == 1


def test_old_revision_is_not_pending_or_a_loss(tmp_path):
    import consumer_tip_performance as report
    log, path = logged(tmp_path)
    assert not log.settle_open(lambda _: terminal() | {"begin_at": None}, now=_SETTLE_AT)
    r = dict(native_event=["esports", "pandascore", "55"], sport="esports",
             outcome="UNRESOLVED", invalid_result_evidence=False)
    skipped = dict(r, outcome="WIN")
    assert not report._mark_esports_revisions([r], path, _SETTLE_AT - timedelta(seconds=1))
    assert r["outcome"] == "UNRESOLVED"
    assert report._mark_esports_revisions([r, skipped], path, _SETTLE_AT) == {"kickoff": 1}
    assert r["outcome"] == "SUPERSEDED" and skipped["outcome"] == "WIN"
    assert report._matchday_view([dict(r, status=r["outcome"], event_key="esp:55",
                                           quote_status="missing")])["summary"]["open"] == 0


@pytest.mark.parametrize("change", [
    {"begin_at": "2099-08-01T17:48:00Z"},
    {"match_id": 76},
    {"end_at": "2099-08-01T18:05:30Z"},
])
def test_proven_clock_or_identity_contradiction_even_without_plan_change(tmp_path, change):
    log, _ = logged(tmp_path)
    result = terminal() | {"scheduled_at": _match()["begin_at"]} | change
    assert not log.settle_open(lambda _: result, now=_SETTLE_AT)
