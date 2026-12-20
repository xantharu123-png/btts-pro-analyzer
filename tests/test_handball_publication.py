"""Handball availability must come from the same current, bound source."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from handball_pilot import run_europe
from scanners.api_handball import HANDBALL_LEAGUES, HandballGame, HandballMarket, HandballSourceError


NOW = datetime(2026, 11, 25, 7, tzinfo=timezone.utc)
LEAGUE_IDS = {'ES': 103, 'DE': 39, 'DK': 23, 'FR': 34, 'HU': 49}


class Feed:
    def __init__(self):
        self.price = (1.20, 7.0, 2.0)
        self.price_time = NOW - timedelta(minutes=10)
        self.fail_odds = False
        self.show_odds = True
        self.reschedule = False
        self.reschedule_hours = 1
        self.kickoff = NOW + timedelta(hours=31)

    def league_games(self, profile, season):
        league_id = LEAGUE_IDS[profile.code]
        game = HandballGame(100, league_id, season, self.kickoff, 1, 2,
                            f'Home {profile.code}', f'Away {profile.code}', 'NS', None, None)
        if self.reschedule:
            game = replace(game, starts_at=self.kickoff + timedelta(hours=self.reschedule_hours))
        history = [
            replace(game, game_id=i+1, starts_at=NOW-timedelta(days=81-i),
                    home_id=1+(i%2), away_id=2-(i%2), status='FT', home_score=33, away_score=23)
            for i in range(64)
        ]
        return history + [game]

    def league_prices(self, profile, season, *, now):
        if self.fail_odds:
            raise HandballSourceError('api_http_error')
        if not self.show_odds:
            return {}
        return {100: HandballMarket(self.price_time, {'Book': self.price})}


def test_attack_and_defence_are_frozen_before_prices_and_bound_to_original(tmp_path, monkeypatch):
    from handball_publication import read_handball_model_selections
    from wettfinder_surface import build_handball_wettfinder_card

    class Season(Feed):
        change = 1

        def league_games(self, profile, season):
            match = super().league_games(profile, season)[-1]
            pairs = [(h, a) for h in range(1, 5) for a in range(1, 5) if h != a] * 4
            return [replace(match, game_id=i+1, starts_at=NOW-timedelta(days=60-i),
                            home_id=h, away_id=a, status='FT',
                            home_score=33+self.change*(h == 1 or a == 1)*6,
                            away_score=30+self.change*(h == 1 or a == 1)*6)
                    for i, (h, a) in enumerate(pairs)] + [match]

    feed = Season()
    feed.fail_odds = True
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    original = read_handball_model_selections(now=NOW, directory=tmp_path)
    assert len(original) == 5
    for pick in original:
        basis = build_handball_wettfinder_card(pick).analysis_basis
        assert f'Angriff: {pick.home}' in basis
        assert f'Abwehr: {pick.away}' in basis
    feed.change = -1
    run_europe(feed, directory=tmp_path, clock=lambda: NOW + timedelta(hours=1))
    later = read_handball_model_selections(now=NOW + timedelta(hours=1), directory=tmp_path)
    assert later == original
    path = tmp_path / 'handball_pilot_2026.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['forecasts']['100']['strength_split']['attack'] = 42.
    path.write_text(json.dumps(data), encoding='utf-8')
    assert len(read_handball_model_selections(now=NOW, directory=tmp_path)) == 4


class RetryFeed(Feed):
    def __init__(self):
        super().__init__()
        self.show_odds = False
        self.kickoff = NOW + timedelta(hours=10)
        self.targeted_calls = []
        self.result = None

    def league_prices_with_diagnostics(self, profile, season, *, now):
        markets = self.league_prices(profile, season, now=now)
        return markets, {} if markets else {100: 'incomplete_1x2'}

    def confirm_price_game(self, profile, *, game_id, now, **identity):
        self.targeted_calls.append(('fixture', profile.code, game_id))
        if isinstance(self.result, HandballSourceError):
            raise self.result
        if self.result:
            return None, self.result
        game = self.league_games(profile, identity['season'])[-1]
        assert (game.league_id, game.home_id, game.away_id, game.starts_at) == (
            identity['league_id'], identity['home_id'], identity['away_id'], identity['starts_at'])
        return game, None

    def price_with_diagnostic(self, game, *, now):
        self.targeted_calls.append(('odds', game.league_id, game.game_id))
        return HandballMarket(now, {'Book': self.price}), None


def test_regular_retry_publishes_only_exact_saved_games_and_caps_attempts(tmp_path, monkeypatch):
    from handball_pilot import refresh_europe_prices, read_europe_report
    from handball_publication import read_handball_selections

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = RetryFeed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    assert read_europe_report(directory=tmp_path, now=NOW)['leagues']['DE']['price_cases'] == {'100': 'incomplete_1x2'}
    assert read_handball_selections(now=NOW, directory=tmp_path) == ()
    refresh_at = NOW + timedelta(hours=3)
    report = refresh_europe_prices(feed, directory=tmp_path, clock=lambda: refresh_at)
    assert report['published'] == report['attempted'] == 2
    assert [call[0] for call in feed.targeted_calls] == ['fixture', 'odds', 'fixture', 'odds']
    picks = read_handball_selections(now=refresh_at, directory=tmp_path)
    assert len(picks) == 2
    assert all(pick.side == 'home' for pick in picks)
    assert refresh_europe_prices(feed, directory=tmp_path, clock=lambda: feed.kickoff)['attempted'] == 0


def test_regular_retry_preserves_first_odds_and_never_reuses_a_revised_fixture(tmp_path, monkeypatch):
    from handball_pilot import refresh_europe_prices, run_pilot
    from handball_publication import read_handball_model_selections, read_handball_selections

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = RetryFeed()
    feed.kickoff = NOW + timedelta(hours=31)
    feed.show_odds = True
    path = tmp_path / 'handball_pilot_2026.json'
    profile = next(p for p in HANDBALL_LEAGUES if p.code == 'DE')
    run_pilot(feed, league=profile, path=path, clock=lambda: NOW)
    first = json.loads(path.read_text(encoding='utf-8'))['forecasts']['100']
    feed.show_odds = False
    day2 = NOW + timedelta(days=1)
    run_pilot(feed, league=profile, path=path, clock=lambda: day2)
    assert len(read_handball_model_selections(now=day2, directory=tmp_path)) == 1
    feed.result = 'fixture_identity_mismatch'
    result = refresh_europe_prices(feed, directory=tmp_path, clock=lambda: day2 + timedelta(hours=3))
    assert result['attempted'] == 1 and result['published'] == 0
    assert feed.targeted_calls == [('fixture', 'DE', 100)]
    assert refresh_europe_prices(feed, directory=tmp_path, clock=lambda: day2 + timedelta(hours=6))['attempted'] == 0
    assert read_handball_selections(now=day2 + timedelta(hours=3), directory=tmp_path) == ()
    assert read_handball_model_selections(now=day2 + timedelta(hours=3), directory=tmp_path) == ()
    assert json.loads(path.read_text(encoding='utf-8'))['forecasts']['100'] == first


def test_regular_retry_rejects_below_floor_without_reordering_or_retrying(tmp_path, monkeypatch):
    from handball_pilot import refresh_europe_prices, run_pilot
    from handball_publication import read_handball_model_selections, read_handball_selections

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = RetryFeed()
    feed.price = (1.19, 7., 2.)
    path = tmp_path / 'handball_pilot_2026.json'
    profile = next(p for p in HANDBALL_LEAGUES if p.code == 'DE')
    run_pilot(feed, league=profile, path=path, clock=lambda: NOW)
    at = NOW + timedelta(hours=3)
    report = refresh_europe_prices(feed, directory=tmp_path, clock=lambda: at)
    assert report['attempted'] == 1 and report['published'] == 0
    assert report['diagnostics'] == {'below_floor': 1}
    assert read_handball_selections(now=at, directory=tmp_path) == ()
    assert len(read_handball_model_selections(now=at, directory=tmp_path)) == 1
    assert refresh_europe_prices(feed, directory=tmp_path, clock=lambda: at + timedelta(hours=3))['attempted'] == 0


def test_regular_retry_isolates_malformed_league_and_does_not_cool_down_local_deferral(tmp_path):
    from handball_pilot import refresh_europe_prices

    feed = RetryFeed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    broken = tmp_path / 'handball_pilot_2026.json'
    saved = json.loads(broken.read_text(encoding='utf-8'))
    saved['publication'] = None
    broken.write_text(json.dumps(saved), encoding='utf-8')
    feed.result = HandballSourceError('api_rate_limit_deferred')
    at = NOW + timedelta(hours=3)
    result = refresh_europe_prices(feed, directory=tmp_path, clock=lambda: at)
    assert result['attempted'] == 0 and result['deferred'] == 4
    assert result['diagnostics'] == {'local_state_invalid': 1, 'api_rate_limit_deferred': 1}
    feed.result = None
    result = refresh_europe_prices(feed, directory=tmp_path, clock=lambda: at + timedelta(minutes=1))
    assert result['published'] == 2 and result['diagnostics'] == {'local_state_invalid': 1}


def test_current_handball_1x2_receipt_publishes_all_five_in_one_existing_pass(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    run_europe(Feed(), directory=tmp_path, clock=lambda: NOW)
    data = json.loads((tmp_path/'handball_pilot_2026.json').read_text(encoding='utf-8'))
    assert data['version'] == 3, 'Private v2 observations are not a public receipt'
    from handball_publication import read_handball_selections

    picks = read_handball_selections(now=NOW, directory=tmp_path)
    assert len(picks) == 5
    assert len({pick.event_id for pick in picks}) == 5
    assert {pick.league for pick in picks} == {profile.name for profile in HANDBALL_LEAGUES}
    assert {pick.home for pick in picks} == {'Home '+code for code in LEAGUE_IDS}
    assert all(pick.side == 'home' and .7 < pick.probability < 1 for pick in picks)
    assert picks[0].expires_at == NOW + timedelta(hours=31)


@pytest.mark.parametrize('offer', ['missing', 'below_floor', 'failed'])
def test_model_cards_are_bound_before_pricing_and_survive_missing_or_unusable_offer(tmp_path, monkeypatch, offer):
    from handball_publication import read_handball_model_selections, read_handball_selections

    class AssertFrozen(Feed):
        def league_prices(self, profile, season, *, now):
            model = [p for p in read_handball_model_selections(now=now, directory=tmp_path)
                     if p.league == profile.name]
            assert len(model) == 1
            assert model[0].fixture == (LEAGUE_IDS[profile.code], season, 1, 2, self.kickoff.isoformat())
            assert model[0].decided_at == now
            assert model[0].outcome_probabilities[0] == model[0].probability
            assert sum(model[0].outcome_probabilities) == pytest.approx(1.)
            return super().league_prices(profile, season, now=now)

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = AssertFrozen()
    feed.show_odds = offer != 'missing'
    feed.fail_odds = offer == 'failed'
    feed.price = (1.19, 7., 2.)
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    assert len(read_handball_model_selections(now=NOW, directory=tmp_path)) == 5
    assert read_handball_selections(now=NOW, directory=tmp_path) == ()
    almost_kickoff = feed.kickoff - timedelta(microseconds=1)
    assert {pick.expires_at for pick in read_handball_model_selections(now=almost_kickoff, directory=tmp_path)} == {feed.kickoff}
    assert read_handball_model_selections(now=feed.kickoff, directory=tmp_path) == ()


def test_model_reader_does_not_infer_names_or_require_live_price_from_legacy_snapshot(tmp_path, monkeypatch):
    from handball_publication import read_handball_model_selections, read_handball_selections

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = Feed()
    feed.price_time = NOW - timedelta(hours=35)
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    for path in tmp_path.glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        del data['model_publication']
        if path.name == 'handball_pilot_2026.json':
            data['publication']['rows'] = {}  # Legacy forecast names never persisted.
        path.write_text(json.dumps(data), encoding='utf-8')
    at = NOW + timedelta(hours=2)
    assert read_handball_selections(now=at, directory=tmp_path) == ()
    assert {p.home for p in read_handball_model_selections(now=at, directory=tmp_path)} == {
        'Home DK', 'Home ES', 'Home FR', 'Home HU',
    }


def test_corrupt_model_schedule_cannot_fall_back_to_price_or_cross_team_binding(tmp_path, monkeypatch):
    from handball_pilot import read_europe_report
    from handball_publication import read_handball_model_selections, read_handball_selections

    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    run_europe(Feed(), directory=tmp_path, clock=lambda: NOW)
    path = tmp_path / 'handball_pilot_2026.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['model_publication']['rows']['100']['fixture'][2:4] = [2, 1]
    path.write_text(json.dumps(data), encoding='utf-8')
    assert {p.home for p in read_handball_model_selections(now=NOW, directory=tmp_path)} == {
        'Home DK', 'Home ES', 'Home FR', 'Home HU',
    }
    assert len(read_handball_selections(now=NOW, directory=tmp_path)) == 5
    assert read_europe_report(directory=tmp_path, now=NOW)['leagues']['DE']['status'] == 'local_state_invalid'


@pytest.mark.parametrize('case', ['price_missing', 'old', 'too_low'])
def test_no_display_without_new_exact_current_eligible_market(tmp_path, monkeypatch, case):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    from handball_publication import read_handball_selections

    feed = Feed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    assert len(read_handball_selections(now=NOW, directory=tmp_path)) == 5
    nxt = NOW + timedelta(days=1)
    feed.price_time = nxt - timedelta(minutes=10)
    if case == 'price_missing':
        feed.show_odds = False
    if case == 'old':
        feed.price_time = nxt - timedelta(hours=37)
    if case == 'too_low':
        feed.price = (1.19, 2.7, 2.1)  # no replacement with the next-best side
    run_europe(feed, directory=tmp_path, clock=lambda: nxt)
    assert read_handball_selections(now=nxt, directory=tmp_path) == ()
    data = json.loads((tmp_path/'handball_pilot_2026.json').read_text(encoding='utf-8'))
    assert data['forecasts']['100']['odds'] == {'Book': [1.20, 7.0, 2.0]}


def test_rescheduled_game_gets_new_forecast_without_rewriting_original(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    from handball_publication import read_handball_model_selections, read_handball_selections

    feed = Feed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    path = tmp_path/'handball_pilot_2026.json'
    first = json.loads(path.read_text(encoding='utf-8'))['forecasts']['100']
    next_day = NOW + timedelta(days=1)
    feed.reschedule = True
    feed.price_time = next_day
    feed.price = (1.32, 5., 2.2)
    result = run_europe(feed, directory=tmp_path, clock=lambda: next_day)

    picks = read_handball_selections(now=next_day, directory=tmp_path)
    assert len(picks) == 5  # all five have fresh prices for the new appointment
    assert all(pick.starts_at == feed.kickoff + timedelta(hours=1) for pick in picks)
    models = read_handball_model_selections(now=next_day, directory=tmp_path)
    assert len(models) == 5 and all(pick.decided_at == next_day and pick.starts_at == picks[0].starts_at for pick in models)
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['fixture_revisions']['history']['100'] == [first]
    assert data['forecasts']['100']['decided_at'] == next_day.isoformat()
    assert data['forecasts']['100']['odds'] == {'Book': [1.32, 5., 2.2]}
    assert result['leagues']['DE']['changed_fixture'] == 1


def test_revision_refuses_cached_game_id_quote_from_before_observed_schedule_change(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    from handball_publication import read_handball_selections

    feed = Feed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    next_day = NOW + timedelta(days=1)
    feed.reschedule = True
    feed.price_time = next_day - timedelta(minutes=10)
    result = run_europe(feed, directory=tmp_path, clock=lambda: next_day)
    assert result['leagues']['DE']['modelled'] == 1
    assert result['leagues']['DE']['newly_priced'] == 0
    assert read_handball_selections(now=next_day, directory=tmp_path) == ()


def test_confirmed_revision_survives_before_new_kickoff_enters_model_window(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    from handball_publication import read_handball_selections

    feed = Feed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    confirmed_at = NOW + timedelta(days=1)
    feed.reschedule = True
    feed.reschedule_hours = 30
    early = run_europe(feed, directory=tmp_path, clock=lambda: confirmed_at)
    assert early['leagues']['DE']['modelled'] == 0  # New start is 37h away.

    decided_at = confirmed_at + timedelta(days=1)
    feed.price_time = decided_at - timedelta(minutes=5)
    final = run_europe(feed, directory=tmp_path, clock=lambda: decided_at)
    assert final['leagues']['DE']['newly_priced'] == 1
    current = json.loads((tmp_path/'handball_pilot_2026.json').read_text(encoding='utf-8'))['forecasts']['100']
    assert current['revision_confirmed_at'] == confirmed_at.isoformat()
    assert len(read_handball_selections(now=decided_at, directory=tmp_path)) == 5


def test_handball_does_not_archive_price_already_expired_when_received(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')

    feed = Feed()
    feed.price_time = NOW - timedelta(hours=36)
    schedule = iter((NOW, NOW, NOW, NOW, NOW + timedelta(seconds=2)))
    from handball_pilot import run_pilot

    path = tmp_path/'handball_pilot_2026.json'
    profile = next(league for league in HANDBALL_LEAGUES if league.code == 'DE')
    report = run_pilot(feed, path=path, league=profile, clock=lambda: next(schedule))
    forecast = json.loads(path.read_text(encoding='utf-8'))['forecasts']['100']
    assert report['quote_fixtures'] == report['priced'] == 0
    assert 'odds' not in forecast


def test_handball_reader_fail_closed_per_file_and_at_kickoff(tmp_path, monkeypatch):
    from handball_publication import read_handball_selections

    assert read_handball_selections(now=NOW, directory=tmp_path/'does-not-exist') == ()
    assert not (tmp_path/'does-not-exist').exists()
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    feed = Feed()
    run_europe(feed, directory=tmp_path, clock=lambda: NOW)
    germany = tmp_path/'handball_pilot_2026.json'
    older = json.loads(germany.read_text(encoding='utf-8'))
    older.update(version=2)
    germany.write_text(json.dumps(older), encoding='utf-8')
    (tmp_path/'handball_pilot_dk_2026.json').write_text('{truncated', encoding='utf-8')
    picks = read_handball_selections(now=NOW, directory=tmp_path)
    assert {pick.home for pick in picks} == {'Home ES', 'Home FR', 'Home HU'}
    assert read_handball_selections(now=feed.kickoff, directory=tmp_path) == ()
    monkeypatch.delenv('BETBOY_HANDBALL_PILOT')
    assert read_handball_selections(now=NOW, directory=tmp_path) == ()


@pytest.mark.parametrize('original', [
    b'{incomplete',
    b'{"version": 3, "forecasts": {"100": {}}, "run": {}}',
    b'{"version": 3, "forecasts": {}, "run": {"day":"2026-11-25", "status":[]}}',
    b'{"version": 3, "forecasts": {}, "run": {"diagnostics": {"test": NaN}}}',
])
def test_corrupt_league_state_is_not_overwritten_or_allowed_to_block_other_leagues(tmp_path, original):
    path = tmp_path/'handball_pilot_2026.json'
    path.write_bytes(original)
    report = run_europe(Feed(), directory=tmp_path, clock=lambda: NOW)

    assert report['status'] == 'partial'
    assert report['leagues']['DE']['status'] == 'local_state_invalid'
    assert all(report['leagues'][code]['newly_priced'] == 1 for code in ('ES', 'DK', 'FR', 'HU'))
    assert path.read_bytes() == original


def test_broken_price_or_noncanonical_key_cannot_crash_or_duplicate_games(tmp_path, monkeypatch):
    monkeypatch.setenv('BETBOY_HANDBALL_PILOT', '1')
    from handball_publication import read_handball_selections

    run_europe(Feed(), directory=tmp_path, clock=lambda: NOW)
    germany = tmp_path/'handball_pilot_2026.json'
    data = json.loads(germany.read_text(encoding='utf-8'))
    rows = data['publication']['rows']
    rows['0100'] = {**rows['100']}
    data['forecasts']['0100'] = {**data['forecasts']['100']}
    germany.write_text(json.dumps(data), encoding='utf-8')
    assert sum(pick.home == 'Home DE' for pick in read_handball_selections(now=NOW, directory=tmp_path)) == 1
    rows['100']['median'] = 10**400
    germany.write_text(json.dumps(data), encoding='utf-8')
    picks = read_handball_selections(now=NOW, directory=tmp_path)
    assert {pick.home for pick in picks} == {'Home ES', 'Home DK', 'Home FR', 'Home HU'}
