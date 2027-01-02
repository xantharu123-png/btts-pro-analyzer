"""Prospective paper chains: tie the first volleyball lead to its exact book offers."""
from datetime import date
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS, validate_decimal_odds
from consumer_tip_history import _hash, _utc
from runtime_paths import atomic_write_text
import volleyball_history as history
from volleyball_model import Market, lead_markets

_SCHEMA = "volleyball-chain-v1"
_PROVIDER = "api-sports-volleyball"
_ZONE = ZoneInfo("Europe/Zurich")
_INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError)


def _records(path):
    if path.is_symlink() or path.stat().st_size > 8_000_000:
        raise ValueError("untrusted volleyball chain archive")
    data = json.loads(path.read_bytes())
    if data["schema"] != _SCHEMA or not isinstance(data["rows"], dict):
        raise ValueError("invalid volleyball chain archive")
    return data["rows"]


def _binding(row, model):
    # Neither UI renders, subsequent finals nor prices belong to a prediction.
    return _hash([_SCHEMA, model, {k: row[k] for k in ("fixture", "home", "away", "market", "p", "offered_at")}])


def _offers(packet, row, modeled, offered):
    if not packet or not modeled <= packet["fetched"] <= offered or packet["updated"] > packet["fetched"]:
        return {}
    offers = {}
    for book, price in packet["prices"].get(tuple(row["market"]), {}).items():
        odd = validate_decimal_odds(price)
        if odd >= MINIMUM_RECOMMENDED_DECIMAL_ODDS:
            offers[f"{_PROVIDER}:{book}"] = dict(
                odds=odd, bookmaker=packet["names"][book], clock="provider",
                observed_at=_utc(packet["updated"]).isoformat(), fetched_at=_utc(packet["fetched"]).isoformat())
    return offers


def _sealed_offers(record, row):
    """Bad prices cannot invalidate an independently bound original model."""
    try:
        offers = record["offers"]
        if not isinstance(offers, dict) or record["binding"] != _hash([record["forecast_id"], offers]):
            return {}
        modeled, offered = _utc(record["model"]["modeled_at"]), _utc(row["offered_at"])
        for book, point in offers.items():
            source, _, number = book.partition(":")
            fetched = _utc(point["fetched_at"])
            if (source != _PROVIDER or not number.isascii() or not number.isdecimal() or number.startswith("0")
                    or point["clock"] != "provider" or not isinstance(point["bookmaker"], str)
                    or not point["bookmaker"].strip() or type(point["odds"]) is not float
                    or validate_decimal_odds(point["odds"]) < MINIMUM_RECOMMENDED_DECIMAL_ODDS
                    or not modeled <= fetched <= offered or _utc(point["observed_at"]) > fetched):
                return {}
        return offers
    except _INVALID:
        return {}


def capture_publication(path, cards, observed, version, packets):
    """Under the regular publication lock; no historical fill or changes to existing receipts."""
    target = path.with_suffix(".chain.json")
    records = _records(target) if target.exists() else {}
    rows = history._read(path)
    new = priced = 0
    for card in cards:
        game = card.game
        key = str(game.game_id)
        row = rows.get(key)
        leads = lead_markets(card.forecast, card.markets)
        if (not row or key in records or row["offered_at"] != observed.isoformat()
                or not card.observed_at <= observed < game.kickoff or not leads
                or history._fixture(game) != row["fixture"]
                or (game.home_name, game.away_name) != (row["home"], row["away"])
                or Market(*row["market"], row["p"]) != leads[0]):
            continue
        fit = {k: v for k, v in vars(card.forecast).items() if k not in ("markets", "scorelines")}
        fit["latest_day"] = fit["latest_day"].isoformat()
        model = dict(version=version, modeled_at=_utc(card.observed_at).isoformat(), fit_id=_hash(fit))
        forecast_id = _binding(row, model)
        offers = _offers(packets.get(game), row, card.observed_at, observed)
        records[key] = dict(model=model, forecast_id=forecast_id, offers=offers,
                            binding=_hash([forecast_id, offers]))
        new += 1
        priced += bool(offers)
    if new:
        atomic_write_text(target, json.dumps(dict(schema=_SCHEMA, rows=records), allow_nan=False))
    return dict(status="completed", new=new, priced=priced)


def _leg(row, record, game, at):
    from wettfinder_surface import _volleyball_selection

    model = record["model"]
    forecast_id = _binding(row, model)
    modeled, offered = _utc(model["modeled_at"]), _utc(row["offered_at"])
    names = [f"volleyball:name:{' '.join(n.casefold().split())}" for n in (game.home_name, game.away_name)]
    if (record["forecast_id"] != forecast_id or model["version"] != "volleyball-daily-v3"
            or not modeled <= offered <= at < game.kickoff or modeled.astimezone(_ZONE).date() != game.day
            or names[0] == names[1] or type(row["p"]) is not float):
        raise ValueError("unbound volleyball lead")
    kind, side, line = row["market"]
    return dict(
        sport="volleyball", event_key=f"volleyball:{_PROVIDER}:{game.game_id}",
        event_label=f"{game.home_name} – {game.away_name}", market_key=f"VOLLEYBALL_{kind.upper()}",
        selection=_volleyball_selection(game, Market(kind, side, line, row["p"])),
        starts_at=_utc(game.kickoff).isoformat(), modeled_at=modeled.isoformat(),
        probability=row["p"], model_version=model["version"], forecast_id=forecast_id,
        participants=[f"volleyball:id:{_PROVIDER}:{i}" for i in (game.home_id, game.away_id)],
        participant_names=names, aliases=[f"volleyball:fixture:{game.game_id}"],
        signal_key=f"volleyball:{game.game_id}:{kind}:{side}:{line}", reason="volleyball-model-publication")


def legs(directory, day, now):
    """First actual model leads, not proof of UI renders. Ignore next-day previews."""
    try:
        now = _utc(now)
        if isinstance(day, str):
            day = date.fromisoformat(day)
        if now.astimezone(_ZONE).date() != day:
            return []
        path = Path(directory) / "volleyball_offers.json"
        records = _records(path.with_suffix(".chain.json"))
        rows = history._read(path)
    except _INVALID:
        return []
    pool = []
    for key, row in rows.items():
        try:
            game = history._game(row)
            if game.day != day or game.kickoff <= now or game.periods or key not in records:
                continue
            record = records[key]
            leg = _leg(row, record, game, now)
            pool.append(dict(leg, offers=_sealed_offers(record, row)))
        except _INVALID:
            continue
    return sorted(pool, key=lambda leg: (leg["starts_at"], leg["event_key"]))


def outcome(directory, leg, captured, cutoff):
    """Only native, complete, exactly matched best-of-five finals. Never infer a cancellation."""
    try:
        captured, cutoff = _utc(captured), _utc(cutoff)
        key = leg["event_key"].rsplit(":", 1)[-1]
        path = Path(directory) / "volleyball_offers.json"
        row = history._read(path)[key]
        game = history._game(row)
        if not game.periods or not game.kickoff < _utc(row["final_at"]) <= cutoff:
            return "UNRESOLVED"
        original = _leg(row, _records(path.with_suffix(".chain.json"))[key], game, captured)
        if any(leg[k] != value for k, value in original.items()):
            return "UNRESOLVED"
        return "WIN" if history._won(game, *row["market"]) else "LOSS"
    except _INVALID:
        return "UNRESOLVED"
