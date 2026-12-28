"""Offline paired scoring from the existing, unsealed archives; no trading or model writes."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import random
import sqlite3


def score_pairs(rows):
    """One event per row; preserve day clusters. Negative delta favours the challenger."""
    groups = defaultdict(list)
    for day, base, new, hit in rows:
        if not day or not (0 <= base <= 1 and 0 <= new <= 1 and hit in (0, 1)):
            raise ValueError("invalid probability, outcome or date")
        groups[day].append((new - hit)**2 - (base - hit)**2)
    out = dict(n=len(rows), days=len(groups), delta_ci95=None)
    if not rows:
        return out
    for index, name in [(1, "old"), (2, "new")]:
        out[name + "_brier"] = sum((r[index]-r[3])**2 for r in rows) / len(rows)
        out[name + "_log_loss"] = -sum(
            math.log(max(1e-15, r[index] if r[3] else 1-r[index])) for r in rows
        ) / len(rows)
    out["old_hits"] = sum(r[3] for r in rows)
    out["delta_ci95"] = _day_interval(groups)
    return out


def _day_interval(groups):
    if len(groups) > 1:
        rng = random.Random(20261228)
        pools = [(sum(vals), len(vals)) for _, vals in sorted(groups.items())]
        means = []
        for _ in range(4000):
            draw = rng.choices(pools, k=len(pools))
            means.append(sum(a for a, _ in draw)/sum(b for _, b in draw))
        means.sort()
        return means[99], means[3899]
    return None


def _phase(a, b):
    from scanners.ultra_live_scanner_v3 import UltraLiveScanner
    from live_market_comparison import LIVE_ONLY_MODEL_VERSION
    duration = b["minute"] - a["minute"]
    if (a["phase"] != b["phase"] or a["regime"] != b["regime"] or not 5 <= duration <= 10
            or any(a[k] != b[k] for k in ("home_goals", "away_goals"))
            or abs((datetime.fromisoformat(b["observed_at"]) - datetime.fromisoformat(
                a["observed_at"])).total_seconds() - duration * 60) > 120):
        return None
    deltas = {}
    for field, label in (("target", "on_target"), ("shots", "shots"), ("corners", "corners"), ("xg", "xg")):
        keys = ["home_"+field, "away_"+field]
        if any(r[k] is None for k in keys for r in (a, b)):
            return None
        deltas[label] = tuple(b[k]-a[k] for k in keys)
    window = dict(minutes=duration, from_minute=a["minute"], from_extra=0,
                  to_minute=b["minute"], to_extra=0, deltas=deltas)
    snap = dict(
        model_version=LIVE_ONLY_MODEL_VERSION, live_data_quality="LOW", fixture_id=b["fixture_id"],
        home_team_id=b["home_id"], away_team_id=b["away_id"], home_team="Home", away_team="Away",
        home_score=b["home_goals"], away_score=b["away_goals"], minute=b["minute"],
        phase_data=UltraLiveScanner._regulation_clock(dict(short=b["phase"], elapsed=b["minute"], extra=0)),
        xg_data=dict(home_xg=b["home_xg"], away_xg=b["away_xg"]),
        red_cards=UltraLiveScanner._red_card_state(
            {"red_cards_home": 0, "red_cards_away": 0}, home_score=b["home_goals"],
            away_score=b["away_goals"], minute=b["minute"], red_card_minute=None))
    return snap, window


def _consistent(samples):
    for a, b in zip(samples, samples[1:]):
        if a["regime"] != b["regime"] or a["phase"] != b["phase"] or b["minute"] <= a["minute"]:
            return False
        for side in ("home_", "away_"):
            for stat in ("shots", "target", "xg", "corners"):
                k = side + stat
                if a[k] is None or b[k] is None or b[k] < a[k]:
                    return False
            if b[side+"target"] - a[side+"target"] > b[side+"shots"] - a[side+"shots"]:
                return False
    return True


def replay_live(path, *, from_minute=15, as_of=None):
    """Separate replay (no viewer required); no writes to the prospective comparison."""
    from live_market_comparison import (
        compare_anchored_phase_markets, compare_recent_phase_markets, final_verdict,
    )
    fwd, leaders, new_leaders = [], [], []
    out = dict(pending=0, conflicts=0, candidate_tips=0, old_tips=0)
    seen, previous = set(), defaultdict(list)
    query = """SELECT * FROM live_samples JOIN live_xg_v1 USING(fixture_id,phase,minute,extra)
               JOIN fixtures f ON f.id=fixture_id
               WHERE regime IS NOT NULL AND has_xg AND NOT revised AND xg_revised_at IS NULL
               AND phase IN ('1H','2H') AND extra=0 AND minute<90
               AND home_red=0 AND away_red=0 AND home_own_goals=0 AND away_own_goals=0
               ORDER BY fixture_id,observed_at,minute"""
    if not Path(path).is_file():
        return dict(out, further=score_pairs([]), leader=score_pairs([]), challenger_leader=score_pairs([]))
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='live_xg_v1'").fetchone():
            return dict(out, further=score_pairs([]), leader=score_pairs([]), challenger_leader=score_pairs([]))
        for r in db.execute(query):
            if as_of and datetime.fromisoformat(r["observed_at"]) > as_of:
                continue
            fid = r["fixture_id"]
            if fid in seen:
                continue
            history = previous[fid]
            history.append(r)
            if r["minute"] < from_minute:
                continue
            for i in range(len(history)-2, -1, -1):
                start = history[i]
                if r["minute"] - start["minute"] < 5:
                    continue
                if not _consistent(history[i:]):
                    break
                pair = _phase(start, r)
                if not pair:
                    break
                alt = compare_anchored_phase_markets(*pair, league=r["league"])
                old = compare_recent_phase_markets(*pair)
                if not alt or old is None:
                    break
                seen.add(fid)
                if as_of and r["result_at"] and datetime.fromisoformat(r["result_at"]) > as_of:
                    out["pending"] += 1
                    break
                _score_phase(r, pair, old, alt, fwd, leaders, new_leaders, out, final_verdict)
                break
    out["late"] = score_pairs(out.pop("_late", []))
    return dict(out, further=score_pairs(fwd), leader=score_pairs(leaders),
                challenger_leader=score_pairs(new_leaders))


def _score_phase(r, pair, old, alt, fwd, leaders, new_leaders, out, verdict):
    from live_market_comparison import _compare_live_markets
    if not r["result_at"]:
        out["pending"] += 1
        return
    h, a = r["final_home"], r["final_away"]
    if (r["result_conflict"] or r["result_at"] <= r["observed_at"]
            or h is None or a is None or h < r["home_goals"] or a < r["away_goals"]):
        out["conflicts"] += 1
        return
    base = _compare_live_markets(pair[0], study=True, phase_window=pair[1])
    orig, trial = ({(p.market, p.side): p.probability for p in items} for items in (base, alt))
    day = r["observed_at"][:10]
    key = ("next_goal", "any")
    more = h+a > r["home_goals"]+r["away_goals"]
    fwd.append((day, orig[key], trial[key], more))
    if r["minute"] >= 75:
        out.setdefault("_late", []).append(fwd[-1])
    from live_market_comparison import compare_public_anchor
    eligible = compare_public_anchor(*pair, league=r["league"])
    for picks, dest, field in [(old, leaders, "old_tips"), (eligible, new_leaders, "candidate_tips")]:
        if not picks or not picks[0].has_clear_lift:
            continue
        out[field] += 1
        pick = picks[0]
        key = pick.market, pick.side
        hit = verdict(*key, h, a)
        if pick.market == "next_goal":
            hit = more if pick.side == "any" else not more
        if pick.market == "team_scores":
            hit = (h if pick.side == "home" else a) > r[pick.side+"_goals"]
        if hit is not None:
            dest.append((day, orig[key], trial[key], hit))


def guest_bins(cdf):
    if len(cdf) != 3 or not 0 <= cdf[0] <= cdf[1] <= cdf[2] <= 1:
        raise ValueError("inconsistent guest goals CDF")
    return [cdf[0], cdf[1]-cdf[0], cdf[2]-cdf[1], 1-cdf[2]]


def paired_binary(rows, cutoff, *, factor=None):
    """Freeze symmetric shrinkage on earlier results; one first opinion per event."""
    split = cutoff.timestamp()
    first = {}
    for row in sorted(rows, key=lambda r: r["decision"]):
        first.setdefault(row["event"], row)
    train = [r for r in first.values() if r["resolved"] < split and r["decision"] < split]
    test = [r for r in first.values() if r["decision"] >= split]
    if factor is None:
        denominator = sum((r["probability"]-.5)**2 for r in train)
        if denominator:
            numerator = sum((r["probability"]-.5)*(r["hit"]-.5) for r in train)
            factor = max(0, min(1, numerator/denominator))
        else:
            test = []
    pairs = [(r["day"], r["probability"], .5+factor*(r["probability"]-.5), r["hit"]) for r in test]
    return dict(train=len(train), factor=factor, constant_brier=.25, **score_pairs(pairs))


def reliability(rows):
    done = [r for r in rows if r["result"] in ("win", "loss")]
    n = len(done)
    wins = sum(r["result"] == "win" for r in done)
    out = dict(n=n, wins=wins, open=len(rows)-n)
    if n:
        p = wins/n
        z = 1.96
        center = p+z*z/(2*n)
        shift = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))
        out.update(mean=sum(r["probability"] for r in done)/n,
                   brier=sum((r["probability"]-(r["result"] == "win"))**2 for r in done)/n,
                   wilson95=[(center+s*shift)/(1+z*z/n) for s in (-1, 1)])
    return out


def price_delta(rows):
    pairs = [(day, x-w) for day, x, w in rows if x is not None and w is not None]
    data = defaultdict(list)
    for day, diff in pairs:
        data[day].append(diff)
    return dict(n=len(pairs), days=len(data),
                delta=math.fsum(d for _, d in pairs)/len(pairs) if pairs else None,
                delta_ci95=_day_interval(data))


def _rows(db, as_of, sport):
    from datetime import date, timedelta
    from zoneinfo import ZoneInfo
    from selection_performance import build_selection_performance_report
    first = date(2026, 11, 7) if sport == "football" else date(2026, 9, 7)
    last = as_of.astimezone(ZoneInfo("Europe/Zurich")).date()-timedelta(days=1)
    keys = ("AWAY_OVER_0_5", "AWAY_UNDER_1_5", "AWAY_UNDER_2_5") if sport == "football" else ("H2H",)
    placeholders = ",".join("?" for _ in keys)
    with closing(sqlite3.connect(Path(db).resolve().as_uri()+"?mode=ro", uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("PRAGMA temp_store=MEMORY")
        info = {i: json.loads(p)["quote_identity"] for i, p in c.execute(
            "SELECT forecast_id, payload_json FROM forecast_rows WHERE sport=? AND starts_at>=? "
            f"AND market_key IN ({placeholders})", (sport, (first-timedelta(days=1)).isoformat(), *keys))}
        recorded = defaultdict(list)
        for event, market, side, t in c.execute(
                "SELECT event_key, market_key, selection, observed_at FROM forecast_results "
                f"WHERE market_key IN ({placeholders})", keys):
            recorded[(event, market, side)].append(datetime.fromisoformat(t).timestamp())
    selected = []
    day = first
    while day <= last:
        end = min(day+timedelta(days=6), last)
        out = build_selection_performance_report(db, from_day=day, through_day=end, as_of=as_of,
                                                 forecast_ids=list(info), query_timeout_seconds=90)
        selected.extend(out["selections"])
        day = end+timedelta(days=1)
    data = []
    for r in selected:
        if (not r["causal"] or r["invalid_result_evidence"] or r["outcome"] not in ("WIN", "LOSS")
                or r["forecast_id"] not in info):
            continue
        if sport == "football" and r["model_version"] != "challenge-engine:legacy-form-strength-joint-calibration-v1":
            continue
        if sport != "football" and r["probability"] < .5:
            continue
        stamps = recorded[(r["event_key"], r["market_key"], r["selection"])]
        if not stamps:
            continue
        q = info[r["forecast_id"]]
        data.append(dict(event=tuple(r["native_event"]), day=r["day"], price_free_key=r["market_key"],
                         decision=datetime.fromisoformat(r["decision_at"]).timestamp(), resolved=max(stamps),
                         home=q.get("home_id"), away=q.get("away_id"), source=r["native_event"][1],
                         first_side=r["selection"] == q.get("competitor_a"),
                         probability=r["probability"], hit=int(r["outcome"] == "WIN")))
    return data


def guest_test(rows, cutoff):
    """Matched 0/1/2/3+ guest goals; one common shift keeps the CDF monotone."""
    split = cutoff.timestamp()
    keys = ("AWAY_OVER_0_5", "AWAY_UNDER_1_5", "AWAY_UNDER_2_5")
    grouped = defaultdict(dict)
    histories = defaultdict(list)
    for r in rows:
        k = r["price_free_key"]
        if k not in keys or not r["home"] or not r["away"]:
            continue
        p, y = r["probability"], r["hit"]
        if k == keys[0]:
            p, y = 1-p, 1-y
        if r["resolved"] < split and r["decision"] < split:
            for side in ("home", "away"):
                histories[side, r[side], k].append(y-p)
        elif r["decision"] >= split:
            grouped[r["event"], r["decision"], r["home"], r["away"]][k] = (p, y, r["day"])
    seen, rejected = set(), 0
    results = [[] for _ in range(4)]
    totals, actual = [0.]*4, [0]*4
    losses = []
    missing = 0
    for (event, _, h, a), block in sorted(grouped.items()):
        if event in seen or len(block) != 3:
            continue
        seen.add(event)
        cdf, labels, days = zip(*(block[k] for k in keys))
        try:
            base, obs = guest_bins(cdf), guest_bins(labels)
        except ValueError:
            rejected += 1
            continue
        if any(not any(histories[side, team, k] for k in keys)
               for side, team in (("home", h), ("away", a))):
            missing += 1
            continue
        residual = 0.
        for side, team in (("home", h), ("away", a)):
            for k in keys:
                past = histories[side, team, k]
                residual += sum(past)/(len(past)+8)/6
        trial = guest_bins([max(0., min(1., p+residual)) for p in cdf])
        for i, (p, q, y) in enumerate(zip(base, trial, obs)):
            totals[i] += p
            actual[i] += y
            results[i].append((days[0], p, q, y))
        losses.append((days[0], sum((p-y)**2 for p, y in zip(base, obs)),
                       sum((q-y)**2 for q, y in zip(trial, obs))))
    return dict(matched=len(seen), inconsistent=rejected, missing_prior=missing,
                expected=totals, observed=actual, by_bin=[score_pairs(rows) for rows in results],
                brier_change=price_delta([(d, new, old) for d, old, new in losses]))


def evaluate_prematch(root, as_of):
    from datetime import timezone
    db = root / "forecast_evidence.db"
    split = datetime(2026, 11, 30, 23, tzinfo=timezone.utc)
    out = {}
    for sport in ("esports", "basketball"):
        rows = _rows(db, as_of, sport)
        result = paired_binary(rows, split)
        by_side = {}
        for source in sorted(set(r["source"] for r in rows)):
            for side in (False, True):
                sub = [r for r in rows if r["source"] == source and r["first_side"] == side]
                if result["factor"] is not None:
                    by_side[source+("-first" if side else "-second")] = paired_binary(
                        sub, split, factor=result["factor"])
        archive = root.parent / "esports_shadow.db"
        if sport == "esports" and archive.is_file() and result["factor"] is not None:
            with closing(sqlite3.connect(archive.resolve().as_uri()+"?mode=ro", uri=True)) as conn:
                names = {str(match): game for match, game in conn.execute(
                    "SELECT match_id, game FROM esports_shadow_predictions")}
            for title in sorted(set(names.values())):
                sub = [r for r in rows if names.get(r["event"][2]) == title]
                if sub:
                    by_side[title] = paired_binary(sub, split, factor=result["factor"])
        out[sport] = dict(overall=result, segments=by_side)
    out["guests"] = guest_test(_rows(db, as_of, "football"), split)
    return out


def paired_nhl(root, as_of):
    """Identical first panel and same book; price floor is applied after prediction."""
    from zoneinfo import ZoneInfo
    import nhl_market_review as nhl
    samples = defaultdict(list)
    with nhl._database(root) as db:
        if db is None:
            return {}
        finals = nhl._finals(root, as_of)
        for row in db.execute("SELECT * FROM games"):
            model = nhl._decode(*row)
            result = model.score(finals.get(model.event))
            if result is None:
                continue
            panels = [p for ts, p in nhl._panels(db, model, as_of) if ts >= nhl.utc_time(row[1])]
            markets = {line.key: line for line in model.markets()}
            win = markets.get("winner")
            if not win:
                continue
            for key, line in markets.items():
                if key == "winner":
                    continue
                panel = next((p for p in panels if key in p), {})
                prices, wins, book = nhl._pair(line, win, panel)
                day = model.start.astimezone(ZoneInfo("Europe/Zurich")).date().isoformat()
                samples[nhl._name(line, model)].append((day,
                    prices[book]*line.hit(result)-1 if book is not None else None,
                    wins[book]*win.hit(result)-1 if book is not None else None))
    return {name: dict(coverage=len(items), **price_delta(items)) for name, items in samples.items()}


def displayed_sports(root, first, last, as_of):
    from datetime import date
    from handball_display_history import build_handball_display_performance
    from volleyball_history import performance
    hb = build_handball_display_performance(root/"consumer_tips.db", directory=root, from_day=first,
                                            through_day=last, as_of=as_of)["rows"]
    volley = performance(root/"volleyball_offers.json", max(first, date(2026, 12, 23)), last, as_of)
    shown = [r for r in volley if r["rendered"]]
    return dict(handball=reliability(hb), volleyball=reliability(shown),
                volleyball_by_kind={k: reliability([r for r in shown if r["market"][0] == k])
                                    for k in sorted({r["market"][0] for r in shown})})


if __name__ == "__main__":
    import argparse
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    parser = argparse.ArgumentParser(description="Read-only December comparison; no providers")
    parser.add_argument("--root", type=Path, default=Path("runtime_state"))
    parser.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    if args.as_of.tzinfo is None:
        parser.error("an aware timestamp is required")
    end = args.as_of.astimezone(ZoneInfo("Europe/Zurich")).date()-timedelta(days=1)
    print(json.dumps(dict(
        live={m: replay_live(args.root/"live_stat_archive.db", from_minute=m, as_of=args.as_of)
              for m in (15, 45, 75)},
        prematch=evaluate_prematch(args.root, args.as_of),
        displayed=displayed_sports(args.root, end-timedelta(days=29), end, args.as_of),
        nhl=paired_nhl(args.root, args.as_of),
    ), indent=2))
