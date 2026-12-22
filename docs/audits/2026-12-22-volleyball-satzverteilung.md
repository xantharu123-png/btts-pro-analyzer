# Volleyball · Satzverteilung · 22.12.2026

## Vor der Auswertung festgelegt

- Basis c6fa298. Alle sechs Ligen. Ein gemeinsamer Kalibrierungsfaktor,
  ausschließlich 2022/23, nur Spiele mit Vorabmodell. Getrennte Prüfung
  2023/24 und 2024/25. Frühere Analysen dieser Prüfsaisons gaben den
  Anlass: zeitlich getrennt, nicht mehr vollständig blind.
- Pro Sieger bleibt 3:1 gleich; nur die Verteilung der restlichen Masse
  zwischen 3:0 und 3:2 ändert sich. Bedingtes Chancenverhältnis 3:0 zu
  3:2 mit einem Faktor für beide Seiten multiplizieren, per Maximum
  Likelihood aus der ältesten Saison. Kein Liga- oder Schwellentuning.
- Einsatz nur bei geringerem Brier-Fehler für das 3:0 des Vorabfavoriten
  und geringerem Log-Loss aller sechs Endstände in beiden späteren Saisons.
  Auswirkungen auf die Hauptauswahl gesondert prüfen, insbesondere neu
  übersprungene 60-%-Grenzen; keine neue Auswahl mit schlechterer Trefferquote.
  Keine Preis- oder Renditeaussage.

## Zweiter, explorativer Test nach Analyse der 2:0-Spielstände

Zwei über alle Ligen aus 2022/23 geschätzte Logit-Zuschläge für das jeweils
führende Team (ein bzw. zwei Sätze Vorsprung), null bei Gleichstand.
Vorab alle Pfade bis drei gewonnene Sätze aufsummieren. Keine echten
Zwischenstände des Zielspiels verwenden. Gleiche Kriterien wie zuvor,
zusätzlich keine Verschlechterung des Brier-Fehlers für den Matchsieger.

## Ergebnis: keine Umstellung

`python -B -m scripts.volleyball_score_study C:/Projekt/BetBoy/output/volleyball-20261220`.
Dieselben 18 lokalen Liga-Saisons wie beim [Auswahlvergleich](2026-12-22-volleyball-favorit.md).
Vorlauf und Schätzung auf 796 berechenbaren Spielen 2022/23. Auf 347 späteren
Zürcher Spieltagen 2.007 Vorabmodelle, jeweils nur mit älteren Spielen aus
365 Tagen. Keine historischen Preise. 95-%-Wilson-Intervalle deskriptiv;
Differenzen per 5.000 gepaarten Resamples ganzer Spieltage (Seed 232).

### Wo die 3:0-Abweichung entsteht

- Vorabfavorit gewinnt insgesamt: erwartet 1.499,5, tatsächlich 1.479/2.007
  (73,7 %, 71,7–75,6). Stärkere Favoriten pauschal anzunehmen passt nicht.
- Erster Satz: 1.366/2.007 (68,1 %, 66,0–70,1) statt 1.311,7.
  2:0: 934/2.007 (46,5 %, 44,4–48,7) statt 879,0.
- Nach **tatsächlichem** 2:0: 701/934 (75,1 %, 72,2–77,7) statt 640,5.
  Die dritte Satzchance im Ausgangsmodell ist dieselbe wie vor dem Spiel.
  Das ist eine Diagnose, keine Verwendung des Zwischenstands im Vorabmodell.
- Zusammen: 701/2.007 (34,9 %, 32,9–37,0) statt 604,2. Rund 36 der
  97 zusätzlichen 3:0 entfallen rechnerisch auf die andere Verteilung der
  2:0-Führungen, rund 60 auf den dritten Satz. Stärke am Spieltag,
  Satzabhängigkeit und Kaderwechsel sind dadurch nicht kausal getrennt.
- Teilmenge der 424 Spiele aus #232: 169 Führungen 2:0 statt 144,2,
  danach 112/169 erfolgreiche dritte Sätze (66,3 %, 58,9–73,0) statt
  98,6. Vor dem Spiel insgesamt 84,2 erwartete 3:0. Erklärungen auf der
  Teilmenge nicht mit einem neuen Test verwechseln.

### Warum bessere Satzschätzungen nicht reichen

Variante A: Faktor 2,155969 für 3:0 gegenüber 3:2 unter gleichem Sieger.
Variante B: Logit-Zuschläge 0,341668 / 0,489053 bei einem / zwei Sätzen
Vorsprung. Alle Pfade enden beim dritten Satzgewinn. Brier und Log-Loss:
kleiner ist besser. Die letzten beiden Spalten beziehen sich auf die
unveränderte Auswahlregel mit den jeweiligen Wahrscheinlichkeiten.

| Saison | Modell | 3:0 erwartet / ist | Brier 3:0 | Log-Loss | Haupttreffer | % [95 %] |
|---|---|---:|---:|---:|---:|---:|
| 23/24 | live | 303 / 344 | 0,20370 | 1,56117 | 701/996 | 70,4 [67,5;73,1] |
| 23/24 | A | 373 / 344 | 0,20303 | 1,55235 | 683/996 | 68,6 [65,6;71,4] |
| 23/24 | B | 376 / 344 | 0,20300 | 1,55159 | 680/996 | 68,3 [65,3;71,1] |
| 24/25 | live | 301 / 357 | 0,20800 | 1,54632 | 719/1011 | 71,1 [68,2;73,8] |
| 24/25 | A | 372 / 357 | 0,20520 | 1,53248 | 694/1011 | 68,6 [65,7;71,4] |
| 24/25 | B | 374 / 357 | 0,20511 | 1,53114 | 700/1011 | 69,2 [66,3;72,0] |

Beide überkorrigieren. Auch auf **denselben** bisherigen Hauptmärkten
liegt die Verbesserung im Unsicherheitsbereich (Brier-Änderung A −0,00124
[−0,00394; +0,00156], B −0,00167 [−0,00404; +0,00074]).
Die Auswahl wandert dagegen zu strengeren Vorgaben: A verliert 40 Treffer
beim Wechsel Sieg → −1,5, 16 bei −1,5 → −2,5 und gewinnt 13 durch andere
Satzanzahl. Netto −43 (−2,14 Prozentpunkte [−3,90; −0,45]).
B verliert 40 (−1,99 [−3,72; −0,26]). Der Sieger-Brier von B in 24/25
liegt ebenfalls minimal über der Basis (0,170677 statt 0,170672).

**Entscheidung:** Bestehende Auswahl belassen. Keine Änderung des Produktivmodells,
keine Preisänderung, keine Umschreibung alter Karten. Künftig die Güte der
Wahrscheinlichkeiten und die Wechsel zu strengeren Handicaps separat auf
neuen Spielen prüfen, bevor eine Schwelle oder ein Modell geändert wird.
387 Tests je Preisregel grün; der isolierte Rücktest ist reproduzierbar.
