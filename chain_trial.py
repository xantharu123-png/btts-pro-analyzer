"""Paired paper-only comparison of prospective leads across all pages. No provider I/O."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from itertools import combinations
import json
from math import prod
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

import daily_accumulator_receipts as ledger

DB_NAME = "chain_trial.db"
POLICY = ledger.CHAIN_POLICY
ARM = ledger.CHAIN_ARM
ZURICH = ZoneInfo("Europe/Zurich")
MAX_GROUPS = 4

STRATEGIES = ("chain3_kickoff", "singles3", "chain4_model", "singles4", "accumulator4")
ONE = Decimal(1)


def _rank(leg):
    return -leg["probability"], datetime.fromisoformat(leg["starts_at"]), leg["event_key"]


def _chain(payouts):
    balance = ONE
    for payout in payouts:
        balance += min(balance, ONE) * (payout - ONE)
        if not balance:
            break
    return balance - ONE


def returns_for_day(slip, outcomes):
    """Net units on the same four selections; chronological order only after truncation."""
    if len(slip["legs"]) != 4 or len(outcomes) != 4 or not all(x in ("WIN", "LOSS") for x in outcomes):
        raise ValueError("four verified decisions required")
    pairs = sorted(zip(slip["legs"], outcomes), key=lambda pair: _rank(pair[0]))
    payouts = [Decimal(str(leg["offers"][slip["bookmaker_id"]]["odds"])) if result == "WIN" else Decimal(0)
               for leg, result in pairs]
    first = sorted(range(3), key=lambda i: _rank(pairs[i][0])[1])
    return dict(chain3_kickoff=_chain(payouts[i] for i in first), chain4_model=_chain(payouts),
                singles3=(sum(payouts[:3]) - 3) / 3, singles4=(sum(payouts) - 4) / 4,
                accumulator4=prod(payouts) - ONE)


def summarize(days):
    """Chronological settled net returns, not individual legs or staked turnover."""
    net = peak = drawdown = Decimal(0)
    streak = longest = losses = wipeouts = 0
    for value in days:
        net += value
        peak = max(peak, net)
        drawdown = max(drawdown, peak - net)
        losses += value < 0
        wipeouts += value == -1
        streak = streak + 1 if value < 0 else 0
        longest = max(longest, streak)
    n = len(days)
    return dict(n=n, roi=float(net / n) if n else None, net_units=float(net), loss_days=losses,
                wipeouts=wipeouts, max_drawdown_units=float(drawdown),
                current_loss_streak=streak, max_loss_streak=longest)


def _independent(legs):
    used = set()
    for leg in legs:
        keys = {leg["event_key"], *leg["aliases"], *leg["participants"], *leg["participant_names"]}
        if keys & used:
            return False
        used.update(keys)
    return True


def _select(pool, *, frozen):
    if frozen:
        return []
    # Compare the first valid index tuple per book. Same lexicographic rank
    # as the full search without enumerating cross-book combinations.
    ranked = sorted(pool, key=_rank)
    by_book = defaultdict(list)
    for index, leg in enumerate(ranked):
        for book in leg["offers"]:
            by_book[book].append(index)
    best = None
    for book, indices in by_book.items():
        for positions in combinations(indices, 4):
            if best and (positions, book) >= best:
                break
            if _independent(ranked[i] for i in positions):
                best = positions, book
                break
    if not best:
        return []
    positions, book = best
    legs = tuple(ranked[i] for i in positions)
    return [dict(size=4, legs=legs, bookmaker_id=book, price_status="confirmed",
                 reference_probability=prod(leg["probability"] for leg in legs))]


def first_leads(history_path, day):
    from consumer_tip_history import ALL_PAGE_LEADS, read_tip_publications

    return {tip["event_key"]: tip for pub in read_tip_publications(
        history_path, surface=ALL_PAGE_LEADS, since=datetime.combine(day, time.min, ZURICH),
        until=min(ledger._now() + timedelta(microseconds=1), datetime.combine(day+timedelta(days=1), time.min, ZURICH))
    ) for tip in pub["tips"]}


def _pool(signals, day, now, history_path, evidence_path, *, retain=False):
    import chain_prices
    import chain_handball
    import chain_volleyball
    from consumer_tip_history import normalize_publication_tip
    from daily_accumulators import _exact_quote, leg_identity
    from tip_publication import compact_signal_row, bind_forecast_ids
    from wettfinder_reprice import same_decision

    counts = dict(leads=0, nhl_night=0, nhl_missing_provider_time=0)
    first = first_leads(history_path, day)
    rows = bind_forecast_ids([compact_signal_row(s) for s in signals], as_of=now, db_path=evidence_path)
    directory = Path(history_path).parent
    pool = []
    for signal, row in zip(signals, rows, strict=True):
        original = first.get(row.get("event_key"))
        if original and original["candidate_id"] == row.get("candidate_id", row.get("key")):
            counts["leads"] += 1
        if not original or not row.get("forecast_id") or row["forecast_id"] != original.get("forecast_id"):
            continue
        tip = normalize_publication_tip(row, as_of=now)
        start = ledger._clock(tip["starts_at"])
        if start <= now or not same_decision(original, tip):
            continue
        leg = leg_identity(signal, reason="all-page-event-lead")
        if not leg:
            continue
        quote = _exact_quote(signal)
        if quote and ledger._clock(quote.scheduled_start) != start:
            continue
        if tip["sport"] == "ice_hockey" and tip["fixture_source"] == "NHL":
            counts["nhl_night"] += start.astimezone(ZURICH).date() == day+timedelta(days=1)
            if quote and not any(p.get("provider_updated_at") for p in quote.native_market_partitions):
                counts["nhl_missing_provider_time"] += 1
        pool.append(dict(leg, offers=chain_prices.exact_offers(quote, now),
                         forecast_id=row["forecast_id"], modeled_at=tip["modeled_at"]))
    if now.astimezone(ZURICH).date() == day:
        for feed in (chain_handball, chain_volleyball):
            extra = feed.legs(directory, day, now)
            counts["leads"] += len(extra)
            pool.extend(extra)
    counts["bound_by_sport"] = dict(Counter(l["sport"] for l in pool))
    if retain:
        chain_prices.retain(directory / DB_NAME, day, now, pool)
    pool = chain_prices.cluster(pool, now)
    for leg in pool:
        start = ledger._clock(leg["starts_at"])
        leg["offers"] = {b: o for b, o in leg["offers"].items()
                         if ledger._leg_day_matches(leg, day, POLICY, ARM, now, start, b)}
    pool = [leg for leg in pool if leg["offers"]]
    books = Counter(book for leg in pool for book in leg["offers"])
    return pool, dict(counts, eligible=len(pool), max_at_one_book=max(books.values(), default=0),
                      eligible_by_sport=dict(Counter(l["sport"] for l in pool)))


def _seal(db, day, payload):
    """A second record in the same transaction; never rewrite an older day's witness."""
    db.execute("CREATE TABLE IF NOT EXISTS chain_policy_seals(day TEXT, policy TEXT, digest BLOB NOT NULL, "
               "PRIMARY KEY(day,policy))")
    db.execute("INSERT INTO chain_policy_seals VALUES(?,?,?)", (day, POLICY, sha256(payload.encode()).digest()))


def _checked(payload, day, stamp, cutoff):
    from daily_accumulator_performance import _original

    slip = json.loads(payload)
    decision, captured = _original(slip, date.fromisoformat(day), cutoff, policy=POLICY, arm=ARM)
    legs = slip["legs"]
    if (stamp != slip["captured_at"] or len(legs) != 4 or not _independent(legs)
            or decision.astimezone(ZURICH).date() != captured.astimezone(ZURICH).date()
            or ledger._receipt(slip, ledger._source_index(legs), day=day, policy=POLICY,
                               arm=ARM, decision=decision, captured=captured) != slip):
        raise ValueError("invalid group receipt")
    return slip, decision, captured


def _digest(day, slot, payload):
    return sha256(f"{POLICY}:{day}:{slot}:{payload}".encode()).digest()


def _read_groups(db, cutoff, *, day=None):
    """One snapshot. Only a contiguous, validated prefix of each day's groups counts."""
    rows, rejected = [], 0
    extra = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chain_additional_groups'").fetchone()
    sql = ("SELECT day,size,captured_at,payload_json FROM daily_accumulator_receipts "
           "WHERE policy=? AND arm=? AND captured_at<=?")
    args = (POLICY, ARM, cutoff.isoformat())
    if day is not None:
        sql += " AND day=?"
        args += (day.isoformat(),)
    for key, size, stamp, payload in db.execute(sql + " ORDER BY day", args):
        try:
            seal = db.execute("SELECT digest FROM chain_policy_seals WHERE day=? AND policy=?",
                              (key, POLICY)).fetchone()
            if not seal or size != 4 or seal[0] != sha256(payload.encode()).digest():
                raise ValueError("missing original seal")
            first = _checked(payload, key, stamp, cutoff)
            rows.append((1, first))
            if not extra:
                continue
            used = list(first[0]["legs"])
            previous = first[1]
            for expected, (slot, at, data, digest) in enumerate(db.execute(
                    "SELECT slot,captured_at,payload,digest FROM chain_additional_groups "
                    "WHERE day=? AND policy=? AND captured_at<=? ORDER BY slot",
                    (key, POLICY, cutoff.isoformat())), 2):
                if slot != expected or slot > MAX_GROUPS or digest != _digest(key, slot, data):
                    raise ValueError("invalid group sequence")
                group = _checked(data, key, at, cutoff)
                used.extend(group[0]["legs"])
                if group[1] < previous or not _independent(used):
                    raise ValueError("overlap or time regression")
                previous = group[1]
                rows.append((slot, group))
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            rejected += 1
    return rows, rejected


def _read(path, cutoff, *, day=None):
    if not path.is_file():
        return [], 0
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=.5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        return _read_groups(db, cutoff, day=day)


def _originals(path, cutoff):
    groups, rejected = _read(path, cutoff)
    return [row for slot, row in groups if slot == 1], rejected


def groups_for_day(directory, *, as_of):
    """Read only sealed groups. Keep still-open night groups until the new day publishes."""
    cutoff = ledger._clock(as_of)
    day = cutoff.astimezone(ZURICH).date()
    path = Path(directory) / DB_NAME
    rows, rejected = _read(path, cutoff, day=day)
    if not rows and not rejected and cutoff.astimezone(ZURICH).hour < 6:
        rows, _ = _read(path, cutoff, day=day - timedelta(days=1))
        rows = [(i, row) for i, row in rows if all(ledger._clock(leg["starts_at"]) > cutoff
                                                    for leg in row[0]["legs"])]
    return [(slot, row[0]) for slot, row in rows]


def _fill_groups(path, day, decision, pool):
    """Append disjoint groups under a writer lock. Never rewrite or reinterpret v3 #1."""
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS chain_additional_groups(
            day TEXT NOT NULL, policy TEXT NOT NULL, slot INTEGER NOT NULL CHECK(slot BETWEEN 2 AND 4),
            captured_at TEXT NOT NULL, payload TEXT NOT NULL, digest BLOB NOT NULL,
            PRIMARY KEY(day,policy,slot)) WITHOUT ROWID""")
        wall = ledger._now()
        rows, rejected = _read_groups(db, wall, day=day)
        if (rejected or not rows or not rows[-1][1][1] <= decision <= wall
                or decision.astimezone(ZURICH).date() != wall.astimezone(ZURICH).date()):
            return
        stored = db.execute("SELECT count(*) FROM chain_additional_groups WHERE day=? AND policy=?",
                            (day.isoformat(), POLICY)).fetchone()[0]
        if stored != len(rows) - 1:
            return
        used = [leg for _, (slip, _, _) in rows for leg in slip["legs"]]
        sources = ledger._source_index(pool)
        for slot in range(len(rows) + 1, MAX_GROUPS + 1):
            remaining = [leg for leg in pool if ledger._clock(leg["starts_at"]) > wall
                         and _independent([*used, leg])]
            selected = _select(remaining, frozen=[])
            if not selected:
                break
            captured = ledger._now()
            if captured.astimezone(ZURICH).date() != decision.astimezone(ZURICH).date():
                break
            receipt = ledger._receipt(selected[0], sources, day=day.isoformat(), policy=POLICY,
                                      arm=ARM, decision=decision, captured=captured)
            if not receipt:
                break
            data = json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            db.execute("INSERT INTO chain_additional_groups VALUES(?,?,?,?,?,?)",
                       (day.isoformat(), POLICY, slot, captured.isoformat(), data, _digest(day.isoformat(), slot, data)))
            used.extend(receipt["legs"])


def report(directory, *, as_of=None, evidence_path=None):
    """Resolve the frozen originals against the same verified forecast/result rows as public combos."""
    import chain_handball
    import chain_volleyball
    from daily_accumulator_performance import _leg_result
    from contextlib import nullcontext

    cutoff = ledger._clock(as_of or datetime.now(timezone.utc))
    directory = Path(directory)
    originals, rejected = _read(directory / DB_NAME, cutoff)
    evidence = Path(evidence_path or directory / "forecast_evidence.db")
    own = {"handball": chain_handball, "volleyball": chain_volleyball}
    days, fresh = defaultdict(list), defaultdict(list)
    void, pending = Counter(), Counter()
    cache = {}
    reader = (closing(sqlite3.connect(evidence.resolve().as_uri() + "?mode=ro", uri=True, timeout=.5))
              if originals and evidence.is_file() else nullcontext(None))
    with reader as db:
        if db is not None:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        for slot, (slip, decision, captured) in originals:
            outcomes = []
            for leg in slip["legs"]:
                feed = own.get(leg["sport"])
                if feed:
                    outcomes.append(feed.outcome(directory, leg, captured, cutoff))
                else:
                    outcomes.append(_leg_result(db, leg, decision, captured, cutoff, cache, exact_start=True)["outcome"])
            if "VOID" in outcomes:
                void[slot] += 1
            elif not all(outcome in ("WIN", "LOSS") for outcome in outcomes):
                pending[slot] += 1
            else:
                days[slot].append(returns_for_day(slip, outcomes))
                if slip["price_status"] == "confirmed":
                    fresh[slot].append(days[slot][-1])

    def stats(slot):
        return dict(settled=len(days[slot]), void=void[slot], pending=pending[slot],
                    strategies={name: summarize([day[name] for day in days[slot]]) for name in STRATEGIES},
                    fresh_only={name: summarize([day[name] for day in fresh[slot]]) for name in STRATEGIES})

    # Top-level results always describe only the unchanged control, never pooled positions.
    groups = {str(slot): stats(slot) for slot in sorted({slot for slot, _ in originals})}
    return dict(policy=POLICY, as_of=cutoff.isoformat(), rejected=rejected, by_group=groups,
                **stats(1))


def _confirm_night_keys(path, day, decision, signals):
    """Only called after every page succeeded. No prices, forecasts or new leads."""
    keys = sorted(s.key for s in signals if getattr(s, "fixture_source", None) == "NHL"
                  and ledger._clock(s.scheduled_start).astimezone(ZURICH).date() == day + timedelta(days=1))
    if not keys and not path.is_file():
        return
    with closing(sqlite3.connect(path, timeout=.5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(ledger._TABLE)
        db.execute("CREATE TABLE IF NOT EXISTS chain_night_keys("
                   "day TEXT, policy TEXT, decision TEXT NOT NULL, keys_json TEXT NOT NULL, PRIMARY KEY(day,policy))")
        db.execute("INSERT INTO chain_night_keys VALUES(?,?,?,?) ON CONFLICT(day,policy) DO UPDATE SET "
                   "decision=excluded.decision, keys_json=excluded.keys_json WHERE excluded.decision>=decision",
                   (day.isoformat(), POLICY, ledger._clock(decision).isoformat(), json.dumps(keys)))


def _confirmed_night_keys(path, day):
    if not path.is_file():
        return set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=.5)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chain_night_keys'").fetchone():
            return set()
        row = db.execute("SELECT decision,keys_json FROM chain_night_keys WHERE day=? AND policy=?",
                         (day.isoformat(), POLICY)).fetchone()
        if not row or ledger._clock(row[0]).astimezone(ZURICH).date() != day:
            return set()
        keys = json.loads(row[1])
        if not isinstance(keys, list) or not all(isinstance(k, str) and k for k in keys):
            raise ValueError("invalid night keys")
        return set(keys)


def record_trial(signals, *, as_of, history_path, evidence_path, overnight=False):
    directory = Path(history_path).parent
    path = directory / DB_NAME
    day = as_of.astimezone(ZURICH).date() - timedelta(days=int(overnight))
    saved, rejected = _read(path, ledger._now(), day=day)
    counts = None
    if not rejected and len(saved) < MAX_GROUPS:
        if overnight:
            confirmed = _confirmed_night_keys(path, day)
            if not confirmed and Path(history_path).is_file() and signals:
                return {"status": "incomplete_leads", "day": day.isoformat()}
            signals = [s for s in signals if s.key in confirmed]
        else:
            _confirm_night_keys(path, day, as_of, signals)
        pool, counts = _pool(signals, day, as_of, history_path, evidence_path, retain=True)
        if len(pool) >= 4:
            if not saved:
                ledger.capture_day(path, day=day, as_of=as_of, pool=pool, select=_select,
                                   policy=POLICY, arm=ARM, on_insert=_seal)
            _fill_groups(path, day, ledger._clock(as_of), pool)
            saved, rejected = _read(path, ledger._now(), day=day)
    data = report(directory, as_of=ledger._now(), evidence_path=evidence_path)
    status = "invalid" if rejected else ("frozen" if saved else "waiting")
    return dict(data, day=day.isoformat(), status=status, candidates=counts, group_count=len(saved))


if __name__ == "__main__":
    from runtime_paths import RUNTIME_STATE_DIR
    print(json.dumps(report(RUNTIME_STATE_DIR), indent=2, allow_nan=False))
