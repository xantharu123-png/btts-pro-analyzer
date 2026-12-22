# Volleyball: Satzmodell ohne Marktwechsel · 22.12.2026

## Prüfregel vor dem erweiterten Rücktest

Basis c6fa298. Gleiche 18 lokalen Archivdateien und genau die [beiden
Varianten A und B](2026-12-22-volleyball-satzverteilung.md), keine neuen
Parameter, Preis- oder Schwellenänderungen. A verschiebt nur Masse 3:2 → 3:0
pro Sieger. B integriert alle möglichen Satzfolgen vor Spielbeginn. Training
2022/23, getrennte Vergleiche 2023/24 und 2024/25. Die Daten waren im
Vorversuch bereits ausgewertet (u. a. Log-Loss, Brier des Favoriten-3:0
und der Hauptkarte). Kein neuer Blindtest.

Primär je Spiel **alle sechs Spielausgänge** bewerten, ohne Auswahl:
Summe der sechs quadrierten Abweichungen von den tatsächlichen 0/1-Werten
(Mehrklassen-Brier), zusätzlich Log-Loss des Endstandes. Pro Spiel
genau ein Vergleich. Kleiner ist besser. Auch für jede feste Satzlinie
und die unveränderte #232-Hauptauswahl Brier paarweise vergleichen. Die
Gegenseite eines Ereignisses hat denselben Fehler und zählt nicht doppelt.
Kein Einsatz der späteren Satzstände oder neuer Marktprioritäten.

Übernahme nur bei niedrigerem Mehrklassen-Brier und Log-Loss in **beiden**
Prüfsaisons und belastbarem Vorteil beim primären Maß über beide Saisons:
gepaart ganze Zürcher Spieltage ziehen (20.000 Wiederholungen, Seed 232),
oberes Ende des zweiseitigen 97,5-%-Intervalls < 0 (zwei Kandidaten,
Bonferroni). Die bisherige Hauptauswahl darf in keiner Saison beim Brier
schlechter werden, der Sieger insgesamt ebenfalls nicht. Diagnose für
Linien, Ligen und Satzanzahl ohne nachträgliche Einzel-Freigaben. Die
gleiche Auswahl hat immer die gleichen Treffer; die Güte der angegebenen
Wahrscheinlichkeiten kann sich ändern.

## Ergebnisse

`python -B -m scripts.volleyball_score_study C:/Projekt/BetBoy/output/volleyball-20261220 --fixed`.
796 berechenbare Spiele für die Kalibrierung; für die Prüfung 2.007
berechenbare Spiele (160 ohne ausreichende Historie), 347 Zürcher
Spieltage. Nur vorherige Tage derselben Liga, 365 Tage Rückblick, das
Zielergebnis vorher entfernt. Keine Anbieterabrufe oder Preise.

| Saison | Spiele | Mehrklassen-Brier alt / A / B | Log-Loss alt / A / B |
|---|---:|---|---|
| 23/24 | 996 | 0,74698 / 0,74287 / 0,74262 | 1,56117 / 1,55235 / 1,55159 |
| 24/25 | 1.011 | 0,74324 / 0,73733 / 0,73709 | 1,54632 / 1,53248 / 1,53114 |

Je Zeile n = 2.007. Klammern: gepaarte 97,5-%-Intervalle für die Änderung
gegenüber der Basis. Außer dem ersten Maß rein beschreibend.

| Maß | Basis | A [Differenz] | B [Differenz] |
|---|---:|---|---|
| Alle Endstände | 0,745098 | 0,740079 [−0,009764; −0,000170] | 0,739835 [−0,010325; −0,000070] |
| Log-Loss | 1,553686 | 1,542340 [−0,024575; +0,002199] | 1,541286 [−0,024456; −0,000495] |
| Gleicher Hauptmarkt | 0,202988 | 0,201744 [−0,004339; +0,001816] | 0,201322 [−0,004372; +0,000994] |
| Sieg | 0,175366 | unverändert | 0,175274 [−0,000244; +0,000057] |
| Erster Satz | 0,205838 | unverändert | unverändert |
| Favorit −2,5 | 0,205865 | 0,204125 [−0,004881; +0,001401] | 0,204065 [−0,005035; +0,001515] |
| Favorit −1,5 | 0,212702 | 0,211842 [−0,004434; +0,002589] | 0,210999 [−0,004250; +0,000722] |
| Favorit +1,5 | 0,130111 | 0,129452 [−0,002124; +0,000797] | 0,129505 [−0,002159; +0,000956] |
| Favorit +2,5 | 0,063502 | 0,062988 [−0,001671; +0,000601] | 0,062999 [−0,001622; +0,000576] |
| Über 3,5 Sätze | 0,235805 | 0,232610 [−0,007950; +0,001522] | 0,232534 [−0,008062; +0,001480] |
| Über 4,5 Sätze | 0,173953 | 0,170492 [−0,007810; +0,000997] | 0,169642 [−0,008042; −0,000489] |

## Entscheidung: A, ohne Wechsel des Spielprofils

Beide Varianten verbessern das primäre Maß knapp und schätzen die festen
Hauptmärkte in beiden Saisons im Mittel etwas genauer. Letzteres ist für
sich nicht statistisch gesichert. In Frankreich, Deutschland, Polen, der
Schweiz und der Türkei sinkt der Endstandfehler, in Italien steigt er
(345 Spiele, 0,77329 auf 0,77642 für A). Kein nachträglicher Ligafilter.

B verändert die Siegerchance. Zwei bisherige Siegermärkte 2023/24 und
fünf 2024/25 würden unter die bestehende 60-%-Grenze fallen. A erfüllt
die feste Auswahl ohne Grenzänderung und ohne Eingriff in die Siegerchance.
Konstante 2,1559687233433844 nur aus 2022/23. Ergebnisse aller 16 Märkte
gegen den separaten Rechenweg geprüft; 1.227 Hauptchancen geändert,
0 Hauptmarktwechsel, weiterhin 1.420/2.007 Treffer (70,8 %, 95-%-Wilson
68,7–72,7). Keine Aussage zur Rendite oder zu mehr künftigen Treffern.

Das unveränderte Profil aus #232 bestimmt die Reihenfolge. Nur erlaubte
Märkte mit aktueller Mehrheit kommen infrage. Fehlt ein Markt wegen der
Preisprüfung, kann er nicht nachrücken. Neue reguläre Veröffentlichungen
nutzen volleyball-daily-v2, vorherige v1 bleiben samt Prüfwert unverändert.
Kein Umschreiben der Belege. 455 gezielte Tests unter jeder Preisregel.
