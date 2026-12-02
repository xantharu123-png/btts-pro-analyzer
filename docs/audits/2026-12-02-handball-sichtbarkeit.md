# Handball: Modellprognose und sichtbare Bilanz trennen

## Nachgewiesener Fehler

Vom 28.11. bis zum regulären Lauf des 02.12. enthält das Handballarchiv
26 Modellprognosen. Die modellseitig wahrscheinlichste 1X2-Auswahl
traf in 21 von 24 abgerechneten Partien (87,5 %, 95-%-Wilson 69,0–95,7 %).
Das sind **keine 21 veröffentlichten oder gespielten Tipps**. Zwei
Partien waren zum Beobachtungszeitpunkt noch offen. Für das Wochenende
belegt das Produktionsjournal 23 modellierte Partien; drei ohne
vollständigen verwertbaren 1X2-Nachweis, sechs unter der Mindestgrenze.
Eine vollständige historische Anzeigebilanz wurde damals nicht erfasst.

Der bisherige Wettfinder las nur die preisgebundene Veröffentlichung.
Fehlende oder veraltete Angebotsbelege konnten damit eine bereits
berechnete Handball-Prognose vollständig aus der Ansicht entfernen.

## Getrennte Verträge

- Modellprognosen der fünf angebundenen Ligen stammen aus dem bereits
  geladenen Spielplan und den fest gespeicherten Prognosen. Kein
  Preisnachweis als Voraussetzung für die Modellkarte, keine Abfrage extra.
  Eindeutige Liga, Saison, Teamrollen, Termin und Prognosezeit bleiben
  Voraussetzung; nach Anwurf wird die Karte ausgeblendet.
- Modellkarten bleiben Modellkarten: keine Freigabe als Empfehlung,
  kein Einsatz, kein Kombi-/Doublebet-Pfad. Die separat bestehende
  Mindestquote von 1,20 bleibt unverändert.
- Der vorhandene Publikationsspeicher erhält einen getrennten,
  prospektiven Handball-Anzeigebeleg für die erste tatsächlich vom
  Wettfinder ausgegebene Karte pro Spiel. Ausgefilterte oder nicht
  erreichte Seiten zählen nicht; morgen bleibt Vorschau.
- Die Auswertung bindet das bereits gespeicherte Ergebnis an genau
  dieselbe Partie, Prognose und denselben Termin. Konflikte bleiben
  offen; keine rückwirkende Rekonstruktion.

`scripts/quote_free_performance_report.py handball --runtime-dir runtime_state
--from-day YYYY-MM-DD --through-day YYYY-MM-DD` liest die Bilanz, ohne
neue Resultate, Wettpreise oder Termine abzurufen.

Alte Voraussagen werden nicht umgeschrieben. Ein bestehender, exakt
gebundener Spielbeleg kann die Teilnehmernamen beisteuern; wo Namen
bislang nicht gespeichert waren, erscheinen sie nach einem ohnehin
fälligen regulären Spielplanlauf. Keine Änderung am Anbietertarif.
