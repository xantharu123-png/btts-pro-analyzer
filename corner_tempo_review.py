"""Prospective, price-blind corner comparisons. No change to the published model."""

from contextlib import closing
from datetime import datetime
import hashlib
import json
import logging
import sqlite3
from zoneinfo import ZoneInfo

import corner_joint_model as model
from corner_joint_review import DB as ORIGINAL, _coherent_lines, _dump, _probs, _schema
from corner_tempo_profiles import load_profiles, variants
from football_form_comparison import _clock, _integer, _open, _path

DB = "corner_tempo_v1.db"
_APP = 0x42425443
_DDL = """CREATE TABLE comparison (
    fixture INTEGER PRIMARY KEY, binding TEXT NOT NULL, captured TEXT NOT NULL, kickoff TEXT NOT NULL,
    raw TEXT NOT NULL, state TEXT NOT NULL
    )"""
_ZONE = ZoneInfo("Europe/Zurich")
_log = logging.getLogger(__name__)


class Capture:
    """One past-only profile snapshot shared by both dates of a regular run."""

    def __init__(self, folder, append):
        self.folder = folder
        self.append = append
        self.profiles = None

    def with_tempo(self, packet, fixture, x, *, as_of):
        try:
            if self.profiles is None:
                self.profiles = ()  # do not retry a broken archive on every game
                self.cutoff = as_of
                self.profiles = load_profiles(
                    self.folder / "live_stat_archive.db", as_of=as_of
                )
            if (
                fixture["fixture"]["id"] != packet["fixture"]
                or fixture["league"]["id"] != packet["league"]
                or model._teams(fixture, native=True)
                != (packet["home"], packet["away"])
                or _clock(fixture["fixture"]["date"]) != packet["kickoff"]
                or self.cutoff > as_of
            ):
                raise ValueError("tempo identity or time mismatch")
            pair = variants(
                self.profiles,
                x,
                league=packet["league"],
                season=fixture["league"]["season"],
                home=packet["home"],
                away=packet["away"],
            )
            if pair:
                packet["tempo"] = tuple(
                    model._probabilities(v, model.parameters()) for v in pair
                )
        except Exception as exc:
            _log.warning("Corner tempo omitted (%s)", type(exc).__name__)
        self.append(packet)


def _check(db, *, create=False):
    app = db.execute("PRAGMA application_id").fetchone()[0]
    version = db.execute("PRAGMA user_version").fetchone()[0]
    sql = db.execute("SELECT sql FROM sqlite_master LIMIT 2").fetchall()
    if create and (app, version) == (0, 0) and not sql:
        db.execute(_DDL)
        db.execute(f"PRAGMA application_id={_APP}")
        db.execute("PRAGMA user_version=1")
    elif (app, version) != (_APP, 1) or sql != [(_DDL,)]:
        raise ValueError("unknown tempo schema")


def _validated(ps):
    if not isinstance(ps, dict) or not _coherent_lines(_probs(ps)):
        raise ValueError("invalid probabilities")
    return ps


def _binding(values):
    return hashlib.sha256(_dump(values).encode("ascii")).hexdigest()


def freeze(folder, packets, *, now):
    """Only called for a new baseline. No price or settlement data enters the pair."""
    rows = []
    for m in packets:
        try:
            start, modeled = _clock(m["kickoff"]), _clock(m["modeled"])
            if not modeled <= now < start or m["version"] != model.VERSION:
                continue
            raw, state = m["tempo"]
            raw, state = _dump(_validated(raw)), _dump(_validated(state))
            base = (
                m["fixture"],
                m["home"],
                m["away"],
                m["league"],
                start,
                m["version"],
                modeled,
                now,
                _dump(_validated(m["probabilities"])),
            )
            rows.append(
                (
                    m["fixture"],
                    _binding((*base, raw, state)),
                    now,
                    start,
                    raw,
                    state,
                )
            )
        except (TypeError, ValueError, KeyError, OverflowError):
            _log.warning("Invalid corner tempo pair")
    if not rows:
        return
    with closing(_open(_path(folder / DB, create=True), "rwc", timeout=0.4)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _check(db, create=True)
        db.executemany("INSERT OR IGNORE INTO comparison VALUES (?,?,?,?,?,?)", rows)


def _read(folder, cutoff):
    paired = _path(folder / DB)
    if not paired:
        return
    original = _path(folder / ORIGINAL)
    if not original:
        raise ValueError("missing original")
    with closing(_open(paired, "ro")) as study, closing(_open(original, "ro")) as db:
        study.execute("BEGIN")
        db.execute("BEGIN")
        _check(study)
        _schema(db)
        for game, binding, captured, kickoff, raw, state in study.execute(
            "SELECT * FROM comparison WHERE captured<=? ORDER BY fixture", (cutoff,)
        ):
            base = db.execute(
                """SELECT fixture,home,away,league,kickoff,version,modeled,recorded,ps,
                                         conflict,final,settled FROM models WHERE fixture=?""",
                (game,),
            ).fetchone()
            day = (
                datetime.fromisoformat(_clock(kickoff))
                .astimezone(_ZONE)
                .date()
                .isoformat()
            )
            if (
                not base
                or base[9]
                or base[4] != kickoff
                or _binding((*base[:9], raw, state)) != binding
                or base[5] != model.VERSION
                or _clock(base[7]) != _clock(captured)
                or not _clock(base[6]) <= _clock(captured) < _clock(base[4])
            ):
                yield dict(fixture=game, day=day, excluded=True)
                continue
            final = None
            if base[10] is not None and base[4] < _clock(base[11]) <= cutoff:
                final = json.loads(base[10])
            yield dict(
                fixture=_integer(game),
                day=day,
                final=final,
                v1=_validated(json.loads(base[8])),
                raw=_validated(json.loads(raw)),
                state=_validated(json.loads(state)),
            )


def report(folder, *, now):
    from corner_tempo_metrics import summarize

    cutoff = _clock(now)
    rows = list(_read(folder, cutoff))
    today = datetime.fromisoformat(cutoff).astimezone(_ZONE).date().isoformat()
    result = summarize(rows, today=today)
    result["excluded"] = sum(bool(row.get("excluded")) for row in rows)
    return result
