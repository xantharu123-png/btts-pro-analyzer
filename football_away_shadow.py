"""Prospective measurement only. No provider access and no candidate publication."""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import football_form_comparison as form
import football_opponent_strength as opp
from football_away_zero import redistribute, venue_features, zero_chance

VERSION = "away-goal-mixed-v1"
BASIS = "challenge-engine:legacy-form-strength-joint-calibration-v1"
WEIGHTS = (0.304569633861512, -0.34822710426813686, 1.2052473396442274, 1.0619198754140575)
LEAGUES = frozenset((39, 61, 78, 88, 94, 103, 106, 113, 119, 135, 140, 144, 164, 172,
                     179, 197, 203, 207, 210, 218, 244, 271, 283, 286, 318, 332, 333,
                     345, 383, 389, 419))
START, END = date(2026, 12, 17), date(2027, 6, 14)
ZONE = ZoneInfo("Europe/Zurich")
FORM = "football_form_comparison.db"
DB = "football_away_shadow.db"
MAX_PAIRS = 3000
TARGET = "AWAY_OVER_0_5"


def _history(fixture, rows, captured):
    """Retain signed statistical IDs only inside this fit, never in a result key."""
    from football_data_history import _normalized_team_name, _pseudo_fixture_id, _pseudo_team_id

    target, league, _, _, start = opp._identity(fixture)
    cutoff = min(start.replace(hour=0, minute=0, second=0, microsecond=0), captured)
    history, matches, seen, events = [], [], set(), set()
    for row in opp._bounded_rows(rows):
        if row["league"]["id"] != league or not opp._home_effect_known(row):
            continue
        event = row["fixture"]
        fid = event["id"]
        played = opp._clock(event["date"], "history kickoff")
        if played >= cutoff or fid == target:
            continue
        received = row.get("result_observed_at")
        if received is not None:
            received = opp._clock(received, "history receipt")
            if received > cutoff:
                continue
            if received <= played:
                raise ValueError("invalid result clock")
        source = row.get("challenge_source")
        csv = source == "football-data-results-only"
        status = event.get("status", {}).get("short")
        if status != "FT" and not (csv and status is None):
            continue
        teams = row["teams"]
        h, a = teams["home"], teams["away"]
        if csv:
            if fid != _pseudo_fixture_id(league, event["date"], h["name"], a["name"]):
                raise ValueError("unverified statistical fixture")
        elif source not in (None, "api-football", "api-football-ft-tail") or type(fid) is not int or fid <= 0:
            raise ValueError("unrecognized source")
        for team in (h, a):
            code = team["id"]
            if type(code) is not int or not code:
                raise ValueError("bad historical team")
            if code < 0:
                name = _normalized_team_name(team.get("name"))
                if (not name or code != _pseudo_team_id(name)
                        or source not in ("football-data-results-only", "api-football-ft-tail")):
                    raise ValueError("invalid statistical team")
        home, away = h["id"], a["id"]
        key = (played, home, away)
        hg, ag = form._goals(row["goals"])
        fulltime = (row.get("score") or {}).get("fulltime")
        if (home == away or fid in seen or key in events or max(hg, ag) > 100
                or fulltime is not None and form._goals(fulltime) != (hg, ag)):
            raise ValueError("ambiguous history or score")
        seen.add(fid)
        events.add(key)
        history.append(row)
        matches.append(opp.Match(fid, played, home, away, hg, ag, True, received))
    if len({t for m in matches for t in (m.home_id, m.away_id)}) > opp.MAX_TEAMS:
        raise ValueError("unbounded teams")
    return history, sorted(matches, key=lambda m: (m.played_at, m.fixture_id))


def _before(matches, start):
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    lower = day - timedelta(days=opp.HISTORY_DAYS)
    return tuple(m for m in matches if lower <= m.played_at < day
                 and (m.observed_at is None or m.observed_at <= day))


def features(fixture, rows, captured):
    """As in the replay, fit only the prior days needed for these up-to-24 rivals."""
    from itertools import islice

    _, league, home, away, start = opp._identity(fixture)
    if start <= captured or not opp._home_effect_known(fixture):
        return None
    history, matches = _history(fixture, rows, captured)
    zeros = venue_features(fixture, history)
    if zeros is None:
        return None
    window = _before(matches, start)
    try:
        opp._enough(window, home, away)
    except opp.ComparisonUnavailable:
        return None
    values = []
    for visitors in (True, False):
        relevant = (m for m in reversed(window)
                    if (m.away_id == away if visitors else m.home_id == home))
        ratings = []
        for m in islice(relevant, 12):
            prior = _before(matches, m.played_at)
            try:
                opp._enough(prior, m.home_id, m.away_id)
            except opp.ComparisonUnavailable:
                continue
            fit = opp._fit(league, prior)
            index = (len(fit.teams) + fit.teams.index(m.home_id)
                     if visitors else fit.teams.index(m.away_id))
            ratings.append(fit.coefficients[index])
        if len(ratings) < 5:
            return None
        values.append(math.fsum(ratings) / len(ratings))
    return zeros + tuple(values)


def project(matrix, x):
    import challenge_engine as ce

    specs = ce.GOAL_MARKET_SPECS
    if len(specs) != 40 or len(x) != 4 or not all(math.isfinite(v) for v in x):
        raise ValueError("changed market or feature contract")
    base = ce._market_probabilities(matrix, specs)
    target = zero_chance(1 - base[TARGET], x, WEIGHTS)
    candidate = redistribute(matrix, target)
    if base["RESULT_HOME"] > .5:
        return base, base.copy()
    return base, ce._market_probabilities(candidate, specs)


_DDL = """CREATE TABLE away_pairs (
    fixture_id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL
)"""


def check_schema(db, *, create=False):
    rows = db.execute("SELECT type, name, sql FROM sqlite_master LIMIT 2").fetchall()
    if not rows and create:
        db.execute(_DDL)
    elif rows != [("table", "away_pairs", _DDL)]:
        raise ValueError("unexpected shadow schema")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _prediction(pair, fixture, history, cells):
    import challenge_engine as ce

    at = datetime.fromisoformat(pair["captured_at"])
    fid, league, home, away, kickoff = opp._identity(fixture)
    if (fid, league, home, away, kickoff) != (pair["fixture_id"], pair["league_id"],
            pair["home_id"], pair["away_id"], datetime.fromisoformat(pair["kickoff"])):
        raise ValueError("mismatched identity")
    x = features(fixture, history, at)
    if x is None:
        return None
    matrix = {(h, a): p for h, a, p in cells}
    if len(matrix) != len(cells) or matrix.keys() != ce.score_matrix(1., 1.).keys():
        raise ValueError("mismatched grid")
    base, alt = project(matrix, x)
    if any(abs(base[key] - v) > 1e-9 for key, v in zip(
            ("RESULT_HOME", "RESULT_DRAW", "RESULT_AWAY"), pair["with_form"], strict=True)):
        raise ValueError("mismatched form receipt")
    return dict(version=VERSION, pair=pair, x=x, base=base, mixed=alt)


class Collector:
    """Forward the original callback unchanged. Do additional work only after publication."""

    def __init__(self, pairs):
        self.pairs = pairs
        self.pending = []

    def __call__(self, pair):
        self.pairs.append(pair)

    def observe_goal_law(self, pair, fixture, history, cells):
        at = datetime.fromisoformat(pair["captured_at"]).astimezone(ZONE).date()
        if (pair["league_id"] in LEAGUES and pair["model_version"] == BASIS
                and pair["model_scope"] == "same_competition" and START <= at <= END
                and datetime.fromisoformat(pair["kickoff"]).astimezone(ZONE).date() == at):
            self.pending.append((pair, fixture, history, cells))

    def publish(self, root, clock):
        counts = Counter(inserted=0, candidates=len(self.pending))
        if not self.pending:
            return counts
        path = form._path(Path(root) / FORM)
        if path is None:
            raise ValueError("missing form receipts")
        ready = []
        deadline = time.monotonic() + 30
        with closing(form._open(path, "ro")) as forms:
            form._check_schema(forms)
            for pair, fixture, rows, cells in self.pending:
                if time.monotonic() > deadline:
                    counts["budget_skipped"] += 1
                    continue
                if form._clock(clock()) >= form._clock(pair["kickoff"]):
                    counts["late"] += 1
                    continue
                receipt = lookup(forms, pair)
                if receipt is None or receipt[17] is not None:
                    counts["unmatched"] += 1
                    continue
                try:
                    obj = _prediction(pair, fixture, rows, cells)
                except Exception as exc:
                    counts["invalid_" + type(exc).__name__] += 1
                    continue
                if obj is None:
                    counts["incomplete"] += 1
                    continue
                ready.append(obj)
        if not ready:
            return counts
        with closing(form._open(form._path(Path(root) / DB, create=True), "rwc")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            check_schema(db, create=True)
            size = db.execute("SELECT count(*) FROM away_pairs").fetchone()[0]
            for obj in ready:
                pair = obj["pair"]
                if size >= MAX_PAIRS:
                    counts["capacity"] += 1
                    continue
                obj["written"] = form._clock(clock())
                if obj["written"] >= form._clock(pair["kickoff"]):
                    counts["late"] += 1
                    continue
                text = json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))
                n = db.execute("INSERT OR IGNORE INTO away_pairs VALUES (?,?,?)",
                               (pair["fixture_id"], text, digest(text))).rowcount
                size += n
                counts["inserted" if n else "duplicates"] += 1
        return counts


def lookup(db, pair):
    row = db.execute("SELECT * FROM form_pairs WHERE fixture_id=? AND kickoff=? "
                     "AND model_version=? AND model_scope=?",
                     (pair["fixture_id"], form._clock(pair["kickoff"]), BASIS, "same_competition")).fetchone()
    if row is not None:
        form._verify_stored_row(row)
        if form._pair(pair, row[14]) == row[:15]:
            return row
    return None
