# Doppelchance und beide treffen: Saisonvergleich vom 29.12.2026

**Keine Umstellung.** Nur 1X lag mit beiden Modellen in beiden Prüfsaisons über
45,5 %. Hier traf die bisherige Auswahl öfter. X2 war in der Summe besser,
aber weder der Gewinn an Prognosegüte noch das Überschreiten der Schwelle war
stabil. Für 12 sank der Prognosefehler, die Auswahl reicht nicht.

## Was tatsächlich getroffen hat

Voraussetzung ist immer, dass beide Teams treffen. Dann zählen bei 12 nur
Heim- oder Auswärtssieg, bei 1X Heimsieg oder Remis und bei X2 (2X) Remis
oder Auswärtssieg. Das 1:1 zählt für 1X und X2, nicht für 12.
Dieselben Spiele können mehrere Märkte gewinnen. Zeilen daher nicht addieren.

Je Modell Auswahl ab **ungerundeten 45,5 %**. Treffer/Anzahl, in Klammern
die beobachtete Trefferquote. Keine nachträglich als angezeigt verbuchten Tipps.

| Markt | Saison | bisher | sechs Faktoren | 95 % Wilson neu |
|---|---|---:|---:|---:|
| 12 + Ja | 24/25 | 88/197 (44,7 %) | 1/9 (11,1 %) | 2,0–43,5 % |
| 12 + Ja | 25/26 | 52/125 (41,6 %) | 7/9 (77,8 %) | 45,3–93,7 % |
| 12 + Ja | beide | 140/322 (43,5 %) | 8/18 (44,4 %) | 24,6–66,3 % |
| 1X + Ja | 24/25 | 238/505 (47,1 %) | 188/404 (46,5 %) | 41,7–51,4 % |
| 1X + Ja | 25/26 | 156/300 (52,0 %) | 142/281 (50,5 %) | 44,7–56,3 % |
| 1X + Ja | beide | 394/805 (48,9 %) | 330/685 (48,2 %) | 44,5–51,9 % |
| X2 + Ja | 24/25 | 101/241 (41,9 %) | 41/91 (45,1 %) | 35,2–55,3 % |
| X2 + Ja | 25/26 | 61/119 (51,3 %) | 27/41 (65,9 %) | 50,5–78,4 % |
| X2 + Ja | beide | 162/360 (45,0 %) | 68/132 (51,5 %) | 43,1–59,9 % |

## Macht die Auswahl mehr als nur weniger Tipps?

Nachträgliche Diagnose, kein zusätzliches Freigabekriterium: Je Saison so viele
höchstbewertete Spiele des bisherigen Modells nehmen, wie das neue ab 45,5 %
ausgewählt hat. Die Anzahl steht erst am Saisonende fest, daher keine
Echtzeitstrategie. Bei Gleichstand entscheidet die feste Reihenfolge im Datensatz.

| Markt | 24/25 bisher → neu | 25/26 bisher → neu | beide bisher → neu | davon identische Spiele |
|---|---:|---:|---:|---:|
| 12 + Ja | 2 → 1 von 9 | 8 → 7 von 9 | 10 → 8 von 18 | 9 |
| 1X + Ja | 189 → 188 von 404 | 147 → 142 von 281 | 336 → 330 von 685 | 561 |
| X2 + Ja | 37 → 41 von 91 | 28 → 27 von 41 | 65 → 68 von 132 | 92 |

Bei fester Wahrscheinlichkeitsschwelle enthielt 12 keine neuen Spiele.
Bei 1X wurden 103/201 bisherige Treffer/Spiele aussortiert und 39/81 hinzugefügt.
Bei X2 blieben 65/126 Treffer/Spiele gemeinsam. 97/234 entfielen und 3/6 kamen
hinzu. Das erklärt den Sprung von 45,0 auf 51,5 % weitgehend über eine kleinere
Auswahl. Bei gleicher Anzahl bleibt ein Unterschied von nur drei Treffern.

## Faire Modellprüfung

Beide Verfahren auf **allen 8.329 gleichen Spielen**, nicht nur den jeweiligen
Auswahlen. Brier und Log-Loss: kleiner ist besser. Intervalle aus 10.000
gepaarten Stichproben ganzer Kalenderwochen, 78 Wochen, Zufallsstart 29122026,
je Kennzahl 95 % simultan für drei Märkte (Bonferroni). Wilson oben ist rein
beschreibend. [Vorab festgelegte Entscheidung](2026-12-29-dc-btts-plan.md).

| Markt | Brier bisher → neu | Intervall Differenz neu − bisher | Log-Loss bisher → neu | Intervall Trefferquote neu | Freigabe |
|---|---:|---:|---:|---:|---|
| 12 + Ja | 0,226076 → 0,225324 | -0,001313 bis -0,000143 | 0,644454 → 0,642853 | 16,7–73,3 % | nein |
| 1X + Ja | 0,235608 → 0,235464 | -0,000495 bis 0,000202 | 0,663705 → 0,663374 | 43,2–53,2 % | nein |
| X2 + Ja | 0,220446 → 0,220176 | -0,000630 bis 0,000066 | 0,631871 → 0,631292 | 41,3–62,2 % | nein |

Der mittlere Brier-Fehler sank in beiden Folgejahren bei allen drei Märkten.
Nur für 12 liegt auch das gesamte Differenzintervall unter null. Dort stehen
aber nur neun ausgewählte Spiele pro Saison zur Verfügung. Bei keinem der drei
Märkte liegt die untere Grenze der Trefferquote über 45,5 %.

## Daten und sechs Faktoren

- BetBoy 6ff2ddc, 98 bereits lokale Football-Data-Dateien aus 14 Ligen,
  2019/20 bis 2025/26. 36.369 Ergebnisse, davon für 31.234 eine gültige
  aktive Torverteilung. Nach den Vorbedingungen 20.006 Trainingsfälle
  bis 2023/24 und 4.183 + 4.146 Testfälle vom 31.08.2024 bis 24.05.2026.
  Mindestens fünf aktuelle Saisonspiele je Team, eindeutiger Modellfavorit,
  Abbruch ab erster wiederholter Heim-/Gastpaarung pro Ligasaison.
- Rekonstruktion des Produktions-Tormodells mit Formstärke auf dem verfügbaren
  Ergebnisarchiv, nicht alle damaligen Live-Daten und nicht die Oberfläche.
  Nur ältere Kalendertage; ab 2021/22 zusätzlich die Vorsaison. Kalibrierung
  läuft zeitlich vorwärts. Die gemeinsamen Wahrscheinlichkeiten wurden je
  Spiel direkt aus der Torverteilung gegen die Marktprojektion geprüft.
  Keine Multiplikation von Doppelchance und Beide-treffen-Einzelchancen.
- Eingefrorene Korrektur der gemeinsamen Verteilung: (1) Torleistung des
  schwächeren Angriffs, (2) Anteil mit Gegentor beim Modellfavoriten,
  (3) Anteil mit Tor beim Außenseiter, (4) geringe Remischance,
  (5) erwartete Gesamttore, (6) beidseitiger Tabellendruck. Der sechste
  Faktor ist **kein Nachweis, dass beide gewinnen müssen**. In 1.884
  Testspielen hatten beide einen Dritten mit derselben Spielzahl zwei bis
  drei Punkte vor sich. Gewichtet nach Saisonfortschritt, ohne Sonderabzüge.
- Ohne Druck ergaben sich für 12, 1X und X2 jeweils 8/19, 330/684, 68/131.
  Alle drei Intervalle des Brier-Unterschieds sechs gegen fünf Faktoren
  enthalten null. Ein eigener Vorteil des Druckmerkmals ist nicht belegt.

## Getrennte Kontrolle des gespeicherten Betriebs

27.11.–28.12.2026, nur vorhandene Daten: in der geprüften Gruppe mit
983 abgerechneten Ligaspielen je Markt null passende verfügbare Kombiquoten.
Das Buchmacherarchiv startete erst am 27.12.; die 983 sind keine 983 belegten
Quotenabfragen. [Abdeckungsprüfung und Vorwärtsvergleich](2026-12-29-dc-btts-lauf.md).
Für 92 Spiele mit passender Vorabversion konnte die bisherige Verteilung
über die gespeicherte Vergleichsreihe zugeordnet werden. Ab 45,5 %: 12
5/11 (Wilson 95 % 21,3–72,0 %), 1X 6/10 (31,3–83,2 %), X2 11/17
(41,3–82,7 %). Kleine Teilmenge, keine zusätzliche Teststichprobe der
neuen Methode. Keine Aussage, dass alle diese Auswahlen angezeigt wurden.

45,5 % ist die gewünschte Prüfschwelle, keine gemeinsame Gewinnschwelle.
Die Beispielquoten 2,20 / 2,12 / 2,09 benötigen vor Gebühren jeweils
45,45 / 47,17 / 47,85 %. Keine Quoten als Modellfaktor und keine
Rendite aus nicht zugeordneten Preisen berechnet.

## Wiederholung ohne Anbieterabruf

Aus dem Studien-Worktree: `python -m scripts.dc_btts_replay <CSV-Ordner> <neuer-Ordner>`
für abgeleitete Wahrscheinlichkeiten, danach
`python -m scripts.dc_btts_study <CSV-Ordner> <Ordner-mit-Wahrscheinlichkeiten>`.
Die zweite Stufe liest nur. Lokaler Rechenstand:
`C:/Projekt/BetBoy/output/dc-btts-20261229/replay`. 118 gezielte Tests
bestanden; Ruff fehlerfrei. In der historischen Studie keine Produktänderung, keine zusätzlichen
Sportabfragen, keine Sicherung.
