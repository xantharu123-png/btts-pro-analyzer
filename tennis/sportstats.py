"""Private, opt-in daily singles scoreboards. Never query odds or alias ESPN IDs."""
from datetime import date, datetime, timedelta, timezone
import json
import re
import time
from zoneinfo import ZoneInfo

import requests

from tennis.data_loader import normalize_player_name

PROVIDER = "SportStatsAPI"
_URL = "https://api.sportstatsapi.com/api/v1/tennis/matches"
_LOCAL = ZoneInfo("Europe/Zurich")


class Unavailable(Exception):
    """Only safe, fixed diagnostics may cross the provider boundary."""


def _name(value):
    if not isinstance(value, str) or not 0 < len(value) <= 180 or not value.isprintable():
        raise Unavailable("invalid text")
    return value.strip()


def _identifier(row, numeric_key, prefix):
    if "code" in row:
        value = row["code"]
        if not isinstance(value, str) or not re.fullmatch(prefix + r"[a-z0-9]{1,18}", value):
            raise Unavailable("invalid code")
        return value
    value = row.get(numeric_key)
    if type(value) is not int or not 0 < value < 2**63:
        raise Unavailable("invalid ID")
    return value


def _player(row):
    if not isinstance(row, dict):
        raise Unavailable("invalid competitor")
    name = _name(row.get("name"))
    if not normalize_player_name(name) or name.casefold() in {"tbd", "unknown", "qualifier"}:
        raise Unavailable("unknown player")
    return _identifier(row, "id", "p"), name


def validated_players(value):
    if (type(value) is not list or len(value) != 2 or value[0] == value[1]
            or any(type(item) is not str or not re.fullmatch(r"p[a-z0-9]{1,18}|[1-9][0-9]{0,18}", item)
                   for item in value)):
        raise ValueError("invalid SportStatsAPI player identity")
    return value


def utc_start(value):
    if isinstance(value, str) and len(value) <= 40:
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.utcoffset() is not None:
                return stamp.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
    return None


def _parse(rows, day, tour, *, results, surface_parser, received):
    output = []
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or str(row.get("sport")).lower() != "tennis"
                or str(row.get("tour")).upper() != tour
                or str(row.get("discipline")).lower() != "singles"):
            raise Unavailable("unexpected competition")
        status = str(row.get("status")).casefold()
        if status not in {"ns", "set 1", "set 2", "set 3", "set 4", "set 5",
                          "finished", "retired", "cancelled"}:
            raise Unavailable("unknown match status")
        if status != ("finished" if results else "ns"):
            continue
        if row.get("status_code") not in (None, "final" if results else "scheduled"):
            raise Unavailable("conflicting status")
        start = utc_start(row.get("start_at"))
        if start is None:
            raise Unavailable("invalid start")
        if start.astimezone(_LOCAL).date() != day:
            continue
        match_id = str(_identifier(row, "match_id", "m"))
        a, b = row.get("competitor1"), row.get("competitor2")
        aid, name_a = _player(a)
        bid, name_b = _player(b)
        if (match_id in seen or aid == bid
                or normalize_player_name(name_a) == normalize_player_name(name_b)):
            raise Unavailable("ambiguous match")
        seen.add(match_id)
        match = dict(player_a=name_a, player_b=name_b, provider_event_id=match_id,
                     sportstats_players_v1=[str(aid), str(bid)],
                     scheduled_start_utc=start.isoformat(timespec="seconds").replace("+00:00", "Z"),
                     tour=tour, fixture_source=PROVIDER, match_date=day.isoformat())
        if results:
            x, y = a.get("sets_won"), b.get("sets_won")
            if (start > received or type(x) is not int or type(y) is not int
                    or not 0 <= min(x, y) < max(x, y) or max(x, y) not in (2, 3)
                    or (tour == "WTA" and max(x, y) != 2)
                    or a.get("winner") is not (x > y) or b.get("winner") is not (y > x)):
                raise Unavailable("invalid terminal score")
            match.update(termination="normal", winner=name_a if x > y else name_b,
                         winner_sets=max(x, y), loser_sets=min(x, y), result_observed_at=received)
        else:
            surface, indoor = surface_parser(row.get("surface"))
            tournament = _name(row.get("category_name"))
            stage = str(row.get("stage")).lower()
            if not tournament or surface is None or stage not in {"main", "qualification"}:
                raise Unavailable("missing court or tournament")
            match.update(tournament=tournament, surface=surface, indoor=indoor,
                         qualifying=stage == "qualification")
        output.append(match)
    return output


class Scoreboards:
    def __init__(self, key):
        self._key = key
        self._remaining = 12
        self._requests = []

    def read(self, day, tour, *, results, surface_parser, clock):
        if self._remaining <= 0:
            raise Unavailable("daily batch deferred")
        target = date.fromisoformat(day)
        params = {"tour": tour.lower(), "discipline": "singles", "limit": 100,
                  "date_from": (target - timedelta(days=1)).isoformat(), "date_to": day,
                  "status": "Finished" if results else "NS"}
        if len(self._requests) >= 5:
            pause = self._requests[-5] + 61 - time.monotonic()
            if pause > 0:
                time.sleep(pause)
        self._requests.append(time.monotonic())
        self._remaining -= 1
        try:
            with requests.get(_URL, headers={"Authorization": "Bearer " + self._key},
                              params=params, stream=True, timeout=15, allow_redirects=False) as response:
                if response.status_code != 200:
                    if response.status_code in (401, 403, 429):
                        self._remaining = 0
                    raise Unavailable(f"HTTP {response.status_code}")
                data = bytearray()
                for chunk in response.iter_content(16384):
                    if len(data) + len(chunk) > 1024 * 1024:
                        raise Unavailable("response too large")
                    data.extend(chunk)
                payload = json.loads(data)
        except (requests.RequestException, ValueError, RecursionError):
            raise Unavailable("unreadable response") from None
        if (not isinstance(payload, dict) or payload.get("success") is not True
                or not isinstance(meta := payload.get("meta"), dict) or meta.get("warnings")
                or meta.get("has_more") is not False
                or not isinstance(rows := payload.get("data"), list) or len(rows) > 100):
            raise Unavailable("invalid or incomplete schedule")
        return _parse(rows, target, tour, results=results, surface_parser=surface_parser, received=clock())
