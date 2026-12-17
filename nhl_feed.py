"""Limited scheduled intake for already modelled games. No discovery or public writes."""
from collections import Counter, defaultdict
from concurrent.futures import Future
import csv
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import io
import json
import re
from threading import Thread
from time import monotonic

import requests

from config_loader import load_puckapi_key
from context_observations import append_bounded_observation_batch
from context_sources.nhl_nightly import URL as NIGHTLY_URL, parse_bulletin as _nightly_rows
from context_sources.nhl_reports import COUNTS, EAST, ESPN, GOALIE, INJURY, NIGHTLY, PLAYERWON, PlayerWONError, receipts
from nhl_personnel import _strict
from scanners.completed_history import CompletedHistoryStore, utc_time
from team_sport_forecasts import SOURCE, valid_research_row

FETCH_SECONDS = 15


def _now():
    return datetime.now(timezone.utc)


def _post(url, params, headers, deadline, *, notice=False):
    if monotonic() >= deadline:
        raise TimeoutError
    response = requests.post(url, json=params, headers=headers, timeout=(3, 5),
                                  allow_redirects=False, stream=True)
    try:
        if (response.status_code != (202 if notice else 200)
                or response.url != url or response.history):
            raise ValueError("provider response")
        if notice:
            return None
        data = bytearray()
        for part in response.iter_content(chunk_size=16384):
            if len(data)+len(part) > 524288 or monotonic() >= deadline:
                raise ValueError("provider response bound")
            data.extend(part)
        return json.loads(data, object_pairs_hook=_strict)
    finally:
        response.close()


def _board(day, deadline):
    # Public stateless Streamable HTTP connector. Only the named read-only
    # operation is called; free text and tool instructions are never consumed.
    url = "https://nhlfantasydata.com/mcp"
    headers = {"Accept": "application/json, text/event-stream"}
    version = "2025-06-18"

    def call(number, method, params):
        payload = dict(jsonrpc="2.0", id=number, method=method, params=params)
        reply = _post(url, payload, headers, deadline)
        if (reply["jsonrpc"] != "2.0" or reply["id"] != number or "error" in reply
                or reply["result"].get("isError", False) is not False):
            raise ValueError("provider protocol")
        return reply["result"]

    hello = call(1, "initialize", dict(protocolVersion=version, capabilities={},
                                     clientInfo=dict(name="BetBoy", version="1")))
    if hello["protocolVersion"] != version or "tools" not in hello["capabilities"]:
        raise ValueError("unsupported connector")
    headers["MCP-Protocol-Version"] = version
    _post(url, dict(jsonrpc="2.0", method="notifications/initialized"), headers, deadline, notice=True)
    return call(2, "tools/call", dict(name="get_starting_goalies", arguments={"date": day}))["structuredContent"]


def _public_report(source, deadline):
    url = NIGHTLY_URL if source == NIGHTLY else "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries"
    response = requests.get(url, timeout=(3, 5), allow_redirects=False, stream=True)
    try:
        if response.status_code != 200:
            raise PlayerWONError(f"http_{int(response.status_code)}")
        if response.history or response.url != url:
            raise PlayerWONError("redirect")
        # HTTP metadata dates the response, not the onset of an injury.
        stamp = utc_time(parsedate_to_datetime(response.headers["Date"]))
        age = int(response.headers.get("Age", "0"))
        if not stamp or stamp > _now() or not 0 <= age < 10800:
            raise PlayerWONError("report_clock")
        stamp = min(stamp, _now()-timedelta(seconds=age))
        data = bytearray()
        for part in response.iter_content(chunk_size=16384):
            if monotonic() >= deadline or len(data)+len(part) > 2097152:
                raise PlayerWONError("response_bound")
            data.extend(part)
        if source == NIGHTLY:
            if (response.headers.get("Content-Type", "").split(";")[0].lower() != "text/html"
                    or _now()-stamp >= timedelta(hours=3)):
                raise PlayerWONError("report_envelope")
            report = _nightly_rows(data.decode("utf-8-sig"), _now())
            if report["issued"] > stamp:
                raise PlayerWONError("report_clock")
            return report
        return {"issued": stamp, "data": json.loads(data, object_pairs_hook=_strict)}
    finally:
        response.close()


def _availability(day, deadline):
    date = datetime.fromisoformat(day)
    year = date.year - (date.month < 9)
    url = "https://www.playerwon.ca/data/nhl/availability/"
    params = dict(dataset="players", season=f"{year}{year+1}", start=day, end=day,
                  capture_type="live", download="csv")
    response = requests.get(url, params=params, timeout=(3, 5), allow_redirects=False, stream=True)
    try:
        if response.status_code != 200:
            raise PlayerWONError(f"http_{int(response.status_code)}")
        if response.history or response.url.split("?")[0] != url:
            raise PlayerWONError("redirect")
        data = bytearray()
        for part in response.iter_content(chunk_size=16384):
            if monotonic() >= deadline:
                raise PlayerWONError("deadline")
            if len(data)+len(part) > 524288:
                raise PlayerWONError("response_size")
            data.extend(part)
        return _player_rows(data.decode("utf-8-sig"))
    finally:
        response.close()


def _player_rows(body):
    required = {"game_id", "season", "game_date", "team_id", "captured_at", "capture_type",
                "eligible_pregame", "review_required", "player_id", "player_id_resolved", "reported_category"}
    if not body.strip():
        raise PlayerWONError("empty_response")
    if body.lstrip().startswith(("<", "{", "[")):
        raise PlayerWONError("not_csv")
    reader = csv.DictReader(io.StringIO(body, newline=""), strict=True)
    fields = [k.strip() for k in reader.fieldnames or ()]
    if len(set(fields)) != len(fields) or not required.issubset(fields):
        raise PlayerWONError("csv_header")
    reader.fieldnames = fields
    people = []
    for person in reader:
        if len(people) >= 1500:
            raise PlayerWONError("row_limit")
        game = (person.get("game_id") or "").strip()
        if not re.fullmatch(r"[0-9]{10}", game):
            raise PlayerWONError("csv_game_id")
        # A damaged row with a known game invalidates that game, not the whole day.
        # Never skip it silently: this could turn an unknown absence into a zero.
        if None in person or None in person.values():
            people.append({"game_id": game, None: None})
        else:
            people.append({field: person[field].strip() for field in required})
    return people


def _fetch(source, day, key, deadline):
    """Bound total I/O, including slow responses that never hit a socket timeout."""
    limit = min(deadline, monotonic()+FETCH_SECONDS)
    answer = Future()

    def read():
        # No storage or publication in this worker. The short-lived service
        # never waits for a timed-out reader on exit or accepts its result.
        try:
            if source == GOALIE:
                answer.set_result((_board(day, limit), None))
            elif source == PLAYERWON:
                answer.set_result((None, _availability(day, limit)))
            elif source in COUNTS:
                answer.set_result((None, _public_report(source, limit)))
            else:
                report = _post("https://mcp.puckapi.com/v1/get_injuries", {"date": day},
                               {"x-api-key": key}, limit)["data"]
                answer.set_result((None, report))
        except Exception as exc:
            answer.set_exception(exc)

    Thread(target=read, daemon=True).start()
    return answer.result(timeout=max(0, limit-monotonic()))


def _slate(root, now):
    # One ET date per invocation. Restrict to paired domestic NHL snapshots.
    data = json.loads((root/"wettfinder_latest.json").read_bytes())
    pairs = defaultdict(list)
    for r in data["model_candidates"]:
        if r.get("source") == SOURCE and r.get("fixture_source") == "NHL":
            pairs[r.get("provider_event_id")].append(r)
    selected = []
    for game, pair in pairs.items():
        if (len(pair) != 2 or not re.fullmatch(r"20\d\d0[23]\d{4}", game or "")
                or not all(valid_research_row(row) for row in pair)):
            continue
        a, b = pair
        when = utc_time(a["scheduled_start"])
        if (a["team_sport_snapshot"] == b["team_sport_snapshot"] and a["selection"] != b["selection"]
                and utc_time(a["modeled_at"]) <= now < when <= now+timedelta(hours=24)
                and all(re.fullmatch("[A-Z]{2,3}", a[k]) for k in ("competitor_a", "competitor_b"))):
            selected.append(a)
    if not selected:
        return [], None
    day = min(utc_time(r["scheduled_start"]) for r in selected).astimezone(EAST).date()
    return [r for r in selected if utc_time(r["scheduled_start"]).astimezone(EAST).date() == day], day


def scheduled(root, deadline):
    """Service entry after publication. Match receipts to the original hash."""
    from nhl_trial_log import reconsider

    result = dict(keepers=0, listed=0, issues={}, received={}, recorded=0)
    now = _now()
    rows, date = _slate(root, now)
    if not rows or monotonic()+12 >= deadline:
        return dict(result, status="no_due_games" if not rows else "deadline")
    day = date.isoformat()
    store = CompletedHistoryStore(root/"sports_completed_history.db", clock=_now)
    path = root/"context_models.db"
    changes = set()
    credential = load_puckapi_key()
    injury_source = INJURY if credential else PLAYERWON
    if not credential and store.last_failure(PLAYERWON) in {"http_401", "http_403"}:
        injury_source = NIGHTLY if store.last_failure(ESPN) in {"http_401", "http_403"} else ESPN
    # Both existing pools need their last slot on the last regular 3h tick
    # before the earliest game or budget reset. No extra call or retry.
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    first = min(utc_time(r["scheduled_start"]) for r in rows)
    protect_last = date < now.date() or min(first, midnight) - now > timedelta(hours=3, minutes=15)
    for source in (injury_source, GOALIE):
        key = None
        if monotonic()+10 >= deadline:
            result["issues"][source] = "deadline"
            continue
        if source == injury_source:
            local = now.astimezone(EAST)
            if local.date() != date or (local.hour < 12 if source != INJURY else now.hour < 10):
                continue
            key = credential
            ttl, maximum = (timedelta(hours=2) if source != INJURY else timedelta(days=1)), 2
            if source != INJURY and protect_last:
                maximum = 1
        else:
            ttl, maximum = timedelta(hours=2), 7 if protect_last else 8
        budget = PLAYERWON if source in COUNTS else source
        if not store.reserve(source, day, ttl=ttl, daily_limit=maximum, budget_provider=budget):
            continue
        error = None
        try:
            board, report = _fetch(source, day, key, deadline)
            rejected = Counter()
            batch = receipts(rows, board, report, _now(), injury_source=injury_source, rejections=rejected)
            if rejected:
                result[source+"_rejections"] = dict(sorted(rejected.items()))
            if not batch:
                if source in (PLAYERWON, *COUNTS):
                    raise PlayerWONError(rejected.most_common(1)[0][0] if rejected else "no_pregame_games")
                raise ValueError("no matching reports")
            append_bounded_observation_batch(path, batch, max_new_payload_bytes=131072)
            result["received"][source] = len(batch)
            for r, _ in batch:
                values = r["payload"]["values"]
                if source == GOALIE:
                    result["keepers"] += sum(v is not None for v in values)
                elif source in COUNTS:
                    result["listed"] += sum(values)
                else:
                    result["listed"] += sum(len(v) for v in values)
                if source == injury_source or any(values):
                    changes.add(int(r["event_key"].split(":")[-1]))
        except Exception as exc:
            error = str(exc) if isinstance(exc, PlayerWONError) else type(exc).__name__
            result["issues"][source] = error
        store.record(source, day, (), error=error)

    for row in sorted(rows, key=lambda r: r["scheduled_start"]):
        game = int(row["provider_event_id"])
        if game not in changes:
            continue
        if monotonic()+30 >= deadline:
            result["issues"]["replay"] = "deadline"
            break
        try:
            status = reconsider(root, game, _now(), context_path=path)
            result["recorded"] += status["recorded"]
            if "recorded_v4" in status:
                result["recorded_v4"] = result.get("recorded_v4", 0)+status["recorded_v4"]
            if status.get("reason") == "new_team_result":
                result["awaiting_team_refresh"] = result.get("awaiting_team_refresh", 0)+1
            elif "facts" not in status:
                result["unmatched"] = result.get("unmatched", 0)+1
        except Exception as exc:
            result["issues"]["replay"] = type(exc).__name__
    return result
