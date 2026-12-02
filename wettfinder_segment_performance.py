"""Read-only sample breakdown of the first archived public Wettfinder cards."""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing
import math
from pathlib import Path
import sqlite3

from consumer_tip_history import read_tip_publications
from consumer_tip_performance import WETTFINDER_SURFACES, _rescheduled_event_starts, build_consumer_tip_performance_report
from selection_performance import _forecast, _utc


def _summary(rows):
    states = Counter(row["status"] for row in rows)
    n = states["WIN"] + states["LOSS"]
    hits = states["WIN"]
    rate = hits/n if n else None
    interval = None
    if n:
        z = 1.959963984540054
        divisor = 1 + z*z/n
        middle = (rate + z*z/(2*n))/divisor
        spread = z*math.sqrt(rate*(1-rate)/n + z*z/(4*n*n))/divisor
        interval = [max(0.0, middle-spread), min(1.0, middle+spread)]
    return dict(n=len(rows), decided=n, hits=hits, losses=states["LOSS"], pending=states["UNRESOLVED"],
                voids=states["VOID"], unmatched=states["UNMATCHED"], hit_rate=rate,
                mean_probability=(math.fsum(row["probability"] for row in rows if row["status"] in {"WIN", "LOSS"})/n
                                  if n else None), wilson95=interval)


def _label(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _bet_type(sport, key):
    if sport == "football":
        from challenge_engine import market_spec_for_projection
        spec = market_spec_for_projection(key)
        if spec is not None:
            return spec.kind
    return "match_winner" if key == "H2H" else key


def _publication_tips(path, forecast_db, rows, *, report, cutoff):
    """Metadata is keyed by the exact accepted publication plus the archived tip ID."""
    limits = _utc(report["window_start_utc"]), _utc(report["window_end_exclusive_utc"])
    starts = _rescheduled_event_starts(forecast_db, cutoff)
    related = {event for event, clocks in starts.items() if any(limits[0] <= start < limits[1] for start in clocks)}
    needed = defaultdict(set)
    for row in rows:
        needed[row["surface"]].add((row["publication_id"], row["tip_id"]))
    result = {}
    for surface, identities in needed.items():
        for published in read_tip_publications(path, until=cutoff, surface=surface,
                event_window_start=limits[0], event_window_end=limits[1], related_event_keys=related):
            for tip in published["tips"]:
                identity = published["publication_id"], tip["tip_id"]
                if identity in identities:
                    result[identity] = tip
    return result


def _forecast_competition(db, row, tip):
    if db is None or not row["forecast_id"]:
        return None
    raw = db.execute("SELECT * FROM forecast_rows WHERE forecast_id=?", (row["forecast_id"],)).fetchone()
    if raw is None:
        return None
    run = db.execute("SELECT * FROM forecast_runs WHERE run_id=?", (raw["run_id"],)).fetchone()
    if run is None:
        return None
    try:
        saved = _forecast(dict(raw), dict(run))
        if any(saved[name] != row[name] for name in ("event_key", "sport", "market_key", "selection",
                                                      "model_version", "probability")):
            return None
        if (_utc(saved["starts_at"]) != _utc(tip["starts_at"])
                or _utc(saved["recorded_at"]) > _utc(row["first_observed_at"])):
            return None
        return _label(saved["quote_identity"].get("competition"))
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


def _football_league(db, tip, cutoff):
    if db is None:
        return None
    from football_form_comparison import _clock, _verify_stored_row
    fixture = tip.get("fixture_id")
    home, away = tip.get("home_team_id", tip.get("home_id")), tip.get("away_team_id", tip.get("away_id"))
    if (any(type(value) is not int or not 0 < value < 2**63 for value in (fixture, home, away))
            or home == away or tip["event_key"] != f"football:{fixture}"
            or any(alias in tip and tip[alias] != side for alias, side in (("home_id", home), ("away_id", away)))):
        return None
    pairs = db.execute("SELECT * FROM form_pairs WHERE fixture_id=? AND kickoff=? AND recorded_at<=? LIMIT 33",
                       (fixture, _clock(tip["starts_at"]), _clock(cutoff))).fetchall()
    if len(pairs) > 32:
        return None
    league_ids = set()
    for pair in pairs:
        try:
            _verify_stored_row(pair)
        except (ValueError, TypeError, KeyError, OverflowError):
            return None
        if pair[2:4] != (home, away):
            return None
        league_ids.add(pair[1])
    return next(iter(league_ids)) if len(league_ids) == 1 else None


def _league_label(league_id):
    from league_catalog import ALTERNATIVE_MARKET_LEAGUES
    return ALTERNATIVE_MARKET_LEAGUES.get(league_id) or f"API-Football Liga {league_id}"


def _open_forecast(path):
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def _open_pairs(stack, path):
    if path is None:
        return None
    from football_form_comparison import _check_schema, _open, _path
    from runtime_paths import RuntimeArtifactTrustError
    try:
        trusted = _path(path)
        if trusted is not None:
            db = stack.enter_context(closing(_open(trusted, "ro", timeout=.5)))
            db.execute("BEGIN")
            _check_schema(db)
            return db
    except (RuntimeArtifactTrustError, OSError, ValueError, sqlite3.Error):
        return None
    return None


def build_segment_performance(history_db, forecast_db, *, from_day, through_day, as_of=None, football_pairs_db=None):
    """Use the exact first public lead receipt, not later charts or the model pool."""
    report = build_consumer_tip_performance_report(history_db, forecast_db, from_day=from_day, through_day=through_day,
        as_of=as_of, surface=WETTFINDER_SURFACES[0])
    first = report["matchday"]["first_main_card"]["rows"]
    rows = [dict(row) for row in first if row["tip_id"] is not None]
    cutoff = _utc(report["as_of"])
    archive = _publication_tips(history_db, forecast_db, rows, report=report, cutoff=cutoff) if rows else {}
    sports, leagues, bet_types, game_titles = (defaultdict(list) for _ in range(4))
    path = Path(forecast_db)
    with ExitStack() as stack:
        forecasts = stack.enter_context(closing(_open_forecast(path))) if path.is_file() and rows else None
        pairs = _open_pairs(stack, football_pairs_db) if rows else None
        for row in rows:
            sport = row["sport"]
            market = row["market_key"]
            tip = archive.get((row["publication_id"], row["tip_id"]))
            source, competition, league_id, game_title = "not_archived", None, None, None
            if tip is not None and all(tip[name] == row[name] for name in
                    ("event_key", "sport", "market_key", "selection", "model_version", "probability")):
                league_id = _football_league(pairs, tip, cutoff) if sport == "football" else None
                if sport == "esports":
                    # The E-sport producer's competition field is the game
                    # (e.g. CS2), not the tournament or league of this match.
                    game_title = _label(tip.get("competition")) or _forecast_competition(forecasts, row, tip)
                else:
                    competition = _label(tip.get("competition"))
                if competition is not None:
                    source = "publication"
                elif league_id is not None:
                    competition, source = _league_label(league_id), "football_form_comparison"
            row.update(competition=competition, competition_source=source, league_id=league_id,
                       bet_type=_bet_type(sport, market), game_title=game_title)
            sports[sport].append(row)
            leagues[sport, competition, league_id].append(row)
            bet_types[sport, row["bet_type"]].append(row)
            if game_title is not None:
                game_titles[game_title].append(row)
    return dict(schema_version="wettfinder-first-lead-segments-v1", surface=report["surface_filter"],
        from_day=report["from_day"], through_day=report["through_day"], as_of=report["as_of"],
        summary=_summary(rows), without_lead_receipt=len(first)-len(rows),
        unknown_competition=sum(row["competition"] is None for row in rows),
        competition_source_counts=dict(Counter(row["competition_source"] for row in rows)),
        by_sport=[dict(sport=sport, **_summary(group)) for sport, group in sorted(sports.items())],
        by_league=[dict(sport=sport, competition=label, league_id=league, **_summary(group))
                   for (sport, label, league), group in sorted(leagues.items(),
                       key=lambda item: (item[0][0], item[0][1] or "", item[0][2] or 0))],
        by_bet_type=[dict(sport=sport, bet_type=market, **_summary(group))
                     for (sport, market), group in sorted(bet_types.items())],
        by_game_title=[dict(game_title=title, **_summary(group)) for title, group in sorted(game_titles.items())],
        rows=rows,
        limitations=["Only exact first public lead receipts. Missing leads are separately counted, not reconstructed.",
                     "League is unknown without a matching archive or bound comparison receipt.",
                     "Rate, mean model probability, and descriptive Wilson 95% use settled win/loss only.",
                     "No claim of independent games, real placements, profitability, or future betting advantage."])
