"""Read-only, price-free results of the scheduled all-page and independent first-page receipts."""
from collections import Counter
from contextlib import ExitStack, closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from consumer_tip_history import ALL_PAGE_LEADS, EVENT_LEAD_SURFACES, _utc, read_tip_publications
from consumer_tip_performance import build_consumer_tip_performance_report
from handball_display_history import build_handball_display_performance, _wilson
from team_customer_facts import _joint_strength_reason
from volleyball_history import performance
from forecast_quality import add_score, empty_scores

_DEFAULT = "wettfinder_default_event_leads"
_RENDERED = EVENT_LEAD_SURFACES["wettfinder_automatic"]
_ZONE = ZoneInfo("Europe/Zurich")


def _both(tip, snapshot):
    fit = snapshot.get("team_sport_forecast") or {}
    home, away, pick = tip["competitor_a"], tip["competitor_b"], tip["selection"]
    sign = 1 if pick == home else -1
    factors = fit.get("factors")
    if (pick not in (home, away) or (fit.get("home"), fit.get("away")) != (home, away)
            or fit.get("modeled_at") != tip["modeled_at"]
            or fit.get("p_home" if sign == 1 else "p_away") != tip["probability"]
            or not _joint_strength_reason(factors, "ice_hockey", home, away, pick)):
        return None
    comparison = next(s for s in factors if s.startswith("Gemeinsamer Stärkenvergleich Heim–Gast ("))
    attack, defence, _ = map(float, re.findall(r"-?[0-9]+\.[0-9]{6}", comparison))
    return sign * attack > .000001 and sign * defence > .000001


def _prior(db, cut):
    from scanners.completed_history import SEARCH_TIMEZONE
    # Latest revision as it was known THEN; apply retractions before filtering.
    query = ("SELECT event_id,observed_at,payload FROM history_result_revisions "
             "WHERE provider='NHL' AND observed_at<=? ORDER BY observed_at")
    versions = {i: (stamp, raw) for i, stamp, raw in db.execute(query, (cut.isoformat(),))}
    day = cut.astimezone(SEARCH_TIMEZONE).date()
    rows = []
    for stamp, raw in versions.values():
        r = json.loads(raw)
        start = _utc(r["start_time"])
        if (r.get("status") == "completed" and start < cut
                and day-timedelta(days=365) <= start.astimezone(SEARCH_TIMEZONE).date() <= day):
            rows.append(dict(r, fetched_at=stamp, result_observed_at=stamp))
    return sorted(rows, key=lambda r: (r["start_time"], r["event_id"]))


def _verified_components(t, p_home, attack, defence):
    home = t["selection"] == t["competitor_a"]
    if (not home and t["selection"] != t["competitor_b"]) or not abs(
            (p_home if home else 1-p_home) - t["probability"]) <= 1e-9:
        return None
    sign = 1 if home else -1
    return bool(min(round(sign*attack, 6), round(sign*defence, 6)) > .000001)


def _replay(db, t):
    """Offline verification only. Never write factors to the original card."""
    from sports_prematch import MODEL_VERSION, _strength_components, predict_prematch
    if (db is None or not t.get("modeled_at") or t.get("model_version") != MODEL_VERSION
            or not re.fullmatch(r"[0-9]{4}02[0-9]{4}", t["provider_event_id"])):
        return None
    cut = _utc(t["modeled_at"])
    event = dict(provider="NHL", competition="NHL", provider_event_id=t["provider_event_id"],
                 status="upcoming", sport="ice_hockey", game_type=2, neutral_site=False,
                 home_team=t["competitor_a"], away_team=t["competitor_b"], start_time=t["starts_at"],
                 home_team_id=t["competitor_a_id"], away_team_id=t["competitor_b_id"])
    captured = []
    predict_prematch("ice_hockey", event, _prior(db, cut), cut, original_capture=captured.append)
    if not captured or captured[0].probability is None:
        return None
    fit = captured[0]
    terms = _strength_components(fit.fitted, fit.identity)
    return _verified_components(t, fit.probability, terms["attack"], terms["defence"])


def _period(t, final, status):
    hs, vs = final.get("home_score"), final.get("away_score")
    period = final.get("last_period_type")
    if (status not in ("WIN", "LOSS") or final.get("provider") != "NHL"
            or final.get("event_id") != t["provider_event_id"] or final.get("provider_event_id") != t["provider_event_id"]
            or final.get("status") != "completed" or final.get("result_scope") != "including_overtime_shootout"
            or period not in ("REG", "OT", "SO") or _utc(final["start_time"]) != _utc(t["starts_at"])
            or type(hs) is not int or type(vs) is not int or min(hs, vs) < 0 or hs == vs
            or (period != "REG" and abs(hs-vs) != 1)
            or final.get("winner_side") != ("home" if hs > vs else "away")):
        return None
    for native, role in (("home_team", "competitor_a"), ("away_team", "competitor_b")):
        if (final.get(native) != t[role] or not t.get(role+"_id")
                or str(final.get(native+"_id")) != str(t[role+"_id"])):
            return None
    winner = final["home_team" if hs > vs else "away_team"]
    if t["selection"] in (t["competitor_a"], t["competitor_b"]) and (winner == t["selection"]) == (status == "WIN"):
        return period
    return None


def counts(statuses):
    stats = Counter(statuses)
    wins, losses = stats["WIN"], stats["LOSS"]
    n = wins + losses
    return dict(games=stats.total(), wins=wins, losses=losses, decided=n, open=stats["UNRESOLVED"],
                unmatched=stats["UNMATCHED"], voids=stats["VOID"], superseded=stats["SUPERSEDED"],
                hit_rate=wins/n if n else None, wilson95=_wilson(wins, n))

def nhl_summary(rows):
    def group(items):
        return dict(**counts(x[0] for x in items), **{
            key: dict(Counter((period or "unknown") for outcome, _, _, period in items if outcome == status))
            for key, status in (("won_by_period", "WIN"), ("lost_by_period", "LOSS"))
        })

    a = [x for x in rows if x[1] >= .60]
    return dict(all=group(rows), A=group(a), B=group([x for x in a if x[2] is True]),
                unknown_strength=sum(x[2] is None for x in a),
                excluded_by_strength=group([x for x in a if x[2] is False]))


def _db(stack, path):
    if path.is_file():
        return stack.enter_context(closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)))


def _load(conn, query, args):
    row = conn.execute(query, args).fetchone() if conn else None
    return json.loads(row[0]) if row else {}


def _nhl(root, rows, surface, start, stop, cutoff):
    if not any(row["sport"] == "ice_hockey" for row in rows):
        return []
    publications = read_tip_publications(root/"consumer_tips.db", surface=surface, until=cutoff,
                                         event_window_start=start, event_window_end=stop)
    tips = {(p["publication_id"], t["tip_id"]): t for p in publications for t in p["tips"]}
    games = []
    with ExitStack() as stack:
        history = _db(stack, root/"sports_completed_history.db")
        snapshots = _db(stack, root/"riskobet.db")
        for r in rows:
            t = tips.get((r["publication_id"], r["tip_id"]))
            if (not t or r["sport"] != "ice_hockey" or t.get("fixture_source") != "NHL"
                    or t["market_key"] != "H2H" or not start <= _utc(t["starts_at"]) < stop):
                continue
            final = _load(history, "SELECT payload FROM history_result_revisions WHERE provider='NHL' "
                          "AND event_id=? AND observed_at<=? ORDER BY observed_at DESC LIMIT 1",
                          (t["provider_event_id"], cutoff.isoformat()))
            snap = _load(snapshots, "SELECT payload_json FROM snapshots WHERE snapshot_id=? AND event_key=?",
                         (t.get("snapshot_id"), t["event_key"]))
            both = _both(t, snap)
            if not snap and t["probability"] >= .60:
                both = _replay(history, t)
            games.append((r["status"], t["probability"], both, _period(t, final, r["status"])))
    return games


def _period_rows(root, surface, start, stop, cutoff, zone=_ZONE):
    # One completed local date per bounded archive read.
    day = start.astimezone(zone).date()
    rows, nhl = {}, []
    while day <= (stop-timedelta(microseconds=1)).astimezone(zone).date():
        data = build_consumer_tip_performance_report(root/"consumer_tips.db", root/"forecast_evidence.db",
            from_day=day.isoformat(), through_day=day.isoformat(), as_of=cutoff, surface=surface,
            timezone_name=zone.key)
        cards = data["all_pages"]["rows"] if surface == ALL_PAGE_LEADS else data["first_visible_cards"]
        unique = {(r["sport"], r["event_key"]): r for r in cards}
        new = [row for key, row in unique.items() if key not in rows]
        rows.update(unique)
        lower = max(start, datetime.combine(day, datetime.min.time(), zone))
        upper = min(stop, datetime.combine(day+timedelta(days=1), datetime.min.time(), zone))
        if surface != _RENDERED:
            nhl.extend(_nhl(root, new, surface, lower, upper, cutoff))
        day += timedelta(days=1)
    return list(rows.values()), nhl


def nhl_report(root, start, stop, cutoff, surface=_DEFAULT):
    if surface not in (_DEFAULT, ALL_PAGE_LEADS) or not 0 < (_utc(stop)-_utc(start)).total_seconds() <= 92*86400:
        raise ValueError("invalid NHL window")
    return nhl_summary(_period_rows(Path(root), surface, _utc(start), _utc(stop), _utc(cutoff),
                                    ZoneInfo("America/New_York"))[1])


def _esports_statuses(root, cards, surface, start, stop, cutoff):
    from esports_shadow import observed_invalidations
    rows = [r for r in cards if r["sport"] == "esports"]
    if not rows:
        return
    receipts = read_tip_publications(root/"consumer_tips.db", surface=surface, until=cutoff,
                                     event_window_start=start, event_window_end=stop)
    ids = {(p["publication_id"], t["tip_id"]): str(t["provider_event_id"])
           for p in receipts for t in p["tips"] if t.get("fixture_source") == "pandascore"}
    changed = observed_invalidations(ids.values(), db_path=root.parent/"esports_shadow.db", as_of=cutoff)
    for row in rows:
        key = (row["publication_id"], row["tip_id"])
        yield "SUPERSEDED" if row["status"] == "UNRESOLVED" and ids.get(key) in changed else row["status"]


def probability_quality(cards, volleyball):
    """One original offered lead per game. Never pool materially different set lines."""
    football, high = empty_scores(), empty_scores()
    football_markets, volley_markets = {}, {}
    for row in cards:
        if row["sport"] == "football" and row["status"] in ("WIN", "LOSS"):
            p, hit = row["probability"], row["status"] == "WIN"
            add_score(football, p, hit)
            add_score(football_markets.setdefault(row["market_key"], empty_scores()), p, hit)
            if p >= .8:
                add_score(high, p, hit)
    for row in volleyball:
        if row["result"] in ("win", "loss"):
            kind, side, line = row["market"]
            key = f"{kind}:{line}" if line is not None else kind
            if kind == "total_sets":
                key += ":" + side
            add_score(volley_markets.setdefault(key, empty_scores()), row["probability"], row["result"] == "win")
    return dict(football=football, football_80_plus=high, football_by_market=football_markets,
                volleyball_by_market=volley_markets)


def report(root, first, last, cutoff=None):
    root = Path(root)
    cutoff = _utc(cutoff or datetime.now(timezone.utc))
    first, last = date.fromisoformat(first), date.fromisoformat(last)
    if not 0 <= (last-first).days <= 90:
        raise ValueError("invalid sport report window")
    a = datetime.combine(first, datetime.min.time(), _ZONE)
    b = datetime.combine(last+timedelta(days=1), datetime.min.time(), _ZONE)
    cards, nhl = _period_rows(root, ALL_PAGE_LEADS, a, b, cutoff)
    shown, _ = _period_rows(root, _RENDERED, a, b, cutoff)
    sports = ("football", "tennis", "ice_hockey", "basketball", "cricket")
    by_sport = {s: counts(r["status"] for r in cards if r["sport"] == s) for s in sports}
    rendered = {s: counts(r["status"] for r in shown if r["sport"] == s) for s in sports}
    by_sport["esports"] = counts(_esports_statuses(root, cards, ALL_PAGE_LEADS, a, b, cutoff))
    rendered["esports"] = counts(_esports_statuses(root, shown, _RENDERED, a, b, cutoff))
    hand_shown = build_handball_display_performance(directory=root, from_day=first, through_day=last,
                                                    as_of=cutoff)
    rendered["handball"] = counts({"win": "WIN", "loss": "LOSS"}.get(r["result"], "UNRESOLVED")
                                  for r in hand_shown["rows"])
    hand = build_handball_display_performance(directory=root, from_day=first, through_day=last,
                                              as_of=cutoff, offered=True)
    volley = performance(root/"volleyball_offers.json", first, last, cutoff)
    rendered["volleyball"] = (counts({"win": "WIN", "loss": "LOSS"}.get(r["result"], "UNRESOLVED")
                                     for r in volley if r["rendered"]) if volley else None)
    for name, model in (("handball", hand["rows"]), ("volleyball", volley)):
        by_sport[name] = counts({"win": "WIN", "loss": "LOSS"}.get(r["result"], "UNRESOLVED") for r in model)
    return dict(surface=ALL_PAGE_LEADS, from_day=str(first), through_day=str(last), as_of=cutoff.isoformat(),
                scope="prospective_offers_not_renders", model_only=["handball", "volleyball"],
                offered=by_sport, rendered=rendered, nhl=nhl_summary(nhl),
                quality=probability_quality(cards, volley))
