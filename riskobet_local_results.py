"""Bind already verified API-Football FT scores to frozen RisikoBet fixtures."""

from contextlib import closing
import sqlite3

from football_form_comparison import _check_schema, _clock, _open, _path, _verify_stored_row
from selection_performance import _forecast, _utc


def _bound_score(pairs, forecasts, fixture, start, label, now):
    # Any reschedule, ambiguous role, or conflicting revision needs the native adapter.
    records = pairs.execute(
        "SELECT * FROM form_pairs WHERE fixture_id=? LIMIT 2", (fixture,)
    ).fetchall()
    if len(records) != 1:
        return None
    pair, = records
    _verify_stored_row(pair)
    if pair[4] != _clock(start) or not pair[17] or _utc(pair[17]) > now:
        return None
    event = f"football:{fixture}"
    # Check all archived identities; labels without their ordered IDs are not proof.
    rows = forecasts.execute(
        "SELECT * FROM forecast_rows WHERE event_key=? LIMIT 129", (event,)
    ).fetchall()
    if not 1 <= len(rows) <= 128:
        return None
    runs = {}
    for row in rows:
        run_id = row["run_id"]
        if run_id not in runs:
            runs[run_id] = forecasts.execute(
                "SELECT * FROM forecast_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        if not runs[run_id]:
            return None
        saved = _forecast(dict(row), dict(runs[run_id]))
        q = saved["quote_identity"]
        if (saved["native_event"] != ("football", "api-football", str(fixture))
                or q.get("fixture_id") != fixture or _utc(saved["starts_at"]) != start
                or any(type(q.get(k)) is not int for k in ("home_id", "away_id"))
                or (q["home_id"], q["away_id"]) != pair[2:4]
                or not all(isinstance(q.get(k), str) and q[k].strip() for k in ("home_team", "away_team"))
                or f"{q['home_team']} vs {q['away_team']}" != label):
            return None
    return pair[15], pair[16], _utc(pair[17])


def verified_football_finals(directory, fixtures, now):
    """No file creation, provider or result inference. Bad evidence stays unbound."""
    if not fixtures:
        return {}, 0
    forms = _path(directory / "football_form_comparison.db")
    history = _path(directory / "forecast_evidence.db")
    if not forms or not history:
        return {}, 0
    results, invalid = {}, 0
    with closing(_open(forms, "ro")) as pairs, closing(_open(history, "ro")) as forecasts:
        forecasts.row_factory = sqlite3.Row
        pairs.execute("BEGIN")
        forecasts.execute("BEGIN")
        _check_schema(pairs)
        for fixture, (start, label) in fixtures.items():
            try:
                score = _bound_score(pairs, forecasts, fixture, start, label, now)
            except (KeyError, TypeError, ValueError, OverflowError):
                invalid += 1
                continue
            if score:
                results[fixture] = score
    return results, invalid
