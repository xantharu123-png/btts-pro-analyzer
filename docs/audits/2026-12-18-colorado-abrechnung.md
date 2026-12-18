# NHL-Abrechnung und Tagesauswahl vom 17.12.2026

Prüfung am 18.12., Schweizer Spieltag (Europe/Zurich). Basis: 09c49e2,
regulärer Lauf und schreibgeschützte VPS-Archive. Keine neue Sportabfrage.
Gezählt wird pro Spiel der erste belegte grüne Haupttipp, kein Modellpool,
kein Echtgeldkonto. Alle Zeiten unten MEZ.

## Warum Colorado nicht abgerechnet wurde

Colorado Avalanche – New York Islanders (NHL 2026020548, 17.12. 03:00):
Die ursprüngliche Prognose vom 16.12. (03:43) hatte 66,35 % für Colorado.
Nach einem zwischenzeitlichen Endstand entstand am 16.12. um 09:15:31 eine
neue Prognose (65,72 %). Die erste grüne Karte ist für 12:15:48 belegt.
Der Quotenlauf speicherte die neuen Modellwerte im Katalog, aber nur
Preisbeobachtungen im Prognosearchiv. Die Karte durfte nicht an die
ältere Prognose gebunden werden. Der Endstand 5:3 war bereits um 06:15
am 17.12. gespeichert, beide Seiten korrekt als WIN/LOSS.

- Neue NHL-Berechnung: beide unveränderten Seiten vor dem Anhängen von
  Preisen übernehmen und vor Veröffentlichung mit eigener Entscheidungszeit
  speichern. Reine Preisaktualisierungen erzeugen keine Modellentscheidung.
- Altfall: nur für vollständige, versionierte Wettfinder-Hauptkarten ohne
  Modell-ID. Eigene Snapshot-ID, Seite, Anbieter, beide Teams samt Rollen,
  Modell- und Regelversion, Zeiten und genau ein früherer Identitätsbeleg
  müssen passen. Beide geprüften NHL-Endbelege müssen dieselbe Quelle,
  Startzeit und entgegengesetzte Ergebnisse haben. Fehlende oder
  widersprüchliche Nachweise bleiben offen.
- Die Auswertung kennzeichnet diese Fälle als `nhl_display_receipt`.
  Keine nachträgliche Modell-ID, kein Preis oder Ertrag, keine Änderung
  am Archiv oder an Geldbuchungen. Der ursprüngliche Modellvergleich
  bleibt getrennt.

Gegenprobe 11.–17.12.: 52 erste Eishockey-Hauptkarten, davon 25 richtig,
24 falsch, drei vorher nicht zugeordnet. Neben Colorado sind es Toronto
Maple Leafs – Anaheim Ducks (3:4, Tipp Anaheim, 2026020529) und St. Louis
Blues – Tampa Bay Lightning (2:7, Tipp Tampa Bay, 2026020530) am 14.12.
Alle sechs Endbelege stimmen im Quellenhash mit der jeweiligen letzten
NHL-Revision überein. Im schreibgeschützten Probelauf auf dem VPS
am 18.12. um 09:37 nach Zuordnung: 28/52 (53,8 %;
Wilson 95 %: 40,5–66,7 %). Am 17.12. sportübergreifend 11/14 (78,6 %;
52,4–92,4 %) statt 10 richtig, 3 falsch, 1 nicht zugeordnet. Kein
Renditenachweis.

## Warum die drei Bereiche leer blieben

- Handball: In Spanien, Deutschland, Dänemark, Frankreich und Ungarn
  meldete der reguläre Lauf für sein 36-Stunden-Fenster je 0 angesetzte
  Spiele. Keine Karte für den 17.12., auch in den am 18.12. aktualisierten
  Saisonergebnissen kein Endstand für den 17.12. Das sagt nichts über nicht
  angebundene Wettbewerbe aus.
- Doublebet: Der um 03:48:20 gespeicherte Tagesplan war leer. 69 Karten
  für den 17.12. im Nachtbestand: 65 Fußballmärkte für 15 Vereinsspiele,
  drei E-Sport-Sieger und ein Basketball-Sieger. Bei den vier Nichtfußball-
  Karten war kein passender Preis belegt. Bei 48 Fußballmärkten gab es
  archivierte Einstiegspreise; zehn Mediane lagen zwischen 1,80 und 2,20,
  darunter FC Lugano unter 1,5 Teamtore (2,03). Keine Behauptung, dass
  alle zehn Angebote gleichzeitig spielbar waren.
- Alle 121 gespeicherten Fußballprognosen für dieselben 15 Spiele meldeten
  Ausfallabdeckung `not_covered`. Nur für A-Nationalteams wäre das zulässig.
  Isolierte Gegenprobe im Speicher: Bei 14/15 Spielen und allen zehn
  Märkten im Quotenband bestanden die übrigen Kontextprüfungen im
  Tagesfenster. PSM Makassar fehlte auch der Wetterbeleg. Kein Nachweis
  dafür, dass ein bestimmter Schein andernfalls gewählt worden wäre.
- Öffentliche Tageskombis: keine ausgestellten und keine fehlerhaft
  gelesenen Scheine. Clubspiele scheiterten ebenfalls am Kontext. Alle
  übrigen Märkte waren H2H (Sieg), Basketball ohnehin im Forschungsstatus.
  Höchstens zwei Tipps derselben Marktgruppe im 3er, ohne 3er kein längerer
  Schein. Ein späterer Einzel-Ablehnungsgrund je Seitenaufruf ist nicht
  archiviert. Unabhängige 3er-Prüfung nicht geöffnet.

## Regression

Vorher fehlte die zweite Modellentscheidung mit und ohne Marktangebot.
Jetzt sind Original und Revision jeweils paarweise belegt. Derselbe
Preiszyklus ohne neue Ergebnisse erzeugt keine weitere Prognose. Für
historische Veröffentlichungen sind Sieg und Niederlage positiv getestet;
zehn Gegenproben bleiben ohne Zuordnung. 723 gezielte Tests unter
`floor` bestanden. Ein separater, erweiterter Test unter `floor`
zeigte elf Abweichungen auch mit dem unveränderten Code aus 09c49e2:
zwei zum Ausführbarkeitsflag, neun zum Preisstatus bei fehlgeschlagenem
Refresh. Betroffen: test_forecast_evidence, test_selection_performance
und test_quote_refresh_retention. Der Standardlauf dieser Tests unter
`gate` besteht. Preisverhalten und diese Tests blieben unverändert.
