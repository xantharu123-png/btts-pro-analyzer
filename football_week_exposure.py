"""Compact as-of index of archived, explicit player minutes. No provider access."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import groupby

from context_models.contracts import canonical_timestamp, digest
from context_models.football import (
    _appearance_payload,
    _collection_key,
    _is_empty_collection,
    _native_causal_roster_row,
    _native_identity,
)
from context_observations import _SELECT, _decode_receipt
from context_sources.football import _collection_digest

DAY = timedelta(days=1)


def _validate(kickoff, cutoff, *ids):
    if any(type(i) is not int or i <= 0 for i in ids):
        raise ValueError("expected positive native IDs")
    if any(
        not isinstance(t, datetime) or t.utcoffset() is None for t in (kickoff, cutoff)
    ):
        raise ValueError("exposure clocks must be timezone-aware")


@dataclass(slots=True)
class _Revision:
    received: datetime
    kickoff: datetime
    league: int
    teams: dict[int, dict[int, tuple[bool | None, float | None]]]
    conflicts: set[tuple[int | None, int, datetime]]


def _revision(records):
    """An incomplete or ambiguous new team collection cannot revive an older one."""
    first = records[0]
    event = first["event_key"]
    received = datetime.fromisoformat(first["observed_at"])
    kickoff = datetime.fromisoformat(first["payload"]["scheduled_start"])
    league = int(first["competition"])
    if not _native_identity(event, "football") or league <= 0:
        raise ValueError("invalid exposure identity")
    groups = defaultdict(list)
    members = set()
    players = set()
    conflict = False
    for row in records:
        row["evidence_class"] = "prospective"
        if not _native_causal_roster_row(row, first["observed_at"]):
            raise ValueError("non-causal exposure")
        owner = _collection_key(row)[-1]
        data = row["payload"]
        when = datetime.fromisoformat(data["scheduled_start"])
        revision = digest(
            {"event_key": event, "scheduled_start": data["scheduled_start"]}
        )
        if (
            row["competition"] != str(league)
            or row["format"] != "90min"
            or row["schedule_revision"] != revision
            or when != kickoff
            or when >= received
        ):
            conflict = True
        team = int(owner.split(":")[-1])
        groups[owner].append(row)
        if not _is_empty_collection(row):
            _appearance_payload(row, cutoff=received)
            if row["subject_id"] in players:
                conflict = True
            players.add(row["subject_id"])
        members.update(
            (int(p.split(":")[-1]), team, when) for p in data["reported_player_ids"]
        )
        if not data["reported_player_ids"]:
            members.add((None, team, when))
    teams = {}
    for owner, rows in groups.items():
        payloads = [r["payload"] for r in rows if not _is_empty_collection(r)]
        ids = sorted(p["player_id"] for p in payloads)
        collection = _collection_digest(
            event, first["schedule_revision"], "appearance", owner, payloads
        )
        if any(
            r["payload"]["collection_hash"] != collection
            or r["payload"]["reported_player_ids"] != ids
            for r in rows
        ):
            conflict = True
        teams[int(owner.split(":")[-1])] = {
            int(p["player_id"].split(":")[-1]): (p["started"], p["minutes"])
            for p in payloads
        }
    if conflict or len(teams) != 2:
        return _Revision(received, kickoff, league, {}, members)
    return _Revision(received, kickoff, league, teams, set())


class Exposure:
    def __init__(self):
        self.revisions = defaultdict(list)
        self.by_player = defaultdict(set)
        self.by_team = defaultdict(set)

    def _at(self, fixture_id, cutoff):
        for rev in reversed(self.revisions.get(fixture_id, ())):
            if rev.received <= cutoff:
                return rev

    def team(self, fixture_id, kickoff, league_id, team_id, cutoff):
        _validate(kickoff, cutoff, fixture_id, league_id, team_id)
        return self.bound_team(fixture_id, kickoff, league_id, team_id, cutoff) or {}

    def bound_team(self, fixture_id, kickoff, league_id, team_id, cutoff):
        """Only None means no observation; an empty object vetoes stale evidence."""
        if any(type(i) is not int or i <= 0 for i in (fixture_id, league_id, team_id)):
            return {}
        _validate(kickoff, cutoff)
        rev = self._at(fixture_id, cutoff)
        if rev is None:
            return None
        if rev.kickoff == kickoff and rev.league == league_id:
            return rev.teams.get(team_id, {}).copy()
        return {}

    def other_minutes(
        self,
        player_id,
        team_id,
        kickoff,
        cutoff,
        *,
        weighted=False,
        exclude_club_games=None,
    ):
        """Additional observed workload only. Zero does not prove the player rested."""
        _validate(kickoff, cutoff, player_id, team_id)
        kickoff = kickoff.astimezone(timezone.utc)
        if cutoff > kickoff:
            raise ValueError("post-kickoff workload cutoff")
        total = 0.0
        lower = kickoff - 7 * DAY
        games = set(self.by_player.get(player_id, ()))
        if exclude_club_games is not None:
            games.update(self.by_team.get(team_id, ()))
        for fid in sorted(games):
            rev = self._at(fid, cutoff)
            if rev is None:
                continue
            own = exclude_club_games is not None and fid not in exclude_club_games
            if any(
                (own if tid == team_id else pid == player_id)
                and lower <= when < kickoff
                for pid, tid, when in rev.conflicts
            ):
                return None
            if lower <= rev.kickoff < kickoff:
                for owner, players in rev.teams.items():
                    if owner == team_id:
                        if not own:
                            continue
                        if player_id not in players:
                            return None
                    elif player_id not in players:
                        continue
                    minutes = players[player_id][1]
                    if minutes is None:
                        return None
                    if weighted:
                        minutes /= 1 + (kickoff - rev.kickoff) / DAY
                    total += minutes
        return total


def load_exposure(db, start, end):
    """Stream whole receipts; retain only the decision-relevant fields per revision."""
    index = Exposure()
    sql = (
        _SELECT
        + """ WHERE r.event_key >= 'api-football:football:'
        AND r.event_key < 'api-football:football;' AND r.kind='appearance'
        AND r.source='api-football' AND r.observed_at >= ? AND r.observed_at < ?
        ORDER BY r.event_key, r.observed_at"""
    )
    rows = db.execute(sql, (canonical_timestamp(start), canonical_timestamp(end)))
    _add_rows(index, rows)
    return index


def _add_rows(index, rows):
    for (key, _), group in groupby(rows, key=lambda r: (r[2], r[3])):
        rev = _revision([_decode_receipt(row) for row in group])
        fid = int(key.split(":")[-1])
        index.revisions[fid].append(rev)
        for tid, team in rev.teams.items():
            index.by_team[tid].add(fid)
            for pid in team:
                index.by_player[pid].add(fid)
        for pid, tid, _ in rev.conflicts:
            index.by_team[tid].add(fid)
            if pid is not None:
                index.by_player[pid].add(fid)


def load_recent_exposure(path, start, end, event_ids):
    """All recent receipts plus the full earlier revisions of selected games.

    Freeze event keys and the append-only high-water mark together. No payload
    is validated while a DB reader is held and each event stays in one batch.
    """
    from context_models.dataset import _reader

    _validate(start, end, *event_ids)
    if start > end:
        raise ValueError("invalid exposure window")
    first, stop = canonical_timestamp(start), canonical_timestamp(end)
    history = {f"api-football:football:{fid}" for fid in event_ids}
    with _reader(path) as db:
        identity = db._verified_reader_identity
        limit = db.execute("SELECT max(rowid) FROM context_observations").fetchone()[0]
        if limit is None:
            return Exposure()
        # The partial player index is created only on the first player write.
        # Both variants discover keys using a covering index, not content BLOBs.
        player_index = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='context_football_player_games'"
        ).fetchone()
        scope = (
            "context_football_player_games WHERE source='api-football' AND kind='appearance' AND"
            if player_index
            else "context_event_receipts WHERE"
        )
        keys = db.execute(
            f"""SELECT DISTINCT event_key FROM context_observations INDEXED BY {scope}
            observed_at >= ? AND observed_at < ?
            AND event_key >= 'api-football:football:'
            AND event_key < 'api-football:football;'""",
            (first, stop),
        )
        recent = {key for (key,) in keys} - history

    index = Exposure()
    for events, lower in ((sorted(history), None), (sorted(recent), first)):
        for pos in range(0, len(events), 64):
            batch = events[pos : pos + 64]
            marks = ",".join("?" for _ in batch)
            sql = (
                _SELECT
                + f" WHERE r.event_key IN ({marks}) AND r.rowid <= ?"
                + " AND r.source='api-football' AND r.kind='appearance'"
                + " AND r.observed_at < ?"
                + (" AND r.observed_at >= ?" if lower else "")
                + " ORDER BY r.event_key, r.observed_at"
            )
            params = (*batch, limit, stop, lower) if lower else (*batch, limit, stop)
            with _reader(path) as db:
                if db._verified_reader_identity != identity:
                    raise ValueError("exposure store changed during read")
                rows = db.execute(sql, params).fetchall()
            _add_rows(index, rows)
    return index
