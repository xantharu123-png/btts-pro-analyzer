# Wettfinder: Europapokal-Prognosen ohne bestätigten Ligatransfer

Der lesende Replay des gespeicherten Stands vom 10.12. um 20:55
Uhr (Europe/Zurich) reproduzierte die vorläufigen Hauptkarten:
`DC_X2` bei AC Milan–Sunderland (67,9 %) sowie
`RESULT_TOTAL_X2_UNDER_3_5` bei Leverkusen–Beşiktaş (21,8 %).
Beide waren auch über die Hauptkartenbelege gebunden. Beide
waren Modellprognosen, keine im Tipp- oder Ticketpool freigegebenen Zeilen.

- Milan: Der Liga-Faktor drückte die Torerwartung auf 1,387 und hob
  Sunderland auf 1,640. X2 ergab sich korrekt aus 43,8 % Auswärtssieg
  und 24,1 % Remis. Die Anwendung des Heimatliga-Transfers war für
  Wett-Empfehlungen nicht bestätigt.
- Leverkusen: Die interne Heimsiegchance war 66,2 %. Drei höher
  gereihte angezeigbare Modellmärkte fielen in der Preisprüfung heraus
  (zwei belegte Mediane unter 1,20, ein abgeleiteter Torbereichsbeleg).
  Eine unbepreiste Kombination blieb übrig und stand fälschlich oben.

## Änderung

Die bestehende Regel für Modellstatus, keine Sonderliste von Spielen:
`cross_competition_provisional_forecast` und
`cross_competition_unvalidated` werden im automatischen Wettfinder nicht
als Haupttipp, Highlight, Merken-Aktion, Promo-Einzelwette oder als
Promo-Kombiteil verwendet. Das gilt für alle betroffenen Wettbewerbe
und bei Anwendung von Sport-, Wettart-, Quoten- und Wahrscheinlichkeitsfiltern.

Bei unbestätigter Hauptbasis werden die vorhandenen sichtbaren Märkte
hinter «Modellvergleich» angezeigt; das Spiel zeigt «Kein Haupttipp».
Wenn die reguläre Anzeige kein Hauptsignal aus seiner exakten
Modellrevision mehr hat und ein vorläufiger Markt verbleibt, wird kein
Haupttipp aus anderen Vergleichszeilen gebildet. Ein vorhandener regulärer
Haupttipp aus einer belegten Revision bleibt offen; vorläufige Zeilen
einer anderen Revision werden separat aufgeklappt. Kein Umbau der
70-%-Ansicht oder des Promo-Filters.

Die Haupttipp-Belege der UI, des Tageslaufs und des reinen Quotenlaufs
folgen derselben Auswahl. Das Ausgangsinventar und bereits gespeicherte
Belege werden nicht umgeschrieben. Die Prognoseformeln, Mindestquote,
Modell-/Kontextfreigaben, Dienstpläne sowie die separaten 3er-Auswertungen
bleiben unverändert. Kein Scan oder Backup.

## Tests

- Die Regressionen reproduzieren die offene 21,8-%-Zeile, den
  fehlenden Modellvergleich im gemischten Spiel, die falsche
  Archivierung als Hauptkarte und die ungewollte Promo-Auswahl.
- Geprüft: Übersicht, 70-%-Ansicht, Wettartfilter, beide
  Promo-Modi, frische Haupttipp-Belege aus Tages- und Quotenlauf,
  weiterhin unveränderte Auswahl eines gewöhnlichen Spiels.
- 426 Tests unter `gate`; unter `floor` 424 bestanden und
  zwei unveränderte Alt-Fehler aus `test_claude_ux_recheck.py`
  exakt auf `abfdb22` reproduziert (Testannahmen der alten Preisregel).
