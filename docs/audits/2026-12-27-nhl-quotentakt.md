# NHL: Fälligkeit und Quotenbelege – 27.12.2026

## Ausgangslage (VPS 3540fc9, 12:15 Europe/Zurich)

- betboy-quotes.service 12:15:11 bis 12:15:44, Exit 0. Journal
  sources.team_sports.nhl_lines: 8 Spiele, 8 erstmalig gespeichert,
  0 Preispakete. Bestätigt in nhl_lines_v1.db (8 games, 0 offers).
- team_sport_quotes.json: sieben native NHL-Spiele 2026020612–618 mit
  Versuch um 09:15:23,008506, neuer Prüfzeitpunkt 12:15:21,851114.
  Fehlbetrag 1,157392 Sekunden zur alten Einzelprüfung. Die sieben früheren
  H2H-Preise sind kein gemeinsamer Abruf mit den neuen Modellmärkten.
- Minnesota Wild gegen Vegas Golden Knights (2026020619, 28.12. um 20:00)
  war der einzige neue NHL-Versuch. Über beide Eishockeyquellen zwei
  Spielplan- und sieben Quotenanfragen, alle HTTP 200 ohne erfassten
  Anfragefehler (api_budget_events). Sechs europäische Spiele mit frischen
  Siegpreisen, Minnesota ohne Treffer im Preis-Cache und ohne gespeichertes
  Paket. Kein historischer Rohinhalt oder Ablehnungsgrund für dieses Spiel.
  Weder Angebotsmangel noch Zuordnungsfehler ist damit bewiesen.

## Korrektur

Der reguläre Teamsportzweig verwendet pro Spiel dieselbe Fälligkeit wie der
[äussere Takt](2026-10-25-quotenlauf-toleranz.md): ab 2 h 45 min für
den dreistündlichen Timer. Kein Verstellen der Stempel. Direktaufrufe bleiben
bei drei Stunden. Kein neuer Timer oder zusätzlicher Abrufweg. Priorisierung,
8er-Ereignislimit je Sport, 9er-Minutenlimit und Tagesreserve bleiben bestehen.

Im Journal erklärt sources.team_sports.nhl_lines.events je gültiger NHL-ID
den Status dieses Laufs: Wartezeit, Minuten-/Ereignislimit, Frist, fehlende
Zuordnung, Anbieterantwort ohne Angebote, falscher oder doppelter Spielbezug,
fehlender Markt, unvollständiges Preispaar oder gespeichertes Paket.
Nur feste Codes; kein Rohinhalt. Ein gespeichertes Paket beweist nicht
die Abdeckung jeder Linie.

nhl_lines_review.coverage zählt dagegen **kumulativ** eingefrorene
Spiel-Linien je Marktgruppe und separat pick:over:1.5. n = missing +
below_floor + priced; paired ist eine Teilmenge von priced (Alternative
und Sieg im selben Paket beim gleichen Buchmacher, beide ab 1,20, auch der
jeweilige Median). Fehlender Preis ist kein niedriger Preis. PR #243 bleibt
massgeblich: Erstbeobachtung pro Linie, keine Ersatzmärkte. Offene Spiele
tragen nur zur Abdeckung bei; Treffer, Netto und Rendite erst nach Endstand.

## Produktionsprüfung

Nächsten regulären Lauf anhand von Journal, Versuchsstempeln und
gespeicherten Paketen prüfen. Kein Nachholen des Mittagslaufs, kein
nachträgliches Füllen von Quoten und keine Aussage zur Rendite aus Tests.
