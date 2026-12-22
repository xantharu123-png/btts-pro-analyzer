"""Compare football rankings on identical, frozen pre-price pools. No provider or wager writes."""

from contextlib import closing
import json
import sqlite3

from football_form_comparison import _check_schema, _clock, _integer, _open, _path, _verify_stored_row
from riskobet_domain import stable_event_key
from riskobet_settlement import FootballResult, settle_football
from riskobet_store import RiskBetStore


POLICY = "riskobet-football-probability-v4"
FACTOR = "football_selection_pair_v1"
_LEGACY = {
    "result_90_minutes": 1.20,
    "draw_90_minutes": 1.,
    "double_chance_90_minutes": .45,
    "underdog_team_over_0_5_90_minutes": .30,
    "underdog_team_over_1_5_90_minutes": .80,
}


def encode_pair(fixture, league, home, away, side, probabilities):
    """The only use of v3 weights. Both arms use the same eligible set, even for ties."""
    ids = [_integer(v) for v in (fixture, league, home, away)]
    if (home == away or side not in ("home", "away") or not probabilities
            or not probabilities.keys() <= _LEGACY.keys()
            or any(type(p) not in (int, float) or not 0 <= p <= 1 for p in probabilities.values())):
        raise ValueError("invalid football selection pair")
    old = max(probabilities, key=lambda k: (probabilities[k] * _LEGACY[k], probabilities[k], k))
    new = max(probabilities, key=lambda k: (probabilities[k], k))
    return json.dumps(dict(ids=ids, side=side, p=probabilities, old=old, new=new),
                      sort_keys=True, separators=(",", ":"), allow_nan=False)


def _selection(market, side):
    if market == "draw_90_minutes":
        return "draw"
    return side + "_or_draw" if market == "double_chance_90_minutes" else side


def _decode(snapshot, factor, candidates):
    row = json.loads(factor["summary"])
    p, ids, side = row["p"], row["ids"], row["side"]
    if (factor["role"] != "DISPLAY_ONLY" or factor["source"] != POLICY
            or encode_pair(*ids, side, p) != factor["summary"]
            or stable_event_key("football", "api-football", str(ids[0])) != snapshot["event_key"]
            or not any(f["factor_key"] == f"football_fixture_id:{ids[0]}" and f["role"] == "MODEL"
                       for f in snapshot["factors"])):
        raise ValueError("invalid selection comparison binding")
    expected = sorted(p, key=lambda k: (p[k], k), reverse=True)[:2]
    actual = [(c["market_key"], c["selection_key"], c["model_probability"]) for c in candidates
              if c["snapshot_id"] == snapshot["snapshot_id"] and c["policy_version"] == POLICY
              and c["event_key"] == snapshot["event_key"] and c["starts_at"] == snapshot["starts_at"]]
    if sorted(actual) != sorted((k, _selection(k, side), p[k]) for k in expected):
        raise ValueError("selection comparison does not match frozen candidates")
    return row


def _first_pairs(path, as_of):
    """Verify membership, then keep the first pre-kickoff decision per fixture."""
    first = {}
    reader = object.__new__(RiskBetStore)  # never initialise/migrate the production store
    with closing(_open(path, "ro")) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        runs = conn.execute(
            """SELECT DISTINCT r.run_id, r.completed_at FROM candidates c
               JOIN run_candidates rc ON (rc.candidate_id, rc.snapshot_id)=(c.candidate_id, c.snapshot_id)
               JOIN runs r ON r.run_id=rc.run_id
               WHERE c.policy_version=? AND r.status IN ('COMPLETE','PARTIAL')
               ORDER BY r.completed_at, r.run_id""", (POLICY,))
        for run_id, completed in runs:
            if _clock(completed) > as_of:
                continue
            run = reader._verified_run_payload(conn, run_id)
            snapshots, candidates = reader._verified_frozen_memberships(conn, run)
            for snapshot in snapshots:
                if snapshot["sport"] != "football":
                    continue
                factors = [f for f in snapshot["factors"] if f["factor_key"] == FACTOR]
                if not factors:
                    continue
                factor, = factors
                start = _clock(snapshot["starts_at"])
                if not _clock(snapshot["modeled_at"]) <= _clock(completed) < start:
                    continue
                row = _decode(snapshot, factor, candidates)
                first.setdefault(row["ids"][0], (start, row))
    return first


def _score(stats, row, result):
    hits = {}
    for arm in ("old", "new"):
        market = row[arm]
        hit = settle_football(result, market, _selection(market, row["side"])).status.value
        if hit not in ("WIN", "LOSS"):
            raise ValueError("nonfinal comparison outcome")
        hits[arm] = int(hit == "WIN")
        totals = stats[arm]
        totals["hits"] += hits[arm]
        totals["expected"] += row["p"][market]
        error = (row["p"][market] - hits[arm]) ** 2
        totals["brier"] = ((totals["brier"] or 0.) * stats["settled"] + error) / (stats["settled"] + 1)
        bucket = totals["markets"].setdefault(market, dict(settled=0, hits=0, expected=0.))
        bucket["settled"] += 1
        bucket["hits"] += hits[arm]
        bucket["expected"] += row["p"][market]
    stats["settled"] += 1
    stats["different"] += int(row["old"] != row["new"])
    stats["new_only"] += int(hits["new"] > hits["old"])
    stats["old_only"] += int(hits["new"] < hits["old"])
    for dimension, key in (("by_league", str(row["ids"][1])), ("by_side", row["side"])):
        bucket = stats[dimension].setdefault(key, dict(settled=0, old_hits=0, new_hits=0))
        bucket["settled"] += 1
        bucket["old_hits"] += hits["old"]
        bucket["new_hits"] += hits["new"]


def report(directory, as_of):
    """Bind FT by provider ID, league, ordered teams and kickoff. Never infer a missing score."""
    clock = _clock(as_of)
    risks = _path(directory / "riskobet.db")
    first = _first_pairs(risks, clock) if risks else {}
    stats = dict(policy=POLICY, generated_at=clock, paired=len(first), pending=0, unmatched=0,
                 settled=0, different=0, new_only=0, old_only=0, by_league={}, by_side={},
                 old=dict(hits=0, expected=0., brier=None, markets={}),
                 new=dict(hits=0, expected=0., brier=None, markets={}))
    forms = _path(directory / "football_form_comparison.db")
    if not forms or not first:
        stats["pending"] = len(first)
        return stats
    with closing(_open(forms, "ro")) as conn:
        conn.execute("BEGIN")
        _check_schema(conn)
        for fixture, (start, row) in first.items():
            rows = conn.execute("SELECT * FROM form_pairs WHERE fixture_id=? LIMIT 2", (fixture,)).fetchall()
            if not rows:
                stats["unmatched"] += 1
                continue
            native = rows[0]
            if len(rows) != 1 or native[:4] != tuple(row["ids"]) or native[4] != start:
                stats["unmatched"] += 1
                continue
            _verify_stored_row(native)
            if not native[17] or native[17] > clock:
                stats["pending"] += 1
                continue
            _score(stats, row, FootballResult("final", native[15], native[16]))
    return stats
