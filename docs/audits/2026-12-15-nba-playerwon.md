# NBA und NHL: Verarbeitung der regulären Antworten · 15.12.2026

Stand vor der Änderung: `df2cd98`. Im VPS-Abrufprotokoll lagen für den
US-Tag 14.12. eine abgelehnte NBA-Antwort und im Journal drei abgelehnte
PlayerWON-Antworten vor. Es ist nur `ValueError` überliefert, keine Rohantwort.
Der konkrete damalige Auslöser lässt sich deshalb nicht nachweisen.

## Korrektur

- [Ball Exclusives, Daily slate](https://ballexclusives.com/data/api/):
  Quelle, Datum (US Eastern), Liga, Aktualität und Anzahl gelten für die ganze
  Antwort. Bei passenden Kopfdaten prüft der Tagesdienst Spiele einzeln.
  Doppelte IDs werden beidseitig verworfen, auch für Rücknahmen. Kürzel und
  Namen müssen weiterhin zueinander passen. Nur bestätigte Endstände mit zwei
  konsistenten Siegerkennzeichen werden gespeichert. Teilfehler bleiben am
  Tagesabruf als `partial` mit Ursache und Anzahl sichtbar.
- [PlayerWON, NHL player availability](https://www.playerwon.ca/data/nhl/availability/):
  CSV-Feldbeschreibung geprüft am 15.12.2026, Saison 20262027, players/live.
  Es zählen nur Vorabberichte für beide Teams zum selben Spiel. Prüfmarkierung,
  fehlende Spieler-ID, nicht passende Zeit oder kaputte Zeile sperren die
  betroffene Partie. Ohne zuordenbare Spiel-ID oder gültigen Spaltenkopf
  wird die ganze Antwort abgewiesen. Weder Diagnose noch Name gehen ins Journal.
  Gelistet ist nicht gleich sicher ausgefallen. Keine numerische Freigabe.
- Am 14.12. waren beide UTC-Plätze um 18:15 und 21:15 MEZ verbraucht; um
  00:15 war kein Platz mehr frei. Der 03:15-Lauf nutzte schon einen Platz
  des 15.12. für die vorige US-Nacht. Der letzte Platz bleibt jetzt für den
  letzten regulären 3-Stunden-Takt vor dem ersten noch offenen Spiel bzw.
  UTC-Wechsel reserviert (15 Minuten Laufzeitpuffer). Late Games des US-Vortags
  können nur einen Platz nutzen. Keine neuen Abrufe, Timer oder Wiederholungen.

## Nachweis

Netzfreie Tests mit gemischten Antworten und beiden Budgetsituationen.
Für den echten Nachweis nur die regulären Journale lesen: `nhl_personnel`
mit `received.playerwon`, `listed`, `playerwon_rejections` und `issues`;
für NBA `history_requests` und die neuen Ergebnisrevisionen getrennt zählen.
Ein technisch erfolgreicher Dienst allein beweist keinen Datenempfang.
