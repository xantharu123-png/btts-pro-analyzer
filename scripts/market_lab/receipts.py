"""Read-only, aggregate-only replay of BetBoy's own pre-match market evidence.

Can run under the isolated interpreter using the installed market definitions.
No input from this pass is ever used to choose catalogue questions.
"""

from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import math
import random
import re
import sqlite3
import sys
from zoneinfo import ZoneInfo

FLOOR = 1.20
ZH = ZoneInfo("Europe/Zurich")
REV = 4


def clock(s):
    t = datetime.fromisoformat(s)
    if t.utcoffset() is None:
        raise ValueError("naive time")
    return t.astimezone(timezone.utc)


def digest(v):
    return sha256(
        json.dumps(
            v,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def data(row, kind):
    obj = json.loads(row["payload_json"])
    key = kind + "_id"
    expected = digest(
        {"run_id": row["run_id"], "forecast": obj} if kind == "forecast" else obj
    )
    if row[key] != expected or any(
        obj[k] != row[k] for k in row.keys() if k not in (key, "payload_json", "run_id")
    ):
        raise ValueError("row binding")
    return obj


def event(raw):
    """Only normalise the documented native football aliases."""
    alias = re.fullmatch(
        r"(?:api-football:football:|football:api-football:|football:)([0-9]+)", raw
    )
    return "football:" + str(int(alias[1])) if alias else raw


def valid_side(f):
    c = f.get("quote_identity")
    if not isinstance(c, dict):
        return False
    k, side = f["market_key"], f["selection"]
    if f["sport"] == "football":
        from challenge_engine import MARKET_BY_KEY

        spec = MARKET_BY_KEY.get(k)
        fixture = str(c.get("fixture_id"))
        return bool(
            spec
            and spec.selection == side
            and c.get("market_key") == k
            and c.get("selection") in (None, side)
            and re.fullmatch("[1-9][0-9]*", fixture)
            and (
                c.get("provider_event_id") is None
                or str(c["provider_event_id"]) == fixture
            )
            and event(f["event_key"]) == "football:" + fixture
        )
    a, b = c.get("competitor_a"), c.get("competitor_b")
    return bool(
        k == "H2H"
        and side == c.get("selected_competitor")
        and isinstance(a, str)
        and isinstance(b, str)
        and a.strip()
        and b.strip()
        and a.strip().casefold() != b.strip().casefold()
        and side in (a, b)
    )


def earliest(db, start, stop, cut, diag):
    """Choose once before opening the outcomes or prices tables."""
    locked = {}
    starts = defaultdict(set)
    invalid = set()
    # Sort only in-window references. Keep out-of-window revisions for the
    # reschedule veto, never sort the entire archive with JSON in memory.
    index = []
    query = """SELECT rowid,forecast_id,sport,event_key,market_key,starts_at,decision_at
               FROM forecast_rows WHERE decision_at<=?"""
    for r in db.execute(query, (cut.isoformat(),)):
        key = r["sport"], event(r["event_key"]), r["market_key"]
        try:
            kickoff = clock(r["starts_at"])
            starts[key[:2]].add(kickoff)
            if start <= kickoff < stop:
                index.append(
                    (clock(r["decision_at"]), r["forecast_id"], r["rowid"], key)
                )
        except (ValueError, TypeError, OverflowError):
            invalid.add(key)
    for when, _, rid, key in sorted(index):
        first = locked.get(key)
        if first and clock(first["decision_at"]) < when:
            diag["later_revision"] += 1
            continue
        r = db.execute("SELECT * FROM forecast_rows WHERE rowid=?", (rid,)).fetchone()
        try:
            kickoff = clock(r["starts_at"])
            if not start <= kickoff < stop:
                continue
            f = data(r, "forecast")
            decision = clock(f["decision_at"])
            capture = clock(f["recorded_at"])
            if not decision <= capture < kickoff or capture > cut:
                raise ValueError()
            if not (
                f["causal_provenance_complete"] is True
                and valid_side(f)
                and clock(f["input_cutoff_at"]) <= clock(f["modeled_at"]) <= decision
                and type(f["probability"]) in (float, int)
                and 0 <= f["probability"] <= 1
            ):
                raise ValueError()
            if first and first["probability"] >= f["probability"]:
                continue
            locked[key] = {
                k: f[k]
                for k in (
                    "sport",
                    "event_key",
                    "market_key",
                    "selection",
                    "model_version",
                    "policy_version",
                    "starts_at",
                    "modeled_at",
                    "decision_at",
                    "recorded_at",
                    "probability",
                    "quote_identity",
                )
            }
            locked[key]["forecast_id"] = r["forecast_id"]
        except (ValueError, KeyError, TypeError, OverflowError):
            invalid.add(key)
    diag["bad_forecasts"] = len(invalid)
    return {
        m["forecast_id"]: m
        for k, m in locked.items()
        if k not in invalid and len(starts[k[:2]]) == 1
    }


def identity(r):
    return event(r["event_key"]), r["market_key"], r["selection"]


def result_origin(m, proof):
    native = m["quote_identity"]
    sport = m["sport"]
    if sport == "football":
        return (
            proof["provider"] == "api-football"
            and bool(native["fixture_id"])
            and str(proof["provider_event_id"]) == str(native["fixture_id"])
        )
    sources = {
        "ice_hockey": {"nhl", "api-hockey"},
        "basketball": {"nba-slate", "espn", "euroleague", "api-basketball"},
        "tennis": {"espn", "sofascore", "sportstatsapi"},
        "esports": {"pandascore"},
        "cricket": {"cricbuzz", "cricketdata"},
    }
    return (
        proof["provider"] in sources.get(sport, set())
        and bool(native["provider_event_id"])
        and str(native["provider_event_id"]) == str(proof["provider_event_id"])
        and (native.get("fixture_source") or "").casefold() == proof["provider"]
    )


def target(k):
    from challenge_engine import MARKET_BY_KEY
    from market_consensus import exact_market_target

    pair = exact_market_target(k) if k in MARKET_BY_KEY else None
    return pair[1] if pair else None


def matches(m, q):
    c = m["quote_identity"]
    sport = m["sport"]
    if sport == "football":
        expected = target(m["market_key"])
        return (
            expected is not None
            and q.get("selection") == expected
            and c.get("market_key") == m["market_key"]
            and q.get("source") == "API-Football Mehrbuchmacher"
            and bool(c.get("fixture_id"))
            and q.get("fixture_id") == c["fixture_id"]
        )
    sources = {
        "tennis": "The Odds API Mehrbuchmacher",
        "ice_hockey": "API-Hockey Abrufbeobachtung",
        "basketball": "API-Basketball Abrufbeobachtung",
    }
    if (
        sport not in sources
        or m["market_key"] != "H2H"
        or q.get("fixture_id") is not None
        or q.get("source") != sources[sport]
    ):
        return False

    def name(x):
        words = (x or "").casefold().split()
        return tuple(sorted(words) if sport == "tennis" else words)

    a, b, side = [
        name(c.get(k)) for k in ("competitor_a", "competitor_b", "selected_competitor")
    ]
    return (
        bool(a and b)
        and a != b
        and side in (a, b)
        and side == name(q.get("selection"))
        and bool(c.get("quote_provider_event_id"))
        and q.get("provider_event_id") == c["quote_provider_event_id"]
    )


def results(db, models, cut, diag):
    by_identity = {identity(m): i for i, m in models.items()}
    resolved = {}
    conflict = set()
    for r in db.execute(
        "SELECT * FROM forecast_results WHERE observed_at<=?",
        (cut.isoformat(),),
    ):
        fid = by_identity.get(identity(r))
        if fid is None:
            continue
        try:
            record = data(r, "result")
            start = clock(models[fid]["starts_at"])
            actual = record["provenance"].get("actual_starts_at")
            if not result_origin(models[fid], record["provenance"]):
                raise ValueError("different outcome source")
            if not actual and models[fid]["sport"] in {
                "football",
                "ice_hockey",
                "basketball",
            }:
                diag["missing_result_start"] += 1
                continue
            observed = clock(record["observed_at"])
            if not start < observed <= cut or actual and clock(actual) != start:
                raise ValueError()
            won = {"WIN": 1, "LOSS": 0}[record["outcome"]]
            if fid in resolved and resolved[fid][0] != won:
                raise ValueError()
            if fid not in resolved or observed < resolved[fid][1]:
                resolved[fid] = (won, observed)
        except (ValueError, KeyError, TypeError, AttributeError):
            conflict.add(fid)
    for k in conflict:
        resolved.pop(k, None)
    diag["void_or_conflict"] = len(conflict)
    return resolved


def offers(db, models, cut, diag, *, marked=False):
    """Freeze the first raw book before reading its eligibility, never retry by price."""
    accepted = {}
    seen = {}
    query = """SELECT rowid,forecast_id,bookmaker_id,fetched_at,executable FROM forecast_quotes
               WHERE kind='entry' AND fetched_at<=?"""
    bad = set()
    for r in db.execute(query, (cut.isoformat(),)):
        i = r["forecast_id"]
        if i not in models:
            continue
        try:
            # Parallel panel only: require one contemporaneously marked point
            # in the first packet. Never search for a better/later offer.
            key = (0 if r["executable"] == 1 else 1) if marked else r["bookmaker_id"]
            identity = clock(r["fetched_at"]), key
        except (ValueError, TypeError, OverflowError):
            bad.add(i)
            continue
        if i not in seen or identity < seen[i][0]:
            seen[i] = identity, r["rowid"]
        elif identity == seen[i][0]:
            seen[i] = identity, None
    for i, (_, rid) in seen.items():
        if rid is None or i in bad:
            diag["ambiguous_entry"] += 1
            continue
        r = db.execute("SELECT * FROM forecast_quotes WHERE rowid=?", (rid,)).fetchone()
        m = models[i]
        if r["executable"] != 1:
            diag["first_not_executable"] += 1
            continue
        try:
            q = data(r, "quote")
            if (
                m["sport"] == "esports"
                or not q["bookmaker_id"]
                or q["market_key"] != m["market_key"]
                or clock(q["starts_at"]) != clock(m["starts_at"])
                or q["executable"] is not True
                or not matches(m, q)
            ):
                raise ValueError()
            source = clock(q["observed_at"])
            fetch = clock(q["fetched_at"])
            capture = clock(m["recorded_at"])
            if not (
                clock(m["modeled_at"])
                <= fetch
                <= clock(m["decision_at"])
                <= capture
                < clock(m["starts_at"])
                and source <= fetch
                and capture - source <= timedelta(minutes=45)
                and (not marked or capture - fetch <= timedelta(minutes=35))
            ):
                diag["clock_rejected"] += 1
                continue
            odd = q["odds"]
            if type(odd) not in (float, int) or not 1 < odd <= 1000:
                raise ValueError()
            if odd < FLOOR:
                diag["under_floor"] += 1
                continue
            accepted[i] = odd
        except (ValueError, KeyError, TypeError, OverflowError):
            diag["invalid_price"] += 1
    return accepted


def bounds(group):
    # Resample calendar days together, not correlated choices on one fixture.
    days = defaultdict(list)
    for day, value in group:
        days[day].append(value)
    if len(days) < 10:
        return None, None
    units = [(sum(v), len(v)) for v in days.values()]
    rand = random.Random(20261230)
    sample = []
    for _ in range(1000):
        num = den = 0
        for a, b in rand.choices(units, k=len(units)):
            num += a
            den += b
        sample.append(num / den)
    sample.sort()
    return sample[24], sample[974]


def day_test(deltas):
    """Two-sided sign check for a typical day, not a test of mean profit."""
    group = defaultdict(float)
    for day, value in deltas:
        group[day] += value
    days = [x for x in group.values() if abs(x) > 1e-12]
    n = len(days)
    if n < 10:
        return n, None
    wins = sum(x > 0 for x in days)
    k = min(wins, n - wins)
    return n, min(1, 2 * sum(math.comb(n, j) for j in range(k + 1)) / (2**n))


def holm(p):
    adjusted = [None] * len(p)
    order = sorted((v, i) for i, v in enumerate(p) if v is not None)
    running = 0
    for j, (value, index) in enumerate(order):
        running = max(running, min(1, (len(order) - j) * value))
        adjusted[index] = running
    return adjusted


def calibration(base, future):
    bins = defaultdict(list)
    for row in base:
        bins[min(9, int(row[4] * 10))].append(row[3])
    scores = []
    for t, _, _, y, p, _, _ in future:
        training = bins.get(min(9, int(p * 10)))
        if training:
            adjusted = (sum(training) + 10 * p) / (len(training) + 10)
            scores.append((t.astimezone(ZH).date(), (p - y) ** 2, (adjusted - y) ** 2))
    n = len(scores)
    gain = [(d, b - c) for d, b, c in scores]
    lo, hi = bounds(gain)
    nd, p = day_test(gain)
    return dict(
        calibration_n=n,
        calibration_days=nd,
        calibration_sign=p,
        calibration_brier=sum(s[2] for s in scores) / n if n else None,
        paired_brier=sum(s[1] for s in scores) / n if n else None,
        calibration_gain=sum(v for _, v in gain) / n if n else None,
        calibration_low=lo,
        calibration_high=hi,
    )


def summarize(items, split, *, compare=True):
    base = [v for v in items if v[0] < split and v[2] < split]
    future = [v for v in items if v[0] >= split and v[1] >= split]
    p = (sum(v[3] for v in base) + 1) / (len(base) + 2) if base else None

    def avg(values):
        vs = list(values)
        return sum(vs) / len(vs) if vs else None

    def economic(sample):
        offers = [
            (t.astimezone(ZH).date(), w, o)
            for t, _, _, w, _, o, _ in sample
            if o is not None
        ]
        units = [(d, w * o - 1) for d, w, o in offers]
        wins = sum(w for _, w, _ in offers)
        lo, hi = bounds(units)
        net = round(sum(v for _, v in units), 8) if offers else None
        return dict(
            priced=len(offers),
            priced_games=len({r[-1] for r in sample if r[5] is not None}),
            priced_won=wins,
            priced_hit=wins / len(offers) if offers else None,
            price_days=len(set(d for d, _ in units)),
            profit=net,
            roi=net / len(offers) if offers else None,
            roi_low=lo,
            roi_high=hi,
        )

    result = dict(
        n=len(items),
        games=len({r[-1] for r in items}),
        won=sum(r[3] for r in items),
        hit=avg(r[3] for r in items),
        mean_p=avg(r[4] for r in items),
        brier=avg((r[3] - r[4]) ** 2 for r in items),
        base_n=len(base),
        early_p=p,
        late_n=len(future),
        late_won=sum(v[3] for v in future),
        late_hit=avg(v[3] for v in future),
        late_p=avg(v[4] for v in future),
        late_brier=avg((v[3] - v[4]) ** 2 for v in future),
        base_brier=avg((v[3] - p) ** 2 for v in future) if p is not None else None,
    )
    if compare and p is not None and future:
        diff = [
            (t.astimezone(ZH).date(), (w - p) ** 2 - (w - n) ** 2)
            for t, _, _, w, n, _, _ in future
        ]
        result.update(gain=avg(v for _, v in diff))
        result["gain_low"], result["gain_high"] = bounds(diff)
    else:
        result.update(gain=None, gain_low=None, gain_high=None)
    if compare:
        result["gain_days"], result["gain_sign"] = day_test(
            diff if p is not None and future else []
        )
        result.update(calibration(base, future))
    else:
        for k in ("base_n", "early_p", "base_brier", "gain", "gain_low", "gain_high"):
            result.pop(k)
    result.update(economic(items))
    result.update({"late_" + k: v for k, v in economic(future).items()})
    return result


def measure(db, since, divide, until, as_of):
    return _summaries(_sample(db, since, divide, until, as_of))


def _price_summary(models, results, prices):
    """Independent flat-unit returns; neither first-publication nor CLV data."""
    def counts(bets):
        n = len(bets)
        net = math.fsum(odd * hit - 1 for hit, odd in bets)
        return dict(priced=n, wins=sum(hit for hit, _ in bets),
                    net=round(net, 6) if n else None,
                    roi=round(net / n, 6) if n else None)

    all_bets, grouped = [], defaultdict(lambda: defaultdict(list))
    for key in prices.keys() & results.keys():
        m = models[key]
        bet = (results[key][0], prices[key])
        grouped[m["sport"]][m["market_key"]].append(bet)
        all_bets.append(bet)
    return dict(**counts(all_bets), by_sport={
        s: {m: counts(bets) for m, bets in sorted(groups.items())}
        for s, groups in sorted(grouped.items())
    })


def _later_prices(db, models, resolved, marked, later):
    from tip_publication import _matching_forecast_id

    qualified = {}
    for fid, (tip, captured, odds) in later.items():
        if fid in marked or fid not in resolved:
            continue
        m = models[fid]
        if not (clock(m["recorded_at"]) < clock(tip["quote"]["fetched_at"])
                <= captured < clock(m["starts_at"])):
            continue
        if _matching_forecast_id(db, tip, captured) == fid:
            qualified[fid] = odds
    return qualified


def _price_panels(models, resolved, prices, label):
    from wettfinder_reprice import price_clock

    groups = {"provider": {}, "retrieval_only": {}}
    for fid, price in prices.items():
        groups[price_clock(models[fid]["sport"])][fid] = price
    return {label: _price_summary(models, resolved, groups["provider"]),
            label + "_retrieval_only": _price_summary(models, resolved, groups["retrieval_only"])}


def _sample(db, since, divide, until, as_of, *, later=None):
    start, split, stop = (
        datetime.fromisoformat(date.fromisoformat(t).isoformat()).replace(tzinfo=ZH)
        for t in (since, divide, until)
    )
    cut = clock(as_of)
    if not start < split < stop <= cut:
        raise ValueError("invalid study window")
    db.row_factory = sqlite3.Row
    diag = Counter()
    models = earliest(db, start, stop, cut, diag)
    resolved = results(db, models, cut, diag)
    prices = offers(db, models, cut, diag)
    reasons = Counter()
    marked = offers(db, models, cut, reasons, marked=True)
    audit = dict(_price_panels(models, resolved, marked, "marked"), exclusions=dict(reasons))
    if later is not None:
        qualified = _later_prices(db, models, resolved, marked, later)
        audit.update(_price_panels(models, resolved, qualified, "later"))
    groups = defaultdict(list)
    for i, m in models.items():
        if i not in resolved:
            continue
        group = tuple(
            m[k] for k in ("sport", "market_key", "model_version", "policy_version")
        )
        y, t = resolved[i]
        groups[group].append(
            (
                clock(m["starts_at"]),
                clock(m["modeled_at"]),
                t,
                y,
                m["probability"],
                prices.get(i),
                (m["sport"], event(m["event_key"])),
            )
        )
    return (
        [since, divide, until, as_of],
        split,
        dict(diag),
        groups,
        len(models),
        len(resolved),
        len(prices.keys() & resolved.keys()),
        audit,
    )


def _summaries(sample):
    dates, split, diag, groups, model_count, settled, priced, audit = sample
    markets = [
        dict(sport=s, market=k, version=v, policy=b, **summarize(g, split))
        for (s, k, v, b), g in sorted(groups.items())
    ]
    tests = [(m, k) for m in markets for k in ("gain", "calibration")]
    for (m, k), value in zip(
        tests, holm([m[k + "_sign"] for m, k in tests]), strict=True
    ):
        m[k + "_holm"] = value
    by_contract = defaultdict(list)
    by_sport = defaultdict(list)
    for (s, k, _, _), g in groups.items():
        by_contract[s, k].extend(g)
        by_sport[s].extend(g)
    return dict(
        version=REV,
        window=dates,
        floor=FLOOR,
        diagnostics=dict(diag),
        price_audit=audit,
        overall=summarize(
            [r for group in groups.values() for r in group], split, compare=False
        ),
        sports=[
            dict(sport=s, **summarize(g, split, compare=False))
            for s, g in sorted(by_sport.items())
        ],
        contracts=[
            dict(sport=s, market=k, **summarize(g, split, compare=False))
            for (s, k), g in sorted(by_contract.items())
        ],
        models=model_count,
        settled=settled,
        priced=priced,
        markets=markets,
    )


def window(cutoff):
    end = clock(cutoff).astimezone(ZH).date()
    return *((end - timedelta(days=n)).isoformat() for n in (60, 30, 0)), cutoff


def read_archive(path, dates):
    from wettfinder_reprice import first_offers
    start = datetime.fromisoformat(dates[0]).replace(tzinfo=ZH)
    try:
        later = first_offers(path, start - timedelta(days=3), clock(dates[-1]))
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError, OverflowError):
        later = None
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        sample = _sample(db, *dates, later=later)
    if later is None:
        sample[-1]["later"] = {"status": "unavailable"}
        sample[-1]["later_retrieval_only"] = {"status": "unavailable"}
    return _summaries(sample)


if __name__ == "__main__":
    if __file__ == "<stdin>" and sys.flags.isolated:
        sys.path.insert(0, "/opt/betboy/app")
    dates = sys.argv[2:] or window(datetime.now(timezone.utc).isoformat())
    print(
        json.dumps(
            read_archive(sys.argv[1], dates),
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
