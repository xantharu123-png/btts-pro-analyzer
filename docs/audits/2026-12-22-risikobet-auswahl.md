# RisikoBet: Auswahl je Spiel und türkische 1. Lig

22.12.2026 · Ausgangscode `0f37c74` (#234). [Rückblick auf 618 Szenarien](2026-12-22-risikobet-618.md).
Diese Stichprobe betrifft die **damals lokal abrechenbaren, noch offenen** Fußballmärkte,
keine vollständige Anzeige-, Einsatz- oder Renditehistorie.

## Entscheidung vor dem nächsten Spieltag

1. Der RisikoBet-Fußballadapter bildet alle bisher fachlich zulässigen Märkte,
   sortiert absteigend nach unveränderter Modellchance (Gleichstand: Marktschlüssel
   absteigend) und nimmt erst dann die ersten zwei. Kein Bonus für Außenseitersieg.
2. Je Spiel genau eine offene Karte in RisikoBet, weitere zulässige Szenarien
   desselben Spiels und derselben Version eingeklappt. Frühere Tagesdateien
   werden so gruppiert, aber nicht neu modelliert. Spiele weiter nach Startzeit.
3. Doppelchance 1X/X2 gleich gewichtet wie Sieg, Remis, mindestens ein bzw. zwei Tore.
   Die jeweiligen Zulassungskriterien bleiben bestehen, insbesondere beim einfachen
   Tor-Markt der konkrete positive Faktor. Weder Quote noch Einsatz sind ein Rangsignal.
   Bestehende Widerspruchs-, Kontext- und Preisprüfungen bleiben unverändert.
4. Gast-Außenseiter, besonders Liga 204, getrennt prüfen. Keine Sperre oder
   ligaabhängige Schwellen. Die bisherige Gewinnauswahl bei Gästen traf 43/183
   (23,5 %, 95 % Wilson 17,9–30,1 %). Davon außerhalb 204: früh 14/64 statt
   17,53 erwartet, spät 29/108 statt 29,39. Keine stabile generelle Gastkorrektur.
5. **Vorwärtsvergleich**: Fußball `riskobet-football-probability-v4` gegen die
   bisherige interne Auswahl v3. Kein zusätzlicher Abruf, Auftrag oder Zeitgeber.

### Was zählt?

Primär: Treffer pro entschiedenem Spiel. Beide Arme verwenden exakt dieselben
zulässigen Märkte und Wahrscheinlichkeiten **vor** Preis- und Anzeigeprüfung.
Der alte Arm verwendet die ursprünglichen Auswahlgewichte (Sieg 1,20, Remis 1,
Doppelchance 0,45, ≥1 Tor 0,30, ≥2 Tore 0,80). Nur der neue Arm liefert Karten.
Es ist ein Vergleich der Auswahlregel, kein Nachweis, welche Karte ein Nutzer
tatsächlich sah, und keine Buchung. Auch identische Entscheidungen zählen als Paare.

Im normalen Lauf wird der vollständige zulässige Markt-Pool pro Spiel mit beiden
ersten Plätzen in einem internen, nicht ausgespielten Beleg der bestehenden
Snapshot-Struktur festgeschrieben. Zuordnung über Input-Hash, Lauf, Snapshot,
aktuellen Kandidaten und deren Verträge. Ohne belegte Auswahl kein Paar.
Die erste vor Anpfiff abgeschlossene, verifizierte Revision zählt einmal.
Beide Arme werden gegen denselben nativ bestätigten FT-Endstand nach 90 Minuten
aus `football_form_comparison.db` gewertet, ausschließlich bei übereinstimmender
Spiel-ID, Liga, geordneten Team-IDs und Anstoß. Ohne eindeutige Zuordnung
(`unmatched`) oder ohne Endstand (`pending`) kein Punkt für irgendeinen Arm.

`runtime_state/riskobet_selection_latest.json` wird im regulären Fußball-Bericht
geschrieben. Zusätzlich: alte/neue Alleintreffer, Unterschiede, Summe der
erwarteten Treffer und Brier je Regel, Marktverteilung sowie Treffer je Liga
und Heim-/Gastrolle. Niedrigerer Brier bedeutet kleinere quadratische Fehler;
bei anderen Wettarten ist das kein isolierter Beleg einer besseren Kalibrierung.
Die zentrale Frage ist die Differenz der Treffer auf denselben neuen Spielen,
nach Spieltagen getrennt zu überprüfen. Keine Selbstoptimierung.
Der rückblickende Vergleich 99 statt 77 Treffer aus 316 Spielen prüfte nur die
zwei schon gespeicherten Alternativen. Das ist **nicht** das Ergebnis der neuen
Auswahl aus bis zu fünf Märkten.

## Türkei · 1. Lig (API-Football 204, nicht Süper Lig)

Quelle: BetBoy-VPS, Stand 22.12.2026, RisikoBet-Gruppe wie im verlinkten Bericht
und alle gespeicherten `form_pairs` der Liga vom 27.11. bis 21.12.2026,
Anstoß Zürich, `same_competition`, Modell
`challenge-engine:legacy-form-strength-joint-calibration-v1`. Originaldatensatz
geprüft, eindeutige Spiele. 41 Spiele, davon 39 mit bestätigtem FT,
37 mit Außenseiter ab der bestehenden 15-%-Sieggrenze. Außenseiter = kleinere
der beiden Siegchancen bei der damaligen Formmischung. Gleiche Seite und
gleiche Spiele auch für die Kontrollrechnung ohne Form. Keine nachträgliche
Marktergänzung im Archiv. 95-%-Wilson-Intervalle des Sieges; Zeilen überschneiden
sich und sind nicht zu summieren.

| Auswahl | Siege | 95 % | erwartet mit / ohne Form | Remis | Niederlagen |
|---|---:|---:|---:|---:|---:|
| 27.11.–03.12. | 3/9 | 12,1–64,6 % | 2,35 / 2,34 | 3 | 3 |
| 04.–14.12. | 5/18 | 12,5–50,9 % | 4,79 / 4,79 | 2 | 11 |
| 15.–21.12. | 0/10 | 0,0–27,8 % | 2,49 / 2,40 | 2 | 8 |
| Gesamt | 8/37 | 11,4–37,2 % | 9,63 / 9,53 | 7 | 22 |
| davon zuhause | 3/14 | 7,6–47,6 % | 3,63 / 3,88 | 3 | 8 |
| davon auswärts | 5/23 | 9,7–41,9 % | 6,00 / 5,65 | 4 | 14 |
| Sieg-Tipps aus den 618 | 0/15 | 0,0–20,4 % | 3,62 / 3,56 | 2 | 13 |
| andere passende Spiele | 8/22 | 19,7–57,0 % | 6,01 / 5,97 | 5 | 9 |

Die 31 RisikoBet-Märkte der Liga stammen aus 16 Spielen. Nur 15 enthalten einen
Sieg-Tipp. Im 16. lag die Außenseiterchance unter der Sieggrenze. Unter diesen
15 gingen die Auswärtstipps 0/11 (0–25,9 %, 2,53 erwartet, zwei Remis)
und die Heimtipps 0/4 (0–49,0 %, 1,09 erwartet). Torverhältnis 9:39;
acht Außenseiter blieben torlos. Elf Favoriten schossen mindestens zwei Tore.
Sechs Favoriten trafen dreimal oder öfter, gegenüber zwei in den übrigen 22.
Die 8:1- und 6:2-Spiele prägen das Torverhältnis, erklären aber nur zwei
der 13 Niederlagen. Auch die gesamte späte Ligagruppe zeigt das Muster:
9:31 Tore, fünfmal mindestens drei Favoritentore in zehn Spielen.

Doppelchance rein als Ergebnisfrage: 2/15 (13,3 %, 95 % 3,7–37,9 %)
statt 7,26 erwartet in der auffälligen Teilmenge, aber 13/22 (59,1 %,
38,7–76,7 %) statt 11,31 in den anderen Partien. Gesamt 15/37
(40,5 %, 26,3–56,5 %) statt 18,57. Die Formmischung erklärt den Einbruch
nicht: 1X2-Brier (Summe über drei Ausgänge, kleiner besser) über 37 Spiele
0,54944 mit Form, 0,55377 ohne, im späten Abschnitt 0,46502 vs. 0,47043.
Aus den ausgewählten 15 Spielen allein darf man keine stabile Ligaregel
ableiten: offener Restbestand, nachträgliche Auffälligkeit unter 41 Wettbewerben,
wiederkehrende Teams und wenige Spieltage. Die Tore beschreiben den Verlauf,
nicht die Ursache im Kader. Daher beobachten, keine pauschalen Boni oder Sperren.

## Technische Prüfung

* 951 gezielte Tests unter der Standard-Testregel (gate), 597 gezielte
  Tests unter der Produktionsregel (floor), überlappende Mengen. Keine Vollsuite.
* Zusätzlicher breiter floor-Lauf vor den letzten Testergänzungen:
  932 bestanden, 17 Fehler ausschließlich in `test_shared_quote_observations.py`.
  Auf dem unveränderten Codebaum von #234 (`69c1bcee`) dieselbe Datei mit
  denselben 17 Fehlern und 51 bestandenen Tests. Betroffen sind u. a. Ablaufzeiten
  und die Schranke 1,19999999999 im gemeinsamen Preispfad. Kein Wechsel der
  Preisregeln, keine Ausnahmen an den Tests dieses Moduls.
* Prüfung nach dem nächsten regulären Lauf: Laufzeit, Quellstatus, v4-Paare
  und sichtbare Hauptkarten getrennt prüfen. Ein angezeigtes Szenario ist
  nicht zwingend der Erstplatzierte vor dem Preisfilter. Bei neuen Endständen
  `settled`, `unmatched` und beide Alleintreffer gegen die Originalspielstände prüfen.
