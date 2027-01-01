# Marktbelege: die erste Quote und spätere Angebote trennen · 01.01.2027

**Entscheidung:** Keine Änderung an Modell, Sortierung, Preisgrenze, Wettfinder-Karten oder Datenabrufen. Die technische Korrektur betrifft den Nachweis im Hintergrund. Quoten werden erst nach der Modellberechnung geprüft. Ein späteres Angebot ersetzt niemals den Eröffnungspreis.

## 1 · Weshalb nur 243 von 10.545?

Wettfinder-Standardbestand inklusive Alternativen, 02.11.–31.12.2026 nach Schweizer Spieltag.
Nur erste dokumentierte Verfügbarkeit je Ereignis, Sport, Markt und Seite, exakter Modellabgleich und kausal entschiedene WIN/LOSS. Kein Nachweis einer Ansicht oder einer persönlichen Wette. Separate Register für Handball, Volleyball und NHL-Linien nicht dazuaddieren.

| Erster Beleg | Anzahl |
|---|---:|
| Nur Quellenzeit älter als 45 Minuten | 7.075 |
| Nur Abruf älter als 35 Minuten | 17 |
| Beide Grenzen überschritten | 26 |
| Kein zugeordneter Preis | 3.159 |
| Spielzeit nicht identisch | 13 |
| E-Sport: nur Abruf / eigene Anbieteruhr, nicht als ausführbar gewertet | 10 / 2 |
| Bisher als frisch gezählt, ab 1,20 | 243 |
| **Gesamt** | **10.545** |

7.061 der 7.075 reinen Quellenzeitfälle betreffen Fußball. Ein wiederholter Abruf desselben alten Marktstands heilt das nicht. Bei 2.716 der 3.159 fehlenden Belege geht es ebenfalls um Fußball. Häufig: 1X und unter 3,5 (422), Heimteam 2–4 Tore (383), X2 und unter 3,5 (362). Das belegt keine entsprechende Preisbindung im Archiv, **nicht** das Fehlen dieser Märkte beim Buchmacher.

Die 243 sind 2,30 % des Bestands. Bei Eishockey und Basketball (90 + 16) ist lediglich ein zeitnaher Abruf nachweisbar. Der Vergleich mit einer eigenen Quellenzeit beschränkt sich auf 110 Fußball- und 27 Tennispreise. Ein Provider-Zeitstempel ist keine Annahmegarantie.

| Bestand ab 1,20 | Treffer (%) | Netto | Tage | Rendite (95 %-Tagesintervall) |
|---|---:|---:|---:|---:|
| Archivdefinition gesamt | 128/243 · 52,7 % (46,4–58,9) | -39,91 | 40 | -16,4 % (-26,3 bis -5,0) |
| davon mit Quellenzeit | 75/137 · 54,7 % (46,4–62,8) | -20,77 | 24 | -15,2 % (-27,4 bis -0,8) |
| davon nur Abrufzeit | 53/106 · 50,0 % (40,6–59,4) | -19,14 | 28 | -18,1 % (-32,7 bis -1,9) |
| Fußball | 60/110 · 54,5 % (45,2–63,5) | -15,68 | 13 | -14,3 % (-28,3 bis 3,1) |
| Tennis | 15/27 · 55,6 % (37,3–72,4) | -5,09 | 11 | -18,9 % (-39,0 bis 16,9) |
| Eishockey | 44/90 · 48,9 % (38,8–59,0) | -15,91 | 22 | -17,7 % (-34,5 bis 0,2) |
| Basketball | 9/16 · 56,3 % (33,2–76,9) | -3,23 | 7 | -20,2 % (-43,8 bis 5,3) |

Die Sportzeilen sind Teilmengen der oberen Zeilen. E-Sport: 0 qualifizierte Preise für 171 entschiedene Auswahlen, keine Rendite. Über alle unbepreisten und bepreisten Katalogauswahlen: 6123/10545 · 58,1 % (57,1–59,0). Weder die Quotenauswahl noch deren Ergebnis sind repräsentativ für das ganze Angebot.

**Was bisher verloren ging:** Der Tageslauf schrieb den Katalog. Die reguläre Preisauffrischung führte die Erstbelege für Hauptkarten weiter. Das getrennte Schlussquotenarchiv sammelt nur im letzten Zeitfenster vor Beginn. Es fehlte ein eigener zeitlich prüfbarer Folgepreis für die restlichen identischen Prognosen.

- Neu: `wettfinder_reprice.py` verarbeitet die schon geladene Tagesansicht mit allen Seiten und Alternativen nach einer regulären Preisaktualisierung. Kein neuer Download. Nur exakt gebundene frische Meldungen vor Beginn, ab 1,20, getrennt in `wettfinder_regular_price.db` mit der bestehenden geprüften Belegstruktur. Wiederholungen ändern den Originalbestand nicht.
- Auswertung: Die unumgeschriebene Erstveröffentlichung bleibt Grundlage. Bei fehlendem oder altem Preis zählt separat der erste passende Folgebeleg, der **nach** der Veröffentlichung abgerufen wurde. Kein Wechsel von Spiel, Startzeit, Revision, Seite, Markt oder Wahrscheinlichkeit. Kein Rückgriff auf einen später besseren Preis. Je Angebot gilt die bestehende Wettfinder-Erfassung eines konkreten Buchmacherpunkts. Reine Abrufuhren werden separat ausgewiesen. Keine fiktiven Preise für unbepreiste Zeilen.
- Betriebsprobe ohne Schreiben am 01.01. um 18:17 Zürich: 16 laufende Katalogeinträge vor Beginn; fünf eindeutig gebundene Eishockey-Abrufpreise, elf alte Quellenzeiten. Keine nachträgliche Einbuchung. Erst reguläre Folgeläufe mit späteren Endständen zeigen, wie viele **zusätzliche** Fälle die Änderung bringt.
- Unabhängiges Forschungsregister, gleiches 60-Tage-Fenster: 16.453 Entscheidungen, 15.879 abgerechnet. Alte Kontrollreihe: erster Buchmacher nach Text-ID aus dem ersten Paket, nur 36 Fälle. Die Parallelauswertung nimmt im selben ersten Paket den eindeutig als verwendbar gekennzeichneten Punkt. Keine Rückwärtssuche, kein zweites Paket, gleicher Markt und dieselbe konkrete Auswahl. 81/149 · 54,4 % (46,4–62,2) bei 149 Preisen (122 Fußball, 27 Tennis), −23,33 Einheiten bzw. −15,66 %. **Keine Addition zu den 243.** Die alte Kontrollreihe und die vorab festgelegten Modelltests bleiben unverändert.

## 2 · Handball-Heimsiege

Aktueller Saisonbestand, fünf landesspezifische Handball-Archive. Nur die höchste, eindeutige Modellseite Heim, kein nachträgliches Filtern nach dem Ergebnis. Zuordnung über Spiel-ID (Schlüssel), Liga-ID (erstes Feld), Saison, beide Teams, identische Ansetzung und bestätigtes Endergebnis; ausgefallene oder inzwischen verlegte alte Revisionen zählen nicht. Die Ligenprüfung funktioniert auch an spielfreien Tagen ohne Liga-ID in der Tagesveröffentlichung.

| Liga / Monat | Treffer (%) | Modell erwartet | Mit Preis ab 1,20 | Netto, Einheiten |
|---|---:|---:|---:|---:|
| ES | 15/23 · 65,2 % (44,9–81,2) | 13,7 | 3/4 · 75,0 % (30,1–95,4) | +0,82 |
| DE | 23/29 · 79,3 % (61,6–90,2) | 19,6 | 7/9 · 77,8 % (45,3–93,7) | +1,15 |
| DK | 21/28 · 75,0 % (56,6–87,3) | 18,3 | 5/6 · 83,3 % (43,6–97,0) | +4,23 |
| FR | 12/18 · 66,7 % (43,7–83,7) | 11,8 | 3/4 · 75,0 % (30,1–95,4) | +1,14 |
| HU | 10/10 · 100,0 % (72,2–100,0) | 7,9 | 3/3 · 100,0 % (43,9–100,0) | +1,81 |
| gesamt | 81/108 · 75,0 % (66,1–82,2) | 71,4 | 21/26 · 80,8 % (62,1–91,5) | +9,15 |
| 2026-11 | 23/28 · 82,1 % (64,4–92,1) | 19,0 | 12/12 · 100,0 % (75,8–100,0) | +8,53 |
| 2026-12 | 58/80 · 72,5 % (61,9–81,1) | 52,5 | 9/14 · 64,3 % (38,8–83,7) | +0,62 |

Bei 108 Prognosen trafen 81, erwartet waren 71,4. Keine Korrektur des Heimvorteils aus diesem kleinen, vorausgewählten Bestand. Der Preisvergleich nutzt die bisherige vollständige 1X2-Prüfung (Abstand Anbieterzeit und Abruf zur Entscheidung jeweils höchstens 60 Minuten, Abruf erst nach Modell oder zeitgleich). Erster Buchmacher nach gespeicherter Kennung und Median müssen beide mindestens 1,20 erreichen. Keine spätere Optimierung: 65 nicht gleichzeitig beobachtet, 10 ohne Preis, 7 unter der Grenze.
Bei 26 Preisen aus acht Spieltagen +35,2 % Rendite (Tages-Bootstrap −1,8 bis +74,8 %). Allein der November trug +8,53 von +9,15 Einheiten bei, Dezember +0,62. Das ist kein belastbarer Beleg für einen Wettvorteil.

## 3 · Volleyball

02.11.–31.12.2026, eigenes Volleyball-Angebotsarchiv. Von den Hauptauswahlen der Art Satzhandicap trafen 22/28 · 78,6 % (60,5–89,8). Davon mit tatsächlichem Anzeigebeleg: 16/19 · 84,2 % (62,4–94,5). Nicht mit dem Gesamtergebnis aller angezeigten Volleyballmärkte von 33/42 · 78,6 % (64,1–88,3) verwechseln.

| Satzhandicap, angeboten | Treffer (%) |
|---|---:|
| Gast +2,5 | 5/6 · 83,3 % (43,6–97,0) |
| Gast -1,5 | 4/4 · 100,0 % (51,0–100,0) |
| Heim +2,5 | 8/10 · 80,0 % (49,0–94,3) |
| Heim -1,5 | 3/5 · 60,0 % (23,1–88,2) |
| Heim -2,5 | 2/3 · 66,7 % (20,8–93,9) |

Für diese 28 historischen Fälle fehlt der damals verwendbare exakte Preis. Rendite unbekannt, nicht null. Künftig sichert `volleyball_offers.set_prices.json` separat den ersten Modellbeleg je angebotener Satzhandicap-Hauptauswahl mit Spielidentität, konkreter Seite, Vorzeichen, Linie, Zeitpunkt und Quoten aus demselben regulären Paket. Keine Auswahl nach Preisen. Der bisherige Volleyball-Anzeigefilter bleibt: Preisstand des Anbieters höchstens 24 Stunden alt, Median ab 1,20. Für Rendite zählt ein echter Preis ab 1,20 mit der kleinsten zulässigen Buchmacher-ID, kein künstlicher Median. Preis nach Spielbeginn, unpassende Mannschaft oder verschobener Beginn sind unzulässig. Spätere Aufrufe überschreiben kein fehlendes Anfangsangebot.

## 4 · NHL-Außenseiter

[Unverändertes Profil und Regelzeit](2027-01-01-nhl-teamtore.md). Enger Modellfavorit ohne Preiswissen (>50 bis <60 % inkl. OT/SO); für jeden Teilnehmer fünf frühere Spiele derselben Hauptrunde. Profil bei mindestens vier Siegen oder Niederlagen mit maximal einem Tor Differenz in den fünf Spielen des Außenseiters. Kontrollgruppe: übrige enge Spiele, gleiche Modellrichtung. Kein Sieg im Penaltyschießen als zusätzliches Teamtor der ersten 60 Minuten.

| Zwei Archiv-Saisons | Profil | Andere enge Spiele | Differenz in Punkten (95 %) |
|---|---:|---:|---:|
| Außenseiter über 1,5 | 525/677 · 77,5 % | 531/682 · 77,9 % | −0,3 (−4,7 bis +4,1) |
| Außenseiter über 2,5 | 251/454 · 55,3 % | 262/461 · 56,8 % | −1,5 (−7,9 bis +4,9) |
| Außenseiter +1,5 | 460/677 · 67,9 % | 453/682 · 66,4 % | +1,5 (−3,5 bis +6,5) |

API-Hockey-Archiv 2023/24 und native Ergebnisdaten 2025/26, getrennte Rückrechnung je Saison. Nur frühere Spielstarts mit mindestens 48 Stunden Abstand. Verfügbarkeit nachträglicher Korrekturen zum damaligen Zeitpunkt nicht gesichert. Das Vorzeichen war 2023/24 positiv, 2025/26 bei allen drei Linien negativ. Die Differenzen (Newcombe aus Wilson-Intervallen) enthalten null. Keine gemeinsame Mehrjahresrendite ohne die dazugehörigen realen Preise und kein Modellwechsel. Der laufende Paarvergleich bleibt separat.

## 5 · Fehlende Statistik sichern

Nur im vorhandenen Ticker- und Abrechnungsverkehr: `football_event_stats_v1` in der bestehenden Live-Forschungsdatenbank. Keine Rohantworten, keine Spielernamen und kein eigener Abruf. Echte Pause nach beobachteter erster Hälfte: Tore, Ecken, soweit verfügbar beidseitige Schussarten, Paraden, Fouls, Abseits und Karten. Nach Spielende zusätzlich der belegte Halbzeitstand und die bestätigte Torfolge inklusive Nachspielzeit und Torart. Endstand und Endecken bleiben im bisherigen Register. Kein Ersatz durch Hochrechnung, keine Übernahme von Verlängerungswerten. Fehlende, nicht paarige oder widersprüchliche Statistiken sind keine Nullen. Die optionale Speicherung darf einen bestätigten Endstand nicht zurückrollen.

## Nachprüfen

- Nur lesend: `python -B -m scripts.market_followup runtime_state 2026-11-02 2026-12-31`. Spieltage Zürich; Handball saisonbezogen und NHL mit eigenem Startzeitpunkt. Die Tagesfenster sind disjunkt. Gewinne und Einsätze werden summiert; keine Mittelung von Tagesrenditen.
- Regulär: `receipts.price_audit` mit Erstpaket und Folgepreisen, `independent.handball_home`, `independent.volleyball.set_handicap_prices`; Datenabdeckung per `scripts/live_stat_archive_report.py`. Alte Leistungsmessung und neue Panels nicht vermischen. Keine rückwirkende Eintragung, kein Extra-Scan oder Backup.
- Trefferintervalle: Wilson 95 %. Rendite: gleicher Einsatz von einer Einheit, Netto bei Sieg Quote minus eins, sonst −1. Tagesintervalle: 10.000 Stichproben mit Zurücklegen über gleich viele belegte Zürcher Spieltage, pro Tag alle Tipps zusammen, 2,5-/97,5-Perzentil. Beschreibend; Teamwiederholungen, Mehrfachtests und Preisverfügbarkeit bleiben Einschränkungen.
