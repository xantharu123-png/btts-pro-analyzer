"""Offline, read-only calibration of recorded E-sport series-winner forecasts.

The cohort is the shadow ledger, not the subset shown on the Wettfinder or
legitimately bettable at a matched price. This report does not activate a model.
"""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
import json
from math import fsum, isfinite, log, sqrt
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo


_ZURICH = ZoneInfo("Europe/Zurich")
_TITLES = {"cs2": "CS2", "csgo": "CS2", "lol": "LoL", "dota2": "Dota 2",
           "dota 2": "Dota 2", "valorant": "Valorant"}
_DEFAULT_VERSION = "subgraph-elo-v3"


@dataclass(frozen=True)
class _Scored:
    title: str
    best_of: int
    p: float
    hit: int
    position: str


def _parse_clock(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result if result.utcoffset() is not None else None


def _prematch_result(row, start, as_of):
    logged = _parse_clock(row["logged_at"])
    if logged is None or logged >= start or logged >= as_of:
        return "invalid_forecast_clock", None
    title = _TITLES.get(str(row["game"]).strip().casefold())
    p = row["model_probability"]
    home, away, selected = (row[key] for key in ("team1_id", "team2_id", "selected_team_id"))
    if (
        title is None or row["series_type"] not in (1, 3, 5)
        or type(p) not in (float, int) or not isfinite(p) or not 50.0 <= p <= 100.0
        or any(type(team) is not int or team <= 0 for team in (home, away, selected))
        or home == away or selected not in (home, away)
    ):
        return "invalid_forecast", None
    if row["settled"] != 1:
        return "open", None
    settled_at = _parse_clock(row["settled_at"])
    if settled_at is None or settled_at < start:
        return "invalid_result_clock", None
    if settled_at >= as_of:
        return "not_yet_settled_at_cutoff", None
    if row["termination"] in ("cancelled", "forfeit") and row["hit"] is None:
        return "void", None
    hit, winner = row["hit"], row["winner_team_id"]
    if (row["termination"] != "normal" or type(winner) is not int or winner not in (home, away)
            or type(hit) is not int or hit != int(winner == selected)):
        return "invalid_result", None
    return "scored", _Scored(title, row["series_type"], p / 100.0, hit, "team1" if selected == home else "team2")


def _wilson(hits, n):
    z = 1.959963984540054
    rate = hits / n
    scale = 1 + z**2 / n
    midpoint = (rate + z**2 / (2*n)) / scale
    width = z * sqrt((rate * (1-rate) + z**2 / (4*n)) / n) / scale
    return [max(0.0, midpoint - width), min(1.0, midpoint + width)]


def _log_loss(p, hit):
    return -log(max(1e-15, p if hit else 1-p))


def _evaluate(rows, constant, alpha):
    n = len(rows)
    if not n:
        return {"n": 0, "hits": 0, "hit_rate": None, "hit_rate_wilson95": None, "models": {}}
    hits = sum(row.hit for row in rows)
    strategies = {"raw_elo": lambda p: p, "chance_50": lambda p: 0.5}
    if constant is not None:
        strategies["earlier_hit_rate"] = lambda p: constant
    if alpha is not None:
        from esports_pair_capture import shrink_probability
        strategies["earlier_fit_shrink_to_50"] = lambda p: shrink_probability(p, alpha)
    models = {}
    for label, prediction in strategies.items():
        points = [(prediction(row.p), row.hit) for row in rows]
        models[label] = {
            "mean_p": fsum(p for p, _ in points) / n,
            "brier": fsum((p-hit)**2 for p, hit in points) / n,
            "log_loss": fsum(_log_loss(p, hit) for p, hit in points) / n,
        }
    return {"n": n, "hits": hits, "hit_rate": hits/n, "hit_rate_wilson95": _wilson(hits, n),
            "first_team_wins": sum(row.hit if row.position == "team1" else 1-row.hit for row in rows),
            "models": models}


def _groups(rows, key, constant, alpha):
    grouped = defaultdict(list)
    for row in rows:
        grouped[key(row)].append(row)
    return {label: _evaluate(grouped[label], constant, alpha) for label in sorted(grouped)}


def _paired_scores(pairs):
    n = len(pairs)
    base = fsum((row.p - row.hit)**2 for row, _ in pairs) / n
    comparison = fsum((p - row.hit)**2 for row, p in pairs) / n
    hits = sum(row.hit for row, _ in pairs)
    return {
        "n": n, "hits_original_side": hits, "hit_rate_wilson95": _wilson(hits, n),
        "first_team_wins": sum(row.hit if row.position == "team1" else 1-row.hit for row, _ in pairs),
        "raw_mean": fsum(row.p for row, _ in pairs) / n,
        "comparison_mean": fsum(p for _, p in pairs) / n,
        "brier_raw": base, "brier_comparison": comparison,
        "brier_delta_comparison_minus_raw": comparison - base,
        "log_loss_raw": fsum(_log_loss(row.p, row.hit) for row, _ in pairs) / n,
        "log_loss_comparison": fsum(_log_loss(p, row.hit) for row, p in pairs) / n,
        "comparison_picks_other_side": sum(p < 0.5 for _, p in pairs),
    }


def _paired_report(connection, holdout):
    from esports_pair_capture import CALIBRATION_VERSION, shrink_probability
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='esports_shadow_pairs'"
    ).fetchone()
    if not table:
        return {"status": "not_recorded", "variants": {}}
    columns = connection.execute("PRAGMA table_info(esports_shadow_pairs)").fetchall()
    form_columns = {row["name"] for row in connection.execute("PRAGMA table_info(esports_shadow_form)")}
    key = [entry["name"] for entry in sorted(columns, key=lambda row: row["pk"]) if entry["pk"]]
    if (key != ["match_id", "variant"] or not {"match_id", "logged_at", "source_input_hash",
            "variant", "probability"}.issubset(entry["name"] for entry in columns)
            or not {"match_id", "logged_at", "source_input_hash"}.issubset(form_columns)):
        return {"status": "invalid_schema", "variants": {}}

    grouped = defaultdict(list)
    invalid = 0
    for row in connection.execute(
        """SELECT p.match_id, p.logged_at, p.source_input_hash, p.variant, p.probability,
                  f.source_input_hash AS original_hash
           FROM esports_shadow_pairs AS p
           LEFT JOIN esports_shadow_form AS f ON f.match_id=p.match_id AND f.logged_at=p.logged_at"""
    ):
        if row["match_id"] not in holdout:
            continue
        logged, scored = holdout[row["match_id"]]
        p, variant, digest = row["probability"], row["variant"], row["source_input_hash"]
        if (row["logged_at"] != logged or type(p) not in (int, float) or not isfinite(p) or not 0 <= p <= 1
                or (variant == CALIBRATION_VERSION and p != shrink_probability(scored.p))
                or not isinstance(variant, str) or not 0 < len(variant) <= 96 or not variant.isascii()
                or not all(c.isalnum() or c in "-_." for c in variant)
                or not isinstance(digest, str) or len(digest) != 64
                or digest != row["original_hash"] or not all(c in "0123456789abcdef" for c in digest)):
            invalid += 1
            continue
        grouped[variant].append((scored, p))
    variants = {}
    for version, pairs in sorted(grouped.items()):
        titles, formats = defaultdict(list), defaultdict(list)
        positions, combinations = defaultdict(list), defaultdict(list)
        for row, p in pairs:
            titles[row.title].append((row, p))
            positions[row.position].append((row, p))
            combinations[f"{row.title} {row.position}"].append((row, p))
            formats[f"BO{row.best_of}"].append((row, p))
        variants[version] = {
            "same_matches": _paired_scores(pairs),
            "by_position": {key: _paired_scores(group) for key, group in sorted(positions.items())},
            "by_title_position": {key: _paired_scores(group) for key, group in sorted(combinations.items())},
            "by_title": {title: _paired_scores(group) for title, group in sorted(titles.items())},
            "by_format": {fmt: _paired_scores(group) for fmt, group in sorted(formats.items())},
        }
    return {"status": "scored" if variants else "no_verified_holdout_pairs",
            "invalid_holdout_rows": invalid, "variants": variants}


def audit(
    db_path,
    *,
    train_start=date(2026, 9, 1),
    test_start=date(2026, 11, 1),
    test_end=date(2026, 12, 1),
    as_of=None,
    version=_DEFAULT_VERSION,
):
    """Fit only on earlier scored matches known before the Zürich cutoff."""
    as_of = datetime.now(UTC) if as_of is None else as_of
    if as_of.utcoffset() is None or not train_start < test_start < test_end:
        raise ValueError("require aware as_of and consecutive nonempty train/holdout periods")
    cutoff = datetime.combine(test_start, time.min, tzinfo=_ZURICH)
    train, test = [], []
    holdout_by_match = {}
    counts = {"train": Counter(), "holdout": Counter(), "unassignable": Counter()}
    db = Path(db_path).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(db, uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """SELECT match_id, game, series_type, scheduled_at, logged_at, settled_at,
                      team1_id, team2_id, selected_team_id, winner_team_id,
                      model_probability, settled, termination, hit
               FROM esports_shadow_predictions
               WHERE status='upcoming' AND model_version=?""",
            (version,),
        )
        for row in rows:
            start = _parse_clock(row["scheduled_at"])
            if start is None:
                counts["unassignable"]["invalid_start_clock"] += 1
                continue
            local_day = start.astimezone(_ZURICH).date()
            if not train_start <= local_day < test_end:
                continue
            is_train = local_day < test_start
            split = "train" if is_train else "holdout"
            reason, scored = _prematch_result(row, start, min(cutoff, as_of) if is_train else as_of)
            counts[split][reason] += 1
            if scored is not None:
                (train if is_train else test).append(scored)
                if not is_train:
                    holdout_by_match[row["match_id"]] = (row["logged_at"], scored)
        paired = _paired_report(connection, holdout_by_match)

    constant = sum(row.hit for row in train) / len(train) if train else None
    # Least-squares coefficient, constrained to shrink without reversing picks
    # or boosting confidence. The holdout never affects this coefficient.
    denominator = fsum((row.p - 0.5)**2 for row in train)
    alpha = (max(0.0, min(1.0, fsum((row.p-0.5)*(row.hit-0.5) for row in train) / denominator))
             if denominator else None)
    high = [row for row in test if row.p >= 0.70]
    return {
        "cohort": "unique first pre-match ledger predictions, not selected public tips or price pairs",
        "model_version": version,
        "time_zone": _ZURICH.key,
        "train_start": train_start.isoformat(),
        "test_start": test_start.isoformat(),
        "test_end_exclusive": test_end.isoformat(),
        "as_of": as_of.isoformat(),
        "exclusions_and_counts": {key: dict(value) for key, value in counts.items()},
        "training_title_n": dict(Counter(row.title for row in train)),
        "fit": {"n": len(train), "earlier_hit_rate": constant, "shrink_alpha": alpha},
        "holdout": _evaluate(test, constant, alpha),
        "holdout_by_title": _groups(test, lambda row: row.title, constant, alpha),
        "holdout_by_position": _groups(test, lambda row: row.position, constant, alpha),
        "holdout_by_title_position": _groups(test, lambda row: f"{row.title} {row.position}", constant, alpha),
        "holdout_by_format": _groups(test, lambda row: f"BO{row.best_of}", constant, alpha),
        "holdout_by_title_format": _groups(test, lambda row: f"{row.title} BO{row.best_of}", constant, alpha),
        "holdout_raw_70_plus": _evaluate(high, constant, alpha),
        "holdout_raw_70_plus_by_title": _groups(high, lambda row: row.title, constant, alpha),
        "holdout_raw_70_plus_by_format": _groups(high, lambda row: f"BO{row.best_of}", constant, alpha),
        "prospective_pairs_in_holdout": paired,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db_path", type=Path)
    parser.add_argument("--train-start", type=date.fromisoformat, default=date(2026, 9, 1))
    parser.add_argument("--test-start", type=date.fromisoformat, default=date(2026, 11, 1))
    parser.add_argument("--test-end", type=date.fromisoformat, default=date(2026, 12, 1))
    parser.add_argument("--as-of", type=datetime.fromisoformat)
    parser.add_argument("--version", default=_DEFAULT_VERSION)
    print(json.dumps(audit(**vars(parser.parse_args())), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
