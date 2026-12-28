# Volleyball: Ballpunkte und Entscheidungssatz · 28.12.2026

Historischer Stand des ersten Versuchs. Keine Aktivierung seiner
eigenen Fünftsatzberechnung. Der anschließende [Hybridvergleich](2026-12-28-volleyball-hybrid.md)
verwendet die bisherige Siegerberechnung bei 2:2.

## Festlegung vor dem Vergleich

Basis 9833e9a, unverändert forecast + calibrate_sets und lead_markets.
Ein gemeinsamer Kandidat für alle sechs Ligen. Nur die vorhandenen 18
Archivdateien (volleyball-20261220). Nur abgeschlossene Spiele derselben Liga
an früheren Zürcher Tagen, bis 365 Tage, Halbwertszeit 180 Tage. Keine
Preismerkmale, neuen Abrufe oder geänderten Auswahlgrenzen. Modelltraining
2022/23; danach keine Anpassung der Koeffizienten oder der Prüfregeln.
2023/24 und 2024/25 einzeln und zusammen auswerten. Spätere Spiele verwenden
nur die bis zum Vortag bekannten Befunde. Diese Saisons waren bereits in der
[Vorgängerstudie](2026-12-22-volleyball-feste-maerkte.md) und der Diagnose
zum Favoritenbereich ausgewertet. Daher zeitlich getrennter historischer
Vergleich, kein unangetasteter prospektiver Test.

1. Gewichtete Ballpunktdifferenz relativ zur Zahl gespielter Ballwechsel.
   Gemeinsamer Ausgleich für gegnerische Spielstärke und Spielort über
   die Ligaspiele. Ballwechsel / 45 als Gewicht, Differenzanteil × 10.
2. Entscheidungssatz: eigenes Modell beim Stand 2:2; kürzere Distanz
   (15 statt 25) als Ausgangswert für die Stärke, separate Korrektur
   und bisherige Bilanz beider Teams in fünften Sätzen.
3. Knappe Sätze: gewonnene und verlorene mit exakt zwei Punkten Abstand
   relativ zu allen gespielten Sätzen, getrennt je Mannschaft. Differenz der
   Bilanzen sowie Differenz der Häufigkeiten, ohne einen knappen Sieg vorab
   als Vorteil einzustufen.
4. Teamindividuelle Heimabweichung zusätzlich zum Ligavorteil. Kleine
   Stichproben gegen null stabilisieren. Ridge-Gewichte für Punktstärke,
   Ligavorteil und Heimabweichung 12, 24 und 100; für knappe bzw. fünfte
   Sätze 12 bzw. 8 zusätzliche neutrale Beobachtungen.
5. Logistisches Satzmodell: Basis-Logit, Ballstärke inkl. Ligaheimwert,
   individuelle Heimabweichung, beide Knappheitsmerkmale, Satzführung mit
   einem bzw. zwei Sätzen. Ridge 4 um die bisherige Stärke (Gewicht 1)
   und 0 für Zusatzmerkmale. Bei 2:2 eigener Fit mit Offset aus dem
   normalen Stärke-Logit × sqrt(15/25), Anpassung der Steigung und
   der Entscheidungsbilanz. Alle Satzpfade bis zum dritten Sieg integrieren.

Primär: gepaarter Brier-Fehler des Spielsiegers. 20.000 Stichproben
ganzer Zürcher Spieltage, Seed 232, zweiseitiges 95-%-Intervall für
Kandidat minus Referenz. Freigabe nur bei Obergrenze < 0, Sieger-Brier
und Sieger-Log-Loss in **beiden** Saisons niedriger. Fehler für die sechs
Endstände (Mehrklassen-Brier und Log-Loss) und Brier derselben bisherigen
Hauptauswahl je Saison nicht höher, tatsächliche Trefferzahl der jeweiligen
Hauptauswahlen je Saison nicht niedriger. Beide rechnen dieselben Spiele.
Fünfte Sätze, Bundesliga und bisherige 75–<80-%-Favoriten nur zur Diagnose.
Keine nachträglichen Sonderregeln. Keine Renditeaussage ohne belegte Preise.

## Ergebnis: keine Freigabe

Aufruf aus dem Projektstamm:
`python -B -m scripts.volleyball_quality_study C:/Projekt/BetBoy/output/volleyball-20261220`.
796 Trainingsspiele, 2.007 Prüfspiele. Keine Quoten, keine Abrufe. In der
Prüfung fehlen den übrigen 160 Spielen die Voraussetzungen der bisherigen
Basisprognose; kein Ausschluss nach der Kandidatenberechnung. Zwei lokale
Durchläufe (zweiter mit zusätzlicher Wechselzählung), unveränderte gemeinsame
Ergebnisse. Fehlermaße: niedriger besser; Trefferanteil: höher besser.
Intervall immer für die gepaarte Differenz. Nur die Zeile „Sieger nach 2:2“
verwendet ausschließlich die tatsächlich über fünf Sätze gegangenen Spiele.

### Beide Prüfsaisons

n = 2007 Spiele an 347 Tagen, davon 449 mit 2:2 nach vier Sätzen.
Haupttreffer 1420 → 1444, 211 Änderungen (51 gerettet, 27 verloren).
Erwartete fünfte Sätze 379,29 → 418,82.

| Maß | Bisher | Kandidat | Differenz [95 %] |
|---|---:|---:|---:|
| Sieger-Brier | 0,175366 | 0,174258 | -0,001108 [-0,002669; 0,000461] |
| Sieger-Log-Loss | 0,522300 | 0,520821 | -0,001479 [-0,006392; 0,003379] |
| Endstand-Brier | 0,740079 | 0,738163 | -0,001917 [-0,003807; -0,000012] |
| Endstand-Log-Loss | 1,542340 | 1,537696 | -0,004644 [-0,010973; 0,001494] |
| Hauptauswahl unverändert, Brier | 0,201744 | 0,200256 | -0,001488 [-0,002977; 0,000023] |
| Fünf Sätze ja/nein, Brier | 0,170492 | 0,169360 | -0,001131 [-0,001939; -0,000348] |
| Sieger nach 2:2, Brier | 0,242518 | 0,248766 | 0,006248 [-0,003031; 0,015340] |
| Eigene Hauptauswahl, Trefferanteil | 0,707524 | 0,719482 | 0,011958 [0,003450; 0,020731] |

### 2023/24

n = 996 Spiele an 161 Tagen, davon 225 mit 2:2 nach vier Sätzen.
Haupttreffer 701 → 709, 90 Änderungen (23 gerettet, 15 verloren).
Erwartete fünfte Sätze 186,34 → 207,06.

| Maß | Bisher | Kandidat | Differenz [95 %] |
|---|---:|---:|---:|
| Sieger-Brier | 0,180130 | 0,178504 | -0,001626 [-0,003908; 0,000651] |
| Sieger-Log-Loss | 0,536128 | 0,531993 | -0,004134 [-0,011503; 0,003062] |
| Endstand-Brier | 0,742865 | 0,740353 | -0,002512 [-0,005026; -0,000001] |
| Endstand-Log-Loss | 1,552351 | 1,543364 | -0,008987 [-0,018153; 0,000282] |
| Hauptauswahl unverändert, Brier | 0,202851 | 0,200645 | -0,002206 [-0,004291; -0,000063] |
| Fünf Sätze ja/nein, Brier | 0,172019 | 0,170790 | -0,001230 [-0,002309; -0,000172] |
| Sieger nach 2:2, Brier | 0,248980 | 0,248142 | -0,000839 [-0,014830; 0,013360] |
| Eigene Hauptauswahl, Trefferanteil | 0,703815 | 0,711847 | 0,008032 [-0,002991; 0,018367] |

### 2024/25

n = 1011 Spiele an 186 Tagen, davon 224 mit 2:2 nach vier Sätzen.
Haupttreffer 719 → 735, 121 Änderungen (28 gerettet, 12 verloren).
Erwartete fünfte Sätze 192,94 → 211,75.

| Maß | Bisher | Kandidat | Differenz [95 %] |
|---|---:|---:|---:|
| Sieger-Brier | 0,170672 | 0,170074 | -0,000597 [-0,002776; 0,001531] |
| Sieger-Log-Loss | 0,508677 | 0,509815 | 0,001138 [-0,005472; 0,007509] |
| Endstand-Brier | 0,737335 | 0,736005 | -0,001330 [-0,004099; 0,001552] |
| Endstand-Log-Loss | 1,532478 | 1,532113 | -0,000365 [-0,008641; 0,007748] |
| Hauptauswahl unverändert, Brier | 0,200653 | 0,199872 | -0,000781 [-0,002972; 0,001306] |
| Fünf Sätze ja/nein, Brier | 0,168987 | 0,167953 | -0,001034 [-0,002214; 0,000107] |
| Sieger nach 2:2, Brier | 0,236026 | 0,249392 | 0,013366 [0,002212; 0,024064] |
| Eigene Hauptauswahl, Trefferanteil | 0,711177 | 0,727003 | 0,015826 [0,002555; 0,029676] |

### Diagnose: Bundesliga

n = 289 Spiele an 158 Tagen, davon 53 mit 2:2 nach vier Sätzen.
Haupttreffer 224 → 232, 28 Änderungen (9 gerettet, 1 verloren).
Erwartete fünfte Sätze 43,75 → 49,76.

| Maß | Bisher | Kandidat | Differenz [95 %] |
|---|---:|---:|---:|
| Sieger-Brier | 0,114133 | 0,114431 | 0,000298 [-0,003518; 0,003914] |
| Sieger-Log-Loss | 0,359143 | 0,368734 | 0,009591 [-0,001919; 0,020200] |
| Endstand-Brier | 0,625228 | 0,621282 | -0,003946 [-0,008941; 0,001189] |
| Endstand-Log-Loss | 1,264663 | 1,264100 | -0,000563 [-0,016063; 0,014066] |
| Hauptauswahl unverändert, Brier | 0,161457 | 0,162075 | 0,000618 [-0,003289; 0,004310] |
| Fünf Sätze ja/nein, Brier | 0,137663 | 0,136958 | -0,000704 [-0,002791; 0,001234] |
| Sieger nach 2:2, Brier | 0,237901 | 0,250590 | 0,012689 [-0,012761; 0,038120] |
| Eigene Hauptauswahl, Trefferanteil | 0,775087 | 0,802768 | 0,027682 [0,006780; 0,052980] |

### Diagnose: bisherige Favoriten von 75 bis unter 80 %

n = 212 Spiele an 133 Tagen, davon 60 mit 2:2 nach vier Sätzen.
Haupttreffer 150 → 149, 36 Änderungen (1 gerettet, 2 verloren).
Erwartete fünfte Sätze 42,13 → 46,88.

| Maß | Bisher | Kandidat | Differenz [95 %] |
|---|---:|---:|---:|
| Sieger-Brier | 0,207507 | 0,204254 | -0,003253 [-0,008692; 0,002237] |
| Sieger-Log-Loss | 0,606977 | 0,598440 | -0,008537 [-0,022938; 0,006008] |
| Endstand-Brier | 0,786395 | 0,781403 | -0,004991 [-0,010665; 0,000865] |
| Endstand-Log-Loss | 1,656090 | 1,636620 | -0,019471 [-0,038268; -0,000587] |
| Hauptauswahl unverändert, Brier | 0,209150 | 0,206416 | -0,002734 [-0,008138; 0,002685] |
| Fünf Sätze ja/nein, Brier | 0,209950 | 0,205933 | -0,004017 [-0,007002; -0,001142] |
| Sieger nach 2:2, Brier | 0,262749 | 0,251237 | -0,011512 [-0,035040; 0,012036] |
| Eigene Hauptauswahl, Trefferanteil | 0,707547 | 0,702830 | -0,004717 [-0,022026; 0,009852] |

Der bisherige Favorit blieb in dieser Gruppe Favorit. Durchschnittliche
Siegchance 77,44 % → 73,10 %, 151/212 Siege (71,2 %, Wilson 95 %:
64,8–76,9 %). Eine Hauptauswahl muss kein Siegtipp sein. In dieser
Gruppe gab es bei den Hauptauswahlen netto einen Treffer weniger.
Warnemünde – VCO Berlin vom 28.12.2026 ist kein Teil dieser Prüfsaisons;
aus dem damaligen zusammengefassten Modellwert allein lässt sich die
neue Vorhersage nicht rekonstruieren.

### Was die Haupttipps verändert hat

| Wechsel | Spiele | Treffer neu minus alt |
|---|---:|---:|
| Satzanzahl 3,5 → Sieg | 56 | +9 |
| Sieg → Satzanzahl 3,5 | 68 | +6 |
| −1,5 Sätze → Sieg | 49 | +10 |
| Sieg → −1,5 Sätze | 27 | −2 |
| −2,5 → −1,5 Sätze | 9 | +2 |
| −1,5 → −2,5 Sätze | 2 | −1 |

Die 24 zusätzlichen Treffer entsprechen +1,20 Prozentpunkten
(95 %: +0,34 bis +2,07). Bei 133 der 211 Wechsel blieb die Wertung gleich.
Die Marktfolge bleibt das bisherige Spielprofil aus der Satzchance,
nicht eine neue Sortierung nach der korrigierten Siegchance. Beide
Seiten ohne historische Preisfilter: simulierte Hauptauswahlen, keine
nachgewiesenen Anzeigen oder Renditen. Archiviert sind frühere Spieltage,
nicht die damaligen Eingangszeiten der Ergebnisse.

### Warum nicht live?

- Sieger-Brier insgesamt besser, aber sein Intervall enthält null.
  Zusätzlich steigt der Sieger-Log-Loss 2024/25. Beides verletzt die
  Freigaberegel, unabhängig von mehr Treffern bei anderen Märkten.
- Die Häufigkeit eines 2:2 wird besser getroffen. Die Siegchance **nach**
  einem 2:2 ist etwas anders: Die Anpassung aus 2022/23 hebt den
  Stärkeeffekt fast auf (sqrt(15/25) − 0,76341 ≈ 0,01118).
  2024/25 steigt der bedingte Fehler bei 224 Entscheidungssätzen.
  Vor einer neuen Studie wäre eine stärkere Bindung an die normale
  Spielstärke eine Hypothese. Keine Nachoptimierung an diesen Ergebnissen.
- Nächster unabhängiger Test erst an zusätzlichen, späteren Spieltagen.
  Kein Teilmodell freigegeben. Kein Commit, Push oder Deployment.

Gelernte Koeffizienten 2022/23, Reihenfolge wie im Code:
`normal=[0.5107151673263224,0.7431457922823327,0.4598133804314237,0.3519811196319982,-0.3946733912542649,0.33810912379606445,0.4766999635999962]`,
`fifth=[-0.7634124336879529,0.4985802862360738]`.

Software: 198 ausgewählte Tests pro Preisregel (gate/floor) und Ruff
bestanden. Darunter Vergleich gegen sämtliche zulässigen Satzpfade
und direkte Markt-Abrechnung. Keine Vollsuite. Kein Backup.
