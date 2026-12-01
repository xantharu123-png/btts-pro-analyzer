# BetBoy: Abrechnung und exakte Marktbindung, 01.12.2026

Ausgangsstand `0f3d1b6`. Nachweise aus dem vorhandenen Produktionsarchiv sowie
Offline-Gegenbeispiele. Keine Änderung an Modelleingaben, Quote ≥ 1,20,
Freigaberegeln, Zeitplänen oder Nutzergeld.

## Reproduzierte Fehler und Reparaturen

- Der abgeleitete Preisbeleg eines Torbereichs braucht dieselbe Spiel-ID,
  Anstoßzeit und dieselben Heim-/Gastrollen wie seine Über-/Unter-Quoten.
  Ungebundene ältere Belege sind kein Preisnachweis. Andere Modelle bleiben
  lesbar. Eine abgeleitete Preisschranke ist keine echte Anbieterquote.
- Ein beschädigter einzelner Tennisbeleg hält nicht den ganzen Tageslauf
  an; die betroffene Zeile bleibt ohne Ersatzwahrscheinlichkeit. Die Abrechnung
  von Sieger und Satzmärkten akzeptiert nur bestätigte Ergebnisse des passenden
  Formats. Ein Endresultat darf nicht durch einen zweiten Aufruf überschrieben
  werden. Frühere offene Satzbelege sind nur mit einem belastbaren gespeicherten
  Hauptergebnis wiederaufnehmbar. In der Produktionsprüfung waren keine
  Satzmarktbelege gespeichert; die Fehler wurden offline reproduziert.
- Für Fußball nach Verlängerung oder Elfmeterschießen zählt bei regulären
  Ergebnismärkten ausschließlich ein explizit verifizierter 90-Minuten-Stand.
  Ungetrennte Eckball-/Kartenstatistik aus der Verlängerung bleibt ausgeschlossen.
- Basketball und Eishockey: Bei Verlegung zählt nur der exakt gebundene
  Termin; die alte Prognose wird nicht umgeschrieben. Vor der Reparatur wurden
  auf Produktionsdaten für November keine mehrfach gespeicherten Termine mit
  gleichem Archiv-Spielschlüssel gefunden. Der bisher fehlende Ergebnisleser
  für RisikoBet-Basketball benutzt vorhandene geprüfte Ergebnisse, ohne Abrufe
  zu ergänzen und ohne `RESEARCH` hochzustufen. Am Prüftag waren alle 223
  Basketball-Kandidaten aus 166 RisikoBet-Spielen `RESEARCH`.
- Basketball- und Eishockey-Teilabdeckung ist im jeweils gewählten Sportfilter
  erkennbar, ohne gültige Auswahlen anderer Sportarten abzubrechen. ‚Kein
  passender Preisbeleg gespeichert‘ ist nicht ‚beim Buchmacher nicht angeboten‘.

## Resultat-/Tore-Kombis aus dem Nutzerbeispiel

Die Kombination ist ein gemeinsames Ergebnis derselben Partie. Beispiel
**1X und Unter 3,5**: Aus der 90-Minuten-Torverteilung werden die Wahrscheinlichkeiten
aller Ergebnisse mit Heimtoren ≥ Gasttoren und insgesamt höchstens drei Toren
addiert. Keine Multiplikation der beiden Einzelwahrscheinlichkeiten. Eine Quote
2,16 hat eine rechnerische Schwelle von 46,30 % ohne weitere Kosten. Die
konditionale Verbindung der Märkte allein belegt keinen Vorteil.

BetBoy berechnet in dieser Produktivfamilie derzeit die drei Kombinationen
1X/Unter 3,5, X2/Unter 3,5 und 12/Über 1,5. Seit 01.11. im Prognosearchiv:
223, 222 und 76 verschiedene Spiele je Markt; für keinen dieser drei Märkte
war eine gebundene Ein- oder Schlussquote gespeichert. Das Nutzerbeispiel
enthält weder eindeutig zugeordnetes Spiel noch Quotenzeit und wird nicht
als Preisdatei importiert.

Die Gegenprüfung der Beispiele zeigte einen Fehler im N1-Import: Ein
zusammengesetztes „W1 und Ja“ konnte den Einzelmarkt BTTS überschreiben;
der alte Resultat/Tore-Matcher las die Torlinie aus der Überschrift, selbst
wenn die eigentliche Auswahl eine andere Linie trug. Jetzt müssen Markt,
UND-Verbindung, Seite, Richtung und Dezimallinie exakt übereinstimmen. BTTS-
oder Torintervall-Kombis werden nicht als bestehende Einzelmärkte ausgegeben.

Neue Familien (Resultat/Doppelchance & BTTS; Resultat & genauer Torbereich)
zuerst mit exakten Buchmacherdefinitionen und Spielidentität erfassen, gemeinsam
aus der Tormatrix berechnen und zeitlich getrennt mit genau passenden Preisen
prüfen. Gleichwertige Ereignisse bei geraden Remis-Torsummen sind kein zweites
unabhängiges Signal. Anbieterlabels wie „jede andere Anzahl“ sind ohne genaue
Regel nicht automatisch die Ergänzung eines angenommenen Bereichs. Noch keine
zusätzliche Marktfreigabe, kein Schluss auf Rendite aus den Beispielquoten.
