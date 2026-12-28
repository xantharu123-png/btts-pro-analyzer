# Schussmehrheit im Fußball · historischer Vergleich vom 28.12.2026

**Abrechnung:** Gesamtschüsse (Total Shots) im selben abgeschlossenen Spiel,
reguläre Spielzeit mit Nachspielzeit, als Heim / Gleichstand / Gast. Nicht
Schüsse aufs Tor. Das Remis ist eine eigene Möglichkeit, kein halber Sieg.

**Daten:** Das vorhandene Fußball-Replay („vollkatalog/fussball-replay.py“,
Funktion `samples()`) ordnet den vor Anpfiff verfügbaren Torprofilen eindeutig
zugeordnete Schusszahlen beider Mannschaften zu. Der Test betrifft rekonstruierte
Vorabprofile, nicht nachgewiesene Anzeigen oder gesetzte Wetten.

**Rechnung:** Auf den November-Spielen ein gemeinsames Dreiklassenmodell
mit Softmax und Ridge 10 je standardisierter Heim- und Gaststeigung.
Drei Parameter: Heimvorteil und Steigung auf der Differenz beider Vorab-
Torerwartungen, gespiegelt für die Gäste, dazu ein konstanter Remis-Logit. Keine Quote, kein späterer Spielverlauf und keine
Endstatistik als Merkmal. Ohne gültiges Vorabprofil keine Ausgabe. Die übrigen
sieben Schätzungen ändern sich nicht.

## Zeitlich getrennte Prüfung

- Training 01.–30.11.: n = 212, Verteilung Heim / Remis / Gast: 133 / 9 / 70.
- Prüfung 01.–27.12.: n = 229 auf 25 Tagen. Vergleichsmaßstab:
  November-Häufigkeit je Liga, geglättet mit 20 Spielen zur November-Gesamtrate;
  ohne Ligahistorie gilt nur für die Vergleichsrechnung die Gesamtrate.
- Die Trefferanteile zeigen 95-%-Wilson-Intervalle. Kleinere Brier-Werte
  sind besser; Differenz = Vergleich minus Modell. Intervalle der Differenzen:
  gepaarter Tagesbootstrap mit 20.000 Wiederholungen, 95 %, Startwert 2412.

| Ausgang | n | Anteil im Test [95 %] | Ø Modell | Brier Vergleich | Brier Modell | Differenz [95 %] |
|---|---:|---:|---:|---:|---:|---:|
| Heim | 135 | 58,95 % [52,48; 65,12] | 62,69 % | 0,24996 | 0,20423 | 0,04573 [0,02960; 0,06136] |
| Remis | 11 | 4,80 % [2,70; 8,40] | 4,11 % | 0,04709 | 0,04589 | 0,00120 [0,00049; 0,00203] |
| Gast | 83 | 36,24 % [30,29; 42,65] | 33,20 % | 0,23569 | 0,18965 | 0,04604 [0,03411; 0,06017] |
| Gesamt (Summe) | 229 | – | – | 0,53275 | 0,43977 | 0,09297 [0,06633; 0,12023] |

**Retrospektive Prüfung:** Eine erste Variante mit unabhängigen Steigungen
für Summe, Abstand und gerichtete Differenz erzielte auf denselben 229 Spielen
0,44593 Brier (Vorsprung zur Liga 0,08681 [0,05586; 0,11906]). Beim Extremtest
mit 4,9 : 0,2 erwarteten Toren stieg die Chance auf Schussgleichstand jedoch auf
49,15 %. Deshalb die einfachere symmetrische Variante, nicht die frei geschätzten
Steigungen. Die Intervalle erfassen diese Modellauswahl nicht.

**Grenzen:** Die Remisklasse ist für die vollständige Verteilung nötig;
mit nur 9 Unentschieden im Training ist daraus kein gesondert bestätigter
Remis-Tipp abzuleiten. Die Dezember-Spiele waren bereits Teil der Suche
nach interessanten Märkten und sind keine zweite unabhängige Bestätigung.
Ohne zeitgleiche historische Preise ist keine Rendite belegt.

**Reproduktion:** Im bestehenden, nur lesenden Archiv-Replay den Teil bis
vor `def inventory(games):` mit `scripts/fit_special_shots.py` ausführen.
Die Ausgabe enthält nur aggregierte Kennzahlen und die drei in
`special_football._SHOTS` hinterlegten Koeffizientenzeilen. Kein Sportabruf.
