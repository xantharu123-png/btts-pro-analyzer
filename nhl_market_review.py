"""Prospective NHL line study. Only consumes already matched API-Hockey packets."""

from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import logging
import math
import re
import sqlite3
from statistics import median

from betting_math import (
    MINIMUM_RECOMMENDED_DECIMAL_ODDS as FLOOR,
    validate_decimal_odds,
)
from football_form_comparison import _open, _path
from market_consensus import FLOOR_PRICE_MAX_AGE
from nhl_markets import Forecast
from scanners.completed_history import utc_time

DB = "nhl_lines_v1.db"
PROFILE_SINCE = datetime(2026, 12, 28, 8, tzinfo=timezone.utc)
TOTALS_SINCE = datetime(2027, 1, 1, 16, tzinfo=timezone.utc)
UNDERDOG_TOTALS = ("other:over:1.5", "other:over:2.5")
UNDERDOG_LINES = ("other:+1.5", *UNDERDOG_TOTALS)
_APP = 0x42424E4C
_TABLES = (
    """CREATE TABLE games (
        identity TEXT PRIMARY KEY, recorded TEXT NOT NULL, model TEXT NOT NULL
    ) WITHOUT ROWID""",
    """CREATE TABLE offers (
        identity TEXT NOT NULL, fetched TEXT NOT NULL, api_game INTEGER NOT NULL,
        books TEXT NOT NULL, PRIMARY KEY(identity,fetched)
    ) WITHOUT ROWID""",
)


@contextmanager
def _database(folder, *, write=False):
    path = _path(folder / DB, create=write)
    if not path:
        yield None
        return
    with closing(_open(path, "rwc" if write else "ro", timeout=0.5)) as db, db:
        if write:
            size = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(f"PRAGMA max_page_count={128 * 1024 * 1024 // size}")
            db.execute("BEGIN IMMEDIATE")
        schema = tuple(
            r[0]
            for r in db.execute("SELECT sql FROM sqlite_master ORDER BY name LIMIT 3")
        )
        app = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if write and (app, version, schema) == (0, 0, ()):
            for table in _TABLES:
                db.execute(table)
            db.execute(f"PRAGMA application_id={_APP}")
            db.execute("PRAGMA user_version=1")
        elif (app, version, schema) != (_APP, 1, _TABLES):
            raise ValueError("invalid NHL market ledger")
        yield db


# V1 hockey documentation: https://api-sports.io/documentation/hockey/v1
# 53 carries the SAME home line on both sides. Away -1.5 in that partition
# is the opposite of Home -1.5, i.e. the away team with a 1.5 goal start.
def _contracts():
    yield 2, "Home/Away", "winner", ("Home", "Away")
    yield 9, "Double Chance", "double", ("Home/Draw", "Draw/Away")
    for ident, name, side in (
        (10, "Total - Home", "home"),
        (11, "Total - Away", "away"),
        (52, "Over/Under (Reg Time)", "total"),
    ):
        for i in range(4, 8) if side == "total" else range(1, 4):
            yield ident, name, f"{side}:{i}.5", (f"Over {i}.5", f"Under {i}.5")
    for line in ("-1.5", "+1.5"):
        yield (
            53,
            "Asian Handicap (Reg Time)",
            f"handicap:{line}",
            (f"Home {line}", f"Away {line}"),
        )


_CONTRACTS = tuple(_contracts())


def prices(books):
    """No synthetic doubles, inferred OT markets or substitution of both to score."""
    found, conflicts = defaultdict(dict), set()
    if not isinstance(books, list) or not 1 <= len(books) <= 128:
        return {}
    for book in books:
        if not isinstance(book, dict):
            continue
        ident = book.get("id")
        if (
            type(ident) is not int
            or not 0 < ident < 2**63
            or not str(book.get("name") or "").strip()
            or not isinstance(book.get("bets"), list)
        ):
            continue
        for bet in book["bets"]:
            if (
                not isinstance(bet, dict)
                or type(bet.get("id")) is not int
                or not isinstance(bet.get("values"), list)
            ):
                continue
            for code, name, key, labels in _CONTRACTS:
                if bet["id"] != code or bet.get("name") != name:
                    continue
                parts = [
                    v
                    for v in bet["values"]
                    if isinstance(v, dict) and v.get("value") in labels
                ]
                if not parts:
                    continue
                try:
                    lookup = {
                        v["value"]: validate_decimal_odds(v["odd"]) for v in parts
                    }
                    pair = tuple(lookup[label] for label in labels)
                    if (
                        len(parts) != 2
                        or max(pair) > 1000
                        or (ident in found[key] and pair != found[key][ident])
                    ):
                        raise ValueError("inconsistent pair")
                    found[key][ident] = pair
                except (TypeError, KeyError, ValueError, OverflowError):
                    conflicts.add((key, ident))
    for key, ident in conflicts:
        found[key].pop(ident, None)
    return {k: v for k, v in found.items() if v}


def _id(model):
    return json.dumps(model.identity, separators=(",", ":"))


def capture(folder, models, now):
    """Freeze the first pregame forecast, including games with no price requests."""
    entries = [
        (
            _id(m),
            now.isoformat(),
            json.dumps(
                [
                    m.modeled.isoformat(),
                    m.input_hash,
                    m.home_goals,
                    m.away_goals,
                    m.home_win if m.home_win is not None else "regulation-only-v1",
                ],
                allow_nan=False,
            ),
        )
        for m in models
        if m.modeled <= now < m.start and m.markets()
    ]
    if not entries:
        return 0
    with _database(folder, write=True) as db:
        db.executemany(
            "INSERT INTO games VALUES (?,?,?) ON CONFLICT(identity) DO NOTHING", entries
        )
        return db.total_changes


def _both_status(books):
    """A hint for manual contract verification only. Never turn BTTS or two singles into 2+."""
    for book in books:
        if not isinstance(book, dict) or not isinstance(book.get("bets"), list):
            continue
        for bet in book["bets"]:
            if not isinstance(bet, dict) or not isinstance(bet.get("name"), str):
                continue
            name = bet["name"][:128].lower()
            if not re.search(r"\b(both|each|btts)\b", name):
                continue
            labels = bet.get("values")
            fields = [name]
            if isinstance(labels, list):
                fields.extend(item["value"][:64].lower() for item in labels[:64]
                              if isinstance(item, dict) and isinstance(item.get("value"), str))
            if any(re.search(r"\b(2\b|two\b|twice\b|1[.,]5\b)", field) for field in fields):
                return "unverified_candidate"
    return "no_exact_market"


def observe_packet(folder, model, game, entries, fetched, *, both_status=None):
    """Return a fixed journal reason, never a provider response or an inferred price."""
    if not entries:
        return "empty_response"
    matches = [e for e in entries if isinstance(e, dict) and e.get("game") == game]
    if len(matches) != 1:
        return "ambiguous_response" if matches else "game_mismatch"
    books = matches[0].get("bookmakers")
    if not books:
        return "no_bookmakers"
    if not isinstance(books, list) or len(books) > 128:
        return "invalid_bookmakers"
    if both_status is not None:
        both_status[model.event] = _both_status(books)
    records = prices(books)
    if not records:
        contracts = {(code, name) for code, name, _, _ in _CONTRACTS}
        exact = any(
            (bet.get("id"), bet.get("name")) in contracts
            for book in books if isinstance(book, dict) and isinstance(book.get("bets"), list)
            for bet in book["bets"] if isinstance(bet, dict)
            and type(bet.get("id")) is int and isinstance(bet.get("name"), str)
        )
        return "invalid_price_pair" if exact else "no_matching_market"
    if not _record(folder, model, game["id"], records, fetched):
        return "not_recorded"
    return "recorded"


def observe(folder, model, api_game, books, fetched):
    return _record(folder, model, api_game, prices(books), fetched)


def _record(folder, model, api_game, records, fetched):
    if (
        not model.modeled <= fetched < model.start
        or type(api_game) is not int
        or api_game <= 0
    ):
        return False
    if not records:
        return False
    with _database(folder, write=True) as db:
        first = db.execute(
            "SELECT recorded FROM games WHERE identity=?", (_id(model),)
        ).fetchone()
        if not first or utc_time(first[0]) > fetched:
            return False
        if db.execute(
            "SELECT 1 FROM offers WHERE identity=? AND api_game<>? LIMIT 1",
            (_id(model), api_game),
        ).fetchone():
            return False
        db.execute(
            """INSERT INTO offers VALUES (?,?,?,?) ON CONFLICT(identity,fetched) DO NOTHING""",
            (
                _id(model),
                fetched.isoformat(),
                api_game,
                json.dumps(records, allow_nan=False),
            ),
        )
        return bool(db.total_changes)


def _panels(db, model, now):
    """One native binding. A changed API id is not an additional book."""
    packets = db.execute(
        """SELECT fetched,api_game,books FROM offers WHERE identity=?
                         AND fetched<=? ORDER BY fetched""",
        (_id(model), now.isoformat()),
    ).fetchall()
    if len({pkt[1] for pkt in packets}) > 1:
        raise ValueError("conflicting API-Hockey game binding")
    for fetched, _, books in packets:
        stamp = utc_time(fetched)
        if stamp and stamp < model.start and stamp <= now:
            yield stamp, json.loads(books)


def _side(line, panel):
    return {
        int(book): pair[0 if line.positive else 1]
        for book, pair in panel.get(line.key, {}).items()
        if isinstance(pair, list)
        and len(pair) == 2
        and all(type(v) in (int, float) and 1 < v <= 1000 for v in pair)
    }


def floors(folder, models, now):
    """Latest observed median per exact line, never H2H as a proxy."""
    result = {}
    with _database(folder) as db:
        if db is None:
            return result
        for model in models:
            latest = {}
            for stamp, panel in _panels(db, model, now):
                # A revision does not make an observed floor disappear.
                # The ROI study separately requires model-before-receipt.
                if now - stamp <= FLOOR_PRICE_MAX_AGE:
                    latest.update(panel)
            result[model.identity] = {
                line.key
                for line in model.markets()
                if (books := _side(line, latest)) and median(books.values()) < FLOOR
            }
    return result


def _decode(identity, recorded, payload):
    event, start, hid, aid, home, away = json.loads(identity)
    modeled, digest, h, a, win = json.loads(payload)
    if win == "regulation-only-v1":
        win = None
    elif type(win) not in (int, float) or not 0 < win < 1:
        raise ValueError("invalid NHL winner contract")
    model = Forecast(
        event,
        utc_time(start),
        hid,
        aid,
        home,
        away,
        utc_time(modeled),
        digest,
        h,
        a,
        win,
    )
    if (
        not model.modeled <= utc_time(recorded) < model.start
        or not (0 < h < 100 and 0 < a < 100)
        or _id(model) != identity
    ):
        raise ValueError("invalid NHL market forecast")
    return model


def _finals(folder, now):
    path = _path(folder / "sports_completed_history.db")
    if not path:
        return {}
    with closing(_open(path, "ro", timeout=0.5)) as conn:
        rows = conn.execute(
            """SELECT event_id,observed_at,payload FROM history_result_revisions
            WHERE provider='NHL' AND observed_at<=? ORDER BY observed_at""",
            (now.isoformat(),),
        )
        # Include withdrawals and corrections. Never reuse a superseded final.
        return {
            key: dict(json.loads(payload), result_observed_at=stamp)
            for key, stamp, payload in rows
        }


def _eligible(line, packet):
    books = _side(line, packet)
    if not books or median(books.values()) < FLOOR:
        return {}
    return {book: odd for book, odd in books.items() if odd >= FLOOR}


def _name(line, model):
    kind, _, number = line.key.partition(":")
    if kind in ("home", "away") and model.home_win is None:
        return f"{kind}:{'over' if line.positive else 'under'}:{number}"
    if kind in ("home", "away", "total"):
        who = (
            "total"
            if kind == "total"
            else ("pick" if (kind == "home") == (model.home_win > 0.5) else "other")
        )
        return f"{who}:{'over' if line.positive else 'under'}:{number}"
    if kind == "handicap":
        side = "pick" if line.positive == (model.home_win > 0.5) else "other"
        handicap = float(number) * (1 if line.positive else -1)
        return f"{side}:{handicap:+.1f}"
    if kind == "both":
        return "both:yes" if line.positive else "both:no"
    return kind


def _groups(line, name):
    kind = line.key.partition(":")[0]
    yield "team" if kind in ("home", "away") else kind
    if name == "pick:over:1.5":
        yield name


def _matches_profile(model, form):
    return model.home_win is not None and form in (4, 5) and 0.5 < max(model.home_win, 1 - model.home_win) < 0.6


def profile_line(model, line, form):
    return _matches_profile(model, form) and _name(line, model) in UNDERDOG_LINES


def _history_game(event, stamp, row):
    """A native regular-season result. OT/SO never changes a +1.5 cover."""
    start = utc_time(row.get("start_time"))
    home, away = row.get("home_team_id"), row.get("away_team_id")
    h, a = row.get("home_score"), row.get("away_score")
    period = row.get("last_period_type")
    if not (
        row.get("status") == "completed" and row.get("provider") == "NHL"
        and row.get("sport") == "ice_hockey" and row.get("competition") == "NHL"
        and row.get("result_scope") == "including_overtime_shootout"
        and row.get("event_id") == row.get("provider_event_id") == event
        and row.get("game_type") == 2 and re.fullmatch(r"[0-9]{4}02[0-9]{4}", event)
        and str(row.get("season")) == event[:4] + str(int(event[:4]) + 1)
        and start and stamp and start < stamp
        and all(isinstance(k, str) and k.isdecimal() for k in (home, away)) and home != away
        and type(h) is int and type(a) is int and min(h, a) >= 0 and h != a
        and row.get("winner_side") == ("home" if h > a else "away")
        and (period == "REG" or (period in ("OT", "SO") and abs(h - a) == 1))
    ):
        return None
    return start, home, away, h - a


def underdog_forms(folder, models):
    """One chronological pass. Corrections only affect forecasts made after receipt."""
    plans = sorted((m for m in models if m.home_win is not None), key=lambda m: m.modeled)
    if not plans:
        return {}
    try:
        path = _path(folder / "sports_completed_history.db")
        if not path:
            return {}
        with closing(_open(path, "ro", timeout=0.5)) as db:
            history = db.execute(
                "SELECT event_id,observed_at,payload FROM history_result_revisions "
                "WHERE provider='NHL' AND observed_at<=? ORDER BY observed_at",
                (plans[-1].modeled.isoformat(),),
            )
            return _forms_as_of(plans, history)
    except (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError) as exc:
        logging.getLogger(__name__).warning("NHL profile history unavailable: %s", type(exc).__name__)
        return {}


def _forms_as_of(plans, history):
    teams, prior, counts = defaultdict(dict), {}, {}
    pending = next(history, None)
    for m in plans:
        if not re.fullmatch(r"[0-9]{4}02[0-9]{4}", m.event) or m.modeled >= m.start:
            continue
        while pending and pending[1] <= m.modeled.isoformat():
            event, stamp, raw = pending
            pending = next(history, None)
            for team in prior.pop(event, ()):
                teams[team].pop(event, None)
            row = json.loads(raw)
            game = _history_game(event, utc_time(stamp), row) if isinstance(row, dict) else None
            if not game:
                continue
            date, home, away, margin = game
            prior[event] = (home, away)
            teams[home][event] = (date, margin)
            teams[away][event] = (date, -margin)

        def last_five(team):
            return sorted((game for key, game in teams[team].items()
                           if key[:6] == m.event[:6] and key != m.event), reverse=True)[:5]

        home, away = last_five(m.home_id), last_five(m.away_id)
        if all(len({stamp for stamp, _ in games}) == 5 for games in (home, away)):
            dog = away if m.home_win > .5 else home
            counts[m] = sum(margin >= -1 for _, margin in dog)
    return counts


def _pair(line, winner, packet):
    books = _eligible(line, packet)
    wins = _eligible(winner, packet) if winner else {}
    return books, wins, min(books.keys() & wins.keys(), default=None)


def run_coverage(folder, receipts):
    """Only exact persisted packets from this invocation, evaluated on the frozen side."""
    result = {}
    if not receipts:
        return result
    with _database(folder) as db:
        for plan, fetched in receipts.items():
            identity = _id(plan)
            recorded, payload, books_json = db.execute(
                """SELECT recorded,model,books FROM games JOIN offers USING(identity)
                   WHERE identity=? AND fetched=? AND recorded<=fetched""",
                (identity, fetched.isoformat()),
            ).fetchone()
            model = _decode(identity, recorded, payload)
            packet = json.loads(books_json)
            lines = {line.key: line for line in model.markets()}
            priced, paired = set(), set()
            for key, line in lines.items():
                if key == "winner":
                    continue
                books, _, common = _pair(line, lines.get("winner"), packet)
                for group in _groups(line, _name(line, model)):
                    counts = result.setdefault(group, dict(
                        n=0, missing=0, below_floor=0, priced=0, paired=0,
                        unpaired=0, priced_games=0, paired_games=0,
                    ))
                    counts["n"] += 1
                    if not books:
                        counts["below_floor" if key in packet else "missing"] += 1
                        continue
                    counts["priced"] += 1
                    priced.add(group)
                    if common is None:
                        counts["unpaired"] += 1
                    else:
                        counts["paired"] += 1
                        paired.add(group)
            for group in priced:
                result[group]["priced_games"] += 1
            for group in paired:
                result[group]["paired_games"] += 1
    return result


def _summary(sample):
    n = len(sample)
    prices = [x[2] for x in sample if x[2] is not None]
    paired = [(x[3], x[4]) for x in sample if x[3] is not None]
    no_offer = sum(not x[5] for x in sample)
    return dict(
        n=n,
        hits=sum(int(x[0]) for x in sample),
        expected=round(sum(x[1] for x in sample), 4),
        brier=round(sum((x[0] - x[1]) ** 2 for x in sample) / n, 6),
        no_offer=no_offer,
        below_floor=n - no_offer - len(prices),
        priced=len(prices),
        net=round(math.fsum(prices), 6),
        roi=round(math.fsum(prices) / len(prices), 6) if prices else None,
        paired=len(paired),
        roi_paired=round(math.fsum(x for x, _ in paired) / len(paired), 6)
        if paired
        else None,
        winner_roi_paired=round(math.fsum(w for _, w in paired) / len(paired), 6)
        if paired
        else None,
    )


def _totals_summary(rows):
    """All qualified picks, first exact prices, and the stricter same-book comparison."""
    priced = [net for _, net, _ in rows if net is not None]
    pairs = [net for _, _, net in rows if net is not None]
    return dict(
        n=len(rows), hits=sum(hit for hit, _, _ in rows),
        priced=len(priced), priced_hits=sum(net > 0 for net in priced),
        roi=round(math.fsum(priced) / len(priced), 6) if priced else None,
        paired=len(pairs), paired_hits=sum(net > 0 for net in pairs),
        roi_paired=round(math.fsum(pairs) / len(pairs), 6) if pairs else None,
    )


def report(folder, now):
    """One unit, first packet for that line, lowest eligible bookmaker ID, no best-price picking."""
    result = dict(games=0, settled=0, lines={}, by_pick={}, with_offers=0, coverage={})
    samples, breakdown = defaultdict(list), defaultdict(list)
    profile = {name: {} for name in ("matched", "other", "unknown")}
    result["underdog_profile"] = profile
    totals = defaultdict(list)
    result["underdog_totals"] = dict(since=TOTALS_SINCE.isoformat(), lines={})
    with _database(folder) as db:
        if db is None:
            return result
        finals = _finals(folder, now)
        games = [(_decode(*r), utc_time(r[1])) for r in db.execute("SELECT * FROM games")]
        forms = underdog_forms(folder, (m for m, _ in games if m.start >= PROFILE_SINCE))
        for model, recorded in games:
            result["games"] += 1
            packets = [(ts, p) for ts, p in _panels(db, model, now) if ts >= recorded]
            result["with_offers"] += bool(packets)
            score = model.score(finals.get(model.event))
            result["settled"] += int(score is not None)
            lines = {line.key: line for line in model.markets()}
            winner = lines.get("winner")
            overs = {}
            for key, line in lines.items():
                stamp, packet = next(((ts, p) for ts, p in packets if key in p), (None, {}))
                books, wins, common = _pair(line, winner, packet)
                # First exact pre-match observation, even when the game is still open.
                # Reuse the same price decision for coverage and eventual settlement.
                name = _name(line, model)
                for group in _groups(line, name):
                    counts = result["coverage"].setdefault(
                        group, dict(n=0, missing=0, below_floor=0, priced=0, paired=0)
                    )
                    counts["n"] += 1
                    counts["priced" if books else "below_floor" if packet else "missing"] += 1
                    counts["paired"] += int(common is not None and key != "winner")
                if score is None:
                    continue
                hit = line.hit(score)
                entry = (
                    hit,
                    line.probability,
                    books[min(books)] * hit - 1 if books else None,
                    books[common] * hit - 1 if common else None,
                    wins[common] * winner.hit(score) - 1 if common else None,
                    bool(packet),
                )
                samples[key].append(entry)
                breakdown[name].append(entry)
                since = TOTALS_SINCE if name == "other:over:2.5" else PROFILE_SINCE
                if model.start >= since and name in UNDERDOG_LINES:
                    bucket = "unknown" if model not in forms else (
                        "matched" if profile_line(model, line, forms[model]) else "other"
                    )
                    paired = profile[bucket].setdefault(name, [])
                    if common is not None:
                        paired.append(entry)
                    if bucket == "matched" and model.start >= TOTALS_SINCE and name in UNDERDOG_TOTALS:
                        overs[name] = (stamp, books, hit, entry[2])

            # Neither a winner quote nor a later, more favourable offer is a substitute.
            book = None
            if len(overs) == 2:
                (ts1, low, *_), (ts2, high, *_) = overs.values()
                if ts1 == ts2:
                    book = min(low.keys() & high.keys(), default=None)
            for name, (_, books, hit, net) in overs.items():
                totals[name].append((hit, net, books[book] * hit - 1 if book is not None else None))
    result["underdog_totals"]["lines"] = {k: _totals_summary(v) for k, v in totals.items()}
    for group in profile.values():
        for name, entries in group.items():
            n = len(entries)
            group[name] = dict(
                paired=n, hits=sum(int(e[0]) for e in entries),
                winner_hits=sum(e[4] > 0 for e in entries),
                roi_paired=round(math.fsum(e[3] for e in entries) / n, 6) if n else None,
                winner_roi_paired=round(math.fsum(e[4] for e in entries) / n, 6) if n else None,
            )
    result.update(
        lines={k: _summary(v) for k, v in samples.items()},
        by_pick={k: _summary(v) for k, v in breakdown.items()},
    )
    return result
