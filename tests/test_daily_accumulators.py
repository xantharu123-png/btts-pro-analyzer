from collections import Counter
from dataclasses import replace
from datetime import timedelta
from itertools import combinations

import pytest

from test_daily3_selection import NOW, football
from market_consensus import parse_fixture_consensus


def model(i, p=.75, odds=1.20, *, key="RESULT_HOME"):
    s = replace(football(i, key=key, probability=p), source="automated_wettfinder_forecast")
    if key == "TOTAL_UNDER_2_5":
        name, values = "Goals Over/Under", [("Under 2.5", str(odds)), ("Over 2.5", "4.60")]
    else:
        assert key == "RESULT_HOME"
        name, values = "Match Winner", [("Home", str(odds)), ("Draw", "4.40"), ("Away", "4.90")]
    books = [dict(id=n, name=f"Book {n}", bets=[dict(name=name, values=[
        dict(value=value, odd=odd) for value, odd in values])]) for n in (1, 2, 3)]
    response = dict(response=[dict(fixture=dict(id=i, date=s.scheduled_start),
                                   update=NOW.isoformat(), bookmakers=books)])
    quote = parse_fixture_consensus(response, [s], fetched_at=NOW)[s.candidate_id]
    return replace(s, reference_quote=quote.to_dict(), minimum_odds=2.0)


def pool(*signals):
    from daily_accumulators import eligible_combo_legs
    return eligible_combo_legs(signals, as_of=NOW, target_day=NOW.date())


def test_inclusive_per_leg_floor_not_replaced_by_a_total_or_a_higher_book():
    rows = pool(model(1, odds=1.19999999), model(2), model(3, odds=9))
    assert [r['fixture_id'] for r in rows] == [2, 3]
    assert rows[0]['offers']['api-football:1']['odds'] == 1.20
    assert rows[0]['probability'] == rows[1]['probability'] == .75


@pytest.mark.parametrize('delta,field', [(46,'observed_at'), (36,'fetched_at'), (-1,'observed_at'), (-1,'fetched_at')])
def test_stale_or_future_offer_does_not_become_an_executable_price(delta,field):
    signal = model(1)
    from copy import deepcopy
    quote = deepcopy(signal.reference_quote)
    stamp = (NOW-timedelta(minutes=delta)).isoformat()
    if field == 'fetched_at':
        quote[field] = stamp
    else:
        for point in quote['points']:
            point[field] = stamp
        quote['quoted_at'] = stamp
        quote.pop('executable_quote', None)
    legs = pool(replace(signal, reference_quote=quote))
    assert len(legs) == 1 and legs[0]['offers'] == {}


def _with_model_identity(signal, **changes):
    envelope = signal.analysis_evidence
    return replace(signal, **changes, analysis_evidence={
        **envelope, "identity": {**envelope["identity"], **changes},
    })


@pytest.mark.parametrize('scope', ['cross_competition_provisional_forecast', 'cross_competition_unvalidated'])
def test_cross_competition_forecasts_stay_visible_but_cannot_enter_new_public_combos(scope):
    from daily_accumulators import eligible_combo_legs
    from forecast_selection import select_consumer_forecasts

    provisional = _with_model_identity(model(1, p=.82, odds=1.4, key="TOTAL_UNDER_2_5"), model_scope=scope)
    same_competition = model(2, p=.75, odds=1.4)
    signals = [provisional, same_competition]
    assert {row.fixture_id for row in select_consumer_forecasts(signals, now=NOW)} == {1, 2}
    assert [leg["fixture_id"] for leg in pool(*signals)] == [1, 2]
    assert [leg["fixture_id"] for leg in eligible_combo_legs(
        signals, as_of=NOW, target_day=NOW.date(), public=True,
    )] == [2]


def test_new_public_combo_does_not_fall_back_to_older_domestic_revision():
    from daily_accumulators import eligible_combo_legs
    from forecast_selection import select_consumer_forecasts

    older = _with_model_identity(model(1, p=.8, odds=1.4, key="TOTAL_UNDER_2_5"),
        modeled_at=(NOW - timedelta(minutes=2)).isoformat(),
        input_cutoff_at=(NOW - timedelta(minutes=3)).isoformat())
    current = _with_model_identity(model(1, p=.82, odds=1.4, key="TOTAL_UNDER_2_5"),
        model_scope="cross_competition_provisional_forecast")
    assert select_consumer_forecasts([older, current], now=NOW) == [current]
    assert eligible_combo_legs([older, current], as_of=NOW, target_day=NOW.date(), public=True) == []


def test_wrong_fixture_market_and_names_do_not_certify_a_price():
    s = model(1)
    for quote in (model(2).reference_quote, dict(s.reference_quote, value_name="Away"),
                  dict(s.reference_quote, event_home='Another team')):
        assert pool(replace(s, reference_quote=quote))[0]['offers'] == {}
    assert not pool(replace(s, analysis_evidence=None))
    assert not pool(replace(s, scheduled_start=NOW.isoformat()))


def test_four_non_nested_tickets_no_padding_and_reordered_data_stable():
    from daily_accumulators import select_combo_set
    legs = pool(*(model(i, .80 - i / 1000) for i in range(1, 19)))
    tickets = select_combo_set(legs)
    assert [s['size'] for s in tickets] == [3, 4, 5, 6]
    assert [[leg['fixture_id'] for leg in s['legs']] for s in tickets[:2]] == [[1, 2, 3], [1, 4, 5, 6]]
    assert select_combo_set(reversed(legs)) == tickets
    assert select_combo_set(legs, frozen=tickets[:1]) == tickets[1:]
    sets = [{leg['event_key'] for leg in s['legs']} for s in tickets]
    assert all(len(a & b) <= 1 for a,b in combinations(sets, 2))
    assert max(Counter(event for group in sets for event in group).values()) <= 2
    assert not select_combo_set(legs[:2])


def test_public_three_leg_slip_keeps_goal_lines_and_goal_ranges_in_one_family():
    from daily_accumulators import select_public_combo_set

    legs = pool(*(model(i, p) for i, p in enumerate([.87, .86, .85, .79], 1)))
    for leg, market in zip(legs, ("HOME_UNDER_2_5", "TOTAL_OVER_2_5", "AWAY_RANGE_1_3", "DC_12")):
        leg["market_key"] = market
    slip, = select_public_combo_set(legs)
    assert [leg["fixture_id"] for leg in slip["legs"]] == [1, 2, 4]
    assert slip["reference_probability"] == pytest.approx(.87 * .86 * .79)


def test_public_four_leg_slip_cannot_reuse_a_frozen_game_via_its_alias():
    import daily_accumulators as combos

    legs = pool(*(model(i, p) for i, p in enumerate((.90, .89, .80, .80, .80, .80, .80), 1)))
    for leg, market in zip(legs, ("RESULT_HOME", "TOTAL_OVER_2_5", "DC_X2",
                                 "AWAY_RANGE_1_3", "TOTAL_UNDER_3_5", "RESULT_AWAY", "DC_12")):
        leg["market_key"] = market
    frozen = combos.select_combo_set(legs[:3])
    alternative_id = dict(legs[0], event_key="football:999", aliases=[legs[0]["event_key"]], probability=.99)
    select = combos.select_public_combo_set
    new, = select([alternative_id, *legs[1:]], frozen=frozen)
    assert new["size"] == 4
    assert [leg["fixture_id"] for leg in new["legs"]] == [4, 5, 6, 7]
    assert select(legs[:-1], frozen=frozen) == []


def _public_probability_pool():
    # We are testing the selector, so markets may be replaced after fixture/price setup.
    legs = pool(*(model(i, p) for i, p in enumerate((.92, .91, .85, .85, .85, .85, .84999999), 1)))
    for leg, market in zip(legs, ("RESULT_HOME", "TOTAL_OVER_2_5", "RESULT_AWAY", "TOTAL_UNDER_3_5",
                                 "AWAY_RANGE_1_3", "RESULT_HOME", "RESULT_AWAY")):
        leg["market_key"] = market
    return legs


def test_public_long_slip_only_uses_legs_at_or_above_the_three_leg_floor():
    from daily_accumulators import select_combo_set, select_public_combo_set

    legs = _public_probability_pool()
    three, = select_public_combo_set(legs)
    assert [leg["fixture_id"] for leg in three["legs"]] == [1, 2, 3]
    assert [slip["size"] for slip in select_combo_set(legs)] == [3, 4]  # Research unchanged.

    # Later offers/reorderings do not move the cutoff: it comes from the original 3er.
    revised = [dict(leg, probability=.85, offers={}) if leg["fixture_id"] == 7 else leg for leg in legs]
    four, = select_public_combo_set(reversed(revised), frozen=[three])
    assert [leg["fixture_id"] for leg in four["legs"]] == [4, 5, 6, 7]
    assert [leg["probability"] for leg in four["legs"]] == [.85] * 4
    assert [leg["fixture_id"] for leg in three["legs"]] == [1, 2, 3]


def test_public_does_not_make_a_larger_slip_when_three_leg_search_cannot_prove_an_optimum(monkeypatch):
    import daily_accumulators as combos

    legs = _public_probability_pool()
    actual = combos._best
    sizes = []

    def omit_three(pool, size, *args, **kwargs):
        sizes.append(size)
        return None if size == 3 else actual(pool, size, *args, **kwargs)

    monkeypatch.setattr(combos, "_best", omit_three)
    assert combos.select_public_combo_set(legs) == []
    assert sizes == [3]


@pytest.mark.parametrize("defect", ["previous_day", "declared_other_day", "duplicate_fixture", "bad_probability"])
def test_invalid_frozen_three_leg_anchor_never_unlocks_public_long_slips(defect):
    from daily_accumulators import select_public_combo_set

    legs = [dict(leg, probability=max(.85, leg["probability"])) for leg in _public_probability_pool()]
    three, four = select_public_combo_set(legs)
    assert four["size"] == 4
    from copy import deepcopy
    from datetime import datetime
    invalid = deepcopy(three)
    if defect == "previous_day":
        for leg in invalid["legs"]:
            leg["starts_at"] = (datetime.fromisoformat(leg["starts_at"])-timedelta(days=1)).isoformat()
    elif defect == "declared_other_day":
        invalid["day"] = (NOW.date()-timedelta(days=1)).isoformat()
    elif defect == "duplicate_fixture":
        invalid["legs"][2] = invalid["legs"][1]
    else:
        invalid["legs"][2]["probability"] = 0
    original = deepcopy(invalid)
    assert select_public_combo_set(legs[3:], frozen=[invalid]) == []
    assert invalid == original


def test_public_equal_strength_can_fill_all_sizes_without_game_overlap_or_quote_ranking():
    from daily_accumulators import select_public_combo_set

    base, = pool(model(1))
    families = ("TOTAL_OVER_2_5", "RESULT_HOME", "CORNERS_OVER_8_5")
    legs = [dict(base, fixture_id=i, event_key=f"football:{i:02d}", aliases=[],
                 participants=[f"home-{i}", f"away-{i}"], participant_names=[],
                 probability=.85, market_key=families[i % len(families)])
            for i in range(1, 19)]

    def choices(data):
        return {slip["size"]: [leg["fixture_id"] for leg in slip["legs"]]
                for slip in select_public_combo_set(data)}

    priced = choices(legs)
    assert list(priced) == [3, 4, 5, 6]
    assert choices([dict(leg, offers={}) for leg in reversed(legs)]) == priced
    assert len({fixture for slate in priced.values() for fixture in slate}) == 18
    weaker = [dict(leg, probability=.84999999) if leg["fixture_id"] == 18 else leg for leg in legs]
    assert list(choices(weaker)) == [3, 4, 5]


def test_public_search_finds_diverse_slips_among_many_top_ranked_goal_markets():
    from daily_accumulators import select_public_combo_set

    base, = pool(model(1))
    legs = [dict(base, fixture_id=i, event_key=f"football:{i}", aliases=[],
                 participants=[f"home-{i}", f"away-{i}"], participant_names=[],
                 probability=.90 if i <= 300 else .70,
                 market_key="TOTAL_UNDER_2_5" if i <= 300 else "RESULT_HOME")
            for i in range(1, 306)]
    three, four, five = select_public_combo_set(legs)
    assert [three["size"], four["size"], five["size"]] == [3, 4, 5]
    assert three["reference_probability"] == pytest.approx(.90 * .90 * .70)
    assert four["reference_probability"] == pytest.approx(.90 * .90 * .70 * .70)
    assert five["reference_probability"] == pytest.approx(.90 ** 3 * .70 ** 2)
    assert Counter(leg["market_key"] for leg in five["legs"]) == {"TOTAL_UNDER_2_5": 3, "RESULT_HOME": 2}
    assert not ({leg["event_key"] for leg in three["legs"]} & {leg["event_key"] for leg in four["legs"]})
    assert len({leg["event_key"] for slip in (three, four, five) for leg in slip["legs"]}) == 12


@pytest.mark.parametrize("majority,minority", [
    ("TOTAL_UNDER_2_5", "RESULT_HOME"), ("RESULT_HOME", "TOTAL_UNDER_2_5"),
])
def test_public_five_caps_either_family_at_three_without_lowering_the_frozen_floor(majority, minority):
    from daily_accumulators import select_public_combo_set

    frozen = select_public_combo_set([dict(leg, probability=.85) for leg in _public_probability_pool()])
    assert [slip["size"] for slip in frozen] == [3, 4]
    legs = pool(*(model(i, .90 if i < 12 else .85, key=majority if i < 12 else minority)
                  for i in range(8, 14)))
    five, = select_public_combo_set(legs, frozen=frozen)
    assert five["size"] == 5
    assert Counter(leg["market_key"] for leg in five["legs"]) == {majority: 3, minority: 2}
    # A fourth strong leg from the same family cannot replace a below-floor fifth leg.
    weaker = [*legs[:-1], dict(legs[-1], probability=.84999999)]
    assert select_public_combo_set(weaker, frozen=frozen) == []


def test_competing_sides_not_reused_even_when_they_become_more_probable():
    from daily_accumulators import select_combo_set
    legs = pool(*(model(i, .80 - i / 1000) for i in range(1, 10)))
    frozen = select_combo_set(legs)[0]
    opposite = dict(legs[0], selection="Auswärtssieg", market_key="RESULT_AWAY", signal_key="changed", probability=.99)
    assert all(leg['signal_key'] != 'changed' for t in select_combo_set([opposite,*legs[1:]], frozen=[frozen]) for leg in t['legs'])


def test_shared_participant_requires_search_beyond_greedy_highest_leg():
    from daily_accumulators import select_combo_set
    legs = pool(*(model(i,p) for i,p in enumerate([.90,.89,.88,.80,.60], 1)))
    # The first leg conflicts with each of the next two, but the latter coexist.
    legs[1]['participants'][0] = legs[0]['participants'][0]
    legs[2]['participants'][0] = legs[0]['participants'][1]
    t = select_combo_set(legs)[0]
    assert {leg['fixture_id'] for leg in t['legs']} == {2,3,4}
    assert t['reference_probability'] == pytest.approx(.89*.88*.80)


def test_separate_reference_search_never_mixes_books_and_finds_alternative():
    from daily_accumulators import select_combo_set, select_confirmed_combo_set
    legs = pool(*(model(i, .81-i/100) for i in range(1,5)))
    legs[0]['offers'] = {'odds-api:1': legs[0]['offers']['api-football:1']}
    model_slip = select_combo_set(legs)[0]
    assert model_slip['price_status'] == 'unconfirmed' and model_slip['bookmaker_id'] is None
    t = select_confirmed_combo_set(legs)[0]
    assert [leg['fixture_id'] for leg in t['legs']] == [2,3,4]
    assert (t['price_status'], t['bookmaker_id']) == ('confirmed', 'api-football:1')
    assert not select_confirmed_combo_set(legs[:3])


def test_tennis_native_event_hash_is_not_the_sport_name():
    from test_daily3_selection import tennis, _admitted
    s = _admitted(replace(tennis(), fixture_source="espn", model_version="tennis-v1"))
    legs = pool(s)
    assert len(legs) == 1 and legs[0]['sport'] == 'tennis'
    assert legs[0]['evidence_selection'] == 'Spieler A' != legs[0]['selection']
    assert legs[0]['offers']['odds-api:test-book']['odds'] == 1.8


def test_missing_price_cannot_create_a_confirmed_offer_or_hide_a_sporting_observation():
    from daily_accumulators import select_combo_set, select_confirmed_combo_set
    unpriced = [replace(model(i), reference_quote=None) for i in range(1,4)]
    legs = pool(*unpriced)
    assert select_combo_set(legs)[0]['price_status'] == 'unconfirmed'
    assert not select_confirmed_combo_set(legs)


def test_same_provider_participant_under_two_names_cannot_appear_twice():
    from daily_accumulators import select_combo_set
    legs = pool(*(model(i, .80 - i / 100) for i in range(1, 5)))
    legs[1]['participants'][1] = legs[0]['participants'][0]
    t = select_combo_set(legs)[0]
    assert {leg['fixture_id'] for leg in t['legs']} == {1,3,4}


def test_frozen_fixture_alias_with_changed_native_id_cannot_escape_overlap():
    from daily_accumulators import select_combo_set
    legs = pool(*(model(i, .80 - i / 100) for i in range(1, 8)))
    frozen = select_combo_set(legs)[0]
    renamed = dict(legs[0], event_key='football:999', probability=.99)
    assert not any(leg['event_key'] == 'football:999' for t in
                   select_combo_set([renamed,*legs[1:]], frozen=[frozen]) for leg in t['legs'])


def test_only_point_with_native_book_id_and_real_provider_clock_can_confirm():
    from copy import deepcopy
    signal = model(1)
    for field, value in [('bookmaker_id', 'other-feed:8'), ('bookmaker_id', None), ('observed_at', None)]:
        q = deepcopy(signal.reference_quote)
        q.pop('executable_quote', None)
        q['points'][0][field] = value
        assert set(pool(replace(signal, reference_quote=q))[0]['offers']) == {'api-football:2','api-football:3'}


def test_candidate_pool_includes_future_games_beyond_twenty_but_not_next_zurich_day():
    from daily_accumulators import eligible_combo_legs, select_combo_set
    signals = [model(i, .51 if i < 24 else .81) for i in range(1,27)]
    tomorrow = replace(model(27), scheduled_start=(NOW+timedelta(hours=16)).isoformat())
    legs = eligible_combo_legs([*signals,tomorrow],as_of=NOW,target_day=NOW.date())
    assert len(legs) == 26
    assert {leg['fixture_id'] for leg in select_combo_set(legs)[0]['legs']} == {24,25,26}


def test_broken_individual_candidate_does_not_remove_an_unrelated_fixture():
    assert [leg['fixture_id'] for leg in pool(None, model(3), {'invalid': True})] == [3]


def test_frozen_home_pick_cannot_be_reused_with_reversed_team_roles():
    from daily_accumulators import select_combo_set
    legs = pool(*(model(i, .80 - i / 100) for i in range(1, 8)))
    frozen = select_combo_set(legs)[0]
    flipped = dict(legs[0], participants=legs[0]['participants'][::-1], probability=.99)
    assert not any(leg['event_key'] == flipped['event_key'] for t in
                   select_combo_set([flipped,*legs[1:]], frozen=[frozen]) for leg in t['legs'])


def test_tennis_without_player_ids_rejects_same_player_spelled_two_ways():
    from daily_accumulators import select_combo_set
    from test_daily3_selection import tennis
    def match(i, a, b):
        base = tennis()
        context = dict(base.context_evidence, players={'a':{'player':a},'b':{'player':b}})
        return replace(base, key='tennis'+str(i), fixture_source='espn', provider_event_id=str(i),
                       model_version='tennis-v1', competitor_a=a, competitor_b=b, competitor_a_id=None,
                       competitor_b_id=None, selected_competitor=a, selection='Sieg '+a, event_label=a+' vs '+b,
                       context_evidence=context)
    legs = pool(match(1,'Roger Federer','Andy Murray'),match(2,'Federer R.','Rafael Nadal'),model(3))
    assert len(legs) == 3 and not select_combo_set(legs)


def test_new_customer_selector_uses_actual_joint_score_not_largest_product():
    from daily_accumulators import select_calibrated_combo_set, select_confirmed_combo_set
    legs = pool(*(model(i,p) for i,p in enumerate([.90,.80,.70,.60,.50], 1)))
    def score(slip):
        ids = {leg['fixture_id'] for leg in slip['legs']}
        return .86 if ids == {3,4,5} else .52
    slip = select_calibrated_combo_set(legs, score=score)[0]
    assert [leg['fixture_id'] for leg in slip['legs']] == [3,4,5]
    assert slip['reference_probability'] == pytest.approx(.21)
    assert slip['calibrated_probability'] == .86
    assert slip['bookmaker_id'] == 'api-football:1'
    assert [leg['fixture_id'] for leg in select_confirmed_combo_set(legs)[0]['legs']] == [1,2,3]


def test_uncalibrated_groups_or_unproven_optimum_do_not_generate_customer_slips(monkeypatch):
    import daily_accumulators as combos
    legs = pool(*(model(i) for i in range(1, 8)))
    for unavailable in (None, False, float('nan'), float('inf'), 1.01, -.01):
        assert not combos.select_calibrated_combo_set(legs, score=lambda slip:unavailable)
    monkeypatch.setattr(combos, '_NODE_LIMIT', 7)
    assert not combos.select_calibrated_combo_set(legs, score=lambda slip:.5)
