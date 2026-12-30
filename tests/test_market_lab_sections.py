"""Hand-computed basketball example, with unequal quarters and one tie."""

from datetime import datetime, timezone

import pytest
from scripts.market_lab import basket_sections as periods

NOW = datetime(2026, 12, 30, 14, tzinfo=timezone.utc)


def game(**kwargs):
    return dict(
        dict(
            league="NBA",
            provider="API-Basketball",
            source="API-Basketball",
            event_id="XX11",
            start_time="2026-12-30T00:30:00+00:00",
            observed_at="2026-12-30T06:00:00+00:00",
            status="complete",
            home_team_id=1,
            away_team_id=2,
            quarters=[[25, 26], [27, 21], [21, 21], [29, 33]],
            overtime=[],
            overtime_total=None,
            home_score=102,
            away_score=101,
        ),
        **kwargs,
    )


@pytest.mark.parametrize(
    "market,choice,want",
    [
        ("1X2. 1. Viertel", "S2", 1),
        ("1X2. 3. Viertel", "X", 1),
        ("Doppelte Chance. 3. Viertel", "12", -1),
        ("Doppelte Chance. 2. Halbzeit", "2X", 1),
        ("Gesamtzahl. 1. Halbzeit", "99 Über", 0),
        ("Gesamtzahl 1. 2. Halbzeit", "50.5 Unter", 1),
        ("Handicap. 2. Viertel", "1 (-6)", 0),
        ("Handicap. 2. Viertel", "2 (+5.5)", -1),
        ("Gesamtzahl Gerade. 1. Viertel", "Nein", 1),
        ("Individuell Gesamtzahl 1 Gerade. 1. Viertel", "Ja", -1),
        ("Individuell Gesamtzahl 2 Gerade. 1. Viertel", "Ja", 1),
        ("Gesamtzahl. erzielte Zwei-Punkt-Field-Goals. 1. Viertel", "2.5 Über", None),
        ("Rennen bis N Punkte. 2. Viertel", "5 - S1", None),
        ("Spieler. Gesamtzahl Punkte. Spielerstatistik. 2. Viertel", "Spieler", None),
        ("1X2. 5. Viertel", "X", None),
    ],
)
def test_regulation_only(market, choice, want):
    assert periods.grade(market, choice, game()["quarters"]) == want


@pytest.mark.parametrize(
    "market,choice,want",
    [
        ("1, Ergebnis + Gesamtzahl. 1. Viertel", "S1 Und GU 53.5 - Ja", -1),
        ("2, Ergebnis + Gesamtzahl. 1. Viertel", "S2 Und GU 53.5 - Ja", 1),
        ("Handicap 1 + Gesamtzahl. 1. Viertel", "Handicap 1 -3.5 + GÜ 53.5", -1),
        ("Handicap 2 + Gesamtzahl. 1. Viertel", "Handicap 2 3.5 + GU 53.5", 1),
        (
            "Beide Teams erzielen jeweils N Punkte. 1. Viertel",
            "26 Punkte oder mehr - Nein",
            1,
        ),
        ("Genaue Punktedifferenz. 2. Viertel", "S1 mit 4 - 6 Punkten", 1),
        ("Genaue Punktedifferenz. 2. Viertel", "S2 mit 4 - 6 Punkten", -1),
        ("Genaue Punktedifferenz. 3. Viertel", "X", 1),
        ("Gewinnspanne. 1. Halbzeit", "S1 mit 1:5", 1),
        ("Gewinnspanne. 1. Halbzeit", "S1 mit 6 oder mehr", -1),
        ("Gewinnt mit. 1. Halbzeit", "S1 mit 5 oder mehr Punkten - Ja", 1),
        ("Genaue Gesamtzahl. 1. Viertel", "Von 50 bis 54 - Ja", 1),
        ("Gezamtzahl 2 im Zeitabschnitt. 1. Viertel", "Von 24 bis 26 - Nein", -1),
        ("S2 + Gesamtzahl 2. 1. Viertel", "S2 und Gesamtzahl Über 25.5 - Ja", 1),
        ("S2 + Gesamtzahl 2. 1. Viertel", "S2 und Gesamtzahl 1 Unter 25.5 - Ja", None),
        ("Sieg nach Vierteln", "X", -1),
        ("Gesamtzahl unentschiedene Viertel", "0.5 Über", 1),
        ("Eine der Halbzeiten endet unentschieden", "Ja", -1),
    ],
)
def test_period_combinations(market, choice, want):
    assert periods.grade(market, choice, game()["quarters"]) == want


def test_release_histogram_rejects_late_incomplete_or_other_feeds():
    valid = game()
    response = periods.aggregate(
        [
            valid,
            valid,
            game(event_id="error", status="invalid"),
            game(event_id="late", observed_at="2027-01-02T06:00:00+00:00"),
            game(event_id="feed", provider="ESPN"),
            game(event_id="wrong", home_score=101),
            game(event_id="invalid", quarters=[[3, 4]]),
            game(event_id="withdrawn"),
            game(event_id="withdrawn", status="invalid"),
        ],
        NOW,
    )
    assert response["games"] == {"NBA": 1}
    assert "XX11" not in str(response)
    assert "home_team" not in str(response)
    assert response["cells"]["NBA"]["2. Halbzeit"] == [[50, 54, 1]]
    assert response["cells"]["NBA"]["Viertelbilanz"] == [[1, 2, 1]]


def test_overtime_is_not_the_fourth_quarter_or_second_half():
    g = game(
        quarters=[[25, 26], [27, 21], [21, 21], [28, 33]],
        overtime=[[10, 6]],
        home_score=111,
        away_score=107,
    )
    response = periods.aggregate([g], NOW)
    assert response["cells"]["NBA"]["4. Viertel"] == [[28, 33, 1]]
    assert response["cells"]["NBA"]["2. Halbzeit"] == [[49, 54, 1]]


def test_exact_catalogue_sources_no_basketball_demotion_or_prices():
    sample = periods.aggregate([game()], NOW)
    record = {
        "Quelle": "402558452:1:1",
        "ID": "BB-1",
        "Sport": "Basketball",
        "Partie": "Phoenix Suns Golden State Warriors",
        "Paket": "p",
        "Status": "offen",
        "Titel": "Gesamtzahl. 1. Halbzeit",
        "Auswahl": "99 Über",
        "Fehlt / Vorbehalt": "Abschnittsstände fehlen",
    }
    assert (
        periods.measure(
            dict(record, Quelle="401578880:1:1", Partie="Real Madrid – Dubai"), sample
        )
        is None
    )
    assert periods.measure(dict(record, Status="direkt"), sample) is None
    assert periods.measure(dict(record, Quelle="4025584521:1:1"), sample) is None
    assessment = periods.measure(record, sample)
    assert (
        assessment["W"],
        assessment["P"],
        assessment["L"],
        assessment["Anteil"],
    ) == (0, 1, 0, None)
    assert periods.measure(dict(record, Quote=1.99), sample) == assessment
    sample["cells"]["NBA"]["1. Halbzeit"][0][2] = 2
    with pytest.raises(ValueError):
        periods.measure(record, sample)


def test_no_rate_after_status_override_wrong_day_or_corrupt_final():
    events = [
        game(event_id="a", home_team_id=2),
        game(event_id="b", overtime=[[1, 1]]),
        game(event_id="c", observed_at="2026-12-29T06:00:00+00:00"),
        game(event_id="d", quarters=[[25, 26], [27, 21], [21, 21], [True, 33]]),
    ]
    assert periods.aggregate(events, NOW)["games"] == {}


def test_real_counts_never_pool_days_or_markets(tmp_path):
    from scripts.market_lab.catalogue import records

    sample = periods.aggregate([game(), game(event_id="Y")], NOW)
    r = {
        "Quelle": "402558452:1:1",
        "ID": "BB-1",
        "Sport": "Basketball",
        "Partie": "Phoenix Suns Golden State Warriors",
        "Paket": "p",
        "Status": "offen",
        "Titel": "Gesamtzahl. 1. Halbzeit",
        "Auswahl": "99.5 Über",
        "Fehlt / Vorbehalt": "Abschnittsstände fehlen",
    }
    rows = [r, dict(r, Quelle="402558452:1:2", Auswahl="99.5 Unter")]
    folder = tmp_path / "study"
    assert periods.export(folder, rows, sample) == (1, 2)
    assert [(x["W"], x["L"], x["n"]) for x in records(folder / "Abschnitte.csv")] == [
        ("0", "2", "2"),
        ("2", "0", "2"),
    ]
    with pytest.raises(FileExistsError):
        periods.export(folder, rows, sample)
    sample["days"]["NBA"]["2026-12-30"] = 3
    with pytest.raises(ValueError):
        periods.export(tmp_path / "other", rows, sample)
