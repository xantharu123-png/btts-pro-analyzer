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


def _originals(path, cutoff):
    from daily_accumulator_performance import _original

    originals, rejected = [], 0
    if not path.is_file():
        return originals, rejected
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=.5)) as db:
        db.execute("PRAGMA query_only=ON")
        for day, size, stamp, payload in db.execute(
                "SELECT day,size,captured_at,payload_json FROM daily_accumulator_receipts "
                "WHERE policy=? AND arm=? AND captured_at<=? ORDER BY day", (POLICY, ARM, cutoff.isoformat())):
            try:
                digest = db.execute("SELECT digest FROM chain_policy_seals WHERE day=? AND policy=?",
                                    (day, POLICY)).fetchone()
                if not digest or digest[0] != sha256(payload.encode()).digest():
                    rejected += 1
                    continue
                slip = json.loads(payload)
                decision, captured = _original(slip, date.fromisoformat(day), cutoff, policy=POLICY, arm=ARM)
                legs = slip["legs"]
                if (stamp != slip["captured_at"] or size != 4 or len(legs) != 4 or not _independent(legs)
                        or decision.astimezone(ZURICH).date() != captured.astimezone(ZURICH).date()
                        or ledger._receipt(slip, ledger._source_index(legs), day=day, policy=POLICY,
                                           arm=ARM, decision=decision, captured=captured) != slip):
                    rejected += 1
                    continue
                originals.append((slip, decision, captured))
            except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                rejected += 1
    return originals, rejected


def report(directory, *, as_of=None, evidence_path=None):
    """Resolve the frozen originals against the same verified forecast/result rows as public combos."""
    import chain_handball
    import chain_volleyball
    from daily_accumulator_performance import _leg_result
    from contextlib import nullcontext

    cutoff = ledger._clock(as_of or datetime.now(timezone.utc))
    directory = Path(directory)
    originals, rejected = _originals(directory / DB_NAME, cutoff)
    evidence = Path(evidence_path or directory / "forecast_evidence.db")
    own = {"handball": chain_handball, "volleyball": chain_volleyball}
    days, fresh, void, pending = [], [], 0, 0
    cache = {}
    reader = (closing(sqlite3.connect(evidence.resolve().as_uri() + "?mode=ro", uri=True, timeout=.5))
              if originals and evidence.is_file() else nullcontext(None))
    with reader as db:
        if db is not None:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        for slip, decision, captured in originals:
            outcomes = []
            for leg in slip["legs"]:
                feed = own.get(leg["sport"])
                if feed:
                    outcomes.append(feed.outcome(directory, leg, captured, cutoff))
                else:
                    outcomes.append(_leg_result(db, leg, decision, captured, cutoff, cache, exact_start=True)["outcome"])
            if "VOID" in outcomes:
                void += 1
            elif not all(outcome in ("WIN", "LOSS") for outcome in outcomes):
                pending += 1
            else:
                days.append(returns_for_day(slip, outcomes))
                if slip["price_status"] == "confirmed":
                    fresh.append(days[-1])
    return dict(policy=POLICY, as_of=cutoff.isoformat(), settled=len(days), void=void,
                pending=pending, rejected=rejected,
                strategies={name: summarize([day[name] for day in days]) for name in STRATEGIES},
                fresh_only={name: summarize([day[name] for day in fresh]) for name in STRATEGIES})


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
    saved = ledger.load_day(path, day=day, policy=POLICY, arm=ARM)
    counts = None
    if not saved:
        if overnight:
            confirmed = _confirmed_night_keys(path, day)
            if not confirmed and Path(history_path).is_file() and signals:
                return {"status": "incomplete_leads", "day": day.isoformat()}
            signals = [s for s in signals if s.key in confirmed]
        else:
            _confirm_night_keys(path, day, as_of, signals)
        pool, counts = _pool(signals, day, as_of, history_path, evidence_path, retain=True)
        if len(pool) >= 4:
            saved = ledger.capture_day(path, day=day, as_of=as_of, pool=pool, select=_select,
                                       policy=POLICY, arm=ARM, on_insert=_seal)
    data = report(directory, as_of=ledger._now(), evidence_path=evidence_path)
    return dict(data, day=day.isoformat(), status="frozen" if saved else "waiting", candidates=counts)


if __name__ == "__main__":
    from runtime_paths import RUNTIME_STATE_DIR
    print(json.dumps(report(RUNTIME_STATE_DIR), indent=2, allow_nan=False))
