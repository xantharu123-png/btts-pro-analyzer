"""One matched, non-public forecast pair per fixture, from the ordinary ticker."""
from contextlib import closing
from datetime import datetime, timezone
import json
from math import isclose
from pathlib import Path
import sqlite3

from forecast_quality import add_score, empty_scores
from live_football_board import fresh_age
from live_market_comparison import _compare_live_markets, compare_anchored_phase_markets, final_verdict
from redcard_events import period_clock
import live_stat_archive as archive


def _clock(game_id, phase, minute, extra):
    clock = period_clock(phase, minute, 0 if extra is None else extra)
    return (game_id, phase, *clock[1:]) if clock else None


def _point(db, key):
    return db.execute("""SELECT s.*, x.home_xg, x.away_xg FROM live_samples s
        JOIN live_xg_v1 x USING(fixture_id,phase,minute,extra)
        WHERE s.fixture_id=? AND phase=? AND minute=? AND extra=?
        AND s.regime IS NOT NULL AND NOT s.revised AND s.has_xg AND x.xg_revised_at IS NULL""", key).fetchone()


def _same_window(start, end, window):
    if (not start or not end or start["regime"] != end["regime"]
            or start["observed_at"] >= end["observed_at"]):
        return False
    for stat, name in (("shots", "shots"), ("target", "on_target"), ("corners", "corners"), ("xg", "xg")):
        for i, side in enumerate(("home", "away")):
            key = side + "_" + stat
            if (start[key] is None or end[key] is None or
                    not isclose(end[key]-start[key], window["deltas"][name][i], rel_tol=0, abs_tol=1e-10)):
                return False
    return True


def record(feed, game, ordinary, window, received, *, now, viewer_active, db_path=None):
    path = Path(archive.DB_PATH if db_path is None else db_path)
    if (not viewer_active() or not path.is_file() or fresh_age(received, now) is None
            or fresh_age(game.detailed_at, now) is None or received < game.detailed_at
            or ordinary.get("fixture_id") != game.id):
        return False
    with feed.current_detail(game.id, game.detailed_at, game.fixture) as current:
        if not current:
            return False
    # Match the exact archived observation before computing either arm.
    with closing(sqlite3.connect(archive.prepare_trusted_runtime_database_path(path), timeout=.075)) as db, db:
        db.row_factory = sqlite3.Row
        if (db.execute("PRAGMA user_version").fetchone()[0] != 1
                or db.execute("PRAGMA page_size").fetchone()[0] != 4096):
            return False
        db.execute(f"PRAGMA max_page_count={archive.MAX_PAGES}")
        db.execute("PRAGMA foreign_keys=ON")
        identity = archive._fixture(game.fixture)
        start_time = archive._utc(ordinary.get("scheduled_start"))
        info = db.execute("""SELECT * FROM fixtures WHERE id=? AND result_at IS NULL AND NOT result_conflict
            AND NOT EXISTS(SELECT 1 FROM live_phase_pairs_v2 WHERE fixture_id=fixtures.id)""", (game.id,)).fetchone()
        if (not info or not identity or not archive._same_fixture(info, identity[0]) or not start_time
                or archive._stamp(start_time) != info["kickoff"]
                or ordinary["home_team_id"] != info["home_id"] or ordinary["away_team_id"] != info["away_id"]):
            return False
        clock = ordinary["phase_data"]
        key = _clock(game.id, clock["status"], ordinary["minute"], clock["extra"])
        first = _clock(game.id, clock["status"], window["from_minute"], window["from_extra"])
        if not key or not first:
            return False
        sample = _point(db, key)
        if not _same_window(_point(db, first), sample, window) or sample["observed_at"] != archive._stamp(
                archive._utc(received)):
            return False
        if any(
            (sample[s+"_goals"], sample[s+"_xg"], sample[s+"_red"]) !=
            (ordinary[s+"_score"], ordinary["xg_data"][s+"_xg"], ordinary["red_cards"][s+"_count"])
            for s in ("home", "away")
        ):
            return False
        trial = compare_anchored_phase_markets(ordinary, window, league=game.fixture["league"]["id"])
        if not trial:
            return False
        old = _compare_live_markets(ordinary, study=True, phase_window=window)

        def further(picks):
            return next(p.probability for p in picks if (p.market, p.side) == ("next_goal", "any"))

        # One open side per market per fixture, ranked by V3 lift before
        # seeing the outcome. Compare both estimates of that same event.
        alt = {(p.market, p.side): p.probability for p in trial}
        matched = {}
        for p in old:
            if p.market not in matched and final_verdict(p.market, p.side, 0, 0) is not None:
                matched[p.market] = (p.side, p.probability, alt[p.market, p.side])

        # Compare recent vs earlier rate for each signal separately. No
        # untrained boost for a shot already counted by xG.
        def faster(stat, delta):
            recent = sum(window["deltas"][delta])
            total = sample["home_"+stat] + sample["away_"+stat]
            return int(recent * (key[2] + key[3]) > total * window["minutes"] + 1e-9)

        if not viewer_active():
            return False
        stamp = archive._stamp(max(archive._utc(now), datetime.now(timezone.utc)))
        return db.execute("""INSERT INTO live_phase_pairs_v2
            (fixture_id, phase, minute, extra, start_minute, start_extra, recorded_at, v3, anchor,
             shots_up, target_up, pressure_up, matched)
            SELECT ?,?,?,?,?,?,?,?,?,?,?,?,? FROM fixtures
            WHERE id=? AND result_at IS NULL AND NOT result_conflict
            ON CONFLICT(fixture_id) DO NOTHING""",
            (*key, *first[2:], stamp, further(old), further(trial), faster("shots", "shots"), faster("target", "on_target"),
             faster("xg", "xg"), json.dumps(matched, allow_nan=False), game.id)).rowcount == 1


def report(db_path=None):
    """First eligible minute per game, matched predictions only. Never create a database."""
    path = Path(archive.DB_PATH if db_path is None else db_path)
    out = {"games": 0, "pending": 0, "conflicts": 0, "further_goal": {}, "markets": {}}
    if not path.is_file():
        return out
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if (db.execute("PRAGMA user_version").fetchone()[0] != 1
                or db.execute("PRAGMA page_size").fetchone()[0] != 4096
                or not db.execute("SELECT 1 FROM sqlite_master WHERE name='live_phase_pairs_v2'").fetchone()):
            return out
        for r in db.execute("""SELECT * FROM live_phase_pairs_v2 p
                JOIN live_samples s USING(fixture_id,phase,minute,extra)
                JOIN live_xg_v1 USING(fixture_id,phase,minute,extra)
                JOIN fixtures f ON f.id=p.fixture_id"""):
            start = _point(db, (r["fixture_id"], r["phase"], r["start_minute"], r["start_extra"]))
            if (r["result_conflict"] or r["revised"] or r["xg_revised_at"] or not start
                    or start["regime"] != r["regime"] or r["recorded_at"] < r["observed_at"]):
                out["conflicts"] += 1
                continue
            if not r["result_at"]:
                out["pending"] += 1
                continue
            changes = [r["final_"+side] - r[side+"_goals"] for side in ("home", "away")]
            if min(changes) < 0 or r["result_at"] <= r["recorded_at"]:
                out["conflicts"] += 1
                continue
            out["games"] += 1
            for key, (side, base, trial) in json.loads(r["matched"]).items():
                hit = final_verdict(key, side, r["final_home"], r["final_away"])
                scores = out["markets"].setdefault(key, {})
                add_score(scores.setdefault("v3", empty_scores()), base, hit)
                add_score(scores.setdefault("anchor", empty_scores()), trial, hit)
            for by in ("all", "shots", "target", "pressure"):
                group = by if by == "all" else by + ("_up" if r[by+"_up"] else "_not_up")
                scores = out["further_goal"].setdefault(group, {})
                for arm in ("v3", "anchor"):
                    add_score(scores.setdefault(arm, empty_scores()), r[arm], any(changes))
    return out


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, allow_nan=False))
