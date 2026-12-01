from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest
import requests

import esports_prices as prices
from api_budget import APIBudgetExceeded, APIBudgetUnavailable
from market_consensus import (MarketConsensus, quote_matches_candidate, quote_below_publication_floor,
    wettfinder_reference_price_status, wettfinder_consensus)
from oddspapi_client import OddsPapiClient, MONTH_PROVIDER, DAY_PROVIDER

NOW = datetime(2030, 1, 15, 10, tzinfo=timezone.utc)
KEY = 'fixture-only-not-a-real-api-key'


def row(**changes):
    return dict(candidate_id='esports-123', key='esports-123', source='esports_shadow',
        sport='E-Sport', competition='CS2', fixture_source='pandascore', provider_event_id='123',
        competitor_a='Sparta eSports', competitor_b='Inox Division', selected_competitor='Sparta eSports',
        selection='Sieg Sparta eSports', market_key='H2H', probability=.61,
        scheduled_start=(NOW+timedelta(hours=6)).isoformat()) | changes


def event(*, sport=17, first=2.5, second=1.48):
    market, a, b = prices.MARKETS[sport]
    return dict(fixtureId='native123', sportId=sport, participant1Id=101, participant2Id=102,
        tournamentId=456, statusId=0, hasOdds=True, trueStartTime=None, trueEndTime=None,
        participant1Name='Sparta eSports', participant2Name='Inox Division',
        startTime=(NOW+timedelta(hours=6)).isoformat(), bookmakerOdds={slug:{
            'bookmakerIsActive': True, 'suspended': False, 'bookmakerFixtureId': 'book123',
            'markets': {str(market): {'marketActive': True, 'outcomes': {
                str(k): {'players': {'0': {'active': True, 'price': value,
                    'playerName': None, 'exchangeMeta': None, 'changedAt': NOW.isoformat()}}}
                for k, value in ((a,first),(b,second))}}}}
            for slug in prices.BOOKMAKERS})


def document(*events):
    return dict(schema='esports-prices-v1', fetched_at=NOW.isoformat(), events=list(events or [event()]))


def quote(r=None, e=None):
    return prices.load_cached_quote(r or row(), now=NOW, document=document(e or event()))


def test_exact_native_market_keeps_each_provider_clock_separate_from_retrieval():
    raw = event(first=2.0)
    home_change = (NOW - timedelta(minutes=7)).isoformat()
    away_change = (NOW - timedelta(hours=2)).isoformat()
    first_book = raw['bookmakerOdds']['pinnacle']['markets']['171']['outcomes']
    first_book['171']['players']['0']['changedAt'] = home_change
    first_book['172']['players']['0']['changedAt'] = away_change
    # Existing tolerant display may keep this point, but it is not causal proof.
    second_book = raw['bookmakerOdds']['1xbet']['markets']['171']['outcomes']
    second_book['172']['players']['0']['changedAt'] = (NOW + timedelta(seconds=30)).isoformat()
    q = MarketConsensus.from_dict(quote(e=raw).to_dict())
    parts = {p['bookmaker_id']: p for p in q.native_market_partitions}

    assert q.fetched_at == NOW.isoformat()
    assert [p.observed_at for p in q.points] == [NOW.isoformat(), NOW.isoformat()]
    assert parts['oddspapi:pinnacle']['provider_price_updates'] == {
        'Sparta eSports': home_change, 'Inox Division': away_change,
    }
    assert parts['oddspapi:1xbet']['provider_price_updates'] == {'Sparta eSports': NOW.isoformat()}


def test_unbound_provider_clock_is_ignored_without_changing_the_price():
    q = quote()
    payload = q.to_dict()
    part = payload['native_market_partitions'][0]
    part['provider_price_updates'] = {
        'Inox Division': '2030-01-15T09:55:00+00:00',
        'Sparta eSports': '2030-01-15T10:00:01+00:00',
        'Foreign': '2030-01-15T09:54:00+00:00',
    }

    parsed = MarketConsensus.from_dict(payload)

    assert parsed.best_odds == 2.50
    assert parsed.native_market_partitions[0]['provider_price_updates'] == {
        'Inox Division': '2030-01-15T09:55:00+00:00',
    }


@pytest.mark.parametrize('policy', ['gate', 'floor'])
def test_esports_evidence_records_provider_change_but_not_live_execution(tmp_path, monkeypatch, policy):
    import sqlite3
    import forecast_evidence as evidence

    monkeypatch.setenv('BETBOY_PRICE_POLICY', policy)
    monkeypatch.setattr(evidence, '_now', lambda: NOW)
    change = (NOW - timedelta(minutes=7)).isoformat()
    raw = event(first=2.0)
    raw['bookmakerOdds']['pinnacle']['markets']['171']['outcomes']['171']['players']['0']['changedAt'] = change
    r = row(event_identity='esports:pandascore:123', modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
            input_cutoff_at=(NOW-timedelta(minutes=10)).isoformat(), policy_version='selection-v1')
    doc = dict(generated_at=NOW.isoformat(), selection_policy_version='catalog-v1',
               model_candidates=[r | {'reference_quote': quote(r, raw).to_dict()}])
    db = tmp_path / 'evidence.db'

    saved = evidence.record_forecast_run(doc, db, 'esports-model-v1')

    assert not saved['quotes_rejected']
    with sqlite3.connect(db) as conn:
        stamp, fetch, executable, payload = conn.execute(
            'SELECT observed_at,fetched_at,executable,payload_json FROM forecast_quotes WHERE bookmaker_id=?',
            ('oddspapi:pinnacle',),
        ).fetchone()
        assert conn.execute('SELECT DISTINCT executable FROM forecast_quotes').fetchall() == [(0,)]
    assert (stamp, fetch, executable) == (NOW.isoformat(), NOW.isoformat(), 0)
    assert json.loads(payload)['provider_updated_at'] == change


def test_legacy_retrieval_only_execution_flags_do_not_count_in_quality_report(tmp_path, monkeypatch):
    import sqlite3
    import forecast_evidence as evidence

    monkeypatch.setattr(evidence, '_now', lambda: NOW)
    r = row(event_identity='esports:pandascore:123', modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
            input_cutoff_at=(NOW-timedelta(minutes=10)).isoformat(), policy_version='selection-v1')
    legacy = quote(r).to_dict()
    for part in legacy['native_market_partitions']:
        part.pop('provider_price_updates', None)
    doc = dict(generated_at=NOW.isoformat(), selection_policy_version='catalog-v1',
               model_candidates=[r | {'reference_quote': legacy}])
    db = tmp_path / 'evidence.db'
    evidence.record_forecast_run(doc, db, 'esports-model-v1')
    with sqlite3.connect(db) as conn:
        # Simulate the former floor writer classifying an OddsPapi sample as executable.
        values = list(conn.execute('SELECT * FROM forecast_quotes LIMIT 1').fetchone())
        old = json.loads(values[-1]) | {'executable': True, 'odds': 2.12}
        values[0], values[6], values[7], values[8] = evidence._hash(old), 2.12, 1, evidence._json(old)
        conn.execute('INSERT INTO forecast_quotes VALUES (?,?,?,?,?,?,?,?,?)', values)

    group, = evidence.build_quality_report(db, as_of=NOW)['groups']

    assert group['entry_quote_coverage'] == 1
    assert group['executable_entry_coverage'] == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute('SELECT COUNT(*) FROM forecast_quotes WHERE executable=1').fetchone() == (1,)


@pytest.mark.parametrize('change,status', [
    (None, 'retrieval_only'),
    ('2030-01-15T09:53:00+00:00', 'provider_clocked'),
    ('2030-01-15T08:00:00+00:00', 'stale'),
    ('2030-01-15T10:00:01+00:00', 'invalid'),
])
def test_published_esports_price_does_not_count_as_executed_return(change, status):
    from consumer_tip_performance import _published_quote

    native = dict(
        status='observed', odds=2.0, bookmaker_id='oddspapi:pinnacle',
        observed_at=NOW.isoformat(), fetched_at=NOW.isoformat(), source=prices.ESPORTS_PRICE_SOURCE,
        provider_event_id='native123', market_key='H2H', bet_name='Series Winner',
        selection='Sparta eSports', starts_at=(NOW+timedelta(hours=6)).isoformat(),
    )
    if change is not None:
        native['provider_updated_at'] = change
    tip = dict(sport='esports', market_key='H2H', selection='Sparta eSports',
               starts_at=native['starts_at'], quote=native)

    result, _odds = _published_quote(tip, NOW, NOW+timedelta(hours=6))

    assert result == status


def test_tip_receipt_copies_correct_book_and_selected_provider_clock():
    from consumer_tip_history import _quote as public_receipt

    raw = event(first=2.0)
    for book, changed in (('pinnacle', '2030-01-15T09:52:00+00:00'),
                          ('1xbet', '2030-01-15T09:58:00+00:00')):
        raw['bookmakerOdds'][book]['markets']['171']['outcomes']['171']['players']['0']['changedAt'] = changed
    r = row()
    receipt = public_receipt(r | {'reference_quote': quote(r, raw)}, r, NOW, NOW+timedelta(hours=6))

    assert receipt['bookmaker_id'] == 'oddspapi:pinnacle'
    assert receipt['observed_at'] == NOW.isoformat()
    assert receipt['provider_updated_at'] == '2030-01-15T09:52:00+00:00'


@pytest.mark.parametrize('change,kept', [
    (None, 0),
    ('2030-01-15T09:55:00+00:00', 0),
    ('2030-01-15T15:00:00+00:00', 2),
    ('2030-01-15T15:29:00+00:00', 2),
    ('2030-01-15T15:30:01+00:00', 0),
])
def test_esports_closing_needs_a_causal_provider_update_not_only_a_late_fetch(tmp_path, monkeypatch, change, kept):
    import forecast_evidence as evidence

    r = row(event_identity='esports:pandascore:123', modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
            input_cutoff_at=(NOW-timedelta(minutes=10)).isoformat(), policy_version='selection-v1')
    db = tmp_path / 'evidence.db'
    monkeypatch.setattr(evidence, '_now', lambda: NOW)
    frozen = evidence.record_forecast_run(dict(generated_at=NOW.isoformat(), selection_policy_version='catalog-v1',
                                          model_candidates=[r]), db, 'esports-model-v1')
    close = NOW + timedelta(hours=5, minutes=30)
    raw = event()
    for book in raw['bookmakerOdds'].values():
        book['markets']['171']['outcomes']['171']['players']['0']['changedAt'] = change or NOW.isoformat()
    cache = dict(schema='esports-prices-v1', fetched_at=close.isoformat(), events=[raw])
    q = prices.load_cached_quote(r, now=close, document=cache).to_dict()
    if change is None:
        for part in q['native_market_partitions']:
            part.pop('provider_price_updates', None)
    monkeypatch.setattr(evidence, '_now', lambda: close)

    assert evidence.append_quote_observation(frozen['forecast_ids'][0], q, kind='closing', db_path=db) == kept


def test_start_tolerance_for_display_is_not_evidence_of_exact_kickoff(tmp_path, monkeypatch):
    import forecast_evidence as evidence

    monkeypatch.setattr(evidence, '_now', lambda: NOW)
    raw = event()
    raw['startTime'] = (NOW + timedelta(hours=6, minutes=2)).isoformat()
    r = row(event_identity='esports:pandascore:123', modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
            input_cutoff_at=(NOW-timedelta(minutes=10)).isoformat(), policy_version='selection-v1')
    q = quote(r, raw)
    assert q is not None
    doc = dict(generated_at=NOW.isoformat(), selection_policy_version='catalog-v1',
               model_candidates=[r | {'reference_quote': q.to_dict()}])

    saved = evidence.record_forecast_run(doc, tmp_path / 'evidence.db', 'esports-model-v1')

    assert saved['recorded'] == 1
    assert len(saved['quotes_rejected']) == 1


@pytest.mark.parametrize('provider_age,expected', [(None, 0), (120, 0), (5, 1)])
def test_esports_no_vig_benchmark_needs_both_native_clocks(tmp_path, monkeypatch, provider_age, expected):
    import forecast_evidence as evidence
    from forecast_market_comparison import build_market_comparison
    from selection_performance import build_selection_performance_report

    r = row(event_identity='esports:pandascore:123', selection='Sparta eSports',
            competitor_a_id='505', competitor_b_id='506', modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
            input_cutoff_at=(NOW-timedelta(minutes=10)).isoformat(), policy_version='selection-v1')
    raw = event(first=2.0)
    for book in raw['bookmakerOdds'].values():
        other_stamp = NOW - timedelta(minutes=provider_age or 5)
        book['markets']['171']['outcomes']['172']['players']['0']['changedAt'] = other_stamp.isoformat()
    q = quote(r, raw).to_dict()
    if provider_age is None:
        for part in q['native_market_partitions']:
            part.pop('provider_price_updates', None)
    doc = dict(generated_at=NOW.isoformat(), selection_policy_version='catalog-v1',
               model_candidates=[r | {'reference_quote': q}])
    db = tmp_path / 'evidence.db'
    monkeypatch.setattr(evidence, '_now', lambda: NOW)
    evidence.record_forecast_run(doc, db, 'esports-model-v1')
    terminal = NOW + timedelta(days=1)
    monkeypatch.setattr(evidence, '_now', lambda: terminal)
    evidence.append_result('esports:pandascore:123', 'H2H', 'Sparta eSports', 'WIN',
        observed_at=terminal, provenance=dict(provider='pandascore', provider_event_id='123',
            source_record_id='fixture:123', payload_sha256='a'*64, settlement_rule='native-series-v1'), db_path=db)

    result = build_market_comparison(db, as_of=terminal)
    selections = build_selection_performance_report(db, from_day='2030-01-15', through_day='2030-01-15',
                                                    as_of=terminal)['selections']

    assert result['sport_coverage']['esports']['resolved_selections'] == 1
    assert result['sport_coverage']['esports']['matched_selections'] == expected
    selected, = selections
    assert selected['quote_status'] == ('retrieval_only' if provider_age is None else 'provider_clocked')
    assert selected['hypothetical_return_units'] is None
    if expected:
        import sqlite3
        with sqlite3.connect(db) as conn:
            # An otherwise admissible clock cannot be edited on a frozen receipt.
            conn.execute("DROP TRIGGER forecast_quotes_no_update")  # synthetic damaged archive only
            conn.execute("UPDATE forecast_quotes SET payload_json=json_set(payload_json, "
                         "'$.audit_mutation', 'not-in-the-original')")
        altered = build_market_comparison(db, as_of=terminal)
        assert altered['sport_coverage']['esports']['matched_selections'] == 0


@pytest.mark.parametrize('sport,game', [(16,'DOTA2'),(17,'CS2'),(18,'LoL'),(61,'Valorant')])
@pytest.mark.parametrize('policy,status', [('gate', 'OBSERVED'), ('floor', 'PLAYABLE')])
def test_exact_series_for_each_supported_game(sport, game, policy, status, monkeypatch):
    monkeypatch.setenv('BETBOY_PRICE_POLICY', policy)
    r = row(competition=game)
    q = quote(r, event(sport=sport))
    assert q.best_odds == 2.5 and q.bookmaker_count == 2
    assert q.event_discipline == sport and quote_matches_candidate(q, r)
    assert MarketConsensus.from_dict(q.to_dict()) == q
    assert wettfinder_consensus(q, now=NOW) is None
    assert wettfinder_reference_price_status(q, 1.5, candidate=r, now=NOW).code == status
    assert not q.is_fresh(NOW) and not q.is_wettfinder_fresh(NOW)


def test_reversed_native_order_prices_the_right_team():
    e = event(); e['participant1Name'],e['participant2Name'] = e['participant2Name'],e['participant1Name']
    assert quote(e=e).best_odds == 1.48
    assert quote(row(selected_competitor='Inox Division'), e).best_odds == 2.5


@pytest.mark.parametrize('changes', [dict(competition='LoL'), dict(competition='Unknown'),
    dict(market_key='MAP_WINNER'),dict(fixture_source='other'), dict(provider_event_id=''),
    dict(selected_competitor='Wrong'),dict(competitor_a='Sparta Academy'),
    dict(scheduled_start=(NOW+timedelta(hours=7)).isoformat())])
def test_wrong_game_market_identity_or_start_never_inherits(changes):
    assert quote(row(**changes)) is None


@pytest.mark.parametrize('field,value', [('statusId',1),('statusId',False),('hasOdds',False),
    ('trueStartTime',NOW.isoformat()),('participant1Id',True),('participant2Id',101),
    ('startTime',(NOW-timedelta(minutes=1)).isoformat())])
def test_not_live_or_malformed_event(field,value):
    e=event(); e[field]=value
    assert quote(e=e) is None


@pytest.mark.parametrize('change', ['map','three_way','inactive_book','suspended','inactive_market',
    'inactive_point','player','exchange','future_clock','invalid_other_price','missing_book_id','malformed'])
def test_invalid_exact_market_fails_closed(change):
    e=event()
    for book in e['bookmakerOdds'].values():
        m=book['markets']['171']; p=m['outcomes']['171']['players']['0']
        if change=='map': book['markets']={'172':m}
        if change=='three_way': m['outcomes']['999']=deepcopy(m['outcomes']['171'])
        if change=='inactive_book': book['bookmakerIsActive']=False
        if change=='suspended': book['suspended']=True
        if change=='inactive_market': m['marketActive']=False
        if change=='inactive_point': p['active']=False
        if change=='player': p['playerName']='Player'
        if change=='exchange': p['exchangeMeta']={'liquidity':100}
        if change=='future_clock': p['changedAt']=(NOW+timedelta(hours=1)).isoformat()
        if change=='invalid_other_price': m['outcomes']['172']['players']['0']['price']=1
        if change=='missing_book_id': book.pop('bookmakerFixtureId')
        if change=='malformed': m['outcomes']['171']['players']['0']=[]
    assert quote(e=e) is None


def test_duplicates_staleness_kickoff_and_bound_floor():
    r=row(); e=event(first=1.1999)
    q=quote(r,e)
    assert quote_below_publication_floor(q,candidate=r,now=NOW)
    assert not quote_below_publication_floor(quote(r,event(first=1.20)),candidate=r,now=NOW)
    assert prices.load_cached_quote(r,now=NOW,document=document(e,deepcopy(e))) is None
    for clock in (NOW+timedelta(hours=6),NOW+timedelta(days=2),NOW-timedelta(hours=1)):
        assert prices.load_cached_quote(r,now=clock,document=document(e)) is None
    assert not quote_matches_candidate(replace(q,origin_event_id='124'),r)
    assert not quote_matches_candidate(replace(q,event_discipline=18),r)
    assert not quote_matches_candidate(replace(q,event_discipline=True),r)


class Client:
    def __init__(self, e=None): self.calls=[];self.e=e or event();self.fail=False;self.duplicate=False
    def authorize(self): return {'limit':250,'used':0,'remaining':250}
    def ensure_refresh_budget(self, required_calls=3):
        if self.fail: raise APIBudgetExceeded('test')
    def get(self,endpoint,params):
        self.calls.append((endpoint,params))
        e=deepcopy(self.e)
        if endpoint=='fixtures': return [e]
        assert set(params)=={'tournamentIds','bookmaker','verbosity','language'}
        e['bookmakerOdds']={params['bookmaker']:e['bookmakerOdds'][params['bookmaker']]}
        return [e,e] if self.duplicate else [e]


def test_shared_bounded_refresh_and_read_only_reuse(tmp_path):
    p=tmp_path/'esports_quotes.json'; c=Client()
    result=prices.refresh_esports_prices(api_key=KEY,now=NOW,path=p,client=c)
    assert result=={'status':'complete','errors':[],'events':1}
    assert len(c.calls)==3 and p.stat().st_size < 5000
    rows=prices.attach_cached_esports_prices([row()],now=NOW,path=p)
    assert rows[0]['probability']==.61 and rows[0]['reference_quote']['best_odds']==2.5
    assert prices.load_cached_quote(row(candidate_id='new-model'),now=NOW,path=p).candidate_id=='new-model'
    assert prices.refresh_esports_prices(api_key=KEY,now=NOW+timedelta(minutes=30),path=p,client=c)['status']=='cached'
    assert len(c.calls)==3 and KEY not in p.read_text()


def test_native_five_tournament_limit_batches_without_dropping_disciplines(tmp_path):
    class BatchedClient(Client):
        def get(self,endpoint,params):
            self.calls.append((endpoint,params))
            all_events=[]
            for i in range(8):
                e=event(sport=(16,17,18,61)[i%4])
                e.update(tournamentId=500+i,fixtureId=f'event{i}')
                all_events.append(e)
            if endpoint=='fixtures': return all_events
            requested=list(map(int,params['tournamentIds'].split(',')))
            assert 1 <= len(requested) <= 5
            return [e for e in all_events if e['tournamentId'] in requested]
    p=tmp_path/'quotes.json'; c=BatchedClient()
    result=prices.refresh_esports_prices(api_key=KEY,now=NOW,path=p,client=c)
    assert result=={'status':'complete','errors':[],'events':8}
    assert len(c.calls)==5
    assert {e['sportId'] for e in json.loads(p.read_text())['events']}=={16,17,18,61}
    assert prices.refresh_esports_prices(api_key=KEY,now=NOW+timedelta(hours=12),path=p,client=c)['status']=='cached'
    assert len(c.calls)==5


def test_failed_budget_keeps_old_observation_without_new_timestamp(tmp_path):
    p=tmp_path/'esports_quotes.json'; c=Client()
    prices.refresh_esports_prices(api_key=KEY,now=NOW,path=p,client=c)
    c.fail=True
    result=prices.refresh_esports_prices(api_key=KEY,now=NOW+timedelta(hours=12),path=p,client=c)
    saved=json.loads(p.read_text())
    # Owner 25.10.2026 (Gesamtaudit D2): a spent budget defers the refresh; it is not a failure.
    assert result['status']=='budget_deferred' and result['budget_deferred']==['APIBudgetExceeded'] and result['errors']==[]
    assert saved['fetched_at']==NOW.isoformat() and len(c.calls)==3


@pytest.mark.parametrize('one_book_replies_empty', [False, True])
def test_budget_spent_after_discovery_never_erases_or_refreshes_old_prices(tmp_path, one_book_replies_empty):
    class MidRefreshBudget(Client):
        def get(self, endpoint, params):
            if endpoint == 'fixtures':
                return super().get(endpoint, params)
            self.calls.append((endpoint, params))
            if one_book_replies_empty and params['bookmaker'] == 'pinnacle':
                return []
            raise APIBudgetExceeded('test: lost budget after discovery')

    p = tmp_path / 'quotes.json'
    e = event()
    e['startTime'] = (NOW + timedelta(hours=22)).isoformat()
    prices.refresh_esports_prices(api_key=KEY, now=NOW, path=p, client=Client(e))
    original = json.loads(p.read_text())
    c = MidRefreshBudget(e)
    result = prices.refresh_esports_prices(api_key=KEY, now=NOW+timedelta(hours=12), path=p, client=c)
    saved = json.loads(p.read_text())

    assert result['status'] == 'budget_deferred' and result['errors'] == []
    assert result['events'] == 1 and len(c.calls) == 3
    assert saved['fetched_at'] == original['fetched_at']
    assert saved['events'] == original['events']


def test_duplicate_response_and_schedule_changes_remove_prices(tmp_path):
    p=tmp_path/'esports_quotes.json'; c=Client()
    c.e['startTime']=(NOW+timedelta(hours=22)).isoformat()
    prices.refresh_esports_prices(api_key=KEY,now=NOW,path=p,client=c)
    c.duplicate=True
    result=prices.refresh_esports_prices(api_key=KEY,now=NOW+timedelta(hours=12),path=p,client=c)
    assert result['status']=='partial' and result['events']==1  # keep old timestamp on wholly failed refresh
    assert json.loads(p.read_text())['fetched_at']==NOW.isoformat()
    c.duplicate=False;c.e['statusId']=3
    prices.refresh_esports_prices(api_key=KEY,now=NOW+timedelta(hours=14),path=p,client=c)
    assert not json.loads(p.read_text())['events']


def response(body, status=200):
    r=requests.Response();r.status_code=status
    r._content=json.dumps(body).encode();r._content_consumed=True
    return r


def account(**changes):
    return {'current_subscription_id':'sub','subscriptions':[dict(subscription_id='sub',
        is_active=True,auto_renew=False,price=None,request_limit=250,request_count=0)|changes]}


@pytest.fixture
def no_delay(monkeypatch):
    monkeypatch.setattr('oddspapi_client.time.sleep',lambda *_:None)


def test_shared_month_day_budget_and_free_account(tmp_path,no_delay):
    calls=[]
    def get(url,**kwargs):
        calls.append(url)
        assert kwargs['allow_redirects'] is False and kwargs['params']['apiKey']==KEY
        return response(account() if url.endswith('account') else [])
    c=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=get,now=NOW)
    assert c.authorize()['remaining']==250
    for _ in range(7): c.get('fixtures',{'from':'a','to':'b'})
    with pytest.raises(APIBudgetExceeded): c.get('fixtures',{})
    with pytest.raises(APIBudgetExceeded): c.ensure_refresh_budget()
    assert len(calls)==8
    other=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=get,now=NOW)
    other.authorize()
    with pytest.raises(APIBudgetExceeded): other.get('fixtures',{})
    assert other.month.snapshot(api_key=KEY,provider=MONTH_PROVIDER,now=NOW).remaining_estimate==243


@pytest.mark.parametrize('changes',[{'price':1},{'auto_renew':True},{'is_active':False},
    {'request_limit':500},{'request_count':-1},{'request_count':0.5},{'request_limit':True},{'price':False}])
def test_no_paid_or_malformed_plan(tmp_path,no_delay,changes):
    c=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=lambda *a,**k:response(account(**changes)),now=NOW)
    with pytest.raises(APIBudgetUnavailable): c.authorize()
    with pytest.raises(APIBudgetUnavailable): c.get('fixtures',{})


def test_month_account_reconciliation_never_increases_budget(tmp_path,no_delay):
    c=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=lambda *a,**k:response(account(request_count=224)),now=NOW)
    c.authorize()
    with pytest.raises(APIBudgetExceeded): c.ensure_refresh_budget()
    c.get_http=lambda *a,**k:response(account())
    c.authorize()
    assert c.month.snapshot(api_key=KEY,provider=MONTH_PROVIDER,now=NOW).remaining_estimate==26


def test_unknown_requests_and_secret_transport_errors(tmp_path,no_delay):
    def fail(*args,**kwargs): raise requests.ConnectionError('url?apiKey='+KEY)
    c=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=fail,now=NOW)
    with pytest.raises(APIBudgetUnavailable) as exc: c.authorize()
    assert KEY not in str(exc.value)
    for endpoint,params in [('account',{}),('../fixtures',{}),('fixtures',{'apiKey':'other'})]:
        with pytest.raises(APIBudgetUnavailable): c.get(endpoint,params)
    c.get_http=lambda *a,**k:response({},302)
    with pytest.raises(APIBudgetUnavailable): c.authorize()


def test_riskobet_series_price_does_not_price_a_map(tmp_path):
    from riskobet_domain import stable_event_key
    from riskobet_prices import load_shared_price_overlays
    key=stable_event_key('esports','pandascore','123')
    snap=SimpleNamespace(sport='esports',competition='CS2',event_key=key,team_sport_forecast=None,
        event_label='Sparta eSports vs Inox Division', starts_at=NOW+timedelta(hours=6),
        factors=(SimpleNamespace(factor_key='esports_match_id:123'),))
    def candidate(market):
        return SimpleNamespace(candidate_id=market,event_key=key,sport='esports',competition='CS2',
            market_key=market,selection_key='away',selection_label='Inox Division',starts_at=snap.starts_at,
            settlement_contract=f'riskobet-settlement-v1:esports:{market}:away')
    prices.refresh_esports_prices(api_key=KEY,now=NOW,path=tmp_path/'esports_quotes.json',client=Client())
    overlays=load_shared_price_overlays([candidate('series_winner'),candidate('at_least_one_map')],
        [snap],now=NOW,path=tmp_path/'wettfinder_latest.json')
    assert set(overlays)=={'series_winner'}
    assert overlays['series_winner'].observed_odds==1.48


def _price_worker_options(monkeypatch, tmp_path, *, now=NOW, production=False):
    """Isolate unrelated production services, leaving price code real."""
    import wettfinder_automation as automation
    from test_wettfinder_automation import _football_snapshot

    path = tmp_path / 'wettfinder_latest.json'
    if production:
        monkeypatch.setattr(automation, 'STATE_PATH', path)
    monkeypatch.setattr('forecast_evidence.record_forecast_run', lambda *_args, **_kwargs:
        dict(run_id=None, recorded=0, rejected=[], quotes_rejected=[]))
    monkeypatch.setattr('tip_publication.record_automatic_publication', lambda *_args, **_kwargs: {})
    monkeypatch.setattr('context_sources.football_appearances.refresh_football_appearances',
                        lambda *_args, **_kwargs: {'status': 'test_isolated', 'requested_count': 0})

    def forbidden(*_args, **_kwargs):
        raise AssertionError('No real provider transport is allowed in producer tests')

    monkeypatch.setattr(requests.sessions.Session, 'request', forbidden)
    return dict(now=now, state_path=path,
        football_scanner=lambda _day: _football_snapshot(now),
        football_quote_loader=lambda _rows: ({}, []),
        football_context_refresher=lambda *_args: {},
        tennis_loader=lambda **_kwargs: [], tennis_model_refresher=lambda **_kwargs: {},
        esports_settlement_runner=lambda *_args, **_kwargs: {},
        evidence_db_path=tmp_path/'test-evidence.db', evidence_settlement_runner=lambda **_kwargs: {})


def _worker_signal():
    from betting_math import BETTING_POLICY_VERSION
    from esports_shadow import ESPORTS_MODEL_VERSION
    from ev_signal_sources import ModelSignal
    r = row()
    return ModelSignal(**{k: v for k, v in r.items() if k in ModelSignal.__dataclass_fields__},
        label='CS2 winner', detail='Real model fixture', market='Match Winner',
        event_label='Sparta eSports vs Inox Division', probability_haircut=.1,
        evidence_stage='SHADOW', policy_version=f'{BETTING_POLICY_VERSION}:{ESPORTS_MODEL_VERSION}')


def test_worker_reuses_exact_cache_without_triggering_an_isolated_refresh(tmp_path):
    from config_loader import AppConfig
    from esports_shadow import ESPORTS_MODEL_VERSION
    from betting_math import BETTING_POLICY_VERSION
    from ev_signal_sources import ModelSignal, automated_wettfinder_forecasts
    from wettfinder_automation import run_wettfinder
    from test_wettfinder_automation import _football_snapshot
    r=row(); names=ModelSignal.__dataclass_fields__
    signal=ModelSignal(**{k:v for k,v in r.items() if k in names},label='CS2 winner',
        detail='Real model fixture',market='Match Winner',event_label='Sparta eSports vs Inox Division',
        probability_haircut=.1,evidence_stage='SHADOW',policy_version=f'{BETTING_POLICY_VERSION}:{ESPORTS_MODEL_VERSION}')
    prices.refresh_esports_prices(api_key=KEY,now=NOW,path=tmp_path/'esports_quotes.json',client=Client())
    path=tmp_path/'wettfinder_latest.json'
    output=run_wettfinder(now=NOW,state_path=path,config=AppConfig(oddspapi_key=KEY),
        football_scanner=lambda d:_football_snapshot(NOW),football_quote_loader=lambda rows:({},[]),
        tennis_loader=lambda **kw:[],esports_loader=lambda **kw:[signal],riskobet_enabled=False)
    assert output['sources']['esports']['reference_quote_count']==1
    assert output['sources']['esports']['price_provider_status']=='not_requested_for_isolated_run'
    assert output['sources']['esports']['price_checked_count']==0
    saved=[r for r in output['model_candidates'] if r['source']=='esports_shadow'][0]
    assert saved['probability']==.61 and saved['reference_quote']['best_odds']==2.5
    assert saved['evidence_stage']=='SHADOW'
    forecasts=automated_wettfinder_forecasts(path,now=NOW)
    selected=next(s for s in forecasts if s.sport=='E-Sport')
    assert selected.probability==.61 and selected.reference_quote['best_odds']==2.5
    from wettfinder_surface import build_wettfinder_card
    card=build_wettfinder_card(selected,now=NOW)
    assert card.model_probability==.61 and card.observed_odds is None


@pytest.mark.parametrize('mode', ['configured', 'missing_key', 'isolated', 'no_models'])
def test_worker_refreshes_esports_only_for_configured_production_models(monkeypatch, tmp_path, mode):
    from config_loader import AppConfig
    from wettfinder_automation import run_wettfinder

    client = Client()
    monkeypatch.setattr(prices, 'OddsPapiClient', lambda *_args, **_kwargs: client)
    options = _price_worker_options(monkeypatch, tmp_path, production=mode != 'isolated')
    signal = _worker_signal()
    before = signal.probability, signal.key, signal.evidence_stage
    output = run_wettfinder(**options, config=AppConfig(oddspapi_key=None if mode == 'missing_key' else KEY),
        esports_loader=lambda **_kwargs: [] if mode == 'no_models' else [signal], riskobet_enabled=False)
    state = output['sources']['esports']
    assert state['price_provider_status'] == {
        'configured': 'configured', 'missing_key': 'missing_api_key',
        'isolated': 'not_requested_for_isolated_run', 'no_models': 'configured'}[mode]
    # The shared producer has no per-native-model attempt ledger. Its actual
    # refresh summary and exact reference quotes must not masquerade as one.
    assert state['price_checked_count'] == 0
    if mode == 'configured':
        saved = next(r for r in output['model_candidates'] if r['source'] == 'esports_shadow')
        assert saved['reference_quote']['best_odds'] == 2.5
        assert saved['probability'] == .61 and saved['evidence_stage'] == 'SHADOW'
        assert output['bookmaker_data_used'] is True
        assert state['price_refresh']['status'] == 'complete'
        assert len(client.calls) == 3
        assert prices.load_cached_quote(row(), now=NOW, path=tmp_path/'esports_quotes.json').best_odds == 2.5
        options['now'] = NOW + timedelta(minutes=30)
        again = run_wettfinder(**options, config=AppConfig(oddspapi_key=KEY),
            esports_loader=lambda **_kwargs: [signal], riskobet_enabled=False)
        assert again['sources']['esports']['price_refresh']['status'] == 'cached'
        assert again['sources']['esports']['price_checked_count'] == 0
        assert len(client.calls) == 3
        assert [(r['key'], r['probability']) for r in again['model_candidates']] == [
            (r['key'], r['probability']) for r in output['model_candidates']]
    else:
        assert not client.calls
        assert not (tmp_path/'esports_quotes.json').exists()
    assert (signal.probability, signal.key, signal.evidence_stage) == before
    assert KEY not in json.dumps(output)


def test_config_key_loaded_without_affecting_other_credentials(monkeypatch,tmp_path):
    from config_loader import load_app_config
    monkeypatch.setenv('ODDSPAPI_KEY',KEY)
    assert load_app_config(config_path=tmp_path/'missing.ini').oddspapi_key==KEY


def test_two_native_events_do_not_share_one_named_price(tmp_path):
    p=tmp_path/'esports_quotes.json'
    prices.refresh_esports_prices(api_key=KEY,now=NOW,path=p,client=Client())
    result=prices.attach_cached_esports_prices([row(),row(provider_event_id='124',candidate_id='different')],now=NOW,path=p)
    assert all(r['reference_quote'] is None for r in result)


def test_missing_cache_keeps_an_existing_exact_observation(tmp_path):
    item = dict(row(), reference_quote=quote(e=event(first=1.12)).to_dict())
    original = deepcopy(item)
    result = prices.attach_cached_esports_prices([item], now=NOW, path=tmp_path/'missing.json')
    assert result[0]['reference_quote']['best_odds'] == 1.12
    assert item == original
    foreign = dict(item, provider_event_id='unrelated')
    assert prices.attach_cached_esports_prices([foreign], now=NOW, path=tmp_path/'missing.json')[0]['reference_quote'] is None


def test_oversized_response_is_rejected(tmp_path,no_delay,monkeypatch):
    monkeypatch.setattr('oddspapi_client.MAX_RESPONSE_BYTES',100)
    c=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=lambda *a,**k:response({'data':'x'*101}),now=NOW)
    with pytest.raises(APIBudgetUnavailable): c.authorize()


def test_parallel_clients_share_atomic_budget(tmp_path,no_delay):
    from concurrent.futures import ThreadPoolExecutor
    calls=[]
    # Production shares an existing WAL ledger. Keep first-file creation out
    # of this reservation race (SQLite WAL activation can fail closed there).
    OddsPapiClient(KEY,db_path=tmp_path/'api.db',now=NOW)
    def run(_):
        def get(url,**kw):
            if not url.endswith('account'): calls.append(url)
            return response(account() if url.endswith('account') else [])
        c=OddsPapiClient(KEY,db_path=tmp_path/'api.db',get=get,now=NOW)
        c.authorize()
        try: c.get('fixtures',{}); return True
        except APIBudgetExceeded: return False
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(run,range(12)))==7
    assert len(calls)==7


def test_unavailable_shared_ledger_never_sends_provider_request(tmp_path,no_delay):
    calls=[]
    with pytest.raises(APIBudgetUnavailable):
        OddsPapiClient(KEY,db_path=tmp_path,get=lambda *a,**k:calls.append(a),now=NOW)
    assert not calls


def test_legacy_quote_serialization_has_no_new_null_field():
    from test_team_sport_prices import row as team_row, game, odds, NOW as team_now
    from team_sport_prices import parse_game_quotes
    r=team_row()
    q=next(iter(parse_game_quotes(odds(),[r],game(),fetched_at=team_now).values()))
    assert 'event_discipline' not in q.to_dict()


@pytest.mark.parametrize('source',['esports_shadow','automated_wettfinder_forecast'])
def test_daily3_and_wettfinder_do_not_change_probability_for_quote(tmp_path,source):
    from ev_signal_sources import ModelSignal
    from wettfinder_surface import build_wettfinder_card, compose_wettfinder_catalog
    from daily3_selection import daily3_choices
    r=row(source=source);names=ModelSignal.__dataclass_fields__
    signal=ModelSignal(**{k:v for k,v in r.items() if k in names},label='CS2 winner',
        detail='Fixture',market='Match Winner',event_label='Sparta eSports vs Inox Division',
        probability_haircut=.1,evidence_stage='SHADOW',policy_version='test',context_complete=True)
    low=replace(signal,reference_quote=quote(e=event(first=1.19)).to_dict())
    allowed=replace(signal,reference_quote=quote(e=event(first=1.20)).to_dict())
    assert low.probability==allowed.probability==signal.probability
    low_catalog=compose_wettfinder_catalog([build_wettfinder_card(low,low.reference_quote,now=NOW)])
    allowed_catalog=compose_wettfinder_catalog([build_wettfinder_card(allowed,allowed.reference_quote,now=NOW)])
    assert not low_catalog.featured + low_catalog.additional
    assert [card.key for card in allowed_catalog.featured + allowed_catalog.additional] == [signal.key]
    # An observation does not release a SHADOW model or change Daily3 selection.
    assert daily3_choices([low],now=NOW) == daily3_choices([allowed],now=NOW)


@pytest.mark.parametrize('competition,accepted',[('CS2',True),('LoL',False),(None,False)])
def test_forecast_evidence_keeps_esports_discipline_without_execution_release(tmp_path,monkeypatch,competition,accepted):
    import sqlite3
    import forecast_evidence as evidence
    monkeypatch.setattr(evidence,'_now',lambda:NOW)
    r=row(competition=competition,event_identity='esports:pandascore:123',
        modeled_at=(NOW-timedelta(minutes=5)).isoformat(),
        input_cutoff_at=(NOW-timedelta(minutes=10)).isoformat(),
        policy_version='selection-v1',reference_quote=quote().to_dict())
    doc=dict(generated_at=NOW.isoformat(),selection_policy_version='catalog-v1',model_candidates=[r])
    db=tmp_path/'evidence.db'
    result=evidence.record_forecast_run(doc,db,'esports-model-v1')
    assert result['recorded']==1 and not result['rejected']
    assert bool(result['quotes_rejected']) is not accepted
    assert evidence.record_forecast_run(doc,db,'esports-model-v1')['run_id']==result['run_id']
    with sqlite3.connect(db) as conn:
        rows=conn.execute('SELECT executable FROM forecast_quotes').fetchall()
        assert rows==([(0,),(0,)] if accepted else [])
        if accepted:
            stored=json.loads(conn.execute('SELECT payload_json FROM forecast_rows').fetchone()[0])
            assert stored['quote_identity']['competition']=='CS2'


def test_non_esports_evidence_identity_is_unchanged():
    from forecast_evidence import _normalize_row,_IDENTITY_FIELDS
    from test_forecast_evidence import candidate,NOW as evidence_now
    r=candidate()
    normalized=_normalize_row(r,evidence_now,'model-v1','policy-v1')
    assert normalized['quote_identity']=={field:r.get(field) for field in _IDENTITY_FIELDS}
    assert 'competition' not in normalized['quote_identity']


def test_legacy_esports_evidence_identity_is_unchanged():
    from forecast_evidence import _normalize_row,_IDENTITY_FIELDS
    r=row(event_identity='esports:pandascore:123')
    r.pop('competition',None)
    normalized=_normalize_row(r,NOW,'model-v1','policy-v1')
    assert normalized['quote_identity']=={field:r.get(field) for field in _IDENTITY_FIELDS}
    assert 'competition' not in normalized['quote_identity']
