from copy import deepcopy
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest
from streamlit.testing.v1 import AppTest

import chain_trial
from chain_surface import _label, render_chain_groups


NOW = datetime(2030, 1, 7, 12, tzinfo=timezone.utc)


def _leg(sport, pair, key, pick, rank, hours):
    return dict(sport=sport, event_label=pair, market_key=key, selection=pick,
                event_key=str(rank), probability=.86 - rank / 100,
                starts_at=(NOW + timedelta(hours=hours)).isoformat(),
                offers={"book:1xbet": dict(bookmaker="1xBet", odds=1.234)},
                participant_names=[f"{sport}:name:{name.casefold()}"
                                   for name in pair.replace(" – ", " vs ").split(" vs ")])


def _receipt():
    return dict(day="2030-01-07", price_status="historical", bookmaker_id="book:1xbet", legs=[
        _leg("volleyball", "Alpen – Rapperswil", "VOLLEYBALL_FIRST_SET", "Alpen", 4, 1),
        _leg("football", "Basel vs Zürich", "AWAY_UNDER_2_5", "Unter 2.5", 1, 4),
        _leg("handball", "Lemgo – Kiel", "HANDBALL_1X2", "away", 2, 2),
        dict(_leg("ice_hockey", "BOS vs PHI", "H2H", "BOS", 3, 12),
             participants=["ice_hockey:id:NHL:6", "ice_hockey:id:NHL:4"]),
    ])


def _render(monkeypatch, groups):
    monkeypatch.setattr(chain_trial, "groups_for_day", lambda *a, **kw: groups, raising=False)
    app = AppTest.from_string("""
import streamlit as st
from chain_surface import render_chain_groups
st.session_state.deadline = render_chain_groups(st, as_of="2030-01-07T12:00:00+00:00")
""").run(timeout=12)
    assert not app.exception
    return app


def test_paper_orders_clocks_names_and_no_live_price_claim(monkeypatch):
    group = _receipt()
    original = deepcopy(group)
    app = _render(monkeypatch, [(2, group)])
    assert app.session_state.deadline == NOW + timedelta(hours=1)
    drawer, = app.expander
    assert drawer.label == "Kettenvergleich" and not drawer.proto.expanded
    text = "\n".join(row.value for items in (app.text, app.caption, app.markdown) for row in items)
    assert "Simulation" in text and "Gruppe 2" in text and "1xBet" in text
    assert "keine aktuellen" in text and "1.234" not in text and "1,234" not in text
    assert "2 → 1 → 3" in text and "1 → 2 → 3 → 4" in text
    assert "4er: Die Startzeiten folgen nicht der Modellreihenfolge." in text
    assert "08.01. 01:00" in text and "Zürich: Unter 2,5 Tore" in text
    assert "Sieg Kiel" in text and "1. Satz" in text and "Alpen" in text
    assert "Sieg Boston Bruins" in text and "Philadelphia Flyers" in text and "BOS" not in text
    assert text.index("Basel") < text.index("Lemgo") < text.index("Boston") < text.index("Alpen")
    assert group == original


def test_simultaneous_starts_are_explicit(monkeypatch):
    receipt = _receipt()
    receipt["legs"][1]["starts_at"] = receipt["legs"][2]["starts_at"]
    app = _render(monkeypatch, [(1, receipt)])
    notes = "\n".join(c.value for c in app.caption)
    assert "Gleichzeitiger Start" in notes and "3er nach Start: 1 → 2 → 3" in "\n".join(t.value for t in app.text)


def test_archived_euroleague_display_identities():
    leg = _leg("basketball", "BAR vs PAR", "H2H", "BAR", 1, 2)
    leg["participants"] = ["basketball:id:EuroLeague:BAR", "basketball:id:EuroLeague:PAR"]
    assert _label(leg) == ("FC Barcelona – Partizan Mozzart Bet Belgrade", "Sieg FC Barcelona (inkl. Verlängerung)")
    leg["participant_names"].reverse()
    with pytest.raises(ValueError):
        _label(leg)


def test_started_group_is_not_offered(monkeypatch):
    receipt = _receipt()
    receipt["legs"][0]["starts_at"] = NOW.isoformat()
    app = _render(monkeypatch, [(1, receipt)])
    assert "Bereits begonnen" in "\n".join(c.value for c in app.caption)
    assert all("Basel" not in t.value and "→" not in t.value for t in app.text)


def test_untranslatable_selection_does_not_hide_an_unrelated_group(monkeypatch):
    bad = _receipt()
    bad["legs"][3]["selection"] = "not a participant"
    app = _render(monkeypatch, [(1, bad), (2, _receipt())])
    assert [row.value for row in app.markdown] == ["**Gruppe 2**"]
    assert app.session_state.deadline == NOW + timedelta(hours=1)


def test_failed_ledger_is_not_an_invitation_to_place_a_bet(monkeypatch, tmp_path):
    def broken(*args, **kwargs):
        raise sqlite3.DatabaseError("offline")
    monkeypatch.setattr(chain_trial, "groups_for_day", broken, raising=False)
    assert render_chain_groups(None, as_of=NOW, directory=tmp_path) is None
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("group", [[], [(3, {"legs": []})]])
def test_never_displays_empty_or_partial_groups(monkeypatch, group):
    app = _render(monkeypatch, group)
    assert not app.expander and app.session_state.deadline is None
