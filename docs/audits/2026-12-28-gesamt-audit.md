# BetBoy · Gesamtaudit vom 28.12.2026

**Prüfstand:** `75cf32cd717d63d9fb23f12b50805e5d9c2144a4` (#247), bei der Prüfung auf GitHub main und dem VPS identisch. **Keine Freigabe neuer Regeln.** Nur Codeprüfung, lokale Tests und Lesen vorhandener Produktionsbelege; keine Sportabfrage, kein Backup, keine Datenbankkopie, keine Änderung an Betrieb, Oberfläche, Auswahl oder Modellen.

## Urteil

Die Berechnung, ob ein Markt bei einem bestimmten Ergebnis gewonnen hat, ist in den umfangreich geprüften Fällen konsistent. **Die App setzt an mehreren Stellen zu viel Vertrauen in die Eingaben und in ihre Prozentwerte.** Die erste Standardkarte traf in 686 von 1.036 entschiedenen Partien. Das Modell ließ 730,58 erwarten. Das sind knapp 45 weniger Treffer als erwartet. Besonders auffällig: E-Sport und Live. Ein dauerhafter Gewinnvorteil ist weder für die ganze App noch für einzelne Serien belegt.

| Priorität | Befund | Konsequenz |
|---|---|---|
| 1 | 71 von 139 E-Sport-Hauptkarten wegen Terminänderung verworfen und in der Bilanz als offen geführt | Zuerst die Abrechnung sichtbar vollständig machen. Nicht einfach Ergebnisse nachtragen. |
| 1 | Live: Sehr niedrige frühe xG-Werte werden stark fortgeschrieben; der öffentliche Pfad kalkuliert keine zusätzliche Spielzeit ein. | Bestehenden Vergleich mit Liga-Niveau und Nachspielzeit zeitlich getrennt zu Ende prüfen. |
| 1 | Nur 99 von 1.036 Entscheidungen mit verwertbarer frischer Quote. Unter der 1,20-Regel kann ein interner Status fälschlich bestandene Ertragsprüfungen bestätigen. | Mindestpreis, Preisnachweis und erwarteten Gewinn strikt auseinanderhalten. |
| 2 | Zwei bereits sportlich verlorene Kombis stecken in „unvollständig“. 15 Testfehler unter der Produktivregel. | Gewinne/Verluste und Vollständigkeit getrennt zählen, beide Preisverträge testen. |
| 2 | Eishockey unter 60 %, Gast über 0,5 und Basketball schwächeln. Hohe Trefferquoten bei Handball und Volleyball beruhen auf separaten Protokollen. | Vergleich pro Spiel, Zeitpunkt und Modellversion vor jeder Änderung. Keine pauschale Sperre. |

## 1. Welche Karten tatsächlich zählen

30 vollständige Zürcher Kalendertage **28.11.–27.12.2026**, Auswertungsstichtag für die Berichtsleser 28.12., 11:26:20 MEZ. Keine heutigen Teilresultate. Je Sport und Spiel die erste dokumentierte Hauptkarte der Standardansicht (`wettfinder_default_event_leads`, nicht alle Alternativen und nicht die persönlich gespielten Wetten). 1.120 verschiedene Spiele: 1.036 entschieden, 83 ohne Entscheidung, 1 ungültig. Früh = bis 12.12. einschließlich; spät = ab 13.12.

| Sport | Treffer | Treffer % [95 %] | Ø Modell % | Früh → spät | Fehler in Prozentpunkten [95 %, Tage] |
|---|---:|---:|---:|---:|---:|
| Fußball | 541/751 | 72,0 [68,7–75,1] | 74,6 | 336/458 → 205/293 | −2,59 [−6,08; +0,93] |
| Eishockey | 98/178 | 55,1 [47,7–62,2] | 60,2 | 47/85 → 51/93 | −5,13 [−11,83; +2,16] |
| Basketball | 20/40 | 50,0 [35,2–64,8] | 60,2 | 3/9 → 17/31 | −10,17 [−26,06; +2,63] |
| E-Sport | 27/67 | 40,3 [29,4–52,3] | 58,1 | 21/50 → 6/17 | −17,83 [−29,12; −7,81] |
| **Insgesamt** | **686/1.036** | **66,2 [63,3–69,0]** | **70,5** | **407/602 → 279/434** | **−4,30 [−7,09; −1,63]** |

Negative Abweichung = weniger Treffer als die Summe der vorhergesagten Wahrscheinlichkeiten erwarten lässt. Das Tagesintervall erfasst gemeinsame Tagesbedingungen, aber nicht systematische Messlücken. Fußball und Eishockey allein sind mit einer gut passenden mittleren Chance vereinbar. E-Sport fällt auch nach Berücksichtigung der Spieltage negativ auf, allerdings nur bei den abrechenbaren Partien.

### Lernen die Prozentwerte etwas über die einzelnen Spiele?

Kontrollrechnung: Nur in der ersten Hälfte die tatsächliche Erfolgsquote ermitteln und in der zweiten Hälfte immer dieselbe Zahl vorhersagen. Dann mit BetBoys unveränderten Prognosen für **dieselben späteren Spiele** vergleichen. Brier-Fehler = Durchschnitt von (Modellchance − Ergebnis)², Ergebnis 1 oder 0. Kleiner ist besser. Hier geht es um die Chance des schon gewählten Tipps, nicht um eine andere Mannschaftswahl.

| Spätere Spiele | n früh/spät | Feste Chance aus „früh“ | Brier konstant | Brier BetBoy |
|---|---:|---:|---:|---:|
| Fußball | 458/293 | 73,36 % | 0,2113 | **0,2079** |
| Eishockey | 85/93 | 55,29 % | **0,2477** | 0,2522 |
| Basketball | 9/31 | 33,33 % | 0,2939 | **0,2582** |
| E-Sport | 50/17 | 42,00 % | **0,2329** | 0,2822 |
| Alle, eine sportübergreifende Konstante | 602/434 | 67,61 % | 0,2307 | **0,2239** |

BetBoy gewinnt den Gesamtvergleich knapp. Ein Teil kann bereits durch den Sport- und Marktmix entstehen. Das ist **kein Sieg gegen den Buchmacher**. Die frühe Basketball-Referenz beruht auf nur neun Fällen; selbst eine feste 50-%-Chance hätte später Brier 0,25, also etwas weniger Fehler als 0,2582. Ohne E-Sport bleiben 659/969 = 68,0 % [65,0–70,9] statt 71,4 % erwartet. Das Problem löst man also nicht, indem man eine Sportart entfernt.

### Welche Zahlen man den Karten glauben kann

| Modellbereich | Beobachtet | Treffer % [95 %] | Erwartet % |
|---|---:|---:|---:|
| <50 % | 3/11 | 27,3 [9,7–56,6] | 27,1 |
| 50 bis <60 % | 82/177 | 46,3 [39,1–53,7] | 54,8 |
| 60 bis <70 % | 130/212 | 61,3 [54,6–67,6] | 65,0 |
| 70 bis <80 % | 336/461 | 72,9 [68,7–76,7] | 75,4 |
| ab 80 % | 135/175 | 77,1 [70,4–82,7] | 83,1 |

Die Reihenfolge ist nützlich, aber „grün“ bedeutet nicht, dass die angezeigte Zahl stimmt. In der Fußball-Teilmenge ab 80 %: 134/172 = 77,9 % [71,1–83,5], Modell 83,06 %. Eine fixe Korrektur um fünf Punkte wäre auf derselben Stichprobe nachträglich optimiert.

## 2. Preis und Erfolgschancen

Die 1.036 Entscheidungen zerfallen in 795 veraltete Preise, 134 fehlende, 99 frische, fünf reine Resultate, zwei Terminabweichungen und einen separaten Anbieter-Zeitstatus. Die 99 frischen Belege stammen aus nur 24 Tagen, niedrigste Quote 1,23. **53/99 Treffer = 53,5 % [43,8–63,0] bei 62,74 erwarteten Treffern.** Bei einer Einheit pro Tipp ergäben sich −13,72 Einheiten, also −13,86 % [−29,94; +3,34] Tages-Bootstrap. Eishockey 70 Fälle/−7,30 Einheiten, Basketball 16/−4,18, Fußball 13/−2,24. Der Betrag ist eine hypothetische Rechnung, kein Kontostand.

Die veralteten Belege lagen bei 560/795 = 70,4 % [67,2–73,5]. Der Unterschied zur frischen Gruppe ist kein Beleg, dass alte Preise helfen: Allein 701 der 795 betreffen Fußball. Wer die Gesamttrefferquote mit einem attraktiven aktuellen Durchschnittspreis multipliziert, kombiniert unterschiedliche Stichproben.

- **Mindestquote ist kein Gewinnnachweis.** Ein binärer Markt ohne Rückzahlung braucht bei 1,20 eine Trefferwahrscheinlichkeit von 1/1,20 = 83,33 %, nur um rechnerisch auf null zu kommen. Bei echten 80 % sind es 0,8 × 1,20 − 1 = −4 %. Das sind Rechenbeispiele, keine gemessene Rendite der grünen Karten.
- **Zwei verschiedene Preisbegriffe:** `market_consensus.py:643–673` prüft den Median der zugelassenen Beobachtungen bis 24 h. Der Kommentar zu BELOW_FLOOR („kein Anbieter“) ist ungenau: Ein einzelner kann darüber liegen. `consumer_tip_history.py:135–175` hält dagegen den besten gültigen Einzelpreis fest, bevorzugt frische Punkte. `consumer_tip_performance.py:307–349` prüft Identität und Zeit gegen den Erfassungszeitpunkt. Das ist strenger als die Sichtbarkeit. Auch der beste beobachtete Preis muss beim eigenen Anbieter nicht verfügbar gewesen sein.
- **Reproduzierbarer Widerspruch:** `multi_sport_recommendations.py:1031–1078` setzt unter `floor` die Ablehnungsgründe für Value und Kelly absichtlich zurück. Die Erfolgsmeldung behauptet trotzdem bestandene Risiko-EV- und Einsatzprüfungen. Kontrollfall aus `tests/test_multi_sport_recommendations.py`: Basketball-Total 225,5, synthetisch RELEASED, bestätigte 1,20, Budget 500 → BET, erwartete Rendite −35,584 %, risikobereinigt −45,184 %, Einsatz 0. Bei 1,19 korrekt NO_BET. Bei 1,90 BET trotz risikobereinigt −13,208 %. Ein analoger Fall ist speicherbar. Die aktuelle Standardkarte nutzt ein Lesezeichen (`app.py:4949–4960`), nicht den alten Dialog bei 4917. **Kein Nachweis einer tatsächlich ausgelösten Wette oder einer solchen Meldung auf der aktuellen Standardkarte.** Korrektur: nur die bestandene Mindestpreisregel melden, den Rest neutral benennen; keine alte Quotensperre reaktivieren.

## 3. E-Sport: der größte Datenfehler

Von 139 Hauptkarten (PandaScore, `subgraph-elo-v3`) sind 27 gewonnen, 40 verloren, eine ungültig und 71 ungelöst. **Alle 71** haben im Quellarchiv eine Invalidierung mit Grund `kickoff`, erfasst frühestens zum eingefrorenen Start. Das ist nicht der Beweis für 71 sportliche Absagen. Das Protokoll enthält nur Spielkennung, Beobachtungszeit und Grund, nicht die Größe der Verschiebung.

`esports_shadow.py:195–219` vergleicht bei der Abrechnung die angekündigten Zeiten; jede Abweichung reicht. `forecast_evidence_settlement.py:368–377` schließt überholte Zuordnungen bewusst aus. Im Verbraucherbericht bleiben sie als UNRESOLVED stehen. Der sichere Ausschluss einer falschen Begegnung ist richtig, die fehlende Unterscheidung von tatsächlich offenen Spielen ist falsch. Die verbleibende Teilmenge muss nicht repräsentativ sein.

**Abhilfe:** Terminrevision als eigenen Status ausweisen, beide Zeiten samt Quelle und beobachtetem Zeitpunkt sichern. Alte Prognose nie überschreiben. Nur bei gleicher stabiler Event-ID, Besetzung, Serienformat, belegtem tatsächlichem Beginn nach der Prognose und überprüfbarem Ergebnis neu zuordnen. Testfälle: verspäteter echter Beginn, reine Planrevision, Teilnehmerwechsel, unbekannte Startzeit und nachträglich erfasster Tipp. Erst anschließend gemeinsame Kalibrierung über die Titel trainieren und später nach Titel und Anbieter-Reihenfolge prüfen. Die 27/67 rechtfertigen weder eine Umkehr der Auswahl noch eine Vermutung über das erstgenannte Team.

## 4. Live: das Rechenwerk und seine Eingangsdaten

`app.py:3176–3200` nutzt die jüngste Phase. Die führende Mannschaft wird nicht blind ausgewählt. Spielstand und Restzeit werden im Vergleich festgehalten. Gleichförmige Phasen erzeugen kein Signal, identische Marktdefinitionen wie Sieg und −0,5 werden zusammengefasst. Ab Minute 15 gelten mindestens 55 % Modellchance und mindestens fünf Prozentpunkte Zuwachs gegenüber der Referenz. Sortierung nach Zuwachs, dann Modellchance, nicht nach Preis (`live_market_comparison.py:10–33, 485–495`).

**Schwachstelle:** Die Referenz nutzt das bisherige Tempo desselben Spiels. Der zusätzliche neutrale Anteil stammt in der öffentlichen Variante ebenfalls aus diesem Tempo. Fünf ruhige Minuten können einem bereits extrem niedrigen Ausgangstempo zusätzliches Gewicht geben. Die Restzeit beträgt regulär 90 minus Spielminute, ab 45+ in der ersten Hälfte noch 45 Minuten. Eine Nachspielzeit für die zweite Hälfte und ein unabhängiges Tor-Niveau sind im separaten Vergleich vorhanden, nicht im öffentlichen Pfad (`live_market_comparison.py:302–340, 394–449`). Das betrifft die Prognose, nicht die Frage, ob ein späteres Tor bei der Abrechnung zählt.

Offline-Beispiel nach `tests/test_live_recent_phase_comparison.py`: 0:0 nach 20 Minuten, xG 0,07:0,04, in der letzten Fünfminutenphase keine zusätzliche xG-Chance. Öffentlich: kein Tor mehr **65,7 %**, Zuwachs 5,85 Punkte und damit über der Schwelle. Vergleich mit Liga-39-Niveau und Zeitreserve: derselbe Markt **24,1 %**, auch der beste Zuwachs sämtlicher Märkte nur 3,42 Punkte. Das ist ein Sensitivitätstest, keine Behauptung, dass 24,1 % richtig sind.

| Protokoll | Treffer % [95 %] | Erwartete Treffer |
|---|---:|---:|
| Älterer Live-Pfad v1 | 22/37 = 59,5 [43,5–73,7] | 27,50 |
| Phasenmodell v3 | 5/11 = 45,5 [21,3–72,0] | 7,31 |
| Beide, erste Anzeige je Spiel/Markt/Seite | 27/48 = 56,3 [42,3–69,3] | 34,81 |
| Nur erste Anzeige je Partie | 21/37 = 56,8 [40,9–71,3] | 26,79 |

Die letzte Zeile enthält 17/28 bei v1 und 4/9 bei v3. Verschiedene Versionen, keine gepaarte Studie. Quelle: `live_displayed_tips.db`, Anzeigezeit im Fenster, nach Anzeigezeit und ID geordnet, `live_tip_ledger.py:43`. Keine Auswertung der zurückgehaltenen Forschungsgruppe. Die Auswahl des größten Zuwachses unter vielen Märkten begünstigt Extremwerte. Deshalb die tatsächlich erstplatzierte Auswahl bei identischer Uhrzeit bewerten, nicht nur den Durchschnitt aller theoretisch möglichen Märkte. Treffer, Brier-Fehler **und Anzahl der Spiele mit Tipp** getrennt zählen.

## 5. Sportarten im Einzelnen

### Fußball

Die vier häufigsten Hauptmärkte sind Heim unter 2,5 (153), Heim über 0,5 (107), Gast über 0,5 (61) und Gast unter 2,5 (60). Das sind bereits 381 von 759 Hauptkarten, einschließlich offener Fälle. Die Auswahl nach höchster Modellchance bevorzugt leicht erfüllbare Bedingungen. Das ist nicht mit fehlenden Berechnungen anderer Märkte gleichzusetzen.

- Gast über 0,5: 38/60 = 63,3 % [50,7–74,4] bei 74,81 % prognostiziert. In beiden Hälften schwach (24/37 und 14/23). Gast unter 2,5 ebenfalls überschätzt (40/57 statt 80,12 % erwartet). Es sind **nicht dieselben Spiele**. Ein pauschaler Abschlag auf Gästetore kann die zweite Gruppe weiter verschlechtern. Stattdessen je identischer Partie die Verteilung 0, 1, 2 und ≥3, die Heimabwehr und die Gegnerstärke nachprüfen.
- Doppelchance 12: 14/14 als Haupttipp [78,5–100 %], aber 71/94 im breiteren Bestand. Gast unter 1,5: 48/60 als Haupttipp [68,2–88,2 %]. Auf denselben Partien, auf denen die Alternative nicht ohnehin vorn lag, hätte ein Austausch bei 12 nur 51 statt 55 von 70, bei Gast unter 1,5 nur 105 statt 109 von 167 getroffen. Keine Rechtfertigung für einen Vorrang dieser Märkte.
- Die Ligadetails und die Vergleichsauswahl stammen aus dem [vorhandenen 30-Tage-Audit](2026-12-28-wettfinder-30-tage-nhl.md), gleiche Periode, Hauptbilanz erneut ermittelt. Kein zweiter unabhängiger Erfolg. Das separate Allseitenprotokoll überschneidet sich mit diesem Bestand, daher nicht addieren.

### Eishockey und Basketball

Im Standardprotokoll sind es ausschließlich Siegerwetten. Eishockey ab 60 %: 57/87 = 65,5 % [55,1–74,7] bei 57,36 erwarteten Treffern; darunter 41/91 = 45,1 % [35,2–55,3] bei 49,77 erwartet. Bei den 37 frischen Preisen der oberen Gruppe trotzdem −3,47 Einheiten; unter 60 % bei 33 Preisen −3,83. **Die höhere Trefferquote allein macht die obere Gruppe nicht profitabel.** Diese Aufteilung bezieht sich auf alle sichtbaren Eishockey-Hauptkarten, nicht auf die gesonderte NHL-Studie.

NHL separat im [Offlinevergleich auf 208 späteren Spielen](2026-12-28-wettfinder-30-tage-nhl.md): Außenseiter erzielt mindestens zwei reguläre Tore 166/208 = 79,8 % [73,8–84,7]; +1,5 Handicap 140/208 = 67,3 % [60,7–73,3]; Favorit siegt inklusive OT/SO 115/208 = 55,3 % [48,5–61,9]. Unterschiedliche Bedingungen und Auszahlungshöhen. Das sind nachgerechnete Marktverläufe, **keine** 208 damals gezeigten Tipps mit Preisen. Vollständige Torhüterpaare zum ersten Rechenzeitpunkt: 0/208. Ein später bestätigter Starter darf nicht in eine frühere Prognose gelangen. Nachträglich verfügbare Informationen nur mit einem eigenen vor Spielbeginn fixierten zweiten Stand bewerten.

Basketball: 20/40 statt 24,07 erwarteten Siegen, vier offen. Die letzten 31 Fälle liefern keine bessere Prozentgenauigkeit als 50 % konstant. Keine belastbare Aussage über einzelne Ligen. Bei der nächsten Auswertung NBA und Euroleague, Heim-/Auswärtsseite und Entscheidung inklusive Verlängerung sauber trennen.

### Handball und Volleyball – eigene Anzeigeprotokolle

**Handball 1X2:** 91 erste Karten, davon 64/90 = 71,1 % [61,0–79,5] statt 64,6 % prognostiziert, Brier 0,1792. Früh 27/38, spät 37/52. Das Ergebnis ist stabiler als die anderer kleiner Gruppen; es gilt nicht automatisch für Handicaps und Teamtore. Dort 32 bereits dokumentierte Modellpaare in einer Woche: Deutschland 9, Dänemark 7, Spanien 8, Frankreich 8, Ungarn 0. Die vorab festgelegten 60 Entscheidungen und sechs Wochen je Liga sind nicht erreicht. Quelle: `handball_display_history.build_handball_display_performance`, Linien aus dem vorigen Bericht.

**Volleyball:** 31/39 Angebote erfolgreich, davon 25/30 = 83,3 % [66,4–92,7] mit Anzeigeprotokoll, Modell 75,8 %, Brier 0,1385. Davon sieben richtige +2,5-Satzhandicaps vom 22.12. unter der früheren Regel. **Ab 23.12.**: 18/23 = 78,3 % [58,1–90,3] bei 70,1 % prognostiziert, Brier 0,1793. Quelle: `volleyball_history.performance` mit `rendered`; nur vier Spieltage im Archiv des Fensters. Gute Momentaufnahme, keine nachgewiesene Überlegenheit und kein Grund, die frühere Favoriten-Absicherung zurückzubringen.

**Tennis, Cricket und Datenstatus:** Letzter Tennis-Tag in `forecast_rows` am 22.11., im Prüffenster keine verwertbare Serie. Der Tagesstand vom 28.12. nennt wiederverwendete Tennis-Modelldaten, hat aber keine Tenniszeile im normalen Wettfinder-Dokument. Cricket meldet dort fehlendes validiertes Modell. RisikoBet separat PARTIAL mit Teilquelle Eishockey und nicht konfiguriertem Cricket. Das beweist weder einen heutigen Provider-Ausfall noch einen konkreten HTTP-Fehler. Ein erfolgreicher Dienst ist nicht gleich vollständige Sportabdeckung.

## 6. Tageskombis, Doublebet, RisikoBet und 15K

### Tageskombis

Nur öffentlich ausgegebene Scheine, `build_public_combo_performance`, 35 Scheine an 24 Tagen. Keine innerhalb eines Scheins doppelt gezählte Partie und keine geteilte Partie zwischen Scheinen desselben Tages gefunden. `daily_accumulators.py:208–223, 276–293, 345–363` reserviert die Spiele zuerst für den Dreier; für spätere Größen werden bereits verwendete Spiele ausgeschlossen und schwächere Beine als das schwächste des Dreiers nicht nachgefüllt. Es wird **nicht** das globale Optimum aus mehreren Scheinen gemeinsam gesucht. Eine gemeinsame Quote ist kein Muss dieses öffentlichen Auswahlpfads.

| Größe | Vollständig erfasst | Davon gewonnen [95 %] |
|---|---:|---:|
| 3er | 21 von 24 | 10/21 = 47,6 % [28,3–67,6] |
| 4er | 6 von 6 | 3/6 = 50,0 % [18,8–81,2] |
| 5er | 2 von 2 | 2/2 = 100 % [34,2–100] |
| 6er | 3 von 3 | 0/3 = 0 % [0–56,1] |

Die 32 vollständig erfassten Scheine enthalten 87/115 richtige Einzeltipps (75,7 % [67,1–82,6]), aber nur 15/32 komplett richtige Scheine (46,9 % [30,9–63,6]). Acht hatten genau einen Fehler, neun mehrere. Vom Modell unter Unabhängigkeit erwartet: 13,83 erfolgreiche Scheine. Die Oberfläche trennt Durchschnitt und Gesamtchance korrekt (`daily_accumulator_surface.py:124–129`). Drei unabhängige 80-%-Tipps ergeben 0,8³ = 51,2 %; sechs nur 26,2 %. Verschiedene Spiele schließen gemeinsame Prognosefehler nicht aus.

**Bilanzproblem:** `daily_accumulator_performance.py:116–138` prüft Vollständigkeit vor einem bestätigten Verlust. Am 11. und 14.12. hatte je ein Dreier bereits einen Verlust, einen Treffer und ein offenes E-Sport-Spiel. Beide sind in der Kategorie INCOMPLETE_OR_VOID. Das ist als Vollständigkeitsbericht korrekt, als Erfolgsbilanz aller sportlich entscheidbaren Scheine unvollständig. Beim normalen „alle müssen treffen“ sind **15 von 34** gewonnen (44,1 % [28,9–60,5]), 19 verloren; nur der Dreier vom 23.12. mit zwei Treffern und einem offenen Fußballspiel bleibt unentschieden. Keine Aussage zur vertraglichen Abrechnung eines konkreten Buchmachers. Bei **35/35** Scheinen ist der gemeinsame Preis im Ausgabebeleg unbestätigt. Daraus folgt weder, dass es keinen Anbieter gab, noch eine belastbare Rendite.

**Korrektur:** zwei getrennte Felder für „sportlich entschieden“ und „alle Ergebnisse vollständig“. Bei mindestens einem gültigen Verlust kann der volle Schein nicht mehr treffen. Fehlende, ungültige oder nachträglich korrigierte Ergebnisse für die Ursachenanalyse erhalten. Für die exakte Zahl der Fehler weiter Vollständigkeit verlangen.

### Doublebet, RisikoBet und 15K

- **Doublebet:** `doublebet_performance_audit.build_doublebet_audit`, ursprüngliche Pläne: 21/44 = 47,7 % [33,8–62,1], ein weiterer offen; spätere Ausgaben 9/21 = 42,9 % [24,5–63,5], nicht addieren. Bei genau 2,00 und einer Einheit je Entscheidung wären es −2 Einheiten. Die tatsächlich gewonnenen 21 müssten bei gleichem Einsatz im Mittel 44/21 ≈ 2,095 erzielen, um null zu erreichen. Keine Behauptung über tatsächliche Auszahlung. Budgetrechnung in `daily3_math.py:88–121`: gebuchte Nettoergebnisse, offene Einsätze und Reservierungen getrennt; insgesamt maximal drei Slots und Prüfung des schlimmsten Tagesverlustes.
- **RisikoBet:** Vier protokollierte Katalogausgaben mit 107 verschiedenen Kombinationen aus Spiel, Markt und Auswahl. Bei heutiger Einteilung `riskobet_surface.py:381–401` rückwirkend: Basismärkte 12/17 = 70,6 % [46,9–86,7] statt 68,4 % erwartet; Risiko-Szenarien 41/85 = 48,2 % [37,9–58,7] statt 37,8 %, fünf ohne eindeutige Entscheidung. Mehrere Märkte können vom selben Spiel abhängen. Die Trennung der Ansichten ist sinnvoll, aber ihr langfristiger Erfolg ist nicht bewiesen. Die Einteilung nutzt neben Schlüsseln Begriffe im Text. Stabile Marktkennungen sind für neue Sprachen robuster. `riskobet_ui.py:806–812` und `tip_publication.py:215–234` protokollieren den gesamten ausgewählten Katalog, nicht den Sichtkontakt jeder einzelnen Karte.
- **15K:** `challenge_engine.py:5108–5136` berechnet bei 100 Start, 15.000 Ziel, 5 % Anteil und 2,50 Quote korrekt die verlustfreie Stufenzahl: aufrunden(log(150)/log(1,075)) = 70. Das ist ausdrücklich **keine** Wahrscheinlichkeit, das Ziel zu erreichen. Verluste, tatsächliche Preise, Rundung und der zeitliche Verlauf benötigen einen eigenen Kontoverlauf. Keine Rückrechnung aus allgemeinen Wettfinder-Treffern.

## 7. Mathematik und technische Stichproben

Die folgenden Gegenrechnungen liefen lokal ohne Netzzugriff. Sie prüfen Identitäten bzw. Konsistenz; sie belegen nicht, dass die zugrunde gelegten Chancen realistisch sind.

| Teil | Unabhängige Rechnung / Gegenprobe | Ergebnis |
|---|---|---|
| Fußball vor Anpfiff | 96 Haupt- und 95 zusätzliche Ergebnisdefinitionen × alle 361 Spielstände von 0:0 bis 18:18 mit separaten logischen Ausdrücken (inkl. Schnittmengen, ODER, Torbereiche) | 68.951 Prüfungen ohne Abweichung; keine Prüfung der Zuordnung externer Buchmachernamen damit |
| Fußball-Matrix | Heimraten 0/0,2/1,8/3/7,95 × Gastraten 0/0,7/2,3/8. Summe, Nichtnegativität; P(12) = 1−P(X), P(1X) = 1−P(2), P(X2) = 1−P(1), Gast unter 1,5 und beide treffen | 20 Matrizen, innerhalb 10⁻¹⁰ |
| Live | Aktueller Spielstand je Team 0–3, Resttorraten (0;0), (0,2;1,3), (0,85;0,65), (2,4;2,9); je Seite 0–24 weitere Tore direkt summiert gegen `final_verdict`; keine ereignisabhängigen Folgemärkte | 2.168 Marktvergleiche, größte Abweichung 1,56 × 10⁻¹⁵ |
| NHL | Raten aus regulärem Sieg/Remis zurückgewonnen, über 32×32 Endstände je Ratenpaar aufsummiert; Sieger inkl. OT nicht mit Torlinien vermischt | 498 Linien stimmen innerhalb 10⁻¹⁰. Siegerformel in `sports_prematch.py:463–472`: regulärer Sieg + Remis × bedingte OT-Chance |
| Handball | Torabstand −16 bis +16 × vier Streuungen (4/5/6,5/10), Rückrechnung aus 1X2-Normalverteilung mit Halbtorgrenzen | 132/132 innerhalb 10⁻⁸, kein Beweis einer richtigen realen Streuung |
| Volleyball | Satzchance 0,01 bis 0,99 in 0,01-Schritten, kalibrierte Satzendstände auf Sieg, Handicap und Satzanzahl zurücksummiert, kein erster Satz | 1.386 Vergleiche innerhalb 10⁻¹² |
| Tennis | Zwei Modellversionen × Best of 3/5 × fünf Aufschlagpaare, Spielertausch, Siegkomplement und Verteilungssummen | 20 Konstellationen innerhalb 10⁻⁹. Keine aktuelle Leistungsbilanz |

Bei korrelierten Märkten desselben Spiels zählen Schnittmengen aus der gemeinsamen Ergebnisverteilung, nicht das Produkt von Einzelchancen. Die Summenprüfung der Tor-Matrix deckt keine fehlerhaften Eingabedaten, Karten-, Eckball- oder zeitabhängigen Spezialregeln ab. In der Matrixzeile stehen 1, X, 2 für die jeweiligen **Wahrscheinlichkeiten** von Heim, Remis, Gast, nicht Zahlenwerte.

### Tests unter beiden Preisregeln

**Produktivregel floor:** in der gezielten Auswahl von 91 Dateien 2.568 Tests bestanden, 15 fehlgeschlagen, 32 Untertests bestanden. **Kontrolllauf gate:** alle 99 Tests in exakt den sechs betroffenen Dateien bestanden außerhalb der Windows-Hardlink-Beschränkung. Betroffene Dateien (jeweils tests/test_…py):


`market_consensus` (9), `market_probability` (1), `multi_sport_recommendations` (1), `tip_store` (1), `football_joint_calibration` (2), `challenge_market_eligibility` (1). Besonders betroffen: Anbieterbindung und Frische, Preisgrenze statt Value-Grenze, Speichern abgelehnter Preise sowie Freigabekriterien. Die alte Regel prüft andere Kontextfelder als die neue (`challenge_engine.py:4524–4544`). Das sind **nicht 15 nachgewiesene Produktfehler**. Umgekehrt beweist die grüne Teil-CI nicht, dass diese Kombinationen abgedeckt sind.

Abnahmekriterium: Die alten Vertragsfälle als solche benennen, positive und negative Gegenfälle für `floor` ergänzen. Unabhängig von beiden Regeln falsche Identität, falsche Modellversion, unzulässige Zeitstempel und missverständliche Aussagen einzeln absichern. Keine fehlgeschlagenen Tests ersatzlos entfernen. Der beim Lauf in der Windows-Sandbox blockierte Hardlink des temporären Test-Ledgers ist separat zu betrachten.

### Reichweite

Geprüft wurden Modell- und Auswahlpfade, Quotenlogik, Anzeigequellen, Buchungsarithmetik, Abrechnung, Vergleichsberichte sowie Stichproben zur Zugangstrennung. `app.py:5656–5677` bindet die Kundenidentität vor der Bereichsprüfung, `customer_access.py:32–52` unterscheidet privaten und verpflichtenden Zugang. Ohne Vorgabe und ohne Portal-Token ist privater Modus vorgesehen. Das ist keine Bestätigung einer produktiven Bezahlschranke. Nicht geprüft: reale Käufe, Portal-/Store-Endabnahme, persönliche Wettscheine, Angriffstests, jeder einzelne Datenanbieter oder vollständige Browserdurchläufe. Keine Vollsuite. Blindvergleiche bleiben geschlossen; keine neuen Bewertungen daraus.

## 8. Nächste Schritte mit messbarer Abnahme

1. **Abrechnungen und Herkunft zuerst.** Jede Karte genau einem Status zuordnen. Offene Fälle nach Dauer und Ursache trennen. Bei Kombis Vollständigkeit und bereits sichere sportliche Verluste separat prüfen. Katalog, geladene Karte und tatsächlich gespielte Wette nie gleichsetzen.
2. **Preisdiagnose korrigieren.** Den Satz über bestandene Ertragsprüfungen korrigieren. Frische real verfügbare Einzelpreise auf derselben Auswahl bei Veröffentlichung messen, getrennt nach Anbieter, Sport und Markt. Modell und Reihenfolge bleiben unabhängig vom Preis.
3. **Live und E-Sport vergleichen.** Dieselben Partien, identischer Kenntniszeitpunkt, trainieren ausschließlich mit älteren Ergebnissen. Neben Treffern und Kalibrierung den Brier-Fehler pro Partie vergleichen, bei Live auch späte Minuten und Abdeckung. Termine und Versionswechsel mitführen. Keine Schwellen nachträglich passend machen.
4. **Fußball und NHL gezielt testen.** Bei Gästen die ganze Torverteilung untersuchen. Bei Hockey reguläre Tore, Handicap und Sieg nach OT/SO wirtschaftlich nur mit gleichzeitig belegten Preisen auf denselben Spielen vergleichen. Unabhängige Versuche nach ihrem festgelegten Prüfplan abschließen.
5. **Was als Verbesserung zählt, vorab festlegen.** Für Wahrscheinlichkeiten in einer späteren, unberührten Periode niedrigeren gepaarten Brier-Fehler samt Unsicherheitsintervall verlangen. Für Wirtschaftlichkeit gesondert Rendite mit Preisdeckung, identischem Einsatz und Spieltagsintervallen. Bei vielen Liga-Markt-Vergleichen Mehrfachtests berücksichtigen. Eine Serie mit mehr leichten Tipps ist allein kein Fortschritt.

## Methoden und Nachvollziehbarkeit

Lokale Testumgebung Python aus dem Projekt; Produktion ausschließlich lesend in netzisoliertem Prozess mit schreibgeschütztem SQLite-Zugriff. Hauptauswertung: `consumer_tip_performance.build_consumer_tip_performance_report`, `consumer_tips.db` + `forecast_evidence.db` in sechs disjunkten Fünftagesfenstern. `first_visible_cards` mit `selections` über Publikations- und Tippkennung verknüpft. Nur WIN/LOSS für Treffer und Modellmittel, nur vorhandene `hypothetical_return_units` für Rendite. RisikoBet: erste Katalogzeile je Ereignis/Markt/Seite, exakt ein Settlement über Kandidat und Snapshot bis zum Stichtag. E-Sport: Abgleich über native PandaScore-Spielkennung. Keine Vermischung der Nenner und keine rückwirkend ergänzten Quoten.

Soweit angegeben, Trefferintervalle nach Wilson (95 %, deskriptiv). Für die Abweichung Ist minus Prognose und die Nettorendite: 10.000 Ziehungen ganzer belegter Spieltage mit Zurücklegen, Startwert 20261228, pro Ziehung Summe der Differenzen bzw. Nettoeinheiten geteilt durch die Zahl gezogener Fälle; Perzentile 2,5/97,5. Keine Anpassung für Mehrfachvergleiche. Zusammenhängende Tage, wiederkehrende Mannschaften und überlappende Wetten begrenzen die Aussage. Der Zeitraum und die Auswahl der Fragen sind rückblickend; auch der zeitliche Halbvergleich ist keine unabhängige künftige Saison.

<details>
<summary>Lokale Testauswahl für eine Wiederholung im isolierten Testsystem</summary>

Pro Lauf einen eigenen Prozess mit `BETBOY_TEST_PRICE_POLICY=floor` bzw. `gate` verwenden. Keine Produktionsdaten im Testsystem. Für den Kontrolllauf nur die oben genannten sechs Dateien.

```text
tests/test_calibration.py
tests/test_challenge_15k_list_cap.py
tests/test_challenge_15k_model_ui.py
tests/test_challenge_15k_ui_audit.py
tests/test_challenge_15k.py
tests/test_challenge_market_eligibility.py
tests/test_consumer_tip_performance.py
tests/test_customer_access.py
tests/test_daily_accumulator_performance.py
tests/test_daily_accumulator_prices.py
tests/test_daily_accumulator_quality.py
tests/test_daily_accumulator_receipts.py
tests/test_daily_accumulator_reliability_review.py
tests/test_daily_accumulator_reliability.py
tests/test_daily_accumulator_surface.py
tests/test_daily_accumulator_workflow.py
tests/test_daily_accumulators.py
tests/test_daily3_comparison.py
tests/test_daily3_math.py
tests/test_daily3_selection.py
tests/test_daily3_store.py
tests/test_doublebet_eishockey.py
tests/test_doublebet_laenderspiele.py
tests/test_doublebet_performance_audit.py
tests/test_esports_model_audit.py
tests/test_esports_shadow.py
tests/test_football_double_chance_audit.py
tests/test_football_double_chance_basis.py
tests/test_football_goal_market_facts.py
tests/test_football_joint_calibration.py
tests/test_football_supplemental_market_math.py
tests/test_forecast_evidence_settlement.py
tests/test_forecast_market_comparison.py
tests/test_forecast_selection.py
tests/test_handball_display_history.py
tests/test_handball_display_report.py
tests/test_handball_line_study.py
tests/test_handball_lines.py
tests/test_handball_market_review.py
tests/test_handball_model_study.py
tests/test_handball_pilot_model.py
tests/test_handball_pilot.py
tests/test_handball_publication.py
tests/test_handball_wettfinder_ui.py
tests/test_live_comparison_ledger.py
tests/test_live_football_board.py
tests/test_live_market_choice.py
tests/test_live_market_comparison.py
tests/test_live_only_ledger.py
tests/test_live_only_market_comparison.py
tests/test_live_recent_phase_comparison.py
tests/test_live_recent_phase_receipts.py
tests/test_live_recent_pressure.py
tests/test_live_tip_ledger.py
tests/test_live_tip_settlement_job.py
tests/test_live_tip_surface.py
tests/test_market_all_sports.py
tests/test_market_benchmark.py
tests/test_market_consensus.py
tests/test_market_followup.py
tests/test_market_probability.py
tests/test_multi_sport_recommendations.py
tests/test_multigoal_2_3.py
tests/test_multigoal_markets.py
tests/test_multigoal_native_349.py
tests/test_multigoal_original_compatibility.py
tests/test_multigoal_ticket_verifier.py
tests/test_n1_import.py
tests/test_native_market_partitions.py
tests/test_nhl_comparison.py
tests/test_nhl_markets.py
tests/test_nhl_offline_review.py
tests/test_nhl_reports.py
tests/test_price_floor_policy.py
tests/test_riskobet_candidates.py
tests/test_riskobet_domain.py
tests/test_riskobet_settlement_automation.py
tests/test_riskobet_settlement.py
tests/test_riskobet_surface.py
tests/test_riskobet_ui.py
tests/test_selection_performance.py
tests/test_shadow_markets.py
tests/test_team_sport_forecasts.py
tests/test_tennis_calibration_population.py
tests/test_tennis_completion_scaling.py
tests/test_tennis_model.py
tests/test_tip_store.py
tests/test_volleyball_daily.py
tests/test_volleyball_model.py
tests/test_volleyball_ui.py
tests/test_wettfinder_market_view.py
```

</details>
