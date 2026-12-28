"""Volleyball is a set of read-only alternatives, not a new tip source."""

from dataclasses import replace
from datetime import timedelta
from math import log

import pytest

import app
import volleyball_daily
from volleyball_model import Forecast, Game, scorelines, set_markets
from tip_display_order import PROBABILITY
import wettfinder_surface as surface
from test_daily3_selection import NOW, _admitted, tennis
from test_handball_wettfinder_ui import _render, _selection


def _game(p=.60, *, start=NOW + timedelta(hours=2), event=712):
    game = Game(event, 66, 2029, start, 17, 28, "Berlin Recycling Volleys", "VfB Friedrichshafen", week="12")
    fit = Forecast(p, .55, log(p/.55 * .45/(1-p)), 21, 19, 3, 2,
                   NOW.date() - timedelta(days=3), scorelines(p), set_markets(p))
    return volleyball_daily.VolleyballCard(game, fit, fit.markets, NOW)


def test_hybrid_names_the_opening_set_and_does_not_assume_uniform_paths():
    from volleyball_quality import rebuild_hybrid
    from special_markets import build_games

    original = _game(.61)
    fit = rebuild_hybrid(original.forecast, .67)
    card = replace(original, forecast=fit, markets=fit.markets)
    records = surface.build_volleyball_cards(card, now=NOW)
    assert "ersten Satz" in records[0].analysis_basis and "61.0 %" in records[0].analysis_basis
    match, = build_games({}, now=NOW, volleyball=(card,))
    assert "gleich gewichtet" not in match.basis


def _page(monkeypatch, *games, sport="Volleyball", handball=(), filters=None, **kwargs):
    monkeypatch.setattr(volleyball_daily, "read_volleyball", lambda *, now: games)
    return _render(monkeypatch, handball, filters={
        "wettfinder_automatic_sport_v2": sport, **(filters or {})
    }, **kwargs)


@pytest.mark.parametrize(("p", "key"), [
    (.5, "total_sets:over:3.5"), (.54, "total_sets:over:3.5"),
    (.40, "winner:away:None"), (.60, "winner:home:None"), (.64, "winner:home:None"),
    (.319, "set_handicap:away:-1.5"), (.86, "set_handicap:home:-2.5"),
])
def test_profile_survives_grouping_and_market_comparison(p, key):
    game = _game(p)
    cards = surface.build_volleyball_cards(replace(game, markets=game.markets[::-1]), now=NOW)
    assert cards[0].key == "volleyball:712:" + key
    full = surface.compose_wettfinder_catalog(cards[::-1])
    for catalog in [full, surface.wettfinder_overview(full), surface.best_wettfinder_by_market(full)]:
        for mode in (surface.START_TIME, PROBABILITY):
            assert surface.ordered_wettfinder_games(catalog, mode)[0].cards[0] == cards[0]


@pytest.mark.parametrize("p", [.5, .54, .4, .36, .6, .64, .681, .81, .86])
def test_calibrated_cards_preserve_lead_but_show_new_set_probabilities(p):
    from volleyball_model import calibrate_sets

    game = _game(p)
    fit = calibrate_sets(game.forecast)
    updated = replace(game, forecast=fit, markets=fit.markets[::-1])
    before = surface.build_volleyball_cards(game, now=NOW)
    after = surface.build_volleyball_cards(updated, now=NOW)
    assert before[0].key == after[0].key
    assert after[0].model_probability > .5
    if before[0].market_key == "VOLLEYBALL_WINNER":
        assert after[0].model_probability == before[0].model_probability
    else:
        assert after[0].model_probability != before[0].model_probability
    for card in after:
        assert card.model_probability == next(m.probability for m in fit.markets
                                              if card.key.endswith(f":{m.kind}:{m.side}:{m.line}"))
    if p == .64:
        assert next(m.probability for m in fit.markets if m.side == "home" and m.line == -1.5) > .60
        assert after[0].key.endswith("winner:home:None")
        excluded = tuple(m for m in fit.markets if m.kind != "winner")
        assert not any(c.key.endswith("set_handicap:home:-1.5") and c.volleyball_priority is not None
                       for c in surface.build_volleyball_cards(replace(updated, markets=excluded), now=NOW))


def test_no_favorite_plus_or_reversed_sides_when_lines_are_missing():
    game = _game(.319)
    without_minus = replace(game, markets=tuple(m for m in game.markets if m.line != -1.5))
    cards = surface.build_volleyball_cards(without_minus, now=NOW)
    assert cards[0].key.endswith("winner:away:None")
    assert not surface.compose_wettfinder_catalog(cards, min_probability=.90).additional
    only_plus = tuple(m for m in game.markets if m.side == "away" and m.line == 2.5)
    assert not surface.build_volleyball_cards(replace(game, markets=only_plus), now=NOW)


def test_no_filter_can_revive_favorite_plus_while_changing_lead_order():
    from volleyball_model import lead_markets
    for i in range(1, 100):
        game = _game(i / 100)
        fit = game.forecast
        favorite = max((m for m in fit.markets if m.kind == "winner"), key=lambda m: m.probability)
        leads = lead_markets(fit, game.markets)
        assert leads and all(m.probability > .5 for m in leads)
        for market in leads:
            if favorite.probability < .60:
                assert market.kind == "total_sets"
            elif market.kind == "winner":
                assert market == favorite
            else:
                assert market.kind == "set_handicap"
                assert (market.line < 0) == (market.side == favorite.side)
                if market.line < 0:
                    assert market.probability >= .60
        for excluded in game.markets:
            available = tuple(m for m in game.markets if m != excluded)
            assert lead_markets(fit, available) == tuple(m for m in leads if m != excluded)


def test_order_uses_leading_probability_not_collapsed_handicap():
    cards = [c for game in (_game(.319), _game(.5, event=713))
             for c in surface.build_volleyball_cards(game, now=NOW)]
    groups = surface.ordered_wettfinder_games(surface.compose_wettfinder_catalog(cards), PROBABILITY)
    assert [g.cards[0].provider_event_id for g in groups] == ["713", "712"]
    assert [g.cards[0].market for g in groups] == ["Sätze Über/Unter", "Satzhandicap"]


def test_capture_uses_profile_not_easiest_market_and_preserves_old_offers(tmp_path):
    from volleyball_history import capture, mark_rendered, performance
    path = tmp_path / "offers.json"
    game = _game(.319)
    cards = surface.build_volleyball_cards(game, now=NOW)
    assert capture(path, [game], [], NOW)["new"] == 1
    assert capture(path, [_game(.45)], [], NOW)["new"] == 0
    mark_rendered([cards[0]], NOW, path)
    row, = performance(path, NOW.date(), NOW.date(), NOW)
    assert row["market"] == ["set_handicap", "away", -1.5] and row["rendered"]
    assert row["probability"] == cards[0].model_probability


def test_group(monkeypatch):
    page = _page(monkeypatch, _game())
    assert "Volleyball" in page.ui.segmented_controls[0][1]
    assert "Volleyball" not in app._finder_sports_for_selection("Alle")
    assert "Volleyball · Deutschland · Bundesliga · 01.01. 10:00" in page.html
    assert "Berlin Recycling Volleys – VfB Friedrichshafen" in page.html
    rows = [(text, [label for kind, label in ctx if kind == "expander"])
            for text, _, ctx in page.ui.markdown_calls if 'class="rb-row wf-rb-row"' in text]
    assert len(rows) == 8
    assert page.ui.expanders == [("Modellalternativen (7)", False)]
    assert [drawers for _, drawers in rows] == [[]] + [["Modellalternativen (7)"]] * 7
    lead = rows[0][0]
    assert "Spielsieger" in lead and "Berlin Recycling Volleys" in lead
    assert "68.3 %" in lead and "Satzchance" in lead and "60.0 %" in lead and "55.0 %" in lead
    dog, = [text for text, _ in rows[1:] if "VfB Friedrichshafen +1,5" in text]
    assert "52.5 %" in dog and "mindestens zwei Sätze" in dog and "40.0 %" in dog and "45.0 %" in dog
    assert "Berlin Recycling Volleys +2,5" not in lead and "93.6 %" in rows[1][0]
    assert "21" in lead and "19" in lead
    captions = " ".join(text for kind, text in page.ui.messages if kind == "caption")
    assert captions.count("Spieltag") == 1 and captions.count("Direkte Duelle") == 1 and "3:2" in captions
    assert "data-event-lead=" not in page.html and "data-featured=" not in page.html
    assert "Quote" not in page.html and not page.receipts and not page.bookmarks and not page.exposure


def test_render_evidence_only_matches_the_actual_leading_model_card(monkeypatch):
    import volleyball_history
    seen = []
    monkeypatch.setattr(volleyball_history, "mark_rendered", lambda cards, now: seen.extend(cards))
    _page(monkeypatch, _game())
    assert len(seen) == 1 and "winner:home:None" in seen[0].key
    _page(monkeypatch, _game(), sport="Tennis")
    _page(monkeypatch, _game(), filters={"wettfinder_volleyball_min_chance": 95})
    assert len(seen) == 1


@pytest.mark.parametrize(("p", "selection", "meaning"), [
    (.60, "VfB Friedrichshafen +1,5", "mindestens zwei Sätze"),
    (.40, "Berlin Recycling Volleys +1,5", "mindestens zwei Sätze"),
    (.85, "Berlin Recycling Volleys -1,5", "3:0 oder 3:1"),
    (.15, "VfB Friedrichshafen -1,5", "3:0 oder 3:1"),
    (.15, "VfB Friedrichshafen -2,5", "Sieg mit 3:0"),
    (.85, "Berlin Recycling Volleys +2,5", "mindestens ein Satz"),
])
def test_handicap_is_relative_to_the_explicit_team(monkeypatch, p, selection, meaning):
    page = _page(monkeypatch, _game(p))
    matches = [html for html, _, _ in page.ui.markdown_calls if selection in html]
    assert len(matches) == 1 and "Satzhandicap" in matches[0] and meaning in matches[0]


def test_away_evidence_follows_the_named_side_and_its_full_league_sample(monkeypatch):
    page = _page(monkeypatch, _game(.36))
    lead = next(html for html, _, _ in page.ui.markdown_calls if 'class="rb-row wf-rb-row"' in html)
    assert "Spielsieger" in lead and "VfB Friedrichshafen" in lead
    assert "Satzchance für VfB Friedrichshafen: 64.0 % auswärts" in lead and "45.0 % auf neutralem Feld" in lead
    assert "19 eigenen Ligaspielen" in lead and "21 des Gegners" in lead
    assert "Gegnerstärke" in lead


def test_read_only_identity_no_quote_and_no_side_switch_after_floor():
    selection = _game()
    # Exactly the home win and home +2.5 are below the floor. Their
    # complements still have a price, but neither is the model direction.
    allowed = tuple(m for m in selection.markets if not (
        m.side == "home" and (m.kind == "winner" or m.line == 2.5)))
    cards = surface.build_volleyball_cards(replace(selection, markets=allowed), now=NOW)
    assert cards[0].key.endswith("set_handicap:away:1.5")
    assert len(cards) == len({c.key for c in cards}) == 6
    assert all(c.provider_event_id == "712" and (c.home_team_id, c.away_team_id) == (17, 28)
               and c.scheduled_start == selection.game.kickoff.isoformat() for c in cards)
    assert all(c.model_probability > .5 and c.market != "Spielsieger" for c in cards)
    assert not any("Berlin Recycling Volleys +2,5" in c.selection for c in cards)
    assert all(c.display_only and not c.can_check_manual_quote and not c.confirmed_tip
               and not c.highlight_eligible and not c.reference_quote and not c.observed_odds for c in cards)
    assert not any(c.market in ("Spielsieger", "Sieger 1. Satz")
                   for c in surface.build_volleyball_cards(_game(.5), now=NOW))


def test_time(monkeypatch):
    game = _game()
    page = _page(monkeypatch, game, status=False)
    assert "VfB Friedrichshafen" in page.html and page.timers == [game.game.kickoff]
    for instant in (game.game.kickoff, game.game.kickoff + timedelta(seconds=1)):
        ended = _page(monkeypatch, game, instant=instant, status=False)
        assert "VfB Friedrichshafen" not in ended.html and not ended.timers
        assert not ended.bookmarks and not ended.receipts
    midnight = NOW.replace(hour=23)  # 00:00 Switzerland, same UTC date
    preview = _page(monkeypatch, _game(start=midnight + timedelta(minutes=15)), status=False)
    assert "Morgen · Vorschau" in preview.html and preview.timers == [midnight]
    assert ("caption", "Heute und morgen") in preview.ui.messages
    assert not preview.receipts and not preview.bookmarks
    assert "VfB Friedrichshafen" not in _page(monkeypatch, _game(start=midnight + timedelta(days=1))).html


def test_alle_keeps_real_receipts_and_rails_separate(monkeypatch):
    player = _admitted(tennis())
    page = _page(monkeypatch, _game(), sport="Alle", handball=(_selection(),), normal=(player,))
    assert page.html.index("Nordstadt") < page.html.index("Berlin Recycling Volleys")
    assert page.receipts == [("wettfinder_automatic", (player.key,), ())]
    assert page.bookmarks == [f"wettfinder_v2_{player.key}"]
    assert page.exposure == [(("DE:39:2030:101",), NOW)]
    assert page.rails == [((player.key,), (player.key,))]
    assert "Berlin Recycling Volleys" not in _page(monkeypatch, _game(), sport="Tennis", normal=(player,)).html


def test_best_per_market_and_minimum_chance_compare_each_game_separately(monkeypatch):
    best = {"wettfinder_market_view": "Bester je Wettart"}
    page = _page(monkeypatch, _game(), filters=best)
    assert page.html.count('class="rb-row wf-rb-row"') == 4
    assert "Spielsieger" in page.html and "Sieger 1. Satz" in page.html
    assert "Über 3,5 Sätze" in page.html and "Unter 4,5 Sätze" not in page.html
    assert page.html.count("Satzhandicap") == 1 and "VfB Friedrichshafen +1,5" in page.html
    assert not page.receipts and not page.bookmarks
    early = _game(.4, event=713, start=NOW + timedelta(hours=1))
    handicap = _page(monkeypatch, _game(), early, sport="Alle",
                     filters={**best, "wettfinder_market_family": "Satzhandicap"})
    assert "Satzhandicap" in handicap.ui.selectboxes[0][1]
    assert handicap.html.count('class="rb-row wf-rb-row"') == 2
    assert handicap.html.index("Berlin Recycling Volleys +1,5") < handicap.html.index("VfB Friedrichshafen +1,5")
    high = _page(monkeypatch, _game(), filters={"wettfinder_market_view": "Ab 70 %"})
    assert high.html.count('class="rb-row wf-rb-row"') == 4
    assert "Spielsieger" not in high.html and "Über 3,5 Sätze" in high.html
    assert "VfB Friedrichshafen +2,5" in next(text for text, _, _ in high.ui.markdown_calls if "wf-rb-row" in text)
    none = _page(monkeypatch, _game(), status=False, filters={"wettfinder_volleyball_min_chance": 95})
    assert "VfB Friedrichshafen" not in none.html
    assert any("95 %" in text for kind, text in none.ui.messages if kind == "info")
