"""Offline research job: one deterministic full pass, no calls to sport providers."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
from itertools import chain
import re
import json
import math
from pathlib import Path
import sys

from .catalogue import SPORTS, bind, records, review
from .hockey import replay
from .limits import compare
from .panels import panels, key
from .receipts import FLOOR, REV

NAMES = {
    "football": "Fußball",
    "ice_hockey": "Eishockey",
    "basketball": "Basketball",
    "esports": "E-Sport",
    "tennis": "Tennis",
    "volleyball": "Volleyball",
    "handball": "Handball",
    "cricket": "Cricket",
}


PINS = {
    "wettarten-nachpruefung-20261230/basket/neu.csv": "51e18af096fdef72c9f3d2a8bf27b0370a278fe8b51a74e2d31558f4daa602e4",
    "wettarten-nachpruefung-20261230/Auswahlen.csv": "922cea2f18aad24fb5a587440f8e76b5fe87a16ca2cede9fdff57aae2c176162",
    "wettarten-nachpruefung-20261230/Titel.csv": "182f95b158a9913ba42ae117a89e8f0c96a254321f6d2b63b8c0111f61d284dc",
    "wettarten-nachpruefung-20261230/sets/neu.csv": "d64015b00f01a54aebf7d8d462597da823b34c7aa5fe08a0a0e1d34be59353e4",
    "hockey-top5-20261016/source-2023-01.json": "775c0a01368bfc84d80e8cc38c070bdb187afaf1f236b3b9f323507aa5491234",
    "wettarten-audit-20261229/Positionen.csv": "320697f15e3208e015df63a168a27ffe1c45f31357ba50d43794ff46924ec990",
    "wettarten-audit-20261229/NHL.csv": "333b030550eb5d0cee057349edc1d40b8581efc5f31d933ee575e5fa5d5c76cf",
    "wettarten-audit-20261229/BetBoy.csv": "358f19a655b853a0d088242953b53bcd332d8a82a69cc3277dae0db48b53ccaf",
    "spinbetter-20261228/vollkatalog/fussball-zuordnung.csv": "612f783fb2168fca173c144ba856ef53eac54cdb7b737b02b626f15c22798010",
    "spinbetter-20261228/vollkatalog/team-maerkte.csv": "321b7a92401631242f3162f4c9bc8b2756061db017064661db04f257c121cc5e",
    "spinbetter-20261228/vollkatalog/fussball-maerkte.csv": "8810e4cf969e6442c432cab42cf85329c4bf3e197aa534236a77bc31fa52b27a",
    "spinbetter-20261228/vollkatalog/sets-tennis.csv": "cff943c290341cfc52bc4c7d39e147a0086de5d9fb2c3fe22dd7f0beb6dda6b0",
    "spinbetter-20261228/vollkatalog/sets-volleyball.csv": "03b1e1fff3315cc72ee7e7a1935fff1510ded05eb88d7facb49ff2ae390d8807",
    "spinbetter-20261228/vollkatalog/sets-cricket.csv": "8e38b18ac2cde0f829f409c2bf3f6b8eb24e4cb1e2e4ad98ebcae15b16473171",
    "spinbetter-20261228/vollkatalog/sets-esport.csv": "beb7772f14244e705de2b99325590b655e58eaf6018c2c5daa5e04d58c25d325",
}


def check_inputs(root, pins):
    for rel, expected in pins.items():
        with (root / rel).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("changed audit source; review release first: " + rel)


def write_csv(path, rows):
    def safe(v):
        if isinstance(v, str) and v.strip().startswith(("=", "+", "-", "@")):
            if re.fullmatch(r"[+-][0-9]+(?:\.[0-9]+)?", v):
                return v
            return "'" + v
        return round(v, 10) if isinstance(v, float) else v

    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = None
        for r in rows:
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(r), delimiter=";")
                writer.writeheader()
            writer.writerow({k: safe(v) for k, v in r.items()})


def coverage(rows, titles, expected=SPORTS, packages=74, count=42338):
    if (
        Counter(t["Sport"] for t in titles) != expected
        or len({t["Paket"] for t in titles}) != packages
        or len(rows) != count
    ):
        raise ValueError("incomplete catalogue release")
    result = []
    for s in expected:
        group = [q for q in titles if q["Sport"] == s]
        result.append(
            {
                "Sport": s,
                "Titel": len(group),
                "Vollständig": sum(q["direkt"] == int(q["Auswahlen"]) for q in group),
                "Teilweise": sum(0 < q["direkt"] < int(q["Auswahlen"]) for q in group),
                "Testbar": sum(bool(q["n_B"]) for q in group),
                "Ohne Zeitvergleich": sum(not q["n_B"] for q in group),
                "Linien": sum(int(q["Auswahlen"]) for q in group),
                "Direkt": sum(q["direkt"] for q in group),
                "Linien geprüft": sum(q["Spättests"] for q in group),
            }
        )
    return result


def _check(r):
    n, w, k, h = (r[t] for t in ("n", "won", "priced", "priced_won"))
    if not (
        0 <= h <= min(k, w)
        and 0 <= w - h <= n - k
        and 0 <= r["priced_games"] <= min(k, r["games"]) <= n
    ):
        raise ValueError("inconsistent counts")
    if (n and not math.isclose(r["hit"], w / n)) or (not n and r["hit"] is not None):
        raise ValueError("wrong rate")
    if k:
        if (
            not math.isclose(r["roi"], r["profit"] / k)
            or not math.isclose(r["priced_hit"], h / k)
            or r["profit"] + 1e-7 < h * FLOOR - k
            or not math.isfinite(r["profit"])
        ):
            raise ValueError("wrong return")
    elif any(
        r[p] is not None for p in ("profit", "roi", "priced_hit", "roi_low", "roi_high")
    ):
        raise ValueError("missing ROI is not zero")


def validate(d):
    if d["version"] != REV or d["floor"] != FLOOR:
        raise ValueError("unsupported policy")
    total = d["overall"]
    if (
        total["n"] != d["settled"]
        or total["priced"] != d["priced"]
        or d["settled"] > d["models"]
    ):
        raise ValueError("source counts changed")
    for g, idx in (
        ("markets", ("sport", "market", "version", "policy")),
        ("contracts", ("sport", "market")),
        ("sports", ("sport",)),
    ):
        rows = d[g]
        if len({tuple(r[k] for k in idx) for r in rows}) != len(rows):
            raise ValueError("duplicate aggregate")
        if g != "markets":
            parts = defaultdict(list)
            for row in d["markets"]:
                parts[tuple(row[k] for k in idx)].append(row)
            if len(parts) != len(rows):
                raise ValueError("missing aggregate identity")
            for row in rows:
                matches = parts.get(tuple(row[k] for k in idx))
                if not matches or any(
                    not math.isclose(
                        sum(part[k] or 0 for part in matches), row[k] or 0, abs_tol=1e-6
                    )
                    for k in (
                        "n",
                        "won",
                        "priced",
                        "priced_won",
                        "profit",
                        "late_n",
                        "late_won",
                        "late_priced",
                        "late_priced_won",
                        "late_profit",
                    )
                ):
                    raise ValueError("aggregate identity mismatch")
        for r in [total, *rows]:
            _check(r)
            _check(
                {k[5:]: v for k, v in r.items() if k.startswith("late_")}
                | {"games": r["late_n"]}
            )
        for p in ("", "late_"):
            for k in ("n", "won", "priced", "priced_won", "profit"):
                field = p + k
                if not math.isclose(
                    sum(r[field] or 0 for r in rows), total[field] or 0, abs_tol=1e-6
                ):
                    raise ValueError("missing aggregate: " + field)


def contracts(rows, source, d):
    codes = {}
    for m in source:
        ref = ":".join(m[k] for k in ("id", "gruppe", "wahl"))
        if ref in codes:
            raise ValueError("duplicate crosswalk")
        codes[ref] = m
    matches = defaultdict(set)
    for r in rows:
        f = codes.get(r["Quelle"])
        code = None
        if (
            r["Sport"] == "Fußball"
            and r["Status"] == "direkt"
            and f
            and f["status"] == "geprüft"
            and r["Zählung"].split(" · ", 1)[0] == f["basis"] + " / FT"
        ):
            code = key(f)
        r["BetBoy-Vertrag"] = code or ""
        if code:
            matches["football", code].add(r["ID"])
    return [
        {"Markt-IDs": ", ".join(sorted(matches[r["sport"], r["market"]])), **r}
        for r in d["contracts"]
    ]


def research(q):
    if q["p_A"] is None:
        reason, action = "Datenlücke", q["Lücke"] or "Frühe Vergleichsperiode fehlt"
    elif not q["n_B"]:
        reason, action = "Entscheidung fehlt", "Weitere abgerechnete Fälle"
    elif q["Brier_B"] is None:
        reason, action = (
            "Teilentscheidungen",
            "Halbe Einsätze separat mit Preisen vergleichen",
        )
    else:
        reason = "Zeitvergleich"
        p = q["p_A"]
        if not q["Wilson_B_unten"] <= p <= q["Wilson_B_oben"]:
            action = "Abweichung auf neuen Spielen prüfen"
        else:
            action = "Unabhängig auf weiteren Spielen messen"
    return {"Typ": reason, "Nächster Test": action}


def price_panel(rows):
    result = []
    for r in rows:
        n, k, w, h = map(int, (r["Entschieden"], r["Preis n"], r["W"], r["Preis W"]))
        if not (0 <= h <= min(k, w) and 0 <= w - h <= n - k):
            raise ValueError("bad external counts")
        if k:
            net = float(r["Einheiten"])
            if (
                not math.isfinite(net)
                or net + 1e-6 < h * FLOOR - k
                or not math.isclose(net / k, float(r["ROI"]), abs_tol=1e-6)
            ):
                raise ValueError("external ledger mismatch")
        elif r["ROI"] or r["Einheiten"]:
            raise ValueError("unpriced external ROI")
        result.append(r)
    return result


def pct(v):
    return "–" if v is None else f"{100 * float(v):.1f} %".replace(".", ",")


def span(a, b):
    return "–" if a is None else f"{pct(a)} bis {pct(b)}"


def safe(v):
    return (
        str(v or "")
        .replace("|", "¦")
        .replace("\n", " ")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def ratio(w, n):
    return "–" if not n else f"{w:g}/{n:g}"


def md(path, lines):
    with path.open("x", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def queue(titles):
    """Research allocation only. Equal turns per sport, priorities inside sports."""
    groups = defaultdict(list)
    for t in titles:
        groups[t["Sport"]].append(t)
    ordered = []
    for s, group in groups.items():
        for j, t in enumerate(sorted(group, key=lambda x: (-(x["n_A"] or 0), x["ID"]))):
            ordered.append(
                {
                    "Runde": j + 1,
                    "Sport": s,
                    **{
                        k: t.get(k)
                        for k in (
                            "ID",
                            "Paket",
                            "Titel",
                            "Auswahl",
                            "n_A",
                            "Typ",
                            "Nächster Test",
                            "Lücke",
                        )
                    },
                }
            )
    return sorted(ordered, key=lambda x: (x["Runde"], x["Sport"]))


def discoveries(markets):
    return [
        r
        for r in markets
        if r["gain_holm"] is not None
        and r["gain_holm"] <= 0.05
        and (r["gain_low"] > 0 or r["gain_high"] < 0)
    ]


def classify(titles, items, sections):
    """One primary classification per title; preserve position-level qualifications."""
    titles = list(titles)
    by_id = {r["ID"]: r for r in titles}
    lines = {(r["ID"], r["Quelle"]) for r in items}
    if len(by_id) != len(titles) or len(lines) != len(items):
        raise ValueError("duplicate titles or lines")
    counts = Counter(r["ID"] for r in items if r["Zeitvergleiche"])
    extra = Counter()
    for s in sections:
        if (s["ID"], s["Quelle"]) not in lines or by_id[s["ID"]][
            "Sport"
        ] != "Basketball":
            raise ValueError("unbound basketball observation")
        extra[s["ID"]] += 1
    labels = {
        "direkt": "Direkt",
        "zeit": "Annahme mit Zeitvergleich",
        "abschnitt": "Abschnittszählung",
        "bedingt": "Annahme ohne Zeitvergleich",
        "Teilgrenze": "Nur Grenzen",
        "nur Vergleich": "Nur Vergleich",
        "offen": "Offen",
    }
    grouped = defaultdict(Counter)
    table = []
    for k, t in by_id.items():
        kind = t["Stufe"]
        if kind == "bedingt" and counts[k]:
            kind = "zeit"
        elif kind == "offen" and extra[k]:
            kind = "abschnitt"
        grouped[t["Sport"]][kind] += 1
        table.append(
            {
                **{x: t[x] for x in ("Sport", "Paket", "ID", "Titel", "Auswahlen")},
                "Befund": labels[kind],
                "Linien direkt": t.get("direkt", ""),
                "Linien unter Annahme geprüft": counts[k],
                "Linien Abschnittszählung": extra[k],
                "Hauptlücke im Ausgangskatalog": t["Hauptgrund heute"],
            }
        )
    return table, grouped, labels


def overview(folder, titles, items, sections):
    table, grouped, labels = classify(titles, items, sections)
    extra = bool(sections)
    write_csv(folder / "Forschungsstand.csv", table)
    page = [
        "# Forschungsstand je Wettart",
        "",
        f"[Alle {len(table)} Wettarten](Forschungsstand.csv) · [Treffer und Rendite ab 1,20](Bericht.md) · [Grenzen und Regeln](Grenzen.md)",
        "",
        "| Sport | Titel | " + " | ".join(labels.values()) + " |",
        "|---|---:|" + "---:|" * len(labels),
    ]
    for sport, group in [
        *grouped.items(),
        ("Gesamt", sum(grouped.values(), Counter())),
    ]:
        page.append(
            f"| {sport} | {sum(group.values())} | "
            + " | ".join(str(group[k]) for k in labels)
            + " |"
        )
    page.extend(
        [
            "",
            "Jeder Titel zählt einmal. Direkt: mindestens eine exakt auswertbare Linie. "
            "Eine Annahme betrifft z. B. die Zuordnung eines Spielers oder eine ungeklärte Abrechnungsregel. "
            "Abschnittszählungen sind beobachtete Häufigkeiten ohne frühen/späten Modelltest. "
            "Nur Grenzen: Ausgang teilweise unbekannt. Nur Vergleich: andere Wettbewerbe oder nicht passender Kontext.",
            "",
            "Offen bedeutet, dass im vorhandenen Archiv kein passender Beleg für diese Wettart vorliegt. "
            "Kein zusätzlicher Sportabruf, keine Übertragung von Preisen zwischen Spielen.",
        ]
    )
    if extra:
        page.extend(
            ["", "[Viertel und Halbzeiten im Basketball](Basketball/Basketball.md)"]
        )
    md(folder / "Uebersicht.md", page)


def write_limits(folder, result):
    items, scenarios, changes = result
    for name, rows in zip(
        ("Restbefunde", "Szenarien", "Regelvergleich"), result, strict=True
    ):
        write_csv(folder / (name + ".csv"), rows)
    stats = {}
    for sport in SPORTS:
        sample = [r for r in items if r["Sport"] == sport]
        rules = [r for r in changes if r["Sport"] == sport]
        stats[sport] = dict(
            conditional=sum(r["Status"] == "bedingt" for r in sample),
            tested=sum(r["Zeitvergleiche"] > 0 for r in sample),
            partial=sum(r["Status"] == "Teilgrenze" for r in sample),
            variants=sum(r["Szenarien"] for r in sample),
            uncertain=len({r["Quelle"] for r in rules}),
            switch=len({r["Quelle"] for r in rules if r["Seitenwechsel"]}),
        )
    return stats


def limits_page(folder, stats, result, titles):
    items, scenarios, changes = result
    tested = [r for r in items if r["Zeitvergleiche"]]
    known = {t["ID"] for t in titles if t["Spättests"]}
    new = len({r["ID"] for r in tested} - known)
    partial = [r for r in items if r["Status"] == "Teilgrenze"]
    narrow = sum(r["Obergrenze"] - r["Untergrenze"] <= 0.100000000001 for r in partial)
    count = Counter(r["Status"] for r in items)
    lines = [
        "# Wo die historische Antwort von Annahmen abhängt",
        "",
        f"Von {len(items)} nicht direkt prüfbaren Auswahlen haben {len(tested)} einen "
        f"frühen und einen späten Vergleich unter einer Annahme. Darunter sind {new} Titel "
        "ohne direkten Zeitvergleich. Sie erhöhen weder die Zahl exakt geprüfter Titel noch die Rendite.",
        "",
        "| Sport | Bedingt | Davon zeitlich geprüft | Szenarien | Mehrere Lesarten | Wechsel um 50 % | Teilergebnisse |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    columns = ("conditional", "tested", "variants", "uncertain", "switch", "partial")
    for sport, row in stats.items():
        lines.append(
            f"| {sport} | " + " | ".join(str(row[key]) for key in columns) + " |"
        )
    lines.extend(
        [
            "",
            f"[{len(scenarios)} Szenarien](Szenarien.csv) · [{len(changes)} Regelvergleiche](Regelvergleich.csv) · [Alle Restbefunde](Restbefunde.csv)",
            "",
            "Gezählt wird pro Angebotszeile. Szenarien sind alternative Regeln, keine zusätzlichen Spiele. "
            "Die letzte verfügbare Periode steht je Regel einmal in der Tabelle. Frühere, nicht überlappende "
            "Perioden derselben Quelle und Regel bilden A. Bei Archivteilung stehen A und B separat neben der Gesamtsumme. "
            "p_A und Brier wie im Hauptbericht; Wilson 95 % für binäre B-Entscheidungen. Anteile 0 bis 1. "
            "B ohne Auswertung, wenn kein Vergleich möglich ist.",
            "",
            "Ein Wechsel heisst: je nach Annahme weniger bzw. mehr als die Hälfte der entschiedenen Einsätze gewonnen. "
            "Verglichen werden nur gleiche Quelle, Zeitraum und Fallzahl. Das garantiert ohne Fall-IDs keine identischen "
            "Spiele. Die 50 % sind keine Gewinnschwelle. Keine Auswahl der im Nachhinein besseren Regel.",
            "",
            f"**Teilergebnisse:** {len(partial)} Auswahlen, bei {narrow} sind die Grenzen höchstens zehn Prozentpunkte "
            "auseinander. Vollständige Treffer plus halbe Gewinne geteilt durch entschiedene Einsatzanteile; "
            "Unbekannte einmal als volle Verluste, einmal als volle Gewinne. Das sind logische Grenzen, keine Konfidenzintervalle.",
            "",
            f"**Andere Wettbewerbe:** {count['nur Vergleich']} Zeilen nur zur Einordnung. "
            f"**Offen:** {count['offen']} Zeilen ohne abrechenbaren Beleg. Keine Ersatzwerte.",
            "",
            "[Zum Forschungsbericht](Bericht.md)",
        ]
    )
    md(folder / "Grenzen.md", lines)
    return new


def pages(folder, summary, titles, d, bench, nhl, extra):
    a, b, c, cut = d["window"]
    total = d["overall"]
    main = [
        "# BetBoy · Forschungsbericht",
        "",
        "[Stand aller Wettarten einschliesslich Teilergebnissen](Uebersicht.md)",
        "",
        f"SpinBetter-Stichprobe 28.12.2026 · {len(titles)} Titel · {sum(r['Linien'] for r in summary)} Auswahlen · 74 Pakete. "
        "Ein Markt kann in mehreren Spielen vorkommen. Alle Seiten stammen aus dem Archiv, kein Abruf.",
        "",
        "## 1 · Welche Varianten sind überhaupt testbar?",
        "",
        "Sport öffnen für jede einzelne Wettart. Voll/Teil = alle/einige Auswahlen exakt abrechenbar. Testbar = Vertreter aus der früheren Periode A mit Entscheidung in B. "
        "Vergleichsreihen = zusätzliche historische Bedingungen, keine zusätzlichen Tipps.",
        "",
        "| Sport | Titel | Voll | Teil | Testbar | Ohne Zeitvergleich | Getestete Linien / alle | Vergleichsreihen |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for i, r in enumerate(summary, 1):
        sport = r["Sport"]
        doc = f"Sport-{i}.md"
        main.append(
            f"| [{sport}]({doc}) | {r['Titel']} | {r['Vollständig']} | {r['Teilweise']} | {r['Testbar']} | {r['Ohne Zeitvergleich']} | {r['Linien geprüft']}/{r['Linien']} | {extra[sport]} |"
        )
        lines = [
            f"# {sport} · {r['Titel']} Wettarten",
            "",
            "[Gesamtübersicht](Bericht.md) · [Alle Varianten](Auswahlen.csv) · [Abrechnung und Lücken](Titel.csv)",
            "",
            "Eine Forschungsfrage pro Titel nach früheren Daten; keine Tippempfehlung. Alle Linien werden separat geprüft. "
            "A = frühe Häufigkeit mit Glättung, B = späterer Einsatzanteil ohne Rückgaben. Teilentscheidungen (*) als halbe Einsätze ohne Binärintervall. "
            "Keine historischen SpinBetter-Preise; unabhängige BetBoy-Verträge siehe [Preisvergleich](Vertraege.csv).",
            "",
            "| ID | Markt | Varianten B/alle | Vertreter | p A | B W/n | B | 95 % Wilson | Nächste Prüfung / Hindernis |",
            "|---|---|---:|---|---:|---:|---:|---|---|",
        ]
        for t in titles:
            if t["Sport"] != sport:
                continue
            n = t["n_B"]
            w = (t["W_B"] or 0) + (t["HW_B"] or 0) / 2
            part = " *" if n and t["Brier_B"] is None else ""
            lines.append(
                f"| {t['ID']} | {safe(t['Titel'])} | {t['Spättests']}/{t['Auswahlen']} | {safe(t['Auswahl']) or '–'} | {pct(t['p_A'])} | {ratio(w, n)}{part} | {pct(t['Anteil_B'])} | {span(t['Wilson_B_unten'], t['Wilson_B_oben'])} | {safe(t['Nächster Test'])} |"
            )
        md(folder / doc, lines)
    main.extend(
        [
            "",
            f"**{sum(t['Testbar'] for t in summary)} Titel** mit nachrechenbarem Zeitvergleich. "
            "Keine Übertragung einer heutigen Quote auf alte Spiele. Nichts davon ist ein Live-Tipp.",
            "",
            "[Sämtliche Auswahlen und Rohzähler](Auswahlen.csv) · [Alle Titel und offene Schritte](Titel.csv) · [Vergleichsreihen je Kontext](Vergleich.csv)",
            "",
            "[Nicht direkt zählbare Auswahlen: Zeitvergleiche, Bandbreiten und Regelvarianten](Grenzen.md)",
            "",
            "## 2 · Tatsächlich vorher berechnete BetBoy-Prognosen",
            "",
            f"Spielbeginn {a} bis vor {c} (Zürich), Schnitt {b}, Belegschluss {cut}. Erste Entscheidung pro Spiel und Marktschlüssel. "
            "Nicht auf angezeigte Tipps beschränkt; keine Kontobilanz. Erster Abruf, bei Gleichstand erste Buch-ID in Textsortierung. "
            "Nur wenn genau dieser Preis im Archiv als spielbar markiert war, zeitlich passte und mindestens 1,20 betrug. "
            "Kein Wechsel zum anderen Anbieter. Das Archiv kennzeichnet meist nur die beste spielbare Quote: die Teilmenge ist selektiv. "
            "Bei Mehrfachmärkten sind die Ausgänge abhängig.",
            "",
            "| Sport | Spiele | W/n | Treffer | Ø Prognose | Spiele mit Preis | W/n ab 1,20 | Treffer ab 1,20 | Netto | Rendite | 95 % nach Tagen |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for s in d["sports"] + [dict(total, sport="Zusammen")]:
        name = NAMES.get(s["sport"], s["sport"])
        main.append(
            f"| {name} | {s['games']} | {ratio(s['won'], s['n'])} | {pct(s['hit'])} | {pct(s['mean_p'])} | {s['priced_games']} | {ratio(s['priced_won'], s['priced'])} | {pct(s['priced_hit'])} | {s['profit'] if s['priced'] else '–'} | {pct(s['roi'])} | {span(s['roi_low'], s['roi_high'])} |"
        )
    main.extend(
        [
            "",
            "1 Einheit je Auswahl. 95-%-Bereich aus 1.000 Wiederholungen ganzer Spieltage, erst ab zehn Tagen. "
            "Unbelegte Preise sind keine Nullrendite. Die gespeicherten Preise sind nicht zwingend von SpinBetter. "
            "Die IDs in der Vertragstabelle bezeichnen nur dieselbe Wettregel, nicht dasselbe Angebot.",
            "",
            "[Markt und Rendite](Vertraege.csv) · [Modellfassungen](Modelle.csv) · [Preise und Treffer im Detail](Preise.md)",
            "",
            "## 3 · Frühere Veröffentlichungen und Sondervergleich",
            "",
            "Vom 29.11. bis 28.12.2026, Ergebnisgrenze 29.12. 15 Uhr UTC. Erste Standardkarte nach striktem Preiszeitvergleich oder tatsächlich protokollierte Ausgabe (Handball, Volleyball). Nicht zu Abschnitt 2 addieren.",
            "",
            "| Sport | W/n | Anteil | 95 % | W/n ab 1,20 | Netto | Rendite |",
            "|---|---:|---:|---|---:|---:|---:|",
        ]
    )
    for r in bench:
        if r["Markt"] != "Alle" or r["Liga-ID oder Version"] != "Alle":
            continue
        unit = r["Einheiten"] or "–"
        label = (
            "Nur Standardkarten gesamt"
            if r["Sport"] == "gesamt"
            else r["Sport"] + " · " + r["Fläche"]
        )
        main.append(
            f"| {label} | {r['W']}/{r['Entschieden']} | {pct(r['Trefferquote'] or None)} | {r['Wilson 95']} | {ratio(int(r['Preis W']), int(r['Preis n']))} | {unit} | {pct(r['ROI'] or None)} |"
        )
    main.extend(
        [
            "",
            "[Ausgaben nach Sport und Wettart](Karten.csv) · [NHL-Paarvergleich](NHL.csv) vom 27.–29.12. (14 entschiedene Spiele, Stand 29.12. 15 Uhr UTC). Keine Addition von Teilmengen.",
            "",
            "## 4 · Prüfregeln",
            "",
            "A: Erfolge und Misserfolge jeweils um eins ergänzt. Pro Titel die Auswahl mit bester früherer Wilson-Untergrenze voller Treffer; bei Gleichstand grössere Datenbasis, dann Quell-ID. "
            "Auch die übrigen Varianten laufen mit. Die Kennzeichnung der offenen Märkte ist kein Verlust. Vergleichsgruppen fremder Ligen bleiben getrennt.",
            "",
            "Auf denselben späteren Partien: Brier = mittlerer quadratischer Fehler (kleiner ist besser). Positiver Vorsprung = Modell besser als seine frühe Basis. "
            "Zusatzprüfung: erstes Ergebnis je Modellfassung und Markt, geglättete frühere Ergebnisse je 10-Prozentpunkt-Band gegen Original. "
            "Alle Vergleiche sind explorativ. Bei vielen gleichzeitigen Vergleichen können auffällige Einzelwerte zufällig entstehen. Kein Gewinnnachweis.",
            "",
            "Die Ergebnisdateien enthalten Dezimalanteile (0,7 = 70 %). Leere Felder bedeuten nicht messbar. Die frühere und spätere Periode sind je Sport und Archiv unterschiedlich.",
        ]
    )
    ntest = sum(
        r[k] is not None
        for r in d["markets"]
        for k in ("gain_holm", "calibration_holm")
    )
    selected = discoveries(d["markets"])
    main[3:3] = [
        "[Forschungsreihenfolge](Reihenfolge.csv) · je Runde eine Frage pro Sportart mit offenem Bestand, zuerst die grösste frühere Stichprobe. Alle Varianten werden unabhängig davon gerechnet.",
        "",
        "### Was sich bei echten BetBoy-Prognosen vom frühen Durchschnitt unterscheidet",
        "",
        f"{ntest} auswertbare Vergleiche über Modellfassungen und Kalibrierungen, einschliesslich möglicher Verschlechterungen. "
        "Zweiseitiger Vorzeichentest auf Tagessummen der Fehlerdifferenzen ab zehn Tagen ohne Gleichstände, Holm-Korrektur über beide Testreihen. "
        "Die Tabelle nennt Originalmodelle gegenüber früherer Grundhäufigkeit bei korrigiertem p ≤ 0,05 und einem nach Tagen berechneten 95-%-Bereich ohne null. "
        "Nur ein Prüfhinweis: keine unabhängige Bestätigung, keine Auswahl nach Preis. Die Auswertung der Kalibrierungen steht in Modelle.csv.",
        "",
        "| Markt | Frühe Fälle | Später W/n | Treffer | Ø Modell | Brier-Vorsprung (95 %) | p korrigiert | W/n ab 1,20 | Rendite |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        *[
            f"| {NAMES.get(r['sport'], r['sport'])} · {safe(r['market'])} · {safe(r['version'])} · {safe(r['policy'])} | {r['base_n']} | {r['late_won']}/{r['late_n']} | {pct(r['late_hit'])} | {pct(r['late_p'])} | {r['gain']:.4f} ({r['gain_low']:.4f} bis {r['gain_high']:.4f}) | {r['gain_holm']:.4f} | {ratio(r['late_priced_won'], r['late_priced'])} | {pct(r['late_roi'])} |"
            for r in selected
        ],
        *([] if selected else ["| Kein Befund | – | – | – | – | – | – | – | – |"]),
        "",
    ]
    md(folder / "Bericht.md", main)
    prices = [
        "# Preisvergleich nach Wettregel",
        "",
        "[Übersicht](Bericht.md) · Marktkennungen aus BetBoy. Nur Modellbelege aus derselben Forschungsreihe. Kein Ranking nach Quoten oder Rendite.",
        "",
        "| Sport | Markt | W/n alle | Treffer | W/n ab 1,20 | Treffer ab 1,20 | Netto | Rendite | Preistage |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in d["contracts"]:
        prices.append(
            f"| {NAMES.get(r['sport'], r['sport'])} | {safe(r['market'])} | {r['won']}/{r['n']} | {pct(r['hit'])} | {ratio(r['priced_won'], r['priced'])} | {pct(r['priced_hit'])} | {r['profit'] if r['priced'] else '–'} | {pct(r['roi'])} | {r['price_days']} |"
        )
    prices.extend(
        [
            "",
            "## NHL – anderer Zeitraum und andere Spiele",
            "",
            "In den 14 abgerechneten Spielen wurden die Preisreihen für den Paarvergleich je beim gleichen Anbieter bestimmt. Ø Rendite in der Paarung bezieht sich nur auf die Schnittmenge, nicht auf alle bepreisten Spiele.",
            "",
            "| Modellrichtung | W/n alle | W/n ab 1,20 | Treffer ab 1,20 | Rendite | Paare | Rendite Markt | Rendite Sieg |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in nhl:
        label = (
            r["Modellrichtung"]
            .replace("pick:", "Favorit ")
            .replace("other:", "Gegenseite ")
            .replace("over:", "über ")
            .replace("under:", "unter ")
            .replace("total:", "Gesamt ")
            .replace("winner", "Favoritensieg")
            .replace("double", "Favorit oder Remis")
            .replace("both:yes", "Beide mindestens 2 Tore")
        )
        prices.append(
            f"| {label} | {r['W']}/{r['Entschieden']} | {ratio(int(r['Preis W']), int(r['Preis n']))} | {pct(r['Preis Trefferquote'] or None)} | {pct(r['ROI'] or None)} | {r['Paare']} | {pct(r['Paar ROI'] or None)} | {pct(r['Paar ROI Sieger'] or None)} |"
        )
    md(folder / "Preise.md", prices)


def run(root, receipts, out, *, basketball=None):
    check_inputs(root, PINS)
    raw = root / "wettarten-nachpruefung-20261230"
    old = root / "wettarten-audit-20261229"
    v = root / "spinbetter-20261228/vollkatalog"
    if out.exists():
        raise FileExistsError(out)
    positions = list(records(raw / "Auswahlen.csv"))
    bind(records(old / "Positionen.csv"), positions)
    splits = replay(root, positions, conditional=True)
    lines, titles = review(
        records(raw / "Titel.csv"),
        positions,
        splits=splits,
        history=records(raw / "sets/neu.csv"),
    )
    limits = compare(
        positions,
        chain(records(raw / "sets/neu.csv"), records(raw / "basket/neu.csv")),
        splits,
    )
    catalogue = list(records(raw / "Titel.csv"))
    sections = []
    if basketball is not None:
        from .basket_sections import measure, write_sections

        if str(basketball) == "-" and str(receipts) == "-":
            raise ValueError("stdin cannot carry both evidence sources")
        payload = json.loads(
            sys.stdin.read()
            if str(basketball) == "-"
            else basketball.read_text(encoding="utf-8-sig")
        )
        sections = [s for r in positions if (s := measure(r, payload)) is not None]
    del positions
    info = coverage(lines, titles)
    for q in titles:
        q.update(research(q))
    # Only now admit price-backed evidence, in separate tables.
    d = json.loads(
        sys.stdin.read()
        if str(receipts) == "-"
        else receipts.read_text(encoding="utf-8-sig")
    )
    validate(d)
    links = contracts(lines, records(v / "fussball-zuordnung.csv"), d)
    bench = price_panel(
        r for r in records(old / "BetBoy.csv") if r["Fläche"] in ("Strikt", "Render")
    )
    nhl = price_panel(records(old / "NHL.csv"))
    out.mkdir(parents=True, exist_ok=False)
    if basketball is not None:
        write_sections(out / "Basketball", sections, payload)
    overview(out, catalogue, limits[0], sections)
    extra = Counter()

    def checked():
        for x in panels(v):
            extra[x["Sport"]] += 1
            yield x

    write_csv(out / "Vergleich.csv", checked())
    if extra.keys() != SPORTS.keys():
        raise ValueError("missing control sport")
    for s in info:
        s["Zusatzvergleiche"] = extra[s["Sport"]]
    for name, data in (
        ("Sportarten", info),
        ("Titel", titles),
        ("Auswahlen", lines),
        ("Reihenfolge", queue(titles)),
        ("Vertraege", links),
        ("Modelle", d["markets"]),
        ("Karten", bench),
        ("NHL", nhl),
    ):
        write_csv(out / (name + ".csv"), data)
    stats = write_limits(out, limits)
    limits_page(out, stats, limits, titles)
    pages(out, info, titles, d, bench, nhl, extra)
    return dict(
        titles=len(titles),
        lines=len(lines),
        representatives=sum(r["Testbar"] for r in info),
        tested=sum(r["Linien geprüft"] for r in info),
        panels=dict(extra),
        receipts=d["overall"],
        diagnostics=d["diagnostics"],
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--root",
        type=Path,
        required=True,
        help="BetBoy output parent with the archived releases",
    )
    p.add_argument(
        "--receipts",
        type=Path,
        required=True,
        help="Aggregate JSON from receipts.py or - for stdin",
    )
    p.add_argument(
        "--out",
        type=Path,
        required=True,
        help="New output directory (never overwritten)",
    )
    p.add_argument(
        "--basketball",
        type=Path,
        help="Optional archived section histograms, or - for stdin",
    )
    args = p.parse_args()
    print(
        json.dumps(
            run(args.root, args.receipts, args.out, basketball=args.basketball),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
