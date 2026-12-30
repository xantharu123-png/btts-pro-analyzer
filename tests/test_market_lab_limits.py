"""Non-releasable evidence must never become bets or a counted return."""

import pytest

from scripts.market_lab import limits


def row(kind="bedingt", **kwargs):
    return dict(
        {
            "Sport": "Tennis",
            "Titel": "Match",
            "Partie": "A–B",
            "Paket": "p",
            "Quelle": "q1",
            "ID": "T",
            "Auswahl": "1",
            "Status": kind,
            "Zählbare Fälle": "10",
            "W": "3",
            "HW": "0",
            "P": "2",
            "HL": "0",
            "L": "5",
            "Unbestimmt": "",
            "Zählung": "Rang A",
            "Archiv": "ATP",
            "Zeitfenster": "2026",
            "Fehlt / Vorbehalt": "Reihenfolge",
            "A W/HW/P/HL/L": "",
            "B W/HW/P/HL/L": "",
        },
        **kwargs,
    )


def hist(rule, time, w, l, sample="ATP"):
    return dict(
        Quelle="q1",
        Status="bedingt",
        QuelleDaten=sample,
        Regel=rule,
        Zeitraum=time,
        W=w,
        HW=0,
        P=2,
        HL=0,
        L=l,
        Fehlt="Regel",
    )


def test_unknowns_are_not_losses_and_void_stakes_are_not_decisions():
    partial = row("Teilgrenze", Unbestimmt="2")
    assert limits.bounds(partial) == (0.3, 0.5)
    partial.update(HW=1, HL=1, W=2, L=4)
    # 2.5 winning and 4.5 losing units; two full unknown stakes.
    assert limits.bounds(partial) == (5 / 18, 0.5)


@pytest.mark.parametrize(
    "change",
    [
        {"Unbestimmt": "0"},
        {"Unbestimmt": "-1"},
        {"W": "4"},
        {"L": "-1"},
    ],
)
def test_invalid_partial_receipts_are_rejected(change):
    partial = row("Teilgrenze", Unbestimmt="2")
    partial.update(change)
    with pytest.raises(ValueError):
        limits.bounds(partial)


def test_scenarios_share_neither_training_data_nor_returns():
    data = [
        hist("Rang A", "2025", 1, 7),
        hist("Rang A", "2026", 3, 5),
        hist("Rang B", "2025", 8, 0),
        hist("Rang B", "2026", 7, 1),
        hist("Rang C", "2026", 1, 2, "WTA"),
    ]
    items, scenarios, change = limits.compare([row()], data)
    assert len(items) == 1
    assert items[0]["Status"] == "bedingt"
    assert len(scenarios) == 3
    by_rule = {r["Regel"]: r for r in scenarios}
    assert by_rule["Rang A"]["p_A"] == 0.2
    assert by_rule["Rang A"]["B_Anteil"] == 0.375
    assert by_rule["Rang B"]["p_A"] == 0.9
    assert by_rule["Rang B"]["B_Anteil"] == 0.875
    assert by_rule["Rang C"]["p_A"] is None
    assert by_rule["Rang C"]["B_Anteil"] is None
    assert len(change) == 1
    assert change[0]["Spanne"] == 0.5
    assert change[0]["Seitenwechsel"]
    assert limits.compare([row(Quote=10.0)], reversed(data)) == (
        items,
        scenarios,
        change,
    )


def test_missing_evidence_and_other_competition_are_never_counted():
    other = row("nur Vergleich", Quelle="unrelated", Unbestimmt=1)
    blank = row("offen", Quelle="open", W=0, L=0, P=0, **{"Zählbare Fälle": 0})
    part = row("Teilgrenze", Unbestimmt=2)
    items, scenarios, change = limits.compare([other, blank, part, row("direkt")])
    assert not scenarios and not change
    assert {r["Quelle"]: r["Untergrenze"] for r in items} == {
        "unrelated": None,
        "open": None,
        "q1": 0.3,
    }


def test_no_matching_archives_or_conflicting_receipts():
    h = hist("Rang A", "2026", 3, 5)
    for bad in ([h, h], [dict(h, W=4)], [dict(h, QuelleDaten="WTA")]):
        with pytest.raises(ValueError):
            limits.compare([row()], bad)


def test_unrelated_rules_must_not_switch_using_different_sample_sizes():
    data = [hist("Rang A", "2026", 3, 5), hist("Rang B", "2026", 7, 0)]
    _, scenarios, change = limits.compare([row()], data)
    assert len(scenarios) == 2 and not change


def test_hockey_replay_must_match_original_counts():
    good = ("1/0/1/0/1", "2/0/1/0/4")
    r = row(Sport="Eishockey")
    _, (scenario,), _ = limits.compare([r], splits={"q1": good})
    assert scenario["B_Anteil"] == pytest.approx(1 / 3)
    with pytest.raises(ValueError):
        limits.compare([r], splits={"q1": ("2/0/1/0/1", good[1])})


def test_period_archive_scope_includes_conditional_not_player_stats():
    from scripts.market_lab.hockey import replayable

    hockey = row(
        Sport="Eishockey", Archiv="DEL · hockey-top5-20261016/source-2023-01.json"
    )
    assert not replayable(hockey)
    assert replayable(hockey, conditional=True)
    assert not replayable(dict(hockey, Archiv="NHL native_boxscore"), conditional=True)
    assert not replayable(dict(hockey, Status="Teilgrenze"), conditional=True)
    assert not replayable(dict(hockey, Sport="Fußball"), conditional=True)


def test_split_and_comparison_count_positions_not_alternate_innings(tmp_path):
    from scripts.market_lab.report import write_limits

    history = [
        hist("Rang A", "2025", 1, 7),
        hist("Rang A", "2026", 3, 5),
        hist("Rang B", "2025", 8, 0),
        hist("Rang B", "2026", 7, 1),
    ]
    result = limits.compare(
        [row(), row("Teilgrenze", Quelle="p2", Unbestimmt=2)], history
    )
    stats = write_limits(tmp_path, result)
    assert stats["Tennis"] == dict(
        conditional=1, tested=1, partial=1, variants=2, uncertain=1, switch=1
    )
    from scripts.market_lab.catalogue import records

    assert len(list(records(tmp_path / "Restbefunde.csv"))) == 2
    assert len(list(records(tmp_path / "Szenarien.csv"))) == 2
    assert len(list(records(tmp_path / "Regelvergleich.csv"))) == 1


def test_coverage_rejects_missing_scenario_file_instead_of_assuming_single_rule():
    with pytest.raises(ValueError):
        limits.compare([row(Beleg="sets/neu.csv")])


def test_only_open_cases_never_show_fake_percentages():
    r = row("offen", W=0, L=0, P=0, **{"Zählbare Fälle": 0})
    items, _, _ = limits.compare([r])
    assert items[0].get("Winrate") is None
    assert items[0]["Regel"] == "Rang A"
    assert items[0]["Obergrenze"] is None


def test_limits_page_counts_unique_untested_titles_and_separates_partial(tmp_path):
    from scripts.market_lab import report

    evidence = limits.compare(
        [row(), row("Teilgrenze", Quelle="p2", Unbestimmt=2)],
        [
            hist("Rang A", "2025", 1, 7),
            hist("Rang A", "2026", 3, 5),
            hist("Rang B", "2026", 7, 1),
        ],
    )
    stats = report.write_limits(tmp_path, evidence)
    assert (
        report.limits_page(tmp_path, stats, evidence, [{"ID": "T", "Spättests": 0}])
        == 1
    )
    table = [
        line.strip("|").split("|")
        for line in (tmp_path / "Grenzen.md").read_text("utf8").splitlines()
        if line.startswith("|")
    ]
    labels = [s.strip() for s in table[0]]
    tennis = next(r for r in table if r[0].strip() == "Tennis")
    assert {k: int(v) for k, v in zip(labels[1:], tennis[1:], strict=True)} == {
        "Bedingt": 1,
        "Davon zeitlich geprüft": 1,
        "Szenarien": 2,
        "Mehrere Lesarten": 1,
        "Wechsel um 50 %": 1,
        "Teilergebnisse": 1,
    }
    other = tmp_path / "second"
    other.mkdir()
    assert (
        report.limits_page(other, stats, evidence, [{"ID": "T", "Spättests": 1}]) == 0
    )


def test_overview_one_category_per_title_even_with_multiple_sources(tmp_path):
    from scripts.market_lab import report
    from scripts.market_lab.catalogue import records

    titles = [
        dict(
            ID=k,
            Titel="Test",
            Sport="Basketball",
            Paket="BB",
            Stufe=grade,
            Auswahlen="2",
            **{"Hauptgrund heute": "Annahmen"},
        )
        for k, grade in zip("abcde", ["direkt", "bedingt", "bedingt", "offen", "offen"])
    ]
    items = [
        {"ID": k, "Quelle": k + "1", "Zeitvergleiche": n}
        for k, n in zip("abcde", [3, 2, 0, 0, 0])
    ]
    sections = [dict(ID="d", Quelle="d1", Sport="Basketball")]
    report.overview(tmp_path, titles, items, sections)
    index = list(records(tmp_path / "Forschungsstand.csv"))
    assert [r["Befund"] for r in index] == [
        "Direkt",
        "Annahme mit Zeitvergleich",
        "Annahme ohne Zeitvergleich",
        "Abschnittszählung",
        "Offen",
    ]
    assert index[1]["Linien unter Annahme geprüft"] == "1"
    with pytest.raises(ValueError):
        report.overview(tmp_path / "bad", titles, items, [dict(ID="d", Quelle="ZZ")])
