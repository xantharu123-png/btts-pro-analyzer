# BetBoy: Produktionsaudit am 10. Dezember 2026

Stichtag rund 11:20 Uhr Europe/Zurich, Produktivbasis `c1a7d45`.
Nur vorhandene Lauf-, Archiv- und Preisbelege; kein Extra-Scan, neuer
Quotenabruf, geöffnetes Livefenster, Backup oder Datenbankexport.
Die getrennte 3er-Auswertung bleibt geschlossen.

## Angezeigte Hauptkarten und Abrechnung

Erste tatsächlich gerenderte automatische Hauptkarte je Spiel,
7.–9. Dezember (vollständig vergangene Kalendertage, tatsächlicher
belegter Spielstart soweit vorhanden). Nur exakt an originale
Prognose und Terminalbeleg gebundene Gewinne und Verluste zählen.
Insgesamt 70 solche Hauptkarten, 64 entschieden, 0 fehlende Bindungen
oder Integritätsfehler. Die vom Nachtlauf vorbereitete Standardseite
und der gesamte Modellkatalog sind andere Stichproben.

| Sport | Treffer / entschieden | Offen | 95 %-Wilson für Trefferquote |
| --- | ---: | ---: | ---: |
| Fußball | 30/48 (62,5 %) | 0 | 48,4–74,8 % |
| Eishockey | 5/13 (38,5 %) | 0 | 17,7–64,5 % |
| E-Sport | 0/3 (0 %) | 6 | 0,0–56,1 % |
| Gesamt | 35/64 (54,7 %) | 6 | 42,6–66,3 % |

Alle sechs offenen E-Sport-Fälle waren im nativen Archiv nach
der Erfassung wegen geändertem Starttermin gesperrt. Kein Ergebnis
auf revidierte Originalprognosen übertragen, nicht als Verlust oder
`VOID` zählen. In der Auswertung separat als nicht abrechenbar
erklären. Im betrachteten Zeitfenster keine belegten gerenderten Tennis-,
Basketball- oder Handball-Hauptkarten; das bedeutet nicht null Modellzeilen.
Einen Treffer für Eishockey am 10.12. belegt, Tag noch nicht abgeschlossen.

## Reguläre Läufe und Abdeckung

- **Fußball:** Der 03:35-Lauf des 10.12. scheiterte noch vor PR #202 am
  leeren Kontext-Batch. 42 gefunden, 41 modelliert, 156 veröffentlichte
  Modellzeilen im Artefakt, kein Folgetag. Der um 09:15 Uhr
  veröffentlichte Planer-Fix besteht den lesenden Replay mit genau
  diesem alten Pool. Er schreibt keine frühere Tagesdatei um. Erster
  frischer regulärer Nachweis: 11.12. um 03:35 Uhr.
- **Quoten/E-Sport:** Regulärer Quotenlauf 09:15 Exit 0 und 193 Quoten
  ohne Betriebsfehler; regulärer E-Sport-Lauf Exit 0.
- **Handball:** Alle fünf Ligen haben frische Endstandsarchive (96
  ES, 134 DE, 112 DK, 104 FR, 82 HU in Saison 2026). Für den 10.12.
  vier lesbare Modellkarten (je zwei DK und DE), davon zwei mit
  passenden Preisen (DE), genau eine tatsächlich protokolliert und
  zum Zeitpunkt der Prüfung noch offen. Die beiden DK-Preisbelege
  waren veraltet. 4.–6.12.: 14/19 der tatsächlich gerenderten Karten
  trafen (95 %-Wilson 51,2–88,2 %); 7.–9.12. keine Anzeige erfasst.
- **Basketball:** ESPN NBA lieferte vom 6.–10.12. im laufenden Setup
  HTTP 403. EuroLeague lieferte sechs RisikoBet-Snapshots sowie
  zwölf heutige und acht morgige Wettfinder-Modellzeilen. Leere
  NBA-Auswahl nicht als spielfreien Tag einordnen.
- **Eishockey:** Elf modellierte NHL-Spiele in der Nacht; der
  festgelegte Nacht-Zeitraum zählt sie zum laufenden Tag. DEL:
  eine aktuelle Partie im RisikoBet-Bestand, aber null passende
  Endstände/Teamhistorie; API-Hockey-Saisonabrufe liefern Tariffehler.
  Keine Zahlen aus anderen Ligen einsetzen und keine Schwelle senken.
- **Tennis:** Datenrefresh läuft durch. Der reguläre Prognosejob
  scheiterte vom 05.–10.12. jeweils bei Spielplan bzw. Ergebnissen.
  Am 10.12. keine neuen Prognosen und im alten Journal nur `HTTPError`
  für ATP/WTA. Der konkrete Status ist nicht rückwirkend belegt.
- **Live:** Keine vorliegende Forschungs-DB und keine protokollierten
  Ticker-Detailabrufe nach dem Livegang von #201 am 05.12., 22:26 Uhr.
  Die letzten 44 dokumentierten Detailabrufe mit HTTP 200 waren davor.
  Der installierte Parser und Writer verarbeiteten offline eine
  synthetische Probe im RAM – Softwarebeleg, keine echte Messung. Der
  lesende Bericht enthält 0 durch Endbelege qualifizierte Spiele je
  Zweig. Kein Defekt am Writer reproduziert; keine Backtest-Schwelle
  erreicht. Die Datenaufnahme bleibt an den normalen aktiven Tab gebunden.

## Gezielte Korrekturen

1. Die Tennis-Fehlerdiagnose protokolliert bei vorhandener HTTP-Antwort
   den numerischen Fehlerstatus. Wenn Primärquelle und Ersatzabruf
   gemeinsam scheitern, bleiben beide Ursachen sowie valide Teilmatches
   erhalten. Keine URLs, Rohantworten oder Ausnahmetexte. Fallback,
   Zahl der Abrufe, ein belegter leerer Spielplan und der Fehler-Exit
   bleiben unverändert. Das repariert die Diagnose, nicht den Zugang
   beim Anbieter selbst.
2. RisikoBets SQLite-Leser für Tennis und E-Sport muss URI-Zeichen im
   Dateipfad kodieren. Der Fehler war in isolierten Abrechnungstests
   mit `#` im Pfad reproduzierbar; der Leser lieferte sonst
   `result_database_unavailable`, obwohl die Datei existierte.
   `Path.as_uri()` erhält den schreibgeschützten Modus. Keine Änderung
   an Endstands-, Identitäts- oder Abrechnungsregeln. Der Produktionspfad
   enthält diese Zeichen nicht; dies erklärt nicht die sechs offenen
   E-Sport-Fälle.

Die vier neuen Tennis-Fälle und der Pfadtest reproduzierten die Altfehler.
Mit beiden Korrekturen: je 300 betroffene Tests unter `floor` und `gate`
bestanden; die sieben weiteren zunächst fehlschlagenden Tennis-
Abrechnungstests sind mit dem kodierten Dateipfad ebenfalls grün.
