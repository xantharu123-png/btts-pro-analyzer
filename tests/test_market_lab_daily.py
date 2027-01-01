"""Scheduled research: verify model-only inputs, date separation and safe publication."""

import pytest


def test_reference_contains_counts_but_not_prices_provider_payloads_or_rosters():
    from scripts.market_lab import reference
    from test_market_lab import sample

    original = sample()
    for r in original:
        r.update(
            {
                "odds": 1.87,
                "price": 1.23,
                "payload_json": "private",
                "Partie": "latest roster",
            }
        )
    projected = reference.project(original, reference.LINE)
    assert "odds" not in projected[0]
    assert "payload_json" not in projected[0]
    assert "latest roster" not in str(projected)
    assert projected[0]["W"] == "8"
    assert projected[1]["A W/HW/P/HL/L"] == "2/0/0/0/8"


def test_private_reference_verifies_exact_release_before_loading(tmp_path):
    from scripts.market_lab import reference
    import gzip, hashlib

    path = tmp_path / "inputs.gz"
    payload = gzip.compress(b'{"one":1}\n[2]\n')
    expected = hashlib.sha256(payload).hexdigest()
    path.write_bytes(payload)
    assert list(reference.read(path, expected)) == [{"one": 1}, [2]]
    path.write_bytes(payload + b"x")
    with pytest.raises(ValueError):
        list(reference.read(path, expected))
    with pytest.raises(FileExistsError):
        reference.write(path, [True])


def test_archived_control_group_replay_uses_only_counts():
    from scripts.market_lab import reference

    fixture = dict(
        Sport="Tennis",
        Format="Bo3",
        Bezug="H",
        Abschnitt="Match",
        Markt="Sieger",
        Seite="1",
        Linie="",
        Auswahl="Ja",
        Gruppe="Alle",
        n="10",
        Push="0",
        price=1.21,
    )
    raw = [
        dict(fixture, Phase="früh", gewonnen=4, verloren=6),
        dict(fixture, Phase="spät", gewonnen=6, verloren=4),
    ]
    frame = reference.control("tennis", raw)
    assert "price" not in str(frame)
    (result,) = reference.panel_rows([frame])
    assert result["p_A"] == pytest.approx(5 / 12)
    assert result["Anteil_B"] == 0.6


def test_reference_drops_bookmaker_prices_and_non_basketball_fixture_labels():
    from scripts.market_lab import reference

    source = [
        dict(Sport="Basketball", Partie="Paris - Berlin", odds=2.9),
        dict(Sport="Fußball", Partie="A - B", odds=1.3),
    ]
    projected = reference.positions(source)
    assert [p["Partie"] for p in projected] == ["Paris - Berlin", ""]
    assert all("odds" not in p for p in projected)


def test_archive_must_exist_and_is_not_rewritten(tmp_path):
    from scripts.market_lab import receipts
    from test_market_lab import evidence, record
    import sqlite3

    dates = receipts.window("2026-12-30T06:00:00+00:00")
    archive = tmp_path / "evidence.db"
    with pytest.raises(sqlite3.OperationalError):
        receipts.read_archive(archive, dates)
    assert not archive.exists()
    db = evidence()
    record(db, day=5, price=1.2)
    db.commit()
    # Build the synthetic tables in a local temporary file, never copy a production database.
    with sqlite3.connect(archive) as conn:
        conn.executescript("\n".join(db.iterdump()))
    conn.close()
    db.close()
    before = archive.read_bytes()
    data = receipts.read_archive(archive, dates)
    assert data["priced"] == 1 and data["settled"] == 1
    assert archive.read_bytes() == before


def test_frozen_counts_and_later_price_receipts_remain_separate():
    from scripts.market_lab import report
    from test_market_lab import title

    row = dict(title(), Stufe="direkt", direkt=2)
    row["Hauptgrund heute"] = ""
    table, grouped, _ = report.classify([row], [], [])
    assert table[0]["Befund"] == "Direkt"
    assert grouped["Fußball"]["direkt"] == 1


def test_complete_catalogue_precedes_live_quotes_and_frozen_title_never_changes(
    monkeypatch,
):
    from scripts.market_lab import daily, receipts, report
    from test_market_lab import record, evidence, title, sample
    from datetime import UTC, datetime

    at = datetime(2026, 12, 30, 5, tzinfo=UTC)
    board = dict(title(), Stufe="direkt", direkt=2)
    board["Hauptgrund heute"] = ""
    frames = dict(
        positions=sample(),
        titles=[board],
        history=[],
        variants=[],
        splits={},
        crosswalk=[],
    )
    events = []
    check = report.coverage

    def checked(lines, titles):
        events.append("catalogue")
        return check(lines, titles, expected={"Fußball": 1}, packages=1, count=2)

    monkeypatch.setattr(report, "coverage", checked)

    def current(first, price):
        def open_archive(path, dates):
            events.append("archive")
            db = evidence()
            record(db, day=5, price=price)
            return receipts.measure(db, *dates)

        monkeypatch.setattr(receipts, "read_archive", open_archive)
        return daily.analyse(first, {"games": {}}, at, "forecast_evidence.db")

    a = current(frames, 1.19)
    b = current(frames, 1.20)
    assert events == ["catalogue", "archive"] * 2
    assert a["questions"] == b["questions"]
    assert a["questions"][0]["Auswahl"] == "1"
    assert a["receipts"]["priced"] == 0 and b["receipts"]["priced"] == 1
    assert len(a["lines"]) == 2 and len(b["titles"]) == 1
    assert b["receipts"]["overall"]["roi"] == pytest.approx(0.2)


def test_report_handles_full_control_pass_and_rejects_truncated_input(
    tmp_path, monkeypatch
):
    from scripts.market_lab import daily, reference
    from datetime import datetime, UTC
    import gzip, json
    from collections import Counter

    at = datetime(2026, 12, 30, 2, 35, tzinfo=UTC)
    state = tmp_path / "runtime_state"
    state.mkdir()
    target = tmp_path / "runtime_reports"
    seen = []
    monkeypatch.setattr(daily, "CONTROL_COUNTS", Counter({"Handball": 2}))

    def controls(frames):
        assert list(frames) == ["panels"]
        seen.append("early")
        yield {"Sport": "Handball", "p_A": 0.71}
        yield {"Sport": "Handball", "p_A": 0.68}

    monkeypatch.setattr(reference, "panel_rows", controls)

    def analyse(frame, periods, now, path):
        seen.append("late")
        assert path == state / "forecast_evidence.db"
        return dict(
            titles=["title"],
            lines=[1, 2],
            coverage=[{}],
            receipts=dict(settled=2, priced=0),
        )

    monkeypatch.setattr(daily, "analyse", analyse)
    monkeypatch.setattr(daily, "basketball", lambda *a: {"games": {}})
    monkeypatch.setattr(
        daily, "separate_sources", lambda *a: {"handball_season": {"CH": {}}}
    )
    missing = state / daily.INPUT
    expected = reference.write(missing, [{"positions": []}, "panels"])
    monkeypatch.setattr(daily, "PIN", expected)
    result = daily.publish(state, target, at)
    assert result["priced"] == 0 and result["titles"] == 1
    assert seen == ["early", "late"]
    path = target / daily.OUTPUT
    before = path.read_bytes()
    obj = json.loads(gzip.decompress(before))
    assert obj["as_of"] == at.isoformat()
    assert "CH" in obj["independent"]["handball_season"]
    assert len(obj["controls"]) == 2 and obj["catalogue_sha256"] == expected
    monkeypatch.setattr(daily, "CONTROL_COUNTS", Counter({"Handball": 3}))
    with pytest.raises(ValueError):
        daily.publish(state, target, at)
    assert path.read_bytes() == before
    assert seen == ["early", "late", "early"]


def test_existing_basketball_source_required(tmp_path):
    from scripts.market_lab import daily
    from datetime import datetime, UTC

    with pytest.raises(FileNotFoundError):
        daily.basketball(tmp_path, datetime.now(UTC))


def test_only_regular_service_runs_research_after_publication(
    monkeypatch, tmp_path, capsys
):
    import json, sys
    from types import SimpleNamespace
    import wettfinder_automation as app
    from scripts.market_lab import daily

    target = tmp_path / "runtime_state" / "wettfinder_latest.json"
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(app, "STATE_PATH", target)
    monkeypatch.setattr(app, "_scheduled_nhl_reports", lambda *_: None)
    monkeypatch.setattr(app, "refresh_prices_only", lambda **_: {"errors": 0})
    monkeypatch.delenv("BETBOY_HANDBALL_PILOT", raising=False)
    monkeypatch.setenv("INVOCATION_ID", "a" * 32)
    calls = []
    monkeypatch.setattr(app, "monotonic", lambda: 100.0)

    def published(**kwargs):
        calls.append("publish")
        return dict(
            generated_at="2026-12-31T03:00:00Z",
            candidates=[],
            model_candidates=[],
            run_status="completed",
            bookmaker_data_used=False,
            sources={
                "football": dict(
                    status="ok",
                    due_reason="scheduled",
                    context_status="ok",
                    discovery_scope="all",
                )
            },
        )

    def worker(deadline):
        with app._quote_publication_lock(target):
            calls.append(("lab", deadline))
        raise ValueError("internal path not for journal")

    monkeypatch.setattr(app, "run_wettfinder", published)
    monkeypatch.setitem(
        sys.modules,
        "volleyball_daily",
        SimpleNamespace(scheduled_volleyball=lambda: calls.append("volley")),
    )
    monkeypatch.setattr(daily, "scheduled", worker)
    for cmd in (
        ["--force-football"],
        ["--quotes-only"],
        ["--state-path", str(tmp_path / "test.json")],
        ["--state-path", str(target)],
    ):
        monkeypatch.setattr(sys, "argv", ["wettfinder_automation.py", *cmd])
        assert app.main() == 0
    monkeypatch.setattr(sys, "argv", ["wettfinder_automation.py"])
    assert app.main([]) == 0
    monkeypatch.delenv("INVOCATION_ID")
    assert app.main() == 0
    assert not any(type(k) is tuple for k in calls)
    calls.clear()
    capsys.readouterr()
    monkeypatch.setenv("INVOCATION_ID", "b" * 32)
    assert app.main() == 0
    assert calls == ["publish", "volley", ("lab", 100 + 58 * 60)]
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "completed"
    assert summary["market_research"] == dict(
        status="unavailable", error_type="ValueError"
    )


def test_worker_budget_and_environment(monkeypatch, tmp_path):
    import subprocess
    from scripts.market_lab import daily

    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        assert kw["timeout"] == 100
        assert "BETBOY_DUMMY_SECRET" not in kw["env"]
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(daily.time, "monotonic", lambda: 200)
    monkeypatch.setattr(daily, "RUNTIME_STATE_DIR", tmp_path)
    monkeypatch.setattr(daily.shutil, "disk_usage", lambda p: shutil_disk(6))
    monkeypatch.setattr(daily.subprocess, "run", runner)
    monkeypatch.setenv("BETBOY_DUMMY_SECRET", "fake")
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert daily.scheduled(300)["status"] == "not_scheduled"
    monkeypatch.setenv("INVOCATION_ID", "c" * 32)
    assert daily.scheduled(300)["status"] == "missing_reference"
    (tmp_path / daily.INPUT).write_bytes(b"sample")
    assert daily.scheduled(205)["status"] == "skipped_service_deadline"
    monkeypatch.setattr(daily.shutil, "disk_usage", lambda p: shutil_disk(1))
    assert daily.scheduled(300)["status"] == "skipped_disk_low"
    monkeypatch.setattr(daily.shutil, "disk_usage", lambda p: shutil_disk(6))
    assert daily.scheduled(300)["status"] == "timed_out"
    assert len(calls) == 1 and calls[0][-2:] == [
        "scripts.market_lab.daily",
        "--scheduled",
    ]


def shutil_disk(gib):
    from types import SimpleNamespace

    return SimpleNamespace(free=gib * 1024**3)


def test_separate_native_leagues_and_receipts_keep_their_own_windows(
    tmp_path, monkeypatch
):
    from datetime import datetime, UTC
    from scripts.market_lab import daily
    import handball_lines, volleyball_history, nhl_market_review

    at = datetime(2026, 12, 30, 23, 40, tzinfo=UTC)

    def volley(path, first, last, cutoff):
        assert (str(first), str(last), cutoff) == ("2026-11-01", "2026-12-30", at)
        return [
            dict(market=("set_handicap", "away", 1.5), result="win", rendered=False),
            dict(market=("set_handicap", "home", 1.5), result="loss", rendered=True),
        ]

    def handball(directory, as_of):
        assert directory == tmp_path and as_of == at
        return {"DE": {"decided": 3}}

    monkeypatch.setattr(volleyball_history, "performance", volley)
    monkeypatch.setattr(handball_lines, "read_line_comparison", handball)
    monkeypatch.setattr(
        nhl_market_review, "report", lambda *_: {"lines": {"a": {}, "b": {}}}
    )
    result = daily.separate_sources(tmp_path, at)
    assert result["volleyball"]["status"] == "missing"
    assert result["handball_home"]["leagues"]["DE"]["status"] == "missing"
    assert result["nhl"]["status"] == "missing"
    (tmp_path / "volleyball_offers.json").touch()
    (tmp_path / nhl_market_review.DB).touch()
    result = daily.separate_sources(tmp_path, at)
    assert result["handball_season"]["DE"] == {"decided": 3}
    assert set(result["nhl"]["lines"]) == {"a", "b"}
    assert "set_handicap_prices" in result["volleyball"]
    assert result["volleyball"]["markets"]["set_handicap:1.5"] == {
        "offered": {"wins": 1, "decided": 2, "other": 0},
        "shown": {"wins": 0, "decided": 1, "other": 0},
    }
