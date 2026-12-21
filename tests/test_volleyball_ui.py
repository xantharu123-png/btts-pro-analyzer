"""Volleyball is a set of read-only alternatives, not a new tip source."""

from dataclasses import replace
from datetime import timedelta
from math import log

import pytest

import app
import volleyball_daily
from volleyball_model import Forecast, Game, scorelines, set_markets
import wettfinder_surface as surface
from test_daily3_selection import NOW, _admitted, tennis
from test_handball_wettfinder_ui import _render, _selection


def _game(p=.60, *, start=NOW + timedelta(hours=2), event=712):
    game = Game(event, 66, 2029, start, 17, 28, "Berlin Recycling Volleys", "VfB Friedrichshafen", week="12")
    fit = Forecast(p, .55, log(p/.55 * .45/(1-p)), 21, 19, 3, 2,
                   NOW.date() - timedelta(days=3), scorelines(p), set_markets(p))
    return volleyball_daily.VolleyballCard(game, fit, fit.markets, NOW)


def _page(monkeypatch, *games, sport="Volleyball", handball=(), filters=None, **kwargs):
    monkeypatch.setattr(volleyball_daily, "read_volleyball", lambda *, now: games)
    return _render(monkeypatch, handball, filters={
        "wettfinder_automatic_sport_v2": sport, **(filters or {})
    }, **kwargs)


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
    assert "Berlin Recycling Volleys +2,5" in lead and "mindestens ein Satz" in lead
    assert "93.6 %" in lead and "Satzchance" in lead and "60.0 %" in lead and "55.0 %" in lead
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
    assert len(seen) == 1 and "set_handicap:home:2.5" in seen[0].key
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
    page = _page(monkeypatch, _game(.4))
    lead = next(html for html, _, _ in page.ui.markdown_calls if 'class="rb-row wf-rb-row"' in html)
    assert "VfB Friedrichshafen +2,5" in lead
    assert "Satzchance für VfB Friedrichshafen: 60.0 % auswärts" in lead and "45.0 % auf neutralem Feld" in lead
    assert "19 eigenen Ligaspielen" in lead and "21 des Gegners" in lead
    assert "Gegnerstärke" in lead


def test_read_only_identity_no_quote_and_no_side_switch_after_floor():
    selection = _game()
    # Exactly the home win and home +2.5 are below the floor. Their
    # complements still have a price, but neither is the model direction.
    allowed = tuple(m for m in selection.markets if not (
        m.side == "home" and (m.kind == "winner" or m.line == 2.5)))
    cards = surface.build_volleyball_cards(replace(selection, markets=allowed), now=NOW)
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
    assert page.html.count("Satzhandicap") == 1 and "Berlin Recycling Volleys +2,5" in page.html
    assert not page.receipts and not page.bookmarks
    early = _game(.4, event=713, start=NOW + timedelta(hours=1))
    handicap = _page(monkeypatch, _game(), early, sport="Alle",
                     filters={**best, "wettfinder_market_family": "Satzhandicap"})
    assert "Satzhandicap" in handicap.ui.selectboxes[0][1]
    assert handicap.html.count('class="rb-row wf-rb-row"') == 2
    assert handicap.html.index("VfB Friedrichshafen +2,5") < handicap.html.index("Berlin Recycling Volleys +2,5")
    high = _page(monkeypatch, _game(), filters={"wettfinder_market_view": "Ab 70 %"})
    assert high.html.count('class="rb-row wf-rb-row"') == 4
    assert "Spielsieger" not in high.html and "Über 3,5 Sätze" in high.html
    none = _page(monkeypatch, _game(), status=False, filters={"wettfinder_volleyball_min_chance": 95})
    assert "VfB Friedrichshafen" not in none.html
    assert any("95 %" in text for kind, text in none.ui.messages if kind == "info")
