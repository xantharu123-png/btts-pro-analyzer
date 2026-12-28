"""Prospective timer-only picks in the stats archive. No display claims or HTTP queue."""
from datetime import datetime, timedelta

from live_football_source import _valid_child, analyze_detail
from live_recent_pressure import _sample, measured_window
from live_tip_selection import _assess_live_fixture
from live_tip_ledger import MAX_SNAPSHOT_AGE_SECONDS, TIMELINE_MARKETS, _resolve
import redcard_events as evidence


SCHEMA = """
CREATE TABLE IF NOT EXISTS live_automatic_tips_v1 (
    fixture_id INTEGER NOT NULL, market TEXT NOT NULL, side TEXT NOT NULL,
    phase TEXT NOT NULL, minute INTEGER NOT NULL, extra INTEGER NOT NULL,
    home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
    home_team TEXT NOT NULL, away_team TEXT NOT NULL, selection TEXT NOT NULL,
    start_minute INTEGER NOT NULL, start_extra INTEGER NOT NULL,
    model_version TEXT NOT NULL, probability REAL NOT NULL CHECK(probability BETWEEN 0 AND 1),
    lift REAL NOT NULL, snapshot_at TEXT NOT NULL, computed_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','won','lost','void','conflict')),
    settled_at TEXT, result_status TEXT, result_home INTEGER, result_away INTEGER,
    result_next TEXT, result_minute INTEGER,
    PRIMARY KEY(fixture_id,market,side),
    FOREIGN KEY(fixture_id,phase,minute,extra) REFERENCES live_samples(fixture_id,phase,minute,extra)
) WITHOUT ROWID
"""
# The regular tick is two minutes apart; allow transport jitter, not a missing tick.
MAX_GAP = timedelta(seconds=150)


def _window(db, row, received):
    latest, issue = _sample(row)
    if issue or latest.malformed:
        return None
    phase = row["fixture"]["status"]["short"]
    samples = db.execute("""
        SELECT s.*, home_xg, away_xg, xg_revised_at FROM live_samples s
        LEFT JOIN live_xg_v1 USING(fixture_id,phase,minute,extra)
        WHERE fixture_id=? AND phase=? ORDER BY minute DESC, extra DESC LIMIT 11
        """, (latest.fixture_id, phase))
    counters = []
    last_stamp = received
    last_minute = end = sum(latest.clock[1:])
    regime = None
    for s in samples:
        stamp = datetime.fromisoformat(s["observed_at"])
        clock = evidence.period_clock(phase, s["minute"], s["extra"])
        if (not clock or not s["regime"] or s["revised"] or s["xg_revised_at"]
                or not s["has_xg"] or (s["home_goals"], s["away_goals"]) != latest.regime[0]):
            return None
        minute = sum(clock[1:])
        if not counters:
            if stamp != received or clock != latest.clock:
                return None  # Never act on a duplicate, reversed clock or stale archive row.
            regime = s["regime"]
        elif (s["regime"] != regime or not timedelta(0) < last_stamp - stamp <= MAX_GAP
              or received - stamp > timedelta(minutes=10)
              or (last_stamp - stamp).total_seconds() < 60 * (last_minute - minute - 1)
              or (received - stamp).total_seconds() < 60 * (end - minute - 1)):
            return None
        pairs = {metric: (s["home_" + key], s["away_" + key]) for metric, key in (
            ("shots", "shots"), ("on_target", "target"), ("corners", "corners"), ("xg", "xg"))}
        if any(None in pair for pair in pairs.values()):
            return None
        counters.append(pairs)
        if end - minute >= 5:
            window, status = measured_window(latest, clock, counters[::-1])
            return window if status == "ready" else None
        last_stamp, last_minute = stamp, minute
    return None


def capture(db, row, received, clock):
    """Only a newly ingested, still live observation can generate a receipt."""
    ordinary, dismissal = analyze_detail(row, live_only=True)
    if not ordinary or not (window := _window(db, row, received)):
        return 0
    best, _ = _assess_live_fixture(
        row, ordinary, dismissal, age=(clock() - received).total_seconds(),
        freemode=False, recent_window=window, phase_status="ready")
    if not best:
        return 0
    candidate, item, _ = best
    pick = item["live_comparison"]
    now = clock()
    if not 0 <= (now - received).total_seconds() <= MAX_SNAPSHOT_AGE_SECONDS:
        return 0
    return db.execute("""
        INSERT INTO live_automatic_tips_v1
        (fixture_id,market,side,phase,minute,extra,home_goals,away_goals,home_team,away_team,
         selection,start_minute,start_extra,model_version,probability,lift,snapshot_at,computed_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(fixture_id,market,side) DO NOTHING""",
        (item["fixture_id"], pick["market"], pick["side"], item["phase_data"]["status"],
         window["to_minute"], window["to_extra"], item["home_score"], item["away_score"],
         item["home_team"], item["away_team"], candidate.selection,
         window["from_minute"], window["from_extra"], item["model_version"],
         candidate.model_probability / 100, pick["lift"], received.isoformat(timespec="microseconds"),
         now.isoformat(timespec="microseconds"))).rowcount


def settle(db, row, names, status, final, stamp):
    """Use the already validated terminal packet. Never request events or an extra result."""
    fid = row["fixture"]["id"]
    tips = db.execute("SELECT * FROM live_automatic_tips_v1 WHERE fixture_id=? AND status='open' "
                      "AND computed_at < ?", (fid, stamp)).fetchall()
    if not tips:
        return 0
    events = row.get("events")
    timeline = None
    if (any(t["market"] in TIMELINE_MARKETS for t in tips)
            and isinstance(events, list) and all(_valid_child(e, fid, names) for e in events)):
        timeline = evidence.verified_goal_timeline(row, events)
    count = 0
    for tip in tips:
        result = _resolve(tip, status, final, timeline, automatic=True)
        if result is None:
            continue
        verdict, scorer, minute = result
        count += db.execute("""
            UPDATE live_automatic_tips_v1 SET status=?,result_status=?,result_home=?,result_away=?,
                result_next=?,result_minute=?,settled_at=?
            WHERE fixture_id=? AND market=? AND side=? AND status='open'""",
            (verdict, status, *(final or (None, None)), scorer, minute,
             stamp, fid, tip["market"], tip["side"])).rowcount
    return count
