# BetBoy · Nacht 22./23.12.2026 – Abrechnung und Haupttipps

Quelle: bestehende Belege auf dem VPS, Stand 23.12. nach dem regulären
09:15-Lauf (Europe/Zurich), keine Nachabfrage. Kalendertag des Starts,
erste angebotene Hauptauswahl eines Spiels über alle Seiten
(`sport_page_report`, `ALL_PAGE_LEADS`; Volleyball: `volleyball_offers.json`).
Eine tatsächlich gerenderte Karte ist eine engere Menge. Keine Wettscheine,
keine Rendite. Trefferquote nur WIN/(WIN+LOSS), Klammern: deskriptive
95-%-Wilson-Intervalle ohne Korrektur für Abhängigkeiten zwischen Spielen.
Erwartung = Summe der damals gespeicherten Modellchancen der entschiedenen Fälle.

## 22. Dezember

| Sport | Treffer / entschieden | Erwartet | 95 % | Weitere Fälle |
|---|---:|---:|---:|---|
| NHL | 1/4 | 2,43 | 4,6–69,9 % | keine |
| E-Sport | 1/3 | 1,78 | 6,1–79,2 % | 2 geänderte Startzeiten |
| Volleyball | 10/10 | 9,52 | 72,2–100 % | 6 offene Spiele in Frankreich |

* **NHL:** St. Louis (53,0 %) gewann 7:5 gegen Florida. Utah (76,2 %)
  verlor 1:5 in Vancouver, Philadelphia (50,02 %) 3:4 nach Verlängerung
  gegen Columbus, Carolina (63,6 %) 1:4 gegen Vegas. Utah und Carolina
  erfüllten auch die strengere 60-%-Regel mit besserem Angriff und besserer
  Abwehr: 0/2 (0–65,8 %). Bei beiden brachten die bewerteten Vorteile
  keinen Sieg. Aus den Endständen lässt sich kein einzelner Torhüter oder
  Ausfall als Ursache ableiten.
* **E-Sport:** MODUS (57,1 %) 1:2 gegen Kalmychata und BBL Esports (52,6 %)
  2:3 gegen Eternal Fire waren knappe Modellfavoriten. Monaspa (68,4 %)
  gewann 2:0 gegen 4Pirates. Die ursprünglichen Prognosen zu Yellow Submarine
  und Invicta wurden bei geändertem Start ungültig. Keine nachträgliche
  Zuordnung zu einem anderen Spielzeitpunkt.
* **Volleyball:** sechs türkische, zwei polnische und zwei deutsche Treffer.
  Alle 16 Erstangebote gehörten noch zur Auswahl +2,5 Sätze: Auch eine
  1:3-Niederlage genügt. Sieben der zehn entschiedenen Karten wurden
  nachweislich gerendert, 7/7 (64,6–100 %). Kein Beleg für die nachfolgende
  Favoriten-/Außenseiterregel, keinen Wechsel aus diesem Tag ableiten.

Die frühere Vergleichsreihe umfasst nur die erste Seite (anderer Umfang).
Vom 14.–20.12. traf Eishockey 29/49 (45,2–71,8 %, erwartet 29,24), davon
mit der strengeren NHL-Regel 14/21 (45,4–82,8 %, erwartet 13,79).
E-Sport 1/6 entschieden (3,0–56,4 %, erwartet 3,49) von 18 Angeboten.
Vom 7.–13.12. Eishockey 26/50 (38,5–65,2 %), E-Sport 9/16 (33,2–76,9 %)
von 49 Angeboten. Unvollständige Abrechnung, kleine Stichproben und ein
anderer Anzeigeumfang erlauben keine belastbare Modelländerung. Nicht mit
der vorab festgelegten NHL-Studie (06–06 Uhr) vermischen.

## Korrekturen und Grenzen

- 23.12. nach 09:15: 11 angebotene und gerenderte NHL-Spiele, 22
  Modellseiten, keine Endstände im lokalen Ergebnisarchiv. Die bisherige
  Abrechnung las nur den Bestand. Dessen Aktualisierung hing an zukünftigen
  Spielen. Jetzt im regulären Tages-/Quotenprozess für offene NHL-Belege
  3–72 Stunden nach Start: höchstens eine gemeinsame Ergebnisseite, 2 h
  Sperrfrist, bestehendes Tagesbudget. Nur eindeutige ID, beide Mannschaften
  samt IDs, exakter Beginn und gültiger Abschluss (REG, OT, SO). Kein
  Suchlauf. Kein Nachspielen von Prognosen. Nachweis mit echten Ergebnissen
  erst nach regulärem Lauf.
- Die erste Zeile ist keine Stärkeangabe. Grün nur bei statistisch geprüften,
  zugelassenen Hauptkarten, weder Vorschau noch reiner Modellvergleich.
  Ab 70 % hellgrün, ab 80 % kräftiger mit dunkelgrüner Prozentanzeige,
  vor Rundung. Anzeigegrenzen, keine neuen Zulassungs- oder Modellschwellen.
- E-Sport: nachweislich geänderte Paarung, Serienformat oder Startzeit
  bis zum Auswertungsstichtag aus dem Ergebnisbudget nehmen; ursprüngliche
  offene Belege separat als überholt zählen. Keine Änderung am Journal.
- Volleyball: Timeout beim französischen Spielplan und deutschem Preisabruf.
  Nur bei temporärem Verbindungsfehler/Timeout maximal ein weiterer Versuch
  pro Anfrage, zwei pro Lauf, maximal 18 Versuche inklusive Wiederholungen.
  Kein Wiederholen einer Zugriffsverweigerung. Auswahl und Satzmodell unverändert.
- NBA: datierte, schon zuvor geladene oder als zu alt erkannte Spielpläne
  im bestehenden Abrufplatz als [Datei](https://ballexclusives.com/data/api/)
  auffrischen. Keine Lockerung der Zeit- oder Identitätsprüfung. Frischere
  Dateien sind nicht garantiert.
- Tennis: SofaScore und ESPN ATP/WTA verweigern den Zugriff (HTTP 403).
  Fehlender SportStatsAPI-Ersatz wird separat in der Quelldiagnose gezählt.
  Keine Umgehung, kein Schlüssel im Projekt. Fehlende Saisonberechtigungen
  europäischer Hockeyligen ebenfalls nicht durch Modellwerte ersetzbar.

## Preisregression aus #235

Die 17 Fehler in `test_shared_quote_observations.py` unter floor wurden
reproduziert. Fünf Sportfälle betrafen dieselbe Rundungstoleranz: 1,19999999999
wurde bei der Einzelentscheidung angenommen. Auch der direkte Median ließ
diesen Wert durch. Beide vergleichen jetzt ohne Zuschlag gegen 1,20;
die unveränderte strenge Prüfung für die Veröffentlichung dient als
Gegenprobe. Keine Änderung an Modellwahrscheinlichkeiten oder Rangfolge.

Zwölf Fälle setzten die alten gate-Regeln voraus. Dieselben Fixtures
prüfen nun beide Verträge ausdrücklich: Frische gegenüber 24-Stunden-Beleg,
Preisfelder, Auffüllung der Liste und Rückhalt von Zeilen mit ungültiger
Bewertungszeit. Ein Preisbeleg ist keine ausführbare aktuelle Quote.
Die CI führt die gesamte Datei unter beiden Regeln aus statt zwei Einzeltests.
Offline: 150 Preistests je Vertrag bestanden, einschließlich 15K mit temporärem
Testledger außerhalb der Windows-Sandbox (dort Dateilink gesperrt).
