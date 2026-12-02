from datetime import timedelta
import hashlib
import sqlite3

import pytest

import consumer_tip_history as history
from football_form_comparison import append_pairs
from tests.test_consumer_tip_performance import AS_OF, NOW, START, SURFACE, card, freeze, paths, settle
from wettfinder_segment_performance import build_segment_performance


def _tip(number, *, primary=True):
    return card(fixture=number) | dict(home_id=10*number, away_id=10*number+1,
                                     featured_role="primary" if primary else "catalogue")


def _pair(number, *, league=39, home=None):
    return dict(fixture_id=number, league_id=league, home_id=home if home is not None else 10*number,
                away_id=10*number+1, kickoff=START, captured_at=NOW,
                model_version="m1", model_scope="same_competition",
                with_form=[.5, .3, .2], without_form=[.48, .3, .22])


def _h(paths, fixture):
    item = _tip(fixture)
    freeze(paths[1], item)
    return item


def test_public_only_sport_league_and_bet_type_with_missing_sample(paths, tmp_path, monkeypatch):
    leads = [_h(paths, i) for i in range(1, 6)]
    # A sidecard on another fixture has no archived event-lead role.
    side = _h(paths, 6) | {"featured_role": "catalogue"}
    items = leads + [side]
    assert history.record_tip_publication(paths[0], surface=SURFACE, rows=items, as_of=NOW)["status"] == "recorded"
    for i, terminal in [(1, "WIN"), (2, "LOSS"), (4, "VOID"), (6, "WIN")]:
        settle(paths[1], monkeypatch, i, terminal)
    pairs = tmp_path / "football_pairs.db"
    append_pairs(pairs, [_pair(1), _pair(2), _pair(3, league=78), _pair(4, home=999)], recorded_at=NOW)
    checksums = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (*paths, pairs)]
    report = build_segment_performance(*paths, from_day=NOW.date(), through_day=NOW.date(), as_of=AS_OF,
                                       football_pairs_db=pairs)
    assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in (*paths, pairs)] == checksums
    total = report["summary"]
    assert total == {"n": 5, "decided": 2, "hits": 1, "losses": 1, "pending": 2, "voids": 1,
                     "unmatched": 0, "hit_rate": .5, "mean_probability": .72,
                     "wilson95": pytest.approx([.0945312057, .9054687943])}
    assert report["without_lead_receipt"] == 1
    assert report["by_sport"] == [dict(sport="football", **total)]
    assert report["by_bet_type"] == [dict(sport="football", bet_type="btts", **total)]
    by_league = {group["league_id"]: group for group in report["by_league"]}
    assert (by_league[39]["n"], by_league[39]["hits"], by_league[39]["losses"]) == (2, 1, 1)
    assert by_league[78]["pending"] == 1
    assert by_league[None]["competition"] is None and by_league[None]["n"] == 2
    assert report["unknown_competition"] == 2


def test_conflicting_exact_football_league_is_not_guessed(paths, tmp_path, monkeypatch):
    lead = _h(paths, 1)
    history.record_tip_publication(paths[0], surface=SURFACE, rows=[lead], as_of=NOW)
    settle(paths[1], monkeypatch)
    pairs = tmp_path / "football_pairs.db"
    append_pairs(pairs, [_pair(1)], recorded_at=NOW)
    # A conflicting canonical legacy/corrupt row needs to fail closed.
    with sqlite3.connect(pairs) as con:
        original = con.execute("SELECT * FROM form_pairs").fetchone()
        conflict = (*original[:1], 78, *original[2:6], "m2", *original[7:])
        con.execute("INSERT INTO form_pairs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", conflict)
    report = build_segment_performance(*paths, from_day=NOW.date(), through_day=NOW.date(),
                                       as_of=AS_OF, football_pairs_db=pairs)
    assert report["summary"]["hits"] == 1
    assert report["unknown_competition"] == 1
    assert report["by_league"][0]["league_id"] is None


def test_unmatched_lead_and_exact_companion_capture(paths, monkeypatch):
    confirmed, unbound = _h(paths, 1), _tip(2)
    saved = history.record_tip_publication(paths[0], surface=SURFACE, rows=[confirmed, unbound], as_of=NOW,
        event_lead_candidates=[confirmed["candidate_id"], unbound["candidate_id"]])
    assert saved["status"] == "recorded"
    settle(paths[1], monkeypatch)
    report = build_segment_performance(*paths, from_day=NOW.date(), through_day=NOW.date(), as_of=AS_OF)
    assert report["summary"]["hits"] == report["summary"]["unmatched"] == 1
    assert report["without_lead_receipt"] == 0
    received = history.read_tip_publications(paths[0], surface="wettfinder_default_event_leads")
    exact = {(pub["publication_id"], tip["tip_id"]) for pub in received for tip in pub["tips"]}
    assert {(row["publication_id"], row["tip_id"]) for row in report["rows"]} == exact


def test_no_archive_does_not_read_pool_or_create_databases(tmp_path):
    absent = tmp_path / "not-created"
    report = build_segment_performance(absent, absent, from_day=NOW.date(), through_day=NOW.date(),
                                       as_of=NOW+timedelta(days=1))
    assert not absent.exists()
    assert report["summary"]["n"] == 0 and report["summary"]["wilson95"] is None


def test_esport_title_does_not_masquerade_as_a_league(paths):
    from riskobet_domain import stable_event_key

    item = card()
    item.update(candidate_id="test-cs2", event_identity=stable_event_key("esports", "pandascore", "7"),
                sport="E-Sport", source="esports_shadow", market_key="H2H", selection="Alpha",
                competitor_a="Alpha", competitor_b="Beta", selected_competitor="Alpha",
                fixture_source="pandascore", provider_event_id="7", competition="CS2", featured_role="primary")
    item.pop("fixture_id")
    freeze(paths[1], item)
    assert history.record_tip_publication(paths[0], surface=SURFACE, rows=[item], as_of=NOW)["status"] == "recorded"
    report = build_segment_performance(*paths, from_day=NOW.date(), through_day=NOW.date(), as_of=AS_OF)
    assert report["by_league"][0]["competition"] is None
    assert report["by_game_title"][0]["game_title"] == "CS2"
    assert report["by_bet_type"][0]["bet_type"] == "match_winner"
