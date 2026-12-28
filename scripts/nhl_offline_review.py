"""Offline NHL comparison. Never imports the scheduler or changes model selection.

Run from the checkout with python -m scripts.nhl_offline_review DIRECTORY.
One frozen pair per event. No quote enters any fit or line choice.
"""
import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

import numpy as np
from scipy.optimize import minimize
from scipy.stats import poisson, skellam

from nhl_markets import Forecast, MODEL_VERSION, rates, utc_time
from nhl_market_review import _history_game
from nhl_context_fit import KEEPER, complete

UTC = timezone.utc
EAST = ZoneInfo("America/New_York")
SPLIT = datetime(2026, 11, 19, 23, tzinfo=UTC)
STOP = datetime(2026, 12, 19, 23, tzinfo=UTC)
ZONES = {
    abbreviation: ZoneInfo("America/" + city)
    for city, codes in (
        ("Los_Angeles", "ANA LAK SJS VGK SEA"), ("Vancouver", "VAN"),
        ("Edmonton", "CGY EDM"), ("Denver", "UTA COL"),
        ("Chicago", "MIN DAL NSH STL CHI"), ("Winnipeg", "WPG"),
        ("Toronto", "MTL TOR OTT"),
        ("New_York", "BOS BUF CAR CBJ DET FLA NJD NYR NYI PHI PIT TBL WSH"),
    )
    for abbreviation in codes.split()
}


@dataclass(frozen=True)
class Sample:
    m: Forecast
    result: tuple[int, int, bool]
    seen: datetime
    travel: tuple | None = None
    goalie: tuple | None = None


def partition(samples, split, stop):
    train = [s for s in samples if s.m.start < s.seen < split]
    later = [s for s in samples if split <= s.m.modeled <= s.m.start < s.seen < stop]
    return train, later


def goalie_features(info):
    if not complete(info, KEEPER):
        return None
    return tuple((info[k]["starter_save_rate"], info[k]["starter_seconds_72h"]/3600)
                 for k in ("home", "away"))


def schedule(past, start, venue):
    """Last change of nominal home venue, not a claim about flights or miles."""
    window = past[-5:]
    if len(window) < 5 or window[0][0] >= start - timedelta(hours=72):
        return None
    if any(a[0] >= b[0] for a, b in zip(window, window[1:])):
        return None
    when, city = window[-1]
    if city not in ZONES or venue not in ZONES or when >= start:
        return None
    diff = start.astimezone(EAST).date() - when.astimezone(EAST).date()
    # Compare offsets at one instant: daylight saving time is not travel.
    shift = start.astimezone(ZONES[venue]).utcoffset() - start.astimezone(ZONES[city]).utcoffset()
    return (int(diff.days == 1), sum(start-t <= timedelta(hours=72) for t, _ in window),
            int(city != venue), abs(shift.total_seconds())/3600)


def outcomes(m, result):
    if math.isclose(m.home_win, .5, abs_tol=1e-12):
        return None
    h, a, home_won = result
    home_fav = m.home_win > .5
    fav, dog = (h, a) if home_fav else (a, h)
    return (home_won == home_fav, fav-dog <= 1, dog >= 2, h+a <= 6)


def _design(s, mode):
    """One common correction for both teams; all team labels are relative."""
    logs = np.log([s.m.home_goals, s.m.away_goals])
    base = np.column_stack((np.ones(2), logs - math.log(3)))
    if mode == "attack":
        return base
    features = s.goalie if mode == "goalie" else s.travel
    if features is None:
        return None
    if mode == "goalie":
        # Opposing keeper, confirmed before prediction. Ice time measures workload.
        return np.column_stack((base, (np.array(features[::-1]) - [.90, 1]) * [20, 1]))
    if mode not in ("load", "travel"):
        raise ValueError(mode)
    ctx = np.array(features)[:, :2 if mode == "load" else 4]
    return np.column_stack((base, ctx, ctx[::-1]))


def fit(train, mode):
    pairs = [(s, _design(s, mode)) for s in train]
    valid = [(s, x) for s, x in pairs if x is not None]
    if len(valid) < 40:
        return None
    design = np.concatenate([x for s, x in valid])
    counts = np.concatenate([s.result[:2] for s, _ in valid])
    offsets = np.concatenate([[s.m.home_goals, s.m.away_goals] for s, _ in valid])

    def loss(coef):
        shift = design @ coef
        mu = offsets * np.exp(shift)
        # Scale value and gradient together; tolerance is per team, not per season.
        return ((mu.sum() - counts @ shift + 5 * (coef @ coef)) / len(counts),
                (design.T @ (mu - counts) + 10 * coef) / len(counts))

    res = minimize(loss, np.zeros(design.shape[1]), jac=True, method="BFGS", tol=1e-6)
    if not res.success or not np.isfinite(res.x).all():
        raise ValueError("Poisson fit did not converge")
    return res.x


def forecast(s, mode, coef):
    priors = s.m.home_goals, s.m.away_goals
    if mode == "base":
        return *priors, s.m.home_win
    x = _design(s, mode)
    if x is None or coef is None:
        return None
    tie = (s.m.home_win - skellam.sf(0, *priors)) / skellam.pmf(0, *priors)
    if not 0 <= tie <= 1:
        raise ValueError("invalid overtime split")
    h, a = priors * np.exp(x @ coef)
    return h, a, skellam.sf(0, h, a) + tie * skellam.pmf(0, h, a)


def _losses(samples, mode, coef):
    pred = [forecast(s, mode, coef) for s in samples]
    if any(v is None for v in pred):
        raise ValueError("unpaired input")
    h, a, p = np.array(pred).T
    hf = np.array([s.m.home_win > .5 for s in samples])
    fav, dog = np.where(hf, h, a), np.where(hf, a, h)
    probs = np.column_stack((np.where(hf, p, 1-p), skellam.cdf(1, fav, dog),
                             poisson.sf(1, dog), poisson.cdf(6, h+a)))
    actual = np.array([outcomes(s.m, s.result) for s in samples])
    y = np.array([s.result[:2] for s in samples])
    mu = np.column_stack((h, a))
    goal_loss = (mu-y*np.log(mu)).sum(axis=1)
    return actual, probs, goal_loss, mu, y, hf


def score(samples, mode="base", coef=None):
    if not samples:
        return {"n": 0}
    obs, p, loss, mu, y, hf = _losses(samples, mode, coef)
    def roles(x):
        return np.where(hf[:, None], x, x[:, ::-1]).sum(axis=0).round(2).tolist()
    return dict(n=len(samples), hits=obs.sum(axis=0).tolist(), expected=p.sum(axis=0).round(2).tolist(),
                brier=((p-obs)**2).mean(axis=0).round(5).tolist(), expected_goals=roles(mu),
                goals=roles(y), loss=round(float(loss.mean()), 5),
                winners=int(((p[:, 0] > .5) == obs[:, 0]).sum()))


def paired_interval(group, mode, coef):
    """Descriptive paired resampling by game day. Positive means lower error."""
    days = [s.m.start.astimezone(EAST).date() for s in group]
    distinct = sorted(set(days))
    if len(distinct) < 2:
        return None
    obs, p0, loss0, *_ = _losses(group, "base", None)
    _, p1, loss1, *_ = _losses(group, mode, coef)
    diff = np.column_stack((loss0-loss1, (p0-obs)**2 - (p1-obs)**2))
    daily = np.array([diff[np.array(days) == day].sum(axis=0) for day in distinct])
    counts = np.array([days.count(day) for day in distinct])
    draws = np.random.default_rng(20261228).integers(len(distinct), size=(4000, len(distinct)))
    means = daily[draws].sum(axis=1) / counts[draws].sum(axis=1)[:, None]
    return np.quantile(means, [.025, .975], axis=0).T.round(5).tolist()


def _reader(path):
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", timeout=1, uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    return closing(db)


def _pair(snapshot, rows):
    j = snapshot["team_sport_forecast"]
    event = j["provider_event_id"]
    if (len(rows) != 2 or j["model_version"] != MODEL_VERSION or j["provider"] != "NHL"
            or j["market_contract"] != "match_winner_including_ot" or j["sport"] != "ice_hockey"
            or j["missing"] or j["home"] == j["away"]
            or abs(j["p_home"]+j["p_away"]-1) > 1e-10 or abs(j["p_home"]-.5) < 1e-12
            or {f["selection"] for f in rows} != {j["home"], j["away"]}):
        return None
    start, modeled = utc_time(j["starts_at"]), utc_time(j["modeled_at"])
    if not utc_time(j["latest_result_observed_at"]) <= modeled < start < STOP:
        return None
    stamps = []
    for f in rows:
        q = f["quote_identity"]
        side = "home" if f["selection"] == j["home"] else "away"
        recorded = utc_time(f["recorded_at"])
        if not (f["event_key"] == snapshot["event_key"] and f["model_version"] == MODEL_VERSION
                and f["candidate_id"] == "team_sport_research:"+snapshot["snapshot_id"]+":"+side
                and f["selection"] == q["selection"] and f["market_key"] == q["market_key"] == "H2H"
                and f["sport"] == "ice_hockey" and f["probability"] == j["p_"+side]
                and q["fixture_source"] == "NHL" and q["provider_event_id"] == event
                and (q["competitor_a"], q["competitor_b"]) == (j["home"], j["away"])
                and (q["competitor_a_id"], q["competitor_b_id"]) == (j["home_id"], j["away_id"])
                and utc_time(q["scheduled_start"]) == utc_time(f["starts_at"]) == start
                and utc_time(f["modeled_at"]) == modeled and utc_time(f["input_cutoff_at"]) <= modeled
                and modeled <= utc_time(f["decision_at"]) <= recorded < start):
            return None
        stamps.append(recorded)
    h, a = rates(j["p_home_regulation"], j["p_draw_regulation"])
    return max(stamps), Forecast(event, start, j["home_id"], j["away_id"], j["home"], j["away"],
                                 modeled, j["model_input_hash"], h, a, j["p_home"])


def _frozen(folder):
    from riskobet_store import RiskBetStore
    pairs = defaultdict(list)
    with _reader(folder/"forecast_evidence.db") as db:
        for item in db.execute("SELECT payload_json FROM forecast_rows WHERE sport='ice_hockey' "
                               "AND market_key='H2H' AND starts_at < ?", (STOP.isoformat(),)):
            f = json.loads(item[0])
            if (f.get("quote_identity") or {}).get("fixture_source") != "NHL":
                continue
            if f["candidate_id"].startswith("team_sport_research:"):
                pairs[f["candidate_id"].split(":")[1]].append(f)
    games = defaultdict(list)
    with _reader(folder/"riskobet.db") as db:
        for sid, rows in pairs.items():
            row = db.execute("SELECT * FROM snapshots WHERE snapshot_id=?", (sid,)).fetchone()
            if not row:
                continue
            pair = _pair(RiskBetStore._verified_snapshot_row(row), rows)
            if pair:
                games[pair[1].event].append(pair)
    frozen = []
    for group in games.values():
        stamp = min(t for t, _ in group)
        choices = {m for t, m in group if t == stamp}
        if len(choices) == 1:
            frozen.append(choices.pop())
    return sorted(frozen, key=lambda m: (m.modeled, m.event))


def _revisions(folder, end):
    with _reader(folder/"sports_completed_history.db") as db:
        for event, stamp, payload in db.execute(
            "SELECT event_id,observed_at,payload FROM history_result_revisions "
            "WHERE provider='NHL' AND observed_at < ? ORDER BY observed_at", (end.isoformat(),)
        ):
            row = dict(json.loads(payload), result_observed_at=stamp)
            yield utc_time(stamp), event, row if _history_game(event, utc_time(stamp), row) else None


def _context(m, known, target, archive, path, cutoff):
    from nhl_comparison import measure
    history = [r for r in known.values() if r and r["season"] == target["season"]]
    # The target is identity only. A starter is never taken from a final box.
    inputs = {k: target[k] for k in ("season", "game_type", "start_time", "home_team_id",
                                     "away_team_id", "provider_event_id", "neutral_site")}
    personnel = {}
    measure(path, inputs, history, cutoff, archive=archive, personnel=personnel)
    travel = []
    for team in (m.home_id, m.away_id):
        past = sorted((utc_time(r["start_time"]), r["home_team"] if r.get("neutral_site") is False else None)
                      for r in history if team in (r["home_team_id"], r["away_team_id"]))
        travel.append(schedule(past, m.start, m.home if target.get("neutral_site") is False else None))
    return tuple(travel) if all(travel) else None, goalie_features(personnel)


def keeper_coverage(games, late):
    """Count pregame availability only. Never backfill early forecasts."""
    ids = {s.m.event for s in games}
    early = {s.m.event for s in games if s.goalie is not None}
    return dict(games=len(ids), at_first=len(early), near_start=len(ids & late),
                late_only=len((ids & late) - early))


def _late_only(games, revisions, archive, path):
    known = {}
    available = set()
    cursor = 0
    for s in sorted(games, key=lambda sample: sample.m.start):
        m = s.m
        cutoff = m.start - timedelta(microseconds=1)
        while cursor < len(revisions) and revisions[cursor][0] < cutoff:
            _, event, row = revisions[cursor]
            known[event] = row
            cursor += 1
        if not archive.get(m.event):
            continue
        target = dict(provider_event_id=m.event, home_team_id=m.home_id, away_team_id=m.away_id,
                      season=m.event[:4]+str(int(m.event[:4])+1), game_type=2,
                      start_time=m.start.isoformat(), neutral_site=False)
        _, keeper = _context(m, known, target, archive, path, cutoff)
        if keeper is not None:
            available.add(m.event)
    return available


def replay(folder):
    from nhl_comparison import _receipts
    frozen = _frozen(folder)
    revisions = list(_revisions(folder, STOP))
    # Never learn from an outcome correction that arrived after the split.
    training = {k: r for seen, k, r in revisions if seen < SPLIT}
    finals = {k: r for _, k, r in revisions}
    path = folder/"context_models.db"
    ids = {m.event for m in frozen}
    seasons = {m.event[:4] for m in frozen}
    ids.update(k for _, k, r in revisions if r and k[:4] in seasons)
    archive = _receipts(path, ids, STOP)
    known = {}
    samples = []
    cursor = 0
    for m in frozen:
        while cursor < len(revisions) and revisions[cursor][0] < m.modeled:
            _, event, row = revisions[cursor]
            known[event] = row
            cursor += 1
        target = (training if m.start < SPLIT else finals).get(m.event)
        result = m.score(target)
        if result is None or target.get("neutral_site") is not False:
            continue
        travel, goalie = _context(m, known, target, archive, path, m.modeled)
        samples.append(Sample(m, result, utc_time(target["result_observed_at"]), travel, goalie))
    parts = partition(samples, SPLIT, STOP)
    return len(frozen), parts, _late_only(parts[0] + parts[1], revisions, archive, path)


def compare(folder):
    n, (train, test), late = replay(folder)
    result = {"frozen": n, "train": score(train), "later": score(test),
              "keepers": [keeper_coverage(batch, late) for batch in (train, test)]}
    for name, subset in (("train60", train), ("later60", test)):
        result[name] = score([s for s in subset if max(s.m.home_win, 1-s.m.home_win) >= .6])
    for mode in ("attack", "load", "travel", "goalie"):
        coef = fit(train, mode)
        group = [s for s in test if _design(s, mode) is not None]
        data = {"train": sum(_design(s, mode) is not None for s in train), "n": len(group)}
        if coef is not None and group:
            data.update(base=score(group), paired=score(group, mode, coef),
                        gain_ci=paired_interval(group, mode, coef), weights=coef.round(5).tolist())
        result[mode] = data
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(compare(parser.parse_args().folder), indent=2))
