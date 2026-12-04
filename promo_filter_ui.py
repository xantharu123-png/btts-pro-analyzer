"""Read-only rendering of existing, exact individual offers."""

from zoneinfo import ZoneInfo

from editorial_rail_labels import rail_selection_label


def render_promo_filter(st, signals, *, now):
    from promo_filter import PROMO_COLLECT, PROMO_FREEBET, PROMO_MIN_STAKE_EUR, promo_choices

    labels = {PROMO_COLLECT: "Prämie sammeln", PROMO_FREEBET: "Freiwette einsetzen"}
    mode = st.radio("Promo-Modus", tuple(labels), format_func=labels.__getitem__,
                    horizontal=True, key="wettfinder_promo_mode")
    if mode == PROMO_COLLECT:
        st.caption(f"Fussball · Quote ab 1,50 · Mindesteinsatz {PROMO_MIN_STAKE_EUR} € Echtgeld")
    else:
        st.caption("Einzelwetten · Quote 1,80–3,00")

    choices = promo_choices(signals, mode=mode, now=now)
    offers = [(choice, offer) for choice in choices for offer in choice.offers]
    books = {offer.bookmaker.casefold(): offer.bookmaker for _, offer in offers}
    if not books:
        st.info("Keine passenden belegten Quoten gespeichert.")
        st.button("Gespeicherte Quoten neu laden", key="wettfinder_promo_reload")
        return None
    book = st.selectbox("Buchmacher", (None, *sorted(books)), key="wettfinder_promo_bookmaker",
                        format_func=lambda value: "Alle Anbieter" if value is None else books[value])
    st.caption("Nur gespeicherte Angebote. Quote und Aktionsbedingungen bei deinem Buchmacher prüfen.")
    local = ZoneInfo("Europe/Zurich")
    rows = []
    for choice, offer in offers:
        if book is not None and offer.bookmaker.casefold() != book:
            continue
        signal = choice.signal
        rows.append({
            "Anstoss": choice.starts_at.astimezone(local).strftime("%d.%m. %H:%M"),
            "Spiel": signal.event_label,
            "Sport": signal.sport,
            "Auswahl": rail_selection_label(
                sport=signal.sport, market_key=signal.market_key, market=signal.market, selection=signal.selection,
                home=signal.home_team or signal.competitor_a, away=signal.away_team or signal.competitor_b,
                selected_competitor=signal.selected_competitor,
            ),
            "Modell": f"{signal.probability:.1%}".replace(".", ","),
            "Buchmacher": offer.bookmaker,
            "Quote": f"{offer.odds:.2f}".replace(".", ","),
            "Quotenstand": offer.observed_at.astimezone(local).strftime("%d.%m. %H:%M"),
        })
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.info("Keine passenden Angebote bei diesem Buchmacher.")
    return min(offer.expires_at for _, offer in offers)
