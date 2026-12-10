"""Read-only promo filters on real pre-match individual offers.

The offer is an existing observation at a named bookmaker, not proof of
participation in any bookmaker promotion. It never enters the forecast or
sort scores. Collect-mode combinations multiply existing same-book offers;
they are not bookmaker ticket prices. No stake is booked or stored.
"""
from dataclasses import dataclass
from datetime import datetime
from math import isfinite, prod

from daily_accumulator_prices import point_fetch
from ev_signal_sources import ModelSignal
from forecast_selection import select_consumer_forecasts, unvalidated_football_transfer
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
PROMO_MIN_STAKE_CHF = 20
PROMO_COLLECT_MIN_ODDS = 1.50
PROMO_FREEBET_MIN_ODDS = 1.80
PROMO_FREEBET_MAX_ODDS = 3.00
_FOOTBALL = {"football", "fussball", "fußball"}
# Other sources currently publish retrieval-only observations. A recent
# read is not a bookmaker timestamp and cannot stand for a current offer.
_NATIVE_OFFER_SOURCES = {REFERENCE_SOURCE, ODDS_API_REFERENCE_SOURCE}
_PROMO_TICKETS_PER_BOOK = 3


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


@dataclass(frozen=True)
class PromoLeg:
    choice: PromoChoice
    offer: PromoOffer

    @property
    def signal(self) -> ModelSignal:
        return self.choice.signal

    @property
    def starts_at(self) -> datetime:
        return self.choice.starts_at


@dataclass(frozen=True)
class PromoCombination:
    bookmaker_id: str
    bookmaker: str
    legs: tuple[PromoLeg, ...]

    @property
    def combined_odds(self) -> float:
        return prod(leg.offer.odds for leg in self.legs)

    @property
    def expires_at(self) -> datetime:
        return min(leg.offer.expires_at for leg in self.legs)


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
        if unvalidated_football_transfer(signal):
            continue
        if mode == PROMO_COLLECT and _name(signal.sport) not in _FOOTBALL:
            continue
        start = _parse_utc(signal.scheduled_start)
        offers = _matching_offers(signal, start, now, mode, bookmaker_id)
        if offers:
            result.append(PromoChoice(signal, start, offers))
    return tuple(sorted(result, key=lambda row: (row.starts_at, -row.signal.probability, row.signal.key)))


def _model_order(leg):
    return (-leg.signal.probability, leg.signal.market_key, leg.signal.key)


def _fixture_aliases(leg):
    """Recognize exact duplicate games even when an ID is duplicated under an alias."""
    signal = leg.signal
    names = (_name(signal.home_team), _name(signal.away_team))
    ids = (signal.home_team_id, signal.away_team_id)
    if all(names) and names[0] != names[1]:
        yield ("names", leg.starts_at, *sorted(names))
    if all(type(i) is int and i > 0 for i in ids) and ids[0] != ids[1]:
        yield ("ids", leg.starts_at, *sorted(ids))


def promo_combinations(choices, *, size, now, bookmaker_id=None) -> tuple[PromoCombination, ...]:
    """Build small, disjoint, same-book batches from verified promo choices.

    Requires the output of promo_choices from the current stored model snapshot,
    whose price-blind coherence and exact native proof have already run. Only
    the single markets actually offered at each individual book can enter.
    """
    if type(size) is not int or size not in (2, 3):
        raise ValueError("promo combination size must be 2 or 3")
    now = _parse_utc(now)
    if now is None:
        raise ValueError("promo filters require an aware clock")
    by_book: dict[str, dict[int, PromoLeg]] = {}
    for choice in choices:
        if not isinstance(choice, PromoChoice):
            continue
        signal = choice.signal
        fixture = signal.fixture_id
        start = _parse_utc(choice.starts_at)
        if (_name(signal.sport) not in _FOOTBALL or type(fixture) is not int or fixture <= 0
                or start is None or start != _parse_utc(signal.scheduled_start) or start <= now):
            continue
        for offer in choice.offers:
            book = offer.bookmaker_id
            if (not isinstance(book, str) or not book.startswith("api-football:")
                    or not book.removeprefix("api-football:").strip()
                    or (bookmaker_id is not None and book != bookmaker_id)
                    or type(offer.odds) not in (int, float) or not isfinite(offer.odds)
                    or offer.odds < PROMO_COLLECT_MIN_ODDS):
                continue
            observed, fetched, expires = (_parse_utc(value) for value in
                                           (offer.observed_at, offer.fetched_at, offer.expires_at))
            if (None in (observed, fetched, expires) or not observed <= fetched <= now < expires
                    or now >= min(start, observed + WETTFINDER_QUOTE_MAX_AGE,
                                  fetched + WETTFINDER_FETCH_MAX_AGE)):
                continue
            pool = by_book.setdefault(book, {})
            leg = PromoLeg(choice, offer)
            if fixture not in pool or _model_order(leg) < _model_order(pool[fixture]):
                pool[fixture] = leg

    tickets = []
    for book, pool in by_book.items():
        # Pack earliest eligible games once; do not enumerate every permutation
        # or let many proposed tickets at one book reuse one anchor game.
        ordered = sorted(pool.values(), key=lambda leg: (leg.starts_at, *_model_order(leg)))
        distinct, seen = [], set()
        for leg in ordered:
            aliases = set(_fixture_aliases(leg))
            if seen & aliases:
                continue
            seen.update(aliases)
            distinct.append(leg)
            if len(distinct) == _PROMO_TICKETS_PER_BOOK * size:
                break
        for i in range(0, len(distinct) - size + 1, size):
            legs = tuple(distinct[i:i + size])
            tickets.append(PromoCombination(book, legs[0].offer.bookmaker, legs))
    return tuple(sorted(tickets, key=lambda ticket: (ticket.legs[0].starts_at,
                                                     _name(ticket.bookmaker), ticket.bookmaker_id)))
