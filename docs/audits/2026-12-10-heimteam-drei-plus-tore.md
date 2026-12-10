# Team unter 2,5: Ausschlag vom 7.–9. Dezember 2026

**Befund:** Die sichtbaren Hauptkarten verfehlten „Team unter 2,5“ deutlich
häufiger als erwartet. Im breiteren, unverändert modellierten Archiv ist
der Ausschlag kleiner und betrifft in erster Linie Heimteams. Die drei
vorherigen Zeitblöcke zeigen keine anhaltende Unterschätzung.

## Welche Preise und Spiele zählen?

Keine Quoten als Eingabe, kein Renditetest. Geprüft werden nur
`HOME_UNDER_2_5` und `AWAY_UNDER_2_5` mit Modellchance ab 75 %.
Gegenereignis: das exakt bezeichnete Team erzielt in regulärer Spielzeit
drei oder mehr Tore. Erwartete Häufigkeit ist die Summe von `1 − p(unter)`;
offene Spiele zählen nicht zu den entschiedenen Fällen. Zeitachse:
belegter tatsächlicher Anstoß in Europe/Zurich.

### Erste archivierte Hauptkarte

Lesender Aufruf von `consumer_tip_performance.build_consumer_tip_performance_report`
für 30.11.–09.12.2026, geprüft am 10.12. gegen 09:00 Uhr. Es zählen
`first_visible_cards` und die exakt gebundenen Modell- und Ergebnisbelege.
Gerenderte Seiten und die vom Tagesdienst angebotene Standardseite sind
getrennt. Beide stammen aus dem Produktionsarchiv, aber sie haben
unterschiedliche Kandidaten; sie dürfen nicht zusammengezählt werden.

| Beleg | Anstoßdatum | 3+ Tore / entschieden | Erwartet | 95 %-Wilson-Intervall der 3+-Quote |
| --- | --- | ---: | ---: | ---: |
| Gerenderte Hauptkarte | 07.–09.12. | 8/17 (47,1 %) | 18,2 % | 26,2–69,0 % |
| Gerenderte Hauptkarte | 30.11.–06.12. | 3/26 (11,5 %) | 19,9 % | 4,0–29,0 % |
| Standardseite des Dienstes | 07.–09.12. | 8/19 (42,1 %) | 18,8 % | 23,1–63,7 % |
| Standardseite des Dienstes | 30.11.–06.12. | 5/36 (13,9 %) | 20,3 % | 6,1–28,7 % |

Die frühere gerenderte Kohorte enthält zwei weitere offene Fälle; bei
der Standardseite sind es einer bzw. drei. Von den acht jüngsten
Fehltipps auf gerenderten Karten waren sieben im selben Wettbewerb
modelliert und einer auf dem vorläufigen UEFA-Transferpfad. Die Serie B
lieferte 3/4 Fehltipps, aber mit vier Fällen lässt sich keine Liga-Regel
rechtfertigen.

### Breiteres Modellarchiv

Aus `forecast_evidence.db`, identischer Markt und Modellversion
`challenge-engine:legacy-form-strength-joint-calibration-v1`, Policy
`risk-ev-3pct-min-odds-1.20-v2`. Erste zeitlich gültige Revision je
nativem Spiel und Markt vor dem 75-%-Filter, maximal zwei Teamseiten
pro Spiel. Hash-geprüfte Prognose und Endbeleg; widersprüchliche
Teilnehmer, Versionen am gleichen Auswahlzeitpunkt und mehrdeutige
Anstoßbindungen bleiben draußen. Acht Markt-/Spielgruppen mit
widersprüchlichen gespeicherten Anstoßrevisionen ausgeschlossen.
Endstände in `football_form_comparison.db` passen in allen 85 eindeutig
gebundenen jüngsten Vergleichsfällen zum Abrechnungsergebnis.

| Anstoßdatum | Abgerechnete Teamseiten | Spiele | 3+ Tore | Erwartet |
| --- | ---: | ---: | ---: | ---: |
| 07.–09.12. | 87 | 59 | 18 (20,7 %) | 14,5 % |
| 30.11.–06.12. | 275 | 210 | 30 (10,9 %) | 14,1 % |
| 23.–29.11. | 298 | 219 | 39 (13,1 %) | 14,7 % |
| 16.–22.11. | 150 | 122 | 19 (12,7 %) | 13,4 % |

In der jüngsten Stichprobe erzielten **12 von 43 Heimteams** drei oder
mehr Tore (Modell erwartete 6,8 Fälle). Für die Gastseite waren es **6
von 44** (erwartet 5,8). Die jüngste Abweichung insgesamt beträgt
deskriptiv +6,2 Prozentpunkte (95 %-Intervall mit Spielen als Cluster:
−1,8 bis +14,2). Die älteren Blöcke sind Vergleichsdaten, keine unabhängige
Bestätigung einer im jüngsten Block entdeckten Heim-/Auswärts-Hypothese.

## Entscheidung

Keine Änderung am Modell, keine Marktsperre und keine Prozentgrenze
nachjustieren. Im nächsten Vergleich die Heim-/Gastseite sowie gerenderte
Hauptkarten und den Modellbestand wieder getrennt messen. Je Spiel
denselben Vorabstand verwenden und die bereits bekannten Tage nicht als
Bestätigung eines neu gewählten Modells wiederverwenden. Bei erneutem
Sichtbarwerden mit ausreichend zeitlich getrennten Daten die exakte
Teamtorverteilung von Grundmodell und Kalibrierung für dieselben Spiele
vergleichen. Die heute gebundenen Belege liefern die Endprognose, aber
keine vollständigen historischen Teamtorverteilungen für beide Stufen:
Die Ursache lässt sich noch nicht seriös der Form, Torerwartung oder
Kalibrierung zuordnen.

Nur vorhandene Produktionsbelege gelesen. Kein Sportscan, keine
Quotenabfrage, kein Backup, keine Datenbankkopie und keine Öffnung der
separaten 3er-Auswertung.
