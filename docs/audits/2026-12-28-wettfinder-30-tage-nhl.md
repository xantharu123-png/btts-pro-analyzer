# 30 abgeschlossene Kalendertage und NHL-Modellvergleich

28.12.2026, Belegschnitt 10:01:59 Europe/Zurich, Produktionsbasis df7ba7e (#246).
Zeitraum für Fußball, Volleyball und Handball: **28.11.–27.12.2026** nach Start
in Zürich, einschließlich spielfreier Tage. Die NHL-Prüfung weiter unten
verwendet bewusst frühere Tage. Nur lokale Belege auf dem VPS (isolierter
Netzwerkraum, SQLite mode=ro, kein Abruf, keine Sicherung, keine Änderung).
Trefferintervalle: 95 % Wilson, deskriptiv. Wiederkehrende Teams, gemeinsame
Spieltage und die Auswahl auffälliger Märkte schränken die Aussage ein.

## Fußball – was lag wirklich vorn?

Quelle: consumer_tip_performance.build_consumer_tip_performance_report,
consumer_tips.db und forecast_evidence.db, wettfinder_default_event_leads,
first_visible_cards. Erste belegte Hauptkarte je Partie auf der Standardseite,
keine mehrfachen Zählungen späterer Stände, kein Nachweis einer persönlich
gespielten Wette. Sechs disjunkte Fünftagesfenster wegen der Obergrenze des
Lesers. 160 + 167 + 133 + 97 + 150 + 52 = 759 verschiedene Partien, 29 Tage
mit Hauptkarten. 541 Treffer, 210 Fehler, acht offen. Frühe Hälfte bis und
mit 12.12., späte Hälfte ab 13.12. Alle Einzelmärkte mit mindestens 20
Entscheidungen; kleinere Serien separat, kein Filter in der App.

| Haupttipp | Früher | Später | Gesamt | Treffer % [95 %] | Ø Modell % |
|---|---:|---:|---:|---:|---:|
| Alle | 336/458 | 205/293 | 541/751 | 72,0 [68,7–75,1] | 74,63 |
| Modell ≥80 %, alle Märkte | 77/102 | 57/70 | 134/172 | 77,9 [71,1–83,5] | 83,06 |
| Gast unter 1,5 | 31/37 | 17/23 | 48/60 | 80,0 [68,2–88,2] | 71,80 |
| Heim unter 1,5 | 15/20 | 11/14 | 26/34 | 76,5 [60,0–87,6] | 69,64 |
| Heim unter 2,5 | 67/90 | 48/63 | 115/153 | 75,2 [67,8–81,3] | 77,98 |
| Gast oder Remis X2 | 11/17 | 9/10 | 20/27 | 74,1 [55,3–86,8] | 73,77 |
| Heim über 0,5 | 52/69 | 27/38 | 79/107 | 73,8 [64,8–81,2] | 77,70 |
| Gesamt unter 4,5 | 13/16 | 10/16 | 23/32 | 71,9 [54,6–84,4] | 79,52 |
| Gast unter 2,5 | 34/47 | 6/10 | 40/57 | 70,2 [57,3–80,5] | 80,12 |
| Heim oder Remis 1X | 18/25 | 13/20 | 31/45 | 68,9 [54,3–80,5] | 75,56 |
| Gast über 0,5 | 24/37 | 14/23 | 38/60 | 63,3 [50,7–74,4] | 74,81 |
| Kleinere Serie: kein Remis 12 | 7/7 | 7/7 | 14/14 | 100 [78,5–100] | 77,13 |

Nicht auf denselben Teams: Dass die engere Gastlinie häufiger traf,
ist kein Vergleich zweier Tipps auf dieselbe Partie. Gast über 0,5 fiel in
beiden Zeiträumen auf knapp 61–65 %. Heim unter 2,5 hatte die größte Basis
und kaum Unterschiede zwischen den Hälften. Keine nachträgliche Umstellung.

Separates Allseiten-Protokoll ab 21.12.: 58/75 = 77,3 % [66,7–85,3],
zwei offen. 66 der 77 Ereignisse überschneiden sich mit der Standardseite.
Nicht addieren. Preise der 759 ersten Karten: 705 veraltet, 40 fehlen, 14 frisch.
Nur 13 mit frischem Preis ≥1,20 und nutzbarer Abrechnung, zusammen −2,24
Einheiten bei je einer Einheit (hypothetisch). Kein frischer Renditenachweis
für die 14-mal erfolgreiche Doppelchance 12.

### RisikoBet separat

Arema FC gegen Persita, 28.12., außerhalb des Fensters: Belege in riskobet.db
für Außenseiter mindestens ein Tor 72,2824 % und Doppelchance 48,0466 %,
beide SHADOW. In riskobet_candidates.py 25–80 % und konkreter Faktor,
danach Reihenfolge nach Modellchance. riskobet_surface.py bevorzugte
andere Märkte, ließ aber einen einfachen Nachrücker zu. riskobet_ui.py gruppierte
alle Karten und zeigte die höchste Chance offen. Kein Beleg für eine angezeigte
Buchmacherquote bei Arema. Der Begriff Außenseiter bezieht sich hier auf
den Sieger, nicht darauf, dass bereits ein Tor unwahrscheinlich wäre.

Erster vorab gespeicherter Kandidat je Ereignis und Seite aus candidates
mit dem zugehörigen Snapshot und dessen settlement, Markt
underdog_team_over_0_5_90_minutes: 57/90 = 63,3 % [53,0–72,6], einer offen.
Bei Modell ab 70 % 27/39 = 69,2 % [53,6–81,4]. Verschiedene Regelstände,
keine Bilanz von Sichtkontakten, kein Öffnen des v3/v4-Vergleichs. Eine
getrennte Bezeichnung als Basismarkt ist hier sinnvoller als eine neue
quoterelative Sortierung. Keine geänderte Sortierung oder Preissperre.

## Handball

handball_display_history.build_handball_display_performance: 91 tatsächliche
erste 1X2-Anzeigen vom 04.–23.12., 64/90 = 71,1 % [61,0–79,5] bei Ø Modell
64,6 %. Valladolid–Ademar vom 11.12. nicht abgerechnet. Heim 37/55 = 67,3 %
[54,1–78,2], Gast 27/35 = 77,1 % [61,0–87,9]. Pro Land:

| Liga | Treffer | % [95 %] |
|---|---:|---:|
| Deutschland | 17/23 | 73,9 [53,5–87,5] |
| Dänemark | 17/24 | 70,8 [50,8–85,1] |
| Frankreich | 13/19 | 68,4 [46,0–84,6] |
| Spanien | 12/18 | 66,7 [43,7–83,7] |
| Ungarn | 5/6 | 83,3 [43,6–97,0] |

Separat angebotene 1X2-Hauptkarten über alle Seiten, 22.–23.12.: 23/32
= 71,9 % [54,6–84,4], nicht addieren. handball_lines.read_line_comparison:
32 entschiedene Prognosepaare (DE 9, DK 7, ES 8, FR 8, HU 0) in einer Woche,
keine offene oder verworfene Zuordnung. Jeweils **beide Richtungen** je nach
Modell, keine Liste verkaufter oder gespielter Einzelwetten. Auf der Heimlinie
+2,5 traf die gewählte Richtung 27/32 (84,4 %, [68,2–93,1]) gegenüber 24/32
bei der Referenz. Bei +5,5 ebenfalls 27/32, aber Gleichstand mit der Referenz.
Gast-Teamtore 28,5: 23/32 gegenüber 22/32; 30,5 dagegen 18/32 gegenüber 23/32.
Alle fünf Läufe 28.12. completed, jeweils null angesetzte Spiele im Lauf.

## Volleyball

volleyball_history.performance mit volleyball_offers.json, nur 22., 23.,
26. und 27.12. vorhanden. Keine rückwirkende Auffüllung. 31/39 = 79,5 %
[64,5–89,2] angebotene erste Auswahl bei Ø Modell 79,9 %. Davon 25/30 =
83,3 % [66,4–92,7] mit Anzeigeprotokoll. Kein unabhängiger Monatstest.

| Markt | Angebot getroffen | % [95 %] | davon angezeigt, getroffen |
|---|---:|---:|---:|
| Satzhandicap +2,5 | 13/16 | 81,3 [57,0–93,4] | 7/7 |
| Satzhandicap −1,5 | 6/8 | 75,0 [40,9–92,9] | 6/8 |
| Satzhandicap −2,5 | 0/1 | 0 [0–79,3] | 0/1 |
| Matchsieg | 6/7 | 85,7 [48,7–97,4] | 6/7 |
| Mehr als 3,5 Sätze | 6/7 | 85,7 [48,7–97,4] | 6/7 |

Alle 16 positiven Handicaps stammten vom 22.12. Ohne diesen früheren
Stand trafen vom 23.–27.12. **18/23 = 78,3 % [58,1–90,3]**, sämtlich
auch mit belegter Anzeige. Heute, 28.12., beide Karten vorab angezeigt:
19:00 Lüneburg gegen Haching München, Lüneburg −2,5 Sätze (nur 3:0),
66,4 %; 19:30 Warnemünde gegen VCO Berlin, Sieg Warnemünde, 77,7 %.
Die Vorschau für den Folgetag enthält drei weitere Spiele, ohne
Gleichsetzung mit heutigen Karten.

## NHL – fünf Fragen, offline statt Änderungen am laufenden Modell

Reproduktion im Checkout: `python -m scripts.nhl_offline_review PFAD_ZU_RUNTIME_STATE`.
Eingaben: forecast_evidence.db, riskobet.db, sports_completed_history.db,
context_models.db. Kein Zugriff auf die Auswertung der laufenden NHL-Top-,
Sieben-Spieltage- oder v4-Studie. Kein Modellpfad in der App geändert.

Erste vollständige native NHL-Zwei-Seiten-Revision je Spiel, gebunden an
den geprüften Snapshot vor Spielbeginn, reguläre Saison ohne Neutralplätze.
436 eingefrorene Prognosen, davon 211 mit vor dem 20.11. 00:00 Zürich
belegtem Ergebnis im Training. 208 nach diesem Schnitt **erstellte** Prognosen
mit Entscheid vor dem 20.12. 00:00 Zürich im Test. Ergebnisrevisionen jeweils
nur bis zum zugehörigen Schnitt. Keine Vermischung mit der neuen Beobachtung.
Zwölf erst später gestartete Spiele waren bereits vor dem Schnitt berechnet
und fehlen deshalb im Test. Die Bewertung ist explorativ, nicht vorregistriert.

1. **Angriff:** unveränderte Torerwartungen aus den beiden
   60-Minuten-Wahrscheinlichkeiten zurückgerechnet. Gemeinsame
   Poisson-Korrektur für beide Teams mit ursprünglicher Log-Torrate als
   Offset, Konstante und log(Erwartung/3); L2-Strafe 5 mal Summe der
   Koeffizientenquadrate. Unveränderte Chance auf Sieg bei Remis nach
   60 Minuten. Favoriten im Training 699 Tore statt 706,0, später 690
   statt 705,9. Bei Favoriten ab 60 % wechselte das Vorzeichen: im
   Training 343 statt 336,2 (93 Spiele), später 339 statt 358,1 (98 Spiele).
   In der späteren Gruppe 63/98 Siege = 64,3 % [54,4–73,1] gegenüber
   65,18 erwarteten Siegen. Weder ein fixer Abschlag noch ein neuer Filter
   folgt daraus.
2. **Torhüter:** bestätigter Starter je Seite, Fangquote aus bis zu fünf
   aufeinanderfolgenden belegten Spielberichten, individuelle Eiszeit
   über 72 Stunden. Kein Ersatztorhüter als Starter geraten. Am ersten
   Modellzeitpunkt 0/211 und 0/208 vollständige Paare; unmittelbar vor
   Spielbeginn 0 bzw. 16/208 (7,7 % [4,8–12,1]). Deshalb kein Fit
   (mindestens 40 Trainingspaare). Separater Verfügbarkeitscheck bis
   28.12. 10:01 Uhr über alle 90 nicht neutralen Saisonspiele mit
   Starterbericht: 50 mit zwei Starter-IDs, davon 29 mit vollständigen
   Paarwerten. Nur Abdeckung, keine Auswertung der laufenden Studie.
3. **Belastung:** eigene und gegnerische Spiele am Vortag (Eastern)
   und Anzahl der Anspiele im 72-Stunden-Fenster, alternativ auch Wechsel
   des nominellen Heimteambereichs und absoluter UTC-Versatz der beiden
   Spielorte am selben Zeitpunkt (keine echten Reisen oder Schlafdaten).
   Fünf bekannte frühere Spiele je Team, 203 vollständige Trainingsspiele.
4. **Märkte:** fest vorgegebene Richtungen auf allen 208 selben Spielen.
   Kein Tor in OT oder Shootout wird als Team- oder Gesamttor zugerechnet.
   Die Rolle stammt aus dem ursprünglichen Siegermodell. Keine Aussage,
   dass jeder Markt angeboten oder höher als 1,20 bepreist wurde.

| Fixe Frage | Treffer | % [95 %] | Erwartete Treffer |
|---|---:|---:|---:|
| Favorit siegt inkl. OT/SO | 115/208 | 55,3 [48,5–61,9] | 125,1 |
| Außenseiter +1,5 | 140/208 | 67,3 [60,7–73,3] | 132,7 |
| Außenseiter mindestens 2 Tore | 166/208 | 79,8 [73,8–84,7] | 156,5 |
| Insgesamt höchstens 6 Tore | 125/208 | 60,1 [53,3–66,5] | 122,0 |

5. **Kalibrierung und Treffer:** gleicher Test, gleiche Partien. Brier
   (kleiner ist besser) für Sieg; Differenz Basis minus Alternative, 95 %
   Perzentilintervall aus 4.000 gepaarten Ziehungen ganzer Spieltage
   (Eastern). Kein Intervall für einen Vorteil schließt null aus.

| Modell | Richtige Sieger [95 % in %] | Brier | Änderung [95 %] |
|---|---:|---:|---:|
| Basis | 115/208 [48,5–61,9] | 0,24102 | – |
| Torerwartung korrigiert | 116/208 [49,0–62,4] | 0,24026 | +0,00076 [−0,00257; +0,00391] |
| zusätzlich Belastung | 110/208 [46,1–59,6] | 0,24163 | −0,00061 [−0,00510; +0,00379] |
| zusätzlich Belastung und Ortswechsel | 109/208 [45,6–59,1] | 0,24037 | +0,00065 [−0,00462; +0,00592] |

**Preise separat:** nhl_market_review.report, Stand 28.12., 14 erfasste,
sieben abgerechnete Spiele. Nicht die 208 alten Spiele und nicht der
neue Profiltest. Erstes passendes Vorabpaket je Linie, beide Marktmediane
und beide Einzelpreise bei demselben Anbieter mindestens 1,20; feste
niedrigste gemeinsame Anbieter-ID. Hypothetischer Nettoertrag pro gleicher
Einheit, nicht erzielte Echtgeldgewinne.

| Auswahl | Vergleichbare Treffer [95 % in %] | ROI | Sieg-ROI im gleichen Paket |
|---|---:|---:|---:|
| Außenseiter +1,5 | 7/7 [64,6–100] | +52,4 % | −49,0 % |
| Außenseiter ≥2 Tore | 4/4 [51,0–100] | +23,0 % | −59,8 % |
| Gesamt unter 6,5 | 6/6 [61,0–100] | +64,7 % | −40,5 % |

Bei Teamtoren waren drei weitere Treffer unter der Preisgrenze und
zählen nicht zur Rendite. Keine Addition über dieselben Spiele. Für
die neuen Varianten existiert im historischen Testfenster kein solches
Quotenarchiv. Die wenigen jüngeren Preispaare belegen keine stabile
Rendite; der bestehende [Profilvergleich](2026-12-28-nhl-aussenseiter.md)
läuft unverändert.

**Folgerung:** Kein Wechsel des Produktionsmodells. Wichtigste weitere
Prüfung: Beim späteren, regulären Zeitpunkt mit bestätigten Torhütern
immer die dann verfügbaren Merkmale mit der Basischance zum gleichen
Zeitpunkt paaren. Nie die frühe Karte um nachträgliche Starter ergänzen.
Die gesonderten Prüfverträge bleiben unverändert.

## Nachprüfung der fünf Aufgaben – 28.12.2026

Auf der ersten Standardseite ist die Serie 14/14 bei **12** echt. 12 heißt:
kein Remis nach 90 Minuten. Es heißt nicht, dass jedes beliebige Spiel mit
dieser Wette funktioniert. Bei Gast unter 1,5 dürfen höchstens ein, beim
Gegenereignis mindestens zwei Gästetore fallen.

`python -m scripts.market_followup PFAD_ZU_RUNTIME_STATE 2026-11-28 2026-12-27 --as-of 2026-12-28T09:01:59+00:00`
liest nur die vorhandenen Quellen. Vier-Tage-Blöcke wegen der Leselimits.
Erster Haupttipp und erste Angebote je genauem Markt aus dem regulären
Wettfinder. Andere Karten sind keine nachgewiesenen Sichtkontakte.

| Markt | Treffer im gesamten Katalog [95 %] | Modell erwartete | frischer Preis (entschieden) |
|---|---:|---:|---:|
| 12 | 71/94 = 75,5 % [66,0–83,1] | 71,30 | 0 |
| Gast unter 1,5 | 213/324 = 65,7 % [60,4–70,7] | 212,16 | 14 |

Bei Gast unter 1,5 vier weitere Angebote ohne verwertbare Entscheidung.
Damit sind beide Märkte im breiteren Katalog insgesamt fast genau so oft
eingetroffen wie geschätzt. Die Trefferquote der ersten Auswahl allein
überschätzt, was eine Ausweitung auf weitere Spiele liefern würde.

Für den Austauschtest müssen beide Auswahlen entschieden sein. Der andere
Haupttipp muss über seine exakte forecast_id im selben Inventar nachweisbar
sein. Ereignis, Modell, Regelversion, Modellzeit und Datenstichtag müssen
übereinstimmen. Weder Quoten noch spätere Revisionen wählen den Ersatz aus.

| Alternative statt eines anderen Haupttipps | Alternative [95 %] | Bisher [95 %] | Nur Alternative / nur bisher |
|---|---:|---:|---:|
| 12 | 51/70 = 72,9 % [61,5–81,9] | 55/70 = 78,6 % [67,6–86,6] | 7 / 11 |
| Gast unter 1,5 | 105/167 = 62,9 % [55,3–69,8] | 109/167 = 65,3 % [57,8–72,1] | 31 / 35 |

Jeweils vier Treffer weniger, kein Beweis einer stabilen Unterlegenheit
(zweiseitiger exakter McNemar-Test auf den ungleichen Paaren p=0,481 bzw.
0,712). Die Gruppen dürfen sich überschneiden; die Differenzen nicht
addieren. Keine neue Rangregel. Im angrenzenden Fenster 20.–27.11. waren
unter den Haupttipps 5/5 entschiedene 12 richtig [56,6–100 %], eine offen,
Gast unter 1,5 6/7 [48,7–97,4 %]. Breiter Katalog dort 17/18 [74,2–99,0 %]
bzw. 39/67 [46,3–69,3 %]. Rückblick, kein unabhängiger Zukunftstest.

- **Volleyball:** Auswahl beibehalten. Bericht trennt Angebot und tatsächliche
  Anzeige nach Satzhandicap mit Vorzeichen, Satzanzahl und Sieg. Für die
  aktuelle Regel den Beginn 23.12. wählen.
- **Handball:** bestehende Vorabpaare in allen fünf Ligen getrennt abrufen,
  einschließlich Referenz, Brier und Wochenabdeckung. Die Schwelle (60
  entschiedene Spiele und sechs Wochen pro Liga) bleibt unverändert.
- **NHL:** seit Einführung getrennte Paare je Markt und für das am 28.12.
  gestartete Außenseiterprofil. Noch kein abgerechnetes Profilpaar.
  Die vorangehenden sieben Treffer sind keine neue Profilbilanz.
- **RisikoBet:** separate Abschnitte für Risiko-Szenarien und Basismärkte,
  jeweils eigene Sortierung nach der gewählten Einstellung und eigene Seiten.
  Einfache Märkte wie ein Tor, ein Satz oder eine Map belegen keinen
  hervorgehobenen Risikoplatz. Sie bleiben zugänglich. Erst Eignung,
  Kohärenz, Preisregel und Obergrenze je Spiel, dann Darstellung. Die
  Wahrscheinlichkeiten, historischen Belege und Abrechnungsregeln bleiben
  unverändert. Der generische Satz beim 0,5-Tormarkt wird bei der Ausgabe
  durch die zum Modellwert gehörende Gegenchance ersetzt.
