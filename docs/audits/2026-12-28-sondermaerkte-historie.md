# Sondermärkte: Was die Voruntersuchung trägt

28.12.2026 · **Historische Modellvergleiche, keine Bilanz der neuen Ansicht.**

Für keine der fünf Sportarten liegen hier historische SpinBetter-Preispaare für dieselben Spiele, Märkte und Zeitpunkte vor. Aus einer besseren Prognose folgt kein nachgewiesener Wettvorteil. Heutige Beispielquoten wurden nicht rückwirkend eingesetzt.

## Welche Frage wurde getestet?

Je Spiel und Ereignis: Wie gut schätzt die jeweilige Rechnung den Ausgang (0/1) im Vergleich zur historischen Häufigkeit? **Brier** = mittlerer quadratischer Fehler, **kleiner** ist besser. **Δ Brier = Brier der Basis minus Brier des Modells**, also ist **positiv** besser. Keine Rangliste zwischen unterschiedlichen Märkten. „Ja“ zählt eingetretene Ereignisse unter allen geprüften Spielen, nicht gewonnene Wettscheine.

| Historische Frage | Ja / n | Anteil in % [95 %] | Δ Brier [95 %] |
|---|---:|---:|---:|
| Fußball: Gast gewinnt mindestens eine Hälfte | 214/489 | 43,8 [39,5; 48,3] | +0,0256 [0,0150; 0,0391] |
| Fußball: Heim gewinnt mindestens eine Hälfte | 294/489 | 60,1 [55,0; 64,5] | +0,0151 [0,0023; 0,0296] |
| Fußball: Heim zuerst bei zwei Toren | 118/277 | 42,6 [36,9; 47,8] | +0,0264 [0,0137; 0,0407] |
| Fußball: Gast zuerst bei zwei Toren | 71/277 | 25,6 [22,4; 29,0] | +0,0213 [0,0116; 0,0348] |
| Fußball: Keiner erreicht zwei Tore | 154/489 | 31,5 [26,3; 37,3] | +0,0046 [−0,0030; 0,0119] |
| Fußball: Gast trifft mindestens zweimal in Folge | 76/277 | 27,4 [23,9; 31,6] | +0,0278 [0,0163; 0,0430] |
| Fußball: Heim trifft mindestens zweimal in Folge | 113/277 | 40,8 [34,0; 47,7] | +0,0119 [0,0003; 0,0253] |
| Handball: Heimteam 30+ Tore | 181/271 | 66,8 [61,0; 72,1] | +0,0307 [0,0188; 0,0426] |
| Handball: Heimteam 33+ Tore | 120/271 | 44,3 [38,5; 50,2] | +0,0379 [0,0269; 0,0489] |
| Handball: Gast 30+ Tore | 153/271 | 56,5 [50,5; 62,2] | +0,0326 [0,0141; 0,0511] |
| Handball: Gast 33+ Tore | 92/271 | 33,9 [28,6; 39,8] | +0,0353 [0,0128; 0,0577] |
| Volleyball: Modellfavorit gewinnt ≥2 Sätze in Folge | 784/1.011 | 77,55 [74,90; 79,93] | +0,0146 [0,0098; 0,0193] |
| Tennis: beide je ≥2 Doppelfehler | 4.485/9.364 | 47,9 [46,1; 49,8] | +0,0074 [0,0044; 0,0102] |
| E-Sport: Modellaußenseiter Bo3 +1,5 Maps | 166/236 | 70,3 [64,2; 75,8] | +0,0088 [−0,0031; 0,0206] |
| E-Sport: Modellaußenseiter Bo5 +1,5 Maps¹ | 13/25 | 52,0 [33,5; 70,0] | −0,0134 [−0,0537; 0,0269] |
| E-Sport: Modellaußenseiter Bo5 +2,5 Maps | 19/25 | 76,0 [56,6; 88,5] | −0,0129 [−0,0380; 0,0122] |

¹ Gegenereignis zu „Favorit −1,5“; bei halber Linie kein Push. Der quadratische Fehler ist für (1−p, 1−y) derselbe wie für (p, y).

95-%-Intervalle: Fußball und Volleyball nach Spieltagen, Tennis nach Turnieren (Bootstrap). Handball und E-Sport: Wilson für Anteile, gepaarte Fehlerdifferenzen nach Wochenblöcken bzw. Spieltagen gruppiert. Keine gemeinsame Korrektur für alle Voruntersuchungen. Mehrfach auftretende Teams, kleine Teilgruppen und bereits bekannte Häufigkeiten begrenzen die Aussagekraft.

## Was die neue Auswahl anders macht

[Die Ansicht „Sondermärkte“](../../special_markets.py) verwendet die aktuelle Tagesdatei und die gültigen Handball- und Volleyballprognosen bis Spielbeginn. Reihenfolge: zuerst Spielbeginn, innerhalb der Partie absteigende Modellchance. Die Studien prüften einzelne Ereignisse, **nicht** diese Sortierung oder die jeweils oberste Zeile. Keine neuen Haupttipps. Erst nach der Berechnung entfallen Fußballlinien mit exakt zugeordnetem Preis unter 1,20. Ohne Preis bleibt die Prognose sichtbar; weder Siegquoten noch manuelle Vergleichswerte ändern die Modellchance.

- **Fußball.** BetBoy-Vorabprofile, 01.–30.11.2026 im Training, 01.–27.12. im Test (Zürich). Basis: November-Ligaanteil mit 20 Spielen zum Gesamtanteil geglättet. 488/489 Trainings-/Testspiele für Halbzeiten und „keiner“, 249/277 mit Torfolge für die übrigen vier Fragen. Deshalb lassen sich die drei Trefferzahlen des Rennens nicht addieren. Die Tabelle bewertet den [neuen Rechenkern](../../special_football.py) auf denselben Dezemberprofilen: Torrennen auf Summe eins normiert, logische Grenzen aus den Teamtorlinien berücksichtigt. Beispiel Heim zuerst: Δ +0,0264 statt +0,0257 im ersten binären Vergleich. Das ist **kein neuer Blindtest**. Alle 489 Testprofile hatten die Formstärke-Version; die App fordert zusätzlich `same_competition`, eine gemeinsame Revision und ein Torprofil auf jeder Seite. Der Archivtest filterte nicht nach `same_competition`. „Gast gewinnt eine Hälfte“ traf gegenüber X2 auf denselben 489 Spielen netto 10,4 Prozentpunkte seltener [−14,8; −6,3], gegenüber Gastsieg 14,7 Punkte öfter [11,7; 17,8]. Kein Favoritenfilter.
- **Handball.** Fünf Ligen, 01.11.–23.12.2026. Historisch rollierende Liga-Basis gegen eine logistische Regression aus vier bis zehn früheren Saisonspielen je Team. Die beiden Heimlinien, nicht aber die Gastlinien, blieben nach Holm-Korrektur für 43 Teamsportfragen auffällig. Die Teilgruppe Heim 30+ (55/67, 82,1 % [71,3; 89,4]) begann beim 75. Perzentil der Trainingsprognosen. Heimsieg dort 52/67 (77,6 % [66,3; 85,9]); nur sieben unterschiedliche Ausgänge. [Heute](../../special_team.py) beide Seiten, **kein Perzentilfilter**: gewichtete Torverteilung mit Gegnerstärke und Heimvorteil, 90 Tage Halbwertszeit, mindestens 40 Ligaspiele im verbundenen Gegnernetz, acht je Team, vier je Rolle. 30+ = über 29,5; 33+ = über 32,5 in 60 Minuten. Die 82,1 % gelten nicht für dieses andere Modell.
- **Volleyball.** Sechs Ligen, Basis 2023/24 (996 Spiele), Test 2024/25. Auch drei Sätze in Folge zählen. Der Vorsprung gegenüber dem Sieg betrug nur +2,18 Prozentpunkte [0,81; 3,50]; ab 90 % Matchsiegchance 0,00 [−2,76; 2,66] bei n = 181. „Sieg mit Satzverlust“ war eine andere Frage: 405/1.011, 40,06 % [37,11; 43,06]. [Heute](../../special_sets.py) beide Seiten ohne diese Stufen, 3:1 oder 3:2 getrennt von der Serie. Historisch konstante unabhängige Satzchance; heute auch kalibrierte Endstandgewichte möglich, gleich gewichtete legale Folgen je Endstand.
- **Tennis.** ATP einschließlich Challenger, 2024 als Basis, 2025 als Test. Mindestens acht verwertbare Spiele je Spieler im Vorjahr; Belag und beide Spielerprofile für das gemeinsame Ereignis. Im oberen Fünftel 1.113/1.873 (59,4 % [56,7; 62,1]) statt prognostizierter 63,7 %. [Heute](../../tennis/double_faults.py) ATP Best-of-three mit eindeutig zugeordneten, zum Modellzeitpunkt eingefrorenen Vorjahresdaten. Kein Fünftelfilter, kein Ersatz bei fehlenden Statistiken. Kein Nachweis der damaligen Datenverfügbarkeit.
- **E-Sport.** BetBoy-Shadow: 469 frühere Serien als Basis nach Titel und Format, Test 01.11.–27.12.2026 (UTC). Das Archiv betrachtete hier die Gegenseite der Modellwahl. [Heute](../../special_team.py) beide Teams mit belegtem Format und passender Elo-Seite. Die Umrechnung setzt unabhängige Maps mit gleicher Gewinnchance voraus. Bo3 +1,5 braucht eine gewonnene Map, Bo5 +1,5 zwei, Bo5 +2,5 eine. Keine Mapwahl im Modell; alle drei Δ-Intervalle schließen null ein.

**Belege:** lokale Auswertungen unter `C:/Projekt/BetBoy/output/spinbetter-20261228/tiefe/`: `fussball-studie.md`, `fussball-profil.md`, `fussball-plus.md`, `teams-Bericht.md`, `teams-plus-Bericht.md`, `satz-bericht.md`, `satz-plus.md`, `esport-serien.csv` und `esport-cricket.md`. Für Fußball: [November-Koeffizienten](../../scripts/fit_special_football.py) aus `fussball-replay.py`, Dezember-Nachrechnung mit `projections()`, 20.000 Ziehungen ganzer Spieltage. Die alten Aggregatdateien enthalten noch die unbeschränkten Einzelschätzungen.

**Nächster Nachweis:** dieselben Regeln auf neuen Partien prüfen, mit vorab festgehaltenen Chancen, exakter Marktdefinition, zeitgleichen Preisbelegen je Vergleichspaar und eindeutiger Abrechnung. Keine nachträgliche Auswahl von Ligen, Schwellen oder Siegern.
