from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

import consumer_tip_history as archive
from handball_display_history import (
    DISPLAY_SURFACE, build_handball_display_performance, record_handball_display,
)


NOW = datetime(2030, 12, 2, 12, tzinfo=timezone.utc)
DAY = "2030-12-02"
START = NOW + timedelta(hours=4)
OBSERVED = NOW + timedelta(hours=8)


def selection(game=410, **overrides):
    start = overrides.pop("starts_at", START)
    return SimpleNamespace(**{
        "event_id": f"DE:39:2030:{game}", "starts_at": start,
        "expires_at": start,
        "decided_at": NOW - timedelta(hours=1),
        "fixture": (39, 2030, 1, 2, start.isoformat()),
        "home": "Heim", "away": "Gast", "side": "home", "probability": .65,
        **overrides,
    })


def test_every_offered_page_is_independent_of_actual_render(tmp_path, monkeypatch):
    from handball_display_history import record_handball_offers
    monkeypatch.setattr(archive, "_now", lambda: NOW)
    db = tmp_path / "consumer_tips.db"
    picks = [selection(i) for i in range(1, 23)] + [selection(33, starts_at=START + timedelta(days=1))]
    assert record_handball_offers(picks, as_of=NOW, db_path=db)["recorded_tips"] == 22
    assert record_handball_offers(picks, as_of=NOW, db_path=db)["recorded_tips"] == 0
    record_handball_display(picks[:1], as_of=NOW, db_path=db)
    args = dict(from_day=DAY, through_day=DAY, directory=tmp_path, as_of=OBSERVED)
    shown = build_handball_display_performance(**args)
    available = build_handball_display_performance(**args, offered=True)
    assert shown["displayed"] == 1 and available["offered"] == available["unresolved"] == 22
    assert "displayed" not in available and "shown_at" not in available["rows"][0]


def test_keeps_first_visible_exact_event_once_and_excludes_tomorrow(tmp_path, monkeypatch):
    db = tmp_path / "consumer_tips.db"
    monkeypatch.setattr(archive, "_now", lambda: NOW)
    shown = selection()
    tomorrow = selection(411, starts_at=START + timedelta(days=1))
    invalid = selection(412, fixture=(38, 2030, 1, 2, START.isoformat()))
    result = record_handball_display([shown, tomorrow, invalid], as_of=NOW, db_path=db)
    assert result["recorded_tips"] == 1
    monkeypatch.setattr(archive, "_now", lambda: NOW + timedelta(minutes=5))
    assert record_handball_display(
        [selection(probability=.70)], as_of=NOW + timedelta(minutes=5), db_path=db,
    )["recorded_tips"] == 0
    pub, = archive.read_tip_publications(db, surface=DISPLAY_SURFACE)
    tip, = pub["tips"]
    assert tip["event_key"] == "handball:DE:39:2030:410"
    assert tip["probability"] == .65 and tip["quote"] == {"status": "missing"}
    assert archive.read_tip_publications(db) == []  # not counted twice in generic reports


def test_no_rendered_rows_and_late_render_do_not_create_archive(tmp_path, monkeypatch):
    db = tmp_path / "consumer_tips.db"
    monkeypatch.setattr(archive, "_now", lambda: START)
    assert record_handball_display([], as_of=NOW, db_path=db)["recorded_tips"] == 0
    assert record_handball_display([selection()], as_of=START, db_path=db)["recorded_tips"] == 0
    assert not db.exists()


@pytest.mark.parametrize("defect", [
    None, "confirmed_loss", "moved", "wrong_team", "wrong_probability", "not_yet_observed", "mismatched_final",
    "late_decision", "conflicting_final", "missing_final",
])
def test_results_require_exact_visible_model_and_native_final(tmp_path, monkeypatch, defect):
    db = tmp_path / "consumer_tips.db"
    monkeypatch.setattr(archive, "_now", lambda: NOW)
    pick = selection()
    assert record_handball_display([pick], as_of=NOW, db_path=db)["recorded_tips"] == 1
    fixture = list(pick.fixture)
    start = (START + timedelta(hours=1)).isoformat() if defect == "moved" else START.isoformat()
    fixture[4] = start
    if defect == "wrong_team":
        fixture[3] = 5
    model = {"fixture": fixture, "decided_at": (NOW if defect == "late_decision" else pick.decided_at).isoformat(),
             "p": {"home": .60 if defect == "wrong_probability" else .65,
                   "draw": .10, "away": .30 if defect == "wrong_probability" else .25},
             "result": "away" if defect == "confirmed_loss" else "home"}
    final = [410, start, 1, 2, 25, 30 if defect in ("mismatched_final", "confirmed_loss") else 24]
    games = [] if defect == "missing_final" else [final]
    if defect == "conflicting_final":
        games.append([410, start, 1, 2, 24, 25])
    state = {
        "forecasts": {"410": model, "999": {"result": "home"}},
        "study_input": {"version": 1, "observed_at": (
            NOW + timedelta(days=1) if defect == "not_yet_observed" else OBSERVED).isoformat(), "games": games},
    }
    (tmp_path / "handball_pilot_2030.json").write_text(json.dumps(state), encoding="utf-8")
    before = db.read_bytes()
    result = build_handball_display_performance(db, directory=tmp_path, from_day=DAY, through_day=DAY, as_of=OBSERVED)
    assert result["displayed"] == 1 and result["wins"] == int(defect is None)
    assert result["losses"] == int(defect == "confirmed_loss")
    assert result["unresolved"] == int(defect not in (None, "confirmed_loss"))
    assert result["hit_rate"] == ({"confirmed_loss": 0, None: 1}.get(defect))
    assert db.read_bytes() == before
