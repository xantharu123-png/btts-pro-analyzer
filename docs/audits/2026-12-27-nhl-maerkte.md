# NHL – Fünf Marktgruppen und Renditevergleich, 27.12.2026

Basis #242, `09ace77`. Keine neuen Abrufe, keine neue Timer-Einheit. Die
automatische Hockeyansicht zeigt die neuen Richtungen als Modellalternativen,
nicht als zusätzliche Haupttipps, Doublebet- oder Kombiwetten. Der Vergleich
läuft über alle gültigen Prognosen, nicht als Bilanz tatsächlich gespielter
Scheine oder behauptete Sichtkontakte.

## Berechnung vor Quote

- Aus derselben nativen NHL-Prognose mit zwei validierten Seiten und identischer
  Modellrevision: Teamtore auf 1,5/2,5/3,5 je Team und Gesamttore auf
  4,5/5,5/6,5/7,5 (60 Minuten), Handicap ±1,5, beide Teams mindestens zwei
  Tore (60 Minuten), bisheriger Sieger inkl. OT/SO und derselbe Favorit oder
  Remis nach 60 Minuten (1X/X2). Mehrere Linien sind **keine unabhängigen Tipps**.
- Die unveränderten Snapshots speichern die ungerundeten Wahrscheinlichkeiten
  für Heimsieg nach 60 Minuten und Remis. `nhl_markets.rates` invertiert nur
  die Skellam-Gleichungen aus `sports_prematch._predict` für die bekannte
  Modellversion. Beide Werte müssen mit Fehler < 1e-10 zurückrechnen. Keine
  Textwerte, kein zweites Training, kein unbekannter Ersatz, kein Quoteninput.
  Teamtore sind die Poisson-Ränder, die Summe ist Poisson mit Summe der Raten,
  beide 2+ ist das Produkt der beiden Randwahrscheinlichkeiten unter der
  Modellannahme unabhängiger Torzahlen. Bei Team-, Gesamt-, Handicap- und
  2+-Linien jeweils die wahrscheinlichere Seite, keine Wahl bei Gleichstand.
  Nur die bestehenden Modellfaktoren; keine neu erfundenen Personalabschläge.
- Endstand nur bei identischen Rollen, IDs, Startzeit, passendem Sieger und
  letztem offiziellen NHL-Status. REG unverändert, OT/SO bei genau einem Tor
  Differenz das Entscheidungstor entfernen. Das ändert nie die Abrechnung
  von ±1,5, aber kann z.B. eine 4,5-Linie drehen. Korrekturen werden bei
  jeder Auswertung berücksichtigt, Rücknahmen nicht als Treffer gezählt.

## Offline-Replay

180 erste vollständige NHL-Hauptkarten vor Spielbeginn auf
`wettfinder_default_event_leads`, je Spiel einmal. Erstfenster ab 20.11.2026
06:00, getrenntes jüngeres Fenster ab 20.12. 09:46 bis 27.12. 06:00 Zürich.
171 originale Modellstände, neun anhand damals bekannter Resultate auf die
archivierte Siegerchance reproduziert (Abweichung < 1e-9). Alle 180 Endstände
und Perioden mit dem neuen Code abgeglichen. Treffer je gewählter Richtung,
in Klammern deskriptive Wilson-95%-Intervalle in %, keine Korrektur für
Abhängigkeiten/Mehrfachtests. Beide Zeiträume waren schon vor dem Bau
bekannt; kein neuer Bestätigungstest.

| Richtung | Älter | Jünger |
| --- | --- | --- |
| Favorit über 1,5 Tore | 126/145 (80,4–91,4) | 27/35 (61,0–87,9) |
| Gegner über 1,5 Tore | 110/145 (68,3–82,1) | 30/35 (70,6–93,7) |
| Gesamt über 4,5 | 105/145 (64,6–79,0) | 27/35 (61,0–87,9) |
| Gesamt unter 7,5 | 108/145 (66,8–80,9) | 28/35 (64,1–90,0) |
| Favorit +1,5 | 119/145 (75,0–87,5) | 25/35 (54,9–83,7) |
| Beide 2+ Ja | 97/144 (59,3–74,5) | 23/35 (49,2–79,2) |
| Favorit oder Remis | 103/145 (63,2–77,8) | 22/35 (46,3–76,8) |
| Sieg inkl. OT/SO | 85/145 (50,5–66,3) | 17/35 (33,0–64,4) |

Ein älteres Spiel bei beiden 2+ hatte Richtung Nein. Für die neuen Märkte
keine passenden archivierten Preise. Insbesondere **keine** rückgerechnete
Rendite zu pauschal 1,20. Die hohe Trefferquote allein bestätigt keine
Modellverbesserung: jüngerer Brier für Favorit über 1,5 rund 0,188 gegenüber
0,186 für die konstante ältere Trefferquote. Die bestehende NHL-60%-Studie
bleibt getrennt.

## Preis- und Auswertungsvertrag ab Veröffentlichung

- Erst das erste belegte Prognosepaar pro NHL-Spiel, Start und Rollen in
  `runtime_state/nhl_lines_v1.db` (eigenes Schema, 128 MiB Obergrenze) einfrieren,
  vor jedem Preisvergleich. Die App kann spätere Revisionen anzeigen; sie
  ersetzen nicht den ersten Vergleich und löschen keinen aktuellen Preisfilter.
  Unbekannte Preise erlauben nur Modellvergleiche, bekannte Mediane unter
  1,20 schliessen die entsprechende Richtung aus. Anzeigefrist 24 Stunden.
- Nur der bestehende Abruf im Quotenlauf liest vollständige Linien aus der
  tatsächlich zugeordneten API-Hockey-Antwort. [Anbieterschema](https://api-sports.io/documentation/hockey/v1):
  10/11 Teamtore (nicht 54/55 inkl. OT), 52 reguläres Total, 53 reguläres
  Handicap mit Heimlinien-Vorzeichen für beide Seiten, 9 Doppelchance, 2
  Home/Away. Bei ±1,5 sind beide Zeitverträge ergebnisgleich. Keine Drittel,
  keine bloss ähnlich benannten Linien. Markt 5 ist nicht „beide 2+“:
  ohne exaktes Angebot nur Treffer und Kalibrierung, keine Rendite.
- Die erste vollständige Beobachtung pro Linie nach dem Einfrieren zählt,
  selbst bei Preis unter 1,20. Alternative und Sieg jeweils Median und
  tatsächliche Einzelquote ≥ 1,20. Vorab feste kleinste zugelassene
  Buchmacher-ID, nie Bestpreis. Direkter Vergleich mit Sieg beim selben
  Anbieter aus demselben Abruf, kleinste gemeinsame ID. Pro Richtung eine
  Einheit, Nettogewinn Treffer = Quote − 1, Verlust = −1, ROI = Netto/n.
  Keine Aktualisierungszeit des einzelnen Buchmachers verfügbar; ausschliesslich
  Abrufbeleg vor Anpfiff, keine Ausführungs- oder Echtgeldbilanz.
- Automatisch im regulären All-Sport-Quotenlauf nach Endständen, solange
  innerhalb des Dienstzeitlimits: `nhl_lines_review.by_pick` nach Teamrolle,
  Linie und Richtung mit Treffern, erwarteten Treffern, Brier, fehlenden und
  zu niedrigen Preisen, Netto und ROI sowie `paired`, `roi_paired` und
  `winner_roi_paired`. Leere Rendite bleibt null, nicht 0 %. Details pro
  Heim-/Gastlinie über `nhl_market_review.report(folder, now)` lesend.
  Keine automatische Auswahl aufgrund der laufenden Zwischenstände.
