"""Read-only promo filters on real pre-match individual offers.

The offer is an existing observation at a named bookmaker, not proof of
participation in any bookmaker promotion. It never enters the forecast or
sort scores. No stake is booked, calculated, or stored.
"""
from dataclasses import dataclass
from datetime import datetime

from daily_accumulator_prices import point_fetch
from ev_signal_sources import ModelSignal
from forecast_selection import select_consumer_forecasts
from market_consensus import (
    ODDS_API_REFERENCE_SOURCE,
    REFERENCE_SOURCE,
    WETTFINDER_FETCH_MAX_AGE,
    WETTFINDER_QUOTE_MAX_AGE,
    MarketConsensus,
    _parse_utc,
)
from quote_publication import _observed_publication_quote


PROMO_COLLECT = "collect"
PROMO_FREEBET = "freebet"
PROMO_MIN_STAKE_EUR = 20
PROMO_COLLECT_MIN_ODDS = 1.50
PROMO_FREEBET_MIN_ODDS = 1.80
PROMO_FREEBET_MAX_ODDS = 3.00
_FOOTBALL = {"football", "fussball", "fußball"}
# Other sources currently publish retrieval-only observations. A recent
# read is not a bookmaker timestamp and cannot stand for a current offer.
_NATIVE_OFFER_SOURCES = {REFERENCE_SOURCE, ODDS_API_REFERENCE_SOURCE}


@dataclass(frozen=True)
class PromoOffer:
    bookmaker_id: str
    bookmaker: str
    odds: float
    observed_at: datetime
    fetched_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class PromoChoice:
    signal: ModelSignal
    starts_at: datetime
    offers: tuple[PromoOffer, ...]


def _name(text):
    return " ".join(str(text or "").casefold().split())


def _matching_offers(signal, start, now, mode, bookmaker_id):
    quote = MarketConsensus.from_dict(signal.reference_quote)
    if (quote is None or quote.source not in _NATIVE_OFFER_SOURCES
            or _parse_utc(quote.scheduled_start) != start):
        return ()
    bundle = _parse_utc(quote.fetched_at)
    if bundle is None or bundle > now:
        return ()
    if quote.source == REFERENCE_SOURCE and (
            (quote.event_home and _name(quote.event_home) != _name(signal.home_team))
            or (quote.event_away and _name(quote.event_away) != _name(signal.away_team))):
        return ()
    # Reuse the exact native proof, but test the Promo limits against the
    # individual offer, not against the ordinary catalog's market median.
    observed_quote = _observed_publication_quote(quote, candidate=signal, now=now)
    if observed_quote is None:
        return ()
    offers = []
    for point in observed_quote.points:
        if bookmaker_id is not None and point.bookmaker_id != bookmaker_id:
            continue
        if mode == PROMO_COLLECT:
            price_fits = point.odds >= PROMO_COLLECT_MIN_ODDS
        else:
            price_fits = PROMO_FREEBET_MIN_ODDS <= point.odds <= PROMO_FREEBET_MAX_ODDS
        if not price_fits:
            continue
        observed = _parse_utc(point.observed_at)
        fetched = _parse_utc(point_fetch(quote, point))
        if observed is None or fetched is None or not observed <= fetched <= bundle:
            continue
        expires = min(start, observed + WETTFINDER_QUOTE_MAX_AGE, fetched + WETTFINDER_FETCH_MAX_AGE)
        if now < expires:
            offers.append(PromoOffer(point.bookmaker_id, point.bookmaker, point.odds,
                                     observed, fetched, expires))
    return tuple(sorted(offers, key=lambda offer: (_name(offer.bookmaker), offer.bookmaker_id)))


def promo_choices(signals, *, mode, now, bookmaker_id=None) -> tuple[PromoChoice, ...]:
    """Filter the regular one-event signal pool after price-blind coherence."""
    if mode not in (PROMO_COLLECT, PROMO_FREEBET):
        raise ValueError("unknown promo mode")
    now = _parse_utc(now)
    if now is None:
        raise ValueError("promo filters require an aware clock")
    inputs = [row for row in signals if isinstance(row, ModelSignal)
              and row.event_label and row.market_key and row.selection
              and (start := _parse_utc(row.scheduled_start)) is not None and now < start]
    result = []
    for signal in select_consumer_forecasts(inputs, now=now):
        if mode == PROMO_COLLECT and _name(signal.sport) not in _FOOTBALL:
            continue
        start = _parse_utc(signal.scheduled_start)
        offers = _matching_offers(signal, start, now, mode, bookmaker_id)
        if offers:
            result.append(PromoChoice(signal, start, offers))
    return tuple(sorted(result, key=lambda row: (row.starts_at, -row.signal.probability, row.signal.key)))
