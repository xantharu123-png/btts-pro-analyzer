from dataclasses import replace
from datetime import timedelta

import pytest

from market_consensus import (
    MarketConsensus, exact_market_target, parse_fixture_consensus, parse_h2h_event_consensus,
)
from promo_filter import (
    PROMO_COLLECT, PROMO_FREEBET, PROMO_MIN_STAKE_CHF, promo_choices, promo_combinations,
)
from test_daily3_selection import NOW, football, tennis
from test_wettfinder_surface import _quote


def _football_quote(signal, odds, *, stamps=None, book_stamps=True):
    bet_name, value_name = exact_market_target(signal.market_key)
    prices = tuple(odds)
    old = _quote(signal, prices, fetched_at=NOW)
    points = tuple(
        replace(point, fetched_at=(stamps[i] if stamps else NOW).isoformat() if book_stamps else None)
        for i, point in enumerate(old.points)
    )
    if stamps:
        points = tuple(replace(point, observed_at=stamps[i].isoformat()) for i, point in enumerate(points))
    # Use the native shape, including a true median for an even number of books.
    from market_consensus import _summary_prices
    low, conservative, median, best = _summary_prices(sorted(prices))
    return replace(old, bet_name=bet_name, value_name=value_name, points=points,
        lowest_odds=low, conservative_odds=conservative, consensus_odds=median, best_odds=best,
        quoted_at=max(point.observed_at for point in points))


def _priced(signal, odds, **kwargs):
    return replace(signal, reference_quote=_football_quote(signal, odds, **kwargs).to_dict())


def _tennis(odds):
    signal = tennis()
    signal = replace(signal, candidate_id=signal.key)
    event = dict(id='quote-tennis', home_team=signal.competitor_a,
        away_team=signal.competitor_b, commence_time=signal.scheduled_start,
        bookmakers=[dict(key='my-book', title='My Book', last_update=NOW.isoformat(),
            markets=[dict(key='h2h', outcomes=[dict(name=signal.selected_competitor, price=odds)])])])
    quote = parse_h2h_event_consensus(event, [signal], fetched_at=NOW)[signal.candidate_id]
    return replace(signal, reference_quote=quote.to_dict())


@pytest.mark.parametrize(('mode', 'odds', 'eligible'), [
    (PROMO_COLLECT, 1.49, False), (PROMO_COLLECT, 1.50, True), (PROMO_COLLECT, 3.10, True),
    (PROMO_FREEBET, 1.79, False), (PROMO_FREEBET, 1.80, True),
    (PROMO_FREEBET, 3.00, True), (PROMO_FREEBET, 3.01, False),
])
def test_quote_boundaries_are_inclusive(mode, odds, eligible):
    signal = _priced(football(), (odds,))
    assert bool(promo_choices([signal], mode=mode, now=NOW)) is eligible
    assert PROMO_MIN_STAKE_CHF == 20


@pytest.mark.parametrize('mode', [PROMO_COLLECT, PROMO_FREEBET])
def test_valid_price_does_not_promote_an_unvalidated_europapokal_model(mode):
    signals = [_priced(football(i), (1.90,)) for i in (1, 2, 3)]
    signals[1] = replace(signals[1], model_scope='cross_competition_provisional_forecast')
    signals[2] = replace(signals[2], model_scope='cross_competition_unvalidated')
    assert [choice.signal for choice in promo_choices(signals, mode=mode, now=NOW)] == signals[:1]


def test_per_book_real_offer_not_median_or_best_and_freebet_is_not_football_only():
    signal = _priced(football(), (1.8, 2.55, 3.2))
    tennis_offer = _tennis(3.0)
    signals = [signal, tennis_offer]
    assert [c.signal for c in promo_choices(signals, mode=PROMO_COLLECT, now=NOW)] == [signal]
    result = promo_choices(signals, mode=PROMO_FREEBET, now=NOW)
    assert [c.signal for c in result] == [tennis_offer, signal]
    assert [offer.odds for offer in result[1].offers] == [1.8, 2.55]
    assert result[0].offers[0].bookmaker == 'My Book'
    at_book = promo_choices(signals, mode=PROMO_FREEBET, now=NOW, bookmaker_id='api-football:2')
    assert [c.signal for c in at_book] == [signal]
    assert [offer.odds for offer in at_book[0].offers] == [2.55]
    assert promo_choices(signals, mode=PROMO_FREEBET, now=NOW, bookmaker_id='api-football:3') == ()


@pytest.mark.parametrize('alter', [
    {'fixture_id': 999}, {'event_away': 'Unrelated visitors'}, {'value_name': 'Away'},
    {'scheduled_start': (NOW + timedelta(hours=3, minutes=1)).isoformat()},
])
def test_an_offer_must_match_exact_fixture_sides_market_and_kickoff(alter):
    signal = football()
    quote = replace(_football_quote(signal, (1.9,)), **alter)
    bad = replace(signal, reference_quote=quote.to_dict())
    assert promo_choices([bad], mode=PROMO_COLLECT, now=NOW) == ()


def test_no_quote_no_slip_no_unbound_book_receipt_and_no_previously_started_match():
    pending = football()
    unknown = _priced(football(2), (1.9,), book_stamps=False)
    current = _priced(football(3), (1.9,))
    slip = replace(current, market_key='PARLAY', selection='Team 1 + Team 2')
    assert promo_choices([pending, unknown, slip], mode=PROMO_FREEBET, now=NOW) == ()
    started = _priced(football(4, start_hours=0), (1.9,))
    assert promo_choices([started], mode=PROMO_FREEBET, now=NOW) == ()


def test_promo_is_decided_by_the_observed_book_not_the_standard_median():
    signal = _priced(football(), (1.10, 1.15, 1.85))
    for mode in (PROMO_COLLECT, PROMO_FREEBET):
        choice, = promo_choices([signal], mode=mode, now=NOW)
        assert [offer.odds for offer in choice.offers] == [1.85]


def test_a_fresh_page_never_renews_an_older_individual_book_and_future_proofs_fail():
    older = NOW - timedelta(minutes=36)
    raw = _football_quote(football(), (2.10, 2.15, 2.20), stamps=[older, NOW, NOW])
    stale_observation = NOW - timedelta(minutes=46)
    raw = replace(raw, points=(raw.points[0], replace(raw.points[1], observed_at=stale_observation.isoformat()),
                               raw.points[2]))
    signal = replace(football(), reference_quote=raw.to_dict())
    result = promo_choices([signal], mode=PROMO_FREEBET, now=NOW)
    assert [offer.bookmaker_id for offer in result[0].offers] == ['api-football:3']
    offer = result[0].offers[0]
    assert offer.expires_at == NOW + timedelta(minutes=35)
    assert promo_choices([signal], mode=PROMO_FREEBET, now=NOW + timedelta(minutes=36)) == ()
    future = replace(raw, fetched_at=(NOW+timedelta(seconds=1)).isoformat())
    assert promo_choices([replace(signal, reference_quote=future.to_dict())], mode=PROMO_FREEBET, now=NOW) == ()


def test_actual_api_football_payload_transports_page_clock_to_the_exact_offer():
    signal = football()
    def entry(book_id, name, odds, stamp):
        return dict(fixture={'id': signal.fixture_id, 'date': signal.scheduled_start}, update=stamp.isoformat(),
            bookmakers=[dict(id=book_id, name=name, bets=[dict(id=1, name='Match Winner',
                values=[dict(value='Home', odd=str(odds))])])])
    old = NOW - timedelta(minutes=36)
    payload = {'response': [entry(1, 'Old Book', 2.6, old), entry(2, 'New Book', 2.1, NOW)]}
    quote = parse_fixture_consensus(payload, [signal], fetched_at=NOW,
        retain_observations=True, entry_received_at=[old, NOW])[signal.candidate_id]
    signal = replace(signal, reference_quote=quote.to_dict())
    choice, = promo_choices([signal], mode=PROMO_FREEBET, now=NOW)
    offer, = choice.offers
    assert (offer.bookmaker, offer.odds, offer.fetched_at) == ('New Book', 2.1, NOW)


def test_qualifying_price_cannot_replace_the_model_preferred_side():
    preferred = _priced(football(key='RESULT_HOME', probability=.80), (1.49,))
    opposing = _priced(football(key='RESULT_AWAY', probability=.15), (2.85,))
    assert promo_choices([opposing, preferred], mode=PROMO_FREEBET, now=NOW) == ()


def test_price_filter_preserves_model_chances_and_order_without_touching_doublebet():
    from daily3_selection import DOUBLEBET_ODDS_MAX, DOUBLEBET_ODDS_MIN
    weaker = _priced(football(1, probability=.65), (2.95,))
    better = _priced(football(2, probability=.82), (1.81,))
    original = weaker.reference_quote.copy(), better.reference_quote.copy()
    result = promo_choices([weaker, better], mode=PROMO_FREEBET, now=NOW)
    assert [choice.signal for choice in result] == [better, weaker]
    assert (weaker.reference_quote, better.reference_quote) == original
    assert (DOUBLEBET_ODDS_MIN, DOUBLEBET_ODDS_MAX) == (1.80, 2.20)
    assert isinstance(MarketConsensus.from_dict(better.reference_quote), MarketConsensus)


@pytest.mark.parametrize('size', [2, 3])
def test_combinations_are_bounded_same_book_chronological_and_have_unique_fixtures(size):
    signals = [_priced(football(i, start_hours=2 + i/4), (1.5, 1.85)) for i in range(1, 11)]
    source = promo_choices(reversed(signals), mode=PROMO_COLLECT, now=NOW)
    tickets = promo_combinations(source, size=size, now=NOW)
    assert len(tickets) == 6  # At most three per book and size.
    for book_id, expected_odds in (('api-football:1', 1.5), ('api-football:2', 1.85)):
        same_book = [ticket for ticket in tickets if ticket.bookmaker_id == book_id]
        assert [leg.signal.fixture_id for t in same_book for leg in t.legs] == list(range(1, 3*size + 1))
        for ticket in same_book:
            assert all(leg.offer.bookmaker_id == book_id for leg in ticket.legs)
            assert list(leg.starts_at for leg in ticket.legs) == sorted(leg.starts_at for leg in ticket.legs)
            assert ticket.combined_odds == pytest.approx(expected_odds ** size)
            assert ticket.expires_at == NOW + timedelta(minutes=35)
    assert promo_combinations(reversed(source), size=size, now=NOW) == tickets
    assert promo_combinations(source, size=size, now=NOW, bookmaker_id='api-football:2') == tuple(
        ticket for ticket in tickets if ticket.bookmaker_id == 'api-football:2')


def test_combination_uses_only_best_model_market_for_a_fixture_not_the_biggest_quote():
    first = _priced(football(1, key='RESULT_HOME', probability=.69), (1.90,))
    better = _priced(football(1, key='DC_1X', probability=.85), (1.50,))
    independent = _priced(football(2, start_hours=6), (1.90,))
    source = promo_choices([first, better, independent], mode=PROMO_COLLECT, now=NOW)
    assert len(source) == 3
    ticket, = promo_combinations(source, size=2, now=NOW)
    assert [leg.signal for leg in ticket.legs] == [better, independent]
    assert ticket.combined_odds == pytest.approx(1.50 * 1.90)
    assert promo_combinations(source, size=3, now=NOW) == ()


def test_names_are_not_bookmaker_ids_and_tennis_cannot_fill_a_football_leg():
    first = _priced(football(1), (1.90,))
    signal = football(2)
    quote = _football_quote(signal, (1.90,))
    quote = replace(quote, points=(replace(quote.points[0], bookmaker_id='api-football:2'),))
    other_book = replace(signal, reference_quote=quote.to_dict())
    source = promo_choices([first, other_book, _tennis(2.15)], mode=PROMO_FREEBET, now=NOW)
    assert len(source) == 3
    assert promo_combinations(source, size=2, now=NOW) == ()


def test_combination_refuses_expired_leg_and_alias_of_same_game():
    original = _priced(football(1), (1.90,))
    alias = football(2)
    alias = _priced(replace(alias, home_team=original.home_team, away_team=original.away_team), (2.10,))
    assert not promo_combinations(promo_choices([original, alias], mode=PROMO_COLLECT, now=NOW),
                                  size=2, now=NOW)
    other = _priced(football(3, start_hours=5), (1.90,))
    source = promo_choices([original, other], mode=PROMO_COLLECT, now=NOW)
    assert len(promo_combinations(source, size=2, now=NOW)) == 1
    assert promo_combinations(source, size=2, now=NOW+timedelta(minutes=35)) == ()
    with pytest.raises(ValueError, match='size'):
        promo_combinations(source, size=4, now=NOW)
