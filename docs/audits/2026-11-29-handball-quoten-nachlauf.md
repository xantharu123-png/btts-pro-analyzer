# Handball: Quotenlücken am 28./29. November 2026

Die fünf aktiven Ligen hatten laut veröffentlichten Spielplänen am Samstag 13 und am Sonntag 10 Spiele. Die Produktion hatte für alle 23 Spiele ein 1X2-Modell; drei Samstagsspiele hatten keinen vollständigen, verwendbaren 1X2-Preisbeleg, sechs weitere lagen beim Median der modellseitig gewählten Seite unter 1,20. Quelle: reguläres Dienstjournal, gespeicherte Vorhersagen und normaler API-Abrufzähler vom VPS. Alle zehn Handball-Quotenanfragen lieferten HTTP 200. Der alte Bericht legte nicht offen, ob einzelne Daten vom Anbieter fehlten oder geprüft und verworfen wurden.

## Korrektur

- Der Nachtlauf speichert je tatsächlich modelliertem Spiel einen begrenzten, versionierten Preisstatus. Es wird unterschieden zwischen fehlender Anbieterzeile, falscher Identität, Zeitstempel, Alter, fehlendem vollständigem 1X2-Markt, mehrdeutigen Daten und nachgewiesenem Preis unter 1,20. Keine Rohantworten; alte Handballstände bleiben lesbar.
- Im vorhandenen 3-Stunden-Quotenlauf werden höchstens zwei bereits modellierte Spiele mit fehlendem oder abgelaufenem Nachweis und Anwurf innerhalb der nächsten zwölf Stunden erneut geprüft. Höchstens ein nativer Spiel-ID- und ein Quotenabruf je Spiel, zusammen maximal vier Abrufe je Lauf unter den bestehenden Reserven. Der Termin und die Gegner müssen weiterhin exakt passen. Ein lokaler Minutenlimit-Abbruch vor dem ersten HTTP-Abruf zählt nicht als Versuch. Ein zu niedriger Preis wird nicht als „fehlend“ erneut angefragt. Kein neuer Timer oder Vollscan.
- Eine frische passende Quote kann eine Auswahl sichtbar machen, ändert aber weder Modellwahrscheinlichkeit noch gewählte Seite, Sortierung oder Mindestquote. Der erste historische Preisbeleg bleibt unverändert. Keine rückwirkende Neuveröffentlichung; die ersten neuen Prüffälle entstehen mit dem nächsten regulären Nachtlauf.

## Torlinien und Handicap: Offline-Prüfung, keine Freigabe

Das bestehende 1X2-Modell kann keine Gesamttore ausgeben. Die Offline-Studie vergleicht sieben vorab feste Halblinien mit der jeweiligen historischen Ligahäufigkeit. Prädiktoren werden je Spiel nur aus früheren Ligaspieltagen gebildet. Es sind feste Prüflinien, keine nachträglich unterstellten Buchmacherangebote.

Basis: 478 gespeicherte Endstände aus fünf Ligen, sichtbar im ursprünglichen Nachtbestand am 29.11. Für November lagen 116 Testspiele vor; vergleichbar mit hinreichender früherer Teambasis waren 97 (DE 24/4 Wochen; DK 23/4; ES 19/3; FR 22/3; HU 9/3). Je Liga weniger als 60 vergleichbare Spiele und weniger als sechs ISO-Wochen: kein belastbares 95-%-Intervall. Brier-Veränderungen sind je nach Linie und Liga unterschiedlich gerichtet. Null zeitlich und fachlich passende Marktpaare, kein Nachweis eines Wettvorteils. Torlinien und Handicaps bleiben deshalb außerhalb der öffentlichen Tippauswahl.
