"""Bounded, offline-scored live forecast comparison. Never a public tip queue."""

from collections import defaultdict
from collections.abc import Sequence
from contextlib import closing
from datetime import timedelta
import json
import math
from pathlib import Path
import sqlite3
from statistics import fmean, stdev

from live_market_comparison import catalog_sides, final_verdict, market_open
from live_tip_ledger import (
    DB_PATH,
    LIVE_ONLY_COMPARISON_POLICY_VERSION,
    MAX_SNAPSHOT_AGE_SECONDS,
    TIMELINE_MARKETS,
    VOID,
    _SCHEMA as _PUBLIC_SCHEMA,
    _id,
    _nested,
    _now,
    _resolve,
    _utc,
)
import redcard_events as evidence


STUDY_VERSION = 1
MAX_WINDOWS = 5_000
MIN_INTERVAL_GAMES = 30
_MAX_PAIRS_BYTES = 4_096
_MAX_VERDICTS_BYTES = 1_024
_SCHEMA = """
CREATE TABLE IF NOT EXISTS live_pressure_windows (
    version INTEGER NOT NULL CHECK(version = 1),
    fixture_id INTEGER NOT NULL, home_id INTEGER NOT NULL, away_id INTEGER NOT NULL,
    scheduled_start TEXT NOT NULL, snapshot_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
    bucket INTEGER NOT NULL CHECK(bucket BETWEEN 1 AND 5),
    minute INTEGER NOT NULL CHECK(minute BETWEEN 15 AND 89 AND bucket = minute / 15),
    phase TEXT NOT NULL CHECK(phase IN ('1H', '2H')),
    home_goals INTEGER NOT NULL CHECK(home_goals BETWEEN 0 AND 30),
    away_goals INTEGER NOT NULL CHECK(away_goals BETWEEN 0 AND 30),
    pairs_json TEXT NOT NULL CHECK(length(pairs_json) <= 4096),
    verdicts_json TEXT CHECK(length(verdicts_json) <= 1024), settled_at TEXT,
    result_status TEXT, result_home INTEGER, result_away INTEGER,
    CHECK((verdicts_json IS NULL) = (settled_at IS NULL)),
    PRIMARY KEY(fixture_id, bucket)
);
"""


def _table_exists(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_pressure_windows'").fetchone()


def _checked_pairs(pairs, score):
    open_catalogue = {(market, side) for market, sides in catalog_sides().items() for side in sides
                      if market_open(market, side, *score)}
    if not isinstance(pairs, Sequence) or len(pairs) != len(open_catalogue):
        raise ValueError("Require a complete paired catalogue of open markets")
    checked = []
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 4:
            raise ValueError("Invalid comparison pair")
        market, side, base, recent = pair
        if (not isinstance(market, str) or not isinstance(side, str)
                or (market, side) not in open_catalogue
                or not all(type(p) in (int, float) and 0 <= p <= 1 for p in (base, recent))):
            raise ValueError("Invalid, duplicate, or closed comparison pair")
        open_catalogue.remove((market, side))
        checked.append((market, side, base, recent))
    return sorted(checked)


def _checked_window(fixture_id, home_id, away_id, scheduled_start, snapshot_at, minute, phase,
                    home_goals, away_goals, now):
    kickoff, snapshot, recorded = _utc(scheduled_start), _utc(snapshot_at), _now(now)
    score = evidence.score_pair({"home": home_goals, "away": away_goals})
    if (not all(_id(x) for x in (fixture_id, home_id, away_id)) or home_id == away_id or score is None
            or phase not in ("1H", "2H") or type(minute) is not int or not 15 <= minute < 90
            or (phase == "1H" and minute > 45) or evidence.period_clock(phase, minute) is None
            or not timedelta(0) <= recorded - snapshot <= timedelta(seconds=MAX_SNAPSHOT_AGE_SECONDS)
            or not timedelta(minutes=minute - 5) <= snapshot - kickoff <= timedelta(minutes=minute + 60)):
        raise ValueError("Invalid research fixture, phase, or live clock")
    return kickoff, snapshot, recorded, score


def record_live_pressure_pair(*, fixture_id, home_id, away_id, scheduled_start, snapshot_at,
                              minute, phase, home_goals, away_goals, pairs, now=None,
                              db_path=DB_PATH) -> bool:
    """Keep the first prospectively observed complete pair in each 15-minute bucket."""
    kickoff, snapshot, recorded, score = _checked_window(
        fixture_id, home_id, away_id, scheduled_start, snapshot_at, minute, phase, home_goals, away_goals, now,
    )
    paired = json.dumps(_checked_pairs(pairs, score), separators=(",", ":"), allow_nan=False)
    if len(paired) > _MAX_PAIRS_BYTES:
        raise ValueError("Comparison exceeds its storage bound")
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=.2)) as conn, conn:
        # A study may observe a match before a public tip exists. Initialize the
        # normal empty table so the public worker remains usable; never add a public row.
        if not _table_exists(conn):
            conn.executescript(_PUBLIC_SCHEMA + _SCHEMA)
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute(
            "SELECT home_id,away_id,scheduled_start,bucket,snapshot_at,recorded_at,verdicts_json "
            "FROM live_pressure_windows WHERE fixture_id=? ORDER BY bucket DESC LIMIT 1", (fixture_id,),
        ).fetchone()
        bucket = minute // 15
        if previous is not None:
            if previous[:3] != (home_id, away_id, kickoff.isoformat()):
                raise ValueError("Research fixture identity changed")
            if (bucket <= previous[3] or snapshot <= _utc(previous[4]) or recorded < _utc(previous[5])
                    or previous[6] is not None):
                return False
        if conn.execute("SELECT count(*) FROM live_pressure_windows").fetchone()[0] >= MAX_WINDOWS:
            return False
        conn.execute("""INSERT INTO live_pressure_windows
            (version,fixture_id,home_id,away_id,scheduled_start,snapshot_at,recorded_at,
             bucket,minute,phase,home_goals,away_goals,pairs_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (STUDY_VERSION, fixture_id, home_id, away_id, kickoff.isoformat(), snapshot.isoformat(),
             recorded.isoformat(), bucket, minute, phase, *score, paired))
        return True


def _stored_pairs(row):
    if (row["version"] != STUDY_VERSION or len(row["pairs_json"]) > _MAX_PAIRS_BYTES
            or row["bucket"] != row["minute"] // 15):
        raise ValueError("Unknown or oversized study row")
    _, _, _, score = _checked_window(
        row["fixture_id"], row["home_id"], row["away_id"], row["scheduled_start"], row["snapshot_at"],
        row["minute"], row["phase"], row["home_goals"], row["away_goals"], row["recorded_at"],
    )
    pairs = json.loads(row["pairs_json"])
    canonical = _checked_pairs(pairs, score)
    if pairs != [list(pair) for pair in canonical]:
        raise ValueError("Noncanonical research pair order")
    return canonical


def settle_live_pressure_pairs(conn, fixture, status, final, timeline, *, checked_at, terminal_received_at):
    """Reuse only a terminal fixture and timeline the public worker already verified and fetched."""
    if (not _table_exists(conn) or not isinstance(status, str)
            or status not in evidence.FINISHED_STATUSES | VOID
            or (status in evidence.FINISHED_STATUSES and (final is None or evidence.regulation_result(fixture) != final))):
        return
    native = _nested(fixture, "fixture")
    native_id = _nested(native, "id")
    home_id, away_id = (_nested(fixture, "teams", side, "id") for side in ("home", "away"))
    if (not all(_id(x) for x in (native_id, home_id, away_id)) or home_id == away_id
            or _nested(native, "status", "short") != status):
        return
    checked, received = _utc(checked_at), _utc(terminal_received_at)
    if received < checked:
        return  # Contradictory local clock; never backdate a terminal result.
    try:
        kickoff = _utc(native.get("date"))
        if ("timestamp" in native and (type(native["timestamp"]) is not int
                                      or native["timestamp"] != kickoff.timestamp())):
            return
    except (ValueError, OverflowError, OSError):
        return
    rows = conn.execute("""SELECT * FROM live_pressure_windows WHERE fixture_id=? AND home_id=? AND away_id=?
        AND scheduled_start=? AND recorded_at<=? AND verdicts_json IS NULL""",
        (native_id, home_id, away_id, kickoff.isoformat(), checked.isoformat())).fetchall()
    for row in rows:
        try:
            pairs = _stored_pairs(row)
        except (ValueError, TypeError, OverflowError):
            continue
        verdicts = []
        for market, side, _, _ in pairs:
            result = _resolve(dict(market=market, side=side, phase=row["phase"], minute=row["minute"], extra=0,
                                   home_goals=row["home_goals"], away_goals=row["away_goals"],
                                   policy_version=LIVE_ONLY_COMPARISON_POLICY_VERSION), status, final, timeline)
            verdicts.append(result[0] if result is not None else None)
        conn.execute("""UPDATE live_pressure_windows SET verdicts_json=?, result_status=?, result_home=?,
            result_away=?, settled_at=? WHERE fixture_id=? AND bucket=? AND verdicts_json IS NULL""",
            (json.dumps(verdicts, separators=(",", ":")), status, *(final or (None, None)), received.isoformat(),
             native_id, row["bucket"]))


def _stored_verdicts(row, pairs, cutoff):
    raw, status = row["verdicts_json"], row["result_status"]
    if raw is None:
        if any(row[k] is not None for k in ("settled_at", "result_status", "result_home", "result_away")):
            raise ValueError("Unexpected terminal evidence")
        return ["open"] * len(pairs)
    settled = _utc(row["settled_at"])
    if settled < _utc(row["recorded_at"]) or len(raw) > _MAX_VERDICTS_BYTES:
        raise ValueError("Invalid study settlement clock or size")
    verdicts = json.loads(raw)
    if (not isinstance(verdicts, list) or len(verdicts) != len(pairs)
            or (status in VOID and (any(v != "void" for v in verdicts)
                                    or row["result_home"] is not None or row["result_away"] is not None))
            or (status in evidence.FINISHED_STATUSES and (
                evidence.score_pair({"home": row["result_home"], "away": row["result_away"]}) is None
                or any(v not in ("won", "lost", None) for v in verdicts)))
            or status not in evidence.FINISHED_STATUSES | VOID):
        raise ValueError("Invalid study settlement evidence")
    if settled > cutoff:
        return ["open"] * len(pairs)
    if status in evidence.FINISHED_STATUSES:
        for (market, side, _, _), verdict in zip(pairs, verdicts):
            if market not in TIMELINE_MARKETS:
                won = final_verdict(market, side, row["result_home"], row["result_away"])
                if type(won) is not bool or verdict != ("won" if won else "lost"):
                    raise ValueError("Study settlement contradicts its regulation score")
    return verdicts


def _log_loss(p, observed):
    # Avoid mathematical infinity for exact 0/1 while keeping the defined pairing.
    return -math.log(max(1e-15, p if observed else 1 - p))


class _Comparison:
    def __init__(self):
        self.windows = set()
        self.open = self.decided = self.void = self.unscored = 0
        self.scores = defaultdict(lambda: [0., 0., 0., 0., 0])

    def add(self, window, verdict, base, recent):
        self.windows.add(window)
        if verdict in ("won", "lost"):
            y = int(verdict == "won")
            self.decided += 1
            row = self.scores[window[0]]
            for i, score in enumerate(((base - y)**2, (recent - y)**2, _log_loss(base, y), _log_loss(recent, y))):
                row[i] += score
            row[-1] += 1
        elif verdict == "open":
            self.open += 1
        elif verdict == "void":
            self.void += 1
        else:
            self.unscored += 1

    def report(self):
        # Each fixture votes once: its minute windows and market sides correlate.
        cluster = [tuple(score / count for score in (b1, b2, l1, l2))
                   for b1, b2, l1, l2, count in self.scores.values()]
        b1, b2, l1, l2 = map(fmean, zip(*cluster)) if cluster else (None,) * 4
        deltas = [new - old for old, new, _, _ in cluster]
        delta = fmean(deltas) if deltas else None
        interval = None
        if len(deltas) >= MIN_INTERVAL_GAMES:
            radius = 1.96 * stdev(deltas) / math.sqrt(len(deltas))
            interval = [delta - radius, delta + radius]
        return dict(windows=len(self.windows), games=len({fixture for fixture, _ in self.windows}),
                    scored_games=len(cluster), decided=self.decided, open=self.open, void=self.void,
                    unscored=self.unscored, baseline_brier=b1, recent_brier=b2, baseline_log_loss=l1,
                    recent_log_loss=l2, brier_delta_recent_minus_baseline=delta,
                    brier_delta_fixture_ci95=interval)


def live_pressure_study_report(*, db_path=DB_PATH, as_of=None, capture_from=None, capture_before=None):
    """Read-only paired Brier/log loss; no claim on unobserved fixtures or profit."""
    cutoff = _now(as_of)
    lower = _utc(capture_from) if capture_from is not None else None
    upper = _utc(capture_before) if capture_before is not None else None
    if lower is not None and upper is not None and lower >= upper:
        raise ValueError("Capture interval is empty or reversed")
    all_markets, markets, invalid = _Comparison(), defaultdict(_Comparison), 0
    path = Path(db_path)
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            if _table_exists(conn):
                rows = conn.execute("SELECT * FROM live_pressure_windows ORDER BY fixture_id,bucket")
                for row in rows:
                    try:
                        recorded = _utc(row["recorded_at"])
                        if recorded > cutoff or (lower is not None and recorded < lower) or (upper is not None and recorded >= upper):
                            continue
                        pairs = _stored_pairs(row)
                        verdicts = _stored_verdicts(row, pairs, cutoff)
                    except (ValueError, TypeError, OverflowError):
                        invalid += 1
                        continue
                    window = (row["fixture_id"], row["bucket"])
                    for (market, _, base, recent), verdict in zip(pairs, verdicts):
                        all_markets.add(window, verdict, base, recent)
                        markets[market].add(window, verdict, base, recent)
    return dict(study_version=STUDY_VERSION, weighting="equal_fixture_weight",
                interval="paired_fixture_mean_normal_approximation", interval_min_games=MIN_INTERVAL_GAMES,
                overall=all_markets.report(), by_market={market: group.report() for market, group in markets.items()},
                invalid_windows=invalid, limits=["regular_public_settlement_fixtures_only",
                    "relative_markets_need_an_already_fetched_verified_timeline", "descriptive_not_a_release_gate"])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    for option in ("as-of", "capture-from", "capture-before"):
        parser.add_argument(f"--{option}", help="Timezone-aware ISO 8601 timestamp")
    args = parser.parse_args()
    print(json.dumps(live_pressure_study_report(db_path=args.db, as_of=args.as_of,
                                               capture_from=args.capture_from, capture_before=args.capture_before),
                     allow_nan=False, indent=2, sort_keys=True))
