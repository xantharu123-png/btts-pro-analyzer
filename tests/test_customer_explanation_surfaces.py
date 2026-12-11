from types import SimpleNamespace

from forecast_analysis import build_forecast_analysis
from forecast_compact import build_compact_analysis


def test_euroleague_card_spells_names_in_title_pick_basis_and_counter_without_rekeying():
    from dataclasses import replace
    import re

    from ev_signal_sources import ModelSignal
    from riskobet_candidates import adapt_research_matchwinner
    from team_sport_forecasts import research_signal_row, team_sport_forecast_rows, valid_research_row
    from test_sports_prematch import NOW, event, history
    from wettfinder_surface import (
        _group_additional, build_wettfinder_card, render_compact_row_html, render_match_header_html,
        render_wettfinder_row_html, wettfinder_game_label,
    )

    identities = dict(zip(map(str, range(1, 9)), ('PAR', 'DUB', 'PAN', 'OLY', 'VIR', 'TEL', 'BES', 'BAR')))
    games = history()
    for game in games:
        game.update(provider='EuroLeague', competition='Euroleague')
        for side in ('home', 'away'):
            code = identities[game[f'{side}_team_id']]
            game.update({f'{side}_team_id': code, f'{side}_team': code})
    match = event(provider='EuroLeague', competition='Euroleague', home_team='PAR', away_team='BAR',
                  home_team_id='PAR', away_team_id='BAR', source_observed_at=NOW.isoformat())
    snapshot = adapt_research_matchwinner('basketball', match, games, modeled_at=NOW).snapshot
    forecast = replace(snapshot.team_sport_forecast, p_home=.5602004432036177, p_away=.4397995567963823,
        factors=('Gegnerbereinigte erwartete Punktedifferenz Heim–Gast: 1.67; einschließlich Overtime.',
                 'Aus den Punktedifferenzen geschätzte Streuung: 11.00 Punkte.',
                 'Gemeinsamer Stärkenvergleich Heim–Gast (Punktedifferenz): Spielstärke -1.006316; Spielort 2.671935.'))
    snapshot = replace(snapshot, team_sport_forecast=forecast, customer_recent_results=None)
    row = team_sport_forecast_rows(SimpleNamespace(snapshots=(snapshot,)), now=NOW, target_date=NOW.date())[0]
    signal = ModelSignal(**{k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__},
                         event_label=row['event'])
    before = research_signal_row(signal)
    card = build_wettfinder_card(signal, now=NOW)
    html = render_wettfinder_row_html(card)
    assert '<strong>Partizan Mozzart Bet Belgrade vs FC Barcelona</strong>' in html
    assert '<strong>Partizan Mozzart Bet Belgrade</strong>' in html
    assert 'Bewertung für Partizan Mozzart Bet Belgrade' in html
    assert 'Spielstärke spricht für FC Barcelona; Heimvorteil für Partizan Mozzart Bet Belgrade' in html
    assert 'FC Barcelona: 44,0 % modellierte Gegenchance' in html
    assert not re.search(r'\b(?:PAR|BAR)\b', html)
    assert 'Partizan Mozzart Bet Belgrade' in render_match_header_html(card)
    assert 'Partizan Mozzart Bet Belgrade vs FC Barcelona' in render_compact_row_html(card)
    group, = _group_additional((card,))
    assert 'Partizan Mozzart Bet Belgrade vs FC Barcelona' in wettfinder_game_label(group)
    assert card.event_label == 'PAR vs BAR' and card.selection == 'PAR'
    assert card.model_probability == .5602004432036177 and research_signal_row(signal) == before
    assert valid_research_row(before, now=NOW)


def test_team_adapter_freezes_recent_results_in_existing_display_factors():
    from test_team_sport_forecasts import _snapshot, _signal_and_input, NOW
    from team_sport_forecasts import team_sport_forecast_rows
    from ev_signal_sources import ModelSignal
    snapshot = _snapshot()
    factors = [factor for factor in snapshot.factors if factor.factor_key.startswith('customer_recent_')]
    assert len(factors) == 2
    assert any('/5' in factor.summary and '/10' in factor.summary for factor in factors)
    row = team_sport_forecast_rows(SimpleNamespace(snapshots=(snapshot,)), now=NOW, target_date=NOW.date())[0]
    signal = ModelSignal(**{key: value for key, value in row.items() if key in ModelSignal.__dataclass_fields__}, event_label=row['event'])
    card = build_compact_analysis(signal, build_forecast_analysis(signal, now=NOW), now=NOW)
    assert any(fact.label == 'Letzte Spiele' for fact in card.facts)


def test_football_counterargument_is_reachable_from_the_compact_card():
    from test_football_customer_facts import signal, NOW
    s = signal('DC_X2')
    card = build_compact_analysis(s, build_forecast_analysis(s, now=NOW), now=NOW)
    detail = next(fact for fact in card.facts if fact.label == 'Gegenargument')
    assert 'Alpha' in detail.details[0] and 'höhere Torprognose' in detail.details[0]


def test_esport_customer_reason_does_not_expose_internal_rating_points():
    from test_team_customer_facts import TeamCustomerFactsTests
    from team_customer_facts import team_customer_explanation
    signal = TeamCustomerFactsTests().esports_signal()
    reason = ' '.join(team_customer_explanation(signal)['reasons'])
    assert signal.selected_competitor in reason
    assert 'Elo' not in reason and '100' not in reason


def test_old_riskobet_esport_details_hide_internal_rating_numbers():
    from riskobet_surface import format_riskobet_public_detail
    for text in ('Subgraph-Elo 1600/1500, Best-of-3.',
                 'Spielstärke-Abstand: 100 Elo-Punkte; Best-of-3.'):
        public = format_riskobet_public_detail(text)
        assert 'Best-of-3' in public
        assert 'Elo' not in public and '1600' not in public and '100' not in public


def test_hockey_shortcheck_labels_the_advantage_before_details_truncation():
    from dataclasses import replace
    from ev_signal_sources import ModelSignal
    from test_team_sport_forecasts import _snapshot, NOW
    from team_sport_forecasts import team_sport_forecast_rows
    from wettfinder_surface import build_wettfinder_card, render_editorial_card_html
    from wettfinder_identity import with_identity_images
    snapshot = _snapshot('ice_hockey')
    forecast = replace(snapshot.team_sport_forecast, home='BOS', away='PHI', home_id='6', away_id='4',
        p_home=.577, p_away=.423, p_home_regulation=.50, p_draw_regulation=.20,
        factors=('Erwartete Tore in regulärer Spielzeit: 3.09/2.60.',
            'Verlängerung/Shootout separat aus 298 passenden Spielen berücksichtigt.'))
    # This synthetic rationale fixture is not the real captured Team 1/8 history.
    snapshot = replace(snapshot, event_label='BOS vs PHI', team_sport_forecast=forecast,
        customer_recent_results=None)
    row = team_sport_forecast_rows(SimpleNamespace(snapshots=(snapshot,)), now=NOW, target_date=NOW.date())[0]
    signal = ModelSignal(**{key: value for key, value in row.items() if key in ModelSignal.__dataclass_fields__}, event_label=row['event'])
    card = build_wettfinder_card(signal, now=NOW)
    summary = card.compact_analysis.summary
    assert all(part in summary for part in ('Boston Bruins', 'Philadelphia Flyers', '3,09', '2,60', '0,49'))
    assert 'vor Philadelphia' in summary and 'regulärer Spielzeit' in summary
    html = render_editorial_card_html(with_identity_images(card, signal, enabled=True))
    assert '<strong>Boston Bruins</strong>' in html
    assert '57.7 %' in html and '42,3 %' in html
    assert signal.competitor_a == 'BOS' and signal.probability == .577


def test_hockey_shortcheck_keeps_abbreviated_full_names_on_both_sides():
    from dataclasses import replace
    from ev_signal_sources import ModelSignal
    from test_team_sport_forecasts import _snapshot, NOW
    from team_sport_forecasts import team_sport_forecast_rows
    from wettfinder_surface import build_wettfinder_card
    snapshot = _snapshot('ice_hockey')
    forecast = replace(snapshot.team_sport_forecast, home='STL', away='BOS', home_id='19', away_id='6',
        p_home=.577, p_away=.423, p_home_regulation=.50, p_draw_regulation=.20,
        factors=('Erwartete Tore in regulärer Spielzeit: 3.09/2.60.',))
    snapshot = replace(snapshot, event_label='STL vs BOS', team_sport_forecast=forecast,
        customer_recent_results=None)
    rows = team_sport_forecast_rows(SimpleNamespace(snapshots=(snapshot,)), now=NOW, target_date=NOW.date())
    for row in rows:
        signal = ModelSignal(**{key: value for key, value in row.items() if key in ModelSignal.__dataclass_fields__}, event_label=row['event'])
        summary = build_wettfinder_card(signal, now=NOW).compact_analysis.summary
        assert all(part in summary for part in ('St. Louis Blues', 'Boston Bruins', '3,09', '2,60', '0,49'))
        assert summary.startswith('St. Louis Blues' if signal.selected_competitor == 'STL' else 'Boston Bruins')
        assert ('vor Boston' if signal.selected_competitor == 'STL' else 'hinter St. Louis') in summary
