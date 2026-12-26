# Kaderbreite & Spielwoche – zweiter Vergleich, 26.12.2026

## Vorab festgelegte Regeln

Aufbau auf b4af5c6 und dem [ersten Prüfplan](2026-12-26-fussball-spielwoche.md).
Alle Wettbewerbe im Beobachtungsbestand, keine Ligen- oder Klubgewichte. Keine
Quoten. Unveränderter 1X2-Offset mit L2=10 und denselben Zeitgrenzen. Referenz:
ursprünglicher Produktionsvektor. Der Dezember-Test ist bereits bekannt: Die
Wiederholung dient zur Diagnose, nicht als neue unabhängige Bestätigung.

- Höchstens zehn vor der Entscheidung belegte Spiele innerhalb von 70 Tagen.
  Ab drei belegten Startelfen wird die Konzentration der Starts gemessen
  (11 × Summe der quadrierten Startanteile, 1 bei immer denselben elf).
  Getrennt davon: Qualitätsabstand zwischen häufiger und seltener eingesetzten
  Feldspielern aus gemeldeten, minutengewichteten Bewertungen derselben Position;
  keine Marktwerte oder erfundenen Ersatznoten. Stammpersonal: Starts in
  mindestens der Hälfte der beobachteten Elfaufstellungen.
- Belastung: Individuelle berichtete Einsatzminuten der letzten sieben Tage
  mit zeitlicher Nähe gewichten. Historisches Stammpersonal separat von
  bestätigter heutiger Elf, zusätzliche Einsätze über Spieler-ID einbeziehen.
  Rotation nur aus tatsächlich bekannten Aufstellungen; Spielerwechsel und
  Verlust eingespielter Stammkräfte unterscheiden.
- Alle bekannten Entscheidungsspiele in den sieben Tagen davor und danach
  betrachten. Aktuelle Entscheidungsphase, Terminabstände und Rotation in
  Beziehung setzen. Keine Interpretation einer unbekannten Tabellenlage.
- Merkmale als Heim-Gast-Differenz, nur mit beidseitigem Nachweis. Keine
  automatische Freigabe. Zusätzlich zu den bisherigen Kriterien: mindestens
  30 informative Spiele je Kaderkonzentration, Qualitätsabstand, individueller
  Last, bestätigter Rotation und Entscheidungsphase in *beiden* Abschnitten
  sowie unabhängige neue Spieltage. Fehlende Werte liefern keinen Beitrag.

## Umsetzung und Abgrenzung

- Derselbe Pfad für alle 66 Wettbewerbsschlüssel aus `league_catalog.LEAGUES`.
  Getestet mit identischen synthetischen Spielern und einem anderen Wettbewerb
  in der Vorwoche. Kein Clubname und kein Liga-Ranking als Ersatz für Kaderqualität.
- `football_week_exposure.py`: Spieler und Spiel über native IDs, Wettkampf,
  Mannschaft, Spielzeit und Empfangsuhr gebunden. Vollständigkeit des gemeldeten
  Spielerverbands über Mitglieder und Gruppen-Hash geprüft. Geänderte, nur teilweise
  gelieferte oder zurückgezogene Gruppen dürfen ältere Minuten nicht ergänzen.
  Zusätzliche Minuten anderer Teams (auch Nationalelf) und eigene Einsätze, die nur
  im Spielerbericht stehen, etwa nach Verlängerung, nicht doppelt zählen.
- `football_week_squad.py`: Stammspielerlast als Mittel der persönlichen Summen
  in 90-Minuten-Einheiten, gewichtet mit 1/(1 + Abstand der Anpfiffe in Tagen).
  Die Last der heutigen Startelf ist die ungewichtete mittlere Minutensumme / 90.
  Es handelt sich um beobachtete Belastung, nicht gemessene Müdigkeit. Ohne belegte
  Minuten aller benötigten Spieler kein entsprechendes Merkmal. Ohne Vereinsspiel
  zählen separate Einsätze nur bei positiver Meldung für jeden benötigten Spieler.
  Unbeobachtete Wettbewerbe können die wirkliche Wochenbelastung erhöhen.
- Benotete Minuten von Abwehr, Mittelfeld und Sturm separat vergleichen, mit den
  Minuten der Ersatzkräfte gewichten. Eine Ersatzkraft mit wenigen Minuten kann
  ein untypisches Spiel gehabt haben. Das ist ein Hinweis auf Kaderbreite,
  keine objektive Messung gleichwertiger Alternativen. Wechselzahl und Verlust
  an historischen Startanteilen werden nur bei belegter heutiger Elf gerechnet.
- `football_week.py`: Revisionen nach Prognose ignorieren, bei zurückgezogener
  Startelf, Termin-, Saison- und Rundenänderungen keine veraltete Elf übernehmen.
  Bei offenem Zwischenspiel keine Rotation über die Lücke. Für die Bedeutung
  zählen alle bekannten K.-o.-, Play-off-, Meister- und Abstiegsrundentermine
  der Woche vor/nach dem Ziel, zeitgewichtet. Keine Aussage, dass ein
  rechnerischer Meister schont oder dass die Champions League wichtiger ist.
  Eine ligaübergreifende, revisionssichere Tabelle mit allen Regeln fehlt.

## Reproduktion

Im App-Verzeichnis mit den bestehenden Archiven:
`python -B -m scripts.football_week_report --squad`. Datenbanken nur lesend;
kein Modell- oder API-Scan. Das Skript passt ausschließlich auf dem Trainingsblock
an und vergleicht aus den gespeicherten Prognosen auf denselben Begegnungen.
Für einen neuen, vorab festgelegten Prüfblock `--window START SPLIT END` (jeweils
UTC mit Uhrzeit), frühester neuer Prüfbeginn 27.12.2026 00:00 UTC. Kein
automatisches Deployment. Ein bloß besserer Punktschätzer genügt nicht.
Empfang der Startelf erst kurz vor Anstoß ist keine Evidenz für die Nachtprognose.

## Kontrolllauf und Entscheidung

Beobachtungsbestand: regulär gespeicherte 1X2-Prognosen aus
`football_form_comparison.db` zur Version
`challenge-engine:legacy-form-strength-joint-calibration-v1` und native
`base_fixture`- und `appearance`-Belege aus `context_models.db`, jeweils
an die damalige Empfangszeit gebunden. Kein rückwirkendes Einlesen heutiger Kader.
Mehrfache Spiel-IDs pro Zeitabschnitt, ungeklärte Ergebnisse und Konflikte
ausgeschlossen. Training 27.11.–11.12. UTC; spätere Prüfung 12.–25.12. UTC.
Der 1X2-Spitzenwert ist der wahrscheinlichste Ausgang aus Heimsieg/Remis/Auswärtssieg,
nicht zwingend der öffentlich gezeigte Haupttipp aus sämtlichen Märkten.

1.404 Zeilen vor Ende gespeichert; 420 bis zum Stichtag noch nicht
abgerechnet, 25 Revisionszeilen und 2 Konflikte ausgeschlossen.
571 Trainingsfälle. 386 Prüffälle in 39 Wettbewerben an 13 Spieltagen (UTC).
Kein neuer unabhängiger Test gegenüber dem ersten Spielwochen-Versuch.

| Kennzahl | Produktion | Mit Kader | Differenz neu minus alt, 95 % |
|---|---:|---:|---:|
| Treffer | 205/386 (53,1 %) | 203/386 (52,6 %) | −2 Treffer |
| Brier (Summe 1X2) | 0,593926 | 0,595268 | +0,001342 [−0,001013; +0,003697] |
| Log-Loss | 0,993878 | 0,995956 | +0,002077 [−0,001327; +0,005481] |

Kleinere Verluste sind besser. Paarweise Normalintervalle nach UTC-Spieltag
gruppiert, bei 13 Tagen nur näherungsweise. Deskriptive Wilson-95%-Intervalle
der Trefferquoten 48,1–58,0 % und 47,6–57,5 %. Die Differenz ist kein
gesicherter Nachteil, aber auch kein Nachweis eines Vorteils.

| Unterschiede bzw. verfügbare Belege | Training (571) | Test (386) | Wilson 95 % (Testanteil) |
|---|---:|---:|---:|
| Verschiedene Startanteil-Konzentration | 108 | 103 | 22,5–31,3 % |
| Verschiedener Bewertungsabstand | 103 | 87 | 18,7–27,0 % |
| Vergleichbare unterschiedliche Belastung der Stammkräfte | 3 | 3 | 0,3–2,3 % |
| Beidseitiger Terminnachweis mit Wettbewerbswechsel | 17 | 15 | 2,4–6,3 % |
| Bestätigte Rotationsdifferenz | 0 | 0 | 0–1,0 % |
| Beidseitig bekannter nächster Termin | 0 | 0 | 0–1,0 % |
| Unterschied bei Merkmalen der Entscheidungsphase | 0 | 0 | 0–1,0 % |

104 Fälle mit Startanteilen (26,9 %, 22,8–31,6 %), einmal identisch. Bei
103 mit Kaderunterschied: alt 54/103 (52,4 %, 42,9–61,8 %), neu 52/103
(50,5 %, 41,0–59,9 %). Keine isolierte Wirkung einzelner Faktoren ablesbar.
Brier-Differenz in dieser Teilmenge +0,005225 [−0,004120; +0,014571],
Log-Loss +0,007917 [−0,005720; +0,021554]. Insbesondere sind die unbesetzten
Spalten kein Beleg, dass Rotation oder Motivation sportlich irrelevant wären.

**Entscheidung:** nicht veröffentlichen. Weder Kalibrierungs- noch
Abdeckungsanforderungen bestanden. Keine Gewichte nachoptimiert. Erst mit
neuen, regulär belegten Terminen und rechtzeitig bestätigten Aufstellungen
erneut prüfen. Die letzte Kontrolle schließt später eingegangene Revisionen
aus und berücksichtigt zusätzliche Einsatzberichte; Treffer und Verlustmaße
blieben gegenüber dem ersten Rechenlauf derselben Erweiterung identisch.

## Technische Prüfung

- Die acht gezielten Testdateien zur Spielwoche laufen vor dem längeren
  Kontext-Integrationstest. Alle bis dahin geprüften Fälle unter gate und floor
  fehlerfrei, darunter die neuen Nachweise zu Spielergruppen, Datumsrevisionen
  und Rotationen. Separater Durchlauf für die 66 Wettbewerbsschlüssel ebenfalls
  je 66 bestanden. Ruff über das Repo sowie Diffprüfung grün.
- Der erweiterte Lauf über 27 Dateien ist getrennt vom historischen Vergleich
  und keine Vollsuite. Beim Zwischenstand je 499 erfolgreiche Fälle, danach
  noch in der Offline-Prüfung der Fußball-Trainingspipeline. Nicht als
  abgeschlossen zählen.
