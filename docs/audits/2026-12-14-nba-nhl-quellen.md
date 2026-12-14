# NBA-Ersatzquelle und NHL-Verfügbarkeit · 14.12.2026

## NBA

Im Tagesdienst am 14.12. verweigerte ESPN den Spielplan mit HTTP 403.
Die vorhandene Ergebnishistorie auf dem VPS enthält 235 verschiedene abgeschlossene
ESPN-Spiele (30.10.–01.12. UTC, alle 30 NBA-Teams, letzter gespeicherter
Stand je Spiel). Bestandszählung, keine Stichprobe zur Wettqualität.

- Quelle: [Ball Exclusives](https://ballexclusives.com/data/), [Schnittstelle](https://ballexclusives.com/data/api/),
  Dokumentation geprüft am 14.12.2026. Nur Tagesübersichten für NBA, keine
  Quoten, Boxscores oder Spielprognosen des Anbieters. Kein API-Schlüssel.
- Im fälligen regulären Systemdienst ersetzt diese Quelle ESPN. Heute und
  morgen in Zürich teilen höchstens vier Tagesantworten je UTC-Tag. Die drei
  überlappenden US-Ostküsten-Daten und der Abend davor decken auch erst nach
  dem vorherigen Lauf beendete Spiele ab. Der Job soll keine ältere Lücke nachladen.
  Kein Folgeversuch bei 401, 403 oder 429. EuroLeague separat wie bisher.
- NBA-Slate ist der gemeinsame interne Schlüssel. Neue Spiel- und Ergebnisdaten
  tragen zusätzlich die Herkunft BallExclusives. Nur die Trainingsansicht
  kann vorhandene NBA-Finals von ESPN mit geprüfter ID und Teamkürzel verwenden.
  Diese behalten ihre Empfangszeit, Herkunft und ein eigenes ID-Präfix.
  Keine Umdeklaration in der Datenbank, keine Abrechnung zwischen Anbietern.
- Nur zeitlich passende, noch nicht begonnene Spiele. Endstände müssen
  einschliesslich Verlängerung entschieden sein und zu beiden Siegerkennzeichen
  passen. Der Ergebnisempfänger prüft ID, Teams, Seiten und Start. Meldungen
  nach Start fliessen nicht nachträglich in eine Prognose ein.

## NHL

[PlayerWON NHL Player Availability](https://www.playerwon.ca/data/nhl/availability/),
[Nutzungsbedingungen](https://www.playerwon.ca/data-use/), Dokumentation geprüft
am 14.12.2026. CSV, dataset=players, capture_type=live, Saison aus Spieltag,
start=end=Spieltag in New York. Der Empfangszeitpunkt steht am einzelnen Beleg.
Keine Übernahme von Namen, Diagnosen oder Prognosen des Lieferanten.

- Genau eine Ausfallquelle: PuckAPI bei vorhandenem Schlüssel, sonst PlayerWON
  ab 12 Uhr Ortszeit in New York für bereits gepaarte NHL-Prognosen. Höchstens
  zwei Versuche je UTC-Tag; Torhüter weiterhin unabhängig davon. Keine neue Timer-Einheit.
- Beide Teams müssen erkennbar sein. Pro Seite ein konsistenter Vorabstand,
  nur eindeutige IDs, keine Prüfmarkierung, keine historischen Rekonstruktionen.
  Nur als verletzt oder gesperrt gelistete Spieler zählen; eine Nichtnominierung
  allein ist kein Ausfall. Null gelistete Minuten ist kein Gesundheitsnachweis.
- Internes Merkmal reported_absence_share: Anteil der Einsatzsekunden betroffener
  Feldspieler im letzten vollständigen Spielbericht (18 Feldspieler). Getrennt
  von PuckAPI, niemals fehlende Meldungen durch null ersetzen. Erst ab 40
  geeigneten Paaren mit Variation lernbar. Keine automatische Freigabe des
  Effekts für öffentliche Prozentwerte.

## Nachweis

Netzfreie Tests mit Anbieterformaten und lokaler Testdatenbank. Im Journal erst
nach dem jeweiligen regulären Dienst prüfen: NBA-Tagesfenster, Spielanzahl und
Fehler; NHL received.playerwon und listed getrennt von den Startern prüfen.
Erfolgreiche Softwaretests belegen weder Anbieterabdeckung noch bessere Tipps.
