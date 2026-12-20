"""Read-only, pregame sporting context. No price, model or selection inputs."""
from dataclasses import dataclass
from datetime import date, datetime
import re
from zoneinfo import ZoneInfo

from forecast_analysis import _clock, _mapping, read_football_analysis


_ZURICH = ZoneInfo("Europe/Zurich")
_PHASES = {
    "Final": "Finale", "Semi-finals": "Halbfinale", "Quarter-finals": "Viertelfinale",
    "Round of 16": "Achtelfinale", "Play-offs": "Play-offs", "Playoffs": "Play-offs",
    "Relegation Round": "Abstiegsrunde", "Championship Round": "Meisterrunde",
}


def _phase(stage):
    if not isinstance(stage, str):
        return None
    match = re.fullmatch(r"(Regular Season|Group Stage|League Stage) - ([1-9][0-9]?)", stage)
    if match:
        prefix = {"Regular Season": "", "Group Stage": "Gruppenphase · ",
                  "League Stage": "Ligaphase · "}[match[1]]
        return f"{prefix}{match[2]}. Spieltag"
    return _PHASES.get(stage)


def _regular(stage):
    return isinstance(stage, str) and bool(re.fullmatch(r"Regular Season - ([1-9]|[12][0-9]|3[0-4])", stage))


def _season(instant):
    return instant.year - (instant.month < 7)


def _bundesliga(history, season, recent):
    """One cell per ordered home/away pair. Unknown games remain available to win."""
    from challenge_15k import _history_team_identity

    cutoff = _clock(recent["as_of"])
    seen, results, teams, appearances = set(), {}, set(), set()
    latest = None
    for row in history:
        raw = _mapping(row)
        league, game = _mapping(raw.get("league")), _mapping(raw.get("fixture"))
        key = game.get("id")
        # A second revision can invalidate a result even if it changed season or league.
        if type(key) is int and key:
            if key == recent["fixture_id"] or key in seen:
                return None
            seen.add(key)
        if league.get("season") != season or league.get("id") != 78:
            continue
        at = _clock(game.get("date"))
        status = _mapping(game.get("status")).get("short")
        csv = raw.get("challenge_source") == "football-data-results-only"
        pair = [_mapping(_mapping(raw.get("teams")).get(side)) for side in ("home", "away")]
        if not all(_history_team_identity(team, raw.get("challenge_source")) for team in pair):
            return None
        home, away = (team["id"] for team in pair)
        h, a = (_mapping(raw.get("goals")).get(side) for side in ("home", "away"))
        if (type(league["season"]) is not int or type(league["id"]) is not int
                or type(key) is not int or not key
                or at is None or at >= cutoff or _season(at) != season
                or not (status == "FT" or csv and key < 0 and status is None)
                or "round" in league and not _regular(league["round"])
                or home == away or (home, away) in results
                or (home, at) in appearances or (away, at) in appearances
                or any(type(n) is not int or not 0 <= n <= 30 for n in (h, a))):
            return None
        appearances.update(((home, at), (away, at)))
        latest = at if latest is None else max(at, latest)
        teams.update((home, away))
        results[home, away] = "H" if h > a else "A" if a > h else "D"
    if (len(teams) != 18 or not {recent["home_id"], recent["away_id"]} <= teams
            or (recent["home_id"], recent["away_id"]) in results):
        return None
    order = sorted(teams)
    return {"teams": order, "latest": latest.isoformat(),
            "results": ["".join(results.get((home, away), "-") for away in order) for home in order]}


def football_stakes_projection(fixture, history, recent):
    """Optional bounded v2 extension of the existing exact-bound per-fixture projection."""
    league = _mapping(fixture.get("league"))
    number, season, stage = league.get("id"), league.get("season"), league.get("round")
    if (type(number) is not int or number <= 0 or type(season) is not int or not 1900 <= season <= 2100
            or not _phase(stage) or _clock(recent["as_of"]) >= _clock(recent["scheduled_start"])
            or _mapping(_mapping(fixture.get("fixture")).get("status")).get("short") != "NS"):
        return None
    table = None
    if (number == 78 and _regular(stage) and recent["model_scope"] == "same_competition"
            and _season(_clock(recent["scheduled_start"])) == season):
        table = _bundesliga(history, season, recent)
    return {"league_id": number, "season": season, "round": stage, "table": table}


def valid_football_stakes(recent):
    facts = recent["stakes"]
    start, cutoff = _clock(recent["scheduled_start"]), _clock(recent["as_of"])
    if (type(facts) is not dict or facts.keys() != {"league_id", "season", "round", "table"}
            or type(facts["league_id"]) is not int or facts["league_id"] <= 0
            or type(facts["season"]) is not int or not 1900 <= facts["season"] <= 2100
            or not _phase(facts["round"]) or start is None or cutoff is None or cutoff >= start):
        return False
    table = facts["table"]
    if table is None:
        return True
    if (facts["league_id"] != 78 or not _regular(facts["round"]) or recent["model_scope"] != "same_competition"
            or _season(start) != facts["season"] or type(table) is not dict
            or table.keys() != {"latest", "teams", "results"}):
        return False
    latest, teams, grid = _clock(table["latest"]), table["teams"], table["results"]
    return (latest is not None and _season(latest) == facts["season"] and latest < cutoff
            and type(teams) is list and len(teams) == 18 and all(type(t) is int and t for t in teams)
            and teams == sorted(set(teams)) and recent["home_id"] in teams and recent["away_id"] in teams
            and type(grid) is list and len(grid) == 18
            and all(isinstance(row, str) and re.fullmatch("[HAD-]{18}", row) and row[i] == "-"
                    for i, row in enumerate(grid))
            and grid[teams.index(recent["home_id"])][teams.index(recent["away_id"])] == "-")


def _title(recent, signal):
    """Check the compact grid against both independently readable form lists first."""
    context = recent["stakes"]
    table = context["table"]
    grid = table["results"]
    index = {team: i for i, team in enumerate(table["teams"])}
    latest = _clock(table["latest"])
    for side in ("home", "away"):
        team = recent[side + "_id"]
        for result in recent[side]:
            at = _clock(result["played_at"])
            if _season(at) != context["season"]:
                continue
            opponent = result["opponent_id"]
            if at > latest or opponent not in index:
                return None
            home, away = team, opponent
            h, a = result["scored"], result["conceded"]
            if result["venue"] == "away":
                home, away, h, a = opponent, team, a, h
            expected = "H" if h > a else "A" if a > h else "D"
            if grid[index[home]][index[away]] != expected:
                return None
    points, ceiling = {}, {}
    for i, team in enumerate(table["teams"]):
        home, away = grid[i], "".join(row[i] for row in grid)
        played = 36 - home.count("-") - away.count("-")  # diagonal is never a fixture
        points[team] = 3 * (home.count("H") + away.count("A")) + home.count("D") + away.count("D")
        ceiling[team] = points[team] + 3 * (34 - played)
    for team, name in ((signal.home_team_id, signal.home_team), (signal.away_team_id, signal.away_team)):
        limit = max(score for other, score in ceiling.items() if other != team)
        if points[team] > limit:
            return (f"{name} ist nach den erfassten Ergebnissen rechnerisch Meister "
                    f"({points[team]} Punkte, Verfolger höchstens {limit}).")
    return None


def _duel(forms, previous_ids, cutoff):
    """Present a single observed result in today's order, not a lifetime H2H record."""
    if len(forms) != 2 or forms[0].team == forms[1].team:
        return None
    scores = {}
    for i, form in enumerate(forms):
        for row in form.results:
            if not row.score:
                continue
            if previous_ids:
                if not previous_ids[1-i] or row.opponent_id != previous_ids[1-i]:
                    continue
                played = _clock(row.date)
                if played is None or played >= cutoff:
                    continue
                stamp = played.astimezone(_ZURICH).strftime("%d.%m.%Y")
            else:
                # Tennis records have no player IDs. Require reciprocal named results,
                # the same kind of date and the same score from both perspectives.
                if row.opponent != forms[1-i].team:
                    continue
                played = date.fromisoformat(row.date)
                if played >= cutoff.date():
                    continue
                stamp = f"{row.competition} {played:%d.%m.%Y}"
            score = row.score if not i else ":".join(reversed(row.score.split(":")))
            scores.setdefault(played, set()).add((i, stamp, score))
    if not scores:
        return None
    latest = scores[max(scores)]
    if not previous_ids and len({i for i, _, _ in latest}) != 2:
        return None
    details = {(stamp, score) for _, stamp, score in latest}
    if len(details) != 1:
        return None
    stamp, score = details.pop()
    return f"Direktes Duell ({stamp}): {forms[0].team} {score} {forms[1].team}"


def signal_stakes(signal, compact, *, now, supported):
    """Only loader-approved data with an observation clock before the event."""
    start = _clock(signal.scheduled_start)
    modeled = _clock(signal.modeled_at)
    if start is None or modeled is None or not modeled <= now < start:
        return ()
    facts = []
    ids = None
    if signal.sport in ("Fußball", "Fussball", "football"):
        from ev_signal_sources import row_competition

        evidence = read_football_analysis(vars(signal), now=now)
        recent = evidence["basis"].get("customer_recent_results", {}) if evidence else {}
        context = recent.get("stakes")
        if context and signal.competition and signal.competition == row_competition(context):
            facts.append(_phase(context["round"]))
            if context["table"] and (title := _title(recent, signal)):
                facts.append(title)
        ids = signal.home_team_id, signal.away_team_id
        checks = evidence["context"] if evidence else {}
        injuries = checks.get("injuries", {})
        if not checks.get("conflicting") and (injuries.get("home_missing") or injuries.get("away_missing")):
            for fact in compact.facts:
                if fact.label == "Ausfälle" and not fact.warning:
                    facts.append(f"Gemeldete Ausfälle: {fact.value}")
    elif not supported:
        return ()
    elif signal.sport in ("E-Sport", "esports"):
        best_of = _mapping(signal.context_evidence).get("series_type")
        if type(best_of) is int and best_of in (1, 3, 5):
            needed = best_of // 2 + 1
            return (f"Best of {best_of} · {needed} {'Sieg' if needed == 1 else 'Siege'} zum Seriengewinn",)
    elif signal.sport in ("Basketball", "Eishockey", "ice_hockey"):
        ids = signal.competitor_a_id, signal.competitor_b_id
    if ids or signal.sport == "Tennis":
        if line := _duel(compact.forms, ids, modeled):
            facts.append(line)
    return tuple(facts)


def handball_stakes(pick, results):
    """Validated same-league study archive, with the schedule's observation clock."""
    _, _, left, right, _ = pick.fixture
    matches = {}
    for day, at, game_id, home, away, h, a in results:
        if pick.event_id.endswith(f":{game_id}") or at >= pick.starts_at:
            return ()
        if {home, away} == {left, right}:
            if day in matches:
                return ()
            matches[day] = f"{h}:{a}" if home == left else f"{a}:{h}"
    if not matches:
        return ()
    day = max(matches)
    return (f"Direktes Duell ({day:%d.%m.%Y}): {pick.home} {matches[day]} {pick.away}",)


def _follow(team, opponent, at):
    return f"Weiterer Termin für {team}: {at.astimezone(_ZURICH):%d.%m. %H:%M} gegen {opponent}"


@dataclass(frozen=True)
class _Schedule:
    event: str | int
    at: datetime
    ids: tuple
    names: tuple

    def identified(self):
        return (self.at is not None and all((type(i) is int and i > 0)
                or (isinstance(i, str) and i.strip() and i != "0") for i in (*self.ids, self.event))
                and self.ids[0] != self.ids[1] and self.names[0] != self.names[1]
                and all(isinstance(n, str) and n.strip() for n in self.names))


def _further(target, schedules):
    """Only the observed schedule subset: never claim rest days or a full calendar."""
    if not target.identified():
        return ()
    events = {}
    for game in schedules:
        if not game.identified():
            continue
        if game.event in events and events[game.event] != game:
            return ()  # conflicting schedule revisions
        events[game.event] = game
    if events.get(target.event) != target:
        return ()
    lines = []
    for team, name in zip(target.ids, target.names):
        later = [g for g in events.values() if team in g.ids and g.at > target.at]
        if not later:
            continue
        nearest = min(later, key=lambda g: g.at)
        side = nearest.ids.index(team)
        if nearest.names[side] == name and sum(g.at == nearest.at for g in later) == 1:
            lines.append(_follow(name, nearest.names[1-side], nearest.at))
    return tuple(lines)


def schedule_stakes(card, cards):
    """Cards already admitted to the same pregame view; never join by names alone."""
    def schedule(item):
        return _Schedule(item.fixture_id or item.provider_event_id, _clock(item.scheduled_start),
                         (item.home_team_id or item.competitor_a_id, item.away_team_id or item.competitor_b_id),
                         (item.display_home_name or item.home_team or item.competitor_a,
                          item.display_away_name or item.away_team or item.competitor_b))

    if card.sport == "Volleyball" or not (card.fixture_source or card.fixture_id):
        return ()
    return _further(schedule(card), (schedule(other) for other in cards if other.sport == card.sport
                    and other.fixture_source == card.fixture_source))


def cricket_stakes(item, items, *, now, scanned_at):
    """Manual schedule only. CricketData provides no IDs for joining teams."""
    def schedule(row):
        return _Schedule(row.get("match_id"), _clock(row.get("start_time")),
                         (row.get("team1_id"), row.get("team2_id")), (row.get("team1"), row.get("team2")))

    source, observed = item.get("source"), _clock(scanned_at)
    target = schedule(item)
    if (source not in ("Cricbuzz", "CricketData") or item.get("status") != "upcoming"
            or observed is None or target.at is None or not observed <= now < target.at):
        return ()
    kind = str(item.get("format")).upper()
    lines = (f"Format: {kind}",) if kind in {"T20", "T20I", "ODI", "TEST"} else ()
    if source == "Cricbuzz":
        lines += _further(target, (schedule(row) for row in items if row.get("source") == source
                                  and row.get("status") == "upcoming"))
    return lines


def volleyball_stakes(selection):
    """A validated VolleyballCard contains prior matches, not a playoff series score."""
    game, fit = selection.game, selection.forecast
    if selection.observed_at >= game.kickoff or fit.latest_day >= game.day:
        return ()
    phase = _phase(game.week)
    if game.week and re.fullmatch(r"[1-9][0-9]?", game.week):
        phase = f"{game.week}. Spieltag"
    facts = [phase] if phase else []
    if fit.h2h_home_wins + fit.h2h_away_wins:
        facts.append(f"Direkte Duelle (365 Tage): {game.home_name} "
                     f"{fit.h2h_home_wins}:{fit.h2h_away_wins} {game.away_name} nach Siegen")
    for team, name, following in ((game.home_id, game.home_name, selection.next_home),
                                  (game.away_id, game.away_name, selection.next_away)):
        if (following and following.status == "NS" and following.game_id != game.game_id
                and following.league_id == game.league_id and following.season == game.season
                and following.kickoff > game.kickoff and team in (following.home_id, following.away_id)):
            opponent = following.away_name if team == following.home_id else following.home_name
            facts.append(_follow(name, opponent, following.kickoff))
    return tuple(facts)
