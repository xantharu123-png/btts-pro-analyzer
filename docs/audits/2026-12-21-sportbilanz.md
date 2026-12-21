# Wettfinder – Sportbilanz aller Seiten · 21.12.2026

## 1. Verfügbarkeit und Anzeige

Quelle: bisherige BetBoy-Belege aus consumer_tips.db und forecast_evidence.db,
lesend auf dem VPS. Bisher speicherte der automatische Lauf den Katalog, aber
die maßgebliche Hauptkarte nur für die ersten 20 Spiele des jeweiligen Stands.
Bei Aktualisierungen konnten weitere Spiele nachrücken. Die neue getrennte
Reihe beginnt **erst ab Installation**. Keine Rückdatierung und kein
retrospektiver Maximalwert. Die bisherige Erstseiten-Reihe bleibt unverändert.

`python -B scripts/quote_free_performance_report.py pages --runtime-dir runtime_state --from-day YYYY-MM-DD --through-day YYYY-MM-DD` liest nur abgeschlossene
Zürcher Kalendertage (maximal 91, intern tageweise, keine Anbieterzugriffe).
Erste vor Spielbeginn belegte Hauptkarte je Sport und Spiel. Tages- und
Preisaktualisierungen wiederholen kein Spiel. Keine Vorschau des Folgetags,
keine Ersatzwahl bei unvergleichbarer Revision. Reguläre Prognosen für die
NHL-Nacht folgen dem bestehenden Wettfinder-Horizont. Fehlende Ergebnisse,
nicht verknüpfbare Fälle und ungültige Spiele sind keine Niederlagen.

- **offered**: reguläre Hauptkarten aller Seiten; Handball und Volleyball
  separat als Modellangebote, keine bestätigten Empfehlungen. Beim Volleyball
  zählt die erste zulässige Hauptlinie, keine Alternative aus der Schublade.
- **rendered**: vom Seitenaufbau belegte Karten, kein Nachweis, dass ein
  Nutzer sie gelesen oder gespielt hat. Getrennte Grundgesamtheiten, niemals
  addieren. Ohne Volleyball-Angebotsbeleg keine Render-Aussage (null).
- Abrechnung Handball nur mit exakter Spiel-, Prognose- und Ergebnisbindung;
  Volleyball nur zu derselben Spiel-ID, Liga, Saison, Startzeit und beiden
  Teams mit gültiger Satzfolge. Es werden keine API-Antworten archiviert.

Alte Erstseiten-Reihe am 20.12. (Zürich, Stand 21.12. 15:19 MEZ): Fußball
39/54 [59,1;82,4 %], Eishockey 4/9 [18,9;73,3 %], E-Sport 0/2 [0;65,8 %].
Insgesamt 43/65 [54,0;76,5 %]. Offen: 1 Fußball, 3 Basketball, 2 E-Sport.
Keine weiteren Sportarten mit Erstseitenbeleg. Keine belegte Seitenanzeige
für diesen Tag. Das ist keine Aussage über frühere unprotokollierte Seiten.

## 2–3. NHL: Stärke und Entscheidungszeitpunkt

`sport_page_report.nhl_report(root, start, stop, cutoff)` nutzt standardmäßig
nur wettfinder_default_event_leads (NHL H2H inklusive OT/SO), nicht die neue
Reihe. Getrennte 06:00–06:00-Fenster Schweiz, erster Start 20.12. 09:46.
A = ungerundet mindestens 60 %, B = A und positiver Angriff und positive
Abwehr auf der Tippseite. Fehlt das Originalbild, darf nur eine zum damaligen
Zeitpunkt rekonstruierte v1-Prognose mit identischer Wahrscheinlichkeit
(Toleranz 1e-9) die Stärken liefern. Sonst unbekannt. Die native NHL-Endphase
REG/OT/SO zählt nur bei bestätigter Übereinstimmung mit dem Ergebnis.
Treffer/entschieden und deskriptive Wilson-95-%-Intervalle, keine Rendite.

| Zeitraum / Reihe | Treffer | regulär / OT / SO richtig | regulär / OT / SO falsch |
|---|---|---|---|
| 23.11. 00:00 bis vor 20.12. 09:46 | 85/145 [50,5;66,3 %] | 63 / 17 / 5 | 42 / 12 / 6 |
| Davon A | 51/73 [58,6;79,2 %] | 38 / 11 / 2 | 15 / 5 / 2 |
| Davon B | 49/65 [63,7;84,2 %] | 37 / 11 / 1 | 13 / 2 / 1 |
| Neuer Prüftag 1, bis 21.12. 06:00 | 5/8 [30,6;86,3 %] | 3 / 2 / 0 | 3 / 0 / 0 |
| A und B am Prüftag 1 jeweils | 3/5 [23,1;88,2 %] | 2 / 1 / 0 | 2 / 0 / 0 |

Historisch sechs Fehler vermieden, zwei Treffer verloren. Am ersten neuen Tag
identische Gruppen. Die 7-Tage-Prüfung bleibt unabhängig und gibt keine
Sperre frei. Die gesonderte Fünferliste für die Nacht 21./22.12. ist nicht
der Nenner der Altstudie. Keine nachträgliche Auswahl nach Ergebnis.

## 4. Handball – Rolltest der Halb-Linien

VPS, fünf bestehende Saisonarchive (Studieneingaben 2026), ab 01.11. bis
einschließlich 20.12., nur reguläre Endstände. 239 Spiele, 220 mit mindestens
40 Ligaspielen und vier früheren Spielen je Team in seiner Heim-/Gastrolle.
Je Ligatag zuerst alle Modelle, erst am Folgetag dessen Ergebnisse. Pro
Linie zählt die wahrscheinlichere Richtung, auch das Gegenereignis, nie beide;
bei exakt 50 % keine Auswahl. „Heim +5,5“ ist also die **untersuchte Linie**,
nicht die Behauptung, immer Heim +5,5 gespielt zu haben. Keine realen Quoten.
Letzte Spalte: Treffer/n · Prozent / Wilson-Untergrenze / Obergrenze (95 %).

| Linie | ES | DE | DK | FR | HU | Gesamt |
|---|---|---|---|---|---|---|
| Gesamt 56,5 | 32/44 | 40/56 | 46/54 | 34/40 | 21/26 | 173/220 · 78,6/72,8/83,5 |
| Gesamt 60,5 | 24/44 | 30/56 | 41/54 | 26/40 | 18/26 | 139/220 · 63,2/56,6/69,3 |
| Gesamt 64,5 | 22/43 | 40/56 | 34/54 | 24/40 | 17/26 | 137/219 · 62,6/56,0/68,7 |
| Heim +5,5 | 40/44 | 45/56 | 47/54 | 34/40 | 22/26 | 188/220 · 85,5/80,2/89,5 |
| Heim +2,5 | 37/44 | 40/56 | 42/54 | 29/40 | 20/26 | 168/220 · 76,4/70,3/81,5 |
| Heim −2,5 | 29/44 | 36/56 | 34/54 | 26/40 | 19/26 | 144/220 · 65,5/59,0/71,4 |
| Heim −5,5 | 37/44 | 45/56 | 42/54 | 32/40 | 19/26 | 175/220 · 79,5/73,7/84,3 |
| Heimtore 28,5 | 33/44 | 39/56 | 42/54 | 32/40 | 20/26 | 166/220 · 75,5/69,4/80,7 |
| Heimtore 30,5 | 25/44 | 31/56 | 37/54 | 23/40 | 17/25 | 133/219 · 60,7/54,1/67,0 |
| Heimtore 32,5 | 32/44 | 39/56 | 31/54 | 26/40 | 18/26 | 146/220 · 66,4/59,9/72,3 |
| Gasttore 28,5 | 27/44 | 32/56 | 40/54 | 29/40 | 20/26 | 148/220 · 67,3/60,8/73,1 |
| Gasttore 30,5 | 20/44 | 39/56 | 29/54 | 27/40 | 15/26 | 130/220 · 59,1/52,5/65,4 |
| Gasttore 32,5 | 32/44 | 37/56 | 36/54 | 23/40 | 18/26 | 146/220 · 66,4/59,9/72,3 |

Bei der Linie Heim +5,5 war der Brier-Fehler in allen fünf Ligen niedriger
als bei der bisherigen Ligahäufigkeit (Verbesserung 0,0120–0,0175).
Kein unabhängiger Nachweis: überlappende Märkte, 26–56 Fälle und 5–7 Wochen
je Liga, Mindestumfang je Liga 60 Spiele und sechs Wochen. Weder neue
Handball-Tipps noch Anpassung an das beste Ergebnis. Reproduktion lokal:
`python -B -m handball_line_study --directory runtime_state --as-of 2026-12-21T14:04:00+00:00`
nur mit dem damaligen unveränderten Quellenstand.

## 5. Datenzugang

- NBA: Die Protokolle vom 18.–21.12. zeigen viermal HTTP 403 der
  NBA-Saisondatei, am 20./21.12. außerdem abgelaufene Tageszeitstempel.
  Nach 401/403 der Saisonquelle nutzt der reguläre vierte Platz statt
  dieser Quelle einen noch nicht abgefragten US-Ostküsten-Tag mit offenen
  Vorabbelegen über [Ball Exclusives](https://ballexclusives.com/data/api/).
  Keine Wiederholung bei gesperrtem Tagesanbieter. Nur gültige frische
  Finalmeldungen mit passender ID, UTC-Startzeit und beiden Teamkennungen
  innerhalb des bestehenden 72-h-Fensters. Kein Nachladen alter Lücken.
- Volleyball: Der reguläre Lauf stoppte beim ersten Saisonaufruf. Die letzte
  Tarifprüfung wies für beide bekannten Konten Free aus. Optionaler eigener
  Umgebungswert API_VOLLEYBALL_KEY vor bisherigem Konto, nie automatischer
  Kontenwechsel. Getrennte Meldungen für Kontingent, Zugang und Tarif;
  sechs Ligastände einschließlich nicht abgefragter Ligen. Die beim neuen
  regulären Lauf tatsächlich empfangenen Daten entscheiden, nicht die Tests.
