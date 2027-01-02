"""Read-only display of the prospective comparison, never a betting ticket."""
from datetime import datetime, timezone
import logging
import sqlite3

from daily_accumulator_surface import ZURICH, _selection_label, _time


_SPORTS = {"basketball": "Basketball", "ice_hockey": "Eishockey", "football": "Fußball",
           "esports": "E-Sport", "tennis": "Tennis", "handball": "Handball", "volleyball": "Volleyball"}
_VOLLEY = {"WINNER": "Sieg", "FIRST_SET": "Sieg im 1. Satz", "SET_HANDICAP": "Satzhandicap",
           "TOTAL_SETS": "Gesamtzahl Sätze"}


def _label(leg):
    sport, event, pick = leg["sport"], leg["event_label"], leg["selection"]
    if sport == "volleyball":
        return event, f"{_VOLLEY[leg['market_key'].removeprefix('VOLLEYBALL_')]}: {pick}"
    if sport not in ("handball", "basketball", "ice_hockey"):
        return event, _selection_label(leg)

    names = event.split(" – " if sport == "handball" else " vs ")
    if len(names) != 2 or list(leg["participant_names"]) != [
            f"{sport}:name:" + " ".join(n.casefold().split()) for n in names]:
        raise ValueError("unbound participants")
    if sport == "handball":
        result = {"home": f"Sieg {names[0]}", "away": f"Sieg {names[1]}", "draw": "Unentschieden"}
        return event, f"{result[pick]} (reguläre Spielzeit)"

    from sports_identity_media import participant_display_name
    from editorial_rail_labels import rail_selection_label

    display = []
    for name, identity in zip(names, leg["participants"], strict=True):
        source, _, team = identity.removeprefix(f"{sport}:id:").partition(":")
        display.append(participant_display_name(sport, name, team_id=team,
                                                fixture_source=source, competition=source))
    if leg["market_key"] != "H2H" or len(set(display)) != 2:
        raise ValueError("ambiguous selection")
    winner = display[names.index(pick)]
    return " – ".join(display), rail_selection_label(sport=sport, market_key="H2H", selection=winner,
                                                       home=display[0], away=display[1])


def _card(slot, slip):
    from chain_trial import _rank

    if type(slot) is not int or not 1 <= slot <= 4 or len(slip["legs"]) != 4:
        raise ValueError("incomplete group")
    legs = sorted(slip["legs"], key=_rank)
    starts = [_time(leg["starts_at"]) for leg in legs]
    order = " → ".join(str(i + 1) for i in sorted(range(3), key=starts.__getitem__))
    book = legs[0]["offers"][slip["bookmaker_id"]]["bookmaker"]
    rows = []
    for i, (leg, start) in enumerate(zip(legs, starts), 1):
        event, selection = _label(leg)
        percent = f"{100 * leg['probability']:.1f}".replace(".", ",")
        rows.append(f"{i}. {start.astimezone(ZURICH):%d.%m. %H:%M} · {_SPORTS[leg['sport']]}\n"
                    f"{event}\n{selection} · Modell {percent} %")
    return starts, slot, book, order, rows


def render_chain_groups(st, *, as_of, directory=None):
    """Present only verified groups and return the first start for the rail clock."""
    from chain_trial import groups_for_day
    from runtime_paths import RUNTIME_STATE_DIR

    now = _time(as_of or datetime.now(timezone.utc))
    try:
        groups = groups_for_day(RUNTIME_STATE_DIR if directory is None else directory, as_of=now)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        logging.getLogger(__name__).warning("Chain comparison unavailable")
        return None
    cards = []
    for slot, slip in groups:
        try:
            cards.append(_card(slot, slip))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            logging.getLogger(__name__).warning("Chain group cannot be labelled")
    if not cards:
        return None
    with st.expander("Kettenvergleich", expanded=False):
        st.caption("Simulation · Gespeicherte Einzelquoten, keine aktuellen Angebote. "
                   "Spiele können sich zeitlich überschneiden.")
        for starts, slot, book, order, rows in cards:
            if min(starts) <= now:
                st.caption(f"Gruppe {slot} · Bereits begonnen")
                continue
            st.markdown(f"**Gruppe {slot}**")
            st.text(f"{book}\n3er nach Start: {order}\n4er nach Modell: 1 → 2 → 3 → 4")
            if len(set(starts)) < 4:
                st.caption("Gleichzeitiger Start mehrerer Spiele.")
            if starts != sorted(starts):
                st.caption("4er: Die Startzeiten folgen nicht der Modellreihenfolge.")
            for row in rows:
                st.text(row)
    return min((start for start in (min(card[0]) for card in cards) if start > now), default=None)
