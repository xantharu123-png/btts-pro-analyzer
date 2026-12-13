"""Trusted local operator entry of *confirmed* NHL pregame notices (JSON stdin).

No transport: the URL is an untrusted reference for audit, not proof of a
publication time. The operator verifies the source and IDs. Each submission
supersedes both teams, including any explicitly unknown values.
"""
from datetime import datetime, timezone
import json
import sys

from context_models.contracts import canonical_timestamp, require_object
from context_models.ice_hockey import SEASON_RULES
from context_observations import append_bounded_observation_batch
from context_sources.ice_hockey import SCHEMA, normalize_ice_hockey_context, operator_reference
from context_sources.nhl_capture import _cached


def _now():
    return datetime.now(timezone.utc)


def _id(number):
    if type(number) is not int or not 0 < number < 10**10:
        raise ValueError("native NHL number required")
    return number


def ingest(path, notice, now):
    require_object(notice, {"game_id", "start", "neutral_site", "official_url", "verified", "home", "away"},
                   label="verified operator notice")
    game = _id(notice["game_id"])
    if notice["verified"] is not True or type(notice["neutral_site"]) is not bool:
        raise ValueError("operator must confirm source, neutral status and native participants")
    proof = operator_reference({"method": "operator-checked-v1", "official_url": notice["official_url"]})
    current = _cached(path, [{"game": game}]).get(game)
    stamp = canonical_timestamp(now)
    if not current or current["observed_at"] > stamp:
        raise ValueError("no current native schedule")
    payload = current["payload"]
    event, scope = payload["event"], dict(payload["scope"])
    if (event["status"] != "scheduled" or event["scheduled_start"] != canonical_timestamp(notice["start"])
            or event["scheduled_start"] <= stamp
            or scope["neutral_site"] not in (None, notice["neutral_site"])):
        raise ValueError("wrong schedule or too late")
    scope.update(rule_version=SEASON_RULES[scope["season"]], neutral_site=notice["neutral_site"])
    starters, states, members = {}, {}, set()
    for side in ("home", "away"):
        team = notice[side]
        require_object(team, {"team_id", "confirmed_goalie", "available", "out"}, label="team notice")
        key = "nhl:ice_hockey:team:" + str(_id(team["team_id"]))
        if event[side+"_id"] != key:
            raise ValueError("wrong team")
        keeper, playing, out = team["confirmed_goalie"], team["available"], team["out"]
        if (type(out) is not list or (playing is not None and type(playing) is not list)
                or len(out) + len(playing or []) > 100 or keeper in out):
            raise ValueError("invalid personnel report")
        starters[key] = {"status": "unknown" if keeper is None else "confirmed",
                         "player_id": None if keeper is None else f"nhl:ice_hockey:player:{_id(keeper)}"}
        states[key] = {"complete": playing is not None, "players": [
            {"player_id": f"nhl:ice_hockey:player:{_id(p)}", "status": state}
            for state, ids in (("available", playing or []), ("out", out)) for p in ids]}
        team_ids = set(playing or []) | set(out)
        if keeper is not None:
            team_ids.add(keeper)
        if members.intersection(team_ids):
            raise ValueError("player reported for opposing teams")
        members.update(team_ids)
    reports = tuple(dict(schema=1, source_schema=SCHEMA, kind=kind, event=event, scope=scope,
                         valid_from=stamp, valid_until=event["scheduled_start"], data={"teams": teams})
                    for kind, teams in (("starter", starters), ("availability", states)))
    records = normalize_ice_hockey_context(event, reports, observed_at=now)
    refs, _ = append_bounded_observation_batch(path, tuple((dict(r, publication_proof=proof), now)
                                                           for r in records), max_new_payload_bytes=65536)
    return {"game_id": game, "stored": len(refs), "observed_at": stamp}


def _strict(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("duplicate key")
    return row


def main():
    text = sys.stdin.read(65537)
    if len(text) > 65536:
        raise ValueError("notice too large")
    from runtime_paths import CONTEXT_MODEL_DB_PATH
    from wettfinder_automation import STATE_PATH
    result = ingest(CONTEXT_MODEL_DB_PATH, json.loads(text, object_pairs_hook=_strict), _now())
    try:
        from nhl_trial_log import reconsider
        result["comparison"] = reconsider(STATE_PATH.parent, result["game_id"], _now(),
                                          context_path=CONTEXT_MODEL_DB_PATH)
    except Exception as exc:
        result["comparison"] = {"error": type(exc).__name__}
    print(json.dumps(result))
    if "error" in result["comparison"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
