"""First paired, pregame NHL decisions. No outcome inspection or rollout switch."""
from collections import defaultdict
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

from context_models.contracts import canonical_timestamp, digest
from context_models.dataset import _reader
from nhl_comparison import VERSION, FACTORS
from scanners.completed_history import utc_time
from sports_prematch import MIN_TRAINING_GAMES, MODEL_VERSION
from team_sport_forecasts import SOURCE, valid_research_row

FILENAME = "nhl_context_trials.db"


def _now():
    return datetime.now(timezone.utc)


def _prob(p):
    return type(p) in (int, float) and 0 < p < 1


def _bind(rows, entry, now):
    if len(rows) != 2 or not all(valid_research_row(row) for row in rows):
        return None
    a, b = rows
    snap = a["team_sport_snapshot"]
    model = snap["team_sport_forecast"]
    start, made = utc_time(a["scheduled_start"]), utc_time(a["modeled_at"])
    trial = utc_time(entry["decision_at"])
    key = a["provider_event_id"]
    if (not re.fullmatch(r"20\d\d0[23]\d{4}", key) or b["team_sport_snapshot"] != snap
            or a["selection"] == b["selection"] or model["model_version"] != MODEL_VERSION
            or entry["version"] != VERSION or entry["used_for_tips"] is not False
            or entry["input_hash"] != model["model_input_hash"] or entry["base"] != model["p_home"]
            or not made <= trial <= now < start or utc_time(entry["scheduled_start"]) != start
            or type(entry["training_games"]) is not int or entry["training_games"] < MIN_TRAINING_GAMES):
        return None
    p, q, base = entry["p_home"], entry["p_away"], entry["base"]
    changes, facts = entry["log_odds_changes"], entry["facts"]
    if (not all(_prob(x) for x in (p, q, base)) or abs(p+q-1) > 1e-12
            or not isinstance(changes, dict) or not changes or set(changes)-set(FACTORS)
            or not all(type(x) in (int, float) and math.isfinite(x) for x in changes.values())):
        return None
    z = math.log(base/(1-base)) + sum(changes.values())
    if abs(p-1/(1+math.exp(-z))) > 1e-12:
        return None
    inputs = {side: {k: facts[side][k] for k in changes} for side in ("home", "away")}
    if not all(type(x) in (int, float) and math.isfinite(x) and x >= 0
               for values in inputs.values() for x in values.values()):
        return None
    return dict(version=VERSION, event=key, start=canonical_timestamp(start), home=a["competitor_a_id"],
                away=a["competitor_b_id"], decision=canonical_timestamp(trial), recorded=canonical_timestamp(now),
                basis=MODEL_VERSION, base=base, p_home=p, input_hash=entry["input_hash"],
                training_games=entry["training_games"], changes=changes, inputs=inputs)


def capture(document, root, now):
    """Called after successful owner publication, never when the website is opened."""
    daily = (document.get("nhl_context_capture") or {}).get("comparison") or {}
    later = (document.get("price_only_refresh") or {}).get("sources", {}).get("team_sports", {})
    reports = (daily, later.get("nhl_comparison") or {})
    if not any(reports):
        return {"recorded": 0}
    pairs = defaultdict(list)
    for row in document.get("model_candidates", ()):
        if row.get("source") == SOURCE and row.get("fixture_source") == "NHL":
            pairs[row["provider_event_id"]].append(row)
    records = []
    for report in reports:
        for key, entry in report.items():
            try:
                item = _bind(pairs.get(key, []), entry, now)
            except (KeyError, TypeError, ValueError, ArithmeticError):
                continue
            if item:
                group = ",".join(sorted(item["changes"]))
                records.append((VERSION, key, group, item["recorded"], digest(item),
                                json.dumps(item, separators=(",", ":"), allow_nan=False)))
    if not records:
        return {"recorded": 0}
    with closing(sqlite3.connect(root/FILENAME, timeout=1)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS trials_v1(
            version TEXT, game TEXT, factors TEXT, received TEXT, digest TEXT, body TEXT,
            PRIMARY KEY(version, game, factors))""")
        db.executemany("INSERT OR IGNORE INTO trials_v1 VALUES (?,?,?,?,?,?)", records)
        return {"recorded": db.total_changes}


def after_publication(document, root):
    return capture(document, root, _now())


def reconsider(root, game, now, *, context_path=None):
    """Pair a late personnel receipt with the exact last published team input."""
    from datetime import timedelta
    from context_sources.nhl_capture import _cached
    from nhl_comparison import _receipts, recorder
    from context_sources.ice_hockey import SCHEMA, validate_hockey_receipt
    from sports_prematch import predict_prematch
    from scanners.completed_history import SEARCH_TIMEZONE

    publication = root/"wettfinder_latest.json"
    history = root/"sports_completed_history.db"
    path = context_path or root/"context_models.db"
    skip = {"recorded": 0}
    if not history.is_file() or not publication.is_file():
        return skip
    data = json.loads(publication.read_bytes())
    rows = [r for r in data.get("model_candidates", ()) if r.get("source") == SOURCE
            and r.get("fixture_source") == "NHL" and r.get("provider_event_id") == str(game)]
    if len(rows) != 2 or not all(valid_research_row(r) for r in rows):
        return skip
    row = rows[0]
    start, made = utc_time(row["scheduled_start"]), utc_time(row["modeled_at"])
    if not made <= now < start:
        return skip
    current = _cached(path, [{"game": game}]).get(game)
    if not current or utc_time(current["observed_at"]) > now:
        return skip
    p = current["payload"]
    if (p["event"]["status"] != "scheduled" or utc_time(p["event"]["scheduled_start"]) != start
            or any(p["event"][side+"_id"] != "nhl:ice_hockey:team:"+row[field]
                   for side, field in (("home", "competitor_a_id"), ("away", "competitor_b_id")))):
        return skip
    scope = dict(p["scope"])
    if scope["neutral_site"] is None:
        from context_sources.nhl_reports import selected
        observations = _receipts(path, [str(game)], now)[str(game)]
        verified = next((r for r in observations
                         if r["source_schema"] == SCHEMA and r["publication_proof"]
                         and r["payload"]["event"] == p["event"]), None)
        if verified:
            scope = validate_hockey_receipt(verified)["scope"].copy()
            scope.pop("rule_version")
        elif not selected(observations, dict(provider_event_id=str(game), home_team_id=row["competitor_a_id"],
                                             away_team_id=row["competitor_b_id"]), now, start):
            return skip
        # Auto reports say nothing about the venue. Retain None and require
        # exactly the original hashed model identity, including its neutral bit.
    day = made.astimezone(SEARCH_TIMEZONE).date()
    latest = {}
    with _reader(history) as db:
        for key, stamp, checksum, body in db.execute("SELECT event_id,observed_at,digest,payload FROM "
                "history_result_revisions WHERE provider='NHL' AND observed_at<? ORDER BY observed_at",
                (made.isoformat(),)):
            if hashlib.sha256(body.encode()).hexdigest() != checksum:
                raise ValueError("NHL history checksum")
            latest[key] = dict(json.loads(body), result_observed_at=stamp)
    results = [r for r in latest.values() if r["status"] == "completed" and
               day-timedelta(days=365) <= utc_time(r["start_time"]).astimezone(SEARCH_TIMEZONE).date() <= day]
    event = dict(provider="NHL", competition="NHL", provider_event_id=str(game),
                 home_team_id=row["competitor_a_id"], away_team_id=row["competitor_b_id"],
                 start_time=start.isoformat(), status="upcoming", **scope)
    report = {}
    predict_prematch("ice_hockey", event, results, made, original_capture=recorder(path, report, context_at=now))
    entry = report.get(str(game), {})
    if entry.get("input_hash") != row["team_sport_snapshot"]["team_sport_forecast"]["model_input_hash"]:
        return skip
    if json.loads(publication.read_bytes()).get("model_candidates") != data["model_candidates"]:
        return skip
    result = capture({"model_candidates": rows, "nhl_context_capture": {"comparison": report}}, root, _now())
    return {**result, "facts": entry["facts"]}


def _paired(db, item, now):
    """Resolve revisions at read time. No prediction or result is overwritten."""
    rows = db.execute(
        "SELECT observed_at,digest,payload FROM history_result_revisions "
        "WHERE provider='NHL' AND event_id=? ORDER BY observed_at DESC", (item["event"],))
    for stamp, fingerprint, payload in rows:
        observed = utc_time(stamp)
        if observed is None:
            return False
        if observed > now:
            continue
        if (observed <= utc_time(item["start"]) or
                hashlib.sha256(payload.encode()).hexdigest() != fingerprint):
            return False
        row = json.loads(payload)
        game = item["event"]
        hs, vs = row.get("home_score"), row.get("away_score")
        return (row.get("status") == "completed" and row.get("provider") == "NHL"
                and row.get("event_id") == row.get("provider_event_id") == game
                and row.get("competition") == "NHL" and row.get("sport") == "ice_hockey"
                and str(row.get("season")) == game[:4]+str(int(game[:4])+1)
                and row.get("game_type") == int(game[4:6])
                and row.get("home_team_id") == item["home"] and row.get("away_team_id") == item["away"]
                and utc_time(row.get("start_time")) == utc_time(item["start"])
                and row.get("last_period_type") in ("REG", "OT", "SO")
                and row.get("result_scope") == "including_overtime_shootout"
                and type(hs) is int and type(vs) is int and min(hs, vs) >= 0 and hs != vs
                and max(hs, vs) <= 100 and (row["last_period_type"] == "REG" or abs(hs-vs) == 1)
                and not (row["last_period_type"] == "SO" and row["game_type"] == 3)
                and row.get("winner_side") == ("home" if hs > vs else "away"))
    return False


def coverage(root, now):
    """Counts only: availability is not the quality test."""
    groups, games, paired = {}, set(), set()
    trial, history = root/FILENAME, root/"sports_completed_history.db"
    if trial.is_file():
        with _reader(trial) as db:
            rows = db.execute("SELECT game,factors,received,digest,body FROM trials_v1 "
                              "WHERE version=? AND received<=?", (VERSION, canonical_timestamp(now))).fetchall()
        with _reader(history) if history.is_file() else nullcontext() as results:
            for key, group, stamp, fingerprint, payload in rows:
                item = json.loads(payload)
                if (digest(item) != fingerprint or item["version"] != VERSION or item["event"] != key
                        or item["recorded"] != stamp or ",".join(sorted(item["changes"])) != group):
                    raise ValueError("inconsistent NHL trial")
                counted = groups.setdefault(group, {"recorded": 0, "paired": 0})
                counted["recorded"] += 1
                games.add(key)
                if results and _paired(results, item, now):
                    counted["paired"] += 1
                    paired.add(key)
    return {"recorded": len(games), "paired": len(paired), "groups": groups}


if __name__ == "__main__":
    print(json.dumps(coverage(Path(__file__).resolve().parent/"runtime_state", _now())))
