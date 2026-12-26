"""Read the regular football schedule without invoking any Shadow or provider code."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from league_catalog import LEAGUE_BY_ID


_SHADOW_DB = Path(__file__).resolve().with_name("shadow_clv.db")
_ZURICH = ZoneInfo("Europe/Zurich")
_MAX_FIXTURES = 2500


@dataclass(frozen=True)
class ScheduledFixture:
    fixture_id: int
    kickoff: datetime
    league_id: int
    # Shadow validates the provider team IDs but only persists the two names.
    home_id: int | None = None
    away_id: int | None = None
    home_team: str = ""
    away_team: str = ""


def scheduled_fixtures(now: datetime, *, db_path: Path | None = None) -> tuple[ScheduledFixture, ...]:
    """Today's and yesterday's Swiss matchdays, even for games without a model."""
    if now.utcoffset() is None:
        raise ValueError("schedule requires an aware clock")
    today = now.astimezone(_ZURICH).date()
    path = _SHADOW_DB if db_path is None else Path(db_path).resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        rows = db.execute(
            """SELECT fixture_id, league_id, home_team, away_team, kickoff, zurich_date
               FROM shadow_fixtures WHERE zurich_date IN (?, ?) LIMIT ?""",
            (today.isoformat(), (today - timedelta(days=1)).isoformat(), _MAX_FIXTURES + 1),
        ).fetchall()
    if len(rows) > _MAX_FIXTURES:
        raise sqlite3.DataError("unexpectedly large football schedule")

    fixtures = []
    for fixture_id, league_id, home, away, stamp, day in rows:
        if (type(fixture_id) is not int or fixture_id <= 0
                or type(league_id) is not int or league_id not in LEAGUE_BY_ID
                or not all(isinstance(team, str) and team.strip() for team in (home, away))
                or home.strip() == away.strip()):
            continue
        try:
            kickoff = datetime.fromisoformat(stamp)
            if kickoff.utcoffset() is None or kickoff.astimezone(_ZURICH).date().isoformat() != day:
                continue
            kickoff = kickoff.astimezone(timezone.utc)
        except (ValueError, TypeError, OverflowError):
            continue
        fixtures.append(ScheduledFixture(fixture_id, kickoff, league_id,
                                         home_team=home.strip(), away_team=away.strip()))
    return tuple(sorted(fixtures, key=lambda item: (item.kickoff, item.fixture_id)))
