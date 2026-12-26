"""Regular football study only. No external reads, model switch or public state changes."""

from collections import Counter
from datetime import timedelta
import json
from pathlib import Path

from context_models.contracts import digest
from context_models.dataset import _reader
from football_form_comparison import _IDENTITY_FIELDS
from football_week import Calendar, HISTORY, WEEK, utc
from football_week_exposure import load_recent_exposure
from football_week_fit import compare, predict
from runtime_paths import atomic_write_text, open_trusted_pickle
from scripts.football_week_report import SQUAD_FEATURES, candidates, squad_inputs

# Frozen fit: 571 games before Dec 12. Never re-fit on the reported outcomes.
# Explicit names: reordering or adding an input cannot shift a coefficient.
FIT = {
    "recent_tempo": 0.07915261855854408,
    "previous_switch": -0.08588362484147474,
    "next_tempo": 0,
    "next_switch": 0,
    "previous_rotation": 0.011484180740500394,
    "decider_load": 0,
    "decider_rotation": 0,
    "concentration": -0.06871997945269989,
    "depth_gap": -0.12853871116943472,
    "core_load": -0.0019032728398908057,
    "starter_load": 0,
    "changes": 0,
    "lineup_loss": 0,
    "load_concentration": -0.005052690092731349,
    "rotation_gap": 0,
    "decision_pressure": 0,
    "prior_decider_tempo": 0,
    "next_decider_tempo": 0,
}
BETA = tuple(FIT[k] for k in SQUAD_FEATURES)
FIRST = utc("2026-12-26T23:00:00Z")  # 27 December, Zurich
STUDY = "squad-571-20261212"
MAX_BYTES = 32 * 1024 * 1024


def _stored(path, now):
    if not path.exists():
        return {"original": {}, "lineup": {}}
    with open_trusted_pickle(path) as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Week study exceeds bound")
    doc = json.loads(raw)
    if (
        doc.pop("checksum", None) != digest(doc)
        or doc["schema"] != 1
        or doc["feature_order"] != list(SQUAD_FEATURES)
        or doc["fit"] != STUDY
        or utc(doc["generated_at"]) > now
    ):
        raise ValueError("Week study integrity failure")
    return {name: doc[name]["vectors"] for name in ("original", "lineup")}


FIELDS = (
    "observed_xi",
    "core_size",
    "core_observed",
    "core_observed_load",
    "core_load",
    "starter_observed",
    "starter_observed_load",
    "starter_load",
    "rotation_since_last",
    "previous_xi_observed",
    "previous_xi_load",
    "changes",
    "past",
    "future",
)


class Collector:
    """Observe the existing verified fixture stream. The source archive owns history."""

    def __init__(self, root, now):
        self.root, self.now = Path(root), utc(now)
        self.calendar = Calendar()
        self.error = None
        path = self.root / "football_form_comparison.db"
        rows = (
            [r for r in candidates(path) if utc(r[14]) < self.now]
            if path.exists()
            else []
        )
        counts = Counter(r[0] for r in rows)
        self.path = self.root / "football_week_latest.json"
        self.all_rows = {
            digest(list(r[:15])): r
            for r in rows
            if counts[r[0]] == 1 and utc(r[5]) >= FIRST
        }
        recent = [
            r
            for r in rows
            if utc(r[5]) >= FIRST
            and self.now - timedelta(days=3)
            <= utc(r[4])
            <= self.now + timedelta(days=2)
        ]
        self.duplicates = len({r[0] for r in recent if counts[r[0]] > 1})
        self.rows = [r for r in recent if counts[r[0]] == 1]
        if self.rows:
            with _reader(self.root / "context_models.db") as db:
                self.source_identity = db._verified_reader_identity
        self.teams = {team for r in self.rows for team in r[2:4]}
        self.events = {r[0] for r in self.rows}
        self.first = min((utc(r[4]) for r in self.rows), default=self.now)
        self.last = max((utc(r[4]) for r in self.rows), default=self.now)

    def observe(self, raw, clock):
        # Never interrupt appearance scheduling on behalf of an optional study.
        if self.error or not self.rows:
            return
        try:
            fixture = raw["fixture"]
            key = fixture["id"]
            if key not in self.events:
                if not any(
                    raw["teams"][s]["id"] in self.teams for s in ("home", "away")
                ):
                    return
                if not self.first - HISTORY <= utc(fixture["date"]) <= self.last + WEEK:
                    return
            when = utc(clock)
            if self.first - HISTORY <= when < self.now:
                self.events.add(key)
                self.calendar.add(raw, when)
        except Exception as exc:
            self.error = type(exc).__name__

    def _cases(self, late):
        for row in self.rows:
            target = dict(zip(_IDENTITY_FIELDS, row[:8], strict=True))
            kickoff = utc(row[4])
            cutoff = kickoff - timedelta(minutes=1) if late else utc(row[5])
            if cutoff >= self.now or (late and cutoff < utc(row[14])):
                continue
            target["captured_at"] = cutoff
            try:
                sides = self.calendar.sides(target, squad=True)
            except ValueError:
                yield row, cutoff, target, None
            else:
                yield row, cutoff, target, sides

    def _report(self, batch, vectors, measured_at):
        cases, settled, prospective = [], [], []
        conflicts = rotations = loads = 0
        for row, cutoff, target, sides in batch:
            if not sides:
                conflicts += 1
                continue
            try:
                x = squad_inputs(self.calendar, target, sides)
                base = row[8:11]
                candidate = predict(base, x, BETA)
            except ValueError:
                conflicts += 1
                continue
            # Freeze once. Even a subsequently inserted older source cannot
            # silently change either arm or get a second chance at the result.
            key = digest(list(row[:15]))
            frozen = vectors.setdefault(
                key, dict(first_seen=measured_at.isoformat(), x=list(x))
            )
            if frozen["x"] != list(x):
                raise ValueError("Frozen comparison inputs changed")
            home, away = ({key: s[key] for key in FIELDS} for s in sides)
            cases.append(
                dict(
                    fixture_id=row[0],
                    league_id=row[1],
                    kickoff=row[4],
                    cutoff=cutoff.isoformat(),
                    home=home,
                    away=away,
                    production=list(base),
                    candidate=list(candidate),
                    features=dict(zip(SQUAD_FEATURES, x, strict=True)),
                )
            )
            rotations += all(s["rotation_since_last"] is not None for s in sides)
            loads += all(s["core_load"] is not None for s in sides)
        for key, frozen in vectors.items():
            row = self.all_rows.get(key)
            if row and row[17] and utc(row[17]) < self.now:
                outcome = 0 if row[15] > row[16] else 2 if row[15] < row[16] else 1
                settled.append((row[8:11], frozen["x"], outcome, row[4][:10]))
                if utc(frozen["first_seen"]) < utc(row[4]):
                    prospective.append(settled[-1])
        support = {}
        for i, name in enumerate(SQUAD_FEATURES):
            known = [case[1][i] for case in settled if case[1][i] is not None]
            support[name] = dict(known=len(known), different=sum(v != 0 for v in known))
        return dict(
            vectors=vectors,
            cases=cases,
            conflicts=conflicts,
            paired_rotation=rotations,
            paired_load=loads,
            score=compare(settled, BETA),
            prospective_score=compare(prospective, BETA),
            settled_support=support,
        )

    def publish(self, path, *, clock=None):
        if self.error:
            raise ValueError("Incomplete weekly context stream: " + self.error)
        early, late = (list(self._cases(flag)) for flag in (False, True))
        if self.rows:
            event_ids = {
                d["fixture"]["id"]
                for batch in (early, late)
                for _, _, _, sides in batch
                if sides
                for s in sides
                for d in s["history"]
            }
            self.calendar.exposure = load_recent_exposure(
                path, self.first - WEEK, self.now, event_ids
            )
            with _reader(path) as db:
                if db._verified_reader_identity != self.source_identity:
                    raise ValueError("Football context source identity changed")
        previous = _stored(self.path, self.now)
        measured_at = utc(clock()) if clock else self.now
        report = dict(
            schema=1,
            fit=STUDY,
            feature_order=list(SQUAD_FEATURES),
            lineup_mode="as_of_replay_kickoff_minus_one_minute",
            generated_at=measured_at.isoformat(),
            data_until=self.now.isoformat(),
            approved=False,
            duplicates=self.duplicates,
            original=self._report(early, previous["original"], measured_at),
            lineup=self._report(late, previous["lineup"], measured_at),
        )
        report["checksum"] = digest(report)
        payload = json.dumps(
            report, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
        if len(payload) > MAX_BYTES:
            raise ValueError("Week study exceeds bound")
        atomic_write_text(self.path, payload)
        return {
            key: dict(
                measured=len(report[key]["cases"]),
                settled=report[key]["score"]["n"],
                rotation=report[key]["paired_rotation"],
                load=report[key]["paired_load"],
            )
            for key in ("original", "lineup")
        }
