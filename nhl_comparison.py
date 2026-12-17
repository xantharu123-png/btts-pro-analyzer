"""Prospective NHL context comparison; never an input to released tips.

A paired, regularised logit correction against the frozen team baseline.
Training inputs use only earlier matches known before that game's start.
The study estimates form of a team's goaltending, known starters separately,
and schedule density, not medical fatigue. Prices are not an input.
"""
from collections import defaultdict
from datetime import timedelta
import math

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit

from context_models.contracts import canonical_timestamp, digest
from context_models.dataset import _reader
from context_models.ice_hockey import _selection
from context_observations import _SELECT, _decode_receipt
from context_sources.nhl import validate_nhl_boxscore_receipt
from context_sources.nhl_capture import _candidate, _matches
from context_sources.nhl_reports import ESPN, GOALIE, INJURY, NIGHTLY, PLAYERWON, selected as reported_personnel
from scanners.completed_history import utc_time
import nhl_context_fit as contextual
from sports_prematch import MIN_TRAINING_GAMES, RIDGE_PSEUDO_GAMES, _predict

VERSION = "nhl-context-comparison-v3"
FACTORS = ("starts_72h", "save_rate", "rotation_share", "starter_save_rate", "starter_seconds_72h",
           "out_share", "listed_out_share", "reported_absence_share", "espn_out_count", "nightly_out_count")


def _number(row, key):
    a, b = row["home"].get(key), row["away"].get(key)
    if a is None or b is None or not math.isfinite(a) or not math.isfinite(b):
        return None
    return a - b


def estimate(base, examples, target, *, factors=FACTORS):
    """Fit on paired observations only. Missing factors are never zero-filled."""
    usable = []
    training = list(examples)
    for key in factors:
        if _number(target, key) is None:
            continue
        paired = [r for r in training if _number(r[2], key) is not None]
        if len(paired) >= MIN_TRAINING_GAMES and len({_number(r[2], key) for r in paired}) > 1:
            usable.append(key)
            training = paired
    if not usable or len({won for _, won, _ in training}) != 2:
        return None
    x = np.array([[_number(r, k) for k in usable] for _, _, r in training])
    scale = x.std(axis=0)
    if (scale <= 0).any():
        return None
    x = x / scale
    offset = logit([p for p, _, _ in training])
    y = np.array([won for _, won, _ in training])

    def objective(coef):
        z = offset + x @ coef
        loss = (np.logaddexp(0., z) - y*z).sum() + .5*RIDGE_PSEUDO_GAMES*(coef @ coef)
        return loss, x.T @ (expit(z)-y) + RIDGE_PSEUDO_GAMES * coef

    fit = minimize(objective, np.zeros(len(usable)), jac=True, method="L-BFGS-B")
    if not fit.success:
        return None
    delta = (np.array([_number(target, k) for k in usable]) / scale) * fit.x
    p = float(expit(logit(base) + delta.sum()))
    if not 0. < p < 1.:
        return None
    return {"base": base, "p_home": p, "p_away": 1.-p, "training_games": len(training),
            "log_odds_changes": dict(zip(usable, delta.tolist()))}


def _receipts(path, ids, cutoff):
    rows = defaultdict(list)
    if not path.is_file():
        return rows
    with _reader(path) as conn:
        for key in set(ids):
            for stored in conn.execute(_SELECT + " WHERE r.event_key=? AND r.observed_at < ? "
                                      "ORDER BY r.observed_at DESC, r.digest",
                                      ("nhl:ice_hockey:"+key, canonical_timestamp(cutoff))):
                row = _decode_receipt(stored)
                rows[key].append(row)
    return rows


def _prior_box(rows, match, cutoff):
    candidate = _candidate(match, cutoff, completed=True)
    if candidate is None:
        return None
    available = [r for r in rows if r["kind"] == "native_boxscore" and r["source"] == "nhl"
                 and r["observed_at"] < canonical_timestamp(cutoff)]
    if not available or len(available) > 1 and available[0]["observed_at"] == available[1]["observed_at"]:
        return None
    receipt = available[0]
    validate_nhl_boxscore_receipt(receipt)
    return receipt if _matches(candidate, receipt) else None


def _current(rows, target, cutoff, start):
    """A declared, current, confirmed status for the exact schedule only."""
    stamp = canonical_timestamp(start)
    key = "nhl:ice_hockey:"+target["provider_event_id"]
    # Same prospective receipt contract as hockey_observations_as_of, without
    # opening a second database snapshot or mixing other source revisions.
    from context_sources.ice_hockey import SCHEMA
    revision = digest({"event_key": key, "scheduled_start": stamp})
    evidence = tuple({**r, "evidence_class": "prospective", "effective_at": r["observed_at"],
                      "publication_resolution": None} for r in rows
                     if r["source_schema"] == SCHEMA and r["schedule_revision"] == revision
                     and r["observed_at"] < canonical_timestamp(cutoff))
    selected, _ = _selection(evidence, cutoff, start)
    result = reported_personnel(rows, target, cutoff, start)
    for kind in ("starter", "availability"):
        row, state, _ = selected.get((key, kind), (None, None, ()))
        if state != "available" or row is None:
            continue
        event = row["payload"]["event"]
        scope = row["payload"]["scope"]
        if (event["scheduled_start"] != stamp or event["status"] != "scheduled"
                or event["schedule_revision"] != revision
                or str(scope["season"]) != str(target["season"]) or scope["game_type"] != target["game_type"]
                or scope["neutral_site"] != target.get("neutral_site", False)
                or any(event[s+"_id"] != "nhl:ice_hockey:team:"+target[s+"_team_id"] for s in ("home", "away"))):
            continue
        result[kind] = row["payload"]["data"]["teams"]
    return result


def _roster(box):
    """A short or incomplete list cannot establish who disappeared."""
    if not box or box["missing_groups"] or not box["players"]:
        return None
    players = {p["player_id"]: p["total_seconds"] for p in box["players"] if p["role"] == "skater"}
    return players if len(players) == 18 and all(players.values()) else None


def _side(team, prior, current, start, *, personnel=None):
    native = "nhl:ice_hockey:team:" + team
    starter = current.get("starter", {}).get(native, {})
    active = starter.get("player_id") if starter.get("status") == "confirmed" else None
    external = current.get(GOALIE, {}).get(native)
    if external is not None:
        player = f"nhl:ice_hockey:player:{external}"
        active = player if active in (None, player) else None
    listed = current.get(INJURY, {}).get(native)
    out = {f"nhl:ice_hockey:player:{p}" for p in listed or ()}
    reported = current.get(PLAYERWON, {}).get(native)
    absences = {f"nhl:ice_hockey:player:{p}" for p in reported or ()}
    if active in out or active in absences:
        active = None
    report = current.get("availability", {}).get(native, {})
    availability = {p["player_id"]: p["status"] for p in report.get("players", [])}
    if active and availability.get(active) == "out":
        active = None
        availability.clear()
    if not report.get("complete"):
        availability.clear()
    if active and personnel is not None:
        personnel.update(contextual.goalie_window(native, active, prior, start))
    load = sum(0 < (start - t).total_seconds() <= 72*3600 for t, _ in prior)
    result = dict.fromkeys(FACTORS)
    result["espn_out_count"] = current.get(ESPN, {}).get(native)
    result["nightly_out_count"] = current.get(NIGHTLY, {}).get(native)
    result["starts_72h"] = load if prior else None
    if not prior or prior[-1][1] is None:
        return result
    team_box = prior[-1][1]["payload"]["data"]["teams"][native]
    players = team_box["players"]
    if not players or team_box["missing_groups"]:
        return result
    skaters = [p for p in players if p["role"] == "skater"]
    older = prior[-2][1] if len(prior) >= 2 else None
    older_box = older["payload"]["data"]["teams"][native] if older else None
    before, after = _roster(older_box), _roster(team_box)
    if after and listed is not None:
        result["listed_out_share"] = sum(after[p] for p in after.keys() & out) / sum(after.values())
    if after and reported is not None:
        result["reported_absence_share"] = sum(after[p] for p in after.keys() & absences) / sum(after.values())
    if before and after:
        result["rotation_share"] = sum(before[k] for k in before.keys()-after.keys()) / sum(before.values())
    if after and all(availability.get(p["player_id"]) in {"available", "out"}
                       for p in skaters):
        total = sum(p["total_seconds"] for p in skaters)
        if total:
            result["out_share"] = sum(p["total_seconds"] for p in skaters
                                       if availability[p["player_id"]] == "out") / total
    goalies = [p for p in players if p["role"] == "goalie"]
    # A rested keeper may have played the penultimate game. Never bridge a
    # missing box, assign an opponent's minutes or infer the next starter.
    groups = [goalies]
    if older_box and older_box["players"] and not older_box["missing_groups"]:
        groups.append([p for p in older_box["players"] if p["role"] == "goalie"])
    if any(p["total_seconds"] == 0 and (p["stats"]["shots_against"] or p["stats"]["saves"])
           for group in groups for p in group):
        return result
    individual = [p for group in groups for p in group if p["player_id"] == active]
    if active and individual and load <= len(groups) and all(groups[:load]):
        seconds = [p["total_seconds"] for group in groups[:load] for p in group if p["player_id"] == active]
        if None not in seconds:
            result["starter_seconds_72h"] = sum(seconds)
    for field, group in (("save_rate", goalies), ("starter_save_rate", individual)):
        if not group or any(p["stats"][k] is None for p in group for k in ("saves", "shots_against")):
            continue
        shots = sum(p["stats"]["shots_against"] for p in group)
        if shots:
            result[field] = sum(p["stats"]["saves"] for p in group) / shots
    return result


def measure(path, target, history, cutoff, *, archive=None, personnel=None):
    """v3 uses two reports. The optional v4 keeper window sees at most five."""
    window = 5 if personnel is not None else 2
    start = utc_time(target["start_time"])
    teams = {side: target[side+"_team_id"] for side in ("home", "away")}
    previous = defaultdict(list)
    for r in history:
        if (r["provider_event_id"] == target["provider_event_id"] or r["status"] != "completed"
                or r.get("provider", r.get("source")) != "NHL" or r.get("game_type") != target["game_type"]
                or str(r.get("season")) != str(target["season"])):
            continue
        played = utc_time(r["start_time"])
        if not played < utc_time(r["result_observed_at"]) < cutoff or played >= start:
            continue
        for team in teams.values():
            if team in (r["home_team_id"], r["away_team_id"]):
                previous[team].append((played, r))
    for games in previous.values():
        games.sort(key=lambda r: r[0])
    if archive is None:
        ids = [target["provider_event_id"], *(r["provider_event_id"] for games in previous.values()
                                              for _, r in games[-window:])]
        archive = _receipts(path, ids, cutoff)
    current = _current(archive.get(target["provider_event_id"], []), target, cutoff, start)
    result = {}
    for side, team in teams.items():
        prior = [(t, None) for t, _ in previous[team]]
        for idx in range(max(0, len(prior)-window), len(prior)):
            played, match = previous[team][idx]
            box = _prior_box(archive.get(match["provider_event_id"], []), match, cutoff)
            prior[idx] = played, box
        keeper = None if personnel is None else personnel.setdefault(side, {})
        result[side] = _side(team, prior, current, start, personnel=keeper)
    return result


def _with_form(inputs, row, past, start, cutoff, personnel):
    result = {}
    for side in ("home", "away"):
        recent = contextual.recent(past[row[side+"_team_id"]], start, cutoff)
        result[side] = {k: inputs[side][k] for k in contextual.OUT}
        result[side].update(personnel[side])
        result[side].update(recent or {})
    return result


def _training(path, original, history, archive, *, context=None):
    """Anchor weekly offsets strictly before each UTC week, never on its outcomes."""
    from sports_prematch import _fit
    by_id = {r["provider_event_id"]: r for r in history}
    examples, earlier, weeks = [], [], {}
    for match in original.matches:
        row = by_id.get(match.event_id)
        if row is None:
            continue
        monday = (match.start - timedelta(days=match.start.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        if monday not in weeks:
            weeks[monday] = _fit("ice_hockey", tuple(m for m in original.matches if m.observed < monday))
        model = weeks[monday]
        baseline = _predict(model, match.home, match.away, match.neutral) if model else None
        if baseline is not None:
            # The source freshness contract closes confirmed lineups at puck drop.
            personnel = {} if context is not None else None
            inputs = measure(path, row, earlier, match.start - timedelta(microseconds=1),
                             archive=archive, personnel=personnel)
            examples.append((baseline[0], match.winner_home, inputs))
            if context is not None:
                facts = _with_form(inputs, row, context["past"], match.start, match.start, personnel)
                context["examples"].append((baseline[0], match.winner_home, facts))
        if context is not None:
            # Keep a missing offset in the window: never jump to an easier sixth game.
            for side, sign in (("home", 1), ("away", -1)):
                delta = sign*(match.winner_home-baseline[0]) if baseline is not None else None
                context["past"][row[side+"_team_id"]].append((match.start, match.observed, delta))
        earlier.append(row)
    return examples


def recorder(path, report, *, context_at=None):
    """One read-only observer per batch; all inputs belong to the original fit."""
    batches = {}

    def record(original):
        identity = original.identity
        if (original.sport != "ice_hockey" or not identity or identity.provider != "nhl"
                or not original.fitted or original.probability is None):
            return
        key = identity.event_id
        try:
            target = dict(original.raw_event, provider_event_id=key, start_time=identity.start.isoformat())
            season = str(target.get("season"))
            if not season.isdigit() or not key.isdigit():
                return
            batch = (original.matches, original.as_of, season)
            if batch not in batches:
                known = {m.event_id: m.observed for m in original.matches}
                history = [r for r in original.raw_history if r.get("provider") == "NHL"
                           and str(r.get("season")) == season and r.get("provider_event_id") in known
                           and utc_time(r.get("result_observed_at")) == known[r["provider_event_id"]]]
                archive = _receipts(path, [r["provider_event_id"] for r in history], original.as_of)
                context = {"past": defaultdict(list), "examples": []}
                examples = _training(path, original, history, archive, context=context)
                batches[batch] = history, archive, examples, context
            history, archive, examples, context = batches[batch]
            decision = context_at or original.as_of
            if not original.as_of <= decision < identity.start:
                return
            archive.update(_receipts(path, [key], decision))
            personnel = {}
            inputs = measure(path, target, history, decision, archive=archive, personnel=personnel)
            trial = estimate(original.probability, examples, inputs)
            report[key] = {"version": VERSION, "used_for_tips": False,
                           "input_hash": original.input_hash, "decision_at": decision.isoformat(),
                           "scheduled_start": identity.start.isoformat(), "facts": inputs,
                           **(trial or {"status": "insufficient_history"})}
            facts = _with_form(inputs, target, context["past"], identity.start, decision, personnel)
            report[key]["context_v4"] = {
                "version": contextual.VERSION, "used_for_tips": False, "facts": facts,
                "fits": contextual.variants(original.probability, context["examples"], facts)}
        except Exception as exc:
            report[key] = {"status": "error", "error_type": type(exc).__name__, "used_for_tips": False}

    return record
