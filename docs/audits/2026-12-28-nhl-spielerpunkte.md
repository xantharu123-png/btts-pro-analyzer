# NHL-Spielerpunkte · vorherige Eiszeit als Prognosemerkmal

**Definition:** Mindestens ein Tor oder eine Vorlage desselben Feldspielers bei tatsächlichem Einsatz. Reguläre NHL-Hauptrundenspiele einschließlich Verlängerung. Der entscheidende Penalty im Shootout ist kein Scorerpunkt. Keine Torhüter; kein Einsatz ist weder ein Treffer noch ein Verlust. Kein Nachweis einer tatsächlichen Aufstellung oder einer Wette zum angezeigten Modellwert.

## Daten und Modell

Zeitpunktgebundene, normalisierte Boxscores aus den vorhandenen BetBoy-Läufen, keine neuen Sportabfragen. Ein Spieler ist nur bei fünf bereits archivierten Einsätzen in seiner Rolle (Sturm oder Verteidigung) für denselben Verein mit positiver Eiszeit in den 45 Tagen vor Spielbeginn auswertbar. Die Zahl auf der Karte ist der Mittelwert dieser fünf Einsätze, nicht die tatsächliche oder behauptete zukünftige Eiszeit. Die Gruppengrenzen <14, 14 bis <18, ≥18 Minuten stammen aus dem bestehenden Vorvergleich. Verwendung der Sekundenwerte ohne vorheriges Runden.

Jede Prognose entspricht der Trefferhäufigkeit der jeweiligen Rollen-/Eiszeitgruppe im früheren Abschnitt. Keine Preise im Modell, keine Annahme, dass ähnlich eingesetzte Spieler gleich gut sind. Der Vergleichsmaßstab ist das Rollenmittel des gleichen frühen Bestands ohne weitere Unterteilung.

**Anzeige:** Nur Spieler aus der letzten belegten Mannschaftspartie innerhalb von 14 Tagen, deren letzte erfasste Rolle und Verein übereinstimmen. Die Boxscores müssen bereits zur Eingabezeitgrenze des Teammodells (`input_cutoff_at`) eingegangen sein. Diese Auswahl schätzt die Chance **bei Einsatz**, sie kennt weder die neue Aufstellung noch kurzfristige Ausfälle.

**Datenformat:** Das native Spielerobjekt erhält für Feldspieler das optionale Anzeigefeld `name.default` (Anbieterschreibweise, ggf. Initiale und Nachname). Rein additive Änderung der nativen Projektion; die normalisierten Einsatzdaten bleiben unverändert. Historische Belege ohne Namen lassen sich unverändert nachprüfen und für die Eiszeit verwenden. Namen erscheinen erst mit dem nächsten regulär erfassten, namentlich zuordenbaren Einsatz; bei fehlender oder mehrdeutiger Zuordnung bleibt die Spielerzeile aus. Keine Änderung an Haupttipps, Kombinationen, Preisen oder Abrufen.

## Rückblick

Archiv 07.10.–27.12.2026 (Europe/Zurich), 502 Spiele, 19.138 Spieler-Einsätze mit belegter Eiszeit. Die historische Zielrolle und Teilnahme sind nachträglich bekannt; Vorwerte nur mit vor der Zielpartie vorhandenen Belegen. Zählerzeiten A = bis einschließlich 30.11., B = 01.–27.12.2026. Kein unabhängiger Bestätigungstest: Zeitfenster und deskriptive Zahlen lagen schon vor der Integration vor. Keine historischen SpinBetter-Spielerpreise. Es werden weder Rendite noch ein Nutzen in Kombinationen abgeleitet.

| Rolle | Vorher Ø Minuten | Früh: Treffer / n | Spät: Treffer / n |
|---|---|---:|---:|
| Sturm | unter 14 | 393/1.569 | 317/1.313 |
| Sturm | 14 bis unter 18 | 835/2.059 | 664/1.579 |
| Sturm | ab 18 | 695/1.183 | 527/919 |
| Verteidigung | unter 14 | 27/184 | 27/182 |
| Verteidigung | 14 bis unter 18 | 133/552 | 94/457 |
| Verteidigung | ab 18 | 567/1.667 | 444/1.320 |

Späterer Abschnitt: 5770 Einsätze, Brier-Fehler 0,21552 statt 0,22769 nur mit Rolle (kleiner ist besser). Wilson-95-%-Intervalle der späteren Trefferraten in Tabellenreihenfolge: 21,9–26,5 %, 39,6–44,5 %, 54,1–60,5 %, 10,4–20,7 %, 17,1–24,5 %, 31,1–36,2 %. Deskriptiv: Wiederholte Einsätze desselben Spielers und Mitspieler im selben Spiel sind nicht unabhängig.

Nachrechnung: `python scripts/fit_special_nhl.py PFAD/team-spieler-linien.csv`. Das bestehende Archiv liegt unter `output/spinbetter-20261228/vollkatalog`. Keine personenbezogenen Prognosen oder Preise im Git-Verlauf.
