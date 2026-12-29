from datetime import timedelta
import json

import pytest

import market_consensus as prices
from riskobet_domain import stable_event_key
from tests.test_football_quote_pagination import NOW, START, candidate, entry, page, serve


def compound(key, **changes):
    return dict(candidate_id=f'compound:42:{key}', fixture_id=42, home_id=421, away_id=422,
                scheduled_start=START, market_key=key) | changes


def with_combo(name, value, *, odd='2.40', extra_value=None, bet_id=908, **kwargs):
    payload = entry(market='btts', **kwargs)
    values = [{'value': value, 'odd': odd} | (extra_value or {})]
    payload['bookmakers'][0]['bets'].append(dict(id=bet_id, name=name, values=values))
    return payload


BTTS = 'Match Result & Both Teams To Score (90 Minutes)'
DC_BTTS = 'Double Chance & Both Teams To Score (90 Minutes)'
TOTAL = 'Result and Goals Over/Under (Full Time)'
RANGE = 'Full Time Result & Total Goals Range'


@pytest.mark.parametrize('market,name,value', [
    ('RESULT_BTTS_1_YES', BTTS, 'Home & Yes'),
    ('RESULT_BTTS_X_NO', BTTS, 'Draw and No'),
    ('RESULT_BTTS_2_YES', BTTS, 'Away + Yes'),
    ('RESULT_BTTS_X2_YES', BTTS, '2X and Yes'),
    ('RESULT_BTTS_12_YES', DC_BTTS, '12 / Yes'),
    ('RESULT_BTTS_1X_YES', 'Full Time Double Chance/Both Teams Score', 'Home / Draw / Yes'),
    ('RESULT_BTTS_X2_YES', '90 Minutes Double Chance + Both Teams To Score', 'Away/Draw & Yes'),
    ('RESULT_BTTS_X2_NO', DC_BTTS, '2X + No'),
    ('RESULT_TOTAL_1X_UNDER_3_5', TOTAL, 'Home/Draw and Under 3,5'),
    ('RESULT_TOTAL_X2_UNDER_3_5', TOTAL, 'Draw/Away & Under 3.5'),
    ('RESULT_TOTAL_12_OVER_1_5', TOTAL, 'Home/Away & Over 1.5'),
    ('RESULT_RANGE_X_2_2', RANGE, 'Draw and Exactly 2 Goals'),
    ('RESULT_RANGE_1_2_4', RANGE, 'Home & 2–4 Goals'),
    ('RESULT_RANGE_2_7_PLUS', RANGE, 'Away & 7+ Goals'),
])
def test_exact_full_time_combination_reuses_complete_native_pages(monkeypatch, market, name, value):
    target = compound(market)
    restore = compound(market, candidate_id='coverage-only-different-fixture', fixture_id=55)
    older = NOW-timedelta(hours=3)
    calls = serve(monkeypatch, {
        1: page(1, 2, with_combo(name, value, book=1, odd='1.60', updated=older)),
        2: page(2, 2, with_combo(name, value, book=2, odd='2.40')),
    })
    supplemental = {}
    quotes, errors = prices.fetch_football_consensus('secret', [candidate('BTTS_YES')], now=NOW,
        compound_targets=[target, restore], compound_quotes=supplemental)
    assert calls == [{'fixture': 42}, {'fixture': 42, 'page': 2}]
    assert not errors and len(quotes) == 1
    assert supplemental == {target['candidate_id']: {
        'fixture_id': 42, 'home_id': 421, 'away_id': 422, 'scheduled_start': START,
        'market_key': market, 'odds': 2.0, 'observed_at': older.isoformat(), 'fetched_at': NOW.isoformat()}}


@pytest.mark.parametrize('name,value', [
    ('Match Result & Both Teams To Score', 'Home & Yes'), # No scope proof
    ('First Half Result & Both Teams To Score (90 Minutes)', 'Home & Yes'),
    ('Match Result & Both Teams To Score (including penalties)', 'Home & Yes'),
    ('Result or Both Teams To Score (90 Minutes)', 'Home & Yes'),
    ('Both Teams Score', 'Yes'),
    (BTTS, 'Home or Yes'), (BTTS, 'Home/Yes'), (BTTS, 'Home & No'),
    (BTTS, 'Away & Yes'), (BTTS, 'Other'), (BTTS, 'Home & Yes (First Half)'),
    (TOTAL, 'Home & Over 2.5'), (RANGE, 'Home & 2–4 Goals'),
])
def test_inexact_family_side_boolean_or_period_is_never_a_price(monkeypatch, name, value):
    calls = serve(monkeypatch, {1: page(1, 1, with_combo(name, value))})
    supplemental = {}
    quotes, errors = prices.fetch_football_consensus('secret', [candidate('BTTS_YES')], now=NOW,
        compound_targets=[compound('RESULT_BTTS_1_YES')], compound_quotes=supplemental)
    assert len(calls) == 1 and len(quotes) == 1 and not errors and not supplemental


@pytest.mark.parametrize('mutate', ['period', 'push', 'line', 'range', 'tail', 'other', 'teams', 'start',
                                    'candidate_roles', 'body_role_conflict', 'book_state', 'ambiguous_odds'])
def test_compound_prices_cannot_cross_clocks_roles_or_line_rules(monkeypatch, mutate):
    row = compound('RESULT_TOTAL_1_OVER_2_5')
    name, value = TOTAL, 'Home & Over 2.5'
    if mutate == 'period': name = 'Result & Team Goals Over/Under (Full Time)'
    if mutate == 'push': value = 'Home & Over 2'
    if mutate == 'line': value = 'Home & Over 3.5'
    if mutate == 'range': name, value = RANGE, 'Home & 1-3 Goals'
    if mutate == 'tail': name, value = RANGE, 'Home & 7+'
    if mutate == 'other': value = 'Home & Other'
    native = with_combo(name, value)
    if mutate == 'teams':
        native['teams'] = {'home': {'id': 422}, 'away': {'id': 421}}
    if mutate == 'start': native['fixture']['date'] = '2030-01-01T16:02:00+00:00'
    if mutate == 'candidate_roles': row.update(home_id=422, away_id=421)
    if mutate == 'book_state': native['bookmakers'][0]['suspended'] = True
    if mutate == 'ambiguous_odds':
        native['bookmakers'][0]['bets'][1]['values'].append(dict(value=value, odd='3.14'))
    ordinary = [candidate('BTTS_YES')]
    if mutate == 'body_role_conflict':
        ordinary.append({**ordinary[0], 'candidate_id': 'conflicting-legacy-role', 'home_id': 999})
    serve(monkeypatch, {1: page(1, 1, native)})
    supplemental = {}
    prices.fetch_football_consensus('secret', ordinary, now=NOW,
        compound_targets=[row], compound_quotes=supplemental)
    assert not supplemental


def test_only_existing_complete_fixture_fetches_may_fill_compound_sidecar(monkeypatch):
    first_page = page(1, 2, with_combo(BTTS, 'Home & Yes'))
    broken = page(2, 2)
    broken['errors'] = {'paused': 'synthetic'}
    calls = serve(monkeypatch, {1: first_page, 2: broken})
    supplemental = {}
    row = compound('RESULT_BTTS_1_YES')
    prices.fetch_football_consensus('secret', [], now=NOW,
        compound_targets=[row], compound_quotes=supplemental)
    assert not calls and not supplemental
    quotes, errors = prices.fetch_football_consensus('secret', [candidate('BTTS_YES')], now=NOW,
        compound_targets=[row], compound_quotes=supplemental)
    assert len(calls) == 2 and quotes and errors and not supplemental


@pytest.mark.parametrize("title,value,bet_id", [
    ("Double Chance & Both Teams To Score", "12 & Yes", 908),
    ("First Half Double Chance & Both Teams To Score", "1X & Yes", 908),
    ("Double Chance or Both Teams To Score (Full Time)", "Home/Draw/Yes", 908),
    ("Results/Both Teams Score", "Home/Draw/Yes", 24),
    ("Double Chance", "12", 12),
    (DC_BTTS, "1X / Yes", 24),
    (BTTS, "2X & Yes", 24),
    (BTTS, "Home/Draw & Yes", 12),
    (BTTS, "12 & Yes", 8),
    (DC_BTTS, "2X / Yes", 33),
    (DC_BTTS, "2X / Yes", 49),
    (DC_BTTS, "2X / Yes", 186),
    (DC_BTTS, "2X / Yes", 223),
    (DC_BTTS, "Home & Yes", 908),
    (DC_BTTS, "Draw/Away/Yes/No", 908),
    (DC_BTTS, "1X or Yes", 908),
])
def test_double_chance_never_borrows_a_single_price_or_guesses_scope(monkeypatch, title, value, bet_id):
    native = with_combo(title, value, bet_id=bet_id)
    calls = serve(monkeypatch, {1: page(1, 1, native)})
    samples = prices.CompoundQuotes()
    targets = [compound(f"RESULT_BTTS_{side}_YES") for side in ("1", "12", "1X", "X2")]
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=targets, compound_quotes=samples)
    assert calls == [{"fixture": 42}] and not samples and not samples.books


@pytest.mark.parametrize("level", ["entry", "fixture", "book", "bet", "value"])
@pytest.mark.parametrize("modification", [
    {"scope": "first half"}, {"time_period": "second half"}, {"period": "extra time"},
    {"line": 1.5}, {"handicap": 2.5}, {"spread": 0}, {"total": 2.5}, {"half": 1},
    {"live": True}, {"inplay": True}, {"extra_time": True}, {"include_overtime": True},
    {"alternate": True}, {"alternative": True}, {"suspended": True},
])
def test_dc_btts_modifiers_at_every_level_void_an_older_price(monkeypatch, level, modification):
    old = with_combo(DC_BTTS, "X2/Yes", updated=NOW-timedelta(hours=1))
    current = with_combo(DC_BTTS, "X2/Yes")
    book = current["bookmakers"][0]
    bet = book["bets"][1]
    levels = dict(entry=current, fixture=current["fixture"], book=book, bet=bet, value=bet["values"][0])
    levels[level].update(modification)
    serve(monkeypatch, {1: page(1, 1, old, current)})
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_X2_YES")], compound_quotes=samples)
    assert not samples and not samples.books


@pytest.mark.parametrize("replacement", ["absent", "conflicting_id", "conflicting_name", "invalid_stamp"])
def test_dc_btts_uses_only_the_latest_snapshot_of_each_book(monkeypatch, replacement):
    old = with_combo(DC_BTTS, "X2/Yes", updated=NOW-timedelta(hours=1))
    current = entry(market="btts")
    if replacement == "conflicting_id":
        current = with_combo(BTTS, "2X & Yes", bet_id=24)
    elif replacement == "conflicting_name":
        current = with_combo(DC_BTTS, "2X/Yes")
        current["bookmakers"][0]["name"] = "Different bookmaker"
    elif replacement == "invalid_stamp":
        current["update"] = "unknown"
    other = with_combo(DC_BTTS, "Draw/Away & Yes", odd="2.06", book=2,
                       extra_value={"include_overtime": False, "scope": "full time"})
    serve(monkeypatch, {1: page(1, 2, current, other), 2: page(2, 2, old)})
    samples = prices.CompoundQuotes()
    target = compound("RESULT_BTTS_X2_YES")
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[target], compound_quotes=samples)
    assert samples.books == {target["candidate_id"]: ((2, NOW.isoformat(), NOW.isoformat(), 2.06),)}
    assert samples[target["candidate_id"]]["odds"] == 2.06


@pytest.mark.parametrize("title,period,selection,side", [
    (DC_BTTS, None, "1X+Yes", "1X"),
    ("DC & BTTS (90 Minutes)", None, "12/Yes", "12"),
    ("Double Chance/BTTS", "Full Time", "Away/Draw+Yes", "X2"),
    ("Double Chance & Both Teams Score", "90 Minutes", "1X & Yes", "1X"),
])
def test_compact_dc_offers_reach_prices_and_audit(monkeypatch, capsys, title, period, selection, side):
    native = with_combo(title, selection)
    if period:
        native["bookmakers"][0]["bets"][-1]["period"] = period
    calls = serve(monkeypatch, {1: page(1, 1, native)})
    target = compound(f"RESULT_BTTS_{side}_YES")
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[target], compound_quotes=samples)
    assert calls == [{"fixture": 42}]
    assert samples.books == {target["candidate_id"]: ((1, NOW.isoformat(), NOW.isoformat(), 2.40),)}
    audit = json.loads(capsys.readouterr().err)["dc_btts_yes"][side]
    assert audit == dict(targeted=1, observed=1, valid=1, unclear_title=0, unclear_value=0)


def test_compact_dc_conflict_at_same_clock_invalidates_price(monkeypatch):
    native = with_combo(DC_BTTS, "1X + Yes")
    native["bookmakers"][0]["bets"][-1]["values"].append(dict(value="1X+Yes", odd="3.00"))
    serve(monkeypatch, {1: page(1, 1, native)})
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_1X_YES")], compound_quotes=samples)
    assert not samples and not samples.books


@pytest.mark.parametrize("value", ["1X & Yes", "1X+Yes", "Home/Draw+Yes"])
def test_dc_btts_same_stamp_ambiguity_no_generic_id_backdoor(monkeypatch, value):
    valid = with_combo(DC_BTTS, "1X / Yes")
    ambiguous = with_combo(BTTS, value, bet_id=24)
    serve(monkeypatch, {1: page(1, 1, valid, ambiguous)})
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_1X_YES")], compound_quotes=samples)
    assert not samples and not samples.books


@pytest.mark.parametrize("targeted", [True, False])
def test_dc_audit_counts_fixtures_not_books_even_without_targets(monkeypatch, capsys, targeted):
    native = with_combo(DC_BTTS, "2X/Yes")
    native["bookmakers"][0]["bets"].extend([
        dict(id=908, name=DC_BTTS, values=[dict(value="1X & Yes", odd="2.00", blocked=True),
                                         dict(value="2X & No", odd="1.80"),
                                         dict(value="12 & unknown", odd="2.40")]),
        dict(id=909, name="Double Chance/Both Teams Score", values=[dict(value="Home/Away/Yes", odd="2.20")]),
        dict(id=24, name="Results/Both Teams Score", values=[dict(value="Home/Yes", odd="4.10")]),
    ])
    calls = serve(monkeypatch, {1: page(1, 2, native), 2: page(2, 2, with_combo(DC_BTTS, "X2/Yes", book=2))})
    samples = prices.CompoundQuotes()
    targets = [compound(f"RESULT_BTTS_{side}_YES") for side in ("12", "1X", "X2")] if targeted else []
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=targets, compound_quotes=samples)
    assert calls == [{"fixture": 42}, {"fixture": 42, "page": 2}]
    assert len(samples.books) == int(targeted)
    audit = json.loads(capsys.readouterr().err)["dc_btts_yes"]
    assert audit == {
        "complete_fixtures": 1,
        "unattributed_value": 0,
        "12": dict(targeted=int(targeted), observed=0, valid=0, unclear_title=1, unclear_value=1),
        "1X": dict(targeted=int(targeted), observed=1, valid=0, unclear_title=0, unclear_value=0),
        "X2": dict(targeted=int(targeted), observed=1, valid=int(targeted), unclear_title=0, unclear_value=0),
    }


def test_compact_generic_result_does_not_extend_to_unrequested_singles():
    assert prices._compound_selection_key("BTTS", "1+Yes") is None
    assert prices._compound_selection_key("BTTS", "1X+Yes", native=True) is None


@pytest.mark.parametrize("bad_metadata", [
    {"get": "odds/live"}, {"parameters": {"fixture": "18"}}, {"parameters": {"page": 2}},
    {"results": 2}, {"results": True},
])
def test_contradictory_page_metadata_is_not_complete_joint_evidence(monkeypatch, capsys, bad_metadata):
    native = with_combo(DC_BTTS, "1X+Yes")
    native["bookmakers"][0]["bets"].append(dict(id=909, name="Match Result/Total Corners (90 Minutes)",
                                              values=[dict(value="Home/Over 9.5", odd="1.80")]))
    calls = serve(monkeypatch, {1: page(1, 1, native) | bad_metadata})
    samples = prices.CompoundQuotes()
    ordinary, _ = prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_1X_YES")], compound_quotes=samples)
    assert calls == [{"fixture": 42}] and ordinary
    assert not samples and not samples.books and not samples.corner_batches
    report = json.loads(capsys.readouterr().err)
    assert report["inconsistent_pages_fixtures"] == 1 and not report["native_ids"]
    assert report["dc_btts_yes"]["complete_fixtures"] == report["corner_joint"]["complete_fixtures"] == 0


@pytest.mark.parametrize("conflict", [False, True])
def test_one_id_cannot_describe_incompatible_families_across_pages(monkeypatch, conflict):
    first = with_combo(DC_BTTS, "1X+Yes")
    second = (with_combo("Match Result/Total Corners (90 Minutes)", "Home/Under 9.5", book=2)
              if conflict else with_combo("DC/BTTS (Full Time)", "1X / Yes", book=2))
    second["bookmakers"][0]["bets"].append(dict(id=909, name="Corners 1X2/Total Corners (90 Minutes)",
                                              values=[dict(value="Away/Over 10.5", odd="1.80")]))
    serve(monkeypatch, {1: page(1, 2, first), 2: page(2, 2, second)})
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_1X_YES")], compound_quotes=samples)
    assert bool(samples.books) == (not conflict)
    assert [b[1] for b in samples.corner_batches[42]["books"]] == ["CORNERS_AWAY_OVER_10_5"]


def test_joint_inventory_separates_returned_from_usable_without_new_calls(monkeypatch, capsys):
    native = with_combo("Match Result/Total Corners (90 Minutes)", "Home/Under 9.5")
    native["bookmakers"][0]["bets"].extend([
        dict(id=909, name="Corners 1X2 & Total Corners", period="Full Time",
             values=[dict(value="Away/Over 10.5", odd="2.20", suspended=True)]),
        dict(id=910, name="Most Corners & Total Corners", values=[dict(value="Home/Over 10.5", odd="2.40")]),
        dict(id=911, name="Unknown Title", values=[dict(value="private label", odd="1.70")]),
    ])
    other = with_combo("Match Result & Total Corners (90 Minutes)", "Home/Under 9.5", book=2)
    calls = serve(monkeypatch, {1: page(1, 2, native), 2: page(2, 2, other)})
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW, compound_quotes=samples)
    assert calls == [{"fixture": 42}, {"fixture": 42, "page": 2}]
    log = capsys.readouterr().err
    assert "Unknown Title" not in log and "private label" not in log
    audit = json.loads(log)
    assert audit["native_ids"] == [8, 908, 909, 910, 911]
    assert audit["corner_joint"] == dict(complete_fixtures=1, unbound=0, unclear_title=1,
        GOALS=dict(observed=1, valid=1), CORNERS=dict(observed=1, valid=0))


def test_dc_audit_never_counts_partial_pages(monkeypatch, capsys):
    serve(monkeypatch, {1: page(1, 2, with_combo(DC_BTTS, "X2/Yes")), 2: {"errors": ["failed"]}})
    samples = prices.CompoundQuotes()
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_X2_YES")], compound_quotes=samples)
    report = json.loads(capsys.readouterr().err)
    assert report["native_ids"] == [] and report["corner_joint"]["complete_fixtures"] == 0
    audit = report["dc_btts_yes"]
    assert audit["complete_fixtures"] == 0 and not any(audit["X2"].values())
    assert not samples.books


@pytest.mark.parametrize("defect", ["future_update", "stale_update", "timestamp_conflict", "not_regulation"])
def test_prices_require_real_compatible_native_receipt_clocks(monkeypatch, defect):
    native = with_combo(BTTS, "Home & Yes")
    if defect == "future_update":
        native["update"] = (NOW + timedelta(seconds=1)).isoformat()
    elif defect == "stale_update":
        native["update"] = (NOW - timedelta(hours=24, seconds=1)).isoformat()
    elif defect == "timestamp_conflict":
        native["fixture"]["timestamp"] = 10
    elif defect == "not_regulation":
        native["bookmakers"][0]["bets"][1]["period"] = "first half"
    serve(monkeypatch, {1: page(1, 1, native)})
    supplemental = {}
    prices.fetch_football_consensus("secret", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_1_YES")], compound_quotes=supplemental)
    assert not supplemental


def test_recent_suspension_does_not_resurrect_earlier_offer_from_same_book(monkeypatch):
    old = with_combo(BTTS, "Home & Yes", updated=NOW - timedelta(hours=1))
    suspended = with_combo(BTTS, "Home & Yes", extra_value={"suspended": True})
    actual = with_combo(BTTS, "Home & Yes", odd="1.19", book=2)
    serve(monkeypatch, {1: page(1, 2, old, actual), 2: page(2, 2, suspended)})
    supplemental = {}
    row = compound("RESULT_BTTS_1_YES")
    prices.fetch_football_consensus("secret", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[row], compound_quotes=supplemental)
    assert supplemental[row["candidate_id"]]["odds"] == pytest.approx(1.19)
    assert supplemental[row["candidate_id"]]["observed_at"] == NOW.isoformat()


@pytest.mark.parametrize("defect", [None, "wrong_start", "wrong_teams", "wrong_event", "ambiguous_roles",
                                    "missing_anchor", "fake_price_target", "fake_model_target"])
def test_joining_scheduled_risk_price_only_rows_cannot_erase_or_fake_a_model_binding(monkeypatch, defect):
    anchor = candidate("BTTS_YES") | dict(home_team="Malmö", away_team="New Town FC")
    identifier = "price:candidate_" + 64 * "a"
    extra = dict(source="football_challenge", sport="Fussball", fixture_id=42, scheduled_start=START,
                 home_team="Malmo", away_team="New  Town FC", key=identifier, candidate_id=identifier,
                 event_identity=stable_event_key("football", "api-football", "42"), market_key="RESULT_AWAY",
                 status="PRICE_REQUIRED")
    rows = [anchor, extra]
    if defect == "wrong_start":
        extra["scheduled_start"] = "2030-01-01T16:02:00+00:00"
    elif defect == "wrong_teams":
        extra["home_team"], extra["away_team"] = extra["away_team"], extra["home_team"]
    elif defect == "wrong_event":
        extra["event_identity"] = stable_event_key("football", "api-football", "43")
    elif defect == "ambiguous_roles":
        extra["home_team_id"] = 999
    elif defect == "missing_anchor":
        rows.pop(0)
    elif defect == "fake_price_target":
        extra.update(key="arbitrary", candidate_id="arbitrary")
    elif defect == "fake_model_target":
        extra["probability"] = 0.8
    calls = serve(monkeypatch, {1: page(1, 1, with_combo(BTTS, "Home & Yes"))})
    supplemental = {}
    row = compound("RESULT_BTTS_1_YES")
    prices.fetch_football_consensus("secret", rows, now=NOW,
        compound_targets=[row], compound_quotes=supplemental)
    assert len(calls) == 1 and bool(supplemental) == (defect is None)


def test_combination_mapping_does_not_change_legacy_price_targets():
    assert prices.exact_market_target('RESULT_TOTAL_1X_UNDER_3_5') is None
    assert prices.exact_market_target('RESULT_BTTS_1_YES') is None


@pytest.mark.parametrize("defect", [
    None, "same_revision_duplicate", "not_requested", "no_frozen_anchor", "other_fixture",
    "conflicting_clock", "conflicting_roles", "conflicting_aliases", "wrong_risk_role",
    "wrong_risk_clock", "wrong_frozen_source", "fake_price_anchor", "wrong_native_role",
])
def test_scheduled_risk_only_request_reuses_frozen_model_binding_without_ordinary_changes(monkeypatch, defect):
    anchor = candidate("BTTS_YES") | dict(home_team="Malmö", away_team="New Town FC")
    anchors = [anchor]
    row_id = "price:candidate_" + 64 * "b"
    risk = dict(source="football_challenge", sport="Fussball", fixture_id=42, scheduled_start=START,
                home_team="Malmo", away_team="New  Town FC", key=row_id, candidate_id=row_id,
                event_identity=stable_event_key("football", "api-football", "42"), market_key="RESULT_HOME",
                status="PRICE_REQUIRED", selection="Home")
    requested = [risk]
    if defect == "same_revision_duplicate":
        anchors.append(anchor | dict(candidate_id="42:RESULT_DRAW", market_key="RESULT_DRAW",
                                     scheduled_start="2030-01-01T17:00:00+01:00"))
    elif defect == "not_requested":
        requested = []
    elif defect == "no_frozen_anchor":
        anchors = []
    elif defect == "other_fixture":
        anchors[0] = anchor | dict(fixture_id=43)
    elif defect == "conflicting_clock":
        anchors.append(anchor | dict(scheduled_start="2030-01-01T16:02:00+00:00"))
    elif defect == "conflicting_roles":
        anchors.append(anchor | dict(home_id=422, away_id=421))
    elif defect == "conflicting_aliases":
        anchors.append(anchor | dict(home_team_id=222))
    elif defect == "wrong_risk_role":
        risk.update(home_team="New Town FC", away_team="Malmö")
    elif defect == "wrong_risk_clock":
        risk.update(scheduled_start="2030-01-01T16:02:00+00:00")
    elif defect == "wrong_frozen_source":
        anchors[0] = anchor | dict(source="another_source")
    elif defect == "fake_price_anchor":
        anchors[0] = anchor | dict(key=row_id, candidate_id=row_id)
    native = with_combo("Results/Both Teams Score", "Home/Yes", odd="3.55", bet_id=24)
    native["bookmakers"][0]["bets"].append(
        dict(id=1, name="Match Winner", values=[dict(value="Home", odd="2.20")]))
    if defect == "wrong_native_role":
        native["teams"] = {"home": {"id": 422}, "away": {"id": 421}}

    calls = serve(monkeypatch, {1: page(1, 1, native)})
    before_diagnostics = {}
    before = prices.fetch_football_consensus("offline", requested, now=NOW, diagnostics=before_diagnostics)
    assert calls == ([{"fixture": 42}] if requested else [])
    if defect not in {"not_requested", "wrong_risk_clock", "wrong_native_role"}:
        assert set(before[0]) == {row_id} and not before[1]
    calls.clear()

    market = compound("RESULT_BTTS_1_YES")
    diagnostics, supplemental = {}, {}
    after = prices.fetch_football_consensus("offline", requested, now=NOW, diagnostics=diagnostics,
        compound_targets=[market], compound_quotes=supplemental, compound_model_anchors=anchors)
    assert calls == ([{"fixture": 42}] if requested else [])
    assert after == before
    assert diagnostics == before_diagnostics
    if defect in {None, "same_revision_duplicate"}:
        assert supplemental[market["candidate_id"]]["odds"] == 3.55
    else:
        assert not supplemental


@pytest.mark.parametrize("bet_id,heading,selection,key,odd", [
    (24, "Results/Both Teams Score", "Home/Yes", "RESULT_BTTS_1_YES", "3.20"),
    (24, "Results/Both Teams Score", "Draw/No", "RESULT_BTTS_X_NO", "6.25"),
    (24, "Results/Both Teams Score", "Away/No", "RESULT_BTTS_2_NO", "4.40"),
    (25, "Result/Total Goals", "Home/Over 2.5", "RESULT_TOTAL_1_OVER_2_5", "4.60"),
    (25, "Result/Total Goals", "Away/Under 3.5", "RESULT_TOTAL_2_UNDER_3_5", "3.50"),
    (25, "Result/Total Goals", "Draw/Under 2.5", "RESULT_TOTAL_X_UNDER_2_5", "4.80"),
])
def test_api_football_prematch_native_result_combinations(monkeypatch, bet_id, heading, selection, key, odd):
    row = compound(key)
    native = with_combo(heading, selection, odd=odd, bet_id=bet_id)
    calls = serve(monkeypatch, {1: page(1, 1, native)})
    supplemental = {}
    quotes, errors = prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[row], compound_quotes=supplemental)
    assert calls == [{"fixture": 42}] and len(quotes) == 1 and not errors
    assert supplemental[row["candidate_id"]]["odds"] == float(odd)


@pytest.mark.parametrize("bet_id,heading,selection,period", [
    (29, "Result / Both Teams To Score", "Home/Yes", None),
    (25, "Results/Both Teams Score", "Home/Yes", None),
    ("24", "Results/Both Teams Score", "Home/Yes", None),
    (24, "Results/Both Teams Score - First Half", "Home/Yes", None),
    (24, "Results/Both Teams Score", "Home/Yes", "first half"),
    (24, "Results/Both Teams Score", "Home/Yes", "extra time"),
    (24, "Results/Both Teams Score", "Home/Draw/Yes", None),
    (24, "Results/Both Teams Score", "Home or Yes", None),
    (24, "Results/Both Teams Score", "Away/Yes", None),
    (25, "Result/Total Goals", "Home/Over 2", None),
    (25, "Result/Total Goals", "Home/Over 2.25", None),
    (25, "Result/Total Goals", "Home/Under 2.5", None),
])
def test_native_slash_does_not_weaken_sporting_scope_or_selection(monkeypatch, bet_id, heading, selection, period):
    native = with_combo(heading, selection, bet_id=bet_id)
    if period is not None:
        native["bookmakers"][0]["bets"][1]["period"] = period
    serve(monkeypatch, {1: page(1, 1, native)})
    supplemental = {}
    prices.fetch_football_consensus("offline", [candidate("BTTS_YES")], now=NOW,
        compound_targets=[compound("RESULT_BTTS_1_YES"), compound("RESULT_TOTAL_1_OVER_2_5")],
        compound_quotes=supplemental)
    assert not supplemental
