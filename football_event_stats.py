"""Bounded HT/FT facts for matches already in the live research archive."""
import json
import logging
import sqlite3

import redcard_events as football


# No labelled FT corners or final score here: fixtures already owns them.
COUNTERS = {
    "total shots": "shots", "shots on goal": "target", "shots off goal": "off_target",
    "blocked shots": "blocked", "goalkeeper saves": "saves", "fouls": "fouls",
    "offsides": "offsides", "yellow cards": "yellow", "red cards": "red",
}
_METRICS = {"HT": ("goals", "corners", *COUNTERS.values()), "FT": ("goal_timeline", *COUNTERS.values())}
_KINDS = {"normal goal": "goal", "goal": "goal", "own goal": "own", "penalty": "penalty"}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS football_event_stats_v1 (
    fixture_id INTEGER NOT NULL REFERENCES fixtures(id),
    phase TEXT NOT NULL CHECK (phase IN ('HT','FT')),
    metric TEXT NOT NULL CHECK (metric IN ('goals','corners','goal_timeline','shots','target',
                                         'off_target','blocked','saves','fouls','offsides','yellow','red')),
    home INTEGER, away INTEGER, timeline_json TEXT,
    observed_at TEXT NOT NULL, source TEXT NOT NULL CHECK (source IN ('ticker','forecast_inline','forecast_stats')),
    conflict_at TEXT,
    PRIMARY KEY(fixture_id,phase,metric),
    CHECK ((metric='goal_timeline' AND phase='FT' AND home IS NULL AND away IS NULL
            AND timeline_json IS NOT NULL AND length(timeline_json) <= 2048)
        OR (metric!='goal_timeline' AND (phase='HT' OR metric NOT IN ('goals','corners'))
            AND home IS NOT NULL AND home BETWEEN 0 AND 250
            AND away IS NOT NULL AND away BETWEEN 0 AND 250 AND timeline_json IS NULL))
) WITHOUT ROWID
"""


def _timeline(row, names):
    """Store only ordered, score-proved regulation goals, never player IDs or raw events."""
    from live_football_source import _valid_child

    events = row.get("events")
    if not isinstance(events, list) or len(events) > 256:
        return None
    kinds = {}
    for event in events:
        if not _valid_child(event, row["fixture"]["id"], names):
            return None
        if event.get("type") not in ("Goal", "Var", "Card", "subst", "Subst"):
            return None
        if event["type"] in ("Var", "Goal"):
            review = (str(event.get("detail") or "") + " " + str(event.get("comments") or "")).casefold()
            if any(term in review for term in ("review", "var check", "pending")):
                return None
        if event["type"] != "Goal":
            continue
        label = event.get("detail")
        if not isinstance(label, str):
            return None
        try:
            if not football.scoring_goal(event):
                continue
            clock = football.regulation_clock(event, "FT")
        except ValueError:
            return None
        kind = _KINDS.get(label.strip().casefold())
        if clock is None or clock in kinds or kind is None:
            return None  # Same clock: provider list order is not a tiebreaker.
        kinds[clock] = kind
    goals = football.verified_goal_timeline(row, events)
    if goals is None:
        return None
    return json.dumps([(*clock, side, kinds[clock]) for clock, side in goals], separators=(",", ":"))


def _facts(row, phase, names, score, counts, source):
    if phase == "HT":
        yield "HT", "goals", *score, None
    elif source != "forecast_stats":
        # A separate statistics receipt is not another sighting of earlier fixture details.
        half = football.score_pair((row.get("score") or {}).get("halftime"))
        if half is not None and all(a <= b for a, b in zip(half, score)):
            yield "HT", "goals", *half, None
        timeline = _timeline(row, names)
        if timeline is not None:
            yield "FT", "goal_timeline", None, None, timeline

    pairs = {}
    for key, metric in COUNTERS.items():
        pair = tuple(team.get(key) for team in counts)
        if all(type(n) is int and 0 <= n <= 250 for n in pair):
            pairs[metric] = pair
    if phase == "HT":
        corners = tuple(team.get("corner kicks") for team in counts)
        if all(type(n) is int and 0 <= n <= 250 for n in corners):
            pairs["corners"] = corners
    if "shots" in pairs and any(
        count > total for k in ("target", "off_target", "blocked") if k in pairs
        for count, total in zip(pairs[k], pairs["shots"])
    ):
        for k in ("shots", "target", "off_target", "blocked"):
            pairs.pop(k, None)
    for metric, pair in pairs.items():
        yield phase, metric, *pair, None


def _crosscheck(db, fid, stamp):
    """Quarantine decreases, and goal orders disproved by a separate break packet."""
    facts = {(r["phase"], r["metric"]): r for r in db.execute(
        "SELECT * FROM football_event_stats_v1 WHERE fixture_id=?", (fid,))}
    final = db.execute("SELECT * FROM fixtures WHERE id=?", (fid,)).fetchone()
    disputed = set()
    for metric in _METRICS["HT"]:
        half = facts.get(("HT", metric))
        if half is None:
            continue
        if metric == "goals":
            pair = final["final_home"], final["final_away"]
            order = facts.get(("FT", "goal_timeline"))
            if order is not None:
                first = [event[3] for event in json.loads(order["timeline_json"]) if event[0] == 1]
                if (half["conflict_at"] or (first.count("home"), first.count("away")) != (half["home"], half["away"])):
                    disputed.add("goal_timeline")
        elif metric == "corners":
            pair = final["final_home_corners"], final["final_away_corners"]
        elif (full := facts.get(("FT", metric))) is not None:
            pair = full["home"], full["away"]
        else:
            continue
        if None not in pair and (half["home"] > pair[0] or half["away"] > pair[1]):
            disputed.add(metric)
    db.executemany("""UPDATE football_event_stats_v1 SET conflict_at=?
                      WHERE fixture_id=? AND metric=? AND conflict_at IS NULL AND observed_at<=?""",
                   ((stamp, fid, k, stamp) for k in disputed))


def _store(db, fid, phase, facts, stamp, source):
    db.execute(_SCHEMA)
    before = db.total_changes
    db.executemany("""
        INSERT INTO football_event_stats_v1
            (fixture_id,phase,metric,home,away,timeline_json,observed_at,source)
        VALUES (?,?,?,?,?,?,?,?)
        ON CONFLICT(fixture_id,phase,metric) DO UPDATE SET conflict_at=excluded.observed_at
        WHERE conflict_at IS NULL AND excluded.observed_at>=observed_at
          AND (home IS NOT excluded.home OR away IS NOT excluded.away OR timeline_json IS NOT excluded.timeline_json)
    """, ((fid, *fact, stamp, source) for fact in facts))
    if phase == "FT":
        _crosscheck(db, fid, stamp)
    return db.total_changes != before


def record(db, row, names, score, counts, stamp, source):
    """Preserve first sighting and disagreement; optional details never replace main evidence."""
    phase = row["fixture"]["status"]["short"]
    facts = list(_facts(row, phase, names, score, counts, source))
    if not facts:
        return False
    db.execute("SAVEPOINT event_stats")
    try:
        return _store(db, row["fixture"]["id"], phase, facts, stamp, source)
    except (sqlite3.Error, ValueError, TypeError, LookupError) as error:
        if not db.in_transaction:
            raise
        db.execute("ROLLBACK TO event_stats")
        logging.getLogger(__name__).warning("Optional football event statistics unavailable: %s", type(error).__name__)
        return False
    finally:
        if db.in_transaction:
            db.execute("RELEASE event_stats")


def coverage(db=None):
    """Count only unchallenged facts on the already observed cohort; legacy archives stay read-only."""
    out = {phase: dict.fromkeys(metrics, 0) for phase, metrics in _METRICS.items()}
    out["conflicting_metrics"] = 0
    if db is None or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='football_event_stats_v1'").fetchone():
        return out
    for phase, metric, usable, conflicts in db.execute("""
        SELECT d.phase,d.metric,SUM(d.conflict_at IS NULL),SUM(d.conflict_at IS NOT NULL)
        FROM football_event_stats_v1 d JOIN fixtures f ON f.id=d.fixture_id
        WHERE f.result_conflict=0 AND (d.phase='HT' OR f.result_at IS NOT NULL)
        GROUP BY d.phase,d.metric
    """):
        if phase not in _METRICS or metric not in _METRICS[phase]:
            raise ValueError("unsupported football event statistic")
        out[phase][metric] = usable
        out["conflicting_metrics"] += conflicts
    return out
