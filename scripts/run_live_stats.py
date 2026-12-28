"""One scheduled statistics tick, with offline automatic selections and settlement."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import api_budget  # noqa: E402
import live_stat_archive as archive  # noqa: E402
from config_loader import load_app_config  # noqa: E402
from live_football_schedule import scheduled_fixtures  # noqa: E402
from runtime_paths import RUNTIME_STATE_DIR, atomic_write_text  # noqa: E402

WINDOW = timedelta(minutes=130)  # regulation incl. half-time, late starts and added time
TAB_GRACE = timedelta(seconds=90)
STATE = RUNTIME_STATE_DIR / "live_stats_wait_v1.json"


def _utc_now():
    return datetime.now(timezone.utc)


def _key(game):
    return f"{game.fixture_id}:{int(game.kickoff.timestamp())}"


def _waiting(path, now):
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_size > 262144:
        raise ValueError("unexpected collector state")
    values = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(values, dict) or values.get("version") != 1
            or not isinstance(values.get("until"), dict)):
        raise ValueError("unknown collector state")
    return {key: end for key, end in values["until"].items()
            if type(end) is int and now.timestamp() < end <= (now + WINDOW).timestamp()}


def _closed(path):
    if not path.exists():
        return set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        return {row[0] for row in db.execute(
            "SELECT id FROM fixtures WHERE result_at IS NOT NULL OR result_conflict=1")}


def _matches(game, row):
    binding = archive._fixture(row)
    if not binding:
        return False
    (fid, home, away, league, kickoff, _), names = binding
    if (fid, league, kickoff) != (game.fixture_id, game.league_id, archive._stamp(game.kickoff)):
        return False
    return all((tid == expected if expected is not None else names[tid] == name)
               for tid, expected, name in ((home, game.home_id, game.home_team),
                                           (away, game.away_id, game.away_team)))


def collect(*, clock=_utc_now, archive_path=None, state_path=STATE):
    """Use only previously scheduled IDs. The HTTP gateway enforces the cap atomically."""
    now = clock()
    games = [g for g in scheduled_fixtures(now) if timedelta(0) <= now - g.kickoff <= WINDOW]
    if not games:
        return {"status": "idle"}
    path = archive.DB_PATH if archive_path is None else archive_path
    wait = _waiting(state_path, now)
    closed = _closed(path)
    games = [g for g in games if g.fixture_id not in closed and _key(g) not in wait]
    if not games:
        return {"status": "idle"}

    from live_football_feed import BATCH_SIZE, LiveSourceError
    from live_football_source import LiveFootballSource

    source = LiveFootballSource(load_app_config().api_football_key)
    started = monotonic()
    report = {"status": "ok", "eligible": len(games), "batches": 0, "received": 0, "written": 0,
              "automatic_new": 0, "automatic_settled": 0, "automatic_errors": 0}
    remaining = api_budget.LIVE_TICKER_DAILY_CAP
    for pos in range(0, len(games), BATCH_SIZE):
        current = clock()
        spent, last = api_budget.live_ticker_activity(current)
        remaining = min(remaining, api_budget.LIVE_TICKER_DAILY_CAP - spent)
        if remaining <= 0:
            report["status"] = "ticker_limit"
            break
        if last is not None and current - last < TAB_GRACE:
            report["status"] = "viewer"
            break
        if monotonic() - started > 35:
            report["status"] = "time_limit"
            break
        group = {g.fixture_id: g for g in games[pos:pos+BATCH_SIZE]}
        try:
            rows = source.details(tuple(group), background=True)
        except LiveSourceError as exc:
            report["status"] = exc.issue.value
            break
        received = clock()
        report["batches"] += 1
        remaining -= 1
        valid = []
        # Empty, withheld and malformed siblings wait for the next five-minute
        # refresh window rather than consuming a detail batch every tick.
        for game in group.values():
            wait[_key(game)] = int((received + timedelta(minutes=5)).timestamp())
        for row in rows:
            game = group.get(row["fixture"]["id"])
            if not game or not _matches(game, row):
                continue
            phase = archive._mapping(row["fixture"].get("status")).get("short")
            if not isinstance(phase, str):
                continue
            if phase in ("1H", "2H"):
                wait.pop(_key(game))
            elif phase in ("FT", "AET", "PEN", "ET", "BT", "P", "PST", "CANC", "ABD", "AWD", "WO"):
                wait[_key(game)] = int((game.kickoff + WINDOW).timestamp())
            valid.append(row)
        report["received"] += len(valid)
        report["written"] += archive.record_live_batch(valid, received_at=received, db_path=path,
                                                       automatic_clock=clock, report=report)
    if report["batches"]:
        atomic_write_text(state_path, json.dumps({"version": 1, "until": wait}))
    return report


def main():
    try:
        report = collect()
    except Exception as exc:
        print(json.dumps({"status": "error", "error_type": type(exc).__name__}))
        return 1
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
