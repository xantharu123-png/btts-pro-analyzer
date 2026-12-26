"""Observed starting XI changes and workload. Never infer minutes from selection."""

from datetime import datetime, timedelta

from context_models.contracts import require_list, require_number
from context_sources.football import (
    _constant_false_substitute_flags,
    _detail_event,
    _id,
    _lineup_players,
)


def _minutes(detail, team, starters, lineup):
    """Require explicit reported minutes (including explicit zero) for every starter."""
    teams, seen, values = set(), set(), {}
    sides = {_id(detail["teams"][side]["id"], "team") for side in ("home", "away")}
    maximum = 90 if detail["fixture"]["status"]["short"] == "FT" else 120
    for group in require_list(detail.get("players", []), "players"):
        owner = _id(group["team"]["id"], "team")
        if owner not in sides or owner in teams:
            raise ValueError("conflicting team")
        teams.add(owner)
        rows = require_list(group["players"], "team players")
        defaults = _constant_false_substitute_flags(rows, lineup, owner)
        for row in rows:
            player = _id(row["player"]["id"], "player")
            if player in seen or (
                player in lineup and lineup[player]["team_id"] != owner
            ):
                raise ValueError("conflicting player")
            seen.add(player)
            if owner != team or player not in starters:
                continue
            (stats,) = require_list(row["statistics"], "single-match statistics")
            game = stats["games"]
            sub = game.get("substitute")
            if sub is not None and (
                type(sub) is not bool
                or (
                    player in lineup
                    and not defaults
                    and sub == lineup[player]["started"]
                )
            ):
                raise ValueError("conflicting substitute flag")
            values[player] = require_number(
                game["minutes"], "minutes", minimum=0, maximum=maximum
            )
    return sum(values[player] for player in starters)


def roster_features(team_id: int, recent: list[dict], current: dict | None) -> dict:
    """Caller supplies as-of receipts, latest first, from the prior seven days.

    Rotation is the number of replacements between adjacent known starting XIs,
    not a prediction that a player will be rested. Missing matches are not skipped.
    """
    out = dict.fromkeys(("minutes", "changes", "previous_changes"))
    if not recent:
        return out
    try:
        team = _id(team_id, "team")
        start, last, seen = None, None, set()
        lineups, elevens = [], []
        for index, detail in enumerate([current, *recent]):
            if not index and detail is None:
                elevens.append(set())
                continue
            event = _detail_event(detail)
            at = datetime.fromisoformat(event["scheduled_start"])
            if not index:
                start = at
                if detail["fixture"]["status"]["short"] != "NS":
                    return out
            elif event["status"] != "completed" or (
                start and start - at > timedelta(days=7)
            ):
                return out
            if (
                team not in (event["home_id"], event["away_id"])
                or event["event_key"] in seen
                or (last and at >= last)
            ):
                return out
            last = at
            seen.add(event["event_key"])
            lineup = _lineup_players(detail, event)
            lineups.append(lineup)
            elevens.append(
                {
                    p
                    for p, data in lineup.items()
                    if data["team_id"] == team and data["started"]
                }
            )
        for key, a, b in zip(("changes", "previous_changes"), elevens, elevens[1:]):
            if a and b:
                out[key] = len(a - b)
        if elevens[0]:
            out["minutes"] = (
                sum(
                    _minutes(game, team, elevens[0], lineup)
                    for game, lineup in zip(recent, lineups[1:], strict=True)
                )
                / 11
            )
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        # A bad appearance record never overwrites independently verified lineups.
        pass
    return out
