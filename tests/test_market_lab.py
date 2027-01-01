"""Offline market research. Fixtures are synthetic, not odds for actual events."""

import sqlite3
import json

import pytest


def title():
    return dict(
        Sport="Fußball", Paket="FB-A", ID="FB-01", Titel="Sieger", Auswahlen="2"
    )


def line(selection, a, b):
    r = dict(
        title(),
        Auswahl=selection,
        Quelle="51:1:" + selection,
        Status="direkt",
        Partie="A - B",
        Archiv="Archiv",
        Zählung="FT",
        Zeitfenster="S1,S2",
        Unbestimmt="",
    )
    r["A W/HW/P/HL/L"], r["B W/HW/P/HL/L"] = a, b
    r.update(
        zip(
            ("W", "HW", "P", "HL", "L"),
            map(lambda x, y: str(int(x) + int(y)), a.split("/"), b.split("/")),
        )
    )
    return r


def sample():
    return [line("1", "8/0/0/0/2", "0/0/0/0/5"), line("2", "2/0/0/0/8", "5/0/0/0/0")]


def test_catalogue_identity():
    from scripts.market_lab.catalogue import review

    a, b = sample()
    for rows in [[a], [a, a], [a, dict(b, Sport="Tennis")], [a, dict(b, W="77")]]:
        with pytest.raises(ValueError):
            review([title()], rows)


def test_blind():
    from scripts.market_lab.catalogue import review

    decisions, questions = review([title()], sample())
    assert len(decisions) == 2
    assert questions[0]["Quelle"] == "51:1:1"
    assert questions[0]["W_B"] == 0
    assert questions[0]["p_A"] == pytest.approx(9 / 12)
    assert questions[0]["Brier_B"] == pytest.approx(0.75**2)
    changed = [
        dict(line("1", "8/0/0/0/2", "5/0/0/0/0"), Quote="1.01"),
        dict(line("2", "2/0/0/0/8", "0/0/0/0/5"), Quote="44.5"),
    ]
    _, alt = review([title()], changed[::-1])
    assert alt[0]["Quelle"] == "51:1:1"
    assert alt[0]["p_A"] == questions[0]["p_A"]


def test_split():
    from scripts.market_lab.catalogue import review

    a = line("1", "2/1/1/0/1", "3/1/1/1/0")
    b = dict(sample()[1], Status="nur Vergleich")
    rows, questions = review([title()], [a, b])
    assert len(rows) == 2 and questions[0]["Quelle"] == "51:1:1"
    assert questions[0]["Anteil_B"] == pytest.approx(7 / 8)
    assert questions[0]["Push_B"] == 1
    assert questions[0]["Brier_B"] is None
    assert next(r for r in rows if r["Quelle"] == b["Quelle"])["p_A"] is None


def test_unseen_late_result_does_not_promote_another_choice():
    from scripts.market_lab.catalogue import review

    rows = [line("1", "9/0/0/0/1", "0/0/5/0/0"), sample()[1]]
    _, q = review([title()], rows)
    assert q[0]["Quelle"] == "51:1:1"
    assert q[0]["Anteil_B"] is None


def test_multiple_periods_match_by_contract_not_names():
    from scripts.market_lab.catalogue import review

    a, b = sample()
    a.update({"A W/HW/P/HL/L": "", "B W/HW/P/HL/L": "", "Zeitfenster": "2024/25"})
    old = dict(
        Quelle=a["Quelle"],
        Status="exakt",
        Regel="FT",
        QuelleDaten="Archiv",
        Zeitraum="2023/24",
        W="99",
        HW="0",
        P="0",
        HL="0",
        L="1",
        Fehlt="",
    )
    rows, _ = review([title()], [a, b], history=[old, dict(old, Regel="1. HZ", W="1")])
    assert rows[0]["p_A"] == pytest.approx(100 / 102)
    rows, _ = review([title()], [a, b], history=[dict(old, QuelleDaten="Andere Liga")])
    assert rows[0]["p_A"] is None


def test_hockey_totals_are_not_an_extra_season():
    from scripts.market_lab.hockey import split
    from scripts.market_lab.catalogue import review

    seasons = split(
        ["2024-01-05", "2023-12-01", "2023-12-12", "2024-01-01"], [2, -1, 0, -2]
    )
    assert seasons == ("0/0/1/1/0", "1/0/0/0/1")
    with pytest.raises(ValueError):
        split(["2023-12-30"], [9])
    a, b = sample()
    a.update({"A W/HW/P/HL/L": "", "B W/HW/P/HL/L": ""})
    with pytest.raises(ValueError):
        review([title()], [a, b], splits={a["Quelle"]: seasons})


def test_matched_inputs_reject_market_or_fixture_substitution():
    from scripts.market_lab.catalogue import bind

    a, b = sample()
    inputs = [dict(a), dict(b)]
    bind(inputs, sample())
    with pytest.raises(ValueError):
        bind([dict(a, Auswahl="X"), b], sample())
    with pytest.raises(ValueError):
        bind([a, b, dict(a)], sample())


def evidence():
    db = sqlite3.connect(":memory:")
    for name, columns in [
        (
            "rows",
            "forecast_id,run_id,event_key,sport,market_key,selection,model_version,policy_version,starts_at,decision_at,payload_json",
        ),
        (
            "results",
            "result_id,event_key,market_key,selection,outcome,observed_at,payload_json",
        ),
        (
            "quotes",
            "quote_id,forecast_id,kind,bookmaker_id,observed_at,fetched_at,odds,executable,payload_json",
        ),
    ]:
        db.execute(f"CREATE TABLE forecast_{name} ({columns})")
    return db


def stamp(day, hour):
    return f"2026-12-{day:02d}T{hour}:00+00:00"


def record(
    db,
    day=5,
    price=1.20,
    outcome="WIN",
    late=False,
    actual=None,
    selection="Heimsieg",
    event=None,
    rev="v1",
    p=0.72,
    change=None,
    extra_price=None,
    proof=None,
    terms=None,
    second=None,
):
    from hashlib import sha256

    def dump(obj):
        return json.dumps(
            obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )

    def insert(table, obj, identifier=None):
        ident = identifier or sha256(dump(obj).encode()).hexdigest()
        keys = [s[1] for s in db.execute("pragma table_info(forecast_" + table + ")")][
            1:-1
        ]
        values = (ident, *(obj[k] if k != "run_id" else "run" for k in keys), dump(obj))
        db.execute(
            f"insert into forecast_{table} values(" + ",".join("?" * len(values)) + ")",
            values,
        )
        return ident

    base = dict(
        event_key=event or f"football:{day}",
        market_key="RESULT_HOME",
        selection=selection,
    )
    f = dict(
        base,
        sport="football",
        model_version=rev,
        policy_version="test",
        starts_at=stamp(day, "17:00"),
        input_cutoff_at=stamp(day, "09:00"),
        modeled_at=stamp(day, "10:00"),
        decision_at=stamp(day, "11:30"),
        recorded_at=stamp(day, "11:31"),
        probability=p,
        causal_provenance_complete=True,
        quote_identity=dict(
            fixture_id=day, market_key="RESULT_HOME", selection=selection
        ),
    )
    if change:
        f.update(change)
    fid = insert(
        "rows", f, sha256(dump(dict(run_id="run", forecast=f)).encode()).hexdigest()
    )
    if outcome:
        insert(
            "results",
            dict(
                base,
                outcome=outcome,
                observed_at=stamp(day, "20:00"),
                provenance=dict(
                    {
                        "actual_starts_at": actual or f["starts_at"],
                        "provider": "api-football",
                        "provider_event_id": str(day),
                    },
                    **(proof or {}),
                ),
            ),
        )
    if price:
        q = dict(
            forecast_id=fid,
            kind="entry",
            bookmaker_id="8",
            market_key="RESULT_HOME",
            starts_at=f["starts_at"],
            observed_at=stamp(day, "09:10" if late else "11:05"),
            fetched_at=stamp(day, "09:15" if late else "11:15"),
            odds=price,
            executable=True,
            fixture_id=day,
            selection="Home",
            source="API-Football Mehrbuchmacher",
        )
        q.update(terms or {})
        insert("quotes", q)
        if second:
            insert("quotes", dict(q, **second))
        if extra_price:
            insert("quotes", dict(q, odds=extra_price, fetched_at=stamp(day, "11:22")))


def evaluate(db):
    from scripts.market_lab.receipts import measure

    return measure(
        db, "2026-12-01", "2026-12-15", "2026-12-30", "2026-12-30T14:00:00+00:00"
    )


def test_price():
    db = evidence()
    record(db, 5, 1.20)
    record(db, 6, 1.19, extra_price=3.0)
    record(db, 7, 1.5, "LOSS")
    record(db, 8, None)
    record(db, 9, 1.5, "VOID")
    report = evaluate(db)
    a = report["markets"][0]
    assert (a["n"], a["won"], a["priced"], a["priced_won"]) == (4, 3, 2, 1)
    assert a["profit"] == pytest.approx(-0.8)
    assert a["roi"] == pytest.approx(-0.4)
    assert a["games"] == 4
    db.execute("delete from forecast_quotes")
    b = evaluate(db)["markets"][0]
    assert b["roi"] is None and a["brier"] == b["brier"]


def test_time():
    db = evidence()
    record(db, 5, 1.6, late=True)
    record(db, 6, 2, actual=stamp(6, "18:00"))
    record(db, 7, 1.8, change={"recorded_at": stamp(7, "17:01")})
    record(db, 8, 1.8, change={"input_cutoff_at": stamp(8, "10:30")})
    record(db, 9, 1.4, change={"recorded_at": stamp(9, "14:00")})
    record(db, 10, 1.35)
    db.execute("update forecast_quotes set odds=2 where odds=1.35")
    result = evaluate(db)
    a = result["markets"][0]
    assert a["n"] == 3 and not a["priced"] and a["profit"] is None


def test_baseline_never_peeks_and_model_revisions_not_duplicated():
    db = evidence()
    record(db, 5, 1.22)
    record(db, 6, 1.21)
    record(db, 7, 1.5, "LOSS")
    record(db, 17, 1.5)
    record(
        db,
        17,
        4.4,
        None,
        change={"decision_at": stamp(17, "12:10"), "recorded_at": stamp(17, "12:11")},
    )
    a = evaluate(db)["markets"][0]
    assert (a["n"], a["games"], a["priced"], a["late_n"]) == (4, 4, 4, 1)
    assert a["early_p"] == pytest.approx(3 / 5)
    assert a["late_brier"] == pytest.approx(0.28**2)
    assert a["base_brier"] == pytest.approx(0.4**2)
    assert a["late_roi"] == pytest.approx(0.5)
    assert a["roi_low"] is None


def test_wrong_outcome_or_event_may_not_pay():
    db = evidence()
    record(db, 5)
    record(db, 6)
    db.execute(
        "update forecast_results set outcome='LOSS' where event_key='football:6'"
    )
    record(db, 7)
    db.execute(
        "update forecast_results set event_key='football:444' where event_key='football:7'"
    )
    result = evaluate(db)
    assert result["markets"][0]["n"] == 1 and result["markets"][0]["priced"] == 1


def test_time_control_and_dedup():
    db = evidence()
    record(db, 5, 1.2, p=0.76)
    record(db, 6, None, "LOSS", p=0.72)
    record(db, 17, 1.5, p=0.75)
    record(db, 18, 1.5, p=0.85)
    report = evaluate(db)
    a = report["markets"][0]
    assert a["calibration_n"] == 1
    assert a["calibration_brier"] == pytest.approx((1 - (0.75 * 10 + 1) / 12) ** 2)
    assert report["overall"]["priced_games"] == 3
    assert report["sports"][0]["games"] == 4
    assert report["contracts"][0]["market"] == "RESULT_HOME"
    assert report["contracts"][0]["priced"] == 3
    assert report["overall"]["roi"] == pytest.approx(0.4)
    db.execute("delete from forecast_quotes")
    assert evaluate(db)["markets"][0]["calibration_brier"] == a["calibration_brier"]


def test_quote_ties_conflict_not_price_hash():
    db = evidence()
    record(db, 5, 1.25)
    record(db, 5, 1.15, None, change={"decision_at": stamp(5, "11:31")})
    row = db.execute(
        "select payload_json from forecast_quotes where odds=1.25"
    ).fetchone()
    q = dict(json.loads(row[0]), odds=5)
    from scripts.market_lab.receipts import digest

    db.execute(
        "insert into forecast_quotes values(?,?,?,?,?,?,?,?,?)",
        (
            digest(q),
            q["forecast_id"],
            "entry",
            "8",
            q["observed_at"],
            q["fetched_at"],
            5,
            1,
            json.dumps(q),
        ),
    )
    assert evaluate(db)["priced"] == 0


def test_panels_do_not_assign_another_league_or_push_as_loss():
    from scripts.market_lab.panels import team_panels

    src = dict(
        sport="Handball",
        liga="DE+DK",
        wertung="60",
        markt="Team 1",
        auswahl="Über",
        linie="30",
        offen="0",
    )
    for k, values in zip(
        ("a_", "b_", ""), ((10, 0, 5, 0, 5), (6, 0, 4, 0, 2), (16, 0, 9, 0, 7))
    ):
        src.update(
            {
                k + p: str(v)
                for p, v in zip(
                    ("gewonnen", "halbgewonnen", "push", "halbverloren", "verloren"),
                    values,
                )
            }
        )
        src[k + "spiele"] = str(sum(values))
        src[k + "offen"] = "0"
    panel = list(team_panels([src]))[0]
    assert panel["Kontext"] == "DE+DK"
    assert "Quelle" not in panel and "ROI" not in panel
    assert panel["n_A"] == 15 and panel["n_B"] == 8
    assert panel["Anteil_B"] == pytest.approx(0.75)
    assert panel["Push_B"] == 4
    assert list(team_panels([dict(src, offen="1")])) == []
    with pytest.raises(ValueError):
        list(team_panels([dict(src, b_push="7")]))


def test_football_keys_filter_complement_line_and_period():
    from scripts.market_lab.panels import key

    item = dict(
        basis="Ecken",
        periode="FT",
        markt="Gesamtzahl 2",
        auswahl="Unter",
        linie="3.5",
        komplement="0",
    )
    assert key(item) == "AWAY_CORNERS_UNDER_3_5"
    assert key(dict(item, basis="Tore")) == "AWAY_UNDER_3_5"
    for edit in [
        dict(komplement="1"),
        dict(periode="HT"),
        dict(markt="3-Weg Gesamtzahl"),
        dict(basis="Karten"),
        dict(linie="3.25"),
    ]:
        assert key(dict(item, **edit)) is None
    assert (
        key(dict(item, basis="Tore", linie="", markt="Doppelte Chance", auswahl="X2"))
        == "DC_X2"
    )


def test_blind_segment():
    from scripts.market_lab.panels import set_panels

    s = dict(
        Sport="Volleyball",
        Format="Bo5",
        Bezug="Heim/Gast",
        Abschnitt="FT",
        Markt="Sieg",
        Seite="1",
        Linie="",
        Auswahl="Ja",
        Gruppe="ITA",
        n="20",
        Push="0",
        gewonnen="14",
        verloren="6",
        Phase="früh",
    )
    b = dict(s, Phase="spät", gewonnen="12", verloren="8")
    out = list(
        set_panels(
            [
                s,
                b,
                dict(b, Gruppe="FRA"),
                dict(s, Gruppe="Alle", gewonnen="10", verloren="10"),
            ]
        )
    )
    assert len(out) == 1 and out[0]["Kontext"] == "ITA"
    assert out[0]["p_A"] == pytest.approx(15 / 22)
    assert out[0]["Basis_A"] == pytest.approx(0.5)
    assert out[0]["Brier_Vorteil"] == pytest.approx(0.25 - out[0]["Brier_B"])
    with pytest.raises(ValueError):
        list(set_panels([s, s, b]))


def test_report(tmp_path):
    from scripts.market_lab.catalogue import review
    from scripts.market_lab.report import coverage, validate, write_csv

    db = evidence()
    record(db, 5, None)
    stats = evaluate(db)
    validate(stats)
    for error in ({"floor": 1.19}, {"priced": 1}, {"markets": []}, {"version": 1}):
        with pytest.raises(ValueError):
            validate(dict(stats, **error))
    with pytest.raises(ValueError):
        validate(dict(stats, contracts=[dict(stats["contracts"][0], roi=0.0)]))
    rows, q = review([title()], sample())
    with pytest.raises(ValueError):
        coverage(rows, q)
    table = coverage(rows, q, {"Fußball": 1}, 1, 2)
    assert table[0]["Testbar"] == 1 and table[0]["Linien geprüft"] == 2
    from scripts.market_lab.catalogue import records

    path = tmp_path / "test.csv"
    write_csv(path, [dict(Test="=suspicious", ROI=None), dict(Test="–", ROI=-0.5)])
    assert list(records(path)) == [
        dict(Test="'=suspicious", ROI=""),
        dict(Test="–", ROI="-0.5"),
    ]
    with pytest.raises(FileExistsError):
        write_csv(path, [])


def test_research_queue_by_content_not_name():
    from scripts.market_lab.report import research
    from scripts.market_lab.catalogue import review

    a, b = sample()
    q = review([title()], [a, b])[1][0]
    assert research(q)["Typ"] == "Zeitvergleich"
    assert research(dict(q, Titel="Multi-Ecken", ROI=10)) == research(q)
    assert research(dict(q, p_A=None, n_B=None))["Typ"] == "Datenlücke"
    assert research(dict(q, n_B=0))["Typ"] == "Entscheidung fehlt"


def test_link_contracts_does_not_transfer_price():
    from scripts.market_lab.report import contracts
    from scripts.market_lab.catalogue import review

    rows, q = review([title()], sample())
    source = [
        dict(
            id="51",
            gruppe="1",
            wahl="1",
            basis="Tore",
            periode="FT",
            markt="1X2",
            auswahl="1",
            linie="",
            komplement="0",
            status="geprüft",
        )
    ]
    rows[0]["Zählung"] = "Tore / FT"
    db = evidence()
    record(db)
    stats = evaluate(db)
    panel = contracts(rows, source, stats)
    assert panel[0]["priced"] == 1
    assert panel[0]["Markt-IDs"] == "FB-01"
    assert "roi" not in rows[0] and "roi" not in q[0]
    assert "BetBoy-Vertrag" in rows[0] and not rows[1]["BetBoy-Vertrag"]
    assert contracts(rows, [dict(source[0], periode="HT")], stats)[0]["Markt-IDs"] == ""


def test_second_price_source_stays_independent():
    from scripts.market_lab.report import price_panel

    first = {
        "Preis n": "2",
        "Preis W": "1",
        "Einheiten": "-0.80",
        "ROI": "-0.40",
        "Entschieden": "3",
        "W": "2",
    }
    assert price_panel([first]) == [first]
    with pytest.raises(ValueError):
        price_panel([dict(first, ROI="0.5")])
    with pytest.raises(ValueError):
        price_panel([dict(first, Einheiten="-0.81", ROI="-0.405")])


def test_exact_result_total_keys():
    from scripts.market_lab.panels import key

    item = dict(
        basis="Tore",
        periode="FT",
        markt="Ergebnis + Gesamtzahl",
        auswahl="X2 + Unter",
        linie="3.5",
        komplement="0",
    )
    assert key(item) == "RESULT_TOTAL_X2_UNDER_3_5"
    assert key(dict(item, auswahl="1X oder Unter")) is None
    assert key(dict(item, basis="Ecken")) is None
    assert (
        key(dict(item, basis="Ecken", markt="Gesamtzahl", auswahl="Über"))
        == "CORNERS_OVER_3_5"
    )


def test_queue_prices_and_late_performance_never_break_ties():
    from scripts.market_lab.report import queue

    a = dict(
        Sport="Tennis",
        ID="A",
        Typ="Zeitvergleich",
        Titel="Ein Beispiel",
        Paket="T",
        n_A=30,
        n_B=7,
        ROI=0.9,
        Anteil_B=1.0,
        Lücke="",
        Auswahl="1",
    )
    b = dict(a, ID="B", n_A=80, ROI=-0.5, Anteil_B=0)
    c = dict(a, ID="C", Sport="E-Sport", n_A=10)
    d = dict(a, ID="D", n_A=2, n_B=None, Typ="Datenlücke", Lücke="Spielsatz fehlt")
    out = queue([c, a, d, b])
    assert {i["ID"] for i in out[:2]} == {"B", "C"}
    assert sorted(i["ID"] for i in out) == list("ABCD")
    assert [
        t["ID"] for t in queue([dict(b, ROI=5), d, dict(a, Anteil_B=0, n_B=99), c])
    ] == [t["ID"] for t in out]


def test_context_never_stacks_different_contracts():
    from scripts.market_lab.receipts import day_test, holm
    from datetime import date

    days = [(date(2026, 12, i), 0.4) for i in range(1, 13)]
    assert day_test(days) == day_test(days * 5)
    assert day_test(days)[1] == pytest.approx(2 / 4096)
    assert day_test(days[:2])[1] is None
    assert holm([None, 0.01, 0.002, 0.02]) == pytest.approx([None, 0.02, 0.006, 0.02])
    assert holm([0.04, 0.05, 0.051]) == pytest.approx([0.12, 0.12, 0.12])


def test_separate_findings_only_with_direction_and_corrected_day_result():
    from scripts.market_lab.report import discoveries

    a = dict(
        sport="test",
        market="left",
        gain_holm=0.02,
        gain_low=0.01,
        gain_high=0.03,
        gain=0.02,
        gain_days=15,
        calibration_holm=None,
        late_roi=-0.3,
        late_n=30,
        late_won=20,
        late_priced=5,
        late_priced_won=2,
        late_p=0.66,
    )
    b = dict(a, market="right", gain_low=-0.02)
    c = dict(a, market="middle", gain_holm=0.2, late_roi=0.65)
    findings = discoveries([a, b, c])
    assert len(findings) == 1 and findings[0]["market"] == "left"
    assert discoveries([dict(a, late_roi=None)])[0]["market"] == "left"


def test_refresh_local_archive_window_only():
    from scripts.market_lab.receipts import window

    assert window("2026-12-31T23:40:00+00:00") == (
        "2026-11-02",
        "2026-12-02",
        "2027-01-01",
        "2026-12-31T23:40:00+00:00",
    )
    with pytest.raises(ValueError):
        window("2026-12-30T11:00:00")


def test_archived_window_splits_ignore_later_same_day_corrections():
    db = evidence()
    record(db, 5, 1.5, change={"modeled_at": stamp(5, "10:00")})
    record(db, 6, 1.3, change={"modeled_at": stamp(6, "10:00")})
    from scripts.market_lab.receipts import measure

    d = measure(
        db, "2026-12-01", "2026-12-05", "2026-12-06", "2026-12-06T00:00:00+00:00"
    )
    assert d["settled"] == 1 and d["priced"] == 1


def test_counted_titles_must_match_audit_and_period_rows_not_relabelled():
    from scripts.market_lab.catalogue import review

    src = sample()
    with pytest.raises(ValueError):
        review([dict(title(), direkt="1")], src)


def test_integrity_report_rejects_swapped_sports():
    from scripts.market_lab.report import validate

    db = evidence()
    record(db, 5, 1.21)
    r = evaluate(db)
    r["sports"][0]["sport"] = "tennis"
    with pytest.raises(ValueError):
        validate(r)


def test_negative_returns_stay_numeric_in_csv(tmp_path):
    from scripts.market_lab.report import write_csv
    from scripts.market_lab.catalogue import records

    p = tmp_path / "Vergleich.csv"
    write_csv(p, [dict(ROI="-0.38857143", Linie="+1.5", Markt="-4+5")])
    r = next(records(p))
    assert r["ROI"] == "-0.38857143" and r["Linie"] == "+1.5"
    assert r["Markt"] == "'-4+5"


def test_empty_archive_proves_no_results_not_zero_profit():
    from scripts.market_lab.report import validate

    d = evaluate(evidence())
    validate(d)
    assert d["overall"]["roi"] is None
    d["overall"]["hit"] = 0
    with pytest.raises(ValueError):
        validate(d)


def test_separate_first_packet_follows_one_preselected_executable_book_only():
    db = evidence()
    record(db, 5, 1.6, second={"bookmaker_id": "1", "odds": 1.17, "executable": False})
    record(db, 6, 1.3, second={"bookmaker_id": "9", "odds": 4})
    record(db, 7, 1.8, second={"bookmaker_id": "1", "executable": False,
                                "fetched_at": stamp(7, "11:14")})
    record(db, 8, 2, terms={"observed_at": stamp(8, "10:50"),
                            "fetched_at": stamp(8, "10:55")})
    record(db, 9, 2, terms={"selection": "Away"})
    record(db, 10, 1.19)
    d = evaluate(db)
    panel = d["price_audit"]["marked"]
    assert (panel["priced"], panel["wins"], panel["net"]) == (1, 1, .6)
    assert panel["by_sport"]["football"]["RESULT_HOME"]["roi"] == .6
    assert d["diagnostics"]["first_not_executable"] == 2

def test_first_book_frozen_even_when_only_another_book_was_marked_executable():
    db = evidence()
    record(db, 5, 2, second={"bookmaker_id": "1", "odds": 1.17, "executable": False})
    record(
        db,
        6,
        2,
        second={
            "bookmaker_id": "9",
            "odds": 1.41,
            "executable": False,
            "fetched_at": stamp(6, "11:14"),
        },
    )
    record(db, 7, 1.25, second={"bookmaker_id": "9", "odds": 4})
    d = evaluate(db)
    assert d["priced"] == 1
    assert d["overall"]["profit"] == 0.25


def test_cross_record_identities_survive_valid_payload_hashes():
    db = evidence()
    record(db, 5, 1.25, terms={"fixture_id": 33})
    record(db, 6, 1.25, terms={"selection": "Away"})
    record(db, 7, 1.25, terms={"source": "unknown"})
    record(db, 8, 1.25, proof={"provider_event_id": "55"})
    record(db, 9, 1.25, proof={"provider": "other"})
    record(db, 10, 1.25, proof={"actual_starts_at": None})
    record(db, 11, 1.25)
    d = evaluate(db)
    assert d["settled"] == 4 and d["priced"] == 1


def test_pin_binds_period_vectors_and_contracts(tmp_path):
    from hashlib import sha256
    from scripts.market_lab.report import check_inputs

    a = tmp_path / "blinds.csv"
    # Swap time windows without altering the total.
    with a.open("x") as f:
        f.write("3/7;5/5")
    check_inputs(tmp_path, {"blinds.csv": sha256(b"3/7;5/5").hexdigest()})
    with pytest.raises(ValueError):
        check_inputs(tmp_path, {"blinds.csv": sha256(b"5/5;3/7").hexdigest()})


def test_native_h2h_same_athlete_and_provider():
    from scripts.market_lab.receipts import matches

    m = dict(
        sport="tennis",
        market_key="H2H",
        quote_identity=dict(
            competitor_a="Ann One",
            competitor_b="Lou Two",
            selected_competitor="Ann One",
            quote_provider_event_id="odds-1",
        ),
    )
    q = dict(
        fixture_id=None,
        source="The Odds API Mehrbuchmacher",
        provider_event_id="odds-1",
        selection="One Ann",
    )
    assert matches(m, q)
    for update in [
        dict(selection="Lou Two"),
        dict(provider_event_id="odds-2"),
        dict(fixture_id=4),
    ]:
        assert not matches(m, dict(q, **update))


def test_native_result_sports_known_to_evidence():
    from scripts.market_lab.receipts import result_origin

    for sport, provider in [
        ("ice_hockey", "nhl"),
        ("basketball", "euroleague"),
        ("tennis", "espn"),
        ("cricket", "cricbuzz"),
        ("cricket", "cricketdata"),
        ("esports", "pandascore"),
    ]:
        f = dict(
            sport=sport,
            quote_identity=dict(provider_event_id="17", fixture_source=provider),
        )
        assert result_origin(f, dict(provider=provider, provider_event_id="17"))
        assert not result_origin(f, dict(provider=provider, provider_event_id="18"))


def test_native_source_capitalization_is_not_a_different_league():
    from scripts.market_lab.receipts import result_origin

    for s, provider in [
        ("tennis", "ESPN"),
        ("basketball", "NBA-Slate"),
        ("basketball", "EuroLeague"),
        ("ice_hockey", "NHL"),
    ]:
        m = dict(
            sport=s, quote_identity=dict(provider_event_id=11, fixture_source=provider)
        )
        assert result_origin(m, dict(provider=provider.lower(), provider_event_id="11"))
        assert not result_origin(m, dict(provider="other", provider_event_id="11"))


def test_contradictory_selection_never_settles_even_with_valid_hashes():
    db = evidence()
    record(db, 5, 1.25, selection="Away")
    report = evaluate(db)
    assert report["priced"] == 0 and report["settled"] == 0


def test_all_supported_football_price_targets_match_the_market_contract():
    from scripts.market_lab.receipts import target
    from challenge_engine import MARKET_BY_KEY
    from market_consensus import exact_market_target

    for k in MARKET_BY_KEY:
        expected = exact_market_target(k)
        assert target(k) == (expected[1] if expected else None), k


def test_native_event_aliases_and_mismatches_do_not_multiply_wins():
    db = evidence()
    record(db, 5, 1.25)
    record(db, 5, 1.25, event="football:api-football:5")
    record(db, 5, 1.25, event="api-football:football:5")
    record(db, 6, 1.25, event="football:66")
    report = evaluate(db)
    assert report["settled"] == report["priced"] == report["overall"]["games"] == 1


def test_h2h_requires_the_selected_side_in_the_frozen_forecast():
    from scripts.market_lab.receipts import valid_side

    model = dict(
        sport="tennis",
        market_key="H2H",
        selection="A",
        event_key="espn:55",
        quote_identity=dict(
            fixture_source="espn",
            provider_event_id="55",
            selected_competitor="A",
            competitor_a="A",
            competitor_b="B",
        ),
    )
    assert valid_side(model)
    assert not valid_side(dict(model, selection="B"))
    assert not valid_side(
        dict(model, quote_identity=dict(model["quote_identity"], competitor_b="A"))
    )


def test_no_archive_wide_payload_sort_and_order_is_independent_of_insertion():
    db = evidence()
    record(
        db,
        11,
        2.7,
        outcome=None,
        change={"decision_at": stamp(11, "12:00"), "recorded_at": stamp(11, "12:01")},
    )
    record(db, 11, 1.3, extra_price=8.0)
    statements = []
    db.set_trace_callback(statements.append)
    first = evaluate(db)
    db.execute("PRAGMA reverse_unordered_selects=1")
    assert evaluate(db) == first
    assert first["overall"]["profit"] == pytest.approx(0.30)
    assert not any(
        "SELECT *" in sql.upper() and "ORDER BY" in sql.upper() for sql in statements
    )


def test_rescheduled_event_inside_window_is_not_a_new_tip():
    db = evidence()
    record(db, 6, 1.21, change={"starts_at": "2027-01-11T14:00:00+00:00"}, outcome=None)
    record(db, 6, 1.8)
    assert not evaluate(db)["settled"]


def test_archive_reader_releases_snapshot_before_resampling(monkeypatch, tmp_path):
    from scripts.market_lab import receipts

    journal = []

    class Watched(sqlite3.Connection):
        def close(self):
            super().close()
            journal.append("closed")

    conn = evidence()
    record(conn, 5)
    path = tmp_path / "source.db"
    dst = sqlite3.connect(path)
    dst.executescript("\n".join(conn.iterdump()))
    dst.close()
    connect = sqlite3.connect
    monkeypatch.setattr(
        receipts.sqlite3, "connect", lambda *a, **k: connect(*a, **k, factory=Watched)
    )
    original = receipts.summarize

    def watch(*a, **kw):
        journal.append("summarize")
        return original(*a, **kw)

    monkeypatch.setattr(receipts, "summarize", watch)
    receipts.read_archive(path, receipts.window("2026-12-30T03:00:00+00:00"))
    assert journal[0] == "closed" and journal[1] == "summarize"
