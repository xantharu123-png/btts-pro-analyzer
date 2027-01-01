"""Price-free model cards and separate pre-match set handicap price receipts."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from statistics import median
from zoneinfo import ZoneInfo

from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS, validate_decimal_odds
from runtime_paths import atomic_write_text
from volleyball_model import Game, lead_markets, set_markets


_ZONE = ZoneInfo("Europe/Zurich")
_MARKETS = {(m.kind, m.side, m.line) for m in set_markets(.5)}
_PRICE_SCHEMA = "volleyball-set-prices-v1"
_FLOOR = Decimal(str(MINIMUM_RECOMMENDED_DECIMAL_ODDS))


def _read(path):
    if path.is_symlink():
        raise ValueError("untrusted path")
    if not path.exists():
        return {}
    if path.stat().st_size > 4_000_000:
        raise ValueError("volleyball history too large")
    data = json.loads(path.read_bytes())
    if data["schema"] != "volleyball-offers-v1" or not isinstance(data["rows"], dict):
        raise ValueError("invalid volleyball history")
    for key, row in data["rows"].items():
        game = _game(row)
        when = datetime.fromisoformat(row["offered_at"])
        if (key != str(game.game_id) or not when < game.kickoff or when.astimezone(_ZONE).date() != game.day
                or tuple(row["market"]) not in _MARKETS or not .5 < row["p"] <= 1
                or ("shown_at" in row and not when <= datetime.fromisoformat(row["shown_at"]) < game.kickoff)
                or (game.periods and datetime.fromisoformat(row["final_at"]) <= game.kickoff)):
            raise ValueError("invalid volleyball receipt")
    return data["rows"]


def _game(row):
    i, league, season, start, h, a = row["fixture"]
    return Game(i, league, season, datetime.fromisoformat(start), h, a, row["home"], row["away"],
                tuple(tuple(pair) for pair in row.get("periods", ())))


def _fixture(g):
    return [g.game_id, g.league_id, g.season, g.kickoff.isoformat(), g.home_id, g.away_id]


def capture(path, cards, finals, observed, *, price_packets=None):
    from wettfinder_automation import _quote_publication_lock
    with _quote_publication_lock(path):
        return _capture(path, cards, finals, observed, price_packets)


def _capture(path, cards, finals, observed, price_packets):
    rows = _read(path)
    new = linked = 0
    receipts = {}
    for card in cards:
        g = card.game
        if (g.day != observed.astimezone(_ZONE).date() or not card.observed_at <= observed < g.kickoff
                or str(g.game_id) in rows):
            continue
        leads = lead_markets(card.forecast, card.markets)
        if not leads:
            continue
        m = leads[0]
        rows[str(g.game_id)] = dict(fixture=_fixture(g), home=g.home_name, away=g.away_name,
                                   market=[m.kind, m.side, m.line], p=m.probability, offered_at=observed.isoformat())
        if m.kind == "set_handicap" and price_packets is not None:
            key = str(g.game_id)
            receipts[key] = _receipt(rows[key], card.observed_at, price_packets.get(g))
        new += 1
    for game in finals:
        row = rows.get(str(game.game_id))
        if (not row or row["fixture"] != _fixture(game) or game.status != "FT"
                or game.kickoff >= observed or _game(row).periods == game.periods):
            continue
        row.update(periods=game.periods, final_at=observed.isoformat())
        linked += 1
    if new or linked:
        atomic_write_text(path, json.dumps(dict(schema="volleyball-offers-v1", rows=rows), allow_nan=False))
    result = dict(new=new, linked=linked)
    if receipts:
        try:
            _store_prices(path, receipts)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            # Never drop the model capture or the final when prices are unavailable.
            result["set_prices"] = "unavailable"
    return result


def _price_rows(path):
    if path.is_symlink():
        raise ValueError("untrusted price path")
    if not path.exists():
        return {}
    if path.stat().st_size > 8_000_000:
        raise ValueError("volleyball price history too large")
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or data.get("schema") != _PRICE_SCHEMA
            or not isinstance(data.get("rows"), dict)):
        raise ValueError("invalid volleyball price history")
    return data["rows"]


def _store_prices(path, receipts):
    # Under the model archive's lock. No replacement or later fill of a missing quote.
    target = path.with_suffix(".set_prices.json")
    rows = _price_rows(target)
    for key, receipt in receipts.items():
        rows.setdefault(key, receipt)
    atomic_write_text(target, json.dumps(dict(schema=_PRICE_SCHEMA, rows=rows), allow_nan=False))


def _binding(row, receipt):
    # Detect mixed revisions, not authentication. Exclude later renders and results.
    identity = [row[k] for k in ("fixture", "market", "p", "offered_at")]
    raw = json.dumps([_PRICE_SCHEMA, identity, receipt], sort_keys=True, allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def _receipt(row, modeled, packet):
    received, updated, books = packet or (None, None, {})
    exact = books.get(tuple(row["market"]), {})
    record = dict(modeled_at=modeled.isoformat(), received_at=received and received.isoformat(),
                  updated_at=updated and updated.isoformat(),
                  books=[[book, str(odd)] for book, odd in sorted(exact.items())])
    return dict(record=record, binding=_binding(row, record))


def _price(row, receipt):
    """Same first publication, same selection; never synthesize a median offer."""
    if receipt is None:
        return "no_receipt", None
    try:
        record = receipt["record"]
        if receipt["binding"] != _binding(row, record):
            return "invalid_receipt", None
        if record["received_at"] is None:
            return "no_game_odds", None
        if record["updated_at"] is None:
            return "invalid_packet", None
        modeled, received, updated = (datetime.fromisoformat(record[k])
                                      for k in ("modeled_at", "received_at", "updated_at"))
        offered = datetime.fromisoformat(row["offered_at"])
        if not modeled <= received <= offered or not offered - timedelta(hours=24) <= updated <= received:
            return "invalid_time", None
        books = {}
        for book, odd in record["books"]:
            if type(book) is not int or book <= 0 or book in books:
                return "invalid_receipt", None
            books[book] = Decimal(str(validate_decimal_odds(odd)))
        if not books:
            return "no_exact_price", None
        if median(books.values()) < _FLOOR:
            return "below_floor", None
        return "quoted", books[min(k for k, value in books.items() if value >= _FLOOR)]
    except (ValueError, TypeError, KeyError, OverflowError):
        return "invalid_receipt", None


def mark_rendered(cards, now, path=None):
    """Record only the first real render of the exact pre-start model lead."""
    from runtime_paths import RUNTIME_STATE_DIR
    from wettfinder_automation import _quote_publication_lock
    path = path or RUNTIME_STATE_DIR / "volleyball_offers.json"
    if not path.is_file():
        return
    with _quote_publication_lock(path):
        rows = _read(path)
        changed = False
        for card in cards:
            row = rows.get(str(card.provider_event_id))
            if not row or "shown_at" in row:
                continue
            g = _game(row)
            kind, side, line = row["market"]
            if (card.key == f"volleyball:{g.game_id}:{kind}:{side}:{line}" and card.model_probability == row["p"]
                    and (card.home_team_id, card.away_team_id) == (g.home_id, g.away_id)
                    and card.scheduled_start == g.kickoff.isoformat()
                    and datetime.fromisoformat(row["offered_at"]) <= now < g.kickoff):
                row["shown_at"] = now.isoformat()
                changed = True
        if changed:
            atomic_write_text(path, json.dumps(dict(schema="volleyball-offers-v1", rows=rows), allow_nan=False))


def _won(game, kind, side, line):
    home, away = game.home_sets, game.away_sets
    if kind == "total_sets":
        return (home + away > line) == (side == "over")
    if kind == "first_set":
        home, away = game.periods[0]
    margin = home - away if side == "home" else away - home
    return margin + (line or 0) > 0


def _performance(path, first, last, cutoff):
    for row in _read(path).values():
        g = _game(row)
        if first <= g.day <= last and datetime.fromisoformat(row["offered_at"]) <= cutoff:
            outcome = "open"
            if g.periods and datetime.fromisoformat(row["final_at"]) <= cutoff:
                outcome = "win" if _won(g, *row["market"]) else "loss"
            shown = "shown_at" in row and datetime.fromisoformat(row["shown_at"]) <= cutoff
            yield row, dict(event_id=g.game_id, market=row["market"], probability=row["p"],
                            result=outcome, rendered=shown)


def performance(path, first, last, cutoff):
    return [item for _, item in _performance(path, first, last, cutoff)]


def _wilson95(hits, n):
    if not n:
        return None
    z = 1.959963984540054
    center = hits + z*z/2
    radius = z * (hits * (1 - hits/n) + z*z/4)**.5
    return [round(bound / (n + z*z), 6) for bound in (center - radius, center + radius)]


def _summary(rows):
    settled = [r for r in rows if r["result"] in ("win", "loss")]
    priced = [r for r in settled if r["odd"] is not None]
    coverage = Counter(r["status"] for r in rows)
    hits = sum(r["result"] == "win" for r in settled)
    priced_hits = sum(r["result"] == "win" for r in priced)
    net = sum((r["odd"] if r["result"] == "win" else 0) - 1 for r in priced)
    return dict(n=len(settled), hits=hits, hit_wilson95=_wilson95(hits, len(settled)),
                open=len(rows) - len(settled), quoted=coverage["quoted"],
                missing=len(rows) - coverage["quoted"], coverage=dict(coverage),
                priced=len(priced), priced_hits=priced_hits, priced_hit_wilson95=_wilson95(priced_hits, len(priced)),
                net=float(net) if priced else None, roi=round(float(net / len(priced)), 6) if priced else None)


def _by_line(rows):
    lines = defaultdict(list)
    for row in rows:
        _, side, line = row["market"]
        lines[f"{side}:{line:+.1f}"].append(row)
    return dict(**_summary(rows), by_line={k: _summary(v) for k, v in sorted(lines.items())})


def set_handicap_review(path, first, last, cutoff):
    """One unit per settled lead, lowest eligible book ID, offered and actually shown."""
    if cutoff.utcoffset() is None or first > last:
        raise ValueError("invalid volleyball review window")
    try:
        receipts = _price_rows(path.with_suffix(".set_prices.json"))
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        receipts = None
    rows = []
    for row, item in _performance(path, first, last, cutoff):
        if item["market"][0] == "set_handicap":
            if receipts is None:
                status, odd = "archive_unavailable", None
            else:
                status, odd = _price(row, receipts.get(str(item["event_id"])))
            rows.append(dict(item, status=status, odd=odd))
    return dict(source="api-sports-volleyball", as_of=cutoff.isoformat(),
                first=None if first == date.min else first.isoformat(), through=last.isoformat(),
                price_policy="first_offer_median_floor_lowest_eligible_book_id", floor=float(_FLOOR),
                offered=_by_line(rows), shown=_by_line([r for r in rows if r["rendered"]]))
