"""Public recent-phase receipts keep old aliases and settlement intact."""

from contextlib import closing
import sqlite3

import pytest

import live_tip_ledger as ledger
import live_tip_surface as surface
from test_live_comparison_ledger import observation
from test_live_only_ledger import LIVE_MODEL, LIVE_POLICY, written
from test_live_tip_ledger import NOW, Provider, fixture, goal, record, settle


PHASE_MODEL = "live-restspiel-recent-phase-v3"
PHASE_POLICY = "first-displayed-live-market-recent-phase-regulation-v3"
RESEARCH_MODEL = "live-restspiel-recent-pressure-v2"


def test_visible_phase_receipt_gets_its_own_exact_public_policy(tmp_path, monkeypatch):
    db = tmp_path / "phase.db"
    writer = ledger.record_displayed_live_tip
    monkeypatch.setattr(ledger, "record_displayed_live_tip", lambda **kw: writer(db_path=db, now=NOW, **kw))
    candidate, row = observation()
    row["model_version"] = PHASE_MODEL
    for probability in (76.0, 88.0):
        candidate.model_probability = probability
        surface.record_visible_analysis(candidate, row, snapshot_at=NOW, age_seconds=0)
    assert ledger.LIVE_PHASE_COMPARISON_POLICY_VERSION == PHASE_POLICY
    assert written(db) == [(123, "ft_result", "home", PHASE_MODEL, PHASE_POLICY, "open")]
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT probability, shown_at FROM live_tips").fetchall() == [(0.76, NOW.isoformat())]


@pytest.mark.parametrize(("version", "policy"), [
    (PHASE_MODEL, None),
    (PHASE_MODEL, LIVE_POLICY),
    (PHASE_MODEL, ledger.COMPARISON_POLICY_VERSION),
    (" " + PHASE_MODEL, PHASE_POLICY),
    (PHASE_MODEL.upper(), ledger.COMPARISON_POLICY_VERSION),
    (PHASE_MODEL + ":unknown", ledger.COMPARISON_POLICY_VERSION),
    (LIVE_MODEL, PHASE_POLICY),
    (RESEARCH_MODEL, PHASE_POLICY),
    (RESEARCH_MODEL, ledger.COMPARISON_POLICY_VERSION),
    (RESEARCH_MODEL, None),
])
def test_malformed_or_research_model_cannot_create_public_phase_receipt(tmp_path, version, policy):
    db = tmp_path / "blocked.db"
    with pytest.raises(ValueError):
        record(db, "ft_result", "home", model_version=version, policy_version=policy)
    assert not db.exists()


@pytest.mark.parametrize(("alias", "market", "side"), [
    ("home_minus_0_5", "ft_result", "home"),
    ("away_minus_0_5", "ft_result", "away"),
    ("home_plus_0_5", "ft_dc", "1x"),
    ("away_plus_0_5", "ft_dc", "x2"),
])
def test_v3_equivalent_of_archived_handicap_is_not_counted_twice(tmp_path, alias, market, side):
    db = tmp_path / "aliases.db"
    assert record(db, "ft_handicap", alias, model_version=LIVE_MODEL, policy_version=LIVE_POLICY)
    assert not record(db, market, side, model_version=PHASE_MODEL, policy_version=PHASE_POLICY)
    assert record(db, "ft_handicap", "home_minus_1_5", model_version=PHASE_MODEL, policy_version=PHASE_POLICY)
    assert written(db) == [
        (123, "ft_handicap", alias, LIVE_MODEL, LIVE_POLICY, "open"),
        (123, "ft_handicap", "home_minus_1_5", PHASE_MODEL, PHASE_POLICY, "open"),
    ]


def test_v3_requires_canonical_market_and_does_not_fall_back_to_a_legacy_label(tmp_path, monkeypatch):
    candidate, row = observation()
    row["model_version"] = PHASE_MODEL
    row["live_comparison"].update(market="ft_handicap", side="home_minus_0_5",
                                  market_label="Handicap", label="Blau Handicap −0,5")
    candidate.market, candidate.selection = "Handicap", "Blau Handicap −0,5"
    assert surface.live_snapshot_fields(candidate, row, red=False) is None
    db = tmp_path / "canonical.db"
    with pytest.raises(ValueError):
        record(db, "ft_handicap", "home_minus_0_5", model_version=PHASE_MODEL, policy_version=PHASE_POLICY)
    assert not db.exists()
    row.pop("live_comparison")
    candidate.market, candidate.selection = "Noch ein Tor", "Mindestens 1 weiteres Tor"
    monkeypatch.setattr(ledger, "record_displayed_live_tip", lambda **_: pytest.fail("legacy writer reached"))
    assert surface.live_snapshot_fields(candidate, row, red=False) is None
    surface.record_visible_analysis(candidate, row, snapshot_at=NOW, age_seconds=0)


def test_phase_receipts_keep_history_and_settle_regulation_markets(tmp_path):
    db = tmp_path / "settle.db"
    assert record(db, "ft_handicap", "home_minus_0_5", model_version=LIVE_MODEL, policy_version=LIVE_POLICY)
    assert record(db, "ft_handicap", "home_minus_1_5", model_version=PHASE_MODEL, policy_version=PHASE_POLICY)
    assert record(db, "ft_result", "draw", fixture_id=124, model_version=PHASE_MODEL, policy_version=PHASE_POLICY,
                  home_goals=1, away_goals=0)
    assert record(db, "next_scorer", "away", fixture_id=125, model_version=PHASE_MODEL, policy_version=PHASE_POLICY)
    finals = {123: fixture("AET", (1, 0), (2, 0), fixture_id=123),
              124: fixture(fulltime=(0, 0), fixture_id=124),
              125: fixture(fulltime=(1, 1), fixture_id=125)}
    api = Provider(finals, {"response": [goal(10, 15), goal(20, 90, 9)]})
    assert settle(db, api)["settled"] == 4
    assert api.calls == [("fixtures", {"id": 123}), ("fixtures", {"id": 124}),
                         ("fixtures", {"id": 125}), ("fixtures/events", {"fixture": 125})]
    assert written(db) == [
        (123, "ft_handicap", "home_minus_0_5", LIVE_MODEL, LIVE_POLICY, "won"),
        (123, "ft_handicap", "home_minus_1_5", PHASE_MODEL, PHASE_POLICY, "lost"),
        (124, "ft_result", "draw", PHASE_MODEL, PHASE_POLICY, "won"),
        (125, "next_scorer", "away", PHASE_MODEL, PHASE_POLICY, "won"),
    ]
