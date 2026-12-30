"""Read-only comparison of frozen pre-match variants. Never selects a model."""

from collections import defaultdict
from datetime import date
from math import fsum, log

from corner_joint_review import KEYS, _probs
from football_form_comparison import _integer

_FAMILIES = ("GOALS", "CORNERS")
_CONTROLS = ("v1", "raw")
_VARIANTS = (*_CONTROLS, "state")


def _week(day):
    stamp = date.fromisoformat(day)
    if stamp.isoformat() != day:
        raise ValueError("expected Zurich calendar day")
    year, week, _ = stamp.isocalendar()
    return f"{year:04d}-W{week:02d}"


def _score(ps, outcomes):
    top = max(outcomes, key=ps.get)  # First in review.KEYS, not JSON key order.
    brier = fsum((ps[key] - won) ** 2 for key, won in outcomes.items())
    loss = -fsum(log(ps[key] if won else 1 - ps[key]) for key, won in outcomes.items())
    return int(outcomes[top]), brier / len(outcomes), loss / len(outcomes)


def _fixture(row):
    models = {name: _probs(row[name]) for name in _VARIANTS}
    final = row["final"]
    if final is None:
        return None
    if not isinstance(final, list) or len(final) != 4:
        raise ValueError("expected final goals and corners")
    hg, ag, hc, ac = (_integer(value, 0) for value in final)
    outcomes = {family: {} for family in _FAMILIES}
    for key in KEYS:
        family, side, op, line, _ = key.split("_")
        home, away = (hg, ag) if family == "GOALS" else (hc, ac)
        winner = home > away if side == "HOME" else away > home
        outcomes[family][key] = winner and ((hc + ac > int(line)) == (op == "OVER"))
    return {
        family: {name: _score(ps, truth) for name, ps in models.items()}
        for family, truth in outcomes.items()
    }


def _metrics(scores):
    n = len(scores)
    return dict(
        n=n,
        hits=sum(hit for hit, _, _ in scores),
        brier=fsum(b for _, b, _ in scores) / n if n else None,
        log_loss=fsum(loss for _, _, loss in scores) / n if n else None,
    )


def _summary(games):
    settled = [game for game in games if game is not None]
    scores = {
        family: {
            name: _metrics([game[family][name] for game in settled])
            for name in _VARIANTS
        }
        for family in _FAMILIES
    }
    return dict(
        fixtures=len(games),
        settled=len(settled),
        pending=len(games) - len(settled),
        scores=scores,
    )


def _gain(groups, family, control):
    """Paired, whole-week bootstrap as in corner_joint_replay.intervals."""
    import numpy as np

    total = [
        fsum(game[family][control][1] - game[family]["state"][1] for game in group)
        for group in groups
    ]
    counts = [len(group) for group in groups]
    n = len(groups)
    weights = np.random.default_rng(291226).multinomial(n, np.full(n, 1 / n), 4000)
    draws = (weights @ total) / (weights @ counts)
    return dict(
        mean=fsum(total) / sum(counts), ci95=np.quantile(draws, [0.025, 0.975]).tolist()
    )


def _better(scores, control):
    candidate, other = scores["state"], scores[control]
    return (
        candidate["hits"] > other["hits"]
        and candidate["brier"] < other["brier"]
        and candidate["log_loss"] < other["log_loss"]
    )


def summarize(rows, *, today: str) -> dict:
    """All-time descriptives; only the first eight occupied ISO weeks decide."""
    current = _week(today)
    groups = defaultdict(list)
    seen = set()
    for row in rows:
        game = _integer(row["fixture"])
        if game in seen:
            raise ValueError("duplicate tempo fixture")
        seen.add(game)
        # Even if all fixtures later conflict, this was a registered week.
        bucket = groups[_week(row["day"])]
        if not row.get("excluded"):
            bucket.append(_fixture(row))

    weeks = sorted(groups)[:8]
    blocks = []
    for part in (weeks[:4], weeks[4:]):
        games = [game for week in part for game in groups[week]]
        blocks.append(
            dict(
                weeks=part,
                closed=len(part) == 4 and part[-1] < current,
                **_summary(games),
            )
        )

    report = _summary([game for group in groups.values() for game in group])
    report["overall"] = report.pop("scores")
    verdict = dict.fromkeys(_FAMILIES, "pending")
    gains = {family: {} for family in _FAMILIES}
    if all(block["closed"] and not block["pending"] for block in blocks):
        for family in _FAMILIES:
            if any(block["settled"] < 50 for block in blocks) or any(
                not groups[w] for w in weeks
            ):
                verdict[family] = "insufficient"
                continue
            gains[family] = {
                name: _gain([groups[w] for w in weeks], family, name)
                for name in _CONTROLS
            }
            passed = all(
                gains[family][name]["ci95"][0] > 0
                and all(_better(block["scores"][family], name) for block in blocks)
                for name in _CONTROLS
            )
            verdict[family] = "passed" if passed else "failed"
    return dict(**report, blocks=blocks, verdict=verdict, brier_gain=gains)
