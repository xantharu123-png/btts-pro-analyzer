# Live-Start und Tennis-Quellen

Ausgangsstand: `1525ad5` am 11.12.2026. Nur vorhandene Betriebsbelege
und lokale, simulierte Antworten. Kein zusätzlicher Sportabruf.

## Live-Ticker

Im Abrufprotokoll und in den Anzeigebelegen lag der letzte Eintrag
beim Abendcheck am 10.12. um 21:15 Uhr (Zürich). Aus fehlenden Einträgen
folgt weder, dass kein Tab offen war, noch, dass einer der folgenden
reproduzierten Fehler beim Owner eingetreten ist:

- War die Sitzung beim ersten Rendern nicht verbunden, wurde die
  automatische Aktualisierung gar nicht registriert. Die Freigabeprüfung
  steht jetzt innerhalb der wiederkehrenden Ansicht. Ohne Verbindung,
  Live-Bereich und Berechtigung gibt es weiterhin keinen Abruf.
- Der lokale Hintergrundjob-Check kann schon vor Budget und HTTP abbrechen.
  Früher wartete der Ticker danach bis zu fünf Minuten auf die Suche bzw.
  zwei Minuten auf Details. Jetzt prüft er die Bereitschaft beim nächsten
  15-Sekunden-Takt erneut. Schon abgerufene Gruppen behalten ihre Frist.
  Der 5-/1-Minuten-Takt für echte Anfragen, Fehlerpausen des Anbieters
  und das Tageslimit bleiben unverändert.

Nach Freigabe: Beim echten Öffnen die Statuswechsel `Live-Ticker:` aus
dem App-Journal mit `live-ticker:discover` und `live-ticker:details` im
Budget abgleichen. Nur neue Anzeigebelege beweisen angezeigte Tipps;
`ready` bedeutet lediglich, dass Spielstände vorhanden sind.

## Tennis

Am 11.12. verweigerten SofaScore und ESPN (ATP/WTA) im regulären Lauf
den Zugriff mit HTTP 403. Die Ursache beim Anbieter ist unbekannt. Die
letzten 2.500 Zeichen aus dem Pipeline-Protokoll sind keine vollständige
Abrufzählung. 197 offene ESPN-Prognosen verteilten sich am Abend auf
28 ATP- und 41 WTA-Tour-/Datumsgruppen.

Der Tagesplan kommt vor den historischen Ergebnissen, neuere Ergebnisse
vor älteren. Die Abrechnung bleibt vor der Modellberechnung. BetBoy
sendet keinen fremden Referrer. HTTP 401, 403 oder 429 verschiebt weitere
Ergebnisabfragen derselben Quelle und Tour nur für diesen Lauf. Gültige
Teildaten bleiben erhalten, fehlende Endstände offen, Ausfälle bleiben
sichtbar. Die reguläre Folgerunde beginnt ohne Sperre.

Offline-Nachstellung mit derselben Gruppenzahl, alle Anfragen HTTP 403:
72 versuchte Abrufe vor der Änderung, 3 danach. Das ist kein gemessener
Verbrauch auf dem VPS. Bei einem Ausfall nur auf ATP bleiben beide
simulierten WTA-Spieltage abrufbar. Ein HTTP 503 sperrt keinen anderen
Spieltag. Der kompakte Eintrag `Tennis-Quellen:` trennt Spielplan,
Ergebnisse und zurückgestellte Gruppen. `json` belegt nur den Empfang
einer lesbaren Antwort, keine gültige Paarung oder gespeicherte Prognose.

Produktionsnachweis erst nach einem regulären Lauf mit dem neuen Code:
Zugriffsstatus, Kontextaufnahme, gespeicherte Prognosen und Exitcode
getrennt prüfen. Kein Modellwechsel und kein Nachweis besserer Wettqualität.
