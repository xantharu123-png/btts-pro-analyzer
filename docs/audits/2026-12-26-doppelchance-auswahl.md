# Doppelchance statt bisherigem Haupttipp?

**Ergebnis vom 26.12.2026: kein Wechsel.** Die separate Auswahl trifft auf exakt
denselben 104 Spielen 73-mal, die bisherige auch. Die 1X-Seite ist interessant,
aber für sich nicht stabil genug. Die Mindestquote bleibt unverändert.

## Welche Auswahl wurde getestet?

- 27.11.–25.12.2026 (Anstoß Europe/Zurich, Ergebnisse bis 25.12. 23:59:59,999999).
  Die sieben richtigen Tipps vom 26.12. haben die Hypothese angeregt und zählen
  nicht mit. Der Rückblick auf bereits untersuchte Tage ist kein neuer Blindtest.
- Vergleich innerhalb einer Liga (`same_competition`), eindeutiges Spiel,
  Produktionsversion `challenge-engine:legacy-form-strength-joint-calibration-v1`.
  Der eindeutige Favorit muss mit und ohne Form gegenüber den beiden anderen
  1X2-Ausgängen vorne liegen. Dann 1X für den Heimfavoriten bzw. X2 für den
  Gastfavoriten bei mindestens 70 % aktiver Doppelchance. 1X = 1 − P(Gastsieg),
  X2 = 1 − P(Heimsieg). Kein 12 als Ersatz, kein Quoteneinfluss auf Modell oder Rang.
- Maßstab: auf identischen Spielen mehr Treffer als die archivierten Haupttipps,
  mit stabiler Richtung in früheren/späteren Tagen und über die Vergleichsquellen.
  Keine nachträgliche Optimierung von Schwellen. Keine Renditeaussage.
- Primär zählt der erste **gerenderte** Haupttipp samt zugehörigem Inventar.
  Kontrolle: erste automatisierte Standardseite des Tageslaufs (kein Sichtungsbeleg).
  Verglichen wird nur, wenn genau dieselbe Doppelchance in genau diesem Katalog
  lag, vor Anpfiff modelliert, gleiche Teams, Uhrzeit und Modellrevision. Ein
  Eintrag im Katalog belegt weder das Aufklappen noch eine tatsächlich platzierte Wette.

## Auf denselben Spielen

| Quelle | n | Bisher | Doppelchance | Nur DC : nur bisher | 95-%-Intervall Differenz, Prozentpunkte |
|---|---:|---:|---:|---:|---:|
| Gerenderte Haupttipps | 70 | 45 (64,3 %) | 48 (68,6 %) | 10 : 7 | −9,43 bis +15,38 |
| Automatische Seite 1 | 55 | 43 (78,2 %) | 39 (70,9 %) | 3 : 7 | −17,54 bis +3,64 |
| Erste Quelle je Spiel | 104 | 73 (70,2 %) | 73 (70,2 %) | 11 : 11 | −10,59 bis +9,65 |
| davon 1X | 60 | 39 (65,0 %) | 42 (70,0 %) | 9 : 6 | −9,62 bis +20,00 |
| davon X2 | 44 | 34 (77,3 %) | 31 (70,5 %) | 2 : 5 | −18,00 bis +5,56 |

Beide Quellen sind überlappend. Für die gemeinsame Zeile zählt der **erste Beleg
überhaupt**, erst danach wird die gleichzeitige Verfügbarkeit verlangt (49 erstmals
im Renderer, 55 in der Standardseite). Wer stattdessen den ersten *passenden*
Beleg beider Quellen nimmt, bekommt 74:74 auf 105 Spielen. Nur die 34 zusätzlichen
Standardseiten-Spiele ohne gerenderten Haupttipp: 28 bisher, 25 mit Doppelchance.

44-mal blieb derselbe Tipp. Bei 60 echten Änderungen trafen beide 42-mal.
Bei 56 standen vorher Tor-Über/Unter-Tipps oben (39:39), dreimal Ecken, einmal 12.
Alle 60 hatten eine höhere Modellchance als die Alternative. Bei 1X allein:
24 statt 21 Treffer bei 33 Wechseln. Bei X2: 18 statt 21 bei 27 Wechseln.

- 27.11.–11.12.: 30 statt 34 Treffer bei 50 Spielen. 12.–25.12.: 43 statt 39 bei 54.
- Mittlere Modellchance bisher 78,58 %, separat 74,96 %. Brier-Fehler 0,2242
  gegenüber 0,2171 (kleiner besser); in der Standardseite allein 0,1737 gegenüber
  0,2145. Das bewertet die Sicherheit **verschiedener** Tipps, keinen Modellvergleich
  auf einem festen Zielmarkt. Exakter zweiseitiger Test der unterschiedlichen
  Treffer: gesamt p = 1,00, 1X p = 0,607, X2 p = 0,453.
- Differenzintervalle: 10.000 Bootstrap-Ziehungen ganzer Zürcher Spieltage mit
  Zurücklegen, Seed 26122026, jeweils gepaarte Differenz der Trefferquoten
  (16/20/21 Tage für die drei Hauptzeilen). 73/104: Wilson 95 % 60,8–78,1 %.

## Warum die 1X-Erfolge nicht alle als erster Tipp zu sehen waren

826 Formpaare erfüllen die Modellregel. Bei 235 fehlt zum Stichtag das Ergebnis
im Formregister; sie zählen nicht als Niederlagen. Nur eines von diesen 235
hatte die passende DC in einem der geprüften Kataloge. Die Rückschau ist damit
ausgewählt und nicht auf alle Spiele übertragbar. Entschieden: 353/425 für 1X
(83,1 %, Wilson 95 % 79,2–86,3 %) und 125/166 für X2 (75,3 %, 68,2–81,2 %).

| Erste exakte 1X-Fassung im Tageslauf | n | 1X rechnerisch richtig | 95 % Wilson |
|---|---:|---:|---:|
| Markt vorhanden, Median ab 1,20, Tageskatalog | 110 | 81 | 64,7–81,0 % |
| Markt vorhanden, Median unter 1,20 | 166 | 147 | 82,8–92,5 % |
| Markt vorhanden, kein Einstiegspreis archiviert | 5 | 5 | 56,6–100 % |
| Keine passende 1X-Marktzeile | 144 | 120 | 76,4–88,5 % |

**Kein vollständiger Spielausfall:** Alle 144 hatten andere archivierte Märkte;
132 gar keine Doppelchance, zwölf eine andere. Die 1X2-Grundrechnung wird vor
der marktbezogenen Prüfung erfasst. Danach prüft der Code u. a. Liga-Validierung,
Abweichung Saison/Form, Evidenz und Kontext. Kein einzelner Grund ist für diese
144 nachträglich belegt. Der Validierungscache ersetzt alte Fassungen; die letzten
Original-Detailpakete liegen vor dem Prüfzeitraum. 48 Fälle betrafen sieben Ligen
ohne irgendeinen gleich zuordenbaren 1X-Markteintrag im untersuchten Zeitraum,
darunter die Eerste Divisie (14), Saudi Pro League (10) und Ekstraklasa (9).
Bei 41 der 144 existierte sogar am gleichen Berechnungstag ein 1X-Eintrag für
ein anderes Spiel derselben Liga. Ein pauschaler Ligaausschluss erklärt das nicht.

**Andere Sicht: erster gerenderter Haupttipp.** Die 425 teilen sich in 23-mal 1X
als Haupttipp (14 richtig), 20-mal im selben Katalog als Alternative (14 richtig),
146-mal ein anderer Haupttipp ohne passendes 1X im selben Katalog (124 rein
rechnerische Treffer) und 236-mal kein Erstbeleg im Renderer (201 theoretische
Treffer). Von den 339 rechnerischen Siegen abseits der 14 Haupttreffer waren
also nur 14 gleichzeitig als Alternative nachweisbar. Bei den 20 Alternativen
lag 19-mal eine Torwette und einmal 12 mit höherer Modellchance vorne.
Keine Sichtung einzelner Alternativen unterstellen.

Die beiden Aufteilungen sind **keine** zeitlich identische Filterkette.
Von 110 1X im Tageskatalog waren 22 beim ersten Rendern Haupttipp, 19 Alternative,
zwei nicht mehr im zugehörigen Inventar und 67 ohne Erstbeleg. Eine zuerst
unter 1,20 geführte Auswahl erschien später als Haupttipp, eine ohne erfassten
Einstiegspreis später als Alternative. Tagespreise erklären nicht jeden späteren
Stand der Quotenaktualisierung.

Ohne die Anforderung „im selben Katalog“ ergäbe die reine Modellrechnung gegen
die 261 gerenderten Haupttipps 206 statt 176 Treffer. Allein bei den 79 Spielen
mit anderem Haupttipp, fehlendem 1X im zugehörigen Katalog und früherem Median
unter 1,20 wären es 71 statt 55. Solche Unterschiede sind **kein** Nachweis für
einen Vorteil unter der geltenden Preisregel oder für höhere Rendite.

## Stärke des Favoriten und Ligen

Stärke = aktive Wahrscheinlichkeit für den **reinen Sieg** des Favoriten, nicht
für die Doppelchance. Bereiche rein beschreibend, nicht als neue Filter gewählt.

| Seite | Siegchance | Alle Modellfälle: richtig/n | Davon Median unter 1,20 | Tageskatalog | Direktvergleich bisher → DC/n |
|---|---|---:|---:|---:|---:|
| 1X | unter 50 % | 85/109 | 13 | 53 | 20→20 / 30 |
| 1X | 50 bis unter 60 % | 154/182 | 57 | 48 | 18→21 / 27 |
| 1X | ab 60 % | 114/134 | 96 | 9 | 1→1 / 3 |
| X2 | unter 50 % | 43/57 | 7 | 30 | 19→17 / 23 |
| X2 | 50 bis unter 60 % | 60/81 | 29 | 30 | 13→12 / 19 |
| X2 | ab 60 % | 22/28 | 21 | 6 | 2→2 / 2 |

Die drei zusätzlichen 1X-Treffer kommen netto aus der mittleren Gruppe.
Bei klaren Heimfavoriten bleiben nur drei direkte Vergleiche. Die größte
1X-Ligagruppe mit beiden Optionen umfasst sechs Spiele. Keine Schwellen- oder
Ligaanpassung aus diesen Untergruppen. Sinnvolle Folgeprüfung: die unveränderte
1X-Hypothese auf neuen Tagen fortführen, X2 getrennt bilanzieren.

### 47 Ligen mit entschiedenen Modellfällen, davon 33 mit direktem Vergleich

Modell = Treffer/n (95-%-Wilson-Intervall in %, gerundet). 1X-Status = im
Tageskatalog / Median unter 1,20 / keine exakte Marktzeile / ohne Einstiegspreis.
Vergleich = bisherige Treffer → alternative Treffer / n, erste Quelle je Spiel.
Strich = kein Fall. Die sehr kleinen Gruppen erlauben keine belastbare Rangliste.

| Liga | 1X Modell | 1X-Status | X2 Modell | Vergleich 1X | Vergleich X2 |
|---|---:|---:|---:|---:|---:|
| Austria 2. Liga | 6/8 (41–93) | 3 / 3 / 2 / 0 | 1/3 (6–79) | 2→2 / 2 | – |
| Austria Bundesliga | 5/6 (44–97) | 0 / 2 / 4 / 0 | 3/3 (44–100) | – | – |
| Belgium Challenger Pro League | 5/8 (31–86) | 4 / 2 / 2 / 0 | 1/1 (21–100) | 1→1 / 2 | – |
| Belgium Jupiler Pro League | 1/1 (21–100) | 0 / 1 / 0 / 0 | – | – | – |
| Bulgaria First League | 3/4 (30–95) | 2 / 2 / 0 / 0 | 1/2 (9–91) | 2→1 / 2 | 1→1 / 1 |
| Chile Primera Division | – | – | 1/1 (21–100) | – | – |
| Croatia HNL | 3/5 (23–88) | 3 / 1 / 1 / 0 | – | 2→1 / 3 | – |
| Cyprus 1. Division | 14/15 (70–99) | 4 / 10 / 1 / 0 | 5/6 (44–97) | 1→1 / 1 | – |
| Czech Republic Czech Liga | 6/9 (35–88) | 2 / 6 / 1 / 0 | 2/3 (21–94) | – | 1→1 / 1 |
| Denmark Superliga | 3/3 (44–100) | 0 / 2 / 0 / 1 | 1/2 (9–91) | – | 1→0 / 1 |
| Ecuador Liga Pro | 1/2 (9–91) | 0 / 0 / 2 / 0 | – | – | – |
| England Championship | 17/20 (64–95) | 1 / 12 / 7 / 0 | 5/6 (44–97) | – | 3→3 / 4 |
| England League One | 6/8 (41–93) | 0 / 0 / 8 / 0 | 5/5 (57–100) | – | – |
| England League Two | 9/13 (42–87) | 4 / 7 / 2 / 0 | 0/1 (0–79) | 1→1 / 2 | – |
| England Premier League | 19/22 (67–95) | 10 / 7 / 5 / 0 | 3/4 (30–95) | 0→0 / 1 | 4→3 / 4 |
| France Ligue 1 | – | – | 1/1 (21–100) | – | – |
| France Ligue 2 | 6/6 (61–100) | 2 / 2 / 2 / 0 | 1/1 (21–100) | 1→1 / 1 | 1→1 / 1 |
| Germany 2. Bundesliga | 1/2 (9–91) | 0 / 0 / 2 / 0 | – | – | – |
| Germany 3. Liga | 12/16 (51–90) | 5 / 8 / 3 / 0 | 3/6 (19–81) | 2→2 / 5 | 2→1 / 2 |
| Germany Bundesliga | 9/10 (60–98) | 3 / 4 / 3 / 0 | 0/1 (0–79) | – | – |
| Greece Super League 1 | 5/5 (57–100) | 3 / 1 / 1 / 0 | 2/3 (21–94) | – | 1→0 / 1 |
| Hungary NB I | 7/8 (53–98) | 3 / 4 / 1 / 0 | 3/3 (44–100) | 1→1 / 1 | 2→2 / 2 |
| Indonesia Liga 1 | 27/30 (74–97) | 5 / 13 / 12 / 0 | 3/5 (23–88) | 5→5 / 5 | – |
| Israel Ligat Ha'al | 10/12 (55–95) | 3 / 3 / 6 / 0 | 9/10 (60–98) | 1→1 / 2 | 2→3 / 3 |
| Italy Serie A | 9/11 (52–95) | 4 / 6 / 0 / 1 | 9/13 (42–87) | 1→1 / 1 | 4→4 / 5 |
| Italy Serie B | 20/23 (68–95) | 7 / 5 / 11 / 0 | 1/3 (6–79) | 3→3 / 4 | – |
| Mexico Liga MX | 2/3 (21–94) | 2 / 0 / 1 / 0 | – | 2→1 / 2 | – |
| Netherlands Eerste Divisie | 11/14 (52–92) | 0 / 0 / 14 / 0 | 3/3 (44–100) | – | – |
| Netherlands Eredivisie | 4/4 (51–100) | 0 / 3 / 1 / 0 | 3/6 (19–81) | – | 0→0 / 1 |
| Norway 1. Division | 2/2 (34–100) | 1 / 0 / 1 / 0 | – | 1→1 / 1 | – |
| Norway Eliteserien | 10/12 (55–95) | 5 / 5 / 2 / 0 | 3/4 (30–95) | 1→2 / 3 | 2→2 / 2 |
| Poland Ekstraklasa | 6/9 (35–88) | 0 / 0 / 9 / 0 | 1/1 (21–100) | – | – |
| Portugal Primeira Liga | 9/10 (60–98) | 6 / 4 / 0 / 0 | 8/9 (57–98) | 0→1 / 1 | 1→2 / 2 |
| Romania Liga I | 11/14 (52–92) | 5 / 5 / 4 / 0 | 4/4 (51–100) | 2→2 / 3 | 1→1 / 1 |
| Saudi Arabia Pro League | 10/10 (72–100) | 0 / 0 / 10 / 0 | 5/5 (57–100) | – | – |
| Scotland Premiership | 10/13 (50–92) | 4 / 6 / 1 / 2 | 4/5 (38–96) | 1→2 / 2 | 0→0 / 1 |
| Serbia Super Liga | 5/7 (36–92) | 0 / 5 / 2 / 0 | 3/5 (23–88) | – | 1→1 / 3 |
| Slovakia Super Liga | 2/2 (34–100) | 0 / 2 / 0 / 0 | 3/3 (44–100) | – | – |
| South Africa Premier Soccer League | 3/6 (19–81) | 1 / 1 / 4 / 0 | 3/4 (30–95) | 0→0 / 1 | 2→1 / 2 |
| South Korea K League 1 | 2/3 (21–94) | 0 / 0 / 3 / 0 | 1/2 (9–91) | – | – |
| Spain La Liga | 7/7 (65–100) | 3 / 4 / 0 / 0 | 2/2 (34–100) | 3→3 / 3 | – |
| Spain Segunda División | 16/18 (67–97) | 8 / 6 / 3 / 1 | – | 3→4 / 6 | – |
| Sweden Allsvenskan | 2/2 (34–100) | 0 / 1 / 1 / 0 | 0/1 (0–79) | – | – |
| Switzerland Super League | 3/3 (44–100) | 0 / 2 / 1 / 0 | 7/9 (45–94) | – | 2→2 / 2 |
| Turkey 1. Lig | 15/17 (66–97) | 5 / 6 / 6 / 0 | 9/11 (52–95) | 2→3 / 4 | 1→1 / 2 |
| Turkey Super Lig | 7/9 (45–94) | 1 / 4 / 4 / 0 | 2/2 (34–100) | 0→1 / 1 | 1→1 / 1 |
| Ukraine Premier League | 12/13 (67–99) | 1 / 11 / 1 / 0 | 4/7 (25–84) | 1→1 / 1 | 1→1 / 2 |

## Prüfnachweis

Nur lesender Zugriff auf die bestehenden VPS-Archive. Keine neuen Spieldaten
und keine nachträglich beschafften Preise. Stand `2e2624e`.

1. `football_form_comparison.db / form_pairs` per `_check_schema` und
   `_verify_stored_row`; je Fixture ein eindeutiges Paar. Beide Varianten vor
   Anpfiff berechnet. Die automatische Erstseite wurde kurz vor dem Speichern
   des Formpaars archiviert (bis 4,28 Sekunden); deshalb als gesonderte
   retrospektive Kontrolle auf bereits berechnete Werte, nicht als Beleg einer
   damaligen separaten Auswahl. Bei den gerenderten Paaren lag auch der
   Speicherzeitpunkt vor der Anzeige.
2. `consumer_tips.db` mit `read_tip_publications`: vollständige
   `wettfinder_automatic_event_leads` und `wettfinder_default_event_leads`
   jeweils nur mit passender `inventory_id` sowie unveränderter Tipp-ID.
   Tageskataloge separat aus `wettfinder_default_inventory`.
   Keine nachträgliche Interpretation anderer Seiten als Nutzeransicht.
3. `forecast_evidence.db`: exakte Paarung via `_matching_forecast_id`,
   `_forecast` und `_result`, geprüfte Ereignis-, Teilnehmer-, Anstoß-,
   Modell-, Preisregel- und Datenstandsbindung. Gleiche Doppelchance:
   exakter Markt und Seite, Betrag der Differenz zur Formpaar-Chance < 0,00001.
   DC anhand der regulären Tore; bisherige Tipps mit der jeweiligen eigenen
   Marktabrechnung, auch für Ecken. Keine offenen, verlegten oder ungültigen
   Ergebnisse als Gewinn oder Verlust gewertet.
4. Preisdiagnose: erste passende Vorabprognose je Spiel, `forecast_quotes`
   mit `kind=entry` und exakter Prognose-ID über `_quote`; Median der
   höchstens 24 Stunden alten Preise zum Entscheidungszeitpunkt. Alle 110
   passenden 1X und 66 X2 ab 1,20 decken sich mit den Tageskatalog-Einträgen.
   Keine Schlussquoten. Code: `challenge_engine.py` (Erfassung und
   Modellprüfung), `market_consensus.floor_price_status`,
   `forecast_selection.select_event_leads`, `tip_publication.py`,
   `consumer_tip_history.py` und `selection_performance.py`.

## Ergänzung 27.12. – Wo fehlen die 144 Marktbelege?

Für alle 144 existieren andere Fußball-Marktzeilen. Je Spiel wurden die
damals archivierten Märkte nach Lauf-ID, Modellversion, Modell- und
Eingangszeit, Preisregel, Anstoß und Mannschaften getrennt. Bei sechs
Spielen gab es zwei Stände. Die folgende Einordnung ist bei beiden identisch.
Für jeden Stand wurde die Schnittmenge der zulässigen Endstände der
Tormärkte mit 1X über `selection_coherence._count_masks` geprüft. Ecken
und Karten gehören nicht zum Torergebnis.

| 1X-Eintrag fehlt | Spiele | Davon rechnerisch 1X richtig |
|---|---:|---:|
| Expliziter Auswärtssieg im archivierten Modellkatalog | 22 | 20 |
| Kein Auswärtssieg als Einzelmarkt, aber alle Märkte zusammen erzwingen einen | 9 | 9 |
| 1X mit dem archivierten Katalog vereinbar | 113 | 91 |

Die 22 Auswärtssiege hatten 14,49–28,88 % Modellchance. Das sind **keine**
22 nachweislich angezeigten Auswärtstipps. Das System wählt unter den
verfügbaren Ergebnisrichtungen; ein bereits verworfener Heimsieg kann nicht
mehr als Ergebnisrichtung dienen. Insbesondere ist bei den 31 Konflikten
nicht belegt, dass die 1X-Zeile selbst alle früheren Prüfungen bestanden hat.
Bei den 113 anderen erklärt ein logischer Konflikt mit dem Endkatalog das
Fehlen nicht. Die Resultate rechtfertigen kein Übergehen eines Vetos.

**Interner Fehler:** Der Übergang von `all_candidates` zum historischen
Marktarchiv war nicht fallbezogen nachvollziehbar. Nur die nach den Filtern
verbliebenen Märkte gehen in `forecast_rows`. Die alte Absage lässt sich aus
dem Endstand nicht rekonstruieren. Ab dem ersten regulären Tageslauf nach
dem Release zeichnet BetBoy bei den untersuchten 1X-Spielen den Weg durch
Modellprüfung, Kontext, Kandidatenpool, Katalog, Ledger und Laufbeleg auf.
Fehlende Einträge erhalten im Journal `diagnostic=football_1x` mit Spiel-ID
und Stufe. `archive_unverified` ist kein Beleg einer konkreten Ablehnung.

**Parallelmessung:** Aufnahme ab 27.12.2026 00:00 Europe/Zurich, danach
rollierend 28 Tage nach Berechnungszeit. Bericht nach Veröffentlichung:
`runtime_state/football_1x_review_latest.json`. Die Diagnose betrifft den
aktuellen Lauf; die Vergleichszähler betreffen das Zeitfenster. Gültige
Einzelbelege ohne zugehörigen Katalog beweisen keine Alternative. Es zählt
der erste inventargebundene Haupttipp beider Quellen vor Spielbeginn; fehlt
dort 1X, rückt kein späterer Katalog nach. `earlier_inline` zählt vorgelagerte
Einzelbelege, `no_inventory` Fälle ganz ohne Inventar separat. `only_one_x`
und `only_lead` zählen die beiden Richtungen eines abweichenden Erfolgs.
Keine rückwirkende Veröffentlichung oder Änderung der Haupttipps.

**Wiederholungsprobe:** Auf den unveränderten Archiven des 27.11.–25.12.
reproduziert der neue Leser 585 passende Formpaare, davon 233 ohne Erstbeleg,
90 nur mit Einzelbeleg, 202 ohne gleichzeitiges 1X, 60 gewertete Paare und
keine ungültigen. 27 identische Tipps, 9 Gewinne nur für 1X, 6 nur für die
bisherige Auswahl. Gesamt 42:39 bei 60 Spielen wie oben. Methodische
Gegenprobe: Schließt man jedes Spiel mit früherem Einzelbeleg aus, bleiben
33:34 bei 46 Paaren. Keine belastbare Überlegenheit. Keine Änderung der
Quotenprüfung, des sichtbaren Modells, der Ergebniswarteschlange oder Timer.
