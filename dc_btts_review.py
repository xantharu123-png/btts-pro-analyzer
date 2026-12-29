"""Prospective DC/BTTS pairs. Never a source of picks, odds calls or settlement requests."""

from contextlib import ExitStack, closing
from datetime import datetime
import json
from pathlib import Path
from time import monotonic

import football_compound_offers as offers
import football_compound_publication as pub
import football_form_comparison as forms
from dc_btts_model import KEYS, predict
from runtime_paths import atomic_write_text

DB = "dc_btts_v1.db"
REPORT = "dc_btts_review_v1.json"
CUT = 0.455
_FORM = "football_form_comparison.db"
_APP = 0x42424443
_DDL = """CREATE TABLE predictions (
 fixture INTEGER PRIMARY KEY, league INTEGER NOT NULL, home INTEGER NOT NULL, away INTEGER NOT NULL,
 kickoff TEXT NOT NULL, modeled TEXT NOT NULL, recorded TEXT NOT NULL, version TEXT NOT NULL,
 base12 REAL NOT NULL, base1x REAL NOT NULL, basex2 REAL NOT NULL,
 six12 REAL NOT NULL, six1x REAL NOT NULL, sixx2 REAL NOT NULL
)"""


class Collector:
    """Keep the regular publication callback intact; use today's law before any price check."""

    def __init__(self, packets):
        self.packets = packets
        self.pending = []
        self.observed = 0

    def __call__(self, packet):
        self.packets.append(packet)

    def observe_dc_btts(self, packet, fixture, history, model):
        self.observed += 1
        result = predict(
            fixture, history, model, as_of=datetime.fromisoformat(packet["modeled_at"])
        )
        if result is not None:
            self.pending.append((packet, result["base"], result["six"]))


def _schema(db, create=False):
    meta = (
        db.execute("PRAGMA application_id").fetchone()[0],
        db.execute("PRAGMA user_version").fetchone()[0],
    )
    rows = db.execute("SELECT sql FROM sqlite_master LIMIT 2").fetchall()
    if create and not rows and meta == (0, 0):
        db.execute(_DDL)
        db.execute(f"PRAGMA application_id={_APP}")
        db.execute("PRAGMA user_version=1")
    elif meta != (_APP, 1) or rows != [(_DDL,)]:
        raise ValueError("unrecognized DC comparison")


def _validate(row):
    fid, league, h, a, start, model, at, version, *values = row
    if (
        not all(pub._positive(v) for v in (fid, league, h, a))
        or h == a
        or not pub._clock(model) <= pub._clock(at) < pub._clock(start)
        or any(type(v) not in (float, int) or not 0 <= v <= 1 for v in values)
    ):
        raise ValueError("invalid double chance row")
    for probs in (values[:3], values[3:]):
        mass = sum(probs) / 2
        if max(probs) > mass + 1e-10 or mass > 1 + 1e-10:
            raise ValueError("impossible joint probabilities")


def save(folder, pending, *, now):
    """First valid same-day forecast is immutable. Never recreate missed prematch records."""
    from challenge_engine import CHALLENGE_PREDICTION_VERSION

    rows = []
    for packet, base, six in pending:
        if (
            packet["model_scope"] != "same_competition"
            or packet["model_version"] != CHALLENGE_PREDICTION_VERSION
            or not pub._clock(packet["modeled_at"])
            <= now
            < pub._clock(packet["scheduled_start"])
            or any(base[k] != packet["probabilities"].get(k) for k in KEYS)
        ):
            continue
        row = (
            packet["fixture_id"],
            packet["league_id"],
            packet["home_id"],
            packet["away_id"],
            pub._clock(packet["scheduled_start"]).isoformat(),
            pub._clock(packet["modeled_at"]).isoformat(),
            forms._clock(now),
            packet["model_version"],
            *(arm[k] for arm in (base, six) for k in KEYS),
        )
        _validate(row)
        rows.append(row)
    if not rows:
        return 0
    with (
        closing(
            forms._open(forms._path(Path(folder) / DB, create=True), "rwc", timeout=0.5)
        ) as db,
        db,
    ):
        db.execute("BEGIN IMMEDIATE")
        _schema(db, True)
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={32 * 1024**2 // page_size}")
        db.executemany(
            "INSERT INTO predictions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(fixture) DO NOTHING",
            rows,
        )
        return db.total_changes


def _arm():
    return dict(
        selected=0,
        decided=0,
        hits=0,
        rate=None,
        brier=None,
        missing=0,
        floor=0,
        **{key: dict(n=0, hits=0, net=0.0, roi=None) for key in ("fresh", "older")},
    )


def _result(conn, record, cutoff):
    if conn is None:
        return None
    matches = conn.execute(
        "SELECT * FROM form_pairs WHERE fixture_id=? AND recorded_at<=? LIMIT 2",
        (record[0], cutoff),
    ).fetchall()
    if len(matches) != 1:
        return None
    row = matches[0]
    forms._verify_stored_row(row)
    if (
        row[1:4] != record[1:4]
        or row[4] != forms._clock(record[4])
        or row[6:8] != (record[7], "same_competition")
    ):
        return None
    return row


def _tally(market, ps, outcome, status, price):
    market["coverage"][status] += 1
    market["shared"] += int(min(ps) >= CUT)
    for arm, p in zip(("base", "six"), ps, strict=True):
        stats = market[arm]
        if outcome is not None:
            stats["brier"] = (stats["brier"] or 0.0) + (p - outcome) ** 2
        if p < CUT:
            continue
        stats["selected"] += 1
        if outcome is None:
            continue
        stats["decided"] += 1
        stats["hits"] += outcome
        if price is None:
            stats[status] += 1
            continue
        samples = stats[status]
        samples["n"] += 1
        samples["hits"] += outcome
        samples["net"] = round(samples["net"] + (price if outcome else 0) - 1, 8)


def review(folder, *, now):
    from challenge_engine import market_outcome, market_spec_for_projection

    folder = Path(folder)
    cutoff = forms._clock(now)
    markets = {
        key: dict(
            base=_arm(),
            six=_arm(),
            shared=0,
            roi_delta=dict(fresh=None, older=None),
            coverage=dict(fresh=0, older=0, missing=0, floor=0),
        )
        for key in KEYS
    }
    report = dict(version=1, paired=0, settled=0, unbound=0, open=0, markets=markets)
    path = forms._path(folder / DB)
    if not path:
        return report
    with ExitStack() as stack:

        def reader(path, validate):
            if path is not None:
                conn = stack.enter_context(
                    closing(forms._open(path, "ro", timeout=0.5))
                )
                conn.execute("BEGIN")
                validate(conn)
                return conn

        predictions = reader(path, _schema)
        finals = reader(forms._path(folder / _FORM), forms._check_schema)
        prices = reader(forms._path(folder / offers.DB), offers._schema)
        deadline = monotonic() + 10
        for record in predictions.execute(
            "SELECT * FROM predictions WHERE recorded<=?", (cutoff,)
        ):
            if monotonic() > deadline:
                raise TimeoutError("DC study time limit")
            _validate(record)
            report["paired"] += 1
            row = _result(finals, record, cutoff)
            settled = row is not None and row[17] is not None and row[17] <= cutoff
            report["unbound"] += int(row is None)
            report["open"] += int(row is not None and not settled)
            report["settled"] += int(settled)
            # Exact fixture/teams/league/scope/version + packet time and published precision.
            ref = (*record[:6], record[7], "same_competition")
            for i, key in enumerate(KEYS):
                ps = record[8 + i], record[11 + i]
                status, price = offers._entry(
                    prices, ref, key, revision=(record[5], round(ps[0], 9)), as_of=now
                )
                outcome = (
                    int(
                        market_outcome(
                            market_spec_for_projection(key), row[15], row[16]
                        )
                    )
                    if settled
                    else None
                )
                _tally(markets[key], ps, outcome, status, price)
    for market in markets.values():
        for name in ("base", "six"):
            arm = market[name]
            if report["settled"]:
                arm["brier"] /= report["settled"]
            if arm["decided"]:
                arm["rate"] = arm["hits"] / arm["decided"]
            for tier in ("fresh", "older"):
                bucket = arm[tier]
                if bucket["n"]:
                    bucket["roi"] = bucket["net"] / bucket["n"]
        for tier in ("fresh", "older"):
            incumbent = market["base"][tier]["roi"]
            proposed = market["six"][tier]["roi"]
            if incumbent is not None and proposed is not None:
                market["roi_delta"][tier] = proposed - incumbent
    return report


def write_review(folder, *, now):
    report = review(folder, now=now)
    report["generated_at"] = forms._clock(now)
    atomic_write_text(
        Path(folder) / REPORT, json.dumps(report, allow_nan=False, sort_keys=True)
    )
    return report
