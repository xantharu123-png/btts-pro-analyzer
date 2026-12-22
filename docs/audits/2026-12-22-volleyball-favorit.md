# Volleyball: Favoritensieg statt Außenseiter +1,5 · 22.12.2026

## Vergleich

Kriterium vor dem Vergleich: mehr Treffer auf denselben Spielen in **beiden**
Saisons. Keine nachträglichen Grenz- oder Ligaänderungen. Basis: [Profil aus
#231](2026-12-22-volleyball-auswahl.md), Merge 5952d4a. In genau 424 Spielen
stand Außenseiter +1,5 oben. Vergleich vor Preisfilter mit dem Sieger desselben
Modells (jeweils Vorabfavorit), keine Verwendung des Endstands zur Auswahl.

| Saison | n | +1,5 · Treffer und % [95 %] | Sieg · Treffer und % [95 %] |
|---|---:|---:|---:|
| 2023/24 | 196 | 103 · 52,6 [45,6;59,4] | 125 · 63,8 [56,8;70,2] |
| 2024/25 | 228 | 106 · 46,5 [40,1;53,0] | 150 · 65,8 [59,4;71,6] |
| beide | 424 | 209 · 49,3 [44,6;54,0] | 275 · 64,9 [60,2;69,3] |

## Warum?

Die bisherige Auswahl ließ ein positives Handicap ab mehr als 50 % vor einem
Favoritensieg ab 60 % zu. Im Mittel stand so ein Ereignis mit 55,4 % vor einem
mit 65,2 %. Zusätzlich trifft das Modell die Aufteilung der Siege nach Sätzen
schlechter als den Sieger: Es rechnet mit einer konstanten Satzchance und
unabhängigen Sätzen. Ob z. B. Anpassungen im Spiel die Abweichung erklären,
belegen die archivierten Ergebnisse nicht.

| Ergebnis für den Favoriten | Erwartet (gerundet) | Tatsächlich | Was trifft? |
|---|---:|---:|---|
| 3:0 oder 3:1 | 189 | 215 (112 + 103) | nur Sieg |
| 3:2 | 87 | 60 | beides |
| Niederlage | 147 | 149 | nur Außenseiter +1,5 |

Von 364 unterschiedlichen Abrechnungen sprechen 215 für den Favoritensieg
und 149 für +1,5 (60 Überschneidungen nicht als Vorteil gezählt). Das sind
66 zusätzliche Treffer auf 424 Spielen, +15,6 Prozentpunkte. Die Verbesserung
zeigt sich nicht nur in einer Liga, die kleinen Ligagruppen sind aber unsicher.

| Liga | n | +1,5 · Treffer und % [95 %] | Sieg · Treffer und % [95 %] |
|---|---:|---:|---:|
| Frankreich | 90 | 47 · 52,2 [42,0;62,2] | 54 · 60,0 [49,7;69,5] |
| Deutschland | 47 | 24 · 51,1 [37,2;64,7] | 29 · 61,7 [47,4;74,2] |
| Italien | 87 | 42 · 48,3 [38,1;58,6] | 57 · 65,5 [55,1;74,7] |
| Polen | 114 | 54 · 47,4 [38,4;56,5] | 78 · 68,4 [59,4;76,2] |
| Schweiz | 27 | 13 · 48,1 [30,7;66,0] | 17 · 63,0 [44,2;78,5] |
| Türkei | 59 | 29 · 49,2 [36,8;61,6] | 40 · 67,8 [55,1;78,3] |

## Wirkung und Wiederholung

Nur Sieg und +1,5 tauschen die Priorität. Starke negative Handicaps und
Satzanzahl bleiben unverändert. Der Marktfilter für Satzhandicaps und die
Alternativen zeigen +1,5 weiter. Ein bereits ausgeschlossener Sieg bleibt
ausgeschlossen. Keine neue Preis-, Modell- oder Abrechnungsregel.

`python -B -m scripts.volleyball_lead_replay C:/Projekt/BetBoy/output/volleyball-20261220 --paired`
prüft die vor dem Umbau ermittelte Kennung aller 424 Spiel-IDs und
Favoritenseiten. Daten aus 18 lokalen Liga-Saisons, 2022/23 als Vorlauf,
365 Tage vor dem jeweiligen Zürcher Spieltag, Zielergebnis aus dem Modell
entfernt. 160 Spiele ohne Modell für beide Seiten ausgelassen. Keine
historischen Preise, deshalb keine Renditeaussage. Deskriptive 95-%-Wilson-
Intervalle für Trefferanteile, wiederkehrende Teams. Beide Saisons waren
bereits im ersten Audit enthalten; neue Spieltage bleiben der unabhängige Test.

Direkter Vergleich mit dem Modul aus 5952d4a: alle 424 geändert, 1.583
unverändert. Insgesamt vorher 1.354/2.007 (67,5 %, 65,4–69,5), jetzt
1.420/2.007 (70,8 %, 68,7–72,7). Bei allen 2.007 stimmten beide Ansichten
mit dem Replay überein. 384 gezielte Tests pro Preisregel bestanden.
