# Wochenend-Audit: 28.–29. November 2026

Ausgangsstand VPS und GitHub `fd8c15c`. Archiv- und Betriebsprüfung am 30.11. Zürich, lesend; keine neuen Anbieteraufrufe, Backups, Schwellenänderungen oder öffentlichen Tipps. Programmänderungen sind auf `codex/wochenende-audit-20261130` lokal und nicht aktiviert.

## Live: Vergleich auf späteren Spielen, nicht auf den schlechten Tipps kalibrieren

Die 22 belegten Erstanzeigen aus 15 Spielen trafen 12-mal (54,5 %, mittlere Modellchance 75,5 %); die 22 Märkte sind nicht unabhängig. Nur der erste Eintrag je Spiel: 9/15. Die alten Belege enthalten keine zusammenhängenden Statistikfenster; daraus kann die jüngste Druckvariante weder nachtrainiert noch bewertet werden.

Die lokale Studie `BETBOY_LIVE_PRESSURE_STUDY=1` nutzt nur ohnehin geholte Details eines berechtigten Live-Tabs. Sie verlangt dieselbe Spiel-ID, Seite, Anpfiff, Halbzeit, Tor-/Kartenlage und widerspruchsfreie Statistik. Vergleich: unveränderte Basisschätzung gegen dieselbe Schätzung mit 5–10 geprüften jüngsten Spielminuten, ohne Quoten. Beide rechnen alle identischen offenen Märkte, auch wenn kein öffentlicher Tipp entsteht. Es gibt keinen öffentlichen Aufrufpfad für den Kandidaten. Pro Spiel und 15-Minuten-Block zählt der erste gültige Beleg, insgesamt höchstens 5.000 Messfenster. Die öffentliche Auswahl und die bisherigen Tabellenzeilen werden nicht verändert.

Der vorhandene Live-Abrechner bewertet Studienfenster nur mit dem ohnehin verifizierten passend gebundenen Endstand; relative Märkte ohne ohnehin geholte Torfolge bleiben nicht auswertbar. Spiele ohne reguläre Ergebnisabfrage bleiben offen. Keine neuen Abrufe oder Timer. `python -m live_pressure_study --db … --capture-from … --capture-before …` meldet Abdeckung, gleiches Gewicht je Spiel, Brier/Log Loss und ein deskriptives 95-%-Intervall bei ausreichender Anzahl Spiele. Eine Änderung braucht ein vor Start datiertes, zeitlich getrenntes Prüffenster mit besserer Fehlerbewertung beider Modelle, vergleichbarer Abdeckung und einer gegen Spieltage gruppierten Unsicherheitsprüfung. Deskriptive Zahlen und Softwaretests sind keine Modell- oder Renditefreigabe.

## Wettfinder: erste Karten und Doppelchancen

Für 108 Spiele liegt im Standardarchiv ein Hauptkartenbeleg vor: 76 Treffer, 30 Verluste, 2 offene Ergebnisse. 79 weitere Spielblöcke hatten keinen belegten Haupttipp in der archivierten Ansicht (56 Fußball, 15 Eishockey, 8 E-Sport). Bei 50 lag alles unter der gerundeten 70-%-Anzeigeschwelle, 29 hatten mindestens einen Kandidaten ab 70 %. Letzteres beweist keinen Tipp auf der ersten Seite und keinen Fehler; Seite, Revision und Nutzeransicht sind rückwirkend nicht belegbar. Keine Rekonstruktion als echte Anzeige. Die neue Diagnose trennt diese Fälle ausdrücklich von Ergebnis- und Bindungslücken.

`python -m football_double_chance_audit --directory … --from-day 2026-11-28 --through-day 2026-11-29` wertet den jeweils ausgeschlossenen Ausgang je Liga nur mit derselben nativen Identität und nachgewiesenem 90-Minuten-Ergebnis aus. Im Wochenende 83 archivierte Zeilen, 82 abgeschlossen in 33 Ligen, 1 offen. 1X: 6 Auswärtssiege in 33 Spielen gegenüber 9,66 erwartet (beobachtet 18,2 %, Wilson 95 % 8,6–34,4 %). X2: 10 Heimsiege in 34 gegenüber 10,00 erwartet (29,4 %, 16,8–46,2 %). 12: 6 Remis in 15 gegenüber 3,69 erwartet (40,0 %, 19,8–64,3 %). Diese Marktintervalle sind deskriptiv, nicht über Märkte gepoolt. Größte Liga-Markt-Zelle nur vier Fälle. Keine belastbare allgemeine Signalabweichung oder Ligaänderung aus diesen Daten.

## Doublebet: Originalauswahl vor nachgerückten Tipps und verfügbarem Markt trennen

Die Erstvorschläge trafen 2/6, die drei späteren Sonntagstipps 1/3. In zeitgleichen Inventaren mit exakt derselben Laufkennung waren 1.002 andere Marktzeilen; nur drei trugen einen exakt gebundenen frischen Einzelpreis, alle außerhalb von 1,80–2,20. Ein Einzelpreis ist weder ein vollständiger Markt noch der für Doublebet gewählte Median. Deshalb kein nachweisbarer historischer Vergleich aller Alternativen. Die vorregistrierte D1-Stichprobe aus neuen Daten ab 16.11. kommt selbst mit großzügigem Preisfilter auf höchstens 25 Prognosen aus 23 Spielen statt der geforderten 100. Keine nachträgliche Bandanpassung. Wiederholbar mit `python -m doublebet_performance_audit --history-db … --forecast-db … --from-day 2026-11-28 --through-day 2026-11-29`.

## Handball: Betriebsnachweis und offener Erfolgsfall

Nachtlauf 04:00:38, Quotenläufe 00:15, 03:15, 06:15 und 09:15 erfolgreich. Einziger anstehender Modellfall Füchse Berlin–Hannover, 19:00, passende 1X2-Quote bereits um 04:00 vorhanden. Null fällige Nachholversuche ist hier korrekt; keine bestätigte Wiederbeschaffung einer tatsächlich fehlenden Quote. Bei der nächsten natürlichen Lücke im regulären Lauf Spielbindung, neuen Preisbeleg, Nachrücken unveränderter Auswahl und erhaltenen ersten historischen Preis separat prüfen.

## Technische Gegenprüfung

Je 1.338 gezielte Regressionstests unter `gate` und `floor` bestanden, je ein Skip; Ruff und Diff-Prüfung grün. Bei 1.200 erzeugten Spielständen war die öffentliche Marktberechnung exakt wie auf `fd8c15c`. Ein unabhängiger Review führte dazu, dass das Studienprotokoll Detail- und Endstands-Empfang getrennt vom Beginn der jeweiligen Anfrage speichert. Die Tests belegen den isolierten Datenweg und unveränderte Abrufe, nicht die Qualität des neuen Modells. Kein Push, kein Deployment.
