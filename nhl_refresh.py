"""Refresh only pending native NHL pairs from an already received schedule.

No transport, odds, new fixture discovery or historical forecast edits here.
"""
from collections import defaultdict
from datetime import timedelta
from types import SimpleNamespace

from riskobet_candidates import adapt_ice_hockey_research
from scanners.completed_history import (
    SEARCH_TIMEZONE, CompletedHistoryStore, _native_result_retractions, parse_nhl_results, utc_time,
)
from team_sport_forecasts import SOURCE, team_sport_forecast_rows, valid_research_row


def _games(pages, now):
    latest = {}
    for seen, payload in pages:
        if not seen < now or not isinstance(payload, dict) or not isinstance(payload.get("gameWeek"), list):
            continue
        for day in payload["gameWeek"]:
            if not isinstance(day, dict) or not isinstance(day.get("games"), list):
                continue
            for game in day["games"]:
                if not isinstance(game, dict) or type(game.get("id")) is not int or game["id"] <= 0:
                    continue
                key = str(game["id"])
                prior = latest.get(key)
                if prior is None or seen > prior[0]:
                    latest[key] = (seen, game)
                elif prior[0] == seen and game != prior[1]:
                    latest[key] = (seen, None)
    return {k: v for k, v in latest.items() if v[1] is not None}


def _remember(games, path):
    """Use receipt clocks, never a guessed final time or the regular history cache key."""
    batches = defaultdict(list)
    for seen, game in games.values():
        if game.get("gameState") in {"OFF", "FINAL"}:
            start = utc_time(game.get("startTimeUTC"))
            outcome = game.get("gameOutcome")
            if (not start or start >= seen or game.get("gameScheduleState", "OK") != "OK"
                    or not isinstance(outcome, dict) or outcome.get("lastPeriodType") not in {"REG", "OT", "SO"}
                    or game.get("gameType") not in (2, 3)
                    or any(not isinstance(team, dict) or type(team.get("id")) is not int or team["id"] <= 0
                           for team in (game.get("homeTeam"), game.get("awayTeam")))):
                continue
        batches[seen].append(game)
    for seen, batch in sorted(batches.items()):
        page = {"gameWeek": [{"games": batch}]}
        results = parse_nhl_results(page) + _native_result_retractions("NHL", page)
        if results:
            store = CompletedHistoryStore(path, clock=lambda: seen)
            store.record("NHL", "incidental-results", results)


def _target(row, seen, game, now):
    start = utc_time(game.get("startTimeUTC"))
    if (game.get("gameState") not in ("FUT", "PRE")
            or game.get("gameScheduleState", "OK") != "OK"
            or game.get("gameType") not in (2, 3)
            or not start or start <= now or start != utc_time(row["scheduled_start"])
            # Equal to the previous cutoff is new: history is strictly older
            # than its model clock. _games requires seen < this decision.
            or seen < utc_time(row["modeled_at"])):
        return None
    for key, side in (("homeTeam", "competitor_a"), ("awayTeam", "competitor_b")):
        team = game.get(key)
        if (not isinstance(team, dict) or type(team.get("id")) is not int
                or str(team["id"]) != row[side+"_id"] or team.get("abbrev") != row[side]):
            return None
    return dict(provider="NHL", provider_event_id=row["provider_event_id"], competition="NHL",
                sport="ice_hockey", status="upcoming", start_time=start.isoformat(),
                home_team=row["competitor_a"], away_team=row["competitor_b"],
                home_team_id=row["competitor_a_id"], away_team_id=row["competitor_b_id"],
                game_type=game["gameType"], season=game.get("season"),
                neutral_site=game.get("neutralSite") is True, source_observed_at=seen.isoformat())


def update(rows, pages, path, *, now, comparison=None, revised_rows=None):
    """Replace both mutable catalogue rows together, not archived receipts."""
    games = _games(pages, now)
    if not games or not path.is_file():
        return 0
    _remember(games, path)
    pairs = defaultdict(list)
    for index, row in enumerate(rows):
        if row.get("source") == SOURCE and row.get("fixture_source") == "NHL":
            pairs[row.get("provider_event_id")].append(index)
    day = now.astimezone(SEARCH_TIMEZONE).date()
    store = CompletedHistoryStore(path, clock=lambda: now)
    revisions = store.read(("NHL",), day - timedelta(days=365), day, as_of=now, include_retracted=True)
    history = [r for r in revisions if r["status"] == "completed"]
    observe = None
    if comparison is not None:
        from nhl_comparison import recorder
        observe = recorder(path.with_name("context_models.db"), comparison)
    changes = {}
    for event_id, indices in pairs.items():
        if event_id not in games or len(indices) != 2:
            continue
        a, b = (rows[i] for i in indices)
        if (not all(valid_research_row(r) for r in (a, b))
                or a["team_sport_snapshot"] != b["team_sport_snapshot"] or a["selection"] == b["selection"]):
            continue
        event = _target(a, *games[event_id], now)
        if event is None:
            continue
        teams = {a["competitor_a_id"], a["competitor_b_id"]}
        cutoff = utc_time(a["modeled_at"])
        # A withdrawn result triggers a fresh fit, but is never a training sample.
        changed = [r for r in revisions if cutoff <= utc_time(r["result_observed_at"]) < now
                   and r["game_type"] == event["game_type"]
                   and teams.intersection((r["home_team_id"], r["away_team_id"]))]
        if not changed:
            continue
        result = adapt_ice_hockey_research(event, history, modeled_at=now, original_capture=observe)
        new = result.snapshot.team_sport_forecast
        old = a["team_sport_snapshot"]["team_sport_forecast"]
        withdrawn = sum(r["status"] == "retracted" for r in changed)
        if (new is None or new.training_games + withdrawn < old["training_games"]
                or new.model_input_hash == old["model_input_hash"]):
            continue
        revised = team_sport_forecast_rows(SimpleNamespace(snapshots=(result.snapshot,)), now=now,
            target_date=result.snapshot.starts_at.astimezone(SEARCH_TIMEZONE).date())
        if len(revised) == 2:
            by_side = {r["selection"]: r for r in revised}
            for index in indices:
                changes[index] = dict(by_side[rows[index]["selection"]], status="MODEL_SELECTION")
    for index, row in changes.items():
        rows[index] = row
    if revised_rows is not None:
        # Freeze just the new pairs before price attachment mutates catalogue rows.
        revised_rows.extend(dict(row) for row in changes.values())
    return len(changes) // 2
