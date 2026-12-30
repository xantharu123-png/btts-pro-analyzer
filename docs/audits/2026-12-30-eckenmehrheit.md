# Eckballmehrheit und Gesamtecken: 29.12.2026

**Entscheidung am 30.12.: kein Modellwechsel.** Bezugsstand #257
(a23342a, gleicher Dateibaum wie 3cebc4d). Ausschließlich gespeicherte
Daten. Keine Quoten im Modell. Ohne belegte gemeinsame Preise keine Rendite.

## Ein Spieltag, kein Wettschein

Die 41 ersten konfliktfreien Vorabprognosen aus corner_joint_v1.db vor
15:30 MEZ für den 29.12., jeweils die wahrscheinlichste der acht
Kombinationen der Familie CORNERS. Keine Behauptung, dass diese als
Haupttipps angezeigt oder gespielt wurden. Alle 41 mit Endstand und beiden
End-Eckenzahlen. Alle 16 Werte je Begegnung aus dem damaligen Cache und
eingefrorenen Gewichten exakt reproduziert. Damit ist auch die Gesamtlinie
einschließlich Eckenremis rekonstruierbar. Nur die acht Kombiwerte der
Familie allein reichen dafür nicht.

| Bedingung des gewählten Markts | Erwartete Treffer | Treffer | Anteil (95 % Wilson) |
|---|---:|---:|---:|
| Mehr Ecken als der Gegner | 23,40 | 17/41 | 41,5 % (27,8–56,6) |
| Richtige Gesamtlinie | 24,27 | 21/41 | 51,2 % (36,5–65,7) |
| Beide zusammen | 14,09 | 8/41 | 19,5 % (10,2–34,0) |

13-mal fehlte nur die Mehrheit, neunmal nur die Summe, elfmal beides.
Bei fünf Remis gewann keine Seite die Eckballwertung. Kein 0:0 bei den
Ecken. Zehn Ecken erfüllen sowohl über 9,5 als auch unter 10,5; es wurde
jeweils nur die vorab gewählte Linie gewertet. 27-mal über 9,5 (6 Treffer),
14-mal unter 10,5 (2 Treffer). Kein Hinweis auf vertauschte Seiten oder
Linien. Wilson-Intervalle sind deskriptiv; ein einzelner Spieltag erfasst
keine Streuung zwischen Spieltagen.

**Rechnerische Zerlegung der 6,09 fehlenden Treffer.** Je Spiel seien
a, b und p die Modellchancen für Mehrheit, Linie und die gemeinsame Wette.
Ersetzt man zuerst die Mehrheit durch das beobachtete Ergebnis A (0/1),
bleiben Σ A·p/a = 10,43 erwartete Treffer. Ersetzt man zuerst die Linie B,
sind es Σ B·p/b = 12,47. Mittelt man die Beiträge beider Reihenfolgen,
entfallen 4,06 auf die Mehrheit und 2,03 auf die Linie. Das ist eine
Beschreibung der Abweichung, kein kausaler Nachweis. Die gemeinsame
Chance ist keine Multiplikation zweier unabhängiger Randwahrscheinlichkeiten.

**England, League Two:** 0/12 Kombis (95 % Wilson 0–24,2 %) statt 3,94
erwarteten, Mehrheit 2/12, Linie 3/12. Bei allen neun Heim-Auswahlen
fehlte die Mehrheit (sieben Niederlagen nach Ecken, zwei Remis),
obwohl sechs Heimteams nach Toren gewannen. Colchester gewann 3:0, verlor
die Ecken 0:3. Bei Barnet stimmte die Mehrheit (4:3), sieben Ecken waren
aber zu wenig für über 9,5. Übrige Ligen zusammen 8/29 (27,6 %,
95 % Wilson 14,7–45,7) statt 10,15 erwarteten. Nachträgliche Aufteilung;
keine Liga- oder Heim-Sperre.

## Historischer Gegenversuch

Referenz corner-joint-strength-counts-v1. Hypothese: Die 27 gemeinsam
geschätzten Felder könnten bei der Mehrheit zu viel Rauschen enthalten.
Eine einzige Alternative: Gesamtmassen für 0–9, 10 und 11+ Ecken aus der
Referenz behalten. Für jede dieser drei möglichen Summenklassen die
bedingte Eckenmehrheit (Heim/Remis/Gast) mit separatem Grundwert, aber
gemeinsamen Merkmalsgewichten schätzen. Gleiche 33 Eingangsmerkmale,
L2=10. Die tatsächliche Eckenzahl ist im Test kein Input. Über alle
möglichen Klassen summieren. Ändert sich die gewählte Seite, kann auch
die gewählte Gesamtlinie wechseln. Keine weiteren Anpassungen.

98 lokale Football-Data-Dateien, 14 Ligen, 20.453 identische Lernspiele
2019/20–2023/24. Nur frühere Tage derselben Saison und Liga, mindestens
fünf Spiele je Team, zwei am betreffenden Spielort. Alle 9.014 geeigneten
späteren Spiele einbezogen, ohne zusätzliche Schuss- und Halbzeitbedingungen
des früheren Vergleichs (8.319). Für jedes Spiel wurde der Top-Wert der
Referenz gegen den Produktivcode geprüft. Die beiden Saisons wurden in
früheren Audits bereits betrachtet; kein neuer prospektiver Nachweis.

Vor Auswertung: mehr Top-Treffer sowie bessere Brier- und Log-Loss-Werte
in beiden Saisons und ein positiver gepoolter Brier-Vorteil mit
95%-Wochenintervall. Jeweils alle acht Aussagen pro Spiel gleich gewichtet,
für die Trefferquote nur die stärkste. 4.000 gepaarte Ziehungen aus
81 Wochen, Startwert 291226 wie im bestehenden Archivtest.

| Saison | n | Aktuell | Alternative | Brier aktuell → neu | Log-Loss aktuell → neu |
|---|---:|---:|---:|---:|---:|
| 2024/25 | 4.522 | 1.604 | 1.615 | 0,165285 → 0,165169 | 0,506003 → 0,505747 |
| 2025/26 | 4.492 | 1.581 | 1.552 | 0,166175 → 0,166101 | 0,508736 → 0,508573 |
| Gesamt | 9.014 | 3.185 | 3.167 | 0,165728 → 0,165633 | 0,507365 → 0,507155 |

Aktuell 35,33 % [34,21–36,50], neu 35,13 % [33,94–36,31].
1.168 geänderte Auswahlen: 305 neue Treffer, 323 verlorene. Differenz
−0,20 Prozentpunkte [−0,78; +0,38]. Brier-Vorteil +0,000095
[−0,000020; +0,000218], Log-Loss-Vorteil +0,000210 [−0,000134; +0,000570].
Kleine Punktverbesserungen bei den Wahrscheinlichkeiten, aber kein
belastbarer Vorteil; zweite Saison mit weniger Treffern.

Die bisherige Mehrheit stimmte 5.309/9.014-mal (58,90 % [57,80–59,97],
5.305,87 erwartet), die Linie 5.539/9.014-mal (61,45 % [60,26–62,65],
5.569,53 erwartet). League Two bei Heim-Auswahl: Mehrheit 411/683
(60,18 % [56,30–64,07]), Kombi 231/683 (33,82 % [30,62–37,04]).
Die Tagesschwäche bestätigt sich nicht als allgemeine Überschätzung
der Heimecken. Keine automatische Gleichsetzung von Spielstärke und Ecken.

Reproduktion: Im Projekt-Worktree mit der Projekt-venv
`python -B C:/Projekt/BetBoy/output/eckenmehrheit-20261230/eckcheck.py C:/Projekt/BetBoy/betboy-app/.worktrees/claude-audit-repairs-20261019/runtime_state/market_benchmark`.
Dort neben dem Skript: `test_eckcheck.py` und der nur lesende Helfer
`tag29_lesend.py` (benötigt den damaligen VPS-Cache). Keine Produktivänderung.
