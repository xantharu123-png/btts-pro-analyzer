# BetBoy · Prüfung der fünf Modellpakete · 26.12.2026

Basis: `fd2e54e` (#236). Auswertung aus vorhandenen VPS-Archiven am 25./26.12., ohne neue Sportabrufe.
**Entscheidung: Prognosen weiter anzeigen und messen.** Keine Quoten im Modell, keine neue Sperre.
Verglichen werden dieselben Ereignisse. Eine leichtere Wettart mit mehr Treffern ist kein Modellnachweis.
Brier und Log-Loss: kleiner ist besser. Abweichung = mittlere Prognose minus Trefferquote.
Trefferintervalle in diesem Bericht: 95 % Wilson, deskriptiv (gemeinsame Spiele und Tage können abhängig sein).

| Fragestellung | Ergebnis | Konsequenz |
|---|---|---|
| Fallenfilter | 140/291 (48,1 %, 42,4–53,8) statt 61,4 % | Prüfung bestanden; kein automatisches Ausfiltern |
| Formstärke | 40/61 Ligen besser (65,6 %, 53,0–76,3); 41 nötig | 3/4 Kriterien erfüllt; keine Umstellung |
| E-Sport | 143/268 (53,4 %, 47,4–59,2); Brier 0,2556 → 0,2489 | Neue Wahrscheinlichkeit im parallelen Vergleich, nicht mehr Treffer |
| Live | Bei 0:0 zur Pause 316/400 weitere Tore (79 %, 74,7–82,7), 317 erwartet | Torbasis geprüft; für komplettes Live-Modell prospektive Paare nötig |
| Tageskombis | Ø Einzeltipp und ursprüngliche Gesamtchance getrennt | Gemeinsame Chance nur unter Unabhängigkeitsannahme |
| NHL | beide Regeln 5/10 (50 %, 23,7–76,3), drei Spieltage | Weiter bis sieben Spieltage |
| Fußball | Ab 80 % im späteren Fenster 0 abgerechnete Karten | Keine neue Aussage über diese Gruppe |

## 1 · Fallenfilter und Formstärke

[Vorab-Regel zum Fallenfilter](2026-11-09-fallenfilter-vorab.md), `scripts/trap_filter_measurement.py`
mit Standardfenster 10.11. 00 UTC bis vor 28.11. 00 UTC, erste Veröffentlichung je Auswahl,
nur entschiedene Ausgänge aus consumer_tips und forecast_evidence. Bei Modell-p − 1/Einstiegsquote ≥ 0,05:

| Segment | Treffer | Wilson | Prognose |
|---|---:|---:|---:|
| Auffällige Abweichung | 140/291 · 48,1 % | 42,4–53,8 % | 61,4 % |
| Sonstige mit Preis | 768/1.188 · 64,6 % | 61,9–67,3 % | 62,3 % |
| Ohne Preis | 451/841 · 53,6 % | 50,2–57,0 % | 54,3 % |

291 ≥ 150; z = 4,93 und 5,19 gegenüber jeweils 1,645. 286 Fußball, 3 E-Sport, 2 Eishockey;
216 automatische Liste und 75 Standardbestand. Im Mittel rechnerisch 51,2 % aus dem Preis,
nicht margenbereinigt. Mit / ohne diese Zeilen 58,6 / 60,1 %; dabei entfielen 16,2 Auswahlen pro Tag.
1.014/1.479 Preise sind nur über dieselbe Auswahl zugeordnet, nicht dieselbe Prognose-ID.
Auch spätere Preise können dazugehören. Die Nachtspiel-Abrechnung änderte sich am 13.11.
Das ist keine zum Anzeigezeitpunkt handelbare Strategie. Laut Prüfplan wäre eine Sperre ein
separater Owner-Entscheid und PR. Der aktuelle Auftrag verlangt keine pauschalen Sperren.
Auch die frühere Renditerechnung aus dem übergebenen Audit (998/1.069 Preise veraltet)
ist kein Nachweis realer Einsätze. Der Messleser öffnet beide Datenbanken weiterhin nur lesend,
jetzt über korrekt kodierte Datei-URIs auch unter Windows.

[Formstärke](2026-11-07-formstaerke-eingeschaltet.md): Die genannten rund 970 Endstände
passen von der Größenordnung zu `football_form_comparison.db` (am 26.12. morgens 973 von 1.446),
sind aber **keine** belegten Legacy/Formstärke-Paare. Die Ursprungs-ID-Liste der 970 liegt nicht vor.
`_capture_form_comparison` erfasst active/season bei bestehender Produktionsbasis nur für 1X2.
Daher wie vorab vorgesehen separater Walk-forward mit
`scripts/form_strength_measurement.py --since 2026-11-06`, Stand des historischen Caches 25.12.
(gegenüber November verlängerte Beobachtung, kein rekonstruierter Stand des 30.11.).

Gemeinsame Fixture-IDs, identisches Ergebnis, 92.320 Vergleiche / 40 Tormärkte = 2.308 Spiele, 61 Ligen.
Differenz Formstärke minus Legacy, 95-%-Normalintervalle nach Ligacluster:

- Brier −0,001289 [−0,001934; −0,000644], Log-Loss −0,003083 [−0,004630; −0,001536].
- 40 Ligen besser, die vorgeschriebenen zwei Drittel knapp verfehlt.
- Größte Verschlechterung eines ausreichend besetzten Kalibrierungsbands +0,123 Prozentpunkte (max. 2).
- 1X2 Log-Loss 1,02627 → 1,01412. Gesamturteil `not_passed`; kein Nachjustieren oder Zurückrollen.

## 2 · E-Sport

`esports_model_audit.audit`, Starttage Zürich. Gemeinsame Kleinste-Quadrate-Korrektur
p′ = 0,5 + 0,7221213663075889 × (p − 0,5). 534 regulär vor 01.11. abgerechnete Serien aus
September/Oktober. Nur erste vor Spielbeginn protokollierte Shadow-Prognosen der Modellversion,
keine Teilmenge öffentlicher Hauptkarten. 01.11.–24.12., 268 reguläre Entscheidungen,
114 offen, 13 ungültig. Das ist explorativ: November war schon [ausgewertet](2026-12-01-esports-audit.md).
Der frühere Fit nach Spieltag ist nicht für jeden vor dem Trainingsende erstellten Tipp ein
historisch ausführbarer Lauf. Echte zukünftige Paare unter `pooled-shrink-20261101-v1` nur mit
gleicher ID, Zeit, Originalhash und rechnerisch passender Korrektur im Formarchiv.

| Segment | Treffer · 95 % | Team 1 gewann | Mittel alt → neu | Brier alt → neu | Log-Loss alt → neu |
|---|---|---:|---:|---:|---:|
| Alle | 143/268 · 47,4–59,2 % | 152 | 63,2 → 59,5 % | 0,2556 → 0,2489 | 0,7071 → 0,6910 |
| CS2 | 62/118 · 43,6–61,3 % | 70 | 62,6 → 59,1 % | 0,2616 → 0,2537 | 0,7231 → 0,7021 |
| Dota 2 | 63/110 · 48,0–66,1 % | 59 | 64,4 → 60,4 % | 0,2376 → 0,2350 | 0,6663 → 0,6616 |
| LoL | 8/10 · 49,0–94,3 % | 4 | 65,1 → 60,9 % | 0,2313 → 0,2294 | 0,6552 → 0,6506 |
| Valorant | 10/30 · 19,2–51,2 % | 19 | 60,9 → 57,8 % | 0,3067 → 0,2871 | 0,8116 → 0,7686 |
| Tipp Team 1 | 87/147 · 51,1–66,8 % | 87 | 64,5 → 60,5 % | 0,2371 → 0,2347 | 0,6672 → 0,6615 |
| Tipp Team 2 | 56/121 · 37,6–55,1 % | 65 | 61,6 → 58,4 % | 0,2781 → 0,2661 | 0,7557 → 0,7269 |

Zeitliche Gegenprobe: nur Serien mit Prognosezeit, Start und bestätigtem Ende vom 01.–25.12.
Zürich, dieselbe feste Korrektur, n=98. 46/98 (46,9 %, 37,4–56,7 %) gegen 60/98 (61,2 %,
51,3–70,3 %) für „immer erstes Team“. Mittel 62,05 → 58,70 %, Brier 0,26083 → 0,25333,
Differenz −0,00750 [−0,01413; −0,00086] nach 23 Zürcher Starttagen geclustert (Normalapproximation),
Log-Loss 0,71525 → 0,69931. Beides schlechter als konstant 50 % (0,25 / 0,69315).
Bei Team 1 (32/56, 44,1–69,2 %) steigt Brier von 0,22751 auf 0,22824;
bei Team 2 (14/42, 21,0–48,4 %) sinkt er von 0,30525 auf 0,28678, doch immer
noch 57,1 % statt 33,3 % Treffer. Die Korrektur ändert die Seite nicht.
Weder eine Reihenfolge-Regel noch eine Sperre folgt daraus. E-Sport bleibt in Hauptkarten und Kombis.

## 3 · Live

Training rückblickend aus Cache-Ständen August–Oktober (Datum im Dateinamen spätestens
31.10.; Anstoß vor 31.10. UTC, kein Rückgriff auf Novemberdateien für den Fit).
Neueste Historie je Version/Monat/Liga/Saison. Nur eindeutige native IDs mit FT,
konsistenten Halbzeit- und Endständen, keine mehrfachen oder widersprüchlichen Ergebnisse.
13.282 Spiele aus 51 Wettbewerben. In 11.221 Fällen 68.156 gemeldete Zusatzminuten
(Ø 6,07). FT-extra ist ein Näherungswert, keine exakte Abpfiffzeit. Fehlende Angaben
zählen nicht als Null. Liga und gepoolte Werte werden nach Fallzahl gemischt; gemeinsames
Gewicht entspricht einer durchschnittlichen Liga, für Zusatzzeit eigener Nenner.
Kein Messpaar bei unbekannter Liga, keine Änderung am öffentlichen V3-Pfad.

Reproduktion im App-Verzeichnis: `python -B -m scripts.live_phase_profile` (Zählwerte
am 26.12. exakt reproduziert) und `python -B -m scripts.live_phase_profile --check-halftime`.
Spätere Stichprobe 01.11.–24.12. UTC: „weiteres Tor nach der Pause“.

| Bedingung | Treffer · 95 % | Erwartet Ligabasis | Brier gepoolt → Liga | Log-Loss gepoolt → Liga |
|---|---|---:|---:|---:|
| Alle | 1.148/1.434 · 77,9–82,0 % | 1.138,5 | 0,15967 → 0,15864 | 0,49965 → 0,49645 |
| 0:0 bei Pause | 316/400 · 74,7–82,7 % | 317,0 | 0,16596 → 0,16577 | 0,51414 → 0,51356 |

Keine Aussage über eine spezielle Minute, einen bestimmten Spielverlauf oder den Gewinn.
Die vollständige Parallelrechnung gewichtet echte xG, die jüngste bestätigte Phase
und 30 Minuten historisches Gewicht. Der Spielstand bestimmt die noch offenen Ereignisse.
Die bestehende Rotkorrektur wirkt nur auf die Torbasis. Tore der zweiten Halbzeit
werden über 45 Minuten plus Nachspielzeit verteilt, nicht zweimal hinzuaddiert.
Keine Vorabprognose; keine neue Datenquelle. Das Beispiel nach 20 Minuten ist ein
synthetischer Regressionstest, kein abgerechneter Tipp.

Die Messung läuft nach Anzeige der regulären, frischen Ticker-Daten bei aktivem Tab,
ohne separaten Abruf. `live_xg_v1` bindet numerische xG an Match und Spieluhr
(fehlend ≠ 0). Kein Rückfüllen alter Daten. `live_phase_pairs_v2` speichert für die
erste geeignete 5–10-Minuten-Phase je Partie den Vergleich V3/Ligabasis.
Start und Ende müssen zum selben Spiel und Zustand gehören, die Zählerdifferenzen
stimmen, der spätere Endstand muss nach der Prognose eingehen. Konflikte fallen heraus.
`python -B -m live_phase_probe` liest nur diese neuen Paare:

- Weiteres Tor auf derselben Grundgesamtheit; getrennt nach gestiegenem oder
  nicht gestiegenem Tempo der Schüsse, Torschüsse und des Drucks (xG je Minute).
  Das prüft Unterschiede in Gruppen, keinen isolierten kausalen Effekt. Keine frei
  erfundenen Zusatzgewichte für Schüsse, die bereits in xG enthalten sind.
- Für über Endstand entscheidbare Märkte je erster Messung eine offene Seite je
  Markt nach V3-Zuwachs, beide Varianten für dasselbe Ereignis. Keine Aussage
  über den nächsten Torschützen ohne Torfolge. Messpaare sind keine angezeigten Tipps.
- Noch keine neuen Produktionspaare vor Freigabe. Live-Prozente bleiben sichtbar;
  gesonderte Prüfung ohne xG und für Ecken unverändert und nicht geöffnet.

## 4 · Tageskombis

Auftrag vom 23.12. ergänzt die Novemberentscheidung: Durchschnitt am Balken beibehalten,
Gesamtchance zusätzlich, nicht als Balken und auch nach Anpfiff ausdrücklich als
Vorabwert. Für 3–6 verschiedene Spiele ist die Schätzung das bereits geprüfte Produkt
der Einzelwahrscheinlichkeiten unter angenommener Unabhängigkeit. Beispiel: 88 %, 80,7 %
und 80,4 % ergeben 83,0 % im Mittel, aber 57,1 % für alle drei. Im übergebenen
öffentlichen Audit 16/47 komplett richtig (34,0 %, 22,2–48,3 %), mittleres Produkt
39,2 %; nicht unabhängig nacherhoben. Keine Änderung von Auswahl, Doublebet oder
Preisprüfung. Separate 3er-Studie nicht geöffnet.

## 5 · Hauptkarten und Risikomärkte

NHL: `sport_page_report.nhl_report`, erste vor Start veröffentlichte H2H-Hauptkarte
je Spiel auf `wettfinder_default_event_leads`. Zürcher Zeit ab 20.12. 09:46,
danach Fenster 06:00–06:00 bis zum Morgen des 26.12., nicht die anderen NHL-Listen.

| Fenster ab | Gesamt | ≥ 60 % | zusätzlich Angriff und Abwehr besser | Treffer in beiden Gruppen |
|---|---:|---:|---:|---|
| 20.12. | 5/8 | 3/5 | 3/5 | 2 regulär, 1 OT |
| 21.12. | 2/5 | 1/3 | 1/3 | 1 regulär |
| 22.12. | 3/11 | 1/2 | 1/2 | 1 regulär |
| 23.–25.12. | keine | – | – | – |
| Gesamt | 10/24 (41,7 %, 24,5–61,2) | 5/10 | 5/10 | 4 regulär, 1 OT, kein SO |

Dallas Stars–Calgary Flames 5:2 richtig, Minnesota Wild–Los Angeles Kings 3:9 falsch.
Alle elf Spiele aus dem früher offenen Fenster zugeordnet. Keine fehlenden Stärkebelege
in A. In beiden Gruppen exakt dieselben Spiele: null vermiedene Fehler, null verlorene Treffer.
Erst drei der sieben Spieltage mit Karten; den bereits eingerichteten Termin fortführen,
keine Doppelprüfung erzeugen. Keine Sperre unter 60 %.

Fußball aus den Standard-Hauptkarten, erste Karte je Sport und Ereignis, getrennte
Starttage Zürich. 20.11.–22.12. rückblickend 620/852 (72,8 %, 69,7–75,7 %), acht
offen, Brier 0,19474, Log-Loss 0,57911. Ab 80 %: 161/205 (78,5 %, 72,4–83,6 %),
82,95 % erwartet; Brier 0,17189, Log-Loss 0,53299. Nicht als Reproduktion der
anders abgegrenzten 231 aus der Übergabe ausgeben. Spätere Prüfung 23.–25.12.:
2/3 (66,7 %, 20,8–93,9 %), eine offen; Brier 0,20577, Log-Loss 0,59344;
keine abgerechnete Karte ab 80 %. Die zusätzliche Auswertung in
`sport_page_report.report` gruppiert **Angebote aller Seiten**, nicht Renderereignisse.

Volleyball (Modellkarten): 21.–22.12. +2,5 Sätze 13/16 (81,3 %, 57,0–93,4 %);
+12,7 Prozentpunkte Überschätzung; Brier 0,15896, Log-Loss 0,50330.
23.–25.12. beim −1,5-Handicap, über 3,5 Sätzen und Sieger jeweils 1/1
(20,7–100 %); Brier/Log-Loss 0,01899/0,14828, 0,13941/0,46742 und 0,15458/0,49950.
Kein Vergleich unterschiedlicher Wettarten als Modellgewinn. Am 26.12. laut Journal
sechs Spielpläne ok, 20 Karten: DE 2, IT 6, PL 5, TR 7, FR und CH je 0.
Keine ausgewiesenen Fehler; das bestätigt keine alten Endstände.

RisikoBet v4 am 26.12. 08:20 Zürich: 55 Paare, 52 offen, 0 nicht zugeordnet.
Drei entschiedene Fälle, alle wechselten den Markt. Alt 0/3 (0–56,1 %),
Brier 0,10868, Log-Loss 0,39666; neu 2/3 (20,8–93,9 %), 0,33677 / 0,87453.
Keine der drei Partien ist ein direkter Vergleich am identischen Markt.
Die Berichte trennen jetzt identische Märkte und die einzelnen Wettarten;
keine Gewinnaussage und keine Neueinstellung nach drei Ergebnissen.

## Prüfstand

Lokale Windows-Tests, getrennt für `gate` und `floor`. Im ersten größeren Lauf
mit 76 Dateien je 1.979 bestanden, ein Skip und zwei Fehler beim Spaltenwechsel
der Live-Messung. Dafür eigene Tabellenversion und Regressionstest ergänzt.
Im abschließenden Nachtest mit 39 Dateien einschließlich aller Live-Tests
je 935 bestanden, ein Skip und kein Fehler. Die Läufe überlappen; nicht addieren.
Ruff bestanden. Keine Vollsuite oder Abnahme im Produktionsbetrieb.
GitHub main und VPS beim Abgleich noch `fd2e54e`. Keine Backups, Datenbankkopien
oder zusätzlichen Sportabrufe.
