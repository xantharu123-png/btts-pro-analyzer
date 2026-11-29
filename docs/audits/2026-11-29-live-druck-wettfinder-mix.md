# Live-Druck und Wettfinder-Mix

## Automatischer Wettfinder am 29. November

VPS `2bb67ff`, vorhandene Daten bis 18:00 Uhr Zürich, keine neuen Sportabrufe.
Unter den 47 archivierten ersten Hauptkarten für Spiele des Tages waren 47
Fußballspiele: 36 Teamtore Über/Unter, sieben Gesamttore Über/Unter, zwei
Team-Ecken und zwei Doppelchancen. Im breiteren Bestand standen 518
Fußball- sowie je zwei E-Sport- und Hockey-Auswahlen. Von den 518 waren nur
222 Tor-Über/Unter; u. a. lagen 68 Ergebnis-, 64 Torbereich-, 48 Ecken- und 45
Doppelchance-Auswahlen vor. Die Veröffentlichung zählt eine Auswahl, nicht
einen Kundenbesuch oder eine getätigte Wette.

Der Tageslauf meldete 812 Fußball-, vier Hockey- und drei E-Sport-Modellauswahlen;
Tennis und Basketball meldeten null. Das sind unterschiedliche Stufen und
Nenner: Tageslauf versus vor Spielbeginn archivierte Kundenfläche. Die
Vormatch-Übersicht zeigt standardmäßig ab 70 % und nimmt je Spiel die höchste
zulässige Modellchance. Breite Torlinien gewinnen diesen Vergleich oft.
Fehlt ein Preisbeleg, scheitern unbepreiste Märkte ab 65 % am geltenden
Preisfilter; bei Torbereichen kann eine passende Linienquote als Beleg dienen.
Hockey und Basketball haben im heutigen Pipelinepfad nur den Siegermarkt.
Für mehr Vielfalt „Bester je Wettart“ verwenden; die Heuristik, Reihenfolge
und Preisregel werden hier nicht verändert.

## Getrennte Live-Variante mit jüngstem Spielgeschehen

Der alte Vergleich hat bei elf gegen elf die erwarteten Resttore nur zwischen
Heim und Gast verschoben. Damit konnte er keine höhere oder tiefere kombinierte
Torintensität erkennen. Der neue Kandidat nutzt ein Fenster von 5–10
Spielminuten derselben Halbzeit. Der Ticker behält nur bereits erhaltene,
spielfest gebundene Detailpakete im Arbeitsspeicher. Tore, Platzverweise,
unpassende Rollen oder eine Datenlücke machen das Fenster unbrauchbar. Kein
zusätzlicher Timer, keine zusätzlichen Abrufe oder Datenbankkopien.

Die Rechnung gewichtet jede beobachtete jüngste Minute einmal zusätzlich.
Schüsse, Schüsse aufs Tor und Ecken prüfen, ob xG-Differenzen zum tatsächlichen
Spielgeschehen passen; Ecken oder Schüsse werden nicht zu zusätzlichen Toren
umgerechnet. Die offene Marktmenge, 55 % Modellchance und +5 Prozentpunkte
gegen die neutrale Rechnung bleiben unverändert. Sortierung: Stärke des
Live-Signals, dann Modellchance. Keine Quoten im Modell. Ein Preisvorteil ist
damit nicht nachgewiesen. Modell-/Belegversion getrennt von den Altbelegen.

`BETBOY_LIVE_PRESSURE_PREVIEW=1` wählt den Kandidaten explizit und fällt nicht
auf das alte Modell zurück, wenn kein passendes Fenster vorliegt. Standard
bleibt die bisherige Ausgabe. Offline sind Marktvergleich, Datenbindung und
Anzeige mit synthetischen nativen Detailpaketen prüfbar. Das bestehende
VPS-Live-Ledger speichert nur erstmalig angezeigte Auswahlen, keine Folgen von
zwei Spielstatistiken oder ausgeschiedene Märkte. Ein realer Vergleich beider
Modellversionen benötigt deshalb künftig gepaarte Fenster und Endstände; aus
alten Live-Tipps kann er nicht gültig rekonstruiert werden.
