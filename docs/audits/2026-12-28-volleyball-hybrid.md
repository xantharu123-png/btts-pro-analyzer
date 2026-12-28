# Volleyball: bisheriger Siegerpfad im fünften Satz · 28.12.2026

## Test vorab festgelegt

Auftrag: ausschließlich die bedingte Siegerchance beim Satzstand 2:2
durch die bisherige Produktionsrechnung ersetzen. Erste vier Sätze und
Wahrscheinlichkeit, dass es überhaupt zu einem fünften Satz kommt, wie
im [ersten Kandidaten](2026-12-28-volleyball-qualitaet.md). Keine neue
Anpassung der Merkmale, des Trainings oder der Auswahl.

Es gilt für **jedes** Spiel vorab, auch wenn es tatsächlich in drei
oder vier Sätzen endete: q = P_alt(3:2) / (P_alt(3:2) + P_alt(2:3))
aus forecast und calibrate_sets auf Basis #251. Nicht die Chance des
ersten Satzes und nicht die bedingungslose Siegchance. Die Masse m
für 2:2 aus dem neuen Modell teilt sich in m·q und m·(1−q). Alle
Märkte werden konsistent aus der Verteilung abgeleitet.

Dieselben 18 lokalen Dateien, Parameter unverändert,
gleiche 796 Trainingsspiele 2022/23 und identische 996 bzw. 1.011 spätere
Prüfspiele in sechs Ligen. Keine Nachoptimierung, keine Preise oder Abrufe.
Die früheren Resultate der beiden Saisons sind bereits bekannt. Der Hybrid
ist ein gezielter Folgeversuch, keine unabhängige neue Bestätigung.

Gleiche Freigabe wie zuvor: Sieger-Brier und Sieger-Log-Loss je Saison
niedriger als Produktion, gepaarter Sieger-Brier-Unterschied (Hybrid minus
Produktion) im 95-%-Intervall vollständig unter null. 20.000 Ziehungen
ganzer Zürcher Spieltage, Seed 232. Je Saison keine Verschlechterung beim
Brier und Log-Loss der sechs Satzendstände, beim Brier der **gleichen**
alten Hauptauswahl und bei der tatsächlichen Trefferzahl der jeweiligen
simulierten Hauptauswahlen. Kein Austausch der primären Zielgröße.
Der erste Kandidat ist Vergleich, nicht Freigabebasis.

## Ergebnis: alle vorgegebenen Kriterien erfüllt

`python -B -m scripts.volleyball_quality_study C:/Projekt/BetBoy/output/volleyball-20261220 --hybrid`

Brier und Log-Loss: kleiner ist besser. Intervalle für die gepaarte
Differenz. Primär ist die erste Zeile über beide Prüfsaisons.

### Gesamt

n = 2007 Partien, 347 Spieltage. Nur für die bedingte Prognose
bei 2:2 gilt n = 449. Haupttreffer alt / erster Kandidat / Hybrid:
1420 / 1444 / 1444.

| Kriterium | Produktion v2 | Erster Kandidat | Hybrid v3 | v3 − v2 [95 %] |
|---|---:|---:|---:|---:|
| Sieger-Brier | 0,175366 | 0,174258 | 0,173716 | -0,001649 [-0,002712; -0,000565] |
| Sieger-Log-Loss | 0,522300 | 0,520821 | 0,518676 | -0,003623 [-0,006601; -0,000649] |
| Endstand-Brier | 0,740079 | 0,738163 | 0,737784 | -0,002296 [-0,004098; -0,000468] |
| Endstand-Log-Loss | 1,542340 | 1,537696 | 1,534800 | -0,007540 [-0,012425; -0,002666] |
| Brier der festen alten Hauptauswahl | 0,201744 | 0,200256 | 0,200257 | -0,001487 [-0,002800; -0,000170] |
| Trefferanteil eigene Hauptauswahl | 0,707524 | 0,719482 | 0,719482 | 0,011958 [0,003450; 0,020731] |
| Trefferanteil Sieger | 0,736921 | 0,739412 | 0,744395 | 0,007474 [0,001035; 0,013896] |
| Brier fünfter Satz benötigt | 0,170492 | 0,169360 | 0,169360 | -0,001131 [-0,001939; -0,000348] |
| Brier des Siegers bei 2:2 | 0,242518 | 0,248766 | 0,242518 | 0,000000 [0,000000; 0,000000] |

### 2023/24

n = 996 Partien, 161 Spieltage. Nur für die bedingte Prognose
bei 2:2 gilt n = 225. Haupttreffer alt / erster Kandidat / Hybrid:
701 / 709 / 709.

| Kriterium | Produktion v2 | Erster Kandidat | Hybrid v3 | v3 − v2 [95 %] |
|---|---:|---:|---:|---:|
| Sieger-Brier | 0,180130 | 0,178504 | 0,178445 | -0,001685 [-0,003179; -0,000171] |
| Sieger-Log-Loss | 0,536128 | 0,531993 | 0,531808 | -0,004319 [-0,008647; -0,000019] |
| Endstand-Brier | 0,742865 | 0,740353 | 0,740444 | -0,002422 [-0,004624; -0,000167] |
| Endstand-Log-Loss | 1,552351 | 1,543364 | 1,543818 | -0,008533 [-0,014949; -0,002156] |
| Brier der festen alten Hauptauswahl | 0,202851 | 0,200645 | 0,200897 | -0,001954 [-0,003757; -0,000137] |
| Trefferanteil eigene Hauptauswahl | 0,703815 | 0,711847 | 0,711847 | 0,008032 [-0,002991; 0,018367] |
| Trefferanteil Sieger | 0,719880 | 0,723896 | 0,728916 | 0,009036 [-0,000928; 0,018519] |
| Brier fünfter Satz benötigt | 0,172019 | 0,170790 | 0,170790 | -0,001230 [-0,002309; -0,000172] |
| Brier des Siegers bei 2:2 | 0,248980 | 0,248142 | 0,248980 | 0,000000 [0,000000; 0,000000] |

### 2024/25

n = 1011 Partien, 186 Spieltage. Nur für die bedingte Prognose
bei 2:2 gilt n = 224. Haupttreffer alt / erster Kandidat / Hybrid:
719 / 735 / 735.

| Kriterium | Produktion v2 | Erster Kandidat | Hybrid v3 | v3 − v2 [95 %] |
|---|---:|---:|---:|---:|
| Sieger-Brier | 0,170672 | 0,170074 | 0,169058 | -0,001614 [-0,003151; -0,000073] |
| Sieger-Log-Loss | 0,508677 | 0,509815 | 0,505739 | -0,002938 [-0,007116; 0,001184] |
| Endstand-Brier | 0,737335 | 0,736005 | 0,735163 | -0,002172 [-0,005045; 0,000768] |
| Endstand-Log-Loss | 1,532478 | 1,532113 | 1,525916 | -0,006562 [-0,013938; 0,000835] |
| Brier der festen alten Hauptauswahl | 0,200653 | 0,199872 | 0,199627 | -0,001026 [-0,002965; 0,000848] |
| Trefferanteil eigene Hauptauswahl | 0,711177 | 0,727003 | 0,727003 | 0,015826 [0,002555; 0,029676] |
| Trefferanteil Sieger | 0,753709 | 0,754698 | 0,759644 | 0,005935 [-0,002852; 0,014507] |
| Brier fünfter Satz benötigt | 0,168987 | 0,167953 | 0,167953 | -0,001034 [-0,002214; 0,000107] |
| Brier des Siegers bei 2:2 | 0,236026 | 0,249392 | 0,236026 | 0,000000 [0,000000; 0,000000] |

### Einordnung und Produktion

- Simulierte Haupttipps: 211 Wechsel, 51 zuvor falsch und jetzt richtig,
  27 in Gegenrichtung. Bei 133 Wechseln blieb die Wertung gleich. 10 der
  24 zusätzlichen Treffer stammen netto aus 49 Wechseln von −1,5 Sätzen
  zum einfacheren Sieg. Die 24 zusätzlichen Treffer beziehen sich auf v2,
  **nicht** auf den ersten Kandidaten. Der Hybrid verbessert gegenüber
  diesem die Wahrscheinlichkeiten, nicht die Anzahl getroffener Haupttipps.
- 449 der 2.007 Spiele gingen in den fünften Satz; Erwartung 379,29 (v2)
  bzw. 418,82 (beide neuen Modelle). Die Verteilung bei Erreichen des
  fünften Satzes stimmt beim Hybrid wieder mit v2 überein. Unabhängige
  Berechnung durch nachträgliche Aufteilung der 2:2-Masse bestätigt die
  Trefferzahlen sowie beide Fehlermaße für die Sieger.
- Bundesliga n=289: 224 → 232 Treffer (Differenz +2,77 Prozentpunkte,
  95 % +0,68 bis +5,30). Im früheren Favoritenbereich 75 bis unter 80 %
  n=212: 150 → 149 (−0,47 Punkte, 95 % −2,20 bis +0,99). Keine
  nachträgliche Liga- oder Bereichsauswahl. Keine rückwirkende Aussage
  zu Warnemünde – VCO Berlin. Historische Preise fehlen für den
  vollständigen Vergleich. Keine Aussage über tatsächliche Auszahlungen.
- Zeitliche Trennung anhand der Spieltage, keine historischen Eingangszeiten.
  Auswahl wie bisher per lead_markets mit dem ursprünglichen Satzprofil,
  anschließend nur vorhandene Mehrheitsmärkte. Keine nachträgliche Änderung
  des 60-%-Profils oder der 1,20-Preisgrenze.
- Täglich feste Koeffizienten aus 2022/23. Die separat erlernte Gleichung
  für Satz 5 aus dem ersten Versuch ist nur im Offlinevergleich aktiv.
  V3 speichert die ursprüngliche Satzchance zusätzlich unter dem gebundenen
  Prüfsummenformat. V1/V2 werden weiterhin unverändert gelesen. Satzserien
  in den Sondermärkten gewichten alle 20 zulässigen Pfade. Keine weiteren
  Sportabfragen. Erst die nächste reguläre Veröffentlichung schreibt v3.
- Lokale Prüfung mit Produktionsfunktion, Serialisierung im Arbeitsspeicher,
  Lesen, 16 Märkten und 20 Pfaden pro Partie: alle 2.007 identisch in der
  Endverteilung nach dem Lesen, Haupttreffer 709 und 735. 279 gezielte
  Tests pro Preisregel und Ruff grün. Keine Vollsuite.
