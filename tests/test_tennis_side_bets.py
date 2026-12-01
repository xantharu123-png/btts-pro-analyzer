"""Tests for the side-market shadow store (set totals / set handicap)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from tennis import shadow


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow, "DB_PATH", tmp_path / "side_test.db")
    yield


def _prediction_id(day_offset=0) -> int:
    class _Pred:
        player_a, player_b = "Alpha A.", "Beta B."
        surface, best_of = "Hard", 3
        p_a_raw = p_a_cal = 0.62
        gates = []
        verdict = "KEINE WETTE"
        recommended_side = None
        recommended_edge = 0.0

        def market_summary(self):
            return {"over_2_5_sets": 0.55}

    start = datetime.now(timezone.utc) + timedelta(days=day_offset, minutes=30)
    return shadow.store_prediction(
        start.date().isoformat(),
        "ATP",
        "Test Open",
        _Pred(),
        scheduled_start_utc=start.isoformat(),
    )


class TestSideBets:
    def test_store_and_settle_win(self, tmp_db):
        pid = _prediction_id()
        bet_id = shadow.store_side_bet(pid, "over_2_5_sets", 0.55, 2.10, 0.074)
        captured = datetime.now(timezone.utc).timestamp()
        shadow.record_side_closing_price(
            bet_id,
            2.00,
            captured_utc=captured,
        )
        shadow.settle_side_bet(bet_id, "2:1")
        summary = shadow.side_bet_summary()
        assert summary["side_bets"] == 1
        assert summary["settled"] == 1
        assert summary["units"] == pytest.approx(1.10, abs=0.01)
        assert summary["clv_samples"] == 1
        assert summary["clv"] == pytest.approx(0.05, abs=0.001)

    def test_under_loses_on_three_sets(self, tmp_db):
        pid = _prediction_id()
        bet_id = shadow.store_side_bet(pid, "under_2_5_sets", 0.45, 1.80, 0.06)
        shadow.settle_side_bet(bet_id, "1:2")
        summary = shadow.side_bet_summary()
        assert summary["units"] == pytest.approx(-1.0, abs=0.01)

    def test_set_handicap_perspective(self, tmp_db):
        pid = _prediction_id()
        a_bet = shadow.store_side_bet(pid, "set_a_2_0", 0.30, 3.00, 0.10)
        b_bet = shadow.store_side_bet(pid, "set_b_2_0", 0.20, 4.50, 0.10)
        shadow.settle_side_bet(a_bet, "2:0")   # A covers
        shadow.settle_side_bet(b_bet, "2:0")   # B does NOT cover
        summary = shadow.side_bet_summary()
        assert summary["units"] == pytest.approx(2.00 - 1.00, abs=0.01)

    def test_retirement_voids_everything(self, tmp_db):
        pid = _prediction_id()
        bet_id = shadow.store_side_bet(pid, "set_a_2_0", 0.30, 3.00, 0.10)
        shadow.settle_side_bet(bet_id, "ret")
        summary = shadow.side_bet_summary()
        assert summary["units"] == pytest.approx(0.0, abs=0.01)
        assert summary["settled"] == 0  # void bets don't count as decided

    def test_unknown_market_rejected(self, tmp_db):
        with pytest.raises(ValueError):
            shadow.store_side_bet(1, "over_21_5_games", 0.5, 2.0, 0.1)

    def test_open_side_bets_joins_match_info(self, tmp_db):
        pid = _prediction_id()
        shadow.store_side_bet(pid, "over_2_5_sets", 0.55, 2.10, 0.074)
        rows = shadow.open_side_bets()
        assert len(rows) == 1
        assert rows[0]["player_a"] == "Alpha A."
        with shadow._connect() as conn:
            expected_date = conn.execute(
                "SELECT match_date FROM predictions WHERE id=?",
                (pid,),
            ).fetchone()[0]
        assert rows[0]["match_date"] == expected_date

    def test_summary_excludes_side_bets_from_legacy_model(self, tmp_db):
        pid = _prediction_id()
        shadow.store_side_bet(pid, "over_2_5_sets", 0.55, 2.10, 0.074)
        with shadow._connect() as conn:
            conn.execute(
                "UPDATE predictions SET model_version='legacy-model' WHERE id=?",
                (pid,),
            )

        summary = shadow.side_bet_summary()

        assert summary["side_bets"] == 0
        assert summary["model_version"] == shadow.TENNIS_MODEL_VERSION


@pytest.mark.parametrize('invalid', ['3:0', '2:2', 'Typo', None])
def test_invalid_set_result_neither_loses_nor_overwrites_a_shadow_bet(tmp_db, invalid):
    pid = _prediction_id()
    bet_id = shadow.store_side_bet(pid, 'over_2_5_sets', .55, 2.1, .074)

    with pytest.raises(ValueError, match='Best-of-3'):
        shadow.settle_side_bet(bet_id, invalid)
    assert shadow.side_bets_for([pid])[0]['settled'] == 0
    shadow.settle_side_bet(bet_id, '2:1')
    shadow.settle_side_bet(bet_id, '2:1')
    with pytest.raises(ValueError, match='already settled'):
        shadow.settle_side_bet(bet_id, '2:0')
    bet, = shadow.side_bets_for([pid])
    assert (bet['result'], bet['won'], bet['pnl']) == ('2:1', 1, pytest.approx(1.1))


def test_daily_settlement_moves_match_and_set_bet_in_one_transaction(tmp_db, monkeypatch):
    from scripts import tennis_daily as daily

    pid = _prediction_id()
    side = shadow.store_side_bet(pid, 'over_2_5_sets', .55, 2.1, .074)
    start = datetime.now(timezone.utc) - timedelta(days=2)
    past = start.isoformat()
    with shadow._connect() as db:
        db.execute('''UPDATE predictions SET fixture_source='ESPN', provider_event_id='99',
            scheduled_start_utc=?, match_date=? WHERE id=?''', (past, start.date().isoformat(), pid))
        db.execute('''CREATE TRIGGER block_side_update BEFORE UPDATE OF settled ON side_bets
            BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END''')
    result = dict(provider_event_id='99', player_a='Alpha A.', player_b='Beta B.', winner='Alpha A.',
                  winner_sets=2, loser_sets=1, termination='normal',
                  result_observed_at=(start+timedelta(hours=2)).isoformat())
    monkeypatch.setattr(daily, 'fetch_results_espn', lambda *_: [result])

    with pytest.raises(sqlite3.IntegrityError, match='synthetic failure'):
        daily.auto_settle_completed()
    with shadow._connect() as db:
        assert db.execute('SELECT settled FROM predictions WHERE id=?', (pid,)).fetchone() == (0,)
        db.execute('DROP TRIGGER block_side_update')
    assert daily.auto_settle_completed() == 1
    bet, = shadow.side_bets_for([pid])
    assert (bet['id'], bet['settled'], bet['result'], bet['won']) == (side, 1, '2:1', 1)


@pytest.mark.parametrize('termination,sets,expected', [('normal', (2, 1), ('2:1', 1)),
                                                       ('retirement', (1, 0), ('ret', None)),
                                                       ('walkover', (None, None), ('ret', None))])
def test_daily_recovers_interrupted_side_settlement_from_verified_frozen_parent(
    tmp_db, monkeypatch, termination, sets, expected,
):
    from scripts import tennis_daily as daily

    start = datetime.now(timezone.utc) - timedelta(days=2)
    pid = _prediction_id()
    orphan = shadow.store_side_bet(pid, 'over_2_5_sets', .55, 2.1, .074)
    unknown = _prediction_id(day_offset=1)
    untouched = shadow.store_side_bet(unknown, 'over_2_5_sets', .55, 2.1, .074)
    winner = None if termination == 'walkover' else 'Alpha A.'
    with shadow._connect() as db:
        db.execute('''UPDATE predictions SET best_of=3, settled=1, termination=?, ret_flag=?,
            actual_winner=?, player_a_sets=?, player_b_sets=?, ret_set=?, match_date=?, provider_event_id='99',
            scheduled_start_utc=?, result_observed_at=?, fixture_source='ESPN', created_utc=? WHERE id=?''',
            (termination, int(termination == 'retirement'), winner, *sets,
             sum(sets) if termination == 'retirement' else None, start.date().isoformat(),
             start.isoformat(), (start+timedelta(hours=2)).isoformat(), (start-timedelta(hours=3)).timestamp(), pid))
        db.execute('UPDATE side_bets SET created_utc=? WHERE id=?', (start.timestamp()-3600, orphan))
        db.execute('UPDATE predictions SET settled=1 WHERE id=?', (unknown,))
    monkeypatch.setattr(daily, 'fetch_results_espn', lambda *_: pytest.fail('result re-fetched'))
    monkeypatch.setattr(daily, 'fetch_results_sofascore', lambda *_: pytest.fail('result re-fetched'))

    assert daily.auto_settle_completed() == 0  # recovery is a set-market row, not a new match
    recovered = {bet['id']: bet for bet in shadow.side_bets_for([pid, unknown])}
    assert (recovered[orphan]['result'], recovered[orphan]['won']) == expected
    assert recovered[untouched]['settled'] == 0
    assert daily.auto_settle_completed() == 0


@pytest.mark.parametrize('corrupt', ['early_result', 'late_tracking', 'contradictory_score', 'unknown_source'])
def test_recovery_does_not_guess_an_unproven_set_result(tmp_db, corrupt):
    start = datetime.now(timezone.utc)-timedelta(days=2)
    pid = _prediction_id()
    orphan = shadow.store_side_bet(pid, 'over_2_5_sets', .55, 2.1, .074)
    with shadow._connect() as db:
        db.execute('''UPDATE predictions SET settled=1, termination='normal', actual_winner='Alpha A.',
            player_a_sets=2, player_b_sets=1, fixture_source='ESPN', provider_event_id='99',
            scheduled_start_utc=?, result_observed_at=?, created_utc=? WHERE id=?''',
            (start.isoformat(), (start+timedelta(hours=2)).isoformat(), start.timestamp()-7200, pid))
        db.execute('UPDATE side_bets SET created_utc=? WHERE id=?', (start.timestamp()-3600, orphan))
        if corrupt == 'early_result':
            db.execute('UPDATE predictions SET result_observed_at=? WHERE id=?', ((start-timedelta(hours=1)).isoformat(), pid))
        elif corrupt == 'late_tracking':
            db.execute('UPDATE side_bets SET created_utc=? WHERE id=?', (start.timestamp(), orphan))
        elif corrupt == 'contradictory_score':
            db.execute('UPDATE predictions SET player_a_sets=1, player_b_sets=2 WHERE id=?', (pid,))
        else:
            db.execute('UPDATE predictions SET fixture_source=NULL WHERE id=?', (pid,))
    assert shadow.recover_open_side_settlements() == 0
    assert shadow.side_bets_for([pid])[0]['settled'] == 0
