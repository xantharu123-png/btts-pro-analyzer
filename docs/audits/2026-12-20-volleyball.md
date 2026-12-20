# Volleyball: Satzmodell und Spielkontext · 20.12.2026

Ausgangsdaten: lokales, vor diesem Release angelegtes API-SPORTS-Archiv
`output/volleyball-20261220` (18 Liga-Saisons, Männer in IT/PL/TR/FR/DE/CH).
Zeitlich rollende Prüfung: nur abgeschlossene Spiele der 365 Tage **vor**
dem jeweiligen Zürcher Spieltag. 2022/23 dient dem Anlauf, 2023/24
der Erkundung, 2024/25 dem späteren Vergleich. Keine historischen Preise
in der Stichprobe. Die Ergebnisse messen Treffer, keine Rendite.

## Satzhandicaps des vorab bestimmten Modellfavoriten

Pro Spiel der mit dem Vorabmodell bestimmte Favorit, alle Linien auf
dieselbe Seite orientiert. Nicht der nach Angebotsfilter angezeigte
Hauptmarkt. Keine Quoten als Eingang. Mittelwert der Modellwerte,
beobachtete Treffer und deskriptives 95-%-Wilson-Intervall für den Anteil:

| Saison | Handicap | Modell | Treffer | Anteil [95 %] |
|---|---|---:|---:|---:|
| 23/24 | +2,5 | 94,9 % | 927/996 | 93,1 % [91,3;94,5] |
| 23/24 | +1,5 | 85,9 % | 818/996 | 82,1 % [79,6;84,4] |
| 23/24 | −1,5 | 57,3 % | 593/996 | 59,5 % [56,5;62,5] |
| 23/24 | −2,5 | 30,5 % | 344/996 | 34,5 % [31,6;37,5] |
| 24/25 | +2,5 | 94,7 % | 938/1011 | 92,8 % [91,0;94,2] |
| 24/25 | +1,5 | 85,3 % | 852/1011 | 84,3 % [81,9;86,4] |
| 24/25 | −1,5 | 56,2 % | 628/1011 | 62,1 % [59,1;65,1] |
| 24/25 | −2,5 | 29,7 % | 357/1011 | 35,3 % [32,4;38,3] |

+2,5 verlangt nur einen Satz. Ohne Marktpreise war das bei allen 31 Spielen
des technischen Beispiels der wahrscheinlichste Ausgang. Bei −1,5 wird die
Häufigkeit klarer Siege in beiden Jahren unterschätzt. Die zeitlich spätere
Saison ist damit verbraucht: keine Anpassung an diese Ergebnisse. Die
Abhängigkeit der Sätze innerhalb einer Partie bleibt eine offene Modellfrage.

## Wie viel verrät die Spielphase?

Nachträgliche Aufschlüsselung der vorher berechneten Favoriten, keine
unabhängige Bestätigung eines neu geschätzten Kontexteffektes.
Satzhandicap +1,5 bedeutet mindestens zwei Sätze, nicht mindestens
einen; −1,5 verlangt 3:0 oder 3:1. Jeweils Treffer/n, Anteil und
95-%-Wilson-Intervall (deskriptiv; Teams treten mehrfach auf).

| Saison | Feld week | +1,5 | −1,5 |
|---|---|---|---|
| 23/24 | Nummer | 660/795 · 83,0 % [80,3;85,5] | 489/795 · 61,5 % [58,1;64,8] |
| 23/24 | K.o./Platzierung | 110/135 · 81,5 % [74,1;87,1] | 73/135 · 54,1 % [45,7;62,3] |
| 23/24 | Sonstige/fehlt | 48/66 · 72,7 % [61,0;82,0] | 31/66 · 47,0 % [35,4;58,8] |
| 24/25 | Nummer | 678/801 · 84,6 % [82,0;87,0] | 503/801 · 62,8 % [59,4;66,1] |
| 24/25 | K.o./Platzierung | 108/135 · 80,0 % [72,5;85,9] | 72/135 · 53,3 % [44,9;61,5] |
| 24/25 | Sonstige/fehlt | 66/75 · 88,0 % [78,7;93,6] | 53/75 · 70,7 % [59,6;79,8] |

K.o./Platzierung = Viertel-, Halbfinals, Finals, Achtelfinals und explizite
Platzierungsspiele 3/5/7. Die bloße Rundennummer beweist keine Wettbewerbslage.
2024/25 erwartete das unveränderte Modell für −1,5 bereits 56,6 % in nummerierten
Runden und 50,1 % in der K.o.-/Platzierungsgruppe. Daher keine pauschale Zusatzstrafe.

„Angstgegner“ als prüfbare Frage: Mindestens zwei vorherige Ligaduelle binnen
365 Tagen, alle vom heutigen Modellfavoriten verloren. 2023/24 gewann er das
nächste Spiel trotzdem 18/25 Mal (72,0 % [52,4;85,7], Erwartung 65,6 %),
2024/25 27/40 Mal (67,5 % [52,0;79,9], Erwartung 64,2 %). Keine Evidenz
für einen blinden Abschlag. Es zählt nur die tatsächlich erfasste Bilanz.

## Heimfaktor: gleiche Prognose, Heimterm bei der Auswertung auf null gesetzt

Gleiche Teams und gleiche Modellgewichte; kein zweites Training. Heimseite
wird vorab fixiert (nicht der jeweilige Favorit). Brier-Fehler, kleiner ist
besser; Δ = mit minus ohne Heimfaktor. Näherungsweise 95-%-Intervalle aus
gepaarten Tagesgruppen (Zürich), keine Korrektur für Mehrfachvergleiche.
Die Testtage überlappen bei der Trainingshistorie.

| Saison (Spiele/Tage) | Heimmarkt | Mit | Ohne | Δ [95 %] |
|---|---|---:|---:|---|
| 23/24 (996/161) | Sieg | 0,18013 | 0,18331 | −0,00318 [−0,00741; +0,00106] |
| 23/24 | −1,5 | 0,18689 | 0,19387 | −0,00698 [−0,01045; −0,00351] |
| 23/24 | +1,5 | 0,15769 | 0,15660 | +0,00109 [−0,00291; +0,00509] |
| 24/25 (1011/186) | Sieg | 0,17067 | 0,17383 | −0,00316 [−0,00725; +0,00093] |
| 24/25 | −1,5 | 0,17685 | 0,18520 | −0,00835 [−0,01216; −0,00453] |
| 24/25 | +1,5 | 0,16421 | 0,16207 | +0,00214 [−0,00184; +0,00612] |

Der Heimterm hilft in diesem Vergleich besonders beim klaren Heimsieg.
Der Vergleich ist keine Freigabe für unterschiedliche, widersprüchliche
Modelle je Handicap. Alle Märkte stammen aus derselben Satzverteilung.

## Reproduktion

3.255 plausible, eindeutige Endstände von 3.346 Einträgen. Für die
2.007 vorab berechneten Fälle wurden mit dem Produktivcode je zehn
Wahrscheinlichkeiten abgeglichen: größte absolute Abweichung 3,34 × 10⁻¹⁶.
Daten und lokaler Prüfhelfer `verify_betboy.py`: `C:/Projekt/BetBoy/output/volleyball-20261220/`.
Anbieterkatalog: [API-SPORTS Volleyball](https://api-sports.io/sports/volleyball).
Dort ist keine vollständige Verletzungsliste für diese sechs Ligen belegt.

## Spielbedeutung: Fakten vor dem Spiel

Beispiel deutsche Fußball-Bundesliga: nur für den regulären 18er-Spielplan
derselben Liga und Saison. Die App wertet die erfassten Ergebnisse aus,
nicht die amtliche Tabelle nach eventuellen Punktabzügen. Je Team gilt:
`Punkte = 3 × Siege + Remis`, `Maximum = Punkte + 3 × (34 − gespielte Partien)`.
Jede nicht erfasste Partie zählt für den Verfolger als möglicher Sieg.
Nur ein Vorsprung über **alle 17 Maxima** entscheidet den Titel. Punktgleichheit
reicht nicht. Regeln: [DFL-Spielordnung § 2](https://media.dfl.de/sites/2/2025/06/Spielordnung-SpOL-2025-05-29-Stand.pdf#page=3).
Kontrolle der Rechenfunktion gegen einen getrennten Punktezähler:
1.500 synthetische Matrizen (Seed 20261220), davon 742 mit feststehendem
Meister und 30 mit einer noch erreichbaren Punktgleichheit an der Grenze,
keine Abweichung. Das ist ein Funktionstest, keine Trefferbilanz.

Andere Formate nutzen ihre belegte Phase, Paarung und ggf. weitere Termine,
nicht die Bundesliga-Regel. Eine Tabellenposition allein belegt weder
Rotation noch Motivation. Kein neuer Eingriff in bestehende Modellwerte.

## Technische Abnahme

Die sechs möglichen Endstände liefern 16 Marktseiten (Sieg und erster Satz,
±1,5 und ±2,5 Sätze, 3,5 und 4,5 Gesamtsätze). Unabhängige Kontrolle aller
32 Folgen von fünf binären Satzergebnissen, gestoppt beim dritten Sieg,
bei 11 Satzchancen einschließlich 0 und 1: alle 176 Ergebnisse stimmen
auf 10⁻¹² überein. Weitere 15.984 Vergleiche von Linien und Endständen
bestanden. Das Modell schätzt eine gemeinsame Satzchance, keinen separaten
Effekt des verkürzten fünften Satzes.

Simulierter Tageslauf 22.02.2025 03:35 Zürich: Endstände ab Laufzeit
entfernt, vorhandene Ligaarchive als lokale Antworten. Die 21 erwarteten
Partien von heute und 10 von morgen waren eindeutig. Ein zweiter Test mit
synthetischen, gleichzeitig angebotenen Satz- und Punkthandicaps entfernte
jeweils nur das +1,5-Satz-Angebot der Heimseite zum Preis 1,19. Sämtliche
Modellwerte blieben identisch. Am Folgetag 00:01 wurde die alte Tagesdatei
verworfen; noch zehn nicht gestartete Spiele machen sie nicht neu.
Das ist keine Messung der heutigen Anbieterabdeckung.

## Wettfinder und Grenzen

Die UI erhielt in der Archivprobe 248 Zeilen aus den 31 Spielen; jede
Zeile hatte einen eigenen Schlüssel. 29 eingangs mehrheitliche Seiten
entfielen beim simulierten Preistest. Kein Wechsel auf das Gegenereignis.
Alle 31 Partien verschwanden bei Beginn. „Bester je Wettart“ zeigte
beim ersten Spiel vier Marktgruppen statt acht Einzelzeilen.
Der lokale Browser zeigte die Archivpartien bei 1440×940 und 390×844.
Die rechte Spalte und der Wettanbieter waren nicht Teil dieser Probe.
Keine Buchung, kein 15K, keine Übernahme in Doublebet und keine fingierte
historische Bilanz. Ein fehlender Marktpreis ist kein bestätigtes Angebot.

Beim nächsten regulären Wettfinder-Dienst den Bericht `volleyball`
und die Tagesdatei zusammen prüfen. Ohne Zugriff auf neue Spieldaten
ist der aktuelle Abostatus nicht bestätigt. Bei mehr als 55 Minuten
Laufzeit der bestehenden Schritte entfällt dieser Zusatzschritt.
Maximal 18 reservierte Anfragen, davon höchstens sechs für optionale
Preise, keine zusätzliche Timer-Einheit, kein Abruf aus der Oberfläche.
