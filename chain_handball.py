"""Handball 1X2 chain inputs and isolated price receipts; no provider calls."""
from datetime import date
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS, validate_decimal_odds
from consumer_tip_history import _hash, _utc
from handball_display_history import _event, _exact_result, _render_row
from handball_model_study import parse_season_results
from handball_pilot import _path, _season
from handball_publication import (
    _league_snapshot, _model_pick, _name, _price_after_revision, _time,
    validate_handball_model_publication,
)
from runtime_paths import atomic_write_text
from scanners.api_handball import HANDBALL_LEAGUES


_ZURICH = ZoneInfo("Europe/Zurich")
_MODEL = "handball-1x2-v1"
_INVALID = (KeyError, TypeError, ValueError, OverflowError, AttributeError)
_IDENTITY = ("sport", "event_key", "event_label", "market_key", "selection", "starts_at", "modeled_at",
             "probability", "model_version", "participants", "participant_names", "aliases", "signal_key")


def _original(event, row):
    # A changed non-winning probability or schedule revision is also a different original.
    model = {k: row[k] for k in ("fixture", "p", "decided_at", "revision_confirmed_at", "strength_split") if k in row}
    return _hash([_MODEL, event, model])


def _binding(leg, row):
    return _hash([{k: leg[k] for k in _IDENTITY}, _original(leg["event_key"], row)])


def _offers(row, pick, now):
    source, fetched = _time(row.get("price_source_at")), _time(row.get("price_observed_at"))
    books = row.get("odds")
    if (not isinstance(books, dict) or source is None or fetched is None
            or not source <= fetched <= now or fetched < pick.decided_at
            or not _price_after_revision(row, source, pick.decided_at)
            or len({" ".join(name.casefold().split()) for name in books}) != len(books)):
        return {}
    offers = {}
    index = ("home", "draw", "away").index(pick.side)
    for name, values in books.items():
        if (not _name(name) or not isinstance(values, list) or len(values) != 3
                or any(type(v) not in (float, int) for v in values)):
            continue
        try:
            price = [validate_decimal_odds(v) for v in values][index]
        except (ValueError, OverflowError):
            continue
        if price >= MINIMUM_RECOMMENDED_DECIMAL_ODDS:
            # API-Handball archives exact names, not bookmaker numbers.
            offers[f"api-handball:{name}"] = dict(
                odds=price, bookmaker=name, observed_at=_utc(source).isoformat(),
                fetched_at=_utc(fetched).isoformat(), clock="provider")
    return offers


def _extra_path(directory, profile):
    # Legacy consumers enumerate season snapshots at the top level.
    return Path(directory) / "chain_handball" / f"{profile.code.lower()}.json"


def _read_extra(path):
    if path.parent.is_symlink():
        return {}
    data = _league_snapshot(path)
    if (not isinstance(data, dict) or set(data) != {"version", "packets", "digest"}
            or type(data["version"]) is not int or data["version"] != 1
            or not isinstance(data["packets"], dict)):
        return {}
    packets = data["packets"]
    try:
        if data["digest"] == _hash(packets) and all(
                isinstance(group, list) and all(
                    isinstance(p, dict) and set(p) == {"price_source_at", "price_observed_at", "odds"}
                    for p in group) for group in packets.values()):
            return packets
    except _INVALID + (RecursionError,):
        pass
    return {}


def _first_offers(pick, row, now, packets):
    offers = _offers(row, pick, now)
    for packet in packets:
        for book, offer in _offers(dict(row, **packet), pick, now).items():
            offers.setdefault(book, offer)
    return offers


def retain_prices(directory, profile, state, markets, fetched):
    """Called under the pilot lock. Only keep new books for active original models."""
    publication, forecasts = state["model_publication"], state["forecasts"]
    validate_handball_model_publication(publication, forecasts)
    if publication["league_code"] != profile.code or publication["season"] != _season(fetched):
        return
    path = _extra_path(directory, profile)
    old, packets = _read_extra(path), {}
    for key, receipt in publication["rows"].items():
        row = forecasts[key]
        pick = _model_pick(profile, publication["league_id"], publication["season"], key, row, receipt, fetched)
        if not pick:
            continue
        original = _original(f"handball:{pick.event_id}", row)
        previous = list(old.get(original, []))
        if market := markets.get(int(key)):
            first = _first_offers(pick, row, fetched, previous)
            packet = dict(price_source_at=market.updated_at.isoformat(), price_observed_at=fetched.isoformat(),
                          odds={name: list(values) for name, values in market.bookmakers.items()})
            added = _offers(dict(row, **packet), pick, fetched).keys() - first.keys()
            if added:
                packet["odds"] = {k: v for k, v in packet["odds"].items() if f"api-handball:{k}" in added}
                previous.append(packet)
        if previous:
            packets[original] = previous
    if packets != old:
        raw = json.dumps(dict(version=1, packets=packets, digest=_hash(packets)), allow_nan=False, sort_keys=True)
        if len(raw) <= 1024 * 1024:
            atomic_write_text(path, raw)


def _leg(pick, row, now, extra):
    tip = _render_row(pick, now)
    leg = dict(
        sport="handball", event_key=tip["event_key"], event_label=f"{pick.home} – {pick.away}",
        market_key=tip["market_key"], selection=pick.side, probability=float(pick.probability),
        starts_at=tip["starts_at"].isoformat(), modeled_at=tip["modeled_at"].isoformat(),
        model_version=_MODEL, signal_key=tip["candidate_id"], reason="handball-model-publication",
        participants=[f"handball:id:api-handball:{i}" for i in pick.fixture[2:4]],
        participant_names=["handball:name:" + " ".join(n.casefold().split()) for n in (pick.home, pick.away)],
        aliases=["handball:api-handball:" + pick.event_id.rsplit(":", 1)[1]],
    )
    packets = extra.get(_original(leg["event_key"], row), [])
    return dict(leg, forecast_id=_binding(leg, row), offers=_first_offers(pick, row, now, packets))


def legs(directory, day, now):
    """One offered model card per game, whether priced or not; no proof of a page view."""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if os.getenv("BETBOY_HANDBALL_PILOT") != "1" or now.utcoffset() is None or day != now.astimezone(_ZURICH).date():
        return []
    pool = []
    season = _season(now)
    for profile in HANDBALL_LEAGUES:
        try:
            state = _league_snapshot(_path(now, profile.code, directory))
            if not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 3:
                continue
            forecasts, publication = state["forecasts"], state["model_publication"]
            validate_handball_model_publication(publication, forecasts)
            if publication["league_code"] != profile.code or publication["season"] != season:
                continue
            extra = _read_extra(_extra_path(directory, profile))
            for key, receipt in publication["rows"].items():
                row = forecasts[key]
                pick = _model_pick(profile, publication["league_id"], season, key, row, receipt, now)
                if pick and pick.starts_at.astimezone(_ZURICH).date() == day:
                    pool.append(_leg(pick, row, now, extra))
        except _INVALID:
            continue
    return sorted(pool, key=lambda leg: (leg["starts_at"], leg["event_key"]))


def outcome(directory, leg, captured, cutoff):
    """No inferred voids: an absent or rescheduled game is not a verified result."""
    try:
        captured, cutoff = _utc(captured), _utc(cutoff)
        country, league, season, game = _event(leg["event_key"].removeprefix("handball:"))
        if (leg["sport"] != "handball" or leg["market_key"] != "HANDBALL_1X2"
                or leg["model_version"] != _MODEL or _season(captured) != season):
            return "UNRESOLVED"
        state = _league_snapshot(_path(captured, country, directory))
        if not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 3:
            return "UNRESOLVED"
        row = state["forecasts"][str(game)]
        profile = next(p for p in HANDBALL_LEAGUES if p.code == country)
        if (leg["forecast_id"] != _binding(leg, row)
                or not parse_season_results(state["study_input"], as_of=cutoff, season=season, league_clock=profile.clock)):
            return "UNRESOLVED"
        tip = dict(leg, home_id=row["fixture"][2], away_id=row["fixture"][3])
        return _exact_result(state, tip, game, league, season, captured, cutoff).upper()
    except _INVALID + (IndexError,):
        return "UNRESOLVED"
