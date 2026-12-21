"""Isolated regulation score model, independent of bookmaker receipts."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from handball_pilot import _path, run_europe, run_pilot
from handball_publication import read_handball_model_selections
from scanners.api_handball import HANDBALL_LEAGUES, HandballGame

NOW = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)
DE = next(lg for lg in HANDBALL_LEAGUES if lg.code == 'DE')
IDS = {'ES': 51, 'DE': 39, 'DK': 61, 'FR': 62, 'HU': 63}


def history():
    return [(i, j, 31 + (k + i) % 5, 27 + (2 * k + j) % 5)
            for k in range(5) for i in range(1, 5) for j in range(1, 5) if i != j]


def scores(rows, *, weights=None):
    from handball_pilot_model import predict_score_distribution

    return predict_score_distribution(rows, home_id=1, away_id=2,
                                      weights=weights if weights is not None else [1.] * len(rows))


def test_attack_and_opposing_defence_enter_separately_and_home_edge_is_learned():
    base = scores(history())
    assert base.home - base.away == pytest.approx(4.)
    assert base.home_edge == pytest.approx(4.)
    attack = scores([(i, j, h + 3 * (i == 1), a + 3 * (j == 1)) for i, j, h, a in history()])
    defence = scores([(i, j, h - 3 * (j == 2), a - 3 * (i == 2)) for i, j, h, a in history()])
    assert attack.home > base.home > defence.home
    assert abs(attack.away - base.away) < attack.home - base.home
    assert min(base.home_sd, base.away_sd, base.margin_sd) > 0


def test_stronger_previous_opponents_and_recent_form_change_the_distribution():
    # Neither team's own results change. Only the other opponents' matches change.
    rows = [r for r in history() if set(r[:2]) != {1, 4}] * 2
    stronger = [(i, j, h + 4 * (i == 3 and j == 4), a + 4 * (j == 3 and i == 4))
                for i, j, h, a in rows]
    assert scores(stronger).home - scores(stronger).away > scores(rows).home - scores(rows).away
    recent = [(i, j, h + 4 * (i == 1), a + 4 * (j == 1)) for i, j, h, a in rows]
    assert scores(rows + recent, weights=[.5]*len(rows) + [1.]*len(rows)).home > scores(rows + recent).home
    assert scores(rows[:12]) is None
    assert scores([(1, 2, 31, 30), (2, 1, 27, 30)] * 25) is None
    assert scores(history(), weights=[0.] * 60) is None


def test_probabilities_cover_signed_handicaps_and_both_teams_monotonically():
    from handball_lines import probabilities

    fit = scores(history())
    pp = probabilities(fit)
    assert len(pp) == 10
    assert pp['home_-5.5'] < .5 < pp['home_-2.5'] < pp['home_+2.5'] < pp['home_+5.5']
    assert pp['home_over_30.5'] > pp['away_over_30.5']
    for team in ('home', 'away'):
        assert pp[team+'_over_28.5'] > pp[team+'_over_30.5'] > pp[team+'_over_32.5']
    assert probabilities(replace(fit, away=30.5))['away_over_30.5'] == .5


class LeagueFeed:
    def __init__(self):
        self.calls = []
        self.score = None
        self.shift = 0
        self.rows = history()

    def league_games(self, league, season):
        self.calls.append(('games', league.code))
        assert season == 2026
        def game(key, when, home, away, score):
            return HandballGame(key, IDS[league.code], season, when, home, away,
                                f'Team {home}', f'Team {away}', 'FT' if score else 'NS', *(score or (None, None)))

        return [game(n, NOW - timedelta(days=90 - n, hours=1), i, j, (h, a))
                for n, (i, j, h, a) in enumerate(self.rows, 1)] + [
            game(501, NOW + timedelta(hours=12 + self.shift), 1, 2, self.score)]

    def league_prices(self, league, season, **kwargs):
        self.calls.append(('prices', league.code))
        return {}


def test_five_leagues_preprice_freeze_no_extra_calls_and_no_post_start_display(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = LeagueFeed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    assert sorted(feed.calls) == sorted((kind, code) for kind in ('games', 'prices') for code in IDS)
    picks = read_handball_model_selections(now=NOW, directory=tmp_path)
    assert {pick.event_id.split(':')[0] for pick in picks} == set(IDS)
    for pick in picks:
        assert pick.line_fit.games == 60
        assert pick.line_fit.home_edge == pytest.approx(4., abs=.1)
    assert not read_handball_model_selections(now=NOW + timedelta(hours=12), directory=tmp_path)


def _run(directory, feed, day=0):
    path = _path(NOW, 'DE', directory)
    run_pilot(feed, path=path, league=DE, clock=lambda: NOW + timedelta(days=day))
    return json.loads(path.read_text(encoding='utf-8'))


def test_same_day_finals_are_not_history_and_form_reacts_to_order(tmp_path):
    feed = LeagueFeed()
    original = _run(tmp_path / 'a', feed)['forecasts']['501']['lines']
    feed.rows.reverse()
    reverse = _run(tmp_path / 'b', feed)['forecasts']['501']['lines']
    assert original['reference'] == reverse['reference']
    assert original['fit'] != reverse['fit']
    feed.rows += history()[:29]
    # 89th starts yesterday, 90th is already final on the day of the forecast.
    plain = _run(tmp_path / 'c', feed)['forecasts']['501']['lines']
    feed.rows.append((1, 2, 99, 0))
    assert plain == _run(tmp_path / 'd', feed)['forecasts']['501']['lines']


def test_frozen_prospective_pairs_are_not_historical_backfills(tmp_path):
    from handball_lines import read_line_comparison

    feed = LeagueFeed()
    frozen = _run(tmp_path, feed)['forecasts']['501']['lines']
    def report(day):
        return read_line_comparison(directory=tmp_path, as_of=NOW + timedelta(days=day))['DE']

    assert report(0)['open'] == 1
    feed.score = (30, 33)
    settled = _run(tmp_path, feed, 1)
    assert settled['forecasts']['501']['lines'] == frozen
    comparison = report(1)
    assert comparison['decided'] == 1 and comparison['status'] == 'collecting'
    assert len(comparison['lines']) == 10
    line = comparison['lines']['home_+2.5']
    assert line['model'] == {'decided': 1, 'wins': 0}
    assert line['model_brier'] > .25
    assert line['reference_brier'] == pytest.approx(frozen['reference']['home_+2.5']**2)
    assert comparison['lines']['away_over_32.5']['model']['wins'] == 0
    assert report(0)['decided'] == 0
    feed.score = (34, 30)
    _run(tmp_path, feed, 2)
    assert report(2)['lines']['home_+2.5']['model']['wins'] == 1
    feed.shift = 1
    _run(tmp_path, feed, 3)
    assert report(3)['decided'] == 0


def test_prospective_cli_does_not_claim_offers_for_prior_cards(tmp_path, capsys):
    from handball_line_study import main

    assert main(['--directory', str(tmp_path), '--prospective', '--as-of', NOW.isoformat()]) is None
    report = json.loads(capsys.readouterr().out)
    assert set(report['leagues']) == set(IDS)
    assert report['scope'] == 'frozen_handball_lines_v1'
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('fault', ['unknown', 'game', 'fixture', 'tie_clock', 'probability', 'zero_tail', 'legacy'])
def test_bad_line_pair_cannot_create_a_line_or_invalidate_1x2(tmp_path, monkeypatch, fault):
    from handball_lines import _comparison, validated_pair

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    data = _run(tmp_path, LeagueFeed())
    row = data['forecasts']['501']
    record = row['lines']
    if fault == 'unknown':
        record['version'] = 2
    elif fault == 'game':
        record['event'] = 'FR:501'
    elif fault == 'fixture':
        record['fixture'][2] = 3
    elif fault == 'tie_clock':
        record['decided_at'] = row['fixture'][4]
    elif fault == 'probability':
        record['reference']['home_+5.5'] = True
    elif fault == 'zero_tail':
        record['fit']['home_sd'] = .00001
    else:
        del row['lines']
    assert validated_pair(DE, '501', row) is None
    assert _comparison(DE, data, 2026, NOW)['open'] == 0
    monkeypatch.setattr('handball_publication._league_snapshot', lambda path: data)
    pick, = read_handball_model_selections(now=NOW, directory=tmp_path)
    assert pick.line_fit is None and pick.probability == max(row['p'].values())


def test_no_line_on_exactly_even_market_or_minimal_floating_point_drift():
    from handball_lines import probabilities

    assert probabilities(replace(scores(history()), away=30.5+1e-14))['away_over_30.5'] == .5


def test_daily_readout_is_per_league_and_counts_fixtures_not_ten_bets(tmp_path):
    from handball_pilot import read_europe_report

    feed = LeagueFeed()
    _run(tmp_path, feed)
    feed.score = (30, 33)
    _run(tmp_path, feed, 1)
    daily = read_europe_report(directory=tmp_path, now=NOW+timedelta(days=1))
    assert daily['line_comparison']['DE']['decided'] == 1
    assert daily['line_comparison']['DE']['better_brier'] in range(11)
    assert daily['line_comparison']['DK']['status'] == 'unavailable'
