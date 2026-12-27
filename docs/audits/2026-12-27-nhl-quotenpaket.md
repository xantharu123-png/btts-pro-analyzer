# NHL: acht Spiele über zwei UTC-Tage – 27.12.2026

## Befund vor Änderung

Regulärer betboy-quotes.service 15:15:01–15:15:34 Zürich, Exit 0, #244
(8d3973e). Vollzählung genau dieses Laufs, keine Hochrechnung und kein
Treffer-/Renditetest. Journal, api_budget.db, team_sport_quotes.json und
nhl_lines_v1.db nur gelesen. 8 Modellpaare 2026020612–619 bereits um
12:15 eingefroren. 2× games (27./28.12. UTC), 7× odds, HTTP 200.
7 aktuelle Versuchsstempel und Preispakete. Minnesota Wild – Vegas Golden
Knights im Minutenlimit, alter Stempel 12:15, kein Preisversuch um 15:15.
Nicht als Ablehnung des Buchmachers zählen.

| Gruppe | Spiele mit Preis ab 1,20 | passende Linien | davon direkt mit Sieg vergleichbar |
| --- | ---: | ---: | ---: |
| Teamtore | 7 | 33 | 33 |
| Gesamttore | 7 | 27 | 27 |
| Handicap ±1,5 | 7 | 11 | 11 |
| Beide Teams 2+ | 0 | 0 | 0 |
| Doppelchance | 7 | 7 | 7 |

78 Paare auf **sieben** Spielen, nicht 78 unabhängige Prognosen.
Favorit über 1,5 Teamtore (60 Minuten): sechs Mediane unter 1,20,
ein fehlender Abruf, ein Paar: Montréal Canadiens gegen Dallas Stars,
Montréal 1,21 gegenüber Sieg inkl. OT/SO 1,96 beim gleichen Buchmacher
(ID 8). Keine fehlenden Gegenangebote unter den 78 zulässigen Linien.

## Korrektur

- Nur im regulären NHL-Pfad über mehrere UTC-Tage: Wenn noch keine
  aktuelle API-Hockey-Tagesliste vorliegt, kann die Quotenanfrage direkt
  die bekannte Anbieter-ID verwenden. Beide Modellseiten müssen zum
  exakt gleichen Spiel, Beginn, Abrufzeitpunkt und Anbieterereignis passen,
  höchstens 24 Stunden alt. Die ID ist nur Suchhilfe, kein frischer Preis.
  Der aktuelle native NHL-Spielplan bleibt Pflicht, ebenso der vollständige
  Spielbezug der neuen Antwort (eindeutige ID, Liga, Heim/Gast, Beginn, NS).
  Bei Abweichung weder Marktbeleg noch neue Siegerquote aus dem Paket.
  Eine andere Anbieter-ID darf frühere Studienpakete nicht unlesbar machen.
- Ohne sichere ID bleibt der bisherige Tageslistenweg. Bei acht neuen
  Spielen auf zwei UTC-Tagen ohne gespeicherte Zuordnungen kann es weiter
  zu Wartezeit kommen. Kein Umgehen der 9er-Minute, des 8er-Ereignislimits,
  der 35 Sekunden oder der Tagesreserve. Keine Nachholabfragen.
- Im Journal unter sources.team_sports.nhl_lines: requested und odds_requests
  erst nach erfolgreicher Reservierung, reused_ids zählt ID-Nutzung,
  packets gespeicherte Angebote. coverage berechnet ausschließlich neu
  gespeicherte Pakete anhand der zuerst eingefrorenen Richtung, pro Gruppe
  Linien sowie verschiedene Spiele, fehlende, zu niedrige und nicht mit Sieg
  paarbare Preise. Spiele ohne Paket separat über events. Die kumulative
  nhl_lines_review bleibt bei der ersten vollständigen Beobachtung.
- [Anbieterdokumentation](https://api-sports.io/documentation/hockey/v1):
  Markt 5 ist nicht „beide mindestens zweimal“. Kein bestätigter 60-Minuten-
  Vertrag für beide 2+. Die alte Ablage enthält nur zugeordnete Märkte, keine
  Rohantwort. Künftig prüft both_2plus die bereits geladenen Marktbezeichnungen
  und Werte auf mögliche 2+-Varianten. unverified_candidate ist ein Prüfhinweis,
  kein Preis; no_exact_market ist keine Aussage über den gesamten Anbieter.
  Keine Multiplikation von Einzelquoten. Bei fehlendem Preis keine Rendite.

## Prüfung

- Sieben nutzbare IDs im tatsächlich vorhandenen 15:15-Cache, Minnesota
  ohne ID. Offline-Nachstellung zweier Spieldaten mit vorher sieben bepreisten
  Spielen: eine Tagesliste plus acht Quotenanfragen, darunter drei direkte
  IDs. Doppelte, verschobene, vertauschte und schon laufende Spiele verworfen.
- Neun Fehler im zusätzlichen floor-Lauf auch im unveränderten Baum #244
  reproduziert. Die betroffenen Tests zum Behalten alter Preise prüfen nun
  explizit gate und floor, inklusive unveränderter Beobachtungszeit. Keine
  Änderung der Fußball-/Tennislogik.
- Release nach grüner CI, abgeglichenem Baum und netzisolierter Prüfung per
  Fast-forward, kein Backup oder Extra-Scan. Ersten echten Folgeabruf gesondert
  prüfen; ein erfolgreicher Abruf garantiert weder Preis noch Gewinn.
