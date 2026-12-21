"""Compact, price-free model cards. Only the daily worker can add games or results."""
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from runtime_paths import atomic_write_text
from volleyball_model import Game, set_markets


_ZONE = ZoneInfo("Europe/Zurich")
_MARKETS = {(m.kind, m.side, m.line) for m in set_markets(.5)}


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


def capture(path, cards, finals, observed):
    from wettfinder_automation import _quote_publication_lock
    with _quote_publication_lock(path):
        return _capture(path, cards, finals, observed)


def _capture(path, cards, finals, observed):
    rows = _read(path)
    new = linked = 0
    for card in cards:
        g = card.game
        if (g.day != observed.astimezone(_ZONE).date() or not card.observed_at <= observed < g.kickoff
                or str(g.game_id) in rows or not card.markets or card.markets[0].probability <= .5):
            continue
        m = card.markets[0]  # validated, floor-filtered ordering from read_volleyball
        rows[str(g.game_id)] = dict(fixture=_fixture(g), home=g.home_name, away=g.away_name,
                                   market=[m.kind, m.side, m.line], p=m.probability, offered_at=observed.isoformat())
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
    return dict(new=new, linked=linked)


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


def performance(path, first, last, cutoff):
    result = []
    for row in _read(path).values():
        g = _game(row)
        if first <= g.day <= last and datetime.fromisoformat(row["offered_at"]) <= cutoff:
            outcome = "open"
            if g.periods and datetime.fromisoformat(row["final_at"]) <= cutoff:
                outcome = "win" if _won(g, *row["market"]) else "loss"
            shown = "shown_at" in row and datetime.fromisoformat(row["shown_at"]) <= cutoff
            result.append(dict(event_id=g.game_id, market=row["market"], probability=row["p"],
                               result=outcome, rendered=shown))
    return result
