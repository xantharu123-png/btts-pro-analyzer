# Fußball: Resultat, beide Teams treffen und Torbereiche

## Umfang

- 98 eindeutige Auswahlen (95 neu, 3 bereits im Modell) in der Fußball-Spielkarte:
  12 für Resultat/Doppelchance & beide Teams treffen, 48 für Resultat/Doppelchance
  & Gesamttore 1,5–4,5, 38 für Resultat & exakte Torzahl bzw. Torbereich.
- W1/W2: alle aufgeführten inklusiven Bereiche von 1–2 bis 5–6 sowie explizit 7+.
  Remis: genau 2, 4 oder 6 und die Bereiche 2–4, 2–6, 4–6. „Jede andere Anzahl“
  ist ohne explizite Restmenge nicht definiert und wird nicht zugeordnet.
- Ausschließlich reguläre Spielzeit. Jede Kombination summiert die gemeinsame
  Wahrscheinlichkeit der Spielstände, die **beide** Bedingungen erfüllen. Kein
  Multiplizieren von Einzelchancen, kein zweiter Modelllauf, kein Preis im Modell.
- Zusatzübersicht neben der vorhandenen Spielanalyse. Die 300 nächsten noch
  nicht gestarteten Begegnungen können über heute und morgen gespeichert werden.
  Keine Änderung der bisherigen Auswahl oder Rangfolge, keine neue Wettfreigabe.

## Preise und Nachweis

- Bereits eingeplante API-Football-Abrufe: nur vollständig geladene Seiten und
  ausdrücklich passende Marktbezeichnung, Auswahl, Spieltermin und Teamrollen.
  Angezeigter Preis ist der Median passender Anbieter, höchstens 24 Stunden alt;
  bekannte Preise unter 1,20 werden ausgeblendet. Fehlende Preise werden weder aus
  dem Modell abgeleitet noch als buchbares Angebot ausgegeben.
- Der N1-Importer kann passende, eindeutig bezeichnete Märkte mit belegtem Termin
  zuordnen; diese Änderung richtet keinen zusätzlichen Buchmacherabruf ein.
- Tests prüfen mathematische Marktdefinition, Ergebnisregeln, Match-/Zeitbindung
  und den Transport vom bestehenden Quotenlauf zur Spielkarte. Neue Kategorien
  haben damit noch keinen historischen Nachweis mit echten, zeitgleich passenden
  Preisen: Die Zusatzübersicht ist keine Rendite- oder Tippfreigabe.
- Erste echte Einträge entstehen im bestehenden Wettfinder-Dienst: Im normalen
  Tageslauf oder nach einem manuell gestarteten Lauf, der ein noch fehlendes
  Kombimarkt-Artefakt einmalig aufbaut, ohne ältere Tagesdaten zu manipulieren.
  Keine rückwirkende
  Ergänzung mit heutigen Preisen, kein zusätzlicher Scan und kein Backup.
