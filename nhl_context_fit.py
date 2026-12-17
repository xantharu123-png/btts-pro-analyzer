"""Prospective NHL win probabilities. No quotes, release flag or second fit of team strengths."""
from datetime import timedelta
import math

from context_sources.nhl_reports import EAST
from sports_prematch import MIN_TRAINING_GAMES

VERSION = "nhl-form-load-personnel-v4"
CORE = ("form5", "starts_72h", "back_to_back")
KEEPER = ("starter_save_rate", "starter_seconds_72h")
OUT = ("espn_out_count", "listed_out_share", "reported_absence_share", "out_share", "nightly_out_count")
# Report sources have different semantics and cannot be summed or interchanged.
GROUPS = tuple(CORE + goalie + injury for goalie in ((), KEEPER)
               for injury in ((), *((key,) for key in OUT)))


def recent(past, start, cutoff):
    """Five consecutive team results minus their own ex-ante win expectations."""
    last = past[-5:]
    if (len(last) < 5 or last[0][0] >= start-timedelta(hours=72)
            or any(a[0] >= b[0] for a, b in zip(last, last[1:]))
            or any(not played < seen < cutoff or played >= start or delta is None
                   for played, seen, delta in last)):
        return None
    days = start.astimezone(EAST).date() - last[-1][0].astimezone(EAST).date()
    return dict(form5=math.fsum(v[2] for v in last)/5,
                starts_72h=sum(start-t <= timedelta(hours=72) for t, _, _ in last),
                back_to_back=int(days == timedelta(days=1)))


def goalie_window(native, player, prior, start):
    """Use only consecutive, attributable boxscores. Never count bench as a shot."""
    saves = faced = load = 0
    for played, box in reversed(prior[-5:]):
        within = start - played <= timedelta(hours=72)
        team = box and box["payload"]["data"]["teams"].get(native)
        if not team or team["missing_groups"] or not team["players"]:
            if within:
                return {}
            break
        keeper = next((p for p in team["players"] if p["role"] == "goalie" and p["player_id"] == player), None)
        if keeper is None:
            if within:
                return {}
            break
        seconds = keeper["total_seconds"]
        s, n = (keeper["stats"][k] for k in ("saves", "shots_against"))
        if seconds == 0 and s in (None, 0) and n in (None, 0):
            continue
        if not seconds or s is None or n is None or not 0 <= s <= n:
            return {}
        saves += s
        faced += n
        if within:
            load += seconds
    if not faced:
        return {}
    return dict(starter_save_rate=saves/faced, starter_seconds_72h=load)


def valid(key, value):
    if type(value) not in (int, float) or not math.isfinite(value):
        return False
    if key == "form5":
        return -1 <= value <= 1
    if key in ("espn_out_count", "nightly_out_count"):
        return type(value) is int and 0 <= value <= 60
    if key in ("starts_72h", "back_to_back"):
        return type(value) is int and 0 <= value <= {"starts_72h": 4, "back_to_back": 1}[key]
    if key == "starter_seconds_72h":
        return type(value) is int and value >= 0
    return key in KEEPER + OUT and 0 <= value <= 1


def complete(facts, keys):
    return all(valid(k, facts[side].get(k)) for side in ("home", "away") for k in keys)


def variants(base, examples, target):
    """Every fit needs its exact paired inputs; never label a partial fit as a full one."""
    from nhl_comparison import estimate
    fits = []
    for keys in GROUPS:
        if not complete(target, keys):
            continue
        pairs = [r for r in examples if complete(r[2], keys)]
        if len(pairs) < MIN_TRAINING_GAMES:
            continue
        fit = estimate(base, pairs, target, factors=keys)
        if fit and tuple(fit["log_odds_changes"]) == keys:
            fits.append(fit)
    return fits
