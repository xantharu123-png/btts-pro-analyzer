"""Shared, viewer-driven football scoreboard. No scheduler or HTTP client."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
import logging
from threading import Lock
from time import monotonic as monotonic_clock

from live_tip_ledger import MAX_SNAPSHOT_AGE_SECONDS
from redcard_events import period_clock


DISCOVERY_INTERVAL = timedelta(minutes=5)
DETAIL_INTERVAL = timedelta(minutes=1)
LOCAL_RECHECK = timedelta(seconds=15)  # existing viewer fragment; no provider call while a job runs
ERROR_BACKOFF = timedelta(minutes=2)
MAX_DETAIL_AGE = timedelta(seconds=MAX_SNAPSHOT_AGE_SECONDS)
RECENT_PLAY_MINUTES = 10
MAX_RECENT_DETAIL_AGE = timedelta(minutes=RECENT_PLAY_MINUTES)
BATCH_SIZE = 20
LIVE = frozenset({"1H", "HT", "2H", "ET", "BT", "P", "INT", "SUSP", "LIVE"})
FINISHED = frozenset({"FT", "AET", "PEN", "PST", "CANC", "ABD", "AWD", "WO", "NS", "TBD"})
_DETAIL_STATE_FIELDS = ("goals", "score", "events", "statistics")


class LiveRefreshIssue(str, Enum):
    """Safe display codes, in descending priority when more than one applies."""

    TICKER_LIMIT = "ticker_limit"
    PROTECTED_RESERVE = "protected_reserve"
    BUDGET_BLOCKED = "budget_blocked"
    BUDGET_UNAVAILABLE = "budget_unavailable"
    JOBS_DEFERRED = "jobs_deferred"
    PROVIDER_ERROR = "provider_error"
    TEMPORARY_ERROR = "temporary_error"
    PARTIAL_DATA = "partial_data"


@dataclass(frozen=True)
class LiveFeedView:
    rows: dict
    issue: LiveRefreshIssue | None
    loading: bool


class LiveSourceError(RuntimeError):
    """The source may pass only a safe code, never provider or governor text."""

    def __init__(self, issue: LiveRefreshIssue):
        super().__init__(issue.value)
        self.issue = issue


def _refresh_issue(error):
    return error.issue if isinstance(error, LiveSourceError) else LiveRefreshIssue.TEMPORARY_ERROR


def _positive(value):
    return type(value) is int and value > 0


def _indexed(rows):
    """Keep only uniquely attributed rows. An unidentifiable envelope is not an empty list."""
    if not isinstance(rows, list):
        raise ValueError("Invalid fixture list")
    index = {}
    for row in rows:
        fixture = row.get("fixture") if isinstance(row, dict) else None
        number = fixture.get("id") if isinstance(fixture, dict) else None
        if not _positive(number):
            raise ValueError("Unidentifiable fixture")
        index[number] = None if number in index else row
    return index


def _sides(row):
    teams = row.get("teams")
    if isinstance(teams, dict):
        sides = tuple(teams[s].get("id") if isinstance(teams.get(s), dict) else None
                      for s in ("home", "away"))
        if all(_positive(s) for s in sides) and sides[0] != sides[1]:
            return sides
    return None


def _schedule_identity(row):
    league, native = row.get("league", {}), row["fixture"]
    if not isinstance(league, dict) or ("league" in row and not _positive(league.get("id"))):
        return None
    season = league.get("season")
    if season is not None and not _positive(season):
        return None
    kickoff = None
    if "date" in native:
        raw = native["date"]
        if not isinstance(raw, str):
            return None
        try:
            parsed = datetime.fromisoformat(raw)
            if parsed.utcoffset() is None:
                return None
            kickoff = parsed.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return None
    if "timestamp" in native and (kickoff is None or type(native["timestamp"]) is not int
                                  or native["timestamp"] != kickoff.timestamp()):
        return None
    return league.get("id"), kickoff, season


def _matches_discovery(row, identity):
    detail = _schedule_identity(row)
    # Native turns may omit the season, but an explicit contradiction is not
    # evidence. Kickoff and league must agree whenever either turn supplies
    # them. The model's native adapter independently requires both to tip.
    return (identity is not None and detail is not None and identity[:2] == detail[:2]
            and (identity[2] is None or detail[2] is None or identity[2] == detail[2]))


def _phase(row):
    status = row["fixture"].get("status")
    return status.get("short") if isinstance(status, dict) and isinstance(status.get("short"), str) else None


def _scored(row):
    goals = row.get("goals")
    return isinstance(goals, dict) and all(type(goals.get(s)) is int and goals[s] >= 0
                                           for s in ("home", "away"))


def _clock(row):
    status = row["fixture"]["status"]
    phase, minute, extra = _phase(row), status.get("elapsed"), status.get("extra")
    extra = 0 if extra is None else extra
    if phase in {"ET", "BT", "P"} and type(minute) is int and 0 <= minute <= 130 and type(extra) is int and 0 <= extra <= 40:
        # BT is the break within extra time; do not order it after the entire ET period.
        return (4 if phase == "P" else 3, minute, extra)
    return period_clock(phase, minute, extra)


def _not_older(row, previous):
    before = _clock(previous)
    current = _clock(row)
    return before is None or (current is not None and current >= before)


def _played_clock(row):
    clock = _clock(row) if _phase(row) in {"1H", "2H"} else None
    return (clock[0], clock[1] + clock[2]) if clock else None


def _same_playing_half(row, prior):
    current, earlier = _played_clock(row), _played_clock(prior)
    return (current is not None and earlier is not None and current[0] == earlier[0]
            and _sides(row) == _sides(prior) and _matches_discovery(row, _schedule_identity(prior)))


def _bound_statistics(row):
    """Keep incorrectly attributed statistics out of the history, not off the scoreboard."""
    fixture_id = row["fixture"]["id"]
    names = {row["teams"][side]["id"]: row["teams"][side].get("name") for side in ("home", "away")}
    seen = set()
    for group in row["statistics"]:
        if not isinstance(group, dict) or not isinstance(group.get("statistics"), list):
            return False
        team = group.get("team")
        team_id = team.get("id") if isinstance(team, dict) else None
        if (not _positive(team_id) or team_id not in names or team_id in seen
                or (team.get("name") is not None and team["name"] != names[team_id])):
            return False
        for key in ("fixture", "fixture_id"):
            if key not in group:
                continue
            value = group[key]
            if key == "fixture":
                value = value.get("id") if isinstance(value, dict) else None
            if not _positive(value) or value != fixture_id:
                return False
        seen.add(team_id)
    return bool(seen)


def _same_native_value(current, previous):
    # JSON booleans and numbers can compare equal in Python but are not the
    # same provider observation (e.g. a real zero versus an invalid false).
    if type(current) is not type(previous):
        return False
    if isinstance(current, dict):
        return current.keys() == previous.keys() and all(_same_native_value(current[k], previous[k]) for k in current)
    if isinstance(current, list):
        return len(current) == len(previous) and all(_same_native_value(a, b) for a, b in zip(current, previous))
    return current == previous


def _recent_detail_samples(row, stamp, samples):
    identity, clock = _schedule_identity(row), _played_clock(row)
    if (clock is None or identity is None or identity[0] is None or identity[1] is None
            or not _bound_statistics(row)):
        return ()
    if samples and (not timedelta(0) < stamp - samples[-1][0] <= MAX_DETAIL_AGE
                    or not all(_same_playing_half(row, prior) for _, prior in samples)):
        samples = ()
    if samples and _played_clock(previous := samples[-1][1]) == clock and not all(
            _same_native_value(row.get(key), previous.get(key)) for key in _DETAIL_STATE_FIELDS):
        # A revision at the same played minute must not hide a count or
        # event reversal when the previous version drops out of the series.
        samples = ()
    # Preserve the native evidence shape without retaining repeated lineups
    # or per-player response payloads for every previous minute.
    evidence = {key: row[key] for key in ("fixture", "league", "teams", *_DETAIL_STATE_FIELDS)
                if key in row}
    # Keep at most one observation per played minute. Identical repetitions
    # replace their previous receipt, but never form an interval by themselves.
    return tuple((seen, prior) for seen, prior in samples
                 if stamp - seen <= MAX_RECENT_DETAIL_AGE
                 and 0 < clock[1] - _played_clock(prior)[1] <= RECENT_PLAY_MINUTES) + ((stamp, evidence),)


def _phase_detail_history(entries, latest, received):
    """Return the time-verified suffix and any diagnosed same-regime clock jump."""
    played = _played_clock(latest)
    if played is None:
        return (), False
    previous_stamp, previous_minute = received, played[1]
    verified = []
    inconsistent = False
    for stamp, row in reversed(entries):
        prior = _played_clock(row)
        if prior is None or prior[0] != played[0]:
            break
        # Whole-minute rounding cannot turn a provider clock jump into measured time.
        if (60 * (previous_minute - prior[1] - 1) > (previous_stamp - stamp).total_seconds()
                or 60 * (played[1] - prior[1] - 1) > (received - stamp).total_seconds()):
            inconsistent = played[1] - previous_minute < 5 and _same_phase_regime(latest, (row, *verified))
            break
        verified.append(row)
        previous_stamp, previous_minute = stamp, prior[1]
    return tuple(reversed(verified)), inconsistent


def _same_phase_regime(latest, earlier):
    """Do not attribute a routine goal or dismissal reset to the clock."""
    def affects_regime(event):
        kind = str(event.get("type") or "").strip().casefold()
        detail = str(event.get("detail") or "").strip().casefold()
        return (kind == "goal" or (kind == "card" and detail in ("red card", "second yellow card"))
                or (kind == "var" and ("red card" in detail or detail == "card upgrade")))

    def events(row):
        native = row["events"]
        if not all(isinstance(event, dict) for event in native):
            return None
        return [event for event in native if affects_regime(event)]

    current = events(latest)
    return current is not None and all(
        _same_native_value(row["goals"], latest["goals"]) and _same_native_value(events(row), current)
        for row in earlier
    )


def _without_detail(row):
    invalid = {**row, "detailed_at": None}
    invalid.pop("stats_at", None)
    invalid.pop("_detail_samples", None)
    invalid.pop("_pressure_received_at", None)
    return invalid


class LiveFootballFeed:
    """One instance per credential/provider, shared by the authorized UI sessions.

    One tick owns the network pass; other callers see each completed batch without
    waiting on a provider. Published dictionaries are replaced, never edited in place.
    """

    def __init__(self, *, monotonic=monotonic_clock, retain_detail_history=False, observation_sink=None):
        self._monotonic = monotonic
        self._retain_detail_history = retain_detail_history
        self._observation_sink = observation_sink
        self._writer = Lock()
        self._publication = Lock()
        self._rows = {}
        self._discovered_identities = {}
        self._details_due = {}
        self._discover_due = self._retry_after = None
        self._discovery_valid_until = None  # None until this attempt publishes a result or an error.
        self._discovery_issue = None
        self._detail_issues = {}

    @property
    def unavailable(self):
        """A failed or deferred fetch is not evidence that there are no live games."""
        return self.refresh_issue is not None

    @property
    def refresh_issue(self):
        with self._publication:
            return self._issue()

    def _issue(self):
        issues = {self._discovery_issue, *self._detail_issues.values()}
        return next((issue for issue in LiveRefreshIssue if issue in issues), None)

    def _awaiting_discovery(self, now):
        return not self._rows and (self._discovery_valid_until is None or now >= self._discovery_valid_until)

    def awaiting_discovery(self, now):
        """Only for the immediate loading indicator, before blocking on provider I/O."""
        with self._publication:
            return self._awaiting_discovery(now)

    @contextmanager
    def current_detail(self, number, stamp, fixture):
        """Pin only the final local display, never HTTP, analysis, account or ledger I/O."""
        with self._publication:
            row = self._rows.get(number)
            yield (row is not None and stamp is not None and row["detailed_at"] == stamp
                   and row["fixture"] == fixture)

    def _invalidate(self, ids, issue, *, discovery_retry_at=None):
        rows = self._rows.copy()
        for number in ids:
            if number in rows:
                rows[number] = _without_detail(rows[number])
        with self._publication:
            self._rows = rows
            if discovery_retry_at is not None:
                self._discovery_issue = issue
                self._discovery_valid_until = discovery_retry_at
            else:
                self._detail_issues.update(dict.fromkeys(ids, issue))

    def _eligible(self, ids, now):
        return [i for i in ids if i not in self._details_due or now >= self._details_due[i]]

    def _snapshot(self, now):
        # Rows are replaced, never modified in place. Capture their status before
        # releasing the publication lock; another viewer may publish before rendering.
        with self._publication:
            rows, issue = self._rows, self._issue()
            loading = self._awaiting_discovery(now)
        result = {}
        for number, row in rows.items():
            entry = {key: value for key, value in row.items() if key not in ("_detail_samples", "_pressure_received_at")}
            stamp = entry["detailed_at"]
            if stamp is not None:
                if timedelta(0) <= now - stamp <= MAX_DETAIL_AGE:
                    received = row.get("_pressure_received_at")
                    if received is not None and stamp <= received <= now:
                        samples = tuple((seen, prior) for seen, prior in row.get("_detail_samples", ())
                                        if seen < received and now - seen <= MAX_RECENT_DETAIL_AGE)
                        history = tuple(prior for _, prior in samples)
                        if history:
                            phase_history, inconsistent = _phase_detail_history(samples, row["fixture"], received)
                            entry.update(detail_history=history, pressure_received_at=received,
                                         phase_detail_history=phase_history)
                            if inconsistent:
                                entry["phase_clock_inconsistent"] = True
                else:
                    entry["detailed_at"] = None
            result[number] = entry
        return LiveFeedView(deepcopy(result), None if loading else issue, loading)

    def _discover(self, source, now):
        indexed = _indexed(source.discover())
        rows, identities = {}, {}
        incomplete = False
        for number, row in indexed.items():
            if (row and _phase(row) in LIVE and _sides(row) and _scored(row)
                    and (number not in self._rows or _not_older(row, self._rows[number]["fixture"]))):
                rows[number] = {"fixture": row, "observed_at": now, "detailed_at": None}
                identities[number] = _schedule_identity(row)
                # Discovery can preserve a compatible detail series, but its
                # own scoreboard never becomes a statistics sample.
                samples = self._rows.get(number, {}).get("_detail_samples", ())
                try:
                    if (samples and row["goals"] == samples[-1][1]["goals"]
                            and all(_same_playing_half(row, prior) for _, prior in samples)):
                        rows[number]["_detail_samples"] = samples
                except Exception:
                    pass  # An optional research series cannot invalidate discovery.
            elif not row or _phase(row) not in FINISHED:
                incomplete = True
                if number in self._rows:
                    rows[number] = _without_detail(self._rows[number])
                    identities[number] = self._discovered_identities.get(number)
        with self._publication:
            self._rows = rows
            # Detail rows may replace scoreboard data, never this discovery
            # identity. Even after a field temporarily disappears, retain it.
            self._discovered_identities = identities
            self._discovery_valid_until = now + DISCOVERY_INTERVAL
            self._discovery_issue = LiveRefreshIssue.PARTIAL_DATA if incomplete else None
            self._detail_issues = {i: issue for i, issue in self._detail_issues.items() if i in rows}

    def _details(self, source, ids, now, *, receipt_clock=None):
        response = source.details(ids)
        received = None
        if (self._retain_detail_history or self._observation_sink is not None) and receipt_clock is not None:
            try:
                received = receipt_clock()
            except Exception:
                pass  # Leave all public timestamps and rows on the existing path.
        indexed = _indexed(response)
        rows = self._rows.copy()
        incomplete = set()
        observations = []
        for number in ids:
            old, row = rows[number], indexed.get(number)
            if (row and _sides(row) == _sides(old["fixture"])
                    and _matches_discovery(row, self._discovered_identities.get(number))):
                phase = _phase(row)
                if phase in FINISHED:
                    observations.append(row)
                    del rows[number]
                    continue
                if phase in LIVE and _scored(row) and _not_older(row, old["fixture"]):
                    observations.append(row)
                    arrays = all(isinstance(row.get(k), list) for k in ("events", "statistics"))
                    rows[number] = {"fixture": row, "observed_at": now, "detailed_at": now if arrays else None}
                    if arrays and self._retain_detail_history and received is not None:
                        try:
                            samples = _recent_detail_samples(row, received, old.get("_detail_samples", ()))
                            if samples:
                                rows[number].update(_detail_samples=samples, _pressure_received_at=received)
                        except Exception:
                            pass  # Bad research inputs never hold back a public detail.
                    if not arrays:
                        incomplete.add(number)
                        # A current stats packet may arrive without events. Its counts
                        # can be displayed but must never unlock a model prediction.
                        if isinstance(row.get("statistics"), list) and row["statistics"]:
                            rows[number]["stats_at"] = now
                    continue
            rows[number] = _without_detail(old)
            incomplete.add(number)
        with self._publication:
            self._rows = rows
            for number in ids:
                self._detail_issues.pop(number, None)
            self._detail_issues.update(dict.fromkeys(incomplete, LiveRefreshIssue.PARTIAL_DATA))
        if self._observation_sink is not None and received is not None and observations:
            try:
                self._observation_sink(observations, received_at=received)
            except Exception as error:
                # Don't expose provider payloads or change board availability/cadence.
                logging.getLogger(__name__).warning("Live archive: write_failed (%s)", type(error).__name__)

    def tick(self, source, *, now: datetime, viewer_active=lambda: True):
        return self.tick_view(source, now=now, viewer_active=viewer_active).rows

    def tick_view(self, source, *, now: datetime, viewer_active=lambda: True):
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise ValueError("Live tick requires an aware clock")
        now = now.astimezone(timezone.utc)
        if not viewer_active():
            return LiveFeedView({}, None, True)
        if not self._writer.acquire(blocking=False):
            return self._snapshot(now)
        started = self._monotonic()

        def current():
            return now + timedelta(seconds=self._monotonic() - started)

        try:
            if self._retry_after is not None and now < self._retry_after:
                return self._snapshot(now)
            if self._discover_due is None or now >= self._discover_due:
                self._discover_due = now + DISCOVERY_INTERVAL
                # Even a viewer whose clock was sampled just before expiry must
                # no longer present the previous empty result during this fetch.
                with self._publication:
                    self._discovery_valid_until = None
                try:
                    self._discover(source, now)
                except Exception as error:
                    issue = _refresh_issue(error)
                    if issue == LiveRefreshIssue.JOBS_DEFERRED:
                        # The worker check runs before budget reservation / HTTP.
                        self._discover_due = self._retry_after = now + LOCAL_RECHECK
                    else:
                        self._retry_after = current() + ERROR_BACKOFF
                    self._invalidate(self._rows, issue,
                                     discovery_retry_at=max(self._retry_after, self._discover_due))
                    return self._snapshot(now)
                self._details_due = {i: due for i, due in self._details_due.items() if i in self._rows}
            ids = sorted(self._rows)
            for offset in range(0, len(ids), BATCH_SIZE):
                stamp = current()
                group = self._eligible(ids[offset:offset + BATCH_SIZE], stamp)
                if not group:
                    continue
                if not viewer_active():
                    return LiveFeedView({}, None, True)
                self._details_due.update(dict.fromkeys(group, stamp + DETAIL_INTERVAL))
                try:
                    self._details(source, group, stamp, receipt_clock=current)
                except Exception as error:
                    issue = _refresh_issue(error)
                    self._invalidate(ids[offset:], issue)
                    if issue == LiveRefreshIssue.JOBS_DEFERRED:
                        self._retry_after = stamp + LOCAL_RECHECK
                        # Do not resubmit any earlier, already fetched batch.
                        self._details_due.update(dict.fromkeys(group, self._retry_after))
                    else:
                        self._retry_after = current() + ERROR_BACKOFF
                    break
            return self._snapshot(current()) if viewer_active() else LiveFeedView({}, None, True)
        finally:
            self._writer.release()
