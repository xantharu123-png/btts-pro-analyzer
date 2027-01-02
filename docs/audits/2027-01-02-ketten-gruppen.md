# Kettenvergleich – bis zu vier getrennte Gruppen

Owner-Entscheid 02.01.2027: keine zusätzliche Prozentgrenze, keine
Mischpflicht. Die [v3-Regeln](2027-01-02-ketten-multisport.md) für die
Erst-Haupttipps, ihre Marktbindung und die ersten Buchmacherbelege bleiben.
Jede Gruppe braucht vier verschiedene Spiele und einen gemeinsamen Buchmacher
mit je mindestens 1,20. Dieser kann von Gruppe zu Gruppe wechseln. Alte
Anbieterstände sind Vergleichspreise, kein Nachweis heutiger Spielbarkeit.

## Ablauf

- Der bisherige versiegelte Vierer bleibt Gruppe 1. Die Felder auf oberster
  Ebene im Bericht beschreiben weiterhin ausschließlich diesen Vergleich.
- Nach einer vollständigen regulären Veröffentlichung: bereits verwendete
  Ereignisse, Aliase, Teilnehmer und Namen ausnehmen. Auf dem Rest pro Gruppe
  dieselbe Modellrangfolge anwenden. Freie Plätze können später am selben
  Spieltag mit bis dahin noch nicht gestarteten Spielen ergänzt werden.
  Keine Rückfüllung abgeschlossener Tage. Nachtregel und Zeitfenster wie v3.
- Gespeicherte Belege sind unveränderlich. Die Zusätze 2–4 nutzen die eigene
  Tabelle `chain_additional_groups` mit Tag, Regel, Position, Zeitpunkt,
  vollständigem v3-Beleg und Prüfsumme. Vor Schreiben alle belegten Positionen
  unter SQLite-Schreibsperre erneut prüfen. Bei Bruch der Reihenfolge,
  Überschneidung oder unzulässigem Beleg wird nur der intakte Anfang gelesen;
  kein Ersetzen fehlerhafter Gruppen.
- Pro Gruppe: drei höchstrangige Haupttipps nach Startzeit (bei Gleichstand
  Modellrang), vier nach Modellrang, Einzelwetten auf dieselben drei bzw.
  vier und normale Viererkombi. Erst bei vier bestätigten Ergebnissen werten,
  ungültige Gruppen separat. `python -B -m chain_trial` liefert
  `by_group` mit getrennter Rendite, Verlustserien und `fresh_only` je
  tatsächlich belegter Position. Nicht vier Tagesgruppen als vier unabhängige
  Tage auslegen. Eine spätere Gruppe kann zu einem anderen Zeitpunkt und auf
  einer anderen Grundgesamtheit entstanden sein.
- Wettfinder → rechte Spalte → Kettenvergleich: nur lesend unter derselben
  Zugangsprüfung wie die Tageskombis. Gruppen sind Simulationen, keine
  Ausführungsanweisung. Reihenfolge kann von der chronologischen Folge
  abweichen; auch bei aufsteigenden Startzeiten ist die Abrechnung der
  vorherigen Partie vor dem nächsten Anpfiff nicht gesichert. Keine Aussage
  zur Kettenabrechnung eines bestimmten Buchmachers. Keine Einsatzänderung,
  keine automatische Wettplatzierung, keine neuen Anbieterabrufe.

Die getrennten Ergebnisse werden aus den unabhängigen Original- und
Ergebnisbelegen gelesen. Softwaretests belegen keinen Wettvorteil.
