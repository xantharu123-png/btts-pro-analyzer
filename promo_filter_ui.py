"""Read-only rendering of existing, exact individual offers."""

from zoneinfo import ZoneInfo

from editorial_rail_labels import rail_selection_label


_LOCAL = ZoneInfo("Europe/Zurich")


def _selection(signal):
    return rail_selection_label(
        sport=signal.sport, market_key=signal.market_key, market=signal.market, selection=signal.selection,
        home=signal.home_team or signal.competitor_a, away=signal.away_team or signal.competitor_b,
        selected_competitor=signal.selected_competitor,
    )


def _odds(value):
    return f"{value:.2f}".replace(".", ",")


def _time(value):
    return value.astimezone(_LOCAL).strftime("%d.%m. %H:%M")


def _book_filter(st, names):
    books = {name.casefold(): name for name in names}
    return st.selectbox("Buchmacher", (None, *sorted(books)), key="wettfinder_promo_bookmaker",
                        format_func=lambda value: "Alle Anbieter" if value is None else books[value])


def _render_combinations(st, combinations, size):
    if not combinations:
        st.info(f"Keine {size} verschiedenen Spiele mit frischen passenden Quoten beim selben Buchmacher.")
        st.button("Gespeicherte Quoten neu laden", key="wettfinder_promo_reload")
        return None
    book = _book_filter(st, (combo.bookmaker for combo in combinations))
    st.caption("Rechenquote aus den Einzelquoten. Ob die Kombi angeboten wird und zur Aktion zählt, zeigt dein Buchmacher.")
    rows = []
    for combo in combinations:
        if book is not None and combo.bookmaker.casefold() != book:
            continue
        row = {"Buchmacher": combo.bookmaker, "Kombiquote (rechnerisch)": _odds(combo.combined_odds)}
        for index, leg in enumerate(combo.legs, 1):
            row[f"Tipp {index}"] = (f"{_time(leg.starts_at)} · {leg.signal.event_label} · "
                                   f"{_selection(leg.signal)} · {_odds(leg.offer.odds)}")
        rows.append(row)
    st.dataframe(rows, hide_index=True, width="stretch")
    return min(combo.expires_at for combo in combinations)


def render_promo_filter(st, signals, *, now):
    from promo_filter import PROMO_COLLECT, PROMO_FREEBET, PROMO_MIN_STAKE_CHF, promo_choices, promo_combinations

    labels = {PROMO_COLLECT: "Prämie sammeln", PROMO_FREEBET: "Freiwette einsetzen"}
    mode = st.radio("Promo-Modus", tuple(labels), format_func=labels.__getitem__,
                    horizontal=True, key="wettfinder_promo_mode")
    size = 1
    if mode == PROMO_COLLECT:
        st.caption(f"Fussball · je Tipp ab 1,50 · Mindesteinsatz CHF {PROMO_MIN_STAKE_CHF} Echtgeld pro Schein")
        sizes = {1: "Einzelwetten", 2: "2er-Kombi", 3: "3er-Kombi"}
        size = st.radio("Wettschein", tuple(sizes), format_func=sizes.__getitem__, horizontal=True,
                        key="wettfinder_promo_ticket_size")
    else:
        st.caption("Einzelwetten · Quote 1,80–3,00")

    choices = promo_choices(signals, mode=mode, now=now)
    if size > 1:
        return _render_combinations(st, promo_combinations(choices, size=size, now=now), size)
    offers = [(choice, offer) for choice in choices for offer in choice.offers]
    if not offers:
        st.info("Keine passenden belegten Quoten gespeichert.")
        st.button("Gespeicherte Quoten neu laden", key="wettfinder_promo_reload")
        return None
    book = _book_filter(st, (offer.bookmaker for _, offer in offers))
    st.caption("Nur gespeicherte Angebote. Quote und Aktionsbedingungen bei deinem Buchmacher prüfen.")
    rows = []
    for choice, offer in offers:
        if book is not None and offer.bookmaker.casefold() != book:
            continue
        signal = choice.signal
        rows.append({
            "Anstoss": _time(choice.starts_at),
            "Spiel": signal.event_label,
            "Sport": signal.sport,
            "Auswahl": _selection(signal),
            "Modell": f"{signal.probability:.1%}".replace(".", ","),
            "Buchmacher": offer.bookmaker,
            "Quote": _odds(offer.odds),
            "Quotenstand": _time(offer.observed_at),
        })
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.info("Keine passenden Angebote bei diesem Buchmacher.")
    return min(offer.expires_at for _, offer in offers)
