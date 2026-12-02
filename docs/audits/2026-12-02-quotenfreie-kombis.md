# Quotenfreie Qualitätsprüfung für neue Tageskombis

## Vorab-Regel

Die Quote ist kein Eingang dieser Qualitätsprüfung. Verglichen werden alte,
vor Anpfiff gespeicherte Modellwahrscheinlichkeiten mit den zu einem festen
Stichtag bereits belegten Endständen. Eine Gruppe ist Sport, genauer Markt,
Modellversion und 10-Prozentpunkte-Bereich. Pro Gruppe zählt jedes Spiel
höchstens einmal; widersprüchliche Mehrfachwerte werden nicht zusammengelegt.
Mindestens 25 entschiedene unterschiedliche Spiele sind erforderlich.
Eine Gruppe ist nachweislich zu optimistisch, wenn selbst die obere
95%-Wilson-Grenze der Trefferquote unter dem Mittel der Modellschätzungen
liegt. Zu wenig Daten gelten nicht als Bestätigung. Ohne Nachweis bleibt
die einzelne Prognose sichtbar, sie wäre aber kein Bein für einen neu
empfohlenen Schein nach dieser Qualitätsregel.

Die historische Prüfung vergleicht nur dieselben echten, unveränderten
App-Kombis. Die neue Variante lässt einen Schein aus, wenn eines seiner
Beine nicht qualifiziert ist. Eine nachträglich zusammengestellte bessere
Kombination wird nicht als echtes Ergebnis behauptet. Die Größenregel
(3er zuerst, kein schwächeres Bein bei längeren Vorschlägen) bleibt unverändert.

Training: 08.–24.11.2026, nur vor dem 25.11. bekannte Belege. Späterer
Vergleich: 25.11.–01.12.2026. Freigabe erst bei mindestens 20 Vergleichstagen
mit vollständig entschiedenen Originalscheinen und mindestens 20 vollständig
entschiedenen Scheinen, mindestens der Hälfte der bisherigen Angebotstage,
mindestens fünf Prozentpunkten mehr komplett richtigen Scheinen und nicht
weniger tatsächlich komplett richtigen Scheinen insgesamt. Das sind notwendige
Prüfschritte, kein Renditebeleg. Offene oder ungültige Scheine bleiben separat.

Metriken: komplett richtige Scheine und Ein-Fehltipp-Scheine (alle übrigen
Beine nachweislich richtig), sowohl Anzahl als auch mit geeignetem Nenner;
Angebotstage separat. Keine Modelle oder Schwellen aus einem schlechten Tag
nachstellen. Kein neuer Anbieterabruf.

## Ergebnis und Entscheidung

Training: 1.937 kausal verknüpfte entschiedene veröffentlichte Auswahlen;
178 Gruppen, von denen 24 überhaupt 25 unterschiedliche Spiele erreichten.
Sieben spätere Vergleichstage, 18 entschiedene Originalscheine: 7 ganz
richtig (38,9 %), 4 mit genau einem Fehltipp, 7 mit mehreren. Die neue
Regel hätte an allen sieben Tagen alle Scheine ausgeblendet (18-mal
mindestens ein Bein ohne genügend passende Belege). Keine Freigabe.
Der Bericht und der abgesicherte Auswahlpfad können ausgeliefert werden,
aber es wird kein aktiver Filter und keine Änderung der laufenden
Tagesauswahl daraus abgeleitet. Ein späteres positives Holdout-Artefakt
ist Voraussetzung, keine automatische Schwellenänderung.

## Wettfinder-Standardübersicht, 18.11.–01.12.2026

Nur erster belegter Haupttipp je Spiel; 233/308 Treffer (75,6 %;
95%-Wilson 70,6–80,1 %), 5 offen. Fälle ohne archivierten Haupttipp
werden nicht rekonstruiert. Die Aufschlüsselung zeigt Trefferquote, Nenner,
offene und nicht zuordenbare Fälle sowie beschreibende Wilson-Intervalle.

| Sport | Treffer / entschieden | 95%-Wilson |
|---|---:|---:|
| Fussball | 224/288 (77,8 %) | 72,6–82,2 % |
| Eishockey | 7/12 (58,3 %) | 32,0–80,7 % |
| E-Sport | 1/6 (16,7 %) | 3,0–56,4 % |
| Tennis | 1/1 | 20,7–100 % |
| Basketball | 0/1 | 0–79,3 % |

Für Fussball-Wettarten mit mindestens 15 Ergebnissen: Team-Ecken 17/20,
Teamtore 153/197, Doppelchance 31/41, Gesamttore 19/26. Die Intervalle
überschneiden sich; daraus folgt kein belastbarer Vorteil einer Wettart.
Keine verifizierte Liga erreichte 15 entschiedene Haupttipps. Beispiele
mit kleinem n: Israels Ligat Ha'al 7/7, England League One 7/8,
Serie A und Segunda División je 2/5. Nicht belegte Ligen bleiben unbekannt.
CS2 ist weder eine Liga noch der Nenner aller E-Sport-Prognosen.

Am 01.12. meldeten beide gespeicherten Berichte bei den fünf eingerichteten
Handballligen 0 angesetzte Spiele im Suchfenster; kein Handball-Quotenlauf
hatte etwas nachzuholen. Das ist keine Aussage über andere Ligen.
Fünf NHL-Modellauswahlen waren ab 30.11. sichtbar, Start 01:00–03:30 Uhr
Schweizer Zeit, Modellchancen 51,9–64,2 %. Daher nicht in «Ab 70 %»;
danach liefen die Spiele bereits. 1/5 traf.

Die Methoden und beide Berichtstypen stehen unter
`scripts/quote_free_performance_report.py --help`; keine Anzeige einer
vermeintlichen Rendite oder privaten Wettscheinbilanz.
