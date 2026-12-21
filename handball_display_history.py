"""First rendered Handball cards and exact outcome evidence, without prices."""

from datetime import date, datetime, time, timedelta, timezone
import json
import logging
from math import sqrt
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from consumer_tip_history import (
    EVENT_LEAD_SURFACES, HANDBALL_DISPLAY_INVENTORY, HANDBALL_OFFERS, MAX_VISIBLE_LEADS, _utc,
    read_tip_publications, record_tip_publication,
)
from handball_publication import _modal_side
from runtime_paths import RUNTIME_STATE_DIR
from scanners.api_handball import HANDBALL_LEAGUES


LOG = logging.getLogger(__name__)
DISPLAY_SURFACE = EVENT_LEAD_SURFACES[HANDBALL_DISPLAY_INVENTORY]
_POLICY = "handball-render-v1"
_OFFER_POLICY = "handball-offer-v1"
_ZONE = ZoneInfo("Europe/Zurich")
_PROFILES = {league.code: league for league in HANDBALL_LEAGUES}
_NATIVE_ID = re.compile(r"([A-Z]{2}):([1-9][0-9]{0,18}):([0-9]{4}):([1-9][0-9]{0,18})")
_DATA_BYTES_LIMIT = 1024 * 1024
_SIDES = {"home", "draw", "away"}


def _event(value):
    if not isinstance(value, str) or (parsed := _NATIVE_ID.fullmatch(value)) is None:
        raise ValueError("invalid_handball_event")
    country = parsed[1]
    league, season, game = map(int, parsed.groups()[1:])
    profile = _PROFILES.get(country)
    if (profile is None or not (1900 <= season <= 9998) or max(league, game) >= 2**63
            or profile.pinned_id not in (None, league)):
        raise ValueError("invalid_handball_event")
    return country, league, season, game


def _render_row(pick, observed):
    event = pick.event_id
    _, league, season, _ = _event(event)
    fixture = pick.fixture
    start, decided = _utc(pick.starts_at), _utc(pick.decided_at)
    if (not isinstance(fixture, tuple) or len(fixture) != 5
            or any(type(v) is not int or not (0 < v < 2**63) for v in fixture[:4])
            or fixture[:2] != (league, season) or fixture[2] == fixture[3]
            or _utc(fixture[4]) != start or not decided <= observed < start
            or start.astimezone(_ZONE).date() != observed.astimezone(_ZONE).date()
            or _utc(pick.expires_at) <= observed or pick.side not in _SIDES):
        raise ValueError("unproven_handball_display")
    event_key = f"handball:{event}"
    return dict(event_key=event_key, candidate_id=event_key, sport="handball", market_key="HANDBALL_1X2",
                selection=pick.side, starts_at=start, modeled_at=decided, home_team=pick.home,
                away_team=pick.away, home_id=fixture[2], away_id=fixture[3],
                fixture_source="api-handball", provider_event_id=event, probability=pick.probability)


def record_handball_display(selections, *, as_of, db_path=None):
    """Record only page-rendered, pre-start cards, once per native game."""
    return _capture(selections, as_of, db_path, offered=False)


def record_handball_offers(selections, *, as_of, db_path=None):
    """Separate pre-start model inventory: never proof of an actual render."""
    return _capture(selections, as_of, db_path, offered=True)


def _capture(selections, as_of, db_path, *, offered):
    empty = {"status": "unchanged", "recorded_tips": 0}
    try:
        clock = _utc(as_of)
        rows = {}
        for pick in selections:
            try:
                row = _render_row(pick, clock)
            except (AttributeError, TypeError, ValueError, OverflowError):
                continue
            key = row["event_key"]
            previous = rows.setdefault(key, row)
            if previous != row:
                raise ValueError("conflicting_handball_display")
            if not offered and len(rows) > MAX_VISIBLE_LEADS:
                raise ValueError("too_many_handball_cards")
        if not rows:
            return empty
        target = RUNTIME_STATE_DIR / "consumer_tips.db" if db_path is None else Path(db_path)
        if offered:
            keys = list(rows)
            count = 0
            for i in range(0, len(keys), MAX_VISIBLE_LEADS):
                page = keys[i:i+MAX_VISIBLE_LEADS]
                saved = record_tip_publication(target, surface=HANDBALL_OFFERS,
                    rows=[rows[k] for k in page], event_lead_candidates=page, as_of=clock,
                    policy_version=_OFFER_POLICY, leads_only=True)
                if saved['status'] not in ('recorded', 'unchanged') or saved.get('skipped_tips'):
                    return dict(status="partial", recorded_tips=count)
                count += saved['recorded_tips']
            return dict(status="recorded" if count else "unchanged", recorded_tips=count)
        result = record_tip_publication(target, surface=HANDBALL_DISPLAY_INVENTORY,
            rows=rows.values(), event_lead_candidates=rows, as_of=clock, policy_version=_POLICY, leads_only=True)
        if result["status"] in {"rejected", "unavailable"} or result.get("errors"):
            LOG.warning("Handball display archive missed a capture (%s)", result["status"])
        return result
    except (AttributeError, TypeError, ValueError, OSError, OverflowError) as exc:
        LOG.warning("Handball display archive missed a capture (%s)", type(exc).__name__)
        return dict(empty, status="unavailable")


def _read_state(directory, country, season):
    from handball_pilot import _path
    path = _path(datetime(season, 8, 1, tzinfo=_ZONE), country, directory)
    try:
        with path.open("rb") as handle:
            raw = handle.read(_DATA_BYTES_LIMIT + 1)
        if len(raw) > _DATA_BYTES_LIMIT:
            return {}
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _exact_result(state, tip, game, league, season, captured, cutoff):
    """Require the original model and a corroborating native end score."""
    try:
        forecast = state["forecasts"][str(game)]
        start, decided = _utc(tip["starts_at"]), _utc(tip["modeled_at"])
        fixture = forecast["fixture"]
        side, p = tip["selection"], forecast["p"]
        native = state["study_input"]
        observed = _utc(native["observed_at"])
        if (type(native["version"]) is not int or native["version"] != 1 or len(fixture) != 5
                or any(type(v) is not int for v in fixture[:4])
                or fixture[:4] != [league, season, tip["home_id"], tip["away_id"]] or _utc(fixture[4]) != start
                or not decided <= captured < start <= observed <= cutoff or _utc(forecast["decided_at"]) != decided
                or _modal_side(p) != side or p[side] != tip["probability"]):
            return "unresolved"
        matches = [entry for entry in native["games"] if isinstance(entry, list) and entry and entry[0] == game]
        if len(matches) != 1:
            return "unresolved"
        identity, kickoff, home, away, hs, aws = matches[0]
        if (any(type(v) is not int for v in (identity, home, away, hs, aws))
                or home != tip["home_id"] or away != tip["away_id"] or _utc(kickoff) != start
                or min(hs, aws) < 0):
            return "unresolved"
        actual = "home" if hs > aws else "away" if hs < aws else "draw"
        if forecast["result"] != actual:
            return "unresolved"
        return "win" if actual == side else "loss"
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return "unresolved"


def _wilson(wins, n):
    if not n:
        return None
    p, z = wins / n, 1.959963984540054
    denominator = 1 + z*z/n
    center = (p + z*z/(2*n)) / denominator
    radius = z * sqrt((p*(1-p) + z*z/(4*n))/n) / denominator
    return [max(0.0, center-radius), min(1.0, center+radius)]


def build_handball_display_performance(history_db=None, *, directory=None, from_day, through_day, as_of=None,
                                       offered=False):
    """Read first rendered cards and matching terminal evidence; never query a sport API."""
    first, last = (date.fromisoformat(value) if isinstance(value, str) else value
                   for value in (from_day, through_day))
    if type(first) is not date or type(last) is not date or not 0 <= (last-first).days <= 90:
        raise ValueError("invalid_handball_report_window")
    cutoff = _utc(as_of if as_of is not None else datetime.now(timezone.utc))
    lower = datetime.combine(first, time.min, _ZONE)
    upper = min(cutoff, datetime.combine(last + timedelta(days=1), time.min, _ZONE))
    root = Path(directory) if directory is not None else RUNTIME_STATE_DIR
    path = root / "consumer_tips.db" if history_db is None else Path(history_db)
    surface = EVENT_LEAD_SURFACES[HANDBALL_OFFERS] if offered else DISPLAY_SURFACE
    policy = _OFFER_POLICY if offered else _POLICY
    pubs = read_tip_publications(path, since=lower, until=upper, surface=surface) if lower < upper else []
    rows, states = [], {}
    for publication in pubs:
        tip, = publication["tips"]
        captured = _utc(publication["first_observed_at"])
        try:
            country, league, season, game = _event(tip["provider_event_id"])
            start = _utc(tip["starts_at"])
            if (tip["event_key"] != f"handball:{tip['provider_event_id']}" or tip["sport"] != "handball"
                    or tip["market_key"] != "HANDBALL_1X2" or tip.get("fixture_source") != "api-handball"
                    or tip["selection"] not in _SIDES or publication.get("policy_version") != policy
                    or not all(isinstance(tip.get(role), str) for role in ("home_team", "away_team"))
                    or not all(type(tip.get(role)) is int for role in ("home_id", "away_id"))
                    or start.astimezone(_ZONE).date() != captured.astimezone(_ZONE).date()):
                continue
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            continue
        slot = country, season
        if slot not in states:
            states[slot] = _read_state(root, country, season)
        result = _exact_result(states[slot], tip, game, league, season, captured, cutoff)
        rows.append(dict(event_id=tip["provider_event_id"], home=tip["home_team"], away=tip["away_team"],
                         starts_at=tip["starts_at"], shown_at=publication["first_observed_at"],
                         selection=tip["selection"], probability=tip["probability"], result=result))
    wins, losses = (sum(row["result"] == outcome for row in rows) for outcome in ("win", "loss"))
    n = wins + losses
    if offered:
        for row in rows:
            row['offered_at'] = row.pop('shown_at')
    return dict(from_day=first.isoformat(), through_day=last.isoformat(),
                **{('offered' if offered else 'displayed'): len(rows)},
                settled=n, wins=wins, losses=losses, unresolved=len(rows)-n,
                hit_rate=wins/n if n else None, wilson95=_wilson(wins, n), rows=rows)
