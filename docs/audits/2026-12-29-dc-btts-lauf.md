# 12, 1X und X2 mit „Beide treffen: Ja“ – reguläre Messung

## Abdeckung vor dem Fix, 29.12.2026

- Aus dem vorhandenen Tageskatalog: 57 Spielpakete mit allen drei
  Wahrscheinlichkeiten, keine zugeordnete Doppelchance+Ja. Für jedes der
  drei einfachen Resultate + Ja waren es 49/57 Spiele.
- Seit #242 (erstes gespeichertes Angebot 27.12., 12:15 MEZ) enthält das
  Angebotsarchiv bis zur Prüfung 70 verschiedene Spiele mit Resultat+Ja,
  313 Buchbelege je einfacher Seite inklusive Revisionen, 0 für jede der
  drei Doppelchancen. 21 Journalmeldungen mit 504 vollständigen
  Spielabfragen (inkl. Wiederholungen) belegen jeweils Markt 24 und 25,
  nicht den Inhalt verworfener Auswahlen. Keine alten Rohantworten.
- Die zwei vorhandenen API-Inventare vom 17.10. (1550148 und 1584434)
  belegen 8, 12, 24 separat, keinen eigenen Doppelchance+BTTS-Titel.
  24 „Results/Both Teams Score“ mit home/draw/away einzeln ist kein Beleg
  für Doppelchance. Der getrennte SpinBetter-Katalog vom 28.12. ist kein
  Angebot des API-Anbieters und wird weder importiert noch rückdatiert.
- Auch BetBoy hatte eine Lücke: Der Parser erkannte ausdrücklich auf die
  volle Spielzeit beschränkte „Result & Both Teams To Score“-Texte, nicht
  aber eigene gleichartig begrenzte „Double Chance & Both Teams To Score“-
  Titel oder die Schreibweise 2X. Neu ist die eindeutige Zuordnung solcher
  Titel inklusive der 2X-Entsprechung. Das ist **kein Nachweis**, dass der
  Anbieter diese Titel in alten oder künftigen Abrufen tatsächlich liefert.

## Ab jetzt

- Nur ohnehin vollständig geladene Seiten. Kein neuer Zielspiel-Eintrag,
  kein weiterer Anbieter, keine zusätzliche Abfrage. Das Journal zählt in
  `football_compound_quotes.dc_btts_yes` für jede Seite Ziele, beobachtete
  und gültige Auswahlen sowie unklare Titel/Werte. Mehrfachmeldungen
  verschiedener Buchmacher pro Prüfung zählen hier je Signal nur einmal.
  „valid“ ist eine Zuordnung vor Persistenz; Buchbelege stehen getrennt in
  `football_compound_offers.db`. Keine synthetischen Preise. Nur die jüngste
  widerspruchsfreie Buchmacherrevision innerhalb der vollständigen Antwort;
  erste so beobachtete Preisgruppe je Modellrevision bleibt unveränderlich.
- Tageslauf: nur echte heutige Vorabprognosen, keine Vorschau, kein
  erzwungener Scan. Sechs-Faktoren-Korrektur nach dem [festen Plan](2026-12-29-dc-btts-plan.md)
  mit eingefrorenem Trainingsstand aus 14 Ligen, zusätzlich zur aktiven
  Torverteilung. Erster gültiger Modellvergleich je Spiel vor Anpfiff in
  `dc_btts_v1.db`. Keine Preise in der Rechnung, kein neuer öffentlicher Tipp.
- Abrechnung über bereits abgeholte, eindeutige reguläre Endstände der
  Formprüfung. Für Preise müssen zusätzlich Prognosezeit, Version, Rolle,
  Anpfiff und Basiswahrscheinlichkeit stimmen. Nur Preise ab 1,20 nach
  Median und tatsächlichem Buchbeleg: neueste Quellzeit, dann Abrufzeit,
  dann kleinste Buch-ID. Niemals Bestpreis nach Ergebnis.
- Nach Tageslauf und nach geplanter Abrechnung:
  `runtime_state/dc_btts_review_v1.json`. „paired“ = zwei Vorhersagen,
  „unbound“ = kein eindeutiger Ergebnisbezug, „open“ = wartet auf FT,
  „settled“ = gemeinsam auswertbar. Brier auf allen entschiedenen Paaren.
  Je Markt und Modell ab 45,5 % ungerundet: Trefferquote unabhängig von
  Quoten. Rendite = Netto / Anzahl für einen fiktiven Einsatz von einer
  Einheit je abgerechneter Auswahl. Frische Belege (max. 45 min Quellen-
  und 35 min Abrufalter bei Erfassung) getrennt von älteren (<24 h).
  `roi_delta` = sechs minus bisher, nur bei zwei messbaren Renditen;
  ohne Beleg null im JSON-Sinn (nicht 0 %). Unterschiedliche Auswahlmengen
  sind möglich. Dieselbe gemeinsame Wette hat dieselbe Auszahlung.
- Die [historischen Ergebnisse](2026-12-29-dc-btts-ergebnis.md) und
  Softwaretests belegen keinen Wettvorteil. Keine automatische Umstellung.
