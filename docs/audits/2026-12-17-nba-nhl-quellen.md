# NBA-Endstände und NHL-Verletzungsmeldungen · 17.12.2026

## NBA

Im regulären Lauf am 17.12. hatte NBA-Slate zwei Zeitfehler und dann HTTP 429.
Das frühere break übersprang sowohl die Sicherung der Spielkennung als auch den
unabhängigen Ergebnisplatz. Es gab keinen belegten Fehlversuch bei NBA.com.
Für alte Zeitfehler lässt sich die Richtung nicht rekonstruieren; künftig getrennt:
slate_clock (fehlt/ungültig), slate_clock_expired (ab 24 h), slate_clock_future.

- Originale vor dem ersten Abruf merken. Bereits aus der Tagesdatei verschwundene
  Spiele nur aus dem schreibgeschützten RisikoBet-Archiv, mit geprüfter Revision,
  Hash, Teamidentität und vor Spielbeginn beendetem COMPLETE- oder PARTIAL-Lauf.
  Kein Zurückdatieren, kein Import von Quoten oder Tor-/Punktzahlen aus dem Archiv.
- 401/403/429 beendet weitere Anfragen beim betroffenen Anbieter. Nur für offene,
  eindeutig gebundene Spiele der letzten 72 h darf der reguläre vierte Platz an die
  [NBA-Saisondatei](https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json)
  gehen. Vier Abrufe pro UTC-Tag bleiben die Obergrenze. Abgesagte, vertauschte,
  verschobene, doppelte und schon entschiedene Fälle nie umdeuten.
- Produktionsarchiv lesend geprüft: 401910116, POR–DEN, Beginn 16.12. 04:00 UTC,
  belegter Laufabschluss 02:43:19 UTC, Frist bis 19.12. 04:00 UTC. Die Identität
  ist wieder erreichbar. Die Testpunktzahlen sind synthetisch. Erst nach regulärem
  Empfang Quelle, source_event_id, gültigen Finalstatus und Ergebniszuordnung prüfen.

## NHL

Ohne konfigurierten PuckAPI-Zugang und nach protokollierter Ablehnung (401/403)
von PlayerWON und ESPN wird der nächste fällige Abruf durch den öffentlichen
[Verletztenbericht von Puck Nightly](https://pucknightly.com/injuries) ersetzt.
[Quellen und Aktualisierung](https://pucknightly.com/methodology). Keine unabhängige
zweite Bestätigung. Keine neue Registrierung, Wiederholung oder zusätzliche Aufgabe.
Die beiden Tagesplätze für die kostenlosen Ausfallberichte bleiben gemeinsam limitiert.

- Prüfen: HTTP-Antwort und Prüfzeit des Berichts, US-Ostküsten-Spieltag, unter drei
  Stunden alt, alle 32 Clubs und Summen konsistent. Keine Einträge aus dem Änderungsverlauf.
  Nur ausdrücklich gemeldete Ausfälle, Reserve und Sperren zählen, nicht Day-to-day.
  Nur Teamanzahlen speichern, weder Namen noch Diagnosen oder freie Texte.
- Eigener Faktor nightly_out_count im prospektiven Vergleich. Keine Mischung von
  Stichproben mit ESPN, keine Umdeutung in fehlende Eiszeit. Weiter mindestens
  40 passende Trainingsspiele und Variation. Keine Freigabe für sichtbare Modellwerte.
- Im regulären Betrieb sind received.puck-nightly sowie die tatsächlich vor Beginn
  gespeicherten Teamwerte der Nachweis. listed=0 allein reicht nicht; bei issues
  oder Layoutwechsel bleibt der Eingang ungeklärt. Kein Zusatzscan oder Backup.
