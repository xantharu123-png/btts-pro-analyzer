"""Alternative pre-match markets. Closed inputs from the regular model run only.

No polling, bet publication, new lead, sort by price or reuse of parent prices.
"""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
import re

from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS
from tip_display_order import _clock


@dataclass(frozen=True)
class Pick:
    key: str
    family: str
    title: str
    probability: float
    priced: bool = False
    detail: str = ""


@dataclass(frozen=True)
class Game:
    sport: str
    event: str
    start: datetime
    home: str
    away: str
    basis: str
    picks: tuple[Pick, ...]
    revision: str
    football_ids: tuple[int, int, int] | None = None


def check_offer(text: str, probability: float) -> str:
    """One decimal price for this exact selection, after projection. No portfolio action."""
    raw = text.strip()
    if not raw:
        return 'absent'
    if not re.fullmatch(r'[0-9]{1,5}(?:[.,][0-9]{1,3})?', raw):
        return 'invalid'
    odds = Decimal(raw.replace(',', '.'))
    if odds <= 1:
        return 'invalid'
    if odds < Decimal(str(MINIMUM_RECOMMENDED_DECIMAL_ODDS)):
        return 'floor'
    gross = odds * Decimal(str(probability))
    return 'even' if gross == 1 else 'above' if gross > 1 else 'below'


def _picks(values, home, away, length=None):
    labels = {
        'SHOTS_DRAW': ('Schussmehrheit', 'Beide Teams geben gleich viele Schüsse ab'),
        'RACE2_NONE': ('Torrennen', 'Keines der Teams erreicht zwei Tore'),
        'BOTH_DOUBLE_FAULTS_2': ('Doppelfehler', 'Beide Spieler machen jeweils mindestens zwei Doppelfehler'),
    }
    for side, name in (('HOME', home), ('AWAY', away)):
        labels.update({
            f'SHOTS_{side}': ('Schussmehrheit', f'{name} gibt mehr Schüsse ab'),
            f'HALF_WIN_{side}': ('Halbzeitgewinn', f'{name} gewinnt mindestens eine Halbzeit'),
            f'RACE2_{side}': ('Torrennen', f'{name} erzielt zuerst zwei Tore'),
            f'STREAK2_{side}': ('Torserie', f'{name} erzielt mindestens zwei Tore in Folge'),
            f'{side}_30': ('Teamtore', f'{name} erzielt mindestens 30 Tore'),
            f'{side}_33': ('Teamtore', f'{name} erzielt mindestens 33 Tore'),
            f'SET_STREAK2_{side}': ('Satzserie', f'{name} gewinnt mindestens zwei Sätze in Folge'),
            f'WIN_DROP_SET_{side}': ('Sieg mit Satzverlust', f'{name} gewinnt 3:1 oder 3:2'),
            f'MAP_PLUS_1_5_{side}': ('Map-Handicap', f'{name} +1,5 Maps · mindestens '
                                    + ('eine Map' if length == 3 else 'zwei Maps')),
            f'MAP_PLUS_2_5_{side}': ('Map-Handicap', f'{name} +2,5 Maps · mindestens eine Map'),
        })
    return tuple(Pick(k, *labels[k], v) for k, v in sorted(values.items(), key=lambda item: (-item[1], item[0])))


def _signals(signals, now):
    import special_football
    import special_sets
    import special_team

    grouped = defaultdict(list)
    for s in signals:
        if s.source != 'automated_wettfinder_forecast' or s.sport not in ('Fußball', 'E-Sport', 'Tennis'):
            continue
        event = s.fixture_id if s.sport == 'Fußball' else s.key
        if type(event) in (int, str) and event:
            grouped[s.sport, event].append(s)
    for (sport, event), group in grouped.items():
        s = group[0]
        start = _clock(s.scheduled_start)
        decision = _clock(s.modeled_at)
        if start is None or decision is None or not decision <= now < start:
            continue
        ids = length = None
        if sport == 'Fußball':
            if any(x.model_scope != 'same_competition' or (x.home_team, x.away_team) != (s.home_team, s.away_team)
                   for x in group):
                continue
            home, away = s.home_team, s.away_team
            ids = (s.fixture_id, s.home_team_id, s.away_team_id)
            values = special_football.projections([dict(
                source='football_challenge', sport=x.sport, event_identity=f'football:{x.fixture_id}',
                fixture_id=x.fixture_id, home_id=x.home_team_id, away_id=x.away_team_id,
                market_key=x.market_key, probability=x.probability, model_version=x.model_version,
                modeled_at=x.modeled_at, input_cutoff_at=x.input_cutoff_at, scheduled_start=x.scheduled_start
            ) for x in group])
            basis = ('Aus dem Torprofil beider Teams und früheren Spielverläufen. '
                     'Reguläre Spielzeit inklusive Nachspielzeit.')
        else:
            if len(group) != 1:
                continue
            home, away = s.competitor_a, s.competitor_b
            rows = [{k: v for k, v in vars(s).items() if not any(t in k for t in ('odds', 'price', 'quote'))}]
            if sport == 'E-Sport':
                values = special_team.esports(rows, now=now)
                if not values:
                    continue
                length = s.context_evidence['series_type']
                basis = (f'Best of {length}. Aus der Serienstärke beider Teams, mit gleicher Chance pro Map. '
                         'Die konkrete Mapwahl ist nicht berücksichtigt.')
            else:
                values = special_sets.tennis(rows)
                basis = ('ATP, Best of 3. Doppelfehler beider Spieler aus dem Vorjahr, nach Belag gewichtet. '
                         'Es zählen mindestens zwei pro Spieler, nicht zwei insgesamt.')
        if (values and all(isinstance(x, str) and x.strip() for x in (home, away))
                and home.strip().casefold() != away.strip().casefold()):
            revision = (s.model_version, decision, length, ids or (s.competitor_a_id, s.competitor_b_id))
            yield Game(sport, str(event), start, home, away, basis, _picks(values, home, away, length),
                       repr(revision), ids)


def _other_games(handball, volleyball, now):
    import special_team
    import special_sets

    for s in handball:
        values = special_team.handball([vars(s)], now=now)
        if values:
            basis = (f'Reguläre Spielzeit · {s.league}. Erwartete Tore: {s.home} {s.line_fit.home:.1f} und '
                     f'{s.away} {s.line_fit.away:.1f}. 30+ entspricht über 29,5, 33+ über 32,5.')
            yield Game('Handball', s.event_id, _clock(s.starts_at), s.home, s.away, basis,
                       _picks(values, s.home, s.away), repr((s.decided_at, s.fixture)))
    for card in volleyball:
        start, observed = _clock(card.game.kickoff), _clock(card.observed_at)
        if not start or not observed or not observed <= now < start:
            continue
        values = special_sets.volleyball([{'volleyball_card': card}])
        if values:
            game = card.game
            basis = ('Best of 5. Aus den Wahrscheinlichkeiten für die einzelnen Satzergebnisse. '
                     'Gleich mögliche Reihenfolgen werden gleich gewichtet. Auch drei Sätze in Folge zählen.')
            yield Game('Volleyball', str(game.game_id), start, game.home_name, game.away_name, basis,
                       _picks(values, game.home_name, game.away_name), repr((observed, game.home_id, game.away_id)))


def _nhl_games(signals, now):
    nhl_signals = [
        s for s in signals if s.source == 'team_sport_research' and s.sport == 'Eishockey'
        and s.fixture_source == 'NHL' and s.competition == 'NHL'
    ]
    if not nhl_signals:
        return
    from special_nhl import player_points
    from team_customer_facts import team_display_names

    projections = player_points(nhl_signals, now=now)
    for s in nhl_signals:
        event = str(s.provider_event_id)
        players = projections.get(str(s.key), ())
        if not players:
            continue
        start, decision = _clock(s.scheduled_start), _clock(s.modeled_at)
        if start is None or decision is None or not decision <= now < start:
            continue
        home, away = team_display_names(s)
        if not all(isinstance(x, str) and x.strip() for x in (home, away)) or home.strip().casefold() == away.strip().casefold():
            continue
        basis = ('Erfahrungswert für dieselbe Position und Eiszeitgruppe. '
                 'Es zählt ein Tor oder eine Vorlage inklusive Verlängerung, ohne Penaltyschießen. '
                 'Gilt nur bei Einsatz.')
        picks = []
        for player in players:
            if (player.side not in ('HOME', 'AWAY') or not player.name.strip()
                    or not 0 < player.probability < 1 or not 0 < player.minutes < 66):
                continue
            team = home if player.side == 'HOME' else away
            minutes = f'{player.minutes:.1f}'.replace('.', ',')
            picks.append(Pick(
                key=f'PLAYER_POINT_{player.side}_{player.player_id}',
                family='NHL-Spielerpunkte',
                title=f'{player.name} ({team}) · mindestens ein Scorerpunkt',
                probability=player.probability,
                detail=(f'{player.name} · {player.role} · Ø {minutes} Min. Eiszeit '
                        f'in den letzten fünf belegten Einsätzen. {basis}'),
            ))
        if not picks or len({p.key for p in picks}) != len(picks):
            continue
        picks.sort(key=lambda p: (-p.probability, p.key))
        yield Game('Eishockey', event, start, home, away, basis, tuple(picks),
                   repr((s.model_version, decision, s.competitor_a_id, s.competitor_b_id)))


def football_prices(*ids, now):
    from special_football_prices import prices_for
    return prices_for(*ids, now=now)


def build_games(signals, *, now, handball=(), volleyball=(), price_lookup=None):
    # Finish ALL calculations and rankings before the first look at a price.
    signals = tuple(signals)
    games = [*_signals(signals, now), *_other_games(handball, volleyball, now), *_nhl_games(signals, now)]
    groups = defaultdict(list)
    for game in sorted(games, key=lambda g: (g.start, g.sport, g.event)):
        groups[game.sport, game.event].append(game)
    result = []
    for group in groups.values():
        game = group[0]
        if any(other != game for other in group):
            continue
        if game.football_ids:
            prices = (price_lookup or football_prices)(*game.football_ids, game.start, now=now)
            picks = tuple(replace(p, priced=p.key in prices) for p in game.picks
                          if p.key not in prices or (type(prices[p.key]) in (int, float)
                                                     and MINIMUM_RECOMMENDED_DECIMAL_ODDS <= prices[p.key] < float('inf')))
            game = replace(game, picks=picks)
        if game.picks:
            result.append(game)
    return tuple(result)
