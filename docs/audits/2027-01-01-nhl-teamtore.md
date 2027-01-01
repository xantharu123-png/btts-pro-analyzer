# NHL: Teamtore im Außenseiterprofil – 01.01.2027

## Entscheidung vor Anpfiff

Der [bestehende Formfilter](2026-12-28-nhl-aussenseiter.md) bleibt unverändert:
native NHL-Hauptrunde, Modellfavorit inklusive OT/SO strikt über 50 und unter
60 %, je fünf bestätigte frühere Saisonspiele beider Teams zum Modellzeitpunkt.
Der Außenseiter gewann mindestens vier seiner fünf Spiele oder verlor sie
mit höchstens einem Tor. Das ist **keine** Serie von vier Spielen mit zwei
oder drei eigenen Toren. Ohne eindeutige Rollen oder Form kein Profil.

Im Wettfinder ergänzt Über 2,5 eigene Tore die vorhandenen Hervorhebungen
(Über 1,5 und Handicap +1,5). Es gilt nur die vom Modell vor dem Preis
gewählte Richtung: Unter wird nicht umgedreht. Jede Linie unterliegt einzeln
dem normalen Anzeigefilter und dem aktuellen Median (bekannt unter 1,20:
ausblenden). Ohne Preis ist ein Modellvergleich möglich, keine Rendite.
Kein weiterer Haupttipp, kein zweiter Eintrag derselben Linie, keine
Änderung an Kombinationen, Prognosewerten oder Empfehlungsbelegen.

## Laufender Vergleich

Gemeinsamer Start für den neuen Vergleich: Spielbeginn ab **01.01.2027
17:00 Europe/Zurich** (16:00 UTC), vor dem ersten NHL-Spiel der Nacht.
Das bisherige Profil gegen den Favoritensieg läuft für die alten Märkte
seit 28.12. weiter; Über 2,5 kommt ab dem neuen Stichtag hinzu.
Der reguläre Abrechnungspfad liefert `nhl_lines_review.underdog_totals`,
der Tagesbericht `independent.nhl.underdog_totals` und der lokale
Lesebericht `scripts.market_followup` das Feld `nhl_underdog_totals`.
Alle drei lesen dieselben vorhandenen NHL-Belege, keine zusätzliche Abfrage.

Pro Spiel zählt der erste festgeschriebene Modellstand. Die Anzeige kann
später aktualisiert werden. Das ist ein Strategievergleich, keine Zählung
persönlich gesehener Karten oder tatsächlich platzierter Wetten.
Für beide Linien gilt der Spielstand nach **60 Minuten**. Ein 3:2 nach
Verlängerung oder Penaltyschießen ist hierfür 2:2. Offene oder nicht
eindeutig zugeordnete Ergebnisse bleiben draußen.

Je Linie in `lines` (`other:over:1.5`, `other:over:2.5`):

- `hits / n`: Treffer über alle entschiedenen Modellfälle mit Profil,
  einschließlich fehlender und zu niedriger Preise.
- `priced_hits / priced`, `roi`: nur das erste passende Vorabangebot
  je Linie. Median und jeweilige Einzelquote mindestens 1,20.
- `paired_hits / paired`, `roi_paired`: beide Über-Richtungen bei
  derselben Partie im selben ersten Quotenpaket beim selben Buchmacher.
  Kein nachträglicher Wechsel auf ein späteres gemeinsames Angebot.
  Eine Siegerquote ist dafür nicht nötig. Anders als hier vergleicht
  `underdog_profile` den jeweiligen Markt mit dem Favoritensieg.

Kleinste zulässige Anbieter-ID, kein Bestpreis. Ein Einsatz je Auswahl,
Gewinn = Quote minus eins, Verlust = minus eins, Rendite = mittleres
Nettoergebnis. Ohne Preisfälle keine Rendite. Die beiden Teamtorwetten
sind ineinander enthalten und keine unabhängigen Spiele.

## Technische Gegenprobe, kein Nachweis eines Wettvorteils

Nur-Lese-Replay der vorhandenen ersten NHL-Modell- und Preisstände
(`nhl_lines_v1.db`) und revidierten Endstände (`sports_completed_history.db`),
28.12.2026 09:00 Zürich bis zum letzten Spiel des nordamerikanischen
31.12.2026. Diese Altfälle sind vom neuen Zeitfenster getrennt.
Handrechnung aus Einzeldaten und Prüfmodul stimmen überein. Die sieben
bisherigen Berichtsteile waren bei 44 fixierten und 37 entschiedenen
Partien unverändert. Deskriptive Wilson-Intervalle (95 %, ohne Korrektur
für wiederkehrende Teams oder die vorausgegangene Auswahl der Strategie):

| Profil | Treffer Modell (95 %) | Ab 1,20 | Direkt vergleichbar (95 %) | Rendite im Paar |
|---|---:|---:|---:|---:|
| Über 1,5 | 14/14 (78,5–100 %) | 8/8 | 6/6 (61,0–100 %) | +24,8 % |
| Über 2,5 | 10/12 (55,2–95,3 %) | 10/12 | 5/6 (43,6–97,0 %) | +48,8 % |

Die Richtungsprüfung ist enger als eine ungefilterte Rückrechnung auf
jedes Über. Sechs gemeinsame Fälle reichen nicht für eine Rangfolge
nach Rendite. Keine Änderung der Form- oder Preisschwellen.
