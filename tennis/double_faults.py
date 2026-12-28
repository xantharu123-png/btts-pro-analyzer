"""ATP Bo3, both players commit >=2 double faults. Prior calendar year only.

Only the scheduled tennis producer reads files. The consumer validates and
recomputes from versioned sufficient statistics, never from a later cache.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import UTC, datetime, timedelta
from functools import lru_cache
import math
from pathlib import Path
import re
import unicodedata

from runtime_paths import TENNIS_TRAINING_DATA_DIR, RuntimeArtifactTrustError, _assert_no_symlink_components
from .cached_results import _fingerprint
from .workload import _instant


_SCHEMA = "atp-both-double-faults-2-v1"
_SURFACES = ("Hard", "Clay", "Grass")
_MIN_MATCHES = 8
_PRIOR_WEIGHT = 20
_SET = re.compile(r"(?:[0-4]6|6[0-4]|75|57|(?:76|67)(?:\(\d+\))?)")


def _full_name(name):
    """No guessing from surname + initial when joining to historical player IDs."""
    text = unicodedata.normalize("NFKD", name.casefold())
    key = " ".join("".join(c for c in text if not unicodedata.combining(c)).split())
    return key if len(key.split()) >= 2 else ""


def _joint_hit(row):
    if row["match_ret"] or row["winner_sets_won"] != "2" or row["loser_sets_won"] not in ("0", "1"):
        return None
    scores = row["match_score"].split()
    if len(scores) != 2 + int(row["loser_sets_won"]) or not all(_SET.fullmatch(v) for v in scores):
        return None
    sets = [(int(v[0]), int(v[1])) for v in scores]
    if (sum(h > a for h, a in sets) != 2 or sets[-1][0] < sets[-1][1]
            or str(sum(h for h, a in sets)) != row["winner_games_won"]
            or str(sum(a for h, a in sets)) != row["loser_games_won"]):
        return None
    values = row["win_double_faults"], row["los_double_faults"]
    if not all(v.isdecimal() for v in values):
        return None
    return int(min(map(int, values)) >= 2)


def _csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        if not rows.fieldnames or len(set(rows.fieldnames)) != len(rows.fieldnames):
            raise ValueError("invalid tennis table")
        yield from rows


def _increment(counts, surface, hit):
    pair = counts.setdefault(surface, [0, 0])
    pair[0] += hit
    pair[1] += 1


@lru_cache(maxsize=2)
def _profiles(year, fingerprints):
    tournaments, matches = (x[0] for x in fingerprints)
    metadata = {}
    for t in _csv(tournaments):
        if t["year"] != str(year):
            continue
        key = t["id"]
        if not key or key in metadata:
            raise ValueError("ambiguous ATP tournament")
        metadata[key] = t
    ids = Counter(row["id"] for row in _csv(matches))
    refs, players, names = {}, defaultdict(dict), defaultdict(set)
    latest = None
    for row in _csv(matches):
        if not row["id"] or ids[row["id"]] != 1:
            continue
        t = metadata.get(row["tournament_id"])
        if not t or t["surface"] not in _SURFACES:
            continue
        hit = _joint_hit(row)
        if hit is None:
            continue
        pair = [(_full_name(row[s+"_name"]), row[s+"_code"].strip()) for s in ("winner", "loser")]
        if not all(k and code for k, code in pair) or pair[0][1] == pair[1][1]:
            continue
        start, end = (datetime.strptime(t[field], "%Y%m%d").date() for field in ("start_dtm", "finish_dtm"))
        if start > end:
            continue
        latest = max(latest, end) if latest else end
        _increment(refs, t["surface"], hit)
        for k, code in pair:
            names[k].add(code)
            _increment(players[code], t["surface"], hit)
    if not latest or any(_fingerprint(Path(item[0])) != item for item in fingerprints):
        raise ValueError("missing or changed ATP sample")
    return latest.isoformat(), refs, players, names


def freeze(prediction, tour):
    """Append only a usable versioned profile, isolated from ordinary forecasts."""
    ctx = prediction.context_evidence
    ctx.pop("double_faults_v1", None)
    cutoff = _instant(prediction.modeled_at)
    if (tour != "ATP" or type(getattr(prediction, "best_of", None)) is not int or prediction.best_of != 3
            or cutoff is None or prediction.surface not in _SURFACES):
        return
    year = cutoff.year - 1
    names = (prediction.player_a, prediction.player_b)
    try:
        files = tuple(_fingerprint(_assert_no_symlink_components(TENNIS_TRAINING_DATA_DIR / name))
                      for name in ("atp_tournaments.csv", f"atp_matches_{year}.csv"))
        if any(stamp / 1e9 > cutoff.timestamp() for _, stamp, _ in files):
            return
        latest, base, counts, roster = _profiles(year, files)
        players = {}
        for side, name in zip(("a", "b"), names):
            ids = roster.get(_full_name(name))
            if not ids or len(ids) != 1:
                return
            code, = ids
            players[side] = dict(name=name, code=code, counts={s: v[:] for s, v in counts[code].items()})
        evidence = dict(schema=_SCHEMA, tour=tour, best_of=3, year=year, latest_finish=latest,
                        observed_at=cutoff.isoformat(), surface=prediction.surface, players=players,
                        baseline={s: v[:] for s, v in base.items()})
        if probability({**ctx, "double_faults_v1": evidence}, names, cutoff) is not None:
            ctx["double_faults_v1"] = evidence
    except (OSError, csv.Error, RuntimeArtifactTrustError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return


def _count_pair(pair):
    if (type(pair) is not list or len(pair) != 2 or any(type(x) is not int for x in pair)
            or not 0 <= pair[0] <= pair[1] <= 1_000_000 or not pair[1]):
        raise ValueError("invalid sample")
    return pair


def _logit(p):
    return math.log(p / (1-p))


def _offset(profile, baseline):
    matches = hits = expected = 0
    for surface, counts in profile.items():
        yes, n = _count_pair(counts)
        all_yes, total = _count_pair(baseline[surface])
        if yes > all_yes or n - yes > total - all_yes:
            raise ValueError("player sample exceeds baseline")
        matches += n
        hits += yes
        expected += n * (all_yes / total)
    if matches < _MIN_MATCHES:
        raise ValueError("insufficient history")
    prior = expected / matches
    return _logit((hits + _PRIOR_WEIGHT*prior) / (matches + _PRIOR_WEIGHT)) - _logit(prior)


def probability(ctx, names, cutoff):
    """Rebuild from strict, revision-bound counts. Never default a missing field."""
    try:
        data, inputs = ctx["double_faults_v1"], ctx["model_inputs"]
        if (set(data) != {"schema", "tour", "best_of", "year", "latest_finish", "observed_at",
                          "surface", "players", "baseline"} or data["schema"] != _SCHEMA
                or data["tour"] != "ATP" or inputs["model_tour_scope"] != "ATP"
                or type(data["best_of"]) is not int or data["best_of"] != 3
                or type(data["year"]) is not int or data["year"] != cutoff.year-1
                or _instant(ctx["observed_at"]) != cutoff or _instant(data["observed_at"]) != cutoff
                or inputs["surface_in_model"] is not True or data["surface"] != inputs["surface"]
                or data["surface"] not in _SURFACES or set(data["players"]) != {"a", "b"}
                or not all(isinstance(n, str) and n.strip() for n in names) or names[0] == names[1]):
            return None
        finish = datetime.strptime(data["latest_finish"], "%Y-%m-%d").replace(tzinfo=UTC)
        if finish.year != data["year"] or finish + timedelta(hours=36) > cutoff:
            return None
        base = data["baseline"]
        if not set(base).issubset(_SURFACES) or any(not 0 < h < n for h, n in map(_count_pair, base.values())):
            return None
        hits, size = base[data["surface"]]
        odds = _logit(hits/size)
        seen = set()
        for side, name in zip(("a", "b"), names):
            profile = data["players"][side]
            if (set(profile) != {"name", "code", "counts"} or profile["name"] != name
                    or ctx["players"][side]["player"] != name or not isinstance(profile["code"], str)
                    or not profile["code"].strip() or profile["code"] in seen):
                return None
            seen.add(profile["code"])
            odds += _offset(profile["counts"], base)
        result = 1/(1+math.exp(-odds))
        return result if 0 < result < 1 else None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, ZeroDivisionError, IndexError):
        return None
