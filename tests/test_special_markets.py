from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from special_markets import build_games, check_offer

NOW = datetime(2026, 12, 28, 13, tzinfo=timezone.utc)


def game(i=123, hours=2, **changes):
    from challenge_engine import CHALLENGE_PREDICTION_VERSION
    base = dict(sport='Fußball', source='automated_wettfinder_forecast', fixture_id=i,
                home_team_id=11, away_team_id=22, home_team='Alpha', away_team='Beta',
                scheduled_start=(NOW + timedelta(hours=hours)).isoformat(),
                model_version=CHALLENGE_PREDICTION_VERSION, model_scope='same_competition',
                modeled_at=NOW.isoformat(), input_cutoff_at=NOW.isoformat(),
                reference_quote={'odds': 1.01}, minimum_odds=5.0)
    base.update(changes)
    return [SimpleNamespace(**base, market_key=k, probability=p)
            for k, p in [('HOME_OVER_0_5', .75), ('AWAY_OVER_0_5', .66)]]


def test_calculate_first_then_use_only_matching_lines(monkeypatch):
    import special_football
    calls = []
    original = special_football.projections

    def project(rows):
        assert all(not any('price' in k or 'quote' in k or 'odds' in k for k in row) for row in rows)
        calls.append('model')
        return original(rows)

    def prices(*args, **kwargs):
        assert args[:3] == (123, 11, 22)
        calls.append('price')
        return {'HALF_WIN_HOME': 1.19, 'HALF_WIN_AWAY': 1.20, 'RESULT_HOME': 1.01, 'STREAK2_AWAY': 12.}

    monkeypatch.setattr(special_football, 'projections', project)
    plain, = build_games(game(), now=NOW, price_lookup=lambda *a, **kw: {})
    checked, = build_games(game(reference_quote=None), now=NOW, price_lookup=prices)
    assert calls == ['model', 'model', 'price']
    assert len(plain.picks) == 10
    assert {p.key for p in plain.picks if p.family == 'Schussmehrheit'} == {
        'SHOTS_HOME', 'SHOTS_DRAW', 'SHOTS_AWAY',
    }
    assert [(p.key, p.probability) for p in checked.picks] == [
        (p.key, p.probability) for p in plain.picks if p.key != 'HALF_WIN_HOME']
    assert [p.probability for p in checked.picks] == sorted((p.probability for p in checked.picks), reverse=True)
    assert {p.key for p in checked.picks if p.priced} == {'HALF_WIN_AWAY', 'STREAK2_AWAY'}


@pytest.mark.parametrize('change', [
    dict(model_scope='other'), dict(modeled_at=(NOW + timedelta(seconds=1)).isoformat()),
    dict(home_team='Beta'), dict(home_team_id=22), dict(source='preview'),
    dict(scheduled_start=NOW.isoformat()), dict(scheduled_start='2026-12-28T18:00'),
])
def test_missing_evidence_or_started_never_goes_to_price(change):
    assert not build_games(game(**change), now=NOW, price_lookup=lambda *a, **kw: pytest.fail('price'))


def test_conflict_and_partial_are_not_merged():
    a, b = game()
    assert not build_games([a, game(124)[1]], now=NOW)
    assert not build_games([a, game(hours=3)[1]], now=NOW)
    assert not build_games([a, b, game(away_team='Other')[0]], now=NOW)
    games = build_games(game()+game(124, 1), now=NOW, price_lookup=lambda *a, **kw: {})
    assert len(games) == 2 and games[0].start < games[1].start


@pytest.mark.parametrize('text,expected', [
    ('1,19', 'floor'), ('1.20', 'below'), ('2,00', 'even'), ('2.1', 'above'),
    ('', 'absent'), ('nan', 'invalid'), ('1e4', 'invalid'), ('1,0001', 'invalid'), ('1,2.0', 'invalid')])
def test_own_offer_is_posthoc_and_not_a_recommendation(text, expected):
    assert check_offer(text, .5) == expected


def _ui():
    from types import SimpleNamespace
    from unittest.mock import patch
    from datetime import datetime, timedelta, timezone
    import app
    from challenge_engine import CHALLENGE_PREDICTION_VERSION

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    forecasts = [SimpleNamespace(sport='Fußball', source='automated_wettfinder_forecast', fixture_id=i,
                 home_team_id=11, away_team_id=22, home_team=f'<b>Alpha{i}</b>', away_team='Beta',
                 scheduled_start=(now + timedelta(minutes=i)).isoformat(),
                 model_version=CHALLENGE_PREDICTION_VERSION, model_scope='same_competition',
                 modeled_at=now.isoformat(), input_cutoff_at=now.isoformat(), market_key=k, probability=p)
                 for i in range(1, 22) for k, p in [('HOME_OVER_0_5', .75), ('AWAY_OVER_0_5', .66)]]
    with (
        patch.object(app, 'automated_wettfinder_snapshot', return_value=SimpleNamespace(status=None, forecasts=forecasts)),
        patch.object(app, '_schedule_wettfinder_cutoff') as cutoff,
        patch('handball_publication.read_handball_model_selections', return_value=()),
        patch('volleyball_daily.read_volleyball', return_value=()),
        patch('special_markets.football_prices', return_value={}),
        patch('tip_publication.record_signal_catalog') as log,
    ):
        app._render_automated_daily_selection()
        cutoff.assert_called_once_with(now + timedelta(minutes=1), None, archive_refresh=False)
        log.assert_not_called()


def test_wettfinder_view_paging_escaping_filters_and_labels():
    from streamlit.testing.v1 import AppTest
    page = AppTest.from_function(_ui, default_timeout=60)
    page.session_state['wettfinder_market_view'] = 'Sondermärkte'
    page.run()
    assert not page.exception
    assert 'Sondermärkte' in page.radio(key='wettfinder_market_view').options
    body = '\n'.join(m.value for m in page.markdown)
    assert '&lt;b&gt;Alpha1' in body and '<b>Alpha1' not in body
    assert 'Halbzeit' in body and 'zuerst' in body and 'in Folge' in body
    assert 'Alpha21' not in body
    page.button(key='special_page_bottom_next').click().run()
    assert not page.exception and 'Alpha21' in '\n'.join(m.value for m in page.markdown)
    page.selectbox(key='special_family').set_value('Torrennen').run()
    assert not page.exception
    body = '\n'.join(m.value for m in page.markdown)
    assert 'zuerst' in body and 'in Folge' not in body and 'Alpha21' not in body
    page.selectbox(key='special_family').set_value('Schussmehrheit').run()
    assert not page.exception
    body = '\n'.join(m.value for m in page.markdown)
    assert 'gleich viele Schüsse' in body and 'alle Schüsse' in body
    assert 'Torrennen' not in body and 'in Folge' not in body
    assert 'zuerst zwei Tore' not in body and 'gewinnt mindestens eine Halbzeit' not in body


def test_offer_binding_tracks_format_and_model_time():
    from dataclasses import replace
    from special_markets_ui import _offer_key
    match, = build_games(game(), now=NOW, price_lookup=lambda *a, **kw: {})
    pick = match.picks[0]
    key = _offer_key(match, pick)
    assert key != _offer_key(replace(match, revision='other'), pick)
    assert key != _offer_key(match, replace(pick, title='Best of 5 +1,5'))
    assert key != _offer_key(match, replace(pick, probability=.99))
    assert key != _offer_key(match, replace(pick, key='OTHER'))


def test_empty_list_does_not_sleep_past_offer_expiry(monkeypatch):
    from unittest.mock import MagicMock
    from special_markets_ui import render_special_markets
    import special_football_prices
    expiry = NOW + timedelta(seconds=5)
    monkeypatch.setattr(special_football_prices, 'next_expiry', lambda **kw: expiry, raising=False)
    assert render_special_markets(MagicMock(), [], now=NOW, handball=(), volleyball=(), pager=None) == expiry


def test_team_card_format_and_distinct_sports_not_merged():
    from tests.test_special_team import NOW as clock, _series, _selection
    series = SimpleNamespace(**dict(_series(5), source="automated_wettfinder_forecast"))
    games = build_games([series], now=clock, handball=[_selection()], price_lookup=lambda *a, **kw: pytest.fail('price'))
    assert len(games) == 2
    cards = {g.sport: g for g in games}
    by_key = {p.key: p.title for p in cards['E-Sport'].picks}
    assert 'Beta +1,5 Maps · mindestens zwei Maps' == by_key['MAP_PLUS_1_5_AWAY']
    assert 'Alpha +2,5 Maps · mindestens eine Map' == by_key['MAP_PLUS_2_5_HOME']
    assert len(cards['Handball'].picks) == 4
    assert all(not p.priced for g in games for p in g.picks)
