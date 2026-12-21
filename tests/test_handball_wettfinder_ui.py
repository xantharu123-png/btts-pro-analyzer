"""Handball projection stays in the display catalog, outside tip machinery."""
from dataclasses import replace
from datetime import datetime, timedelta
import sys
from types import SimpleNamespace

import app
from test_daily3_selection import NOW, _admitted, tennis
from test_workflow_integrity import _RecordingStreamlit, _automatic_status


def _selection(game_id='DE:39:2030:101', *, home='Nordstadt', league='Bundesliga',
               away='Südstadt', side='home', probability=.64, start_minutes=40,
               expires_minutes=20, outcome_probabilities=None):
    return SimpleNamespace(
        event_id=game_id, league=league, home=home, away=away,
        starts_at=NOW + timedelta(minutes=start_minutes), side=side,
        probability=probability, expires_at=NOW + timedelta(minutes=expires_minutes),
        outcome_probabilities=outcome_probabilities,
    )


def _render(monkeypatch, selections, *, filters=None, normal=(), previews=(), instant=NOW, status=True,
            archive_error=None, session_state=None):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant

    class UI(_RecordingStreamlit):
        def slider(self, label, low, high, value, *, key=None, **kwargs):
            sliders[key] = value
            return super().slider(label, low, high, value, key=key, **kwargs)

    def editorial(choices, tennis_cards, **kwargs):
        rails.append((tuple(choice.signal.key for choice in choices), tuple(card.key for card in tennis_cards)))

    def receipt(surface, signals, *, event_lead_keys, **kwargs):
        receipts.append((surface, tuple(signal.key for signal in signals), tuple(event_lead_keys)))

    def read(*, now):
        return selections

    def priced_only(*, now):
        raise AssertionError('The Wettfinder must not load Handball through the price-gated path')

    def record_display(shown, *, as_of):
        if archive_error:
            raise archive_error
        exposure.append((tuple(model.event_id for model in shown), as_of))

    sliders, timers, receipts, bookmarks, rails, exposure = {}, [], [], [], [], []
    ui = UI(widget_values=filters, session_state=session_state)
    monkeypatch.setattr(app, 'st', ui)
    monkeypatch.setattr(app, 'datetime', Clock)
    monkeypatch.setattr(app, 'automated_wettfinder_snapshot',
                        lambda *, now: SimpleNamespace(status=_automatic_status(NOW) if status else None,
                                                       forecasts=normal, tennis_previews=previews))
    monkeypatch.setitem(sys.modules, 'handball_publication', SimpleNamespace(
        read_handball_selections=priced_only, read_handball_model_selections=read))
    monkeypatch.setitem(sys.modules, 'handball_display_history', SimpleNamespace(record_handball_display=record_display))
    monkeypatch.setattr(app, '_render_editorial_rail', editorial)
    monkeypatch.setattr(app, '_daily3_rail_allowed', lambda: True)
    monkeypatch.setattr(app, 'render_tip_bookmark', lambda candidate, **kwargs: bookmarks.append(kwargs['key']))
    monkeypatch.setattr('tip_publication.record_signal_catalog', receipt)
    monkeypatch.setattr(app, '_schedule_wettfinder_cutoff', lambda deadline, source: timers.append(deadline))
    app._render_automated_daily_selection()
    return SimpleNamespace(ui=ui, sliders=sliders, bookmarks=bookmarks, receipts=receipts, rails=rails,
                           timers=timers, exposure=exposure, html='\n'.join(s for s, _, _ in ui.markdown_calls))


def test_dedicated_handball_uses_own_zero_slider_without_touching_tips_or_manual_search(monkeypatch):
    player = _admitted(tennis())
    page = _render(monkeypatch, [_selection()], normal=(player,), filters={
        'wettfinder_automatic_sport_v2': 'Handball', 'wettfinder_min_chance': 95,
    })
    assert 'Handball' in page.ui.segmented_controls[0][1]
    assert 'Handball' not in app._finder_sports_for_selection('Alle')
    assert page.sliders['wettfinder_handball_min_chance'] == 0
    assert 'Handball · Bundesliga' in page.html
    assert 'Nordstadt' in page.html and '64' in page.html and '1X2' in page.html
    assert 'data-featured=' not in page.html
    assert 'Spieler A' not in page.html
    assert not page.bookmarks and not page.receipts
    assert page.exposure == [(('DE:39:2030:101',), NOW)]
    assert page.rails == [((player.key,), (player.key,))]


def test_mixed_default_records_handball_as_model_only_not_a_tip_or_bookmark(monkeypatch):
    player = _admitted(tennis())
    page = _render(monkeypatch, [_selection(),
                               _selection('ES:58:2030:101', home='Barcelona', league='Liga ASOBAL',
                                          probability=.81, start_minutes=30)], normal=(player,))
    assert page.sliders['wettfinder_overview_min_chance'] == 0
    assert page.html.index('Barcelona') < page.html.index('Nordstadt')
    assert page.bookmarks == [f'wettfinder_v2_{player.key}']
    assert page.receipts == [('wettfinder_automatic', (player.key,), ())]
    assert page.exposure == [(('ES:58:2030:101', 'DE:39:2030:101'), NOW)]
    assert page.rails == [((player.key,), (player.key,))]


def test_handball_basis_relates_the_expected_margin_to_the_teams(monkeypatch):
    # Exact (unrounded) 1X2 vector from the saved NB I example. Reconstruct
    # the model's expected margin, not raw historical head-to-head scores.
    game = _selection(home='Ferencvaros', away='Csurgoi', league='NB I', side='away',
                      probability=.5373084971995562,
                      outcome_probabilities=(.397040274, .0656512288004438, .5373084971995562))
    page = _render(monkeypatch, [game], filters={'wettfinder_automatic_sport_v2': 'Handball'})
    assert 'Csurgoi liegt im Modell rund 1,1 Tore vorn' in page.html
    assert 'Gegnerstärke' in page.html and 'Heimvorteil' in page.html
    assert 'Modell-Auswahl für die reguläre Spielzeit.' not in page.html
    assert not page.bookmarks and not page.receipts


def test_handball_basis_shows_the_split_without_claiming_an_unstable_margin(monkeypatch):
    game = _selection(side='away', probability=.75, outcome_probabilities=(.25, 0., .75))
    page = _render(monkeypatch, [game])
    assert 'Nordstadt 25.0 %' in page.html and 'Remis 0.0 %' in page.html and 'Südstadt 75.0 %' in page.html
    assert 'Tore vorn' not in page.html


def test_tennis_tomorrow_is_visible_above_70_but_never_bookmarked_or_archived(monkeypatch):
    normal = _admitted(tennis())
    future = replace(tennis(), key='tennis-next', source='tennis_next_day_preview',
                     provider_event_id='next', event_label='Tennis Morgen A vs Morgen B',
                     probability=.82, scheduled_start=(NOW + timedelta(hours=28)).isoformat(),
                     price_checked_at=None)
    page = _render(monkeypatch, [], normal=(normal,), previews=(future,),
                   filters={'wettfinder_market_view': 'Ab 70 %'})
    assert 'Tennis Morgen A vs Morgen B' in page.html
    assert 'Morgen · Vorschau' in page.html
    assert page.bookmarks == [f'wettfinder_v2_{normal.key}']
    assert page.receipts[0][1] == (normal.key,)
    assert page.rails == [((normal.key,), (normal.key,))]


def test_seventy_percent_view_points_to_handball_when_its_cards_are_below_the_slider(monkeypatch):
    hidden = _render(monkeypatch, [_selection(), _selection('DK:42:2030:99', probability=.46)],
                     filters={'wettfinder_market_view': 'Ab 70 %'})
    assert ('caption', 'Handball: 2 Auswahlen unter 70 %. Im Sportfilter „Handball“ ansehen.') in hidden.ui.messages
    assert not hidden.exposure
    open_filter = _render(monkeypatch, [_selection()])
    assert not any('Im Sportfilter' in message for _, message in open_filter.ui.messages)
    empty = _render(monkeypatch, [])
    assert not any('Im Sportfilter' in message for _, message in empty.ui.messages)


def test_market_view_keeps_1x2_in_results_and_sorts_namespaced_games_by_kickoff(monkeypatch):
    page = _render(monkeypatch, [_selection(),
                               _selection('ES:58:2030:101', home='Barcelona', league='Liga ASOBAL',
                                          side='draw', start_minutes=25)], filters={
        'wettfinder_automatic_sport_v2': 'Handball',
        'wettfinder_market_view': 'Bester je Wettart',
        'wettfinder_market_family': 'Sieger & Ergebnis',
    })
    assert page.html.index('Barcelona') < page.html.index('Nordstadt')
    assert 'Unentschieden' in page.html
    assert not page.bookmarks and not page.receipts
    assert page.exposure == [(('ES:58:2030:101', 'DE:39:2030:101'), NOW)]
    corner_view = _render(monkeypatch, [_selection()], filters={
        'wettfinder_automatic_sport_v2': 'Handball',
        'wettfinder_market_view': 'Bester je Wettart',
        'wettfinder_market_family': 'Ecken',
    })
    assert 'Nordstadt' not in corner_view.html
    assert not corner_view.exposure


def test_model_only_handball_remains_visible_until_kickoff_without_a_quote(monkeypatch):
    filters = {'wettfinder_automatic_sport_v2': 'Handball'}
    game = _selection()
    earlier_kickoff = _selection(start_minutes=10)
    assert _render(monkeypatch, [earlier_kickoff], filters=filters, status=False).timers == [earlier_kickoff.starts_at]
    page = _render(monkeypatch, [game], filters=filters, instant=game.expires_at, status=False)
    assert page.timers == [game.starts_at] and 'Nordstadt' in page.html
    assert page.exposure == [(('DE:39:2030:101',), game.expires_at)]
    expired = _render(monkeypatch, [game], filters=filters, instant=game.starts_at, status=False)
    assert 'Nordstadt' not in expired.html and expired.timers == [] and not expired.exposure


def test_only_the_rendered_handball_page_is_recorded(monkeypatch):
    monkeypatch.setattr(app, 'WETTFINDER_GAMES_PER_PAGE', 1)
    page = _render(monkeypatch, [_selection(), _selection('DK:42:2030:99', home='Weststadt', start_minutes=50)],
                   filters={'wettfinder_automatic_sport_v2': 'Handball'},
                   session_state={'_wettfinder_pages_saved': {'wettfinder_games_page_Handball_2': 2}})
    assert 'Weststadt' in page.html and 'Nordstadt' not in page.html
    assert page.exposure == [(('DK:42:2030:99',), NOW)]


def test_handball_archive_io_failure_does_not_hide_the_model_card(monkeypatch):
    page = _render(monkeypatch, [_selection()], filters={'wettfinder_automatic_sport_v2': 'Handball'},
                   archive_error=OSError('temporary archive error'))
    assert 'Nordstadt' in page.html


def _with_lines():
    from handball_pilot_model import ScoreDistribution

    pick = _selection()
    pick.line_fit = ScoreDistribution(31., 28., 4., 4.5, 6., 1., 70)
    return pick


def test_lines_grouped_and_1x2_history_is_not_a_receipt_for_a_line(monkeypatch):
    pick = _with_lines()
    page = _render(monkeypatch, [pick], filters={'wettfinder_automatic_sport_v2': 'Handball'})
    assert page.ui.expanders == [('Handicaps & Teamtore (10)', False)]
    assert page.html.index('1X2') < page.html.index('Handicap')
    assert page.html.count('>Teamtore<') == 6 and page.html.count('>Handicap<') == 4
    assert 'Nordstadt +5,5' in page.html and 'Südstadt +5,5' in page.html
    assert 'Nordstadt −2,5' in page.html and 'Sieg mit mindestens 3 Toren' in page.html
    assert 'Nordstadt: Über 30,5' in page.html and 'Südstadt: Unter 28,5' in page.html
    assert '31,0' in page.html and '28,0' in page.html
    assert page.exposure == [((pick.event_id,), NOW)]
    assert not page.bookmarks and not page.receipts
    assert 'data-event-lead=' not in page.html and 'Quote' not in page.html


def test_market_view_and_slider_show_lines_without_disguising_them_as_1x2(monkeypatch):
    for label, count in [('Teamtore', 2), ('Handicap', 1)]:
        page = _render(monkeypatch, [_with_lines()], filters={
            'wettfinder_automatic_sport_v2': 'Handball', 'wettfinder_market_view': 'Bester je Wettart',
            'wettfinder_market_family': label,
        })
        assert page.html.count(f'>{label}<') == count and '1X2' not in page.html
        assert not page.exposure and not page.receipts and not page.bookmarks
    page = _render(monkeypatch, [_with_lines()], filters={
        'wettfinder_automatic_sport_v2': 'Handball', 'wettfinder_handball_min_chance': 90,
    })
    assert 'Nordstadt +5,5' in page.html and '1X2' not in page.html
    assert not page.exposure
