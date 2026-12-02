import json

from scripts.quote_free_performance_report import main


def test_handball_cli_passes_runtime_archive_and_date_window(monkeypatch, tmp_path, capsys):
    import handball_display_history

    def report(history_db, *, directory, from_day, through_day, as_of):
        assert history_db == tmp_path / "consumer_tips.db" and directory == tmp_path
        assert (from_day, through_day) == ("2026-12-01", "2026-12-02")
        assert as_of.isoformat() == "2026-12-03T04:00:00+01:00"
        return {"shown": 1}

    monkeypatch.setattr(handball_display_history, "build_handball_display_performance", report)
    assert main(["handball", "--runtime-dir", str(tmp_path), "--from-day", "2026-12-01",
                 "--through-day", "2026-12-02", "--as-of", "2026-12-03T04:00:00+01:00"]) == 0
    assert json.loads(capsys.readouterr().out) == {"shown": 1}
