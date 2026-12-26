# 26.12.2026 – Fußball-Livestatistik ohne offenen Tab

Owner-Änderung zum Ticker vom 22.11.: Auch ohne Zuschauer Messwerte sammeln.
Keine automatischen Klicks, keine neuen Sportscans, keine nachträglichen
Messpunkte, keine Veröffentlichung oder Erfassung fiktiver Live-Tipps.

- **Spielplan:** Der reguläre Shadow-Lauf bleibt die Quelle. Nur bekannte
  IDs unterstützter Ligen aus `shadow_clv.db` (heutiger und voriger Zürcher
  Spieltag), unabhängig von Prognosen/Quoten. Beispiel: am 26.12. um 10:53
  MEZ wurden in der vorhandenen Tabelle 60 Spiele für den 26.12. gezählt,
  davon 43 für 16:00 MEZ; das sind drei Gruppen zu höchstens 20 IDs.
  Das ist ein Planbestand, kein Nachweis über die Zahl der Live-Spiele.
- **Abrufe:** `betboy-live-stats.timer` prüft alle zwei Minuten ohne Nachholen
  und ohne `live=all`. Nur von Anpfiff bis 130 Minuten danach. Jede Gruppe
  über den bisherigen reservierten API-Football-Weg, ohne Wiederholung oder
  Weiterleitung. Die exakte Spielphase kennt man erst aus dem Detailpaket.
  Pause, nicht angepfiffen oder fehlendes Paket: mindestens fünf Minuten
  warten. Beendete/abgesagte Spiele nicht weiter verfolgen. Kurze Wartezeiten
  in `runtime_state/live_stats_wait_v1.json`, gebunden an ID und Anpfiff.
- **Vorrang:** Ein Tab-Abruf in den letzten 90 Sekunden lässt den Sammler
  vor jeder weiteren Gruppe aussetzen. Der offene Tab behält seine Suche
  alle fünf Minuten und Details jede Minute. Öffnet er während eines bereits
  laufenden Abrufs, zählen beide Aufrufe. Die Archivschlüssel bleiben eindeutig.
  Reguläre Sportjobs und die geschützte Reserve gehen vor.
- **Obergrenze:** Gemeinsame 500 Live-Abrufe je UTC-Tag, über alle
  API-Football-Schlüssel. Reservierung vor HTTP im selben SQLite-Schreiblock,
  einschließlich Fehlern und laufenden Anfragen. Ablehnungen kosten nichts.
  Es ist kein zusätzliches 500er-Kontingent. Kein garantierter Vollbestand
  bei vielen Spielen, Ausfällen, Verlegungen, fehlendem Spielplan oder
  ausgeschöpftem Budget.
- **Belege:** Bindung an Spiel-ID, Liga, Anpfiff und beide Teams; keine
  Vermischung abweichender Pakete. Gleicher Archivschreiber wie beim offenen
  Tab für Schüsse, Schüsse aufs Tor, Ecken, Tore, Karten, xG und offizielle
  Endstände/Endecken. Keine Ersetzung fehlender Werte. Kein Einfluss auf
  Live-Auswahl, Belegzählung, Modell oder Wettqualität. Der abgesicherte
  Vergleich der angezeigten Modellvarianten bleibt zuschauergebunden.
- **Betrieb:** Nur den freigegebenen Merge per Fast-Forward übernehmen,
  die beiden neuen systemd-Dateien mit den gepinnten Prüfsummen installieren
  und nur den Timer aktivieren. Kein manueller Dienststart, kein Backup.
  Bei Bedarf nur `betboy-live-stats.timer` deaktivieren. Beim regulären
  Lauf die Statuszähler im Journal, Budgetzeilen und echte Archivzeitpunkte
  getrennt prüfen; ein grüner App-Healthcheck allein genügt nicht.

Tests: `test_live_background.py`, `test_live_background_budget.py`,
`test_live_football_schedule.py` und die bisherigen Ticker-, Archiv-,
Budget- und Deploymenttests. Im Test keine Anbieteraufrufe.
