import json
import sqlite3
from datetime import timedelta

import pytest

from football_form_comparison import append_pairs, settle_pairs
from riskobet_automation import run_riskobet
from riskobet_candidates import adapt_football_candidates
from riskobet_store import FrozenRevisionError, RiskBetStore
from test_football_form_comparison import pair
from test_riskobet_candidates import football_pool, KICKOFF, MODELED_AT


def _record(directory, at=MODELED_AT, **kwargs):
    source = adapt_football_candidates(football_pool(**kwargs), modeled_at=at)
    store = RiskBetStore(directory / 'riskobet.db')
    return run_riskobet(football_source=source, store=store, now=at)


def _result(directory, **changes):
    path = directory / 'football_form_comparison.db'
    metadata = pair(fixture_id=77, league_id=10, home_id=100, away_id=200,
                    kickoff=KICKOFF.isoformat(), captured_at=MODELED_AT.isoformat())
    metadata.update(changes)
    assert append_pairs(path, [metadata], recorded_at=MODELED_AT)['inserted'] == 1
    event = {'fixture': {'id': 77, 'date': metadata['kickoff'], 'status': {'short': 'FT'}},
             'league': {'id': metadata['league_id']},
             'teams': {'home': {'id': metadata['home_id']}, 'away': {'id': metadata['away_id']}},
             'goals': {'home': 1, 'away': 2}, 'score': {'fulltime': {'home': 1, 'away': 2}}}
    assert settle_pairs(path, event, observed_at=KICKOFF + timedelta(hours=2))['settled'] == 1


def test_legacy_control_stays_inside_frozen_record_not_in_public_candidates(tmp_path):
    run = _record(tmp_path)
    snap, = run.snapshots
    factor, = [f for f in snap.factors if f.factor_key == 'football_selection_pair_v1']
    assert factor.role.value == 'DISPLAY_ONLY'
    record = json.loads(factor.summary)
    assert record['old'] == 'draw_90_minutes'
    assert record['new'] == 'underdog_team_over_0_5_90_minutes'
    assert len(record['p']) == 5
    assert record['old'] not in {c.market_key for c in run.candidates}
    assert len(run.candidates) == 2


def test_changed_frozen_membership_is_not_a_valid_comparison(tmp_path):
    from riskobet_selection_comparison import report
    _record(tmp_path)
    with sqlite3.connect(tmp_path / 'riskobet.db') as db:
        db.execute("UPDATE snapshots SET content_hash=?", ('0' * 64,))
    db.close()
    with pytest.raises(FrozenRevisionError):
        report(tmp_path, KICKOFF)


def test_away_league_204_and_canonical_tie_break_are_preserved():
    from riskobet_selection_comparison import encode_pair
    p = {'double_chance_90_minutes': .45, 'underdog_team_over_0_5_90_minutes': .45,
         'result_90_minutes': .25, 'draw_90_minutes': .20}
    data = encode_pair(44, 204, 32, 33, 'away', p)
    assert data == encode_pair(44, 204, 32, 33, 'away', dict(reversed(p.items())))
    record = json.loads(data)
    assert record['side'] == 'away' and record['ids'] == [44, 204, 32, 33]
    assert record['old'] == 'result_90_minutes'
    assert record['new'] == 'underdog_team_over_0_5_90_minutes'


def test_first_frozen_pair_once_only_after_native_result_and_not_in_a_pre_result_report(tmp_path):
    from riskobet_selection_comparison import report
    _record(tmp_path)
    _record(tmp_path, MODELED_AT + timedelta(minutes=5), one_goal=.32, two_goals=.20)
    now = KICKOFF + timedelta(hours=3)
    assert report(tmp_path, now)['pending'] == 1
    _result(tmp_path)
    assert report(tmp_path, KICKOFF)['settled'] == 0
    stats = report(tmp_path, now)
    assert stats['paired'] == stats['settled'] == 1
    assert stats['old']['hits'] == 0 and stats['new']['hits'] == 1
    assert stats['old']['expected'] == .25 and stats['new']['expected'] == .65
    assert stats['new_only'] == 1 and stats['old_only'] == 0
    assert stats['by_league']['10']['new_hits'] == 1
    assert stats['by_side']['home']['settled'] == 1
    assert stats['new']['brier'] == pytest.approx(.35**2)
    assert stats['old']['brier'] == pytest.approx(.25**2)
    from math import log
    assert stats['new']['log_loss'] == pytest.approx(-log(.65))
    assert stats['old']['gap_pp'] == pytest.approx(25)
    assert stats['old']['markets']['draw_90_minutes']['log_loss'] == pytest.approx(-log(.75))
    assert stats['same_market']['settled'] == 0
    assert stats['same_market']['brier'] is None
    assert stats['new']['markets']['underdog_team_over_0_5_90_minutes']['expected'] == .65
    assert report(tmp_path, now) == stats


def test_normal_publication_reports_two_arms_for_one_game_without_more_candidates(tmp_path):
    from wettfinder_automation import _publish_football_form_comparison
    _record(tmp_path, one_goal=.82, two_goals=.15, home_win=.16, draw=.16, away_win=.68, dc=.32)
    _result(tmp_path)
    _publish_football_form_comparison(tmp_path / 'wettfinder_latest.json', [],
                                      recorded_at=KICKOFF + timedelta(hours=3))
    stats = json.loads((tmp_path / 'riskobet_selection_latest.json').read_text(encoding='utf-8'))
    assert stats['paired'] == stats['settled'] == stats['different'] == 1
    assert stats['old']['markets']['result_90_minutes']['hits'] == 0
    assert stats['new']['markets']['double_chance_90_minutes']['hits'] == 0
    assert stats['new_only'] == stats['old_only'] == 0


def test_same_market_is_a_pair_not_a_change_and_missing_archive_is_not_created(tmp_path):
    from riskobet_selection_comparison import report
    now = KICKOFF + timedelta(hours=3)
    assert not report(tmp_path, now)['paired']
    assert not list(tmp_path.iterdir())
    _record(tmp_path, one_goal=.9, two_goals=.1, home_win=.08, draw=.19, away_win=.73, dc=.27)
    _result(tmp_path)
    stats = report(tmp_path, now)
    assert stats['different'] == 0 and stats['settled'] == 1
    assert stats['new']['expected'] == stats['old']['expected'] == .19
    assert stats["same_market"]["settled"] == 1 and stats["same_market"]["expected"] == .19


@pytest.mark.parametrize('changes', [
    {'kickoff': (KICKOFF + timedelta(minutes=10)).isoformat()},
    {'league_id': 204}, {'home_id': 200, 'away_id': 100}])
def test_mismatched_results_never_count_as_hits_or_losses(tmp_path, changes):
    from riskobet_selection_comparison import report
    _record(tmp_path)
    _result(tmp_path, **changes)
    stats = report(tmp_path, KICKOFF + timedelta(hours=3))
    assert stats['settled'] == 0 and stats['unmatched'] == 1
    assert stats['new']['hits'] == stats['old']['hits'] == 0
