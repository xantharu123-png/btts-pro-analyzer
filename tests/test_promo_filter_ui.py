"""The Promo view reads saved offers without touching other tip surfaces."""

from streamlit.testing.v1 import AppTest


def _show_promo_view():
    from datetime import datetime, timedelta, timezone
    import sys
    from types import SimpleNamespace
    from unittest.mock import patch

    import app
    import streamlit as st

    instant = datetime(2030, 1, 2, 9, tzinfo=timezone.utc)
    signal = SimpleNamespace(
        event_label="Heim – Gast", sport="Fußball", market="Endergebnis",
        market_key="RESULT_HOME", selection="Heim", home_team="Heim", away_team="Gast",
        competitor_a=None, competitor_b=None, selected_competitor=None, probability=.71,
    )
    first = SimpleNamespace(bookmaker_id="1", bookmaker="Buch A", odds=1.50, observed_at=instant,
                            expires_at=instant + timedelta(minutes=20))
    second = SimpleNamespace(bookmaker_id="2", bookmaker="Buch B", odds=2.25, observed_at=instant,
                             expires_at=instant + timedelta(minutes=15))

    def offers(signals, *, mode, now):
        assert tuple(signals) == (signal,)
        return (SimpleNamespace(signal=signal, starts_at=instant + timedelta(hours=4),
                                offers=(first, second) if mode == "collect" else (second,)),)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant

    def unrelated(*args, **kwargs):
        raise AssertionError("Promo darf keine andere Auswahllogik oder Publikation starten")

    with (
        patch.object(app, 'automated_wettfinder_snapshot', return_value=SimpleNamespace(
            status=None, forecasts=(signal,), tennis_previews=())),
        patch.object(app, 'datetime', Clock),
        patch.object(app, '_schedule_wettfinder_cutoff') as expiry,
        patch('handball_publication.read_handball_model_selections', unrelated),
        patch('daily3_selection.daily3_choices', unrelated),
        patch('tip_publication.record_signal_catalog', unrelated),
        patch.dict(sys.modules, {"promo_filter": SimpleNamespace(
            promo_choices=offers, PROMO_COLLECT="collect", PROMO_FREEBET="freebet", PROMO_MIN_STAKE_EUR=20,
        )}),
    ):
        app._render_automated_daily_selection()
        expiry.assert_called_once_with(instant + timedelta(minutes=15), None, archive_refresh=False)


def test_promo_view_modes_show_real_bookmaker_offers_and_are_separate():
    page = AppTest.from_function(_show_promo_view, default_timeout=60)
    page.session_state["wettfinder_market_view"] = "Promo-Filter"
    page.run()
    assert not page.exception
    assert "Promo-Filter" in page.radio(key="wettfinder_market_view").options
    assert any("20 €" in row.value and "1,50" in row.value for row in page.caption)
    table = page.dataframe[0].value
    assert list(table["Buchmacher"]) == ["Buch A", "Buch B"]
    assert list(table["Quote"]) == ["1,50", "2,25"]
    page.selectbox(key="wettfinder_promo_bookmaker").set_value("buch b").run()
    assert not page.exception
    assert list(page.dataframe[0].value["Buchmacher"]) == ["Buch B"]

    page.radio(key="wettfinder_promo_mode").set_value("freebet").run()
    assert not page.exception
    assert any("1,80–3,00" in row.value for row in page.caption)
    assert list(page.dataframe[0].value["Buchmacher"]) == ["Buch B"]
