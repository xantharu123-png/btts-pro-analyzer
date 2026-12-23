"""Daily tennis scan: fixtures -> model -> shadow store.

Fetches today's Zurich (or an explicitly given date's) ATP/WTA fixtures, maps each
tournament to its surface, runs the full model stack (Surface-Elo +
serve simulator + calibrator) and stores every prediction in the
tennis shadow DB BEFORE the matches.

Fixture sources: SofaScore scheduled events with ESPN scoreboard fallback.
Either source can fail. Sponsor tournament names
('Mifel Tennis Open by Telcel Oppo') are resolved to official names
via TOURNAMENT_ALIASES — unknown surfaces fail the surface gate
honestly (NO BET), never guessed.

N1Bet prices are entered later in the app (manual price entry is part
of the design); the uncertainty-adjusted EV price gate is evaluated then.

Usage:
    python scripts/tennis_daily.py [YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
import re
import time
from collections import Counter
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tennis.data_loader import DEFAULT_CACHE_DIR, cached_training_file, normalize_player_name  # noqa: E402
from tennis.predict import predict_match  # noqa: E402
from tennis import shadow  # noqa: E402
from tennis import sportstats  # noqa: E402
from tennis.prediction_revisions import utc_epoch  # noqa: E402
from tennis.tour_state import load_tour_state  # noqa: E402

import pandas as pd  # noqa: E402

HEADERS = {
    "User-Agent": "BetBoy/1.0",
    "Accept": "application/json",
}
ZURICH_TZ = ZoneInfo("Europe/Zurich")

# sponsor/broadcast name (normalized substring) -> official tournament
# name in the ManTennisData table.  Extend weekly as new events appear;
# a missing alias means surface UNKNOWN -> gate red -> NO BET.
TOURNAMENT_ALIASES = {
    "mifel tennis open": "Los Cabos",
    "abierto de tenis mifel": "Los Cabos",
    "dc open": "Washington",
    "citi open": "Washington",
    "mubadala dc open": "Washington",
    "odlum brown": "Vancouver",
    "vanopen": "Vancouver",
    "memphis classic": "Memphis",
    "national bank open": "Montreal",
    "rogers cup": "Montreal",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def provider_surface(value: object) -> tuple[str | None, bool | None]:
    """Translate an explicit scoreboard court description when available."""
    normalized = _norm(str(value or ""))
    if not normalized:
        return None, None
    if "indoor" in normalized:
        indoor = True
    elif "outdoor" in normalized:
        indoor = False
    else:
        indoor = None
    if "hard" in normalized or "acrylic" in normalized:
        return "Hard", indoor
    if "clay" in normalized or "sand" in normalized:
        return "Clay", indoor
    if "grass" in normalized:
        return "Grass", indoor
    if "carpet" in normalized:
        return "Carpet", indoor
    return None, indoor


def merge_surface(
    provider_value: str | None,
    catalog_value: str | None,
) -> str | None:
    """Prefer explicit data, but fail closed when two sources disagree."""
    if provider_value and catalog_value and provider_value != catalog_value:
        return None
    return provider_value or catalog_value


def _start_metadata(value, fallback_date: str) -> tuple[str | None, str]:
    """Return (UTC ISO timestamp, Zurich match date) for a provider value."""
    if value in (None, ""):
        return None, fallback_date
    try:
        if isinstance(value, (int, float)):
            start = datetime.fromtimestamp(float(value), timezone.utc)
        else:
            start = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
        start = start.astimezone(timezone.utc)
    except (TypeError, ValueError, OSError):
        return None, fallback_date
    start_utc = start.isoformat(timespec="seconds").replace("+00:00", "Z")
    return start_utc, start.astimezone(ZURICH_TZ).date().isoformat()


def _default_scan_date(now: datetime | None = None) -> str:
    current = now or datetime.now(ZURICH_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=ZURICH_TZ)
    local_day = current.astimezone(ZURICH_TZ).date()
    return local_day.isoformat()


class ProviderFetchError(RuntimeError):
    """A failed response is not a valid empty scoreboard."""
    def __init__(self, issues, *, fixtures=()):
        self.issues = list(issues)
        self.fixtures = list(fixtures)
        super().__init__("; ".join(self.issues))


class _DailySources:
    """One worker run only. The two ESPN tours have separate scoreboards."""

    def __init__(self):
        from config_loader import load_sportstatsapi_key
        key = load_sportstatsapi_key()
        self.alternative = sportstats.Scoreboards(key) if key else None
        self.phase = "fixtures"
        self.blocked: set[str] = set()
        self.counts: Counter[str] = Counter()


_DAILY_SOURCES: ContextVar[_DailySources | None] = ContextVar("daily_sources", default=None)


def _private_matches(run, day, tour, *, results):
    prefix = f"{run.phase}:{sportstats.PROVIDER} {tour.lower()}"
    try:
        rows = run.alternative.read(day, tour, results=results,
                                    surface_parser=provider_surface, clock=_refresh_now)
    except sportstats.Unavailable as exc:
        run.counts[f"{prefix}:{exc}"] += 1
        raise ProviderFetchError([f"{sportstats.PROVIDER} {tour.lower()}: {exc}"]) from None
    run.counts[f"{prefix}:json"] += 1
    return rows


def _scoreboard_json(source: str, url: str):
    run = _DAILY_SOURCES.get()
    try:
        response = requests.get(url, headers=HEADERS, timeout=20)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        if run is not None:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if type(status) is not int or not 400 <= status <= 599:
                status = "invalid_json" if isinstance(exc, ValueError) else "transport"
            run.counts[f"{run.phase}:{source}:{status}"] += 1
            if status in (401, 403, 429):
                run.blocked.add(source)
        raise
    if run is not None:
        run.counts[f"{run.phase}:{source}:json"] += 1
    return payload


def _provider_issue(source: str, error: Exception) -> str:
    """Keep a bounded status or type without URLs, bodies or exception details."""
    if isinstance(error, requests.HTTPError):
        status = getattr(error.response, "status_code", None)
        if type(status) is int and 400 <= status <= 599:
            return f"{source}: HTTP {status}"
    return f"{source}: {type(error).__name__}"


class SettlementBatchError(RuntimeError):
    def __init__(self, issues, settled=0):
        self.issues = list(issues)
        self.settled = settled
        super().__init__("tennis result settlement failed")


def match_format(tour: str, tournament: str, catalog_best_of: int, fixture: dict) -> int:
    """Tour/draw rules, not an ATP catalogue silently applied to women.

    Explicit native Bo3/Bo5 and qualification labels are admitted only as
    observed metadata; no result-derived retrospective format is manufactured.
    """
    if tour not in ("ATP", "WTA"):
        raise ValueError("unknown singles tour")
    explicit = fixture.get("best_of")
    if explicit is not None and (type(explicit) is not int or explicit not in (3, 5)):
        raise ValueError("invalid native best-of")
    if tour == "WTA":
        if explicit == 5:
            raise ValueError("WTA singles cannot be Best-of-5")
        return 3
    qualifying = fixture.get("qualifying") is True or "qualif" in _norm(tournament)
    if qualifying:
        if explicit == 5:
            raise ValueError("qualification format conflicts with native Best-of-5")
        return 3
    return explicit if explicit is not None else catalog_best_of


def tournament_surface_map(year: int) -> dict:
    """normalized official name/location/slug -> (surface, best_of, name, indoor)."""
    path = cached_training_file("atp_tournaments.csv", DEFAULT_CACHE_DIR)
    df = pd.read_csv(path)
    df = df[df["year"] == year]
    mapping = {}
    for row in df.itertuples(index=False):
        best_of = 5 if row.series_category_id == "gs" else 3
        indoor = getattr(row, "indoor_outdoor", None) == "Indoor"
        for token in {row.name, row.location, row.slug}:
            key = _norm(token)
            if key:
                mapping[key] = (row.surface, best_of, row.name, indoor)
    return mapping


def resolve_surface(tournament_name: str, surfaces: dict):
    """(surface, best_of, official_name, indoor) or (None, 3, None, None)."""
    t_norm = _norm(tournament_name)
    for alias, official in TOURNAMENT_ALIASES.items():
        if alias in t_norm:
            hit = surfaces.get(_norm(official))
            if hit:
                return hit
    for key, val in surfaces.items():
        if key and key in t_norm:
            return val
    return None, 3, None, None


# ------------------------------------------------------------------- fixtures


def _sofascore_fixture_status(event: dict) -> str | None:
    status = str((event.get("status") or {}).get("type") or "").casefold()
    if status == "notstarted":
        return "scheduled"
    if status in {"cancelled", "canceled"}:
        return "cancelled"
    if status in {"inprogress", "finished"}:
        return "started"
    return None


def fetch_fixtures_sofascore(date: str, *, observe_status=None) -> list:
    url = f"https://api.sofascore.com/api/v1/sport/tennis/scheduled-events/{date}"
    payload = _scoreboard_json("SofaScore", url)
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise ProviderFetchError(["SofaScore: invalid scoreboard"])
    received_at = _refresh_now()
    fixtures = []
    for ev in payload.get("events", []):
        event_id = ev.get("id")
        if isinstance(event_id, bool) or not isinstance(event_id, int) or event_id <= 0:
            continue
        tournament = ev.get("tournament", {})
        category = (tournament.get("category") or {}).get("slug", "")
        if category not in ("atp", "wta"):
            continue
        status = _sofascore_fixture_status(ev)
        if status is not None and observe_status is not None:
            observe_status(
                fixture_source="SofaScore",
                provider_event_id=str(event_id),
                status=status,
                observed_at=received_at,
            )
        if status != "scheduled":
            continue
        start_utc, match_date = _start_metadata(ev.get("startTimestamp"), date)
        surface, indoor = provider_surface(
            ev.get("groundType") or tournament.get("groundType")
        )
        fixtures.append(
            {
                "tour": category.upper(),
                "tournament": tournament.get("name", ""),
                "player_a": ev.get("homeTeam", {}).get("name", ""),
                "player_b": ev.get("awayTeam", {}).get("name", ""),
                "match_date": match_date,
                "provider_event_id": str(event_id),
                "scheduled_start_utc": start_utc,
                "fixture_source": "SofaScore",
                "surface": surface,
                "indoor": indoor,
                # Preserve only supplied match metadata; match_format owns validation.
                **{name: ev[name] for name in ("best_of", "qualifying") if name in ev},
            }
        )
    return fixtures


def _espn_fixture_status(competition: dict) -> str | None:
    status = competition.get("status") or {}
    blob = json.dumps(status, ensure_ascii=False).casefold()
    if "cancelled" in blob or "canceled" in blob:
        return "cancelled"
    state = (status.get("type") or {}).get("state")
    if state == "pre":
        return "scheduled"
    if state in {"in", "post"}:
        return "started"
    return None


def fetch_fixtures_espn(date: str, *, observe_status=None) -> list:
    """ESPN scoreboard fallback (tournaments with nested match lists)."""
    fixtures = []
    errors = []
    for tour in ("atp", "wta"):
        try:
            events = _fetch_espn_events(tour, date)
        except ProviderFetchError as exc:
            errors.extend(exc.issues)
            continue
        received_at = _refresh_now()
        want_slug = "mens-singles" if tour == "atp" else "womens-singles"
        for ev in events:
            for grouping in ev.get("groupings", []):
                if grouping.get("grouping", {}).get("slug") != want_slug:
                    continue
                for comp in grouping.get("competitions", []):
                    event_id = comp.get("id")
                    if event_id is None or isinstance(event_id, bool) or not str(event_id).strip():
                        continue
                    status = _espn_fixture_status(comp)
                    if status is not None and observe_status is not None:
                        observe_status(
                            fixture_source="ESPN",
                            provider_event_id=str(event_id),
                            status=status,
                            observed_at=received_at,
                        )
                    if status != "scheduled":
                        continue
                    names = [
                        c.get("athlete", {}).get("displayName")
                        for c in comp.get("competitors", [])
                    ]
                    if len(names) != 2 or not all(names):
                        continue
                    start_utc, match_date = _start_metadata(comp.get("date"), date)
                    surface, indoor = provider_surface(
                        comp.get("groundType")
                        or comp.get("surface")
                        or ev.get("groundType")
                        or ev.get("surface")
                    )
                    fixture = {
                            "tour": tour.upper(),
                            "tournament": ev.get("name", ""),
                            "player_a": names[0],
                            "player_b": names[1],
                            "match_date": match_date,
                            "provider_event_id": str(event_id),
                            "scheduled_start_utc": start_utc,
                            "fixture_source": "ESPN",
                            "surface": surface,
                            "indoor": indoor,
                            **{name: comp[name] for name in ("best_of", "qualifying") if name in comp},
                        }
                    from tennis.live_context import active_worker
                    live_batch = active_worker()
                    if live_batch is not None:
                        live_batch.bind_fixture(fixture, tour=tour.upper(), tournament_id=ev.get("id"),
                            competition=comp, grouping_slug=want_slug)
                    fixtures.append(fixture)
    if errors:
        raise ProviderFetchError(errors, fixtures=fixtures)
    return fixtures


def _fetch_espn_events(tour: str, date: str) -> list:
    yyyymmdd = date.replace("-", "")
    url = (
        "https://site.api.espn.com/apis/site/v2/sports/tennis/"
        f"{tour}/scoreboard?dates={yyyymmdd}&limit=400"
    )
    try:
        payload = _scoreboard_json(f"ESPN {tour}", url)
        from context_sources.tennis_capture import observe_espn_response
        observe_espn_response(tour, payload)
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            raise ProviderFetchError([f"ESPN {tour}: invalid scoreboard"])
        return payload["events"]
    except (requests.RequestException, ValueError) as exc:
        from context_sources.tennis_capture import observe_espn_failure
        observe_espn_failure(tour)
        raise ProviderFetchError([_provider_issue(f"ESPN {tour}", exc)]) from None


def fetch_results_sofascore(date: str) -> list:
    """Return strictly evidenced SofaScore terminals for one schedule date."""
    url = f"https://api.sofascore.com/api/v1/sport/tennis/scheduled-events/{date}"
    try:
        payload = _scoreboard_json("SofaScore", url)
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            raise ProviderFetchError(["SofaScore: invalid results scoreboard"])
        events = payload["events"]
    except (requests.RequestException, ValueError) as exc:
        raise ProviderFetchError([_provider_issue("SofaScore", exc)]) from None
    result_observed_at = datetime.now(timezone.utc).isoformat()
    results = []
    for event in events:
        tournament = event.get("tournament") or {}
        category = (tournament.get("category") or {}).get("slug", "")
        if category not in ("atp", "wta"):
            continue
        event_id = event.get("id")
        if isinstance(event_id, bool) or not isinstance(event_id, int) or event_id <= 0:
            continue
        provider_event_id = str(event_id)
        player_a = str((event.get("homeTeam") or {}).get("name") or "").strip()
        player_b = str((event.get("awayTeam") or {}).get("name") or "").strip()
        if not provider_event_id or not player_a or not player_b:
            continue
        start_utc, match_date = _start_metadata(event.get("startTimestamp"), date)
        if match_date != date:
            continue
        status = event.get("status") or {}
        status_type = str(status.get("type") or "").strip().casefold()
        status_blob = json.dumps(status, ensure_ascii=False).casefold()
        is_retirement = any(
            token in status_blob
            for token in ("retired", "retirement", "ret.", "ret'd")
        )
        is_walkover = any(
            token in status_blob for token in ("walkover", "walk-over", "w/o")
        )
        if (
            is_retirement and is_walkover
            or any(token in status_blob for token in ("defaulted", "abandoned", "awarded"))
        ):
            continue
        common = {
            "provider_event_id": provider_event_id,
            "match_date": match_date,
            "scheduled_start_utc": start_utc,
            "player_a": player_a,
            "player_b": player_b,
            "result_observed_at": result_observed_at,
        }
        if is_retirement and status_type not in {"retired", "finished"}:
            continue
        if is_walkover and status_type not in {
            "walkover",
            "canceled",
            "cancelled",
            "finished",
        }:
            continue
        if is_retirement or is_walkover:
            winner_code = event.get("winnerCode")
            winner_is_a = winner_code == 1 and not isinstance(winner_code, bool)
            winner_known = not isinstance(winner_code, bool) and winner_code in (1, 2)
            home_sets = (event.get("homeScore") or {}).get("current")
            away_sets = (event.get("awayScore") or {}).get("current")
            sets_known = all(isinstance(value, int) and not isinstance(value, bool)
                             and value >= 0 for value in (home_sets, away_sets))
            if is_walkover:
                winner_known = sets_known = False
            results.append(
                {
                    **common,
                    "winner": (player_a if winner_is_a else player_b) if winner_known else None,
                    "winner_sets": (home_sets if winner_is_a else away_sets) if sets_known and winner_known else None,
                    "loser_sets": (away_sets if winner_is_a else home_sets) if sets_known and winner_known else None,
                    "player_a_sets": home_sets if sets_known else None,
                    "player_b_sets": away_sets if sets_known else None,
                    "completed_sets": home_sets + away_sets if sets_known else None,
                    "termination": "retirement" if is_retirement else "walkover",
                }
            )
            continue
        if status_type != "finished":
            continue
        winner_code = event.get("winnerCode")
        if isinstance(winner_code, bool) or winner_code not in (1, 2):
            continue
        home_sets = (event.get("homeScore") or {}).get("current")
        away_sets = (event.get("awayScore") or {}).get("current")
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (home_sets, away_sets)
        ):
            continue
        if (winner_code == 1 and home_sets <= away_sets) or (
            winner_code == 2 and away_sets <= home_sets
        ):
            continue
        winner_is_a = winner_code == 1
        results.append(
            {
                **common,
                "winner": player_a if winner_is_a else player_b,
                "winner_sets": home_sets if winner_is_a else away_sets,
                "loser_sets": away_sets if winner_is_a else home_sets,
                "termination": "normal",
            }
        )
    return results


def _espn_completed_sets(competitors: list) -> tuple[int | None, int | None]:
    """Count only explicit native set-winner pairs, never partial game scores.

    At least one completed set must be evidenced. Empty/missing/all-unmarked
    lines cannot prove zero completed sets. Unknown remains unknown.
    """
    lines = [item.get("linescores") for item in competitors]
    if any(not isinstance(value, list) for value in lines) or len(lines[0]) != len(lines[1]):
        return None, None
    sets = [0, 0]
    for a, b in zip(*lines):
        if not isinstance(a, Mapping) or not isinstance(b, Mapping):
            return None, None
        flags = a.get("winner"), b.get("winner")
        if ((flags[0] is True and flags[1] is False)
                or (flags[0] is False and flags[1] is True)):
            sets[0 if flags[0] else 1] += 1
        elif flags[0] is True and flags[1] is True:
            return None, None
    return tuple(sets) if sum(sets) else (None, None)


def fetch_results_espn(date: str, tour: str) -> list:
    """Return only unambiguous normal, retirement, or walkover terminals."""
    tour_slug = str(tour).lower()
    want_slug = "mens-singles" if tour_slug == "atp" else "womens-singles"
    results = []
    events = _fetch_espn_events(tour_slug, date)
    result_observed_at = datetime.now(timezone.utc).isoformat()
    for event in events:
        for grouping in event.get("groupings", []):
            if grouping.get("grouping", {}).get("slug") != want_slug:
                continue
            for comp in grouping.get("competitions", []):
                status_type = comp.get("status", {}).get("type", {})
                status_blob = json.dumps(
                    {
                        "status": comp.get("status", {}),
                        "notes": comp.get("notes", []),
                    },
                    ensure_ascii=False,
                ).casefold()
                retirement_tokens = (
                    "retired",
                    "retirement",
                    "ret.",
                    "ret'd",
                )
                walkover_tokens = (
                    "walkover",
                    "w/o",
                    "walk-over",
                )
                unsupported_tokens = (
                    "defaulted",
                    "abandoned",
                    "awarded",
                )
                is_retirement = any(
                    token in status_blob for token in retirement_tokens
                )
                is_walkover = any(token in status_blob for token in walkover_tokens)
                if (
                    status_type.get("state") != "post"
                    or status_type.get("completed") is not True
                    or (is_retirement and is_walkover)
                    or any(token in status_blob for token in unsupported_tokens)
                ):
                    continue
                competitors = comp.get("competitors", [])
                names = [
                    item.get("athlete", {}).get("displayName")
                    for item in competitors
                ]
                if len(competitors) != 2 or not all(names):
                    continue
                start_utc, match_date = _start_metadata(comp.get("date"), date)
                if match_date != date:
                    continue
                if is_retirement or is_walkover:
                    winners = [index for index, item in enumerate(competitors) if item.get("winner") is True]
                    winner_index = winners[0] if len(winners) == 1 else None
                    a_sets, b_sets = _espn_completed_sets(competitors)
                    if is_walkover:
                        winner_index = None
                        a_sets = b_sets = None
                    winner_sets = loser_sets = None
                    if winner_index is not None and a_sets is not None:
                        winner_sets, loser_sets = (a_sets, b_sets) if winner_index == 0 else (b_sets, a_sets)
                    results.append(
                        {
                            "provider_event_id": str(comp.get("id") or ""),
                            "match_date": match_date,
                            "scheduled_start_utc": start_utc,
                            "player_a": names[0],
                            "player_b": names[1],
                            "winner": names[winner_index] if winner_index is not None else None,
                            "winner_sets": winner_sets,
                            "loser_sets": loser_sets,
                            "player_a_sets": a_sets,
                            "player_b_sets": b_sets,
                            "completed_sets": a_sets + b_sets if a_sets is not None else None,
                            "termination": (
                                "retirement" if is_retirement else "walkover"
                            ),
                            "result_observed_at": result_observed_at,
                        }
                    )
                    continue
                if status_type.get("name") != "STATUS_FINAL":
                    continue
                winners = [
                    item for item in competitors if item.get("winner") is True
                ]
                if len(winners) != 1:
                    continue
                winner_sets = sum(
                    1
                    for line in winners[0].get("linescores", [])
                    if line.get("winner") is True
                )
                loser = next(
                    item
                    for item in competitors
                    if item.get("winner") is not True
                )
                loser_sets = sum(
                    1
                    for line in loser.get("linescores", [])
                    if line.get("winner") is True
                )
                if winner_sets < 2:
                    continue
                results.append(
                    {
                        "provider_event_id": str(comp.get("id") or ""),
                        "match_date": match_date,
                        "scheduled_start_utc": start_utc,
                        "player_a": names[0],
                        "player_b": names[1],
                        "winner": winners[0].get("athlete", {}).get("displayName"),
                        "winner_sets": winner_sets,
                        "loser_sets": loser_sets,
                        "termination": "normal",
                        "result_observed_at": result_observed_at,
                    }
                )
    return results


def auto_settle_completed(today: str | None = None) -> int:
    """Settle old explicit terminals through their exact fixture provider."""
    local_today = today or datetime.now(ZURICH_TZ).date().isoformat()
    recovered = shadow.recover_open_side_settlements()
    if recovered:
        print(f"Abrechnungsabdeckung: {json.dumps({'recovered_set_markets': recovered})}")
    pending = [
        row
        for row in shadow.pending_predictions()
        if row["match_date"] < local_today
        and not any(
            "TBD" in str(player).upper()
            for player in (row["player_a"], row["player_b"])
        )
    ]
    # These old originals were built with the wrong tour format. A normal WTA
    # final cannot prove a Best-of-5 prediction, and rewriting that original to
    # Best-of-3 would retroactively change its model contract. Keep the rows and
    # their money/result history untouched, but do not repeatedly request their
    # results or report the known original-format mismatch as a live API error.
    unscorable = [
        row for row in pending
        if row.get("tour") == "WTA"
        and type(row.get("best_of")) is int
        and row["best_of"] == 5
    ]
    if unscorable:
        print("Abrechnungsabdeckung: " + json.dumps({
            "reason": "unscorable_original_format",
            "tour": "WTA",
            "best_of": 5,
            "count": len(unscorable),
            "sample_prediction_ids": [row["id"] for row in unscorable[:5]],
            "originals_unchanged": True,
        }, ensure_ascii=True, sort_keys=True))
        pending = [
            row for row in pending
            if not (row.get("tour") == "WTA"
                    and type(row.get("best_of")) is int
                    and row["best_of"] == 5)
        ]
    if not pending:
        return 0

    result_cache = {}
    settled = 0
    errors = []
    run = _DAILY_SOURCES.get()
    for row in sorted(pending, key=lambda item: item["match_date"], reverse=True):
        fixture_source = str(row.get("fixture_source") or "").strip().casefold()
        if fixture_source == "sofascore":
            source = "SofaScore"
        elif fixture_source == "espn" and str(row["tour"]).upper() in {"ATP", "WTA"}:
            source = f"ESPN {str(row['tour']).lower()}"
        elif fixture_source == sportstats.PROVIDER.casefold() and row.get("tour") in {"ATP", "WTA"}:
            if run is None or run.alternative is None:
                continue
            if row["match_date"] < (date.fromisoformat(local_today) - timedelta(days=3)).isoformat():
                run.counts["results:SportStatsAPI:outside_window"] += 1
                continue
            source = f"{sportstats.PROVIDER} {row['tour'].lower()}"
        else:
            continue
        cache_key = (source, row["match_date"])
        if cache_key not in result_cache:
            if run is not None and source in run.blocked:
                # Count once per unfetched scoreboard, not once per prediction.
                counter = f"results:{source}:deferred"
                run.counts[counter] += 1
                if run.counts[counter] == 1:
                    errors.append({"reason": "result_source_deferred", "source": source})
                result_cache[cache_key] = []
                continue
            try:
                if fixture_source == sportstats.PROVIDER.casefold():
                    results = _private_matches(run, row["match_date"], row["tour"], results=True)
                elif fixture_source == "sofascore":
                    results = fetch_results_sofascore(row["match_date"])
                else:
                    results = fetch_results_espn(row["match_date"], str(row["tour"]).upper())
                result_cache[cache_key] = results
            except ProviderFetchError as exc:
                result_cache[cache_key] = []
                errors.append({"reason": "result_source_failed", "issues": exc.issues})
        row_players = {
            normalize_player_name(row["player_a"]),
            normalize_player_name(row["player_b"]),
        }
        event_id = str(row.get("provider_event_id") or "").strip()
        if not event_id:
            continue
        match = next(
            (
                result
                for result in result_cache[cache_key]
                if result["provider_event_id"] == event_id
            ),
            None,
        )
        if match is None:
            continue
        if fixture_source == sportstats.PROVIDER.casefold() and (
            sportstats.utc_start(match["scheduled_start_utc"]) != sportstats.utc_start(row.get("scheduled_start_utc"))
            or row.get("best_of") != 2 * match["winner_sets"] - 1
            or not row.get("sportstats_players_v1")
            or {(str(row[k]).strip().casefold(), pid) for k, pid in zip(
                ("player_a", "player_b"), row["sportstats_players_v1"])}
            != {(match[k].casefold(), pid) for k, pid in zip(
                ("player_a", "player_b"), match["sportstats_players_v1"])}
        ):
            continue
        match_players = {
            normalize_player_name(str(match.get("player_a") or "")),
            normalize_player_name(str(match.get("player_b") or "")),
        }
        if match_players != row_players:
            continue
        termination = str(match.get("termination") or "").strip().casefold()
        result_observed_at = match.get("result_observed_at")
        if not isinstance(result_observed_at, (datetime, str)):
            continue
        if termination in {"retirement", "walkover"}:
            winner = None
            player_a_sets = player_b_sets = None
            if termination == "retirement":
                native_winner = match.get("winner")
                if native_winner is not None:
                    winner_key = normalize_player_name(native_winner)
                    winner = next((name for name in (row["player_a"], row["player_b"])
                                   if normalize_player_name(name) == winner_key), None)
                    if winner is None:
                        continue  # contradictory winner evidence, never manufacture void
                if match.get("player_a_sets") is not None and match.get("player_b_sets") is not None:
                    pair = (match["player_a_sets"], match["player_b_sets"])
                    if normalize_player_name(match["player_a"]) != normalize_player_name(row["player_a"]):
                        pair = pair[::-1]
                    player_a_sets, player_b_sets = pair
                elif winner is not None:
                    pair = (match.get("winner_sets"), match.get("loser_sets"))
                    if winner == row["player_b"]:
                        pair = pair[::-1]
                    player_a_sets, player_b_sets = pair
            try:
                shadow.settle(
                    row["id"],
                    winner,
                    ret_set=match.get("completed_sets") if termination == "retirement" else None,
                    player_a_sets=player_a_sets,
                    player_b_sets=player_b_sets,
                    termination=termination,
                    result_observed_at=result_observed_at,
                    settle_set_markets=True,
                )
            except (TypeError, ValueError) as exc:
                errors.append({"prediction_id": row["id"], "reason": "settlement_rejected", "error_type": type(exc).__name__})
                continue
            if termination == "retirement":
                from tennis.settlement_policy import match_winner_status
                completed_sets = match.get("completed_sets")
                if player_a_sets is not None and player_b_sets is not None:
                    completed_sets = player_a_sets + player_b_sets
                if match_winner_status(termination, winner, completed_sets,
                        rule=shadow.RETIREMENT_RULE) == "non_evaluable":
                    print("Abrechnungsabdeckung: " + json.dumps({
                        "reason": "non_evaluable_retirement", "prediction_id": row["id"],
                        "winner_observed": winner is not None,
                        "completed_sets_observed": completed_sets is not None,
                        "payout_evaluated": False,
                    }, sort_keys=True))
            settled += 1
            continue
        if termination != "normal":
            continue
        winner_key = normalize_player_name(match["winner"])
        if winner_key == normalize_player_name(row["player_a"]):
            winner = row["player_a"]
            player_a_sets = match["winner_sets"]
            player_b_sets = match["loser_sets"]
        elif winner_key == normalize_player_name(row["player_b"]):
            winner = row["player_b"]
            player_a_sets = match["loser_sets"]
            player_b_sets = match["winner_sets"]
        else:
            continue
        try:
            shadow.settle(
                row["id"],
                winner,
                termination="normal",
                result_observed_at=result_observed_at,
                player_a_sets=player_a_sets,
                player_b_sets=player_b_sets,
                match_duration_minutes=match.get("duration_minutes"),
                settle_set_markets=True,
            )
        except (TypeError, ValueError) as exc:
            errors.append({"prediction_id": row["id"], "reason": "settlement_rejected", "error_type": type(exc).__name__})
            continue
        settled += 1
    if errors:
        raise SettlementBatchError(errors, settled=settled)
    return settled


def fetch_fixtures(date: str, *, observe_status=None) -> list:
    try:
        return fetch_fixtures_sofascore(date, observe_status=observe_status)
    except ProviderFetchError as exc:
        primary_issues = exc.issues
    except (requests.RequestException, ValueError) as exc:
        primary_issues = [_provider_issue("SofaScore", exc)]
    try:
        return fetch_fixtures_espn(date, observe_status=observe_status)
    except ProviderFetchError as exc:
        issues = primary_issues + exc.issues
        run = _DAILY_SOURCES.get()
        if run is not None and run.alternative is None and not exc.fixtures:
            run.counts["fixtures:SportStatsAPI:not_configured"] += 1
        if run is None or run.alternative is None or exc.fixtures:
            raise ProviderFetchError(issues, fixtures=exc.fixtures) from None
    fixtures = []
    private_issues = []
    for tour in ("ATP", "WTA"):
        try:
            fixtures.extend(_private_matches(run, date, tour, results=False))
        except ProviderFetchError as exc:
            private_issues.extend(exc.issues)
    if len({fx["provider_event_id"] for fx in fixtures}) != len(fixtures):
        raise ProviderFetchError(issues + ["SportStatsAPI: ambiguous match"]) from None
    if observe_status is not None:
        received = _refresh_now()
        for fx in fixtures:
            observe_status(fixture_source=fx["fixture_source"], provider_event_id=fx["provider_event_id"],
                           status="scheduled", observed_at=received)
    if private_issues:
        raise ProviderFetchError(issues + private_issues, fixtures=fixtures)
    return fixtures


def _refresh_now() -> datetime:
    return datetime.fromtimestamp(time.time(), timezone.utc)


def _model_record(state) -> dict:
    scope = getattr(state, "tour_scope", "legacy-combined")
    return {
        "status": "legacy" if scope == "legacy-combined" else "available",
        "artifact_hash": getattr(state, "artifact_hash", None),
        "built_at": datetime.fromtimestamp(
            state.built_at, timezone.utc
        ).isoformat(),
        "training_cutoff": getattr(state, "training_cutoff", None),
        "stats_through": state.stats_through,
        "stats_through_kind": getattr(
            state, "stats_through_kind", "tournament_start_proxy"
        ),
        "tour_scope": scope,
    }


def _load_models(
    tours,
    *,
    decision_cutoff: datetime,
    allow_legacy_model: bool = False,
    context_path: Path | None = None,
) -> tuple[dict, dict, list]:
    states = {}
    records = {}
    errors = []
    requested = set(tours)
    from tennis.live_context import active_worker
    live_batch = active_worker()
    context_options = {"path": live_batch.path} if live_batch is not None else (
        {"path": context_path} if context_path is not None else {})
    for tour in ("ATP", "WTA"):
        if tour not in requested:
            continue
        try:
            state = load_tour_state(
                tour,
                allow_legacy=allow_legacy_model,
                decision_cutoff=decision_cutoff,
                **context_options,
            )
            states[tour] = state
            records[tour] = _model_record(state)
        except Exception as exc:
            records[tour] = {
                "status": "unavailable",
                "error_type": type(exc).__name__,
            }
            errors.append({
                "tour": tour,
                "reason": "cached_tour_state_unavailable",
                "error_type": type(exc).__name__,
            })
    return states, records, errors


def _reader_status(states: dict, errors: list, *, success: str) -> str:
    if errors:
        return "partial" if states else "unavailable"
    return success


def refresh_pending_predictions(
    *,
    db_path: str | Path | None = None,
    as_of: datetime | None = None,
    minimum_interval: timedelta = timedelta(hours=2),
    allow_legacy_model: bool = False,
    append_observed_at: datetime | None = None,
) -> dict:
    """Refresh due pending fixtures from the existing state without network I/O.

    This is the lightweight worker path, not the daily data pipeline. It never
    downloads, builds, fits, settles, or modifies prices. Fixture metadata is
    the latest stored observation; newly scheduled/changed fixtures still
    come from the fixture scan. ``stats_through`` always remains the actual
    cached model's training cutoff, not this refresh timestamp.

    All consumers read the same appended model revision. An unavailable state
    or invalid fixture leaves the previous immutable observation intact and is
    explicitly reported; a refresh is not represented as a fresh provider check.
    """
    if not isinstance(minimum_interval, timedelta) or minimum_interval.total_seconds() < 0:
        raise ValueError("minimum_interval must be a non-negative timedelta")
    checked_at = _refresh_now() if as_of is None else datetime.fromtimestamp(utc_epoch(as_of), timezone.utc)
    rows = shadow.latest_predictions(db_path, as_of=checked_at)
    result = {
        "status": "unchanged", "checked": len(rows), "due": 0,
        "refreshed": 0, "skipped": 0, "errors": [], "native_unavailable": [],
        "checked_at": checked_at.isoformat(), "completed_at": checked_at.isoformat(),
        "fixture_source": "stored_pending_fixtures", "provider_checked": False,
        "models": {},
    }
    # Several historical model versions can reference the same event. Refresh
    # it once using its latest stored fixture metadata, never once per version.
    by_event = {}
    local_today = checked_at.astimezone(ZURICH_TZ).date()
    for row in rows:
        try:
            try:
                start = utc_epoch(row.get("scheduled_start_utc"))
            except (TypeError, ValueError):
                # Old unstarted legacy rows can lack a usable kickoff/identity.
                # Their calendar date only excludes past rows; it never supplies
                # a fabricated kickoff or overrides an explicit future start.
                if date.fromisoformat(row.get("match_date")) < local_today:
                    result["skipped"] += 1
                    continue
                raise
            if start <= checked_at.timestamp():
                result["skipped"] += 1
                continue
            source = str(row.get("fixture_source") or "").strip()
            event_id = str(row.get("provider_event_id") or "").strip()
            players = (str(row.get("player_a") or "").strip(), str(row.get("player_b") or "").strip())
            if not source or not event_id or not all(players) or any("TBD" in p.upper() for p in players):
                raise ValueError("incomplete fixture identity")
            if row.get("tour") not in ("ATP", "WTA") or type(row.get("best_of")) is not int or row["best_of"] not in (3, 5):
                raise ValueError("unverified tour or match format")
            event_key = (source.casefold(), event_id)
            old = by_event.get(event_key)
            if old is None or utc_epoch(row["created_utc"]) > utc_epoch(old["created_utc"]):
                by_event[event_key] = row
        except (TypeError, ValueError, KeyError):
            result["skipped"] += 1
            result["errors"].append({"prediction_id": row.get("id"), "reason": "invalid_fixture_metadata"})
    if not by_event:
        return result
    # One actual decision boundary governs all tour artifacts selected for this
    # worker run. A later manifest is ineligible even if its state was built early.
    modeled_at = _refresh_now() if as_of is None else checked_at
    from tennis.live_context import LiveWorker, NativeFixtureUnavailable, has_stored_context
    live_batch = None
    if any(has_stored_context(row) for row in by_event.values()):
        from runtime_paths import CONTEXT_MODEL_DB_PATH
        live_batch = LiveWorker(CONTEXT_MODEL_DB_PATH,
            source_transport="tennis-live-indexed-source-v1")
    model_options = {"context_path": live_batch.path} if live_batch is not None else {}
    states, result["models"], model_errors = _load_models(
        (row["tour"] for row in by_event.values()),
        decision_cutoff=modeled_at,
        allow_legacy_model=allow_legacy_model,
        **model_options,
    )
    result["errors"].extend(model_errors)
    try:
        workload = shadow.workload_history(db_path)
    except Exception as exc:
        result["status"] = _reader_status(states, result["errors"], success="unavailable")
        result["errors"].append({"reason": "cached_history_unavailable", "error_type": type(exc).__name__})
        return result
    due = []
    for row in by_event.values():
        state = states.get(row["tour"])
        interval_due = (
            checked_at.timestamp() - utc_epoch(row["created_utc"])
            >= minimum_interval.total_seconds()
        )
        artifact_changed = False
        if state is not None:
            try:
                context = json.loads(row.get("context_json") or "{}")
                previous_hash = (context.get("model_inputs") or {}).get(
                    "model_artifact_hash"
                )
            except (TypeError, ValueError, AttributeError):
                previous_hash = None
            artifact_changed = previous_hash != getattr(state, "artifact_hash", None)
        if interval_due or artifact_changed:
            due.append(row)
    result["due"] = len(due)
    if not due:
        result["status"] = _reader_status(states, result["errors"], success="unchanged")
        return result
    for row in due:
        state = states.get(row["tour"])
        if state is None:
            result["skipped"] += 1
            continue
        if utc_epoch(row["scheduled_start_utc"]) <= modeled_at.timestamp():
            result["skipped"] += 1
            continue
        try:
            previous_fixture = row
            context = json.loads(row.get("context_json") or "{}")
            model_inputs = context.get("model_inputs") or {}
            indoor = model_inputs.get("indoor")
            if indoor is not None and type(indoor) is not bool:
                indoor = None
            surface = row.get("surface")
            originals = []
            point_originals = []
            capture_options = {}
            if live_batch is not None and has_stored_context(row):
                row = live_batch.bind_pending(row, decision_at=modeled_at)
                if utc_epoch(row["scheduled_start_utc"]) <= modeled_at.timestamp():
                    result["skipped"] += 1
                    continue
                if not live_batch.wants_original(row, state):
                    raise ValueError("native context refresh requires the actual separate tour model")
                capture_options = {"original_capture": originals.append,
                    "point_original_capture": point_originals.append}
            prediction = predict_match(
                state, row["player_a"], row["player_b"],
                surface if surface in ("Hard", "Clay", "Grass", "Carpet") else None,
                match_format(row["tour"], str(row.get("tournament") or ""), row["best_of"], {}),
                tour=row["tour"], indoor=indoor,
                as_of=modeled_at, workload_history=workload,
                **capture_options,
            )
            from tennis.surface_evidence import build_surface_evidence
            if (surface_evidence := build_surface_evidence(state, prediction)) is not None:
                prediction.context_evidence["surface_evidence"] = surface_evidence
            from tennis.customer_facts import attach_customer_statistics
            attach_customer_statistics(prediction, workload, tour=row["tour"])
            if row.get("fixture_source") == sportstats.PROVIDER:
                prediction.context_evidence["sportstats_players_v1"] = context["sportstats_players_v1"]
            # Do not append a pre-start prediction after the event has started
            # while a slow computation was running.
            finished_at = _refresh_now() if as_of is None else checked_at
            if utc_epoch(row["scheduled_start_utc"]) <= finished_at.timestamp():
                result["skipped"] += 1
                continue
            store_options = dict(provider_event_id=str(row["provider_event_id"]),
                scheduled_start_utc=row["scheduled_start_utc"],
                fixture_source=row["fixture_source"], modeled_at=modeled_at,
                append_observed_at=append_observed_at,
                expected_model_revision_id=previous_fixture.get("model_revision_id"),
                expected_match_date=previous_fixture["match_date"],
                expected_scheduled_start_utc=previous_fixture["scheduled_start_utc"],
                db_path=db_path,
            )
            if originals:
                live_batch.enqueue(row, state, prediction, originals, decision_at=modeled_at,
                    kwargs=store_options, result=result, success_counter="refreshed",
                    point_originals=point_originals)
                continue
            shadow.store_prediction(row["match_date"], row["tour"], row.get("tournament"), prediction, **store_options)
            result["refreshed"] += 1
        except NativeFixtureUnavailable as exc:
            result["skipped"] += 1
            result["native_unavailable"].append({"prediction_id": row.get("id"), **exc.detail})
        except shadow.FixtureNotRefreshable:
            result["skipped"] += 1
        except Exception as exc:
            result["errors"].append({"prediction_id": row.get("id"), "reason": "prediction_refresh_failed", "error_type": type(exc).__name__})
    if live_batch is not None:
        live_batch.finish()
    result["completed_at"] = (_refresh_now() if as_of is None else checked_at).isoformat()
    result["status"] = _reader_status(states, result["errors"],
        success="partial" if result["native_unavailable"] else "complete")
    return result


# ----------------------------------------------------------------------- main


def scan_fixtures(
    scan_date: str,
    fixtures: list,
    *,
    decision_at: datetime,
    db_path: str | Path | None = None,
    surfaces: dict | None = None,
    workload_history=None,
    allow_legacy_model: bool = False,
    append_observed_at: datetime | None = None,
) -> dict:
    """Score stored fixture observations with one state selection per tour."""
    decision_at = datetime.fromtimestamp(utc_epoch(decision_at), timezone.utc)
    surfaces = tournament_surface_map(int(scan_date[:4])) if surfaces is None else surfaces
    workload_history = (
        shadow.workload_history(db_path)
        if workload_history is None
        else workload_history
    )
    requested_tours = {
        fixture.get("tour")
        for fixture in fixtures
        if fixture.get("tour") in ("ATP", "WTA")
    }
    states, model_records, errors = _load_models(
        requested_tours,
        decision_cutoff=decision_at,
        allow_legacy_model=allow_legacy_model,
    )
    result = {
        "status": "complete",
        "checked": len(fixtures),
        "stored": 0,
        "skipped": 0,
        "errors": errors,
        "models": model_records,
        "decision_at": decision_at.isoformat(),
    }
    from tennis.live_context import active_worker
    live_batch = active_worker()
    for fx in fixtures:
        tour = fx.get("tour")
        if tour not in ("ATP", "WTA"):
            result["skipped"] += 1
            result["errors"].append({
                "reason": "invalid_fixture_metadata",
                "error_type": "ValueError",
            })
            continue
        state = states.get(tour)
        if state is None:
            result["skipped"] += 1
            continue
        try:
            if not fx["player_a"] or not fx["player_b"] or "TBD" in (
                fx["player_a"], fx["player_b"]
            ):
                result["skipped"] += 1
                continue
            if fx.get("scheduled_start_utc") and utc_epoch(
                fx["scheduled_start_utc"]
            ) <= decision_at.timestamp():
                result["skipped"] += 1
                continue
            catalog_surface, best_of, _, catalog_indoor = resolve_surface(
                fx["tournament"], surfaces
            )
            best_of = match_format(tour, fx["tournament"], best_of, fx)
            surface = merge_surface(fx.get("surface"), catalog_surface)
            indoor = fx.get("indoor")
            if indoor is None:
                indoor = catalog_indoor
            originals = []
            point_originals = []
            capture_options = ({"original_capture": originals.append,
                "point_original_capture": point_originals.append}
                if live_batch is not None and live_batch.wants_original(fx, state) else {})
            pred = predict_match(
                state,
                fx["player_a"],
                fx["player_b"],
                surface,
                best_of,
                tour=tour,
                indoor=indoor,
                as_of=decision_at,
                workload_history=workload_history,
                **capture_options,
            )
            from tennis.surface_evidence import build_surface_evidence
            if (surface_evidence := build_surface_evidence(state, pred)) is not None:
                pred.context_evidence["surface_evidence"] = surface_evidence
            from tennis.customer_facts import attach_customer_statistics
            attach_customer_statistics(pred, workload_history, tour=tour)
            if fx.get("fixture_source") == sportstats.PROVIDER:
                pred.context_evidence["sportstats_players_v1"] = fx["sportstats_players_v1"]
            store_options = dict(provider_event_id=fx.get("provider_event_id") or None,
                scheduled_start_utc=fx.get("scheduled_start_utc"), fixture_source=fx.get("fixture_source"),
                modeled_at=decision_at, append_observed_at=append_observed_at, db_path=db_path)
            if live_batch is not None:
                live_batch.enqueue(fx, state, pred, originals, decision_at=decision_at,
                    kwargs=store_options, result=result, point_originals=point_originals)
                continue
            row_id = shadow.store_prediction(fx["match_date"], tour, fx["tournament"], pred, **store_options)
            if row_id > 0:
                result["stored"] += 1
        except shadow.FixtureNotRefreshable:
            result["skipped"] += 1
        except Exception as exc:
            result["errors"].append({
                "tour": tour,
                "provider_event_id": fx.get("provider_event_id"),
                "reason": "prediction_scan_failed",
                "error_type": type(exc).__name__,
            })
    result["status"] = _reader_status(
        states,
        result["errors"],
        success="complete",
    )
    return result


# Owner 28.10.2026 (Gesamtaudit D3/D5): a forecast case excluded with a diagnosis
# (context_models.tennis_live_source.LiveCaseAdmissionExceeded) is a data status of
# the day. The run stays successful, so the OnFailure alert of betboy-tennis.service
# fires for operational errors only; the diagnosis stays in the journal.
DIAGNOSED_EXCLUSION_REASONS = frozenset({"live_case_raw_admission_exceeded"})


def operational_final_errors(errors) -> list:
    """Final forecast errors that mean an operational failure (not a diagnosed exclusion)."""
    return [error for error in errors
            if not (isinstance(error, Mapping) and error.get("reason") in DIAGNOSED_EXCLUSION_REASONS)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("date", nargs="?", default=_default_scan_date())
    parser.add_argument(
        "--allow-legacy-model",
        action="store_true",
        help="explicit migration bridge to the trusted combined pickle",
    )
    args = parser.parse_args()
    from context_sources.tennis_capture import capture_tennis_worker
    from tennis.live_context import live_worker
    with live_worker(source_transport="tennis-live-indexed-source-v1", progress=lambda record: print(
            "Tennis-Abschluss: " + json.dumps(record, ensure_ascii=True), flush=True)) as batch:
        with capture_tennis_worker(path=batch.path) as capture:
            batch.attach_capture(capture)
            result = _run_daily(args)
            print(f"Kontext-Empfang beendet: {len(capture.pending)} Spielbeobachtungen; Speicherung beginnt")
        print("Kontext-Empfang gespeichert; gemeinsame Prognosen werden abgeschlossen")
        batch.finish()
    report = capture.report()
    print(f"Kontext-Capture: {report['status']}")
    print("Kontext-Aufnahme: " + json.dumps({
        "issues": report["issues"],
        "coverage_gaps": report.get("coverage_gaps", []),
        "excluded_competitions": report.get("excluded_competitions", {}),
        "retired_outcome_events": report.get("retired_outcome_events", []),
        "native_unavailable_outcome_events": report.get("native_unavailable_outcome_events", []),
        "unresolved_outcome_events": report.get("unresolved_outcome_events", []),
        "identity_conflict_outcome_events": report.get("identity_conflict_outcome_events", []),
    }, ensure_ascii=True, sort_keys=True))
    final_errors = []
    if batch.pending:
        results = list({id(item["result"]): item["result"] for item in batch.pending}.values())
        print(f"Nach Datenempfang gespeichert: {sum(item['stored'] for item in results)} neue Predictions")
        final_errors = [error for item in results for error in item["errors"]]
        if final_errors:
            print("Prognose-Abschluss mit Teildaten: " + json.dumps(final_errors, ensure_ascii=True))
        print("Shadow-Stand:", shadow.summary())
    reported_data_gaps = {
        "native-outcome-unavailable": report.get("unresolved_outcome_events", []),
        "native-outcome-identity-conflict": report.get("identity_conflict_outcome_events", []),
    }
    fatal_issues = [issue for issue in report["issues"] if not reported_data_gaps.get(issue)]
    operational = operational_final_errors(final_errors)
    if final_errors and not operational:
        print("Prognose-Abschluss: nur diagnostizierte Fallausschlüsse; der Lauf gilt als erfolgreich")
    return 1 if fatal_issues or operational else result


def _run_daily(args) -> int:
    """Give today's schedule priority, then settle before reading workload."""
    date = args.date
    print(f"=== TENNIS DAILY SCAN {date} ===")
    operational_errors = []
    run = _DailySources()
    token = _DAILY_SOURCES.set(run)
    try:
        try:
            fixtures = fetch_fixtures(date, observe_status=shadow.record_fixture_status)
        except ProviderFetchError as exc:
            fixtures = exc.fixtures
            operational_errors.append({"reason": "fixture_source_failed", "issues": exc.issues})
        run.phase = "results"
        try:
            settled = auto_settle_completed()
        except SettlementBatchError as exc:
            settled = exc.settled
            operational_errors.extend(exc.issues)
    finally:
        _DAILY_SOURCES.reset(token)
        # The pipeline keeps only the last 2500 chars of stdout + stderr.
        print("Tennis-Quellen: " + json.dumps(run.counts, sort_keys=True), file=sys.stderr, flush=True)
    print(f"Automatisch erfasste Terminalergebnisse (nicht auswertbare Fälle separat): {settled}")

    surfaces = tournament_surface_map(int(date[:4]))
    print(f"Fixtures (ATP/WTA Singles, noch nicht gestartet): {len(fixtures)}\n")
    result = scan_fixtures(
        date,
        fixtures,
        decision_at=_refresh_now(),
        surfaces=surfaces,
        allow_legacy_model=args.allow_legacy_model,
    )
    result["errors"].extend(operational_errors)
    for tour, record in result["models"].items():
        print(
            f"Modell {tour}: {record['status']}; "
            f"{record.get('stats_through_kind')}={record.get('stats_through')}; "
            f"artifact_hash={record.get('artifact_hash')}; "
            f"error_type={record.get('error_type')}"
        )
    if result["errors"]:
        print("Scan-Fehler: " + json.dumps(result["errors"], ensure_ascii=True, sort_keys=True))
    if "prepared" in result:
        print(f"\nVorbereitet: {result['prepared']} Predictions; Speicherung nach Datenempfang")
    else:
        print(f"\nGespeichert: {result['stored']} neue Predictions (Duplikate uebersprungen)")
        print("Shadow-Stand:", shadow.summary())
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
