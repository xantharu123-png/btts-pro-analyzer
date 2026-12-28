# 28.12.2026 – Automatische Fußball-Live-Tipps

Auftrag: Ohne offenen Tab nicht nur Messwerte sammeln, sondern automatisch
berechnen, separat speichern und anhand regulärer Ergebnisse abrechnen.
Basis #248 (`f13b5df`); [bisheriger Ticker](2026-12-26-live-hintergrund.md).

- `scripts/run_live_stats.py` bleibt bei den bekannten Spielplan-IDs und der
  bisherigen Zwei-Minuten-Taktung. Kein zusätzlicher Dienst, keine neue
  Ergebniswarteschlange. 500 Abrufe pro UTC-Tag gemeinsam mit dem Live-Tab.
  Der Tab hat weiterhin Vorrang. Keine Nachberechnung älterer Spielminuten.
- Die Marktwahl ist unverändert aus `app.py` nach `live_tip_selection.py`
  verschoben: V4 im definierten Bereich, sonst V3. Gleiche Eingangsprüfung,
  kanonische Märkte und Rangfolge. Keine Quote als Modellinput.
- Der Timer rekonstruiert den Verlauf aus den schon gespeicherten Messwerten:
  nächstes passendes 5–10-Minuten-Fenster derselben Halbzeit, Spielstand,
  geprüfte Ereignisse und Zeitentwicklung konsistent, Lücke höchstens 150 s
  (Zwei-Minuten-Timer inklusive Jitter). Die Differenzenprüfung ist mit dem
  Tab geteilt. Ohne xG, Schüsse, Schüsse aufs Tor, Ecken oder eindeutige
  Karten- und Torlage kein Tipp. Keine Ersetzung durch Null oder Vorabwerte.
- `runtime_state/live_stat_archive.db`, zusätzliche Tabelle
  `live_automatic_tips_v1`: pro Spiel, kanonischem Markt und Seite die erste
  Auswahl mit Uhr, Spielstand, Modellversion, Chance und Zuwachs. Bezug auf
  die gespeicherte Spielminute. Kein Schreiben in `live_displayed_tips.db`,
  keine Änderung der öffentlichen Trefferstatistik. Beide Kollektive können
  sich bei Tabwechsel überschneiden; niemals einfach addieren.
- Abrechnung beim Eingang eines passenden Endpakets aus Timer, Tab oder
  regulärem Prognoselauf. Identität und Zeiten vor Auswertung prüfen.
  In der Verlängerung und im Elfmeterschießen zählt nur ein ausdrücklich
  gelieferter 90-Minuten-Stand, nie die kumulierten Ecken. Für relative
  Tormärkte die vollständige, zum vorherigen Stand passende Torfolge
  verlangen. Fehlende Belege bleiben offen. Absagen und Abbrüche sind
  keine Niederlagen, widersprüchliche Endstände zählen nicht.
- Betriebsprüfung nach dem Release: Journal des nächsten normalen
  `betboy-live-stats.service`-Laufs (`automatic_new`, `automatic_settled`,
  `automatic_errors`); inaktive Ticks bleiben `idle`. Spätere Abrechnungen
  per Tab/Prognoselauf in der Tabelle prüfen, nicht nur im Timer-Journal.
  Ohne passenden Endbeleg keine separate Anbieterabfrage. Die Trefferquote
  ist gewonnen / (gewonnen + verloren) nur innerhalb derselben Gruppe.

## Prüfung

44 Dateien unter beiden Preisregeln, je 1.190 bestanden, zwei Plattform-Skips
(POSIX ctime und flock). 30 neue Offline-Fälle u. a. für Parität mit der UI,
Duplikate, Zeit- und Identitätsfehler, fehlendes xG, Unterbrechungen,
90+4, verspätete Ergebnisse, Verlängerung und widersprüchliche Endstände.
Erster Versuch mit blockiertem Git Bash unter Windows und ein Streamlit-Timeout;
Wiederholung ohne gelockerte Tests. Keine Vollsuite oder Aussage zur Trefferquote.
