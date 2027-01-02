"""Isolated daily volleyball forecasts. The application only reads the publication."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

import requests

from api_budget import APIBudgetError, APIBudgetPriority
from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS, validate_decimal_odds
from runtime_paths import PROJECT_ROOT, RUNTIME_STATE_DIR, atomic_write_text
from volleyball_model import (
    LEAGUE_IDS, Forecast, Game, Market, calibrate_sets, parse_game, scorelines, set_markets, unambiguous_games,
)
from volleyball_quality import hybrid_forecast, rebuild_hybrid


LEAGUE_NAMES = {
    63: "Frankreich · Ligue A", 66: "Deutschland · Bundesliga", 97: "Italien · SuperLega",
    113: "Polen · PlusLiga", 162: "Schweiz · NLA", 172: "Türkei · Efeler Ligi",
}
_PROVIDER = "api-sports-volleyball"
_ZURICH = ZoneInfo("Europe/Zurich")
_LEGACY_SCHEMA = "volleyball-daily-v1"
_CALIBRATED_SCHEMA = "volleyball-daily-v2"
_SCHEMA = "volleyball-daily-v3"
_PATH = RUNTIME_STATE_DIR / "volleyball_latest.json"


@dataclass(frozen=True)
class VolleyballCard:
    game: Game
    forecast: Forecast
    markets: tuple[Market, ...]
    observed_at: datetime
    next_home: Game | None = None
    next_away: Game | None = None


def _now():
    return datetime.now(UTC)


class SourceError(RuntimeError):
    """Only local reason codes, never full response or transport messages."""


class VolleyballSource:
    def __init__(self, key, *, governor, clock=_now, get=requests.get, sleep=time.sleep):
        self._key = key
        self.governor = governor
        self.clock = clock
        self.get = get
        self.sleep = sleep
        self.waited = False
        self.stopped = None
        self.attempts = self.retries = 0

    def _stop(self, code):
        self.stopped = code
        raise SourceError(code) from None

    def _reserve(self, endpoint):
        try:
            while self.governor.recent_request_count(
                    api_key=self._key, provider=_PROVIDER, seconds=60, now=self.clock()) >= 9:
                if self.waited:
                    self._stop("rate_deferred")
                self.waited = True
                self.sleep(61)
            return self.governor.reserve(api_key=self._key, provider=_PROVIDER, endpoint=endpoint,
                                         priority=APIBudgetPriority.BACKGROUND, now=self.clock())
        except APIBudgetError:
            self._stop("budget_unavailable")

    def rows(self, endpoint, league, season):
        # Retry a transient failure once, never an access denial or malformed response.
        # No extra scan: retries spend one of the same 18 scheduled request slots.
        try:
            return self._page(endpoint, league, season)
        except SourceError as exc:
            if str(exc) not in {"request_timeout", "connection_error"} or self.retries >= 2 or self.attempts >= 18:
                raise
        self.retries += 1
        return self._page(endpoint, league, season)

    def _page(self, endpoint, league, season):
        if self.stopped:
            raise SourceError(self.stopped)
        if endpoint not in ("games", "odds") or league not in LEAGUE_IDS:
            raise SourceError("invalid_request")
        if self.attempts >= 18:
            self._stop("request_limit")
        reservation = self._reserve(endpoint)
        self.attempts += 1
        response = error = None
        try:
            try:
                response = self.get(f"https://v1.volleyball.api-sports.io/{endpoint}",
                                    params={"league": league, "season": season},
                                    headers={"x-apisports-key": self._key}, timeout=6, allow_redirects=False)
                if response.status_code in (401, 403, 429):
                    self._stop("rate_denied" if response.status_code == 429 else "access_denied")
                if response.status_code != 200:
                    raise SourceError("http_error")
                data = response.json()
            except requests.Timeout:
                raise SourceError("request_timeout") from None
            except requests.exceptions.SSLError:
                raise SourceError("tls_error") from None
            except requests.ConnectionError:
                raise SourceError("connection_error") from None
            except (requests.RequestException, ValueError):
                raise SourceError("transport_error") from None
            if not isinstance(data, dict):
                raise SourceError("invalid_envelope")
            if errors := data.get("errors"):
                reasons = {str(k).casefold() for k in errors} if isinstance(errors, dict) else set()
                if reasons & {"requests", "ratelimit"}:
                    self._stop("rate_denied")
                if reasons & {"token", "key", "access", "inactive"}:
                    self._stop("access_denied")
                if reasons & {"plan", "subscription"}:
                    self._stop("plan_denied")
                raise SourceError("provider_error")
            rows, page, params = data.get("response"), data.get("paging"), data.get("parameters")
            if (data.get("get") != endpoint or not isinstance(rows, list) or len(rows) > 512
                    or type(data.get("results")) is not int or data["results"] != len(rows)
                    or not all(isinstance(row, dict) for row in rows)
                    or not isinstance(params, dict) or str(params.get("league")) != str(league)
                    or str(params.get("season")) != str(season)
                    or page not in (None, {"current": 1, "total": 1})):
                raise SourceError("invalid_response")
            return rows
        except SourceError as exc:
            error = str(exc)
            raise
        finally:
            try:
                self.governor.complete(reservation, response_headers=getattr(response, "headers", None),
                                       http_status=getattr(response, "status_code", None),
                                       error=error, now=self.clock())
            except APIBudgetError:
                self._stop("budget_unavailable")


def _season(day):
    return day.year if day.month >= 7 else day.year - 1


def _games(rows, league, season):
    # A cancellation or an invalid new revision can invalidate a nominally valid row.
    ids = Counter(row["id"] for row in rows if type(row.get("id")) is int)
    parsed = [g for row in rows if (g := parse_game(row)) is not None
              and (g.league_id, g.season) == (league, season) and _season(g.day) == season]
    return unambiguous_games(parsed, ids=ids)


def _target(game, now):
    day = now.astimezone(_ZURICH).date()
    return game.status == "NS" and game.kickoff > now and (game.day - day).days in (0, 1)


def _next(team, target, games):
    return min((g for g in games if g.status == "NS" and g.kickoff > target.kickoff
                and team in (g.home_id, g.away_id)), key=lambda g: g.kickoff, default=None)


def _fixture(game):
    if not game:
        return None
    row = asdict(game)
    del row["periods"]
    row["kickoff"] = game.kickoff.isoformat()
    row["timestamp"] = int(game.kickoff.timestamp())
    return row


def _snapshot(game, prediction, games, observed):
    # V3 also binds the prior set probability needed for the conditional fifth set.
    fit = {key: value for key, value in vars(prediction).items() if key not in ("markets", "scorelines")}
    fit["latest_day"] = prediction.latest_day.isoformat()
    return {"game": _fixture(game), "fit": fit, "observed_at": observed.isoformat(),
            "next_home": _fixture(_next(game.home_id, game, games)),
            "next_away": _fixture(_next(game.away_id, game, games)), "blocked": []}


def _checksum(row, generated, schema=_SCHEMA):
    # Detect mixed revisions or damaged rows independently. This isn't authentication.
    data = json.dumps([schema, generated.isoformat(), row], sort_keys=True, allow_nan=False)
    return sha256(data.encode()).hexdigest()


def _instant(value):
    try:
        instant = datetime.fromisoformat(value)
        return instant.astimezone(UTC) if instant.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _price_ids(row):
    ids = [row["game_id"]] if "game_id" in row else []
    if "game" in row:
        game = row["game"]
        ids.append(game.get("id") if isinstance(game, dict) else None)
    return ids


def _matches(row, game):
    """A conflicting native revision retires the fixture, not just one price."""
    if any(type(i) is not int or i != game.game_id for i in _price_ids(row)):
        return False
    for data in (row, row.get("game", {})):
        if "league" in data:
            league = data["league"]
            if (not isinstance(league, dict) or type(league.get("id")) is not int
                    or league["id"] != game.league_id or str(league.get("season")) != str(game.season)):
                return False
        if "date" in data and _instant(data["date"]) != game.kickoff:
            return False
        if "timestamp" in data and (type(data["timestamp"]) is not int
                                    or data["timestamp"] != game.kickoff.timestamp()):
            return False
        if "status" in data and (not isinstance(data["status"], dict) or data["status"].get("short") != "NS"):
            return False
        if "teams" in data:
            teams = data["teams"]
            if not isinstance(teams, dict):
                return False
            for side, team in (("home", game.home_id), ("away", game.away_id)):
                if (not isinstance(teams.get(side), dict) or type(teams[side].get("id")) is not int
                        or teams[side]["id"] != team):
                    return False
    return True


def _confirmed_schedule(games, prices):
    # Validate every future fixture, even when it has no model of its own.
    # A missing price is not a schedule revision.
    schedule = {}
    for game in games:
        if game.status != "NS":
            continue
        matches = [row for row in prices if game.game_id in _price_ids(row)]
        if not matches:
            schedule[game] = None
        elif len(matches) == 1 and _matches(matches[0], game):
            schedule[game] = matches[0]
    return schedule


def _label(market):
    # No inference from a generic handicap/total, an unsigned line, or opposite odds.
    side = market.side.title()
    if market.kind == "set_handicap":
        return "Set Handicap", f"{side} {market.line:+.1f}"
    if market.kind == "total_sets":
        return "Total Sets", f"{side} {market.line:.1f}"
    return {"winner": "Match Winner", "first_set": "1st Set Winner"}[market.kind], side


def _selection(market):
    return market.kind, market.side, market.line


def _market_prices(row, markets, observed, *, chain_packet=None):
    """One exact packet. Only the separate chain comparison may retain older prices."""
    updates = [_instant(row[key]) for key in ("update", "updated") if key in row]
    if (not updates or None in updates or len(set(updates)) != 1
            or updates[0] > observed):
        return None, {}
    fresh = observed - timedelta(hours=24) <= updates[0]
    if not fresh and chain_packet is None:
        return None, {}
    # League pages may carry just game_id. When details are present require both
    # the kickoff and sides, already checked against the unique season schedule.
    fields = set(row) | set(row.get("game", {}))
    if "league" not in fields or ("teams" in fields) != bool({"date", "timestamp"} & fields):
        return None, {}
    if not isinstance(row.get("bookmakers"), list):
        return None, {}
    labels = {_label(m): _selection(m) for m in markets}
    prices = defaultdict(dict)
    ids, names = {}, set()
    for book in row["bookmakers"]:
        if not isinstance(book, dict) or not isinstance(book.get("bets"), list):
            continue
        identifier, name = book.get("id"), book.get("name")
        if type(identifier) is not int or identifier <= 0 or not isinstance(name, str) or not name.strip():
            continue
        if identifier in ids or name.strip().casefold() in names:
            return None, {}
        ids[identifier] = name
        names.add(name.strip().casefold())
        offers = defaultdict(list)
        for bet in book["bets"]:
            if not isinstance(bet, dict) or not isinstance(bet.get("values"), list):
                continue
            for entry in bet["values"]:
                if not isinstance(entry, dict):
                    continue
                key = bet.get("name"), entry.get("value")
                if all(isinstance(s, str) for s in key) and key in labels:
                    offers[labels[key]].append(entry.get("odd"))
        for selection, odds in offers.items():
            if len(odds) == 1:
                try:
                    prices[selection][identifier] = Decimal(str(validate_decimal_odds(odds[0])))
                except (ValueError, OverflowError):
                    pass
    if chain_packet is not None:
        chain_packet.update(fetched=observed, updated=updates[0], names=ids, prices=prices)
    return (updates[0], prices) if fresh else (None, {})


def publish(source: VolleyballSource, *, path: Path, history_path: Path | None = None) -> dict:
    """At most six current schedules, six histories, then six optional price pages."""
    started = source.clock()
    day = started.astimezone(_ZURICH).date()
    season = _season(day)
    current, failures, predictions = {}, {}, {}
    leagues = {league: "not_requested" for league in sorted(LEAGUE_IDS)}
    stages = {league: dict(schedule="not_requested", history="not_requested", odds="not_requested",
                           models=0, cards=0) for league in leagues}
    finals = []
    for league in sorted(LEAGUE_IDS):
        if source.stopped:
            break
        try:
            games = _games(source.rows("games", league, season), league, season)
            leagues[league] = "ok" if games else "empty"
            finals.extend(g for g in games if g.status == "FT")
            if any(_target(g, started) for g in games):
                current[league] = games
        except SourceError as exc:
            failures[league] = str(exc)
            leagues[league] = str(exc)
        stages[league]["schedule"] = leagues[league]

    for league, games in current.items():
        if source.stopped:
            break
        try:
            prior = _games(source.rows("games", league, season - 1), league, season - 1)
            stages[league]["history"] = "ok" if prior else "empty"
        except SourceError as exc:
            failures[league] = str(exc)
            stages[league]["history"] = str(exc)
            continue
        observed = source.clock()
        for game in games:
            if _target(game, observed):
                fit = hybrid_forecast(game, prior + [g for g in games if g is not game], observed_at=observed)
                if fit is not None:
                    predictions.setdefault(league, []).append((game, fit, observed))

    cards, packets, chain_packets = [], {}, {}
    for league, candidates in predictions.items():
        stages[league]["models"] = len(candidates)
        prices = []
        if not source.stopped:
            try:
                prices = source.rows("odds", league, season)
                stages[league]["odds"] = "ok" if prices else "empty"
            except SourceError as exc:
                failures[league] = str(exc)
                stages[league]["odds"] = str(exc)
        received = source.clock()
        schedule = _confirmed_schedule(current[league], prices)
        for game, fit, observed in candidates:
            if game not in schedule or not _target(game, received):
                continue
            snapshot = _snapshot(game, fit, schedule, observed)
            if schedule[game] is not None:
                packet = chain_packets.setdefault(game, {}) if history_path is not None else None
                updated, books = _market_prices(schedule[game], fit.markets, received, chain_packet=packet)
                snapshot["blocked"] = sorted(
                    key for key, values in books.items()
                    if values and median(values.values()) < Decimal(str(MINIMUM_RECOMMENDED_DECIMAL_ODDS))
                )
                packets[game] = (received, updated, books)
            if len(snapshot["blocked"]) < len(fit.markets):
                cards.append(snapshot)
                stages[league]["cards"] += 1
    generated = source.clock()
    if day != generated.astimezone(_ZURICH).date():
        return {"status": "day_changed"}
    for snapshot in cards:
        snapshot["checksum"] = _checksum(snapshot, generated)
    data = {"schema": _SCHEMA, "generated_at": generated.isoformat(), "cards": cards}
    atomic_write_text(path, json.dumps(data, allow_nan=False))
    report = {"status": source.stopped or ("partial" if failures else "completed"),
              "season": season, "stages": stages,
              "day": day.isoformat(), "cards": len(cards), "failures": failures, "leagues": leagues,
              "retries": source.retries}
    if history_path is not None:
        from volleyball_history import capture, set_handicap_review
        try:
            observed = source.clock()
            published = read_volleyball(now=observed, path=path)
            report["model_offers"] = capture(history_path, published, finals, observed, price_packets=packets)
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError, AttributeError):
            report["model_offers"] = {"status": "unavailable"}
        if report["model_offers"].get("new"):
            try:
                from chain_volleyball import capture_publication
                report["chain_capture"] = capture_publication(history_path, published, observed, _SCHEMA, chain_packets)
            except Exception as exc:
                # An optional simulation receipt must not impede regular publication or reviews.
                report["chain_capture"] = {"status": "unavailable", "error_type": type(exc).__name__}
        try:
            report["set_handicap_prices"] = set_handicap_review(history_path, date.min, day, source.clock())
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError, AttributeError):
            report["set_handicap_prices"] = {"status": "unavailable"}
    return report


def _load_game(raw):
    fields = raw.copy()
    timestamp = fields.pop("timestamp")
    fields["kickoff"] = datetime.fromisoformat(fields["kickoff"])
    game = Game(**fields)
    if (type(timestamp) is not int or game.kickoff.timestamp() != timestamp
            or game.status != "NS" or _season(game.day) != game.season
            or not isinstance(game.week, (str, type(None)))):
        raise ValueError("invalid_fixture")
    return game


def _load_fit(raw, game):
    fields = raw.copy()
    fields["latest_day"] = date.fromisoformat(fields["latest_day"])
    p = fields["home_set_probability"]
    if type(p) is not float or not 0 < p < 1:
        raise ValueError("invalid_probability")
    fit = Forecast(**fields, markets=set_markets(p), scorelines=scorelines(p))
    counts = (fit.home_games, fit.away_games, fit.h2h_home_wins, fit.h2h_away_wins)
    neutral = fit.neutral_home_set_probability
    if (any(type(n) is not int or n < 0 for n in counts)
            or min(counts[:2]) < max(8, sum(counts[2:]))
            or not 1 <= (game.day - fit.latest_day).days <= 365
            or type(neutral) is not float or not 0 < neutral < 1
            or type(fit.home_logit) is not float or not math.isfinite(fit.home_logit)
            or not math.isclose(p, 1 / (1 + (1-neutral) / neutral * math.exp(-fit.home_logit)))):
        raise ValueError("invalid_fit")
    return fit


def _load_card(raw, generated, schema):
    checksum = raw.pop("checksum")
    if checksum != _checksum(raw, generated, schema):
        raise ValueError("mixed_revision")
    game = _load_game(raw["game"])
    observed = datetime.fromisoformat(raw["observed_at"])
    if (observed.utcoffset() is None or observed > generated or not _target(game, generated)
            or observed.astimezone(_ZURICH).date() != generated.astimezone(_ZURICH).date()):
        raise ValueError("invalid_time")
    if schema == _SCHEMA:
        fields = raw["fit"].copy()
        prior = fields.pop("prior_home_set_probability")
        if type(prior) is not float or not 0 < prior < 1:
            raise ValueError("invalid_prior_probability")
        fit = rebuild_hybrid(_load_fit(fields, game), prior)
    elif schema == _CALIBRATED_SCHEMA:
        fit = calibrate_sets(_load_fit(raw["fit"], game))
    elif schema == _LEGACY_SCHEMA:
        fit = _load_fit(raw["fit"], game)
    else:
        raise ValueError("invalid_schema")
    following = []
    for key, team in (("next_home", game.home_id), ("next_away", game.away_id)):
        other = _load_game(raw[key]) if raw[key] is not None else None
        if other and (other.league_id != game.league_id or other.season != game.season
                      or other.game_id == game.game_id or other.kickoff <= game.kickoff
                      or team not in (other.home_id, other.away_id)):
            raise ValueError("invalid_next_game")
        following.append(other)
    blocked = {tuple(key) for key in raw["blocked"]}
    if (not isinstance(raw["blocked"], list) or len(blocked) != len(raw["blocked"])
            or not blocked < {_selection(m) for m in fit.markets}):
        raise ValueError("invalid_markets")
    allowed = (m for m in fit.markets if _selection(m) not in blocked)
    ordered = tuple(sorted(allowed, key=lambda m: -m.probability))
    return VolleyballCard(game, fit, ordered, observed, *following)


def read_volleyball(*, now: datetime | None = None, path: Path | None = None) -> tuple[VolleyballCard, ...]:
    """Never replay yesterday's preview as today's forecast; no network or model refit."""
    now = now or _now()
    path = Path(path or _PATH)
    try:
        if path.is_symlink() or path.stat().st_size > 2_000_000:
            return ()
        doc = json.loads(path.read_bytes())
        generated = datetime.fromisoformat(doc["generated_at"])
        if (doc["schema"] not in (_LEGACY_SCHEMA, _CALIBRATED_SCHEMA, _SCHEMA)
                or generated.utcoffset() is None or now.utcoffset() is None
                or generated > now or generated.astimezone(_ZURICH).date() != now.astimezone(_ZURICH).date()
                or not isinstance(doc["cards"], list)):
            return ()
        cards = []
        for raw in doc["cards"]:
            try:
                cards.append(_load_card(raw, generated, doc["schema"]))
            except (AttributeError, KeyError, ValueError, TypeError, OverflowError, OSError):
                continue
    except (OSError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return ()
    # Repeated references to the same follow-up are expected; duplicate cards are not.
    targets = [c.game for c in cards]
    following = {g for c in cards for g in (c.next_home, c.next_away) if g is not None}
    valid = set(unambiguous_games([*targets, *following.difference(targets)]))
    return tuple(replace(c, next_home=c.next_home if c.next_home in valid else None,
                         next_away=c.next_away if c.next_away in valid else None)
                 for c in sorted(cards, key=lambda c: (c.game.kickoff, c.game.game_id))
                 if c.game.kickoff > now and c.game in valid)


def scheduled_volleyball() -> dict:
    if not os.getenv("INVOCATION_ID"):
        return {"status": "not_scheduled"}
    try:
        worker = subprocess.run([sys.executable, "-m", "volleyball_daily", "--scheduled"],
                                cwd=PROJECT_ROOT, timeout=185, capture_output=True, check=True)
        return json.loads(worker.stdout)
    except subprocess.TimeoutExpired:
        return {"status": "timed_out"}


def _scheduled_worker() -> dict:
    from api_budget import APIBudgetGovernor, DEFAULT_DB_PATH
    import config_loader
    from runtime_paths import prepare_trusted_runtime_database_path
    from wettfinder_automation import _quote_publication_lock

    if not os.getenv("INVOCATION_ID"):
        return {"status": "not_scheduled"}
    key = config_loader.load_volleyball_api_key()
    if not key:
        return {"status": "missing_api_key"}
    target = prepare_trusted_runtime_database_path(_PATH)
    with _quote_publication_lock(target):
        governor = APIBudgetGovernor(DEFAULT_DB_PATH, daily_limit=100, critical_floor=5,
                                     recommendation_reserve=10, background_reserve=15)
        return publish(VolleyballSource(key, governor=governor, get=requests.get), path=target,
                       history_path=target.with_name("volleyball_offers.json"))


if __name__ == "__main__" and sys.argv[1:] == ["--scheduled"]:
    print(json.dumps(_scheduled_worker()))
