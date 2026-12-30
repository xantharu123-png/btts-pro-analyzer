# Eishockey-Prognosen und Basketball-Viertel · 30.12.2026

Arbeitsstand `codex/basketball-perioden-20261230`, Basis `fd2a7dd`. Keine
Modell- oder Freigabeänderung. Keine neuen Anbieteranfragen, keine Backups.
Die echte Abdeckung ist erst anhand der folgenden regulären Läufe nachzuweisen.

## 1. Wie viel ist tatsächlich auswertbar?

[Marktkatalog](C:/Projekt/BetBoy/output/wettarten-nachpruefung-20261230/Ergebnis.md):
42.338 Auswahlzeilen, 1.664 Titel, 74 Pakete, 8 Sportarten, 33 Angebotstafeln.
509 statt 411 Titel direkt, davon 342 vollständig und 167 teilweise.
102 hinzugewonnen, 4 zurückgestuft; 260 weitere nur unter Annahmen,
145 nur mit Grenzen, 44 nur Vergleich, 706 offen. Das sind keine
Prognosetreffer. Nachprüfung per `pruefen.py` erfolgreich.

## 2. Eishockey – Prognose gegen die bis dahin bekannte Ligahäufigkeit

[Rechenweg, vollständige Tabellen und Kontrollen](C:/Projekt/BetBoy/output/hockey-prognose-20261230/Bericht.md).
2.319 konsistente Spiele der Saison 2023/24, davon 1.133 zum Start und 1.186
zur Prüfung vom 01.01. bis 25.06.2024. Jeweils nur Daten bis zum Vorvortag
UTC. Angriffs- und Abwehrstärke plus Heimrolle gewichten frühere Spielverläufe;
keine Preis- oder Tagesergebnisse im Modell. 149/302 Titel direkt, davon 95 neu.
1.092 neue, nicht doppelt gezählte Liga-Auswahlen. Gruppiert nach Spiel;
Differenz Brier-Fehler Liga minus Teammodell (positiv günstig, nicht Prozentpunkte
Trefferquote), mit 95-%-Intervallen über Kalendertage, HAC bis sieben Tage.

| Gruppe | Prüfspiele | Differenz | 95-%-Intervall |
|---|---:|---:|---:|
| Neu gesamt | 1.186 | +0,000716 | +0,000293 bis +0,001139 |
| NHL | 832 | +0,000853 | +0,000503 bis +0,001203 |
| Schweizer NL | 181 | +0,001052 | −0,001148 bis +0,003253 |
| DEL | 173 | −0,000295 | −0,001684 bis +0,001093 |
| Drittel-Handicaps | 1.186 | +0,002254 | +0,001193 bis +0,003315 |
| Drittel-1X2 | 1.186 | +0,002172 | +0,001147 bis +0,003198 |
| Drittel-Teamtore | 1.186 | +0,001632 | +0,000811 bis +0,002453 |
| Drittel-Gesamttore | 1.186 | −0,000208 | −0,000733 bis +0,000318 |

Die Gruppenaussagen sind explorativ; die neu abgedeckten Märkte variieren
je Liga. Nach Korrektur für Mehrfachtests kein belegter Vorteil einer einzelnen
neuen Auswahl. Keine Vergleichsaussage zum produktiven Modell und keine Rendite
ohne passende historische Preise. Für neue Spieltage zuerst die drei positiven
Drittelgruppen erneut prüfen. Keine Einzelfreigabe auf derselben Saison.

**Separat: NHL-Siegerstudie, nicht der historische Dritteltest.**
20.–22.12. und 26.–29.12.2026, 60 entschiedene erste Hauptkarten der
Standardansicht vor Anpfiff, sieben belegte Spieltage. Quelle: consumer_tips,
sports_completed_history, RisikoBet-Snapshots, bei drei fehlenden Belegen
zeitpunktgetreue Reproduktion. Ab 60 %: 14/26 (53,8 %, Wilson 95 % 35,5–71,2 %;
12 regulär, 2 OT). Mit besserem Angriff und besserer Abwehr: 12/24 (50,0 %;
31,4–68,6 %; 10 regulär, 2 OT). Ausgeschlossen: zwei Treffer, null Verluste.
Kein Zusatzfilter. Überlappende Stichproben, keine unabhängigen Gruppen.

## 3. Basketball – nur vorhandene Antworten

- Die normale Ergebnisverarbeitung bindet vorhandene Perioden an die exakte
  Endstandsrevision. NBA-Slate (BallExclusives, NBA.com), EuroLeague und der
  bestehende ESPN-Parser; keine Aktivierung zusätzlicher ESPN-Abfragen.
  Eine reine OT-Kennung liefert keine Viertelergebnisse.
- Der Tageslauf und die planmässige Preisaktualisierung werten bei
  `capture_periods=True` bereits abgeholte API-Basketball-Tageslisten aus.
  Nur eindeutige NBA/USA- und Euroleague/Europe-Endstände FT oder AOT.
  Quelle nie aus einer Quotenzeile. API-Antworten ohne gültige Abschnitte
  liefern keinen neuen Viertelbeleg.
- Vier Abschnitte beider Mannschaften, kumulierte Summen, Endstand und
  Gleichstand vor Verlängerung prüfen. OT-Gesamtsumme ist kein einzelnes OT.
  Bei fehlenden oder widersprüchlichen Daten keine geschätzten Viertel.
- `sports_completed_history.db`, eigene Tabelle `basketball_periods_v1`.
  Keine neuen Felder in Modell- und Ergebnis-Snapshots. Je Anbieter und
  Spiel getrennte Zeitreihe. Für spätere Trefferstatistik Quellen zuerst
  über identische Spielidentitäten abgleichen, nie mehrere Belege für dasselbe
  Spiel mehrfach zählen. Keine rückdatierte Verfügbarkeit.
- Primäre Lücke: An welchen UTC-Tagen wird wegen einer noch anstehenden
  Partie überhaupt eine Liste abgeholt, nachdem ein anderes Spiel beendet ist?
  Weder alle Tageslisten noch späte Finals sind garantiert. Die Routine
  fordert keine fehlenden Tage an. `archived` zählt neu geschriebene Revisionen,
  nicht die Anzahl verschiedener Spiele.

Nach einer freigegebenen Veröffentlichung: `basketball_periods` im jeweiligen
Team-Preisbericht prüfen (pages, finals, eligible, archived, errors).
Lesender Kontrollweg im App-Verzeichnis mit bestehendem Laufzeitpfad:

```python
from collections import Counter
from datetime import datetime, timezone
from scanners.basketball_periods import read_periods
from scanners.completed_history import DEFAULT_HISTORY_PATH
rows = read_periods(DEFAULT_HISTORY_PATH, datetime.now(timezone.utc))
print(Counter((r['league'], r['source'], r['status']) for r in rows))
```

Erst nach echter Abdeckung neu bewerten, welche Titel zusätzlich direkt
zählbar sind. Die bisherigen 28/381 Basketball-Titel werden nicht hochgerechnet.

## 4. Teststand

Gezielte Releaseprüfung unter `gate` und `floor`: je 587 bestanden,
ein Skip; dieselben Tests, keine Addition beider Läufe. Ruff grün.
Im ersten Windows-Lauf scheiterten u. a. drei bestehende Archivtests:

- `test_complete_restore_never_reads_a_whole_database_member`
- `test_staged_archive_keeps_physical_members_and_logical_marker_root`
- `test_live_wal_stage_archive_verify_and_restore_end_to_end`

Reproduktion bei unverändertem Code: 3/3 Fehler in sqlite3.connect mit
dem normalen Python-Tempverzeichnis (enthält #), 3/3 grün bei prozesslokaler
`tempfile.tempdir='C:/Projekt/BetBoy/output'`. Das pytest-Argument
`--basetemp` allein verschiebt solche internen Python-Verzeichnisse nicht.
Beide schreibgeschützten SQLite-URIs kodieren jetzt Pfadzeichen über
`Path.as_uri()`. Zwei neue Tests prüfen # und Prozentzeichen. Der
Updater prüft weiterhin die exakten Bytes des Helfers. Der Rekonstruktionstest
prüft auch seinen Vorgänger unverändert. Nur synthetische Testdateien.

Weitere Regressionen:

- RisikoBet: Die Kontextprüfung testete seit der Markttrennung versehentlich
  den nicht hervorhebbaren Basismarkt. Die Prüfungen adressieren die
  Doppelchance explizit und kontrollieren auch den Ausschluss der Basiszeile.
  Eine tatsächlich gezeigte Torhistorie erscheint je sichtbarem Spiel nur
  einmal, auch bei getrennten Seiten für Risiken und Basismärkte.
- Live-Leser: Auf Windows konnten gleich lange Änderungen mit gleichem
  Änderungszeitstempel die Freigabe eines alten Vorabdatensatzes übernehmen.
  Dateiinhalte zusätzlich vergleichen, beide Richtungen reproduziert.
  Der Linux-Index prüft weiterhin auch Inode und Änderungsuhr.

Vollständiger lokaler Kontrolllauf mit funktionierenden Dateiverknüpfungen
(`output/bb-3012-v2-full.xml`, 10.850 s) und anschließende Nachprüfung
(`output/bb-3012-verified.xml`, 128 s; beides ausserhalb des Repos):

- 19.643 bestanden, 99 übersprungen, 115 Untertests bestanden. Drei alte
  RisikoBet-Fälle waren bei Teststart bereits geladen und scheiterten noch:
  `test_same_event_two_scenarios_show_history_once_per_visible_event`,
  `test_new_pending_lineup_has_typed_bound_checks_and_can_be_top`,
  `test_receipt_keeps_oldest_actual_axis_clock_and_expires_at_original_deadline`.
- Nachtest des aktuellen Stands, einschliesslich aller RisikoBet- und
  Live-Testdateien: 1.963 bestanden, zwei übersprungen. Alle drei obigen
  Fälle bestanden, zwei neue Live-Tests hinzugekommen.
- Abgleich per (Klassenname, Testname), keine Mehrfachzählung: **19.648
  bestanden, 99 übersprungen, keine offene Fehlermeldung**; 115 weitere
  Untertests im Vollbericht. Das ist ein Abgleich aus zwei Läufen, kein
  einzelner sauberer Durchlauf. Kein Nachweis eines Wettvorteils.
