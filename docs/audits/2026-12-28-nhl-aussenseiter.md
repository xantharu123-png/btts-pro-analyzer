# NHL: Außenseiter in engen Spielen – 28.12.2026

## Vor dem Ergebnis festgelegt

- Ausschließlich native NHL-Hauptrunde. Der Favorit hat laut Modell inklusive
  OT/SO mehr als 50 und weniger als 60 % Siegchance. Kein Quotenfavorit.
- Für beide Teams braucht es je fünf verschiedene, bereits zur Modellzeit
  bekannte Ergebnisse derselben regulären Saison. Je Spiel zählt der damals
  letzte bekannte Stand; ein zurückgezogenes Ergebnis entfällt.
- Der Außenseiter hat mindestens vier seiner letzten fünf Spiele gewonnen oder
  mit einem Tor Abstand verloren. Das ist eine gemeinsame Formbedingung, keine
  Aussage, dass er in vier Spielen mindestens zwei Tore erzielt hätte.
- Nur die schon modellierten Richtungen +1,5 (inkl. OT/SO, gleiche Entscheidung
  wie nach 60 Minuten) und über 1,5 eigene Tore **in den 60 Minuten** markieren.
  Die Treffer im Penaltyschießen oder in der Verlängerung zählen nicht als Teamtor.

Im Wettfinder unter dem unveränderten Haupttipp in Hellblau statt im
aufklappbaren Rest. Keine zweite Anzeige derselben Karte, keine Änderung an
Haupttipp, Prozenten, Belegen oder Kombis. Normale Filter gelten weiter.
Erst nach der Modellwahl gilt für jede Linie ihr eigener aktueller Preis:
bekannter Median unter 1,20 blendet nur diese Linie aus. Ohne Angebot kann
eine Modellkarte sichtbar sein, aber es entsteht kein Renditebeleg.

## Herkunft der Hypothese, keine unabhängige Bestätigung

Bestandsauswertung der NHL-Vorabprognosen und Endstände bis zur Nacht auf
den 27.12.2026: 477 Spiele, davon 475 gespeicherte Modellstände und zwei
Rekonstruktionen aus damaligen Daten. 149 Spiele entsprachen dem Profil.
Treffer auf denselben Spielen; Klammern: deskriptive Wilson-Intervalle (95 %,
ohne Korrektur für wiederkehrende Teams oder die Suche nach dem Profil).

| Auswahl | Treffer | Anteil (Intervall) |
|---|---:|---:|
| Außenseiter +1,5 | 114/149 | 76,5 % (69,1–82,6) |
| Außenseiter über 1,5 Teamtore | 129/149 | 86,6 % (80,2–91,1) |
| Favoritensieg | 61/149 | 40,9 % (33,4–49,0) |

Diese Märkte haben unterschiedliche Preise. Die Trefferzahlen belegen keinen
Gewinn; die älteren Spiele ohne zeitgleiche Preispaare nicht nachbepreisen.

## Fortlaufende Vergleichsrechnung

Ab Spielbeginn 28.12.2026 09:00 Europe/Zurich, getrennt vom bisherigen
Archiv einschließlich der vorigen Nacht. Der bestehende Abrechnungslauf
liefert `nhl_lines_review.underdog_profile` mit `matched` (Profil), `other`
(anderes Profil) und `unknown` (unzureichende Historie) für `other:+1.5`
und `other:over:1.5`. Keine neue Abfrage, Tabelle, Datenkopie oder Timer.

Die erste fixierte Prognose je Partie und das erste dazugehörige Vorabpaket
mit genau dieser Linie bleiben maßgeblich. Beide Marktmediane und beide
Einzelpreise beim selben Anbieter müssen mindestens 1,20 betragen. Bei
mehreren gemeinsamen Anbietern zählt die kleinste ID, kein Bestpreis.
Pro Markt nur abgerechnete Paare zählen. Je eine Einheit: Gewinn = Quote
minus eins, Verlust = minus eins, Rendite = Summe durch Anzahl der Paare.
Ohne Paare keine Rendite. Die zwei Märkte desselben Spiels nicht als zwei
unabhängige Spiele zählen. Die bestehende Gesamtauswertung bleibt bestehen.
