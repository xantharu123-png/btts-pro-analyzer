# Eckkombis – vor der ersten Modellrechnung festgelegter Vergleich (29.12.2026)

Nur Archiv. Kein Marktpreis als Merkmal, keine Anbieteraufrufe. Weder
Spielausgang noch Eckenmehrheit bilden das jeweils andere Ergebnis ab.
Für Heim/Gast und beide Linien 9,5 und 10,5 je Über und Unter. Je Spiel
eine gemeinsame Verteilung über Sieg/Remis/Niederlage nach Toren,
Eckendifferenz (+,0,−) und Eckensumme (0–9,10,11+). Daraus summieren,
nicht Randwahrscheinlichkeiten multiplizieren. Keine Vorauswahl anhand
der Resultate. Keine Eingriffe in die Produktion.

## Prüfplan

- Football-Data, 14 Ligen, nach Saisondatei. 2019/20–23/24 zum Fitten,
  24/25 und 25/26 getrennte spätere Prüfblöcke, keine Nachjustierung.
  Alle Teamdaten nur aus früheren Kalendertagen derselben Liga und Saison,
  mindestens fünf Spiele und zwei am jeweiligen Spielort je Team.
  Ergebnis-, Schuss- und Eckenfelder des laufenden Spiels sind nie Input.
- Vergleich: Stärke einschließlich vorheriger Gegner, Heim/Auswärts-Split
  gegen dasselbe mit eigenen und zugelassenen Ecken, dann zusätzlich
  Schüsse, Schüsse aufs Tor sowie Änderung der Tordifferenz nach
  Halbzeitführung und -rückstand. Letzteres ist nur ein indirekter Test.
  Mindestens eine Führung und ein Rückstand pro Team vorab erforderlich.
  Gleiche Paarungen für alle Varianten. Gemeinsamer Softmax, L2=10,
  Standardisierung nur am Lernfenster.
- Primär Brier über die acht Aussagen je Familie (jede Partie gleich);
  sekundär binärer Log-Loss. Gepaarte Wochenblöcke, 95%-Intervall.
  Bedingung je Familie: Verbesserung beider Maße in beiden Prüfblöcken
  gegenüber beiden Referenzen und untere Grenze des gepoolten
  Brier-Vorteils positiv. Kein Herauspicken einer Linie oder Liga.
- Getrennt: Archiv der tatsächlichen BetBoy-Vorhersagen. Keine Freigabe
  ohne belegte fünf Faktoren (inkl. Flanken, Blocks und tatsächlichem
  Eckentempo bei Führung/Rückstand), Vergleich auf zuordenbaren
  BetBoy-Spielen und klare Marktabrechnung. Keine Annahme einer Rendite.

## Ergebnis: kein Produktionswechsel

**Spielausgang plus Gesamtecken:** Beim reduzierten Archivmodell sind
die Wahrscheinlichkeiten mit Druck- und Halbzeitmerkmalen in beiden
Saisons genauer als bei beiden Referenzen. **Eckenmehrheit plus
Gesamtecken:** Die Erweiterung schlägt die einfachere Eckenvariante
nicht. Keine vollständige Fünf-Faktoren-Prüfung möglich. Der alte
SpinBetter-Preisausschnitt reicht für keine Renditeberechnung.

### Datengrundlage

98 lokale Football-Data-CSV-Dateien (Div B1, D1, D2, E0–3, F1, G1,
I1, N1, P1, SP1, T1) mit 36.369 Spielen. 36.330 mit Endstand,
Halbzeit und Eckendaten; 39 ohne Ecken. Drei Spiele mit mehr Schüssen
aufs Tor als insgesamt behalten ihre Zielwerte, aber keine
Schussmerkmale für spätere Spiele. Keine Quotenfelder verwendet.
Pro Team und Saison nur frühere Tage, keine Vermischung zwischen Ligen.
Die Archivrekonstruktion kann nachträgliche Datenkorrekturen nicht erkennen.

20.453 Lernspiele, 4.135 und 4.184 Prüfspiele. Nur 8.319 von 9.014 nach
Zahl der Vor- und Standortspiele geeigneten späteren Spielen hatten auch
beide Halbzeitrollen je Team. In Portugal 429/521, in der Bundesliga
465/521. Gerade dominante Teams können fehlen. Kein Porto-/Bayern-Sonderfall.

Stärke = Liga, eigene und gegnerische Stärke (Elo-artige Punkte:
Start 0, K 20, Skala 400, Gegnerwerte jeweils vor den vorigen Spielen),
allgemeine und spielortspezifische Tore für/gegen. + Ecken = zusätzlich
Ecken für/gegen gesamt und am jeweiligen Ort. Erweitert = zusätzlich
Schüsse/aufs Tor für und gegen, zweite Halbzeit nach Führung bzw.
Rückstand (Änderung der Tordifferenz). Das sind Näherungen für Druck
und Reaktion, keine Flanken und kein zustandsbezogenes Eckentempo.
Eckenremis gewinnt keine der beiden Seiten. Bei zehn Ecken sind
Über 9,5 und Unter 10,5 beide erfüllt. Gesonderte Anbieterregeln,
etwa zu Neutralorten, werden nicht unterstellt.

### Paarvergleich

Jeweils **plus Gesamtecken**. Kleinere Brier- und Log-Loss-Werte
sind besser. Vorteil = Brier der Zeile minus Brier des erweiterten
Modells. 95%-Intervalle: 4.000 gepaarte Wochenstichproben So–Sa mit
Zurücklegen, alle Tipps eines Spiels und Spiele einer Woche gemeinsam.
Unsicherheit des Trainings und systematische Datenlücken nicht enthalten.

| Saison | Sieg nach | Modell | n | Brier | Log-Loss | Vorteil erweitert [95 %] |
|---|---|---|---:|---:|---:|---|
| 24/25 | Torsieg | Stärke | 4135 | 0,143680 | 0,455553 | 0,001110 [0,000599 bis 0,001606] |
| 24/25 | Torsieg | + Ecken | 4135 | 0,142811 | 0,452457 | 0,000241 [0,000028 bis 0,000438] |
| 24/25 | Torsieg | Erweitert | 4135 | 0,142570 | 0,451659 | – |
| 24/25 | Eckensieg | Stärke | 4135 | 0,166662 | 0,510312 | 0,001319 [0,000633 bis 0,001963] |
| 24/25 | Eckensieg | + Ecken | 4135 | 0,165239 | 0,505871 | -0,000103 [-0,000393 bis 0,000213] |
| 24/25 | Eckensieg | Erweitert | 4135 | 0,165342 | 0,506081 | – |
| 25/26 | Torsieg | Stärke | 4184 | 0,143657 | 0,455638 | 0,000878 [0,000415 bis 0,001333] |
| 25/26 | Torsieg | + Ecken | 4184 | 0,143086 | 0,453618 | 0,000307 [0,000010 bis 0,000609] |
| 25/26 | Torsieg | Erweitert | 4184 | 0,142779 | 0,452577 | – |
| 25/26 | Eckensieg | Stärke | 4184 | 0,167399 | 0,512560 | 0,001055 [0,000443 bis 0,001622] |
| 25/26 | Eckensieg | + Ecken | 4184 | 0,166324 | 0,509350 | -0,000020 [-0,000280 bis 0,000243] |
| 25/26 | Eckensieg | Erweitert | 4184 | 0,166344 | 0,509304 | – |
| Beide | Torsieg | Stärke | 8319 | 0,143668 | 0,455596 | 0,000993 [0,000658 bis 0,001331] |
| Beide | Torsieg | + Ecken | 8319 | 0,142949 | 0,453041 | 0,000274 [0,000094 bis 0,000457] |
| Beide | Torsieg | Erweitert | 8319 | 0,142675 | 0,452121 | – |
| Beide | Eckensieg | Stärke | 8319 | 0,167032 | 0,511443 | 0,001186 [0,000755 bis 0,001630] |
| Beide | Eckensieg | + Ecken | 8319 | 0,165785 | 0,507621 | -0,000061 [-0,000264 bis 0,000137] |
| Beide | Eckensieg | Erweitert | 8319 | 0,165846 | 0,507702 | – |

### Anschauliche Simulation: immer die höchste Modellchance

Pro Familie und Spiel genau eine von acht Aussagen, einschließlich
aller Spiele ohne klare Empfehlung. Keine real ausgespielten Tipps.
n = 8.319 je Zeile; Spalte rechts: erweiterte minus jeweilige
Trefferquote, in Prozentpunkten (95 %).

| Sieg nach | Modell | Treffer | Anteil [95 %] | Ø Prognose | Differenz [95 %] |
|---|---|---:|---|---:|---|
| Torsieg | Stärke | 2542 | 30,56 % [29,48 bis 31,68] | 30,66 % | 0,400 bis 1,744 |
| Torsieg | + Ecken | 2597 | 31,22 % [30,12 bis 32,30] | 31,75 % | -0,023 bis 0,876 |
| Torsieg | Erweitert | 2632 | 31,64 % [30,53 bis 32,80] | 32,02 % | – |
| Eckensieg | Stärke | 2817 | 33,86 % [32,85 bis 34,94] | 34,55 % | 0,059 bis 1,900 |
| Eckensieg | + Ecken | 2932 | 35,24 % [34,13 bis 36,38] | 35,91 % | -1,043 bis 0,206 |
| Eckensieg | Erweitert | 2897 | 34,82 % [33,78 bis 35,91] | 36,14 % | – |

Gegenüber + Ecken: nach Toren 258 neu richtig und 223 neu falsch;
nach Ecken 307 neu richtig und 342 neu falsch. Beide Differenzintervalle
schließen null ein. Genauere Wahrscheinlichkeiten beim Torsieg sind
nicht dasselbe wie eine gesichert höhere Trefferquote der Auswahl.

### Abgleich mit BetBoy

Nur lesend, ohne Netzwerk im Prüfprozess, gespeicherte Belege aus
forecast_evidence und context_models (01.11.–27.12., Schweizer Zeit).
1.615 eindeutige Endstände; 701 mit Ecken, 680 davon auch mit Schüssen,
Schüssen aufs Tor und geblockten Schüssen. Kein separates Flankenfeld.
447 mit gültiger Vorab-Torprofilrekonstruktion (217/230). Für beide
Teams mindestens ein früherer Eckennachweis derselben Liga vor
Entscheidung an einem früheren Tag: 13/217 und 120/230. Mindestens fünf
plus Spielort, Halbzeitrollen und Schusshistorie: 0/217 und 1/230.
Nur dieses verknüpfte Fenster, keine Aussage über sämtliche Rohdaten.

Separat Live-Archiv 01.11.–28.12.: 122 Spiele, 98 mit Endstand und
Endecken, davon 76 mit auswertbaren Intervallen bei ungleichem
Spielstand. Von 1.755 eindeutigen Vorabpaarungen im selben Zeitraum
hatten neun vorher einen solchen Nachweis für nur ein Team, keine für
beide. Damit fehlen die Vorinformationen für ein echtes Fünf-Faktoren-Modell.
Keine Flanken oder Eckballverläufe aus Endsummen rekonstruiert.

### Reproduktion

Im Worktree: `python -B scripts/corner_joint_replay.py <market_benchmark>`;
lokaler Datenordner im Altbestand unter
`C:/Projekt/BetBoy/betboy-app/.worktrees/claude-audit-repairs-20261019/runtime_state/market_benchmark`.
Aggregierter Lauf unter `C:/Projekt/BetBoy/output/eckkombis-20261229/vergleich.json`.
Der lokale Helfer `coverage.ps1` im gleichen Ordner erzeugt nur
Python-Quelltext zur Belegprüfung, keine Verbindung.
Neun Tests in `tests/test_corner_joint_replay.py`, Ruff grün.
Kein Commit, Push oder Deployment. Keine Extrascans, kein Backup.

## Separater Folgeauftrag: prospektiv im regulären Betrieb messen

Die obige Nichtfreigabe für öffentliche Tipps bleibt bestehen. Für beide
Familien wird ausschließlich der gemeinsame Referenzkopf „+ Ecken“
(`corner-joint-strength-counts-v1`) gerechnet. 27 Zellen, eingefrorene
Parameter aus den 20.453 Lernspielen, kein Nachtraining auf den beiden
Prüfsaisons. Reproduktion über `scripts/corner_joint_replay.py --frozen`.
Im Vorlauf braucht jede Seite mindestens fünf frühere Ligaspiele mit
Endstand und Ecken, davon zwei in der jeweiligen Rolle. Laufzeit-Eignung
abweichend vom Archivvergleich ohne Pflicht zu Half-Time- oder Schussdaten.
Nur 14 trainierte Liga-Codes. Keine Quoten als Input. Kein neuer Tipp,
kein Einfluss auf Rangfolge, Freigaben oder bestehende Publikationsdateien.

- [API-Football, /fixtures/statistics](https://www.api-football.com/news/post/how-to-get-started-with-api-football-the-complete-beginners-guide):
  Ecken und geblockte Schüsse sind kumuliert dokumentiert. Keine
  dokumentierte Flankenstatistik oder fertige Eckenaufteilung nach
  Spielstand. Falls ausdrücklich gemeldet, speichert der reguläre Ticker
  Flanken, Blocks und Angriffe separat; null/fehlend ist kein Zählerstand.
  `live_attack_v1` ergänzt die existierenden Live-Messpunkte.
- Teamprofil nur aus verknüpften, beendeten 11-gegen-11-Abschnitten:
  gleicher Spielstand, gleiche Halbzeit und Ereignissignatur, 1–3
  Spielminuten, höchstens 150 Sekunden, kein Auffüllen von Lücken.
  Rekonstruktion aus Zählerdifferenzen, keine exakten Eckzeitpunkte.
  Das sind Messdaten für einen künftigen Vergleich, keine neuen Gewichte.
- `corner_joint_v1.db`: erste Vorabprognose je Partie und erste
  passende Preisbeobachtung je Markt, fest an Teams und Anpfiff gebunden.
  Nur vollständige, ohnehin geladene Seiten; keine abgeleiteten Preise.
  Einzelmärkte 45/55 sind keine Kombination. Kein Nachweis eines
  API-Football-Angebots beider Kombis aus den bisherigen Inventaren.
  Unklare Kombititel werden zur Diagnose separat gezählt.
- Bericht je Markt und zum vorher bestimmten stärksten Tipp je Familie.
  Pro Wette eine rechnerische Einheit, nur bei Median und echtem
  Beleg ab 1,20; neuester Quellzeitpunkt, dann Abruf, dann kleinste
  Buchmacher-ID. Bis 45 Minuten Quellenalter und 35 Minuten Abrufalter
  frisch, ältere bis 24 Stunden getrennt. Keine Kurserfindung bei Lücken.
  Nur FT mit beiden End-Eckzahlen. Auswertung jeweils nach der regulären
  Abrechnung im Journal, Details und Teamprofile nach dem Tageslauf
  in `runtime_state/corner_joint_review.json`. Niemals einen Zusatzabruf
  oder manuellen Produktionslauf für diese Messung anstoßen.
