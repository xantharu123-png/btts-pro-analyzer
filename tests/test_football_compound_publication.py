from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

import corner_joint_model
import corner_joint_review as corners

from football_compound_publication import (
    FILENAME, load_compound_view,
    compound_fixture_identity, compound_price_targets, load_football_compounds,
    render_football_compound_html, write_football_compounds,
)


NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
KEY = 'RESULT_BTTS_1_YES'


def packet(**changes):
    return dict(fixture_id=10, league_id=7, home_id=11, away_id=12,
                scheduled_start=(NOW + timedelta(hours=5)).isoformat(), modeled_at=NOW.isoformat(),
                model_scope='same_competition', model_version='verified-law', probabilities={KEY: .27}) | changes


def offer(forecast, **changes):
    return {k: forecast[k] for k in ('fixture_id', 'home_id', 'away_id', 'scheduled_start')} | dict(
        market_key=KEY, odds=4.50, observed_at=NOW.isoformat(), fetched_at=NOW.isoformat()) | changes


def test_catalogue_has_one_forecast_and_only_exact_current_prices(tmp_path):
    path = tmp_path / 'combos.json'
    forecast = packet()
    write_football_compounds(path, NOW, [forecast], {
        'valid': offer(forecast),
        'wrong-start': offer(forecast, scheduled_start=(NOW + timedelta(hours=6)).isoformat(), odds=8.0),
        'wrong-side': offer(forecast, home_id=12, away_id=11, odds=9.0),
        'future-price': offer(forecast, fetched_at=(NOW + timedelta(minutes=1)).isoformat(), odds=10.0),
    }, now=NOW)
    record, = load_football_compounds(path, NOW, now=NOW).values()
    assert record['probabilities'] == {KEY: .27}
    assert record['quotes'][KEY]['odds'] == 4.50
    assert '27,0 %' in render_football_compound_html(record)
    assert '4,50' in render_football_compound_html(record)
    assert 'Jetzt wetten' not in render_football_compound_html(record)
    assert not load_football_compounds(path, NOW + timedelta(seconds=1), now=NOW)
    assert not load_football_compounds(path, NOW, now=NOW + timedelta(hours=6))


def test_price_targets_never_create_a_new_fixture_or_mix_revision():
    exact = packet()
    rescheduled = packet(scheduled_start=(NOW + timedelta(hours=5, minutes=1)).isoformat())
    foreign = packet(fixture_id=20)
    assert compound_price_targets([exact, foreign], [rescheduled], now=NOW) == []
    result, = compound_price_targets([exact, foreign], [exact], now=NOW)
    assert result['market_key'] == KEY and result['fixture_id'] == 10
    assert compound_fixture_identity(exact) != compound_fixture_identity(rescheduled)


def test_no_synthetic_or_below_floor_offer_is_displayed(tmp_path):
    path = tmp_path / 'combos.json'
    forecast = packet()
    write_football_compounds(path, NOW, [forecast], {'cheap': offer(forecast, odds=1.19)}, now=NOW)
    record, = load_football_compounds(path, NOW, now=NOW).values()
    assert '1,19' not in render_football_compound_html(record)
    write_football_compounds(path, NOW, [forecast], {}, now=NOW)
    record, = load_football_compounds(path, NOW, now=NOW).values()
    html = render_football_compound_html(record)
    assert '27,0 %' in html and 'Quote' not in html


def test_regular_price_refresh_publishes_compound_offer_without_recomputing_model(tmp_path):
    from football_compound_publication import FILENAME
    from wettfinder_automation import _compound_quote_options, _publish_football_compounds

    ordinary = tmp_path / 'wettfinder_latest.json'
    ordinary.write_text('original publication', encoding='utf-8')
    forecast = packet()
    options = _compound_quote_options([forecast], [packet(fixture_id=20)], {}, now=NOW)
    assert options == {}
    _publish_football_compounds(ordinary, NOW, [forecast], {}, now=NOW)
    sidecar = tmp_path / FILENAME
    frozen = load_football_compounds(sidecar, NOW, now=NOW)
    money = {}
    options = _compound_quote_options(list(frozen.values()), [forecast], money, now=NOW)
    target, = options['compound_targets']
    assert target['fixture_id'] == 10 and target['market_key'] == KEY
    assert options['compound_quotes'] is money
    money['matched'] = offer(forecast)
    _publish_football_compounds(ordinary, NOW, list(frozen.values()), money, now=NOW)
    fresh, = load_football_compounds(sidecar, NOW, now=NOW).values()
    assert fresh['probabilities'] == {KEY: .27}
    assert fresh['quotes'][KEY]['odds'] == 4.50
    assert ordinary.read_text(encoding='utf-8') == 'original publication'


def test_carry_keeps_exact_prices_but_new_model_supersedes_old_projection(tmp_path):
    path = tmp_path / 'combos.json'
    original = packet()
    write_football_compounds(path, NOW, [original], {'valid': offer(original)}, now=NOW)
    carried, = load_football_compounds(path, NOW, now=NOW).values()
    later = NOW + timedelta(minutes=20)
    revised = packet(modeled_at=later.isoformat(), probabilities={KEY: .31})
    write_football_compounds(path, later, [revised, carried], {}, now=later)
    fresh, = load_football_compounds(path, later, now=later).values()
    assert fresh['probabilities'] == {KEY: .31} and fresh['quotes'][KEY]['odds'] == 4.50


def test_busy_day_retains_earliest_games_instead_of_dropping_entire_catalogue(tmp_path, monkeypatch):
    import football_compound_publication as compound

    monkeypatch.setattr(compound, 'MAX_GAMES', 2)
    path = tmp_path / 'combos.json'
    horizon = [packet(fixture_id=i, scheduled_start=(NOW + timedelta(hours=i)).isoformat()) for i in (3, 1, 2)]
    assert write_football_compounds(path, NOW, horizon, {}, now=NOW) == 2
    assert [record['fixture_id'] for record in load_football_compounds(path, NOW, now=NOW).values()] == [1, 2]


def test_wettfinder_card_uses_only_matching_model_revision(tmp_path, monkeypatch):
    from dataclasses import replace

    import app
    from test_wettfinder_game_groups import card
    from test_workflow_integrity import _RecordingStreamlit
    from wettfinder_surface import WettfinderCatalog

    path = tmp_path / 'combos.json'
    forecast = packet()
    write_football_compounds(path, NOW, [forecast], {}, now=NOW)
    records = load_football_compounds(path, NOW, now=NOW)
    lead = replace(card(), fixture_id=10, home_team_id=11, away_team_id=12,
                   scheduled_start=datetime.fromisoformat(forecast['scheduled_start']),
                   model_version='verified-law')
    for revision, shows_compound in [(lead, True), (replace(lead, model_version='another-law'), False),
                                     (replace(lead, away_team_id=13), False)]:
        recording = _RecordingStreamlit()
        monkeypatch.setattr(app, 'st', recording)
        app._render_wettfinder_games(WettfinderCatalog((revision,), (), ()), {revision.key: (None, revision)},
                                     sport_filter='Alle', compound_records=records)
        compound_rows = [(html, ctx) for html, _, ctx in recording.markdown_calls
                         if 'Kombimärkte – Modellübersicht' in html]
        assert len(compound_rows) == int(shows_compound)
        if shows_compound:
            html, ctx = compound_rows[0]
            assert ('expander', 'Analyse anzeigen') in ctx
            assert '<h5>Kombimärkte – Modellübersicht</h5>' in html
            assert '<summary>Kombimärkte – Modellübersicht</summary>' not in html


def test_completed_day_bootstraps_once_for_missing_compound_catalogue(tmp_path):
    from challenge_engine import CHALLENGE_MARKET_CATALOG_SIGNATURE, CHALLENGE_PREDICTION_VERSION
    from football_compound_publication import FILENAME
    from wettfinder_automation import ALTERNATIVE_MARKET_LEAGUES, _publish_football_compounds, football_due

    state = tmp_path / 'wettfinder_latest.json'
    sidecar = state.with_name(FILENAME)
    previous = dict(
        search_date=NOW.date().isoformat(), status='completed',
        last_attempt_at=(NOW - timedelta(hours=4)).isoformat(),
        discovery_league_ids=sorted(ALTERNATIVE_MARKET_LEAGUES),
        discovery_model_version=CHALLENGE_PREDICTION_VERSION,
        discovery_market_catalog_signature=CHALLENGE_MARKET_CATALOG_SIGNATURE,
    )
    assert not football_due(previous, now=NOW).due
    first = football_due(previous, now=NOW, initial_compound_publication=not sidecar.is_file())
    assert first.due and first.reason == 'initial_compound_publication'
    _publish_football_compounds(state, NOW, [], {}, now=NOW, allow_empty=True)
    assert sidecar.is_file()  # Even zero modelled matches is a completed first publication.
    assert not football_due(previous, now=NOW, initial_compound_publication=not sidecar.is_file()).due


def test_compound_bootstrap_does_not_bypass_existing_retry_backoff():
    from wettfinder_automation import football_due

    previous = dict(search_date=NOW.date().isoformat(), status='degraded', last_attempt_at=NOW.isoformat())
    due = football_due(previous, now=NOW, initial_compound_publication=True)
    assert not due.due and due.reason == 'degraded_backoff'


def test_scheduled_riskobet_only_request_reuses_frozen_model_identity(monkeypatch, tmp_path):
    from config_loader import AppConfig
    from football_compound_publication import FILENAME
    from riskobet_domain import stable_event_key
    from tests.test_football_quote_pagination import NOW as FETCH_AT, START, entry, page, serve
    from wettfinder_automation import _publish_football_compounds, _refresh_price_document

    forecast = packet(fixture_id=42, home_id=421, away_id=422, scheduled_start=START,
                      modeled_at=(FETCH_AT - timedelta(minutes=20)).isoformat())
    model = {k: forecast[k] for k in ('fixture_id', 'home_id', 'away_id', 'scheduled_start', 'model_version')}
    model.update(key='42:RESULT_HOME', candidate_id='42:RESULT_HOME', source='football_challenge',
                 home_team='Test Heim', away_team='Test Gast', sport='Fussball', market_key='RESULT_HOME',
                 status='MODEL_SELECTION', probability=0.52)
    extra = {k: model[k] for k in ('source', 'fixture_id', 'scheduled_start', 'sport', 'home_team', 'away_team')}
    extra.update(key='price:candidate_' + '1'*64, candidate_id='price:candidate_' + '1'*64,
                 status='PRICE_REQUIRED', market_key='RESULT_AWAY',
                 event_identity=stable_event_key('football', 'api-football', '42'))
    no_extra_game = model | {'key': '43:RESULT_HOME', 'candidate_id': '43:RESULT_HOME', 'fixture_id': 43}
    just_checked = (FETCH_AT - timedelta(minutes=30)).isoformat()
    document = {'model_candidates': [model, no_extra_game], 'generated_at': forecast['modeled_at'],
                'price_check_attempts': {r['key']: just_checked for r in (model, no_extra_game)}}
    payload = entry(market='btts')
    payload['bookmakers'][0]['bets'] = [
        dict(id=1, name='Match Winner', values=[dict(value='Away', odd='2.50')]),
        dict(id=24, name='Results/Both Teams Score', values=[dict(value='Home/Yes', odd='4.50')]),
    ]
    calls = serve(monkeypatch, {1: page(1, 1, payload)})
    observed = {}
    summary = _refresh_price_document(document, quote_sport='football', scheduled=True, now=FETCH_AT,
        config=AppConfig(api_football_key='offline'), extra_rows=[extra],
        compound_packets=[forecast], compound_quotes=observed)
    assert calls == [{'fixture': 42}]
    assert summary['checked'] == 1
    assert document['price_check_attempts'][model['key']] == just_checked
    assert document['price_check_attempts'][no_extra_game['key']] == just_checked
    assert document['price_check_attempts'][extra['key']] == FETCH_AT.isoformat()
    assert model['probability'] == 0.52
    assert {q['market_key']: q['odds'] for q in observed.values()} == {KEY: 4.50}
    _publish_football_compounds(tmp_path / 'wettfinder_latest.json', document['generated_at'],
                                [forecast], observed, now=FETCH_AT)
    record, = load_football_compounds(tmp_path / FILENAME, document['generated_at'], now=FETCH_AT).values()
    assert record['probabilities'] == {KEY: .27}
    assert '4,50' in render_football_compound_html(record)


DC = {'RESULT_BTTS_12_YES': .39, 'RESULT_BTTS_1X_YES': .38, 'RESULT_BTTS_X2_YES': .31}


def prepare_corner_view(folder, **changes):
    match = packet(probabilities=DC | {KEY: .23})
    path = folder / FILENAME
    write_football_compounds(path, NOW, [match], {}, now=NOW)
    ps = {key: .15 for key in corners.KEYS}
    ps.update(GOALS_HOME_UNDER_9_5=.172, GOALS_HOME_OVER_9_5=.128,
              GOALS_HOME_UNDER_10_5=.192, GOALS_HOME_OVER_10_5=.108,
              CORNERS_AWAY_OVER_10_5=.113, CORNERS_AWAY_UNDER_10_5=.187)
    frozen = dict(fixture=10, home=11, away=12, league=7, kickoff=match['scheduled_start'],
                  version=corner_joint_model.VERSION, probabilities=ps, modeled=NOW.isoformat())
    corners.save(folder, [frozen | changes], [], now=NOW)
    return path


def render_view(path):
    record, = load_compound_view(path, NOW, now=NOW).values()
    return render_football_compound_html(record)


def test_all_five_in_analysis_without_prices_no_duplicates_and_no_extra_targets(tmp_path):
    path = prepare_corner_view(tmp_path)
    before = path.read_bytes()
    html = render_view(path)
    assert 'Quote' not in html and 'keine Tippempfehlung' in html
    assert 'Doppelte Chance + beide treffen: Ja' in html
    assert 'Heimsieg oder Remis (1X)' in html and 'Auswärtssieg oder Remis (X2)' in html
    assert 'Kein Remis (12)' in html
    assert 'Spielausgang + Gesamtecken' in html and 'Eckballmehrheit + Gesamtecken' in html
    assert 'Heimsieg · unter 9,5 Ecken</th><td>17,2 %' in html
    assert 'Gastteam mehr Ecken · über 10,5 Ecken</th><td>11,3 %' in html
    assert html.count(' %') == 20 and html.count('39,0 %') == 1
    assert path.read_bytes() == before
    raw, = load_football_compounds(path, NOW, now=NOW).values()
    assert 'corner_probabilities' not in raw
    targets = compound_price_targets([raw], [packet()], now=NOW)
    assert {r['market_key'] for r in targets} == set(DC) | {KEY}
    match = packet(probabilities=DC | {KEY: .23})
    prices = {k: offer(match, market_key=k, odds=odds) for k, odds in zip(DC, [1.1, 3.1, 2.0])}
    write_football_compounds(path, NOW, [match], prices, now=NOW)
    assert render_view(path) == html


@pytest.mark.parametrize('clause', [
    'home=12, away=11', 'league=99', "kickoff='2026-12-01T13:05:00+00:00'",
    "version='other'", 'conflict=1', "final='[]'", "settled='2026-12-01T06:00:00+00:00'",
    "recorded='2026-12-01T08:05:00+00:00'", "modeled='2026-12-01T08:05:00+00:00'",
    "ps='{}'", "ps='['", "ps='null'", "ps=replace(ps, '0.172', '1.72')",
    "ps=replace(ps, '0.172', '0.272')",
])
def test_bad_corners_do_not_hide_goal_analysis(tmp_path, clause):
    path = prepare_corner_view(tmp_path)
    with sqlite3.connect(tmp_path / corners.DB) as db:
        db.execute('UPDATE models SET ' + clause)
    html = render_view(path)
    assert 'Gesamtecken' not in html
    assert '39,0 %' in html


def test_optional_database_never_created_or_repaired_by_view(tmp_path):
    path = tmp_path / FILENAME
    write_football_compounds(path, NOW, [packet(probabilities=DC)], {}, now=NOW)
    db = tmp_path / corners.DB
    assert '39,0 %' in render_view(path) and not db.exists()
    db.write_bytes(b'broken')
    assert '39,0 %' in render_view(path) and db.read_bytes() == b'broken'


def test_independent_corner_model_on_matching_card_even_without_goals(tmp_path, monkeypatch):
    from dataclasses import replace
    from test_daily3_selection import football

    import app
    from test_wettfinder_game_groups import card
    from test_workflow_integrity import _RecordingStreamlit
    from wettfinder_surface import WettfinderCatalog
    from ev_signal_sources import row_competition

    prepare_corner_view(tmp_path, league=39)
    path = tmp_path / 'not-published.json'
    lead = replace(card(), fixture_id=10, home_team_id=11, away_team_id=12,
                   scheduled_start=datetime.fromisoformat(packet()['scheduled_start']),
                   model_version='verified-law', model_scope='same_competition')
    signal = replace(football(10, 'DC_X2', now=NOW, start_hours=5), home_team_id=11, away_team_id=12,
                     model_version='verified-law', competition=row_competition({'league_id': 39}))
    records = load_compound_view(path, NOW, now=NOW, forecasts=(signal,))
    for revision, shows in [(lead, True), (replace(lead, model_scope='other'), False),
                            (replace(lead, model_version='other'), False)]:
        recording = _RecordingStreamlit()
        monkeypatch.setattr(app, 'st', recording)
        app._render_wettfinder_games(WettfinderCatalog((revision,), (), ()), {revision.key: (signal, revision)},
                                     sport_filter='Alle', compound_records=records)
        output = [(html, ctx) for html, _, ctx in recording.markdown_calls if 'Gesamtecken' in html]
        assert len(output) == int(shows)
        if shows:
            html, ctx = output[0]
            assert ('expander', 'Analyse anzeigen') in ctx
            assert html.count(' %') == 16 and 'Doppelte Chance' not in html
    signal = replace(signal, competition=row_competition({'league_id': 78}))
    assert not load_compound_view(path, NOW, now=NOW, forecasts=(signal,))


def test_bad_quote_key_cannot_suppress_the_five_models(tmp_path):
    path = prepare_corner_view(tmp_path)
    match = packet(probabilities=DC)
    write_football_compounds(path, NOW, [match], {'bad': offer(match, market_key=[])}, now=NOW)
    assert render_view(path).count(' %') == 19
