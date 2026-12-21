# Handball – Handicaps und Teamtore, 21.12.2026

Auftrag: alle fünf Ligen im Wettfinder, zwei getrennte Vorhersagen je Linie
und Spiel, keine weiteren Providerabrufe. Kein neuer 1X2-Tipp oder Preisweg.

## Bedienung und Lauf

Wettfinder → Handball: 1X2 bleibt die Grundkarte. „Handicaps & Teamtore“
enthält die Modellalternativen, stärkste zuerst. Filter „Bester je Wettart“:
ein Handicap und ein Teamtotal je Mannschaft, ab der gewählten Mindestchance.
Wenn 1X2 den Filter nicht besteht, kann eine Linie an erster Stelle stehen.
Dafür wird kein 1X2-Anzeigebeleg erzeugt. Modellkarten sind weder buchbare
Tipps noch Doublebet-/Kombi-Eingaben. Kein Versprechen verfügbarer Linien.
Anwurf beendet die Anzeige. Im 36-Stunden-Fenster des 21.12. gab es im
betrachteten Archiv keine anstehende Handballkarte.

## Berechnung

- Reguläre 60 Minuten, keine Verlängerung. Dieselben vollständig bestätigten
  Ligaergebnisse (beide Halbzeiten passend zum Endstand) des regulären Laufs.
  Kein Spiel des Zieltags im Training. Keine Quote im Modell oder Ranking.
- Gemeinsames Gegnernetz, mindestens 40 Spiele, je Team acht Einsätze und vier
  in der relevanten Rolle. Identifizierbare Torsummen neben dem Torabstand.
  Die bisherige lineare Zerlegung der 1X2-Berechnung wird separat angepasst:
  Torabstand = Heimfaktor + Stärke Heim − Stärke Gast, Summe = Ligatempo +
  Tempo Heim + Tempo Gast. Stärke = Angriff + Abwehr, Tempo = Angriff − Abwehr.
  Damit hängt das Tor-Mittel des Teams von seinem Angriff und der Abwehr der
  jeweiligen Gegner ab. Gemeinsame Schätzung über den Spielplan, feste
  Regularisierung 6, Form über Zeitgewichte mit 90 Tagen Halbwertszeit
  (bestehender Studienparameter). Kein zusätzliches Zählen derselben Ergebnisse.
- Normalverteilung pro Team aus den jeweiligen Torfehlern; Handicap aus der
  eigenen Streuung des Torabstands, nicht aus zwei unabhängigen Teamprognosen.
  Eine Seite pro Halb-Linie, Gegenrichtung mit umgekehrtem Vorzeichen bzw.
  Unter statt Über. Genau 50 %: keine Auswahl. Kein Zurückfallen auf
  den Häufigkeitsvergleich, wenn Pflichtdaten fehlen.
- Der neue optionale Block `forecasts[id].lines` v1 enthält nur Parameter,
  Vergleichswerte, Identität und Entscheidungszeit. Vor dem Quotenabruf
  eingefroren, nicht aus älteren Beständen nachgetragen. Ein Spielwechsel
  verschiebt den alten Block samt Prognose in die bisherige Revisionshistorie.
  Bei ungültigem Block bleibt 1X2 unabhängig.

## Historischer Rolltest (nur Entwicklung)

Quelle: fünf lokale Saisonarchive auf dem VPS vom 21.12.; 601 Endstände,
01.11.–20.12.2026 als Prüfzeitraum, 220 von 239 Spielen aus sieben ISO-Wochen
vergleichbar. Liga ASOBAL 44, Bundesliga 56, Herre Handbold Ligaen 54,
Starligue 40, NB I 26. Für jedes Spiel nur frühere lokale Spieltage.
Je Linie wird nach der wahrscheinlicheren Seite gewertet, z. B. „Heim +5,5“
umfasst auch Gast −5,5, wenn das Modell diese Seite wählt. Kein Beleg für
historische Anzeige, Angebot oder Rendite. Zehn Vergleiche desselben Spiels
sind nicht zehn unabhängige Spiele.

| Linie | Bisher richtig | Neu richtig | Brier bisher − neu [95 %] |
|---|---:|---:|---:|
| Heim +5,5 | 188/220 | 194/220 | 0,02273 [0,01409; 0,03006] |
| Heim +2,5 | 168/220 | 182/220 | 0,03945 [0,02917; 0,05056] |
| Heim −2,5 | 144/220 | 159/220 | 0,03747 [0,02648; 0,04729] |
| Heim −5,5 | 175/220 | 186/220 | 0,02669 [0,01511; 0,03645] |
| Heimtore 28,5 | 166/220 | 169/220 | 0,01769 [0,00579; 0,02936] |
| Heimtore 30,5 | 133/219 | 147/220 | 0,02200 [0,01427; 0,02952] |
| Heimtore 32,5 | 146/220 | 155/220 | 0,02766 [0,02436; 0,03126] |
| Gasttore 28,5 | 148/220 | 153/220 | 0,01835 [0,00358; 0,02846] |
| Gasttore 30,5 | 130/220 | 151/220 | 0,03214 [0,01859; 0,04093] |
| Gasttore 32,5 | 146/220 | 154/220 | 0,02347 [0,01107; 0,03576] |

Brier: mittlerer quadratischer Wahrscheinlichkeitsfehler. Positives Delta
begünstigt das neue Modell. Die 50/50-Prognose der Referenz bei Heim 30,5
bleibt im Brier-Vergleich. Alle 50 Referenzwerte für die Kombinationen aus Liga und Markt reproduzierten
die bisherige Studie (Toleranz 1e−12). Zwei negative Deltas: Dänemark
(n = 54), Heim −5,5 (−0,00678) und Gasttore 28,5 (−0,00331). Keine Anpassung
an diese Stichprobe. Intervalle: gepaarter Wochenbootstrap, 2.000 Ziehungen,
explorativ, nicht für Mehrfachvergleiche korrigiert. Keine einzelne Liga
erreicht bisher die 60 Spiele für ein eigenes Intervall.

## Ab jetzt

Der reguläre Lauf meldet `line_comparison` pro Land, getrennt von Anzeigen.
`python -B handball_line_study.py --prospective` liest den Detailvergleich
offline: gepaarte Brier-Werte, Richtungsbilanz und ab 60 abgerechneten Spielen
aus mindestens sechs Wochen je Liga auch Wochenintervalle. Nur eindeutiges
Spiel, Uhrzeit, Heim-/Gast-IDs und bestätigter Ausgang. Endkorrekturen zählen
beim nächsten Lesen genau einmal. Kein automatischer Wechsel des 1X2-Modells.
