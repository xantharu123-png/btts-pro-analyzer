# Basketball-Quellen und Live-Zeitfenster, 12.12.2026

## Befunde vor der Änderung

- Reguläres Wettfinder-Journal 06.–12.12.: Die NBA-Spielplanabfragen für
  Vorschau und Spieltag meldeten jeweils HTTP 403. Am 12.12. endete der
  Lauf mit einem Fehler bei RisikoBet-Basketball. Die Ablehnung erklärt
  keinen Grund auf Anbieterseite und sagt nichts über die EuroLeague aus.
- Nur lesende Auswertung des Live-Archivs am 12.12. um 21:34 CET:
  166 Beobachtungen aus 17 Spielen, alle zwischen Minute 1 und 16.
  Für 11 Spiele lagen Endstand und End-Ecken vor. Kein Spiel erreichte
  ein Prüfzeitfenster. Dies sind Bestandszahlen, keine Trefferquoten.

## Änderungen und Nachweis

- Innerhalb eines Durchgangs nach eindeutiger ESPN-Ablehnung (401/403/429)
  ohne NBA-Ereignis keine erneute NBA-Abfrage für den anderen Tag oder
  die Historie. Die Ablehnung bleibt ein Fehler. EuroLeague bleibt unabhängig.
  Kein dauerhafter Sperrvermerk; HTTP 503 sperrt den anderen Tag nicht.
- Bei der Basketballverarbeitung gilt die Uhr nach dem Laden. Inzwischen
  begonnene Spiele werden nicht als Vorabprognosen ausgegeben.
- Der Archivbericht trennt Beobachtung vor Minute 30, Rohabdeckung bei
  Minute 30–34, 60–64 oder 75–79 und tatsächlich auswertbare Verläufe.
  Unveränderte Qualitätsregeln, keine neuen Datenabrufe.
- 515 gezielte Offline-Tests bestanden. Die Tests mit simuliertem HTTP-Status
  belegen die Fehlerbehandlung, keinen wiederhergestellten Anbieterzugang.
  Nächster Nachweis: reguläres Journal und echter Besuch des Live-Tabs.
