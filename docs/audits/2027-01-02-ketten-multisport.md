# Kettenvergleich v3 · 02.01.2027 · prospektive Simulation

Ersetzt die Preisregel von [v2](2027-01-02-kettenvergleich.md) nur in
`chain_trial.db`. Auftrag: alle verfügbaren Sportarten, auch gemischt, pro
exaktem Tipp und Buchmacher einmal nachweislich mindestens 1,20. Das ist
keine Aussage über den gerade spielbaren Preis. Keine Änderung an der
öffentlichen Tagesauswahl, an Doublebet, Modellen oder Einsätzen.

## Auswahl

- Erstmalige Haupttipps aller Seiten: Fußball, Tennis, Basketball, Eishockey
  (inklusive der schon zum Tag gehörenden NHL-Nachtspiele) und E-Sport.
  Früher angebotene Haupttipps bleiben bei unveränderter Spiel-, Markt-,
  Auswahl-, Zeit- und Modellbindung prüfbar, auch wenn der öffentliche
  Quotenmedian sie nicht mehr zeigt. Keine weiteren Märkte als Ersatz.
- Getrennte Veröffentlichungen: Handball (reguläres 1X2), Volleyball (erster
  tatsächlich angebotener Modellmarkt je Spiel). Kein Nachbau aus bloßen
  Ergebnissen oder Medianwerten. Volleyball benötigt für neue Belege die
  separate, erst ab v3 erfasste Zuordnung. Cricket hat keine freigegebene
  Wettfinder-Modellquelle und wird nicht mit RisikoBet-Rohdaten aufgefüllt.
- Auswahl nach Modellchance, bei Gleichstand Startzeit und Spielschlüssel.
  Kein Sportbonus, keine erzwungene Mischung. Gleicher Anbieter für alle vier
  unterschiedlichen Spiele ohne geteilte Teilnehmer. Die Buchmacher-IDs
  gelten pro Quelle; `chain_prices.py` führt ausdrücklich hinterlegte
  Marken zusammen, keine Teilzeichenketten oder regionalen Zusätze. Unbekannte
  IDs bleiben in ihrer Quelle, widersprüchliche Zuordnungen sind unzulässig.
- Je Original und Anbieter zählt der erste im Vergleich belegte Einzelpreis
  ab 1,20 vor Spielbeginn, nicht nachträglich der höchste. Nur echte Einzelpreise
  mit Abruf ab Berechnung; ein älterer Anbieterstand bleibt zulässig. Bei
  Hockey/Basketball ist ein reiner Abruf ohne separate Anbieteruhr als
  `retrieval` gekennzeichnet. Keine Umdeutung in frische Anbieterzeit.
  Der gemeinsame Vierer ist nicht zwingend zu einem Zeitpunkt spielbar gewesen.

## Betrieb

Nach den normalen Handball-/Volleyball-Schritten, ohne neue Abrufe. Nur ein
Vierer pro Zürcher Tag unter `paired-multisport-once-v3`. Die Versiegelung
trennt ältere Studien. Nicht abgeschlossene oder ungültige Tage gehen in
keinen der fünf Vergleichsarme ein. Für zusätzliche Sportarten werden die
an den Originalbeleg gebundenen Endstände aus den eigenen Archiven geprüft.

Im regulären Journal: `lead_receipt.chain_trial`, bei neuer Prüfung
`candidates.bound_by_sport`, `eligible_by_sport`, `max_at_one_book`.
Nur lesend: `python -B -m chain_trial`. `strategies` enthält die Simulation
mit ggf. älteren Belegen, `fresh_only` nur Vierer mit vier Anbieterzeiten
(maximal 45 Minuten) und Abrufen (maximal 35 Minuten) bei Speicherung.
Ein Vierer mit älteren oder reinen Abrufpreisen heißt `historical`.
Kein Renditenachweis aus Testdaten, keine Rückfüllung früherer Tage.
