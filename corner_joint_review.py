"""Prospective corner combination study; no new requests or public recommendations."""

from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from statistics import median
import json
import logging
import sqlite3

from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS
from football_form_comparison import _clock, _final, _integer, _open, _path

DB = "corner_joint_v1.db"
KEYS = tuple(
    f"{family}_{side}_{op}_{cut}_5"
    for family in ("GOALS", "CORNERS")
    for side in ("HOME", "AWAY")
    for op in ("UNDER", "OVER")
    for cut in (9, 10)
)
_APP = 0x42424A43
_TABLES = (
    """CREATE TABLE checks (
    fixture INTEGER PRIMARY KEY, fetched TEXT NOT NULL, names TEXT NOT NULL, markets INTEGER NOT NULL
    )""",
    """CREATE TABLE models (
    fixture INTEGER PRIMARY KEY, home INTEGER NOT NULL, away INTEGER NOT NULL, league INTEGER NOT NULL,
    kickoff TEXT NOT NULL, version TEXT NOT NULL, modeled TEXT NOT NULL, recorded TEXT NOT NULL, ps TEXT NOT NULL,
    conflict INTEGER NOT NULL DEFAULT 0, final TEXT, settled TEXT
    )""",
    """CREATE TABLE prices (
    fixture INTEGER NOT NULL, market TEXT NOT NULL, captured TEXT NOT NULL, books TEXT NOT NULL,
    PRIMARY KEY (fixture,market)
    ) WITHOUT ROWID""",
)


def _schema(db, create=False):
    app = db.execute("PRAGMA application_id").fetchone()[0]
    version = db.execute("PRAGMA user_version").fetchone()[0]
    sql = tuple(
        r[0] for r in db.execute("SELECT sql FROM sqlite_master ORDER BY name LIMIT 4")
    )
    if create and (app, version) == (0, 0) and not sql:
        for ddl in _TABLES:
            db.execute(ddl)
        db.execute(f"PRAGMA application_id={_APP}")
        db.execute("PRAGMA user_version=1")
    elif (app, version) != (_APP, 1) or sql != _TABLES:
        raise ValueError("unexpected joint study schema")


def _dump(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _probs(ps):
    if set(ps) != set(KEYS) or any(
        type(x) not in (int, float) or not 0 < x < 1 for x in ps.values()
    ):
        raise ValueError("invalid joint distribution")
    return ps


def capture_model(callback, fixture, identity, history):
    from corner_joint_model import VERSION, predict

    start = _clock(identity["kickoff"])
    cutoff = datetime.now(timezone.utc)
    if _clock(cutoff) >= start:
        return
    features = []
    options = {"input_sink": features.append} if hasattr(callback, "with_tempo") else {}
    ps = predict(fixture, history, as_of=cutoff, **options)
    modeled = _clock(datetime.now(timezone.utc))
    if ps and modeled < start:
        packet = dict(
            fixture=identity["fixture_id"],
            league=identity["league_id"],
            home=identity["home_team_id"],
            away=identity["away_team_id"],
            kickoff=start,
            modeled=modeled,
            version=VERSION,
            probabilities=_probs(ps),
        )
        if features:
            callback.with_tempo(packet, fixture, features[0], as_of=cutoff)
        else:
            callback(packet)


def _model(db, m, now):
    game, home, away, league = (
        _integer(m[k]) for k in ("fixture", "home", "away", "league")
    )
    start, modeled = _clock(m["kickoff"]), _clock(m["modeled"])
    if not modeled <= now < start or home == away or not m["version"]:
        return
    return db.execute(
        """INSERT INTO models (fixture,home,away,league,kickoff,version,modeled,recorded,ps)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(fixture) DO UPDATE SET conflict=1
                WHERE (home,away,league,kickoff,version) !=
                 (excluded.home,excluded.away,excluded.league,excluded.kickoff,excluded.version)
                 RETURNING conflict""",
        (
            game,
            home,
            away,
            league,
            start,
            m["version"],
            modeled,
            now,
            _dump(_probs(m["probabilities"])),
        ),
    ).fetchone() == (0,)


def _batch(db, b, now):
    game, home, away = (_integer(b[k]) for k in ("fixture", "home", "away"))
    start, fetched = _clock(b["kickoff"]), _clock(b["fetched"])
    if not fetched <= now < start:
        return
    db.execute(
        """INSERT INTO checks VALUES(?,?,?,?) ON CONFLICT(fixture) DO UPDATE SET
        fetched=excluded.fetched,names=excluded.names,markets=excluded.markets WHERE fetched<excluded.fetched""",
        (
            game,
            fetched,
            _dump(b["candidates"][:16]),
            len({item[1] for item in b["books"]}),
        ),
    )
    model = db.execute(
        """SELECT modeled FROM models WHERE fixture=? AND home=? AND away=?
                     AND kickoff=? AND conflict=0""",
        (game, home, away, start),
    ).fetchone()
    if not model:
        return
    groups = {}
    for book, key, stamp, receipt, odd in b["books"]:
        source, received = _clock(stamp), _clock(receipt)
        group = groups.setdefault(key, {})
        if (
            key not in KEYS
            or book in group
            or type(odd) not in (float, int)
            or not 1 < odd <= 1000
            or not model[0] <= received <= fetched
            or source > received
            or datetime.fromisoformat(now) - datetime.fromisoformat(source)
            > timedelta(hours=24)
        ):
            return
        group[_integer(book)] = (source, received, odd)
    for key, group in groups.items():
        db.execute(
            "INSERT OR IGNORE INTO prices VALUES(?,?,?,?)",
            (game, key, now, _dump([[k, *v] for k, v in sorted(group.items())])),
        )


def save(folder, models, batches, *, now):
    if not models and not batches:
        return
    now = _clock(now)
    path = _path(folder / DB, create=True)
    with closing(_open(path, "rwc", timeout=0.4)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _schema(db, create=True)
        paired = []
        for m in models:
            if _model(db, m, now) and "tempo" in m:
                paired.append(m)
        for b in sorted(batches, key=lambda row: _clock(row["fetched"])):
            _batch(db, b, now)
    if paired:
        try:
            from corner_tempo_review import freeze
            freeze(folder, paired, now=now)
        except Exception as exc:
            logging.getLogger(__name__).warning("Corner tempo write failed (%s)", type(exc).__name__)


def _coherent_lines(ps):
    # Both cuts partition the same marginal outcome. A draw is not a win.
    tolerance = 1e-8
    for family in ("GOALS", "CORNERS"):
        decided = 0.0
        for side in ("HOME", "AWAY"):
            prefix = f"{family}_{side}_"
            low, high = (ps[prefix + f"UNDER_{line}_5"] for line in (9, 10))
            total9 = low + ps[prefix + "OVER_9_5"]
            total10 = high + ps[prefix + "OVER_10_5"]
            if low > high + tolerance or abs(total9 - total10) > tolerance:
                return False
            decided += total9
        if decided > 1 + tolerance:
            return False
    return True


def models_for_analysis(folder, records, *, now):
    """Read only the first frozen pre-match distribution, never checks or prices."""
    from corner_joint_model import VERSION

    # The publication loader has already bounded and validated these identities.
    games = {key[0] for key, row in records.items() if row["model_scope"] == "same_competition"}
    if not games:
        return {}
    result = {}
    try:
        path = _path(folder / DB)
        if not path:
            return {}
        with closing(_open(path, "ro", timeout=0.2)) as db:
            db.execute("BEGIN")
            _schema(db)
            marks = ",".join("?" for _ in games)
            rows = db.execute(
                f"""SELECT fixture,home,away,league,kickoff,modeled,recorded,ps
                    FROM models WHERE fixture IN ({marks}) AND version=? AND conflict=0
                    AND final IS NULL AND settled IS NULL AND length(CAST(ps AS BLOB))<=4096""",
                (*games, VERSION),
            )
            for game, home, away, league, start, modeled, recorded, raw in rows:
                try:
                    kickoff = datetime.fromisoformat(_clock(start))
                    key = (game, home, away, kickoff.isoformat())
                    match = records.get(key)
                    if (not match or match["league_id"] != league
                            or match["model_scope"] != "same_competition"
                            or not _clock(now - timedelta(hours=54)) <= _clock(modeled)
                            <= _clock(recorded) <= _clock(now) < _clock(start)):
                        continue
                    ps = json.loads(raw)
                    if isinstance(ps, dict) and _dump(ps) == raw and _coherent_lines(_probs(ps)):
                        result[key] = ps
                except (TypeError, ValueError, OverflowError, RecursionError):
                    continue
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return {}
    return result


def _corners(lines, home, away):
    if not isinstance(lines, list) or len(lines) != 2:
        raise ValueError("bad count payload")
    sides = {}
    for item in lines:
        team = _integer(item["team"]["id"])
        (value,) = [
            s["value"] for s in item["statistics"] if s.get("type") == "Corner Kicks"
        ]
        sides[team] = _integer(value, 0)
    return sides[home], sides[away]


def settle(folder, fixture, statistics, *, observed_at):
    path = _path(folder / DB)
    if not path:
        return
    h, a, at, game, start, league, home, away = _final(fixture, observed_at)
    pairs = set()
    for data in (fixture.get("statistics"), statistics):
        if not data:
            continue
        try:
            pairs.add(_corners(data, home, away))
        except (KeyError, TypeError, ValueError, AttributeError):
            return
    if not pairs:
        return
    final = _dump([h, a, *next(iter(pairs))])
    with closing(_open(path, "rw", timeout=0.1)) as db, db:
        _schema(db)
        db.execute(
            """UPDATE models SET conflict=(? OR (final IS NOT NULL AND final!=?)),
                   final=coalesce(final,?),settled=coalesce(settled,?)
                   WHERE fixture=? AND kickoff=? AND league=? AND home=? AND away=? AND conflict=0""",
            (len(pairs) != 1, final, final, at, game, start, league, home, away),
        )


def _price(row):
    from market_consensus import WETTFINDER_FETCH_MAX_AGE, WETTFINDER_QUOTE_MAX_AGE

    if row is None:
        return "unpriced", None
    recorded, raw = row
    at = datetime.fromisoformat(recorded)
    books = json.loads(raw)
    # Deterministic: freshest source clock, latest receipt, lowest bookmaker id.
    _, source, receipt, price = min(
        books,
        key=lambda b: (
            -datetime.fromisoformat(b[1]).timestamp(),
            -datetime.fromisoformat(b[2]).timestamp(),
            b[0],
        ),
    )
    floor = Decimal(str(MINIMUM_RECOMMENDED_DECIMAL_ODDS))
    if median(Decimal(str(b[3])) for b in books) < floor or Decimal(str(price)) < floor:
        return "below_floor", None
    fresh = (
        at - datetime.fromisoformat(source) <= WETTFINDER_QUOTE_MAX_AGE
        and at - datetime.fromisoformat(receipt) <= WETTFINDER_FETCH_MAX_AGE
    )
    return ("fresh" if fresh else "older"), price


def _score(target, key, p, final, quote):
    target["n"] += 1
    status, price = _price(quote)
    if price is None:
        target[status] += 1
    if not final:
        target["pending"] += 1
        return
    h, a, x, y = final
    family, side, op, cut, _ = key.split("_")
    u, v = (h, a) if family == "GOALS" else (x, y)
    won = (u > v if side == "HOME" else v > u) and (
        (x + y > int(cut)) == (op == "OVER")
    )
    target["wins"] += int(won)
    target["brier_sum"] += (p - won) ** 2
    if price is None:
        return
    group = target.setdefault(status, dict(n=0, wins=0, net=0.0))
    group["n"] += 1
    group["wins"] += int(won)
    group["net"] = round(group["net"] + (price if won else 0) - 1, 8)
    group["roi"] = round(group["net"] / group["n"], 6)


def review(folder, *, now):
    cutoff = _clock(now)
    path = _path(folder / DB)
    if not path:
        return {"status": "empty"}
    result = dict(
        checked=0,
        modeled=0,
        settled=0,
        conflicts=0,
        markets={},
        leaders={},
        priced_fixtures=0,
        observed_titles={},
    )
    with closing(_open(path, "ro", timeout=0.2)) as db:
        _schema(db)
        names = Counter()
        for raw, markets in db.execute(
            "SELECT names,markets FROM checks WHERE fetched<=?", (cutoff,)
        ):
            result["checked"] += 1
            result["priced_fixtures"] += int(markets > 0)
            names.update(json.loads(raw))
        result["observed_titles"] = dict(names.most_common(16))
        for game, raw, final, settled, conflict in db.execute(
            "SELECT fixture,ps,final,settled,conflict FROM models WHERE recorded<=?",
            (cutoff,),
        ):
            if conflict:
                result["conflicts"] += 1
                continue
            result["modeled"] += 1
            ps = _probs(json.loads(raw))
            outcome = json.loads(final) if settled and settled <= cutoff else None
            result["settled"] += int(outcome is not None)
            leaders = {
                family: max((k for k in KEYS if k.startswith(family + "_")), key=ps.get)
                for family in ("GOALS", "CORNERS")
            }
            offers = {
                k: (at, b)
                for k, at, b in db.execute(
                    "SELECT market,captured,books FROM prices WHERE fixture=? AND captured<=?",
                    (game, cutoff),
                )
            }
            for key, p in ps.items():
                _score(
                    result["markets"].setdefault(key, Counter()),
                    key,
                    p,
                    outcome,
                    offers.get(key),
                )
            for family, key in leaders.items():
                _score(
                    result["leaders"].setdefault(family, Counter()),
                    key,
                    ps[key],
                    outcome,
                    offers.get(key),
                )
    return result


def _reuse_live_finals(folder, now):
    """Import verified FT pairs, including study games outside the regular tip queue."""
    path = _path(folder / DB)
    archive = _path(folder / "live_stat_archive.db")
    if not path or not archive:
        return
    cutoff = _clock(now)
    with closing(_open(path, "ro", timeout=0.2)) as db:
        _schema(db)
        known = {
            (game, home, away, league, start): final
            for game, home, away, league, start, final in db.execute(
                """SELECT fixture,home,away,league,kickoff,final FROM models
                   WHERE conflict=0 AND modeled<=recorded AND recorded<kickoff AND kickoff<?""",
                (cutoff,),
            )
        }
    if not known:
        return
    updates = []
    sources = {"ticker", "forecast_inline", "forecast_stats"}
    with closing(_open(archive, "ro", timeout=0.2)) as live:
        if live.execute("PRAGMA user_version").fetchone()[0] != 1:
            return
        for row in live.execute(
            """SELECT id,home_id,away_id,league,kickoff,result_conflict,corner_conflict,
                      result_at,corners_at,result_source,corners_source,
                      final_home,final_away,final_home_corners,final_away_corners
               FROM fixtures WHERE kickoff<?""", (cutoff,)
        ):
            key = row[:5]
            if key not in known:
                continue
            if row[5] or row[6]:
                updates.append((1, None, None, *key))
                continue
            if row[9] not in sources or row[10] not in sources:
                continue
            try:
                result_at, corners_at = _clock(row[7]), _clock(row[8])
                final = _dump([_integer(v, 0) for v in row[11:]])
            except (ValueError, OverflowError):
                continue
            if key[4] < result_at <= corners_at <= cutoff and final != known[key]:
                updates.append((0, final, corners_at, *key))
    if updates:
        with closing(_open(path, "rw", timeout=0.2)) as db, db:
            _schema(db)
            db.executemany(
                """UPDATE models SET conflict=(? OR (final IS NOT NULL AND final!=?2)),
                          final=coalesce(final,?2),settled=coalesce(settled,?3)
                   WHERE fixture=?4 AND home=?5 AND away=?6 AND league=?7 AND kickoff=?8
                     AND conflict=0 AND modeled<=recorded AND recorded<kickoff""",
                updates,
            )


def write_review(folder, *, now):
    """Daily profile after publication; quote-only reports stay read only."""
    from live_corner_profile import report
    from runtime_paths import atomic_write_text

    _reuse_live_finals(folder, now)
    data = review(folder, now=now)
    profile = report(folder / "live_stat_archive.db", as_of=now)
    if data.get("status") != "empty" or profile["fixtures"]:
        try:
            from corner_tempo_review import report as tempo_report
            data["tempo"] = tempo_report(folder, now=now)
        except Exception as exc:
            data["tempo"] = {"status": "unavailable", "error_type": type(exc).__name__}
        atomic_write_text(
            folder / "corner_joint_review.json",
            _dump(dict(data, generated_at=_clock(now), profile=profile)),
        )
    return data
