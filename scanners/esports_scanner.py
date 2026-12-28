"""PandaScore live match provider for e-sports (CS2, LoL, Dota 2, Valorant).

Delivers running matches, verified series state, and bounded team histories.
The production Subgraph-Elo model lives in ``multi_sport_recommendations``;
this module only acquires and validates inputs.
"""

import math
import requests
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

try:  # Automation-Runner ohne streamlit: Secrets entfallen, config.ini/env greifen
    import streamlit as st
except ImportError:  # pragma: no cover - nur ausserhalb der Streamlit-App
    st = None

from config_loader import load_app_config


def _opponent_teams(match: dict) -> Optional[tuple[dict, dict]]:
    opponents = match.get('opponents')
    if not isinstance(opponents, list) or len(opponents) != 2:
        return None
    teams = []
    for item in opponents:
        team = item.get('opponent') if isinstance(item, dict) else None
        if not isinstance(team, dict) or type(team.get('id')) is not int or team['id'] <= 0:
            return None
        teams.append(team)
    if teams[0]['id'] == teams[1]['id']:
        return None
    return teams[0], teams[1]


def _match_identity(match: dict) -> Optional[tuple[int, int, int, str, str]]:
    match_id = match.get('id')
    teams = _opponent_teams(match)
    if type(match_id) is not int or match_id <= 0 or teams is None:
        return None
    team1, team2 = teams
    name1, name2 = team1.get('name'), team2.get('name')
    if not isinstance(name1, str) or not isinstance(name2, str):
        return None
    name1, name2 = name1.strip(), name2.strip()
    if not name1 or not name2 or name1.casefold() == name2.casefold():
        return None
    return match_id, team1['id'], team2['id'], name1, name2


def _result_scores(raw: object, opponent_ids: tuple[int, int]) -> Optional[dict[int, int]]:
    if not isinstance(raw, list) or len(raw) != len(opponent_ids):
        return None
    scores = {}
    for entry in raw:
        if not isinstance(entry, dict):
            return None
        team_id, score = entry.get('team_id'), entry.get('score')
        if (type(team_id) is not int or team_id not in opponent_ids or team_id in scores
                or type(score) is not int or score < 0):
            return None
        scores[team_id] = score
    return scores


def _provider_schedule(match: dict) -> Optional[str]:
    """Only the explicitly scheduled time; actual begin_at is a different clock."""
    return _aware_provider_clock(match.get('scheduled_at'))


def _aware_provider_clock(value: object) -> Optional[str]:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.astimezone(timezone.utc).isoformat() if parsed.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


class EsportsScanner:
    """E-Sports live data provider with strict payload validation."""

    MAX_LIVE_MATCHES_PER_GAME = 6
    MAX_UPCOMING_MATCHES_PER_GAME = 6
    MAX_RANGE_MATCHES_PER_GAME = 100
    MAX_RANGE_PAGES_PER_GAME = 5
    MAX_ENRICHED_RANGE_MATCHES_PER_GAME = 3

    def __init__(self):
        self.pandascore_base = "https://api.pandascore.co"
        self.api_key = load_app_config(st).pandascore_key or ''

        self.headers = {
            'Authorization': f'Bearer {self.api_key}',
            'Accept': 'application/json'
        }

        # Cache for team stats to avoid repeated API calls
        self._stats_cache = {}
        self.errors: Dict[str, str] = {}

    def get_live_matches(self, game: str = "all") -> List[Dict]:
        """Running matches from Pandascore."""
        return self._scan(game, ("running", "live"))

    def get_upcoming_matches(
        self,
        game: str = "all",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[Dict]:
        """Not-yet-started matches from Pandascore, soonest first."""
        return self._scan(
            game,
            ("upcoming", "upcoming"),
            start_date=start_date,
            end_date=end_date,
        )

    def get_wettfinder_matches(self, game: str = "all", *, now: Optional[datetime] = None) -> List[Dict]:
        """One upcoming page per game; reserve model coverage for both Zurich days."""
        current = now if now is not None else datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Wettfinder clock must be timezone-aware")
        today = current.astimezone(ZoneInfo("Europe/Zurich")).date()
        self._wettfinder_fixtures = {}
        self._wettfinder_conflicts = set()
        matches = self._scan(
            game, ("upcoming", "upcoming"),
            start_date=today, end_date=today + timedelta(days=1),
            daily_now=current.astimezone(timezone.utc),
        )
        return [match for match in matches if match['id'] not in self._wettfinder_conflicts]

    @property
    def wettfinder_fixture_observations(self) -> tuple[dict, ...]:
        """Validated evidence from the same upcoming pages, not a model pool."""
        return tuple(getattr(self, '_wettfinder_fixtures', {}).values())

    def _remember_wettfinder_fixtures(self, matches, game, now):
        for raw in matches:
            if (not isinstance(raw, dict) or raw.get('status') != 'not_started'
                    or (identity := _match_identity(raw)) is None):
                continue
            match_id, a, b, *_ = identity
            if match_id in self._wettfinder_conflicts:
                continue
            series = raw.get('number_of_games')
            start = _aware_provider_clock(raw.get('begin_at'))
            if type(series) is not int or not 0 < series <= 99 or start is None:
                continue
            if datetime.fromisoformat(start) <= now:
                continue
            a, b = sorted((a, b))
            fixture = {'id': match_id, 'status': 'upcoming', 'game': game, 'begin_at': start,
                       'team1_id': a, 'team2_id': b, 'series_type': series}
            previous = self._wettfinder_fixtures.setdefault(match_id, fixture)
            if previous != fixture:
                self._wettfinder_fixtures.pop(match_id)
                self._wettfinder_conflicts.add(match_id)
                self.errors[f'fixture:{match_id}'] = 'Conflicting upcoming fixture records'

    def get_matches(
        self,
        game: str = "all",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[Dict]:
        """Live plus upcoming matches in one bounded scan."""
        return self._scan(
            game,
            ("running", "live"),
            ("upcoming", "upcoming"),
            start_date=start_date,
            end_date=end_date,
        )

    def _scan(
        self,
        game: str,
        *endpoints: tuple,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        daily_now: Optional[datetime] = None,
    ) -> List[Dict]:
        self.errors = {}
        if not self.api_key:
            self.errors["credentials"] = "PandaScore key missing"
            return []

        games_map = {
            'cs2': 'csgo',
            'lol': 'lol',
            'dota2': 'dota2',
            'valorant': 'valorant'
        }

        if game != 'all' and game not in games_map:
            self.errors['selection'] = 'Unsupported game'
            return []

        window = self._utc_window(start_date, end_date)

        games_to_scan = list(games_map.keys()) if game == 'all' else [game]
        all_matches: List[Dict] = []
        for g in games_to_scan:
            api_game = games_map.get(g, g)
            for endpoint, status in endpoints:
                error_key = g if len(endpoints) == 1 else f"{status}_{g}"
                all_matches.extend(
                    self._fetch_endpoint(
                        api_game,
                        g.upper(),
                        endpoint,
                        status,
                        error_key,
                        window=window,
                        daily_now=daily_now,
                    )
                )
        return all_matches

    @staticmethod
    def _utc_window(
        start_date: Optional[date],
        end_date: Optional[date],
    ) -> Optional[tuple[datetime, datetime]]:
        if start_date is None and end_date is None:
            return None
        if start_date is None:
            raise ValueError("end_date requires start_date")
        end_value = end_date or start_date
        if (
            isinstance(start_date, datetime)
            or not isinstance(start_date, date)
            or isinstance(end_value, datetime)
            or not isinstance(end_value, date)
            or not 0 <= (end_value - start_date).days <= 14
        ):
            raise ValueError("Date window must span zero to fourteen days")
        zurich = ZoneInfo("Europe/Zurich")
        start = datetime.combine(start_date, time.min, tzinfo=zurich).astimezone(
            timezone.utc
        )
        end = datetime.combine(
            end_value + timedelta(days=1),
            time.min,
            tzinfo=zurich,
        ).astimezone(timezone.utc)
        return start, end

    @staticmethod
    def _match_in_window(
        match: Dict,
        window: Optional[tuple[datetime, datetime]],
    ) -> bool:
        if window is None:
            return True
        begin_at = match.get('begin_at') if isinstance(match, dict) else None
        if not isinstance(begin_at, str):
            return False
        try:
            kickoff = datetime.fromisoformat(begin_at.replace('Z', '+00:00'))
        except ValueError:
            return False
        if kickoff.tzinfo is None:
            kickoff = kickoff.replace(tzinfo=timezone.utc)
        kickoff = kickoff.astimezone(timezone.utc)
        return window[0] <= kickoff < window[1]

    @staticmethod
    def _supported_series_length(value: object) -> bool:
        return type(value) is int and value > 0 and value % 2 == 1

    def _fetch_endpoint(
        self,
        api_game: str,
        game_label: str,
        endpoint: str,
        status: str,
        error_key: str,
        *,
        window: Optional[tuple[datetime, datetime]] = None,
        daily_now: Optional[datetime] = None,
    ) -> List[Dict]:
        limit = (
            self.MAX_LIVE_MATCHES_PER_GAME
            if status == "live"
            else (
                self.MAX_RANGE_MATCHES_PER_GAME
                if window is not None
                else self.MAX_UPCOMING_MATCHES_PER_GAME
            )
        )
        url = f"{self.pandascore_base}/{api_game}/matches/{endpoint}"
        matches = []
        max_pages = self.MAX_RANGE_PAGES_PER_GAME if window is not None and daily_now is None else 1
        for page in range(1, max_pages + 1):
            try:
                response = requests.get(
                    url,
                    headers=self.headers,
                    params={
                        'per_page': limit,
                        'page': page,
                        'sort': 'begin_at',
                    },
                    timeout=10,
                )
            except (requests.RequestException, ValueError) as exc:
                self.errors[error_key] = type(exc).__name__
                break
            if response.status_code != 200:
                self.errors[error_key] = f"HTTP {response.status_code}"
                break
            try:
                page_matches = response.json()
            except ValueError:
                self.errors[error_key] = "Invalid provider payload"
                break
            if not isinstance(page_matches, list):
                self.errors[error_key] = "Invalid provider payload"
                break
            matches.extend(page_matches)
            reached_window_end = False
            if window is not None:
                for match in page_matches:
                    begin_at = match.get('begin_at') if isinstance(match, dict) else None
                    if not isinstance(begin_at, str):
                        continue
                    try:
                        kickoff = datetime.fromisoformat(begin_at.replace('Z', '+00:00'))
                    except ValueError:
                        continue
                    if kickoff.tzinfo is None:
                        kickoff = kickoff.replace(tzinfo=timezone.utc)
                    if kickoff.astimezone(timezone.utc) >= window[1]:
                        reached_window_end = True
                        break
            if len(page_matches) < limit or reached_window_end:
                break
        formatted_matches: List[Dict] = []
        logo_opponents: List[Dict] = []
        matching_index = 0
        by_day: Dict[date, int] = {}
        scoped_matches = matches if window is not None and daily_now is None else matches[:limit]
        if daily_now is not None:
            self._remember_wettfinder_fixtures(scoped_matches, game_label, daily_now)
        seen_daily = set()
        for match in scoped_matches:
            if status == "upcoming" and not self._match_in_window(match, window):
                continue
            if daily_now is not None:
                # The window check above has already validated the syntax.
                kickoff = datetime.fromisoformat(match['begin_at'].replace('Z', '+00:00'))
                if kickoff.tzinfo is None or kickoff <= daily_now:
                    continue
                if (str(match.get('status') or '').lower() != 'not_started'
                        or not self._supported_series_length(match.get('number_of_games'))
                        or _match_identity(match) is None):
                    continue
                match_id = match['id']
                if match_id in self._wettfinder_conflicts or match_id in seen_daily:
                    continue
                seen_daily.add(match_id)
                day = kickoff.astimezone(ZoneInfo("Europe/Zurich")).date()
                # 6 today + 6 tomorrow replaces, rather than adds to,
                # the previous 6 upcoming + 6 running history slots.
                if by_day.get(day, 0) >= self.MAX_UPCOMING_MATCHES_PER_GAME:
                    continue
                # A formatting failure may occur after making a history request.
                by_day[day] = by_day.get(day, 0) + 1
            enrich_history = not (
                status == "upcoming"
                and window is not None
                and daily_now is None
                and matching_index >= self.MAX_ENRICHED_RANGE_MATCHES_PER_GAME
            )
            if enrich_history:
                formatted = self._format_match(match, game_label, status=status)
            else:
                formatted = self._format_match(
                    match,
                    game_label,
                    status=status,
                    enrich_history=False,
                )
            matching_index += 1
            if formatted:
                formatted_matches.append(formatted)
                opponents = match.get('opponents') if isinstance(match, dict) else None
                if isinstance(opponents, list):
                    logo_opponents.extend(
                        item.get('opponent', {})
                        for item in opponents
                        if isinstance(item, dict)
                    )
        if logo_opponents:
            # Optional UI metadata from this existing response only: no API call,
            # image download or modification of the modeled match dictionary.
            try:
                from participant_logo_catalog import remember_pandascore_logos
                remember_pandascore_logos(logo_opponents)
            except Exception:
                pass
        return formatted_matches

    def _format_match(
        self,
        match: Dict,
        game: str,
        status: str = "live",
        *,
        enrich_history: bool = True,
    ) -> Optional[Dict]:
        """Format match with team stats.

        ``status`` is "live" (running match, verified scoreboard required)
        or "upcoming" (not started, score fixed at 0:0).
        """
        try:
            if not isinstance(match, dict) or status not in {"live", "upcoming"}:
                return None
            identity = _match_identity(match)
            if identity is None:
                return None
            match_id, team1_id, team2_id, team1_name, team2_name = identity

            if status == "upcoming":
                if str(match.get('status') or '').lower() != 'not_started':
                    return None
                score1, score2 = 0, 0
            else:
                if str(match.get('status') or '').lower() != 'running':
                    return None
                results = match.get('results', [])
                if not isinstance(results, list):
                    return None
                scores_by_team = {
                    result.get('team_id'): result.get('score')
                    for result in results
                    if isinstance(result, dict) and result.get('team_id') is not None
                }
                score1 = scores_by_team.get(team1_id)
                score2 = scores_by_team.get(team2_id)
                if (
                    isinstance(score1, bool)
                    or isinstance(score2, bool)
                    or not isinstance(score1, (int, float))
                    or not isinstance(score2, (int, float))
                    or not math.isfinite(float(score1))
                    or not math.isfinite(float(score2))
                    or float(score1) < 0
                    or float(score2) < 0
                    or not float(score1).is_integer()
                    or not float(score2).is_integer()
                ):
                    return None
                score1 = int(score1)
                score2 = int(score2)

            begin_at = match.get('begin_at')
            if begin_at is not None and not isinstance(begin_at, str):
                begin_at = None

            series_type = match.get('number_of_games')
            can_estimate = self._supported_series_length(series_type)

            # Historical calls are useful only when the series model can consume them.
            game_slug = 'csgo' if game == 'CS2' else game.lower()
            if can_estimate and enrich_history:
                # Keep the provider's bounded 50-row pool until the model has
                # removed entries whose result was not yet causally available.
                team1_history = self._get_team_history(team1_id, game_slug)
                team2_history = self._get_team_history(team2_id, game_slug)
                team1_stats = self._get_team_stats(team1_id, game_slug)
                team2_stats = self._get_team_stats(team2_id, game_slug)
            else:
                team1_history = []
                team2_history = []
                team1_stats = self._empty_stats()
                team2_stats = self._empty_stats()

            tournament = match.get('tournament', {})
            tournament_name = (
                str(tournament.get('name') or 'Unknown').strip()
                if isinstance(tournament, dict)
                else 'Unknown'
            ) or 'Unknown'

            formatted = {
                'id': match_id,
                'game': game if game != 'CSGO' else 'CS2',
                'team1': team1_name,
                'team2': team2_name,
                'team1_id': team1_id,
                'team2_id': team2_id,
                'team1_score': score1,
                'team2_score': score2,
                'tournament': tournament_name,
                'series_type': series_type,
                'team1_stats': team1_stats,
                'team2_stats': team2_stats,
                'team1_history': team1_history,
                'team2_history': team2_history,
                'status': status,
                'begin_at': begin_at,
                'model_context_loaded': bool(can_estimate and enrich_history),
                'source': 'PandaScore',
            }
            if (provider_schedule := _provider_schedule(match)) is not None:
                formatted['provider_scheduled_at'] = provider_schedule
            return formatted
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    @staticmethod
    def _empty_stats() -> Dict:
        return {'win_rate': None, 'matches': 0, 'wins': 0, 'form': []}

    def get_match_result(self, match_id: int) -> Optional[Dict]:
        """Finished-match result for shadow settlement.

        The returned opponent identities and series score are copied from the
        same provider payload as the winner.  Ambiguous or incomplete results
        stay open; a cancellation/forfeit is accepted only when PandaScore
        marks it explicitly.
        """
        if (
            not self.api_key
            or not isinstance(match_id, int)
            or isinstance(match_id, bool)
            or match_id <= 0
        ):
            return None
        error_key = f"result:{match_id}"
        self.errors.pop(error_key, None)
        try:
            response = requests.get(
                f"{self.pandascore_base}/matches/{match_id}",
                headers=self.headers,
                timeout=10,
            )
        except (requests.RequestException, ValueError):
            self.errors[error_key] = "result_transport_failed"
            return None
        if response.status_code != 200:
            self.errors[error_key] = f"result_http_{response.status_code}"
            return None
        try:
            match = response.json()
        except ValueError:
            self.errors[error_key] = "result_json_invalid"
            return None
        if not isinstance(match, dict):
            self.errors[error_key] = "result_payload_invalid"
            return None
        provider_match_id = match.get("id")
        if (
            not isinstance(provider_match_id, int)
            or isinstance(provider_match_id, bool)
            or provider_match_id != match_id
        ):
            self.errors[error_key] = "result_identity_mismatch"
            return None
        status = str(match.get("status") or "").lower()
        if status not in {"finished", "canceled"}:
            return None
        # A terminal but unusable payload is a provider/data problem, not an
        # ordinary still-running game. Clear only after every result check.
        self.errors[error_key] = "result_terminal_invalid"
        teams = _opponent_teams(match)
        if teams is None:
            return None
        opponent_ids = (teams[0]['id'], teams[1]['id'])
        revision = {}
        if (scheduled_at := _provider_schedule(match)) is not None:
            revision['scheduled_at'] = scheduled_at
        if self._supported_series_length(series_type := match.get('number_of_games')):
            revision['series_type'] = series_type
        winner = match.get("winner")
        winner_id = winner.get("id") if isinstance(winner, dict) else None
        if winner_id is not None and (type(winner_id) is not int or winner_id not in opponent_ids):
            return None
        forfeit = match.get("forfeit")
        if forfeit is True:
            if winner_id is None:
                return None
            self.errors.pop(error_key, None)
            return {
                "void": True,
                "status": status,
                "termination": "forfeit",
                "winner_team_id": winner_id,
                "team1_id": opponent_ids[0],
                "team2_id": opponent_ids[1],
                **revision,
            }
        if forfeit is not False:
            return None
        if status == "canceled":
            if winner_id is None:
                self.errors.pop(error_key, None)
                return {
                    "void": True,
                    "status": status,
                    "termination": "cancelled",
                    "team1_id": opponent_ids[0],
                    "team2_id": opponent_ids[1],
                    **revision,
                }
            return None
        if winner_id is None:
            return None
        scores = _result_scores(match.get("results"), opponent_ids)
        if scores is None:
            return None
        if scores[winner_id] <= scores[next(team for team in opponent_ids if team != winner_id)]:
            return None
        # Terminal actual times only; never substitute the provider's schedule.
        if "begin_at" in match or "end_at" in match:
            revision.update(match_id=provider_match_id,
                            begin_at=_aware_provider_clock(match.get("begin_at")),
                            end_at=_aware_provider_clock(match.get("end_at")))
        self.errors.pop(error_key, None)
        return {
            "winner_team_id": winner_id,
            "team1_id": opponent_ids[0],
            "team2_id": opponent_ids[1],
            "score1": scores[opponent_ids[0]],
            "score2": scores[opponent_ids[1]],
            "termination": "normal",
            **revision,
        }

    def _get_team_history(self, team_id: int, game: str) -> List[Dict]:
        """Raw finished-match history for a team (newest first, max 50).

        One cached API call per team; both the aggregate stats and the
        ELO subgraph are derived from this single payload.
        """
        if not isinstance(team_id, int) or isinstance(team_id, bool) or team_id <= 0:
            return []
        cache_key = f"hist_{game}_{team_id}"
        if cache_key in self._stats_cache:
            return self._stats_cache[cache_key]
        history: List[Dict] = []
        try:
            # The team endpoint guarantees membership. The former
            # filter[opponent_id] query selected the opponent instead.
            url = f"{self.pandascore_base}/teams/{team_id}/matches"
            params = {
                'sort': '-begin_at',
                'per_page': 50,
            }
            response = requests.get(url, headers=self.headers, params=params, timeout=10)
            if response.status_code == 200:
                matches = response.json()
                if not isinstance(matches, list):
                    self.errors[f'team_{team_id}'] = 'Invalid provider payload'
                else:
                    for m in matches:
                        if not isinstance(m, dict):
                            continue
                        if (str(m.get('status') or '').lower() != 'finished'
                                or m.get('forfeit', False) is not False):
                            continue
                        match_id = m.get('id')
                        teams = _opponent_teams(m)
                        if teams is None or type(match_id) is not int or match_id <= 0:
                            continue
                        opponent_ids = (teams[0]['id'], teams[1]['id'])
                        if team_id not in opponent_ids:
                            continue
                        winner = m.get('winner', {})
                        winner_id = winner.get('id') if isinstance(winner, dict) else None
                        if type(winner_id) is not int or winner_id not in opponent_ids:
                            continue
                        if 'results' in m:
                            scores = _result_scores(m['results'], opponent_ids)
                            loser_id = opponent_ids[1] if winner_id == opponent_ids[0] else opponent_ids[0]
                            if scores is None or scores[winner_id] <= scores[loser_id]:
                                continue
                        number_of_games = m.get('number_of_games')
                        if (
                            not isinstance(number_of_games, int)
                            or isinstance(number_of_games, bool)
                            or number_of_games < 1
                        ):
                            number_of_games = None
                        begin_at = m.get('begin_at')
                        end_at = m.get('end_at')
                        history.append(
                            {
                                'match_id': match_id,
                                'begin_at': begin_at if isinstance(begin_at, str) else '',
                                'end_at': end_at if isinstance(end_at, str) else '',
                                'opponent_id': opponent_ids[1] if team_id == opponent_ids[0] else opponent_ids[0],
                                'won': winner_id == team_id,
                                'number_of_games': number_of_games,
                            }
                        )
            else:
                self.errors[f'team_{team_id}'] = f'HTTP {response.status_code}'
        except (requests.RequestException, ValueError) as exc:
            self.errors[f'team_{team_id}'] = type(exc).__name__
        self._stats_cache[cache_key] = history
        return history

    def _get_team_stats(self, team_id: int, game: str) -> Dict:
        """Aggregate stats derived from the cached raw history."""
        history = self._get_team_history(team_id, game)[:20]
        if not history:
            return self._empty_stats()
        wins = sum(1 for item in history if item['won'])
        total = len(history)
        form = ['W' if item['won'] else 'L' for item in history[:5]]
        return {
            'win_rate': round(wins / total * 100, 1),
            'matches': total,
            'wins': wins,
            'form': form,
        }
