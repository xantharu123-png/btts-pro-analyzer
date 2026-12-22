# RisikoBet, Heimvorteil und 1X · 22.12.2026

## Prüfplan vor der Nachrechnung

Die bekannte Woche 15.–21.12. lieferte die Hypothese, nicht den Nachweis.
Zürcher Spieltage 27.11.–05.12. als erste Prüfung, 06.–14.12. als zeitlich
getrennter Vergleich; 15.–21.12. nur Diagnose. Diese Aufteilung ist
retrospektiv, kein neuer Blindtest. Pro Fenster nur bis zum Folgetag um
00:00 Uhr belegte FT, eindeutige Spiel-ID, gleiche Liga und Produktionsbasis
mit Formstärke, vor Anpfiff gespeicherte Wahrscheinlichkeiten. Offene
und verschobene Fälle nicht ersetzen. Keine Preise.

Eine Variante: weniger Gewicht auf Heimsieg (Faktor exp(−0,10)), Remis
unverändert und Auswärtssieg exp(+0,10), dann gemeinsam normieren.
1X bleibt immer 1 minus Gastchance. Keine Ligen- oder Schwellenanpassung.
Nur bei niedrigeren Brier-Fehlern für 1X2 und 1X in beiden frühen Fenstern,
im zweiten jeweils auch oberes 95-%-Ende unter null (10.000 gemeinsame
Ziehungen ganzer Spieltage), und ohne schlechteren 1X2-Log-Loss kommt
eine Änderung in Frage. Für den Einsatz müssten auch die Torverteilung
und die davon abhängigen Märkte konsistent bleiben. Die beobachteten
Haupttipps und die breitere Stichprobe aller Spiele getrennt ausweisen.

## Ergebnis: Gewichtung nicht ändern

BetBoy-VPS, `runtime_state/football_form_comparison.db`, verifizierte FT.
Aufruf im App-Verzeichnis: `python -B -m scripts.home_advantage_review runtime_state/football_form_comparison.db`.
Zürcher Datum; Ausschluss jeder Mehrfach-ID auch über Fenstergrenzen hinweg.
Beobachtete Treffer mit beschreibenden 95-%-Wilson-Intervallen. Fehler
jeweils Produktion → weniger Heimgewicht, kleiner ist besser. Die Klammern
bei den Fehlern zeigen das 95-%-Intervall der gepaarten Differenz.

| Spieltage | Heimsiege / n (95 %) · erwartet | 1X / n (95 %) · erwartet |
|---|---|---|
| 27.11.–05.12. | 162/366 (39,3–49,4 %) · 160,4 | 257/366 (65,3–74,7 %) · 246,1 |
| 06.–14.12. | 175/343 (45,7–56,3 %) · 152,9 | 251/343 (68,3–77,6 %) · 232,6 |
| 15.–21.12. | 79/188 (35,2–49,2 %) · 81,9 | 126/188 (60,0–73,3 %) · 126,2 |

| n | Brier 1X2 | Brier 1X | Log Loss |
|---|---|---|---|
| 366 | 0,61595 → 0,62098 (−0,00202 bis +0,00966) | 0,19906 → 0,20223 (+0,00067 bis +0,00482) | 1,02718 → 1,03401 (−0,00142 bis +0,01234) |
| 343 | 0,58652 → 0,59673 (+0,00620 bis +0,01754) | 0,18134 → 0,18591 (+0,00242 bis +0,00752) | 0,98403 → 0,99925 (+0,00955 bis +0,02621) |
| 188 | 0,59955 → 0,60137 (−0,00077 bis +0,00743) | 0,19896 → 0,19989 (−0,00092 bis +0,00557) | 1,00313 → 1,00489 (−0,00209 bis +0,00803) |

Die Variante verschlechterte alle drei Fehlerwerte in allen Fenstern.
Insgesamt 416/897 Heimsiege (43,1–49,6 %; 395,2 erwartet), 634/897
Heimteam ohne Niederlage (67,6–73,6 %; 605,0 erwartet). Ein pauschal
zu starker Heimvorteil ist nicht belegt. Nur neun bzw. sieben Tagesblöcke
je Zeitraum; die Intervalle sind keine Zusage für neue Spieltage.

## Welche Tipps fielen tatsächlich auf?

Quellen: `consumer_tips.db` und `forecast_evidence.db`, Stand 22.12.2026
ab 13:54 MEZ. Je Zeitraum `build_consumer_tip_performance_report`, Oberfläche
`wettfinder_default_inventory`, Abrechnung bis zur Ablesung. Erste belegte
Hauptkarte (`first_main_card`, eindeutige tip_id), gegenüber dem ersten
Beleg je Markt/Seite (`all_distinct_markets`). Andere 1X = 1X im Katalog
ohne Ereignisse mit 1X als Haupttipp. Keine Simulation späterer Haupttipps.
Namentlich die 80-%-Gruppe ist nach ungerundeter Chance gebildet, unabhängig
vom Zeitpunkt der UI-Änderung. Zahlen mit 95-%-Wilson-Intervall und
Summe der damaligen Modellchancen in Treffern, keine Wettumsätze.

| Spieltage | Haupttipp 1X | Andere 1X | Heim 2–4 im Katalog | Fußball-Haupttipp ≥80 % |
|---|---|---|---|---|
| 27.11.–05.12. | 13/16 (57,0–93,4 %) · 12,2 | 41/59 (57,0–79,7 %) · 41,4 | 35/83 (32,1–52,9 %) · 41,2 | 44/55 (67,6–88,4 %) · 45,6 |
| 06.–14.12. | 9/13 (42,4–87,3 %) · 9,9 | 50/70 (60,0–80,7 %) · 49,6 | 41/76 (42,8–64,7 %) · 38,4 | 55/75 (62,4–82,0 %) · 62,4 |
| 15.–21.12. | 7/14 (26,8–73,2 %) · 10,6 | 32/44 (58,2–83,7 %) · 31,3 | 14/45 (19,5–45,7 %) · 20,1 | 34/40 (70,9–92,9 %) · 33,2 |

* 1X als Haupttipp: zuerst 22/29 (57,9–87,8 %; 22,1 erwartet), dann
  7/14. Insgesamt 29/43 (52,5–79,5 %). Abseits der 1X-Hauptkarten
  123/173 (63,9–77,3 %). Die Wochenlücke ist kein allgemeiner 1X-Fehler.
* Für 42 von 43 Hauptkarten stimmten Fixture, Anstoß, geordnete Team-IDs,
  Ergebnis und Wahrscheinlichkeit (Toleranz 0,00001) mit der strikteren
  FT-Reihe überein. Dort 16 Heimsiege statt 22,3, 13 Remis und 13
  Auswärtssiege. Brier 1X 0,22103 → 0,21797, Differenz −0,00306
  (−0,00946 bis +0,00480). In der deutschen 3. Liga zuerst 3/4,
  dann 0/3, insgesamt 3/7 (15,8–75,0 %; 5,6 erwartet). Zu wenig für
  eine Ligaregel. In der letzten Woche bei allen sieben verlorenen 1X
  höchstens ein Heimtor, sechsmal mindestens zwei Gästetore.
* Heim 2–4: 90/204 (37,5–51,0 %; 99,7 erwartet), zwei weitere im
  mittleren Zeitraum offen. In diesem Zeitraum unterschätzte das Modell
  den Bereich sogar. Keine pauschale Abwertung. Auf der Teilmenge mit
  genauer FT-Zuordnung 192 Spiele: 33-mal null, 65-mal ein, 87-mal 2–4
  und siebenmal mindestens fünf Heimtore. Keine Schlussfolgerung aus
  Torzahlen nach Spielende zur Auswahl vor Spielbeginn.
* Fußball ≥80 %: 133/170 (78,2 %; 71,4–83,8 %; 141,2 erwartet).
  Hervorhebung bleibt ein Hinweis auf die Schätzung, keine Treffergarantie.
* Die bestehende NHL-Prüfung ist aktiv. Eigene 06:00-Zürich-Fenster,
  sieben Spieltage, nur echte erste Vorab-Hauptkarten. Nach Tag 2 in beiden
  Gruppen dieselben 4/8 (21,5–78,5 %). Ohne abweichende Auswahl noch kein
  Zusatznutzen von Angriff und Abwehr messbar. Nicht mit den 897
  Fußballspielen zusammenfassen, kein neuer Timer.

## RisikoBet: gespeicherte Endstände statt Warteschlange

Beim Nachtlauf am 22.12. brauchte der Schritt `riskobet_results` 309,533 s.
Die bisherige Grenze von 40 Spielen je Sport betraf auch Archivtreffer.
Dadurch blieben aktuelle Fälle hinter älteren offenen Spielen liegen.
Die Wochenbilanz enthielt erst 38 terminale Bewertungen bei 553 Szenarien
in abrechenbaren Stufen. RESEARCH ist keine abrechenbare Stufe.

* Pro Sport bis zu 500 Ereignisse für den lokalen Abgleich (Fußball,
  Tennis, E-Sport). Unveränderte Obergrenze von 40 externen Fußballspielen,
  nur für Restfälle, keine neuen Abrufe außerhalb des regulären Laufs.
* Ein RisikoBet-Lauf wird innerhalb derselben SQLite-Lesetransaktion nur
  einmal vollständig geprüft; pro Run bleibt nur die belegte Abschlusszeit.
  Bei neuem Lesen oder Schreiben kein Wiederverwenden der früheren Prüfung.
  Beim Buchen bleiben Sperre, Vertragsprüfung, neueste Vorabversion und
  Eindeutigkeit der terminalen Abrechnung erhalten.
* Fußball nur bei genau einem geprüften FT aus dem regulären API-Football-
  Ergebnisweg in form_pairs. Zusätzlich alle passenden hashgeprüften
  forecast_rows und -runs (max. 128 Zeilen), Spiel-ID, genaue Startzeit,
  Heim-/Gast-IDs in richtiger Reihenfolge und eingefrorene Teamnamen.
  Ohne Beleg, bei anderer Startzeit oder Mehrdeutigkeit kein lokaler
  Abschluss. Keine Umdeutung von Verlängerung oder Elfmeterschießen.
  Protokolliert werden die ursprüngliche Beobachtungszeit und die Quelle.
* Produktionsprobe im Lesemodus: Abgrenzung Anpfiff vor 22.12. 00:00
  Zürich. Die rohe Zeilenzählung (824 offene Fußball-Versionen) ist
  nicht die Abrechnungseinheit: 816 fällige Kandidaten aus 416 Spielen
  nach Versionsprüfung. 316 Spiele ergeben 618 Entscheidungen nach
  Originalvertrag, davon 383 aus der Woche 15.–21.12. (110 Treffer,
  273 Fehlschläge; 28,7 %, Wilson 24,4–33,4 %). Gegenüber 385
  historischen Zuordnungen zwei weniger; die automatische Regel akzeptiert
  keine uneindeutige Archivbindung. 198 Kandidaten verbleiben außerhalb
  der lokalen Fußballzuordnung. Sportübergreifend zusätzlich 96 mehrdeutige
  Verläufe getrennt gehalten. Keine Buchung während der Probe.
  Der optimierte Leser benötigte für die Versionsprüfung 63,2 s,
  mit identischer Zahl fälliger Kandidaten (1.091) und identischen
  Ergebniszählungen zur Einzelprüfung. Kein Laufzeitvergleich mit
  einem vollständigen Nachtlauf einschließlich Buchungen.
* Nach dem regulären Nachtlauf ab 23.12. 03:35 MEZ:
  `riskobet_results`, Laufzeit, tatsächliche neue Terminalzeilen mit
  Herkunft `:FT:form_pairs`, offene Fälle und Quellenfehler kontrollieren.
  Das ist der erste Produktionsnachweis; keine Garantie aus Testdaten.
