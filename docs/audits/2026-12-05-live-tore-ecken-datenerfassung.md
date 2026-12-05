# Live-Tore ohne xG und Live-Ecken: Sammlung und Vorabprüfung

Stand 05.12.2026. Diese Regeln werden **vor Beginn der prospektiven Sammlung**
festgehalten. Der Offline-Spike hat nur synthetische Rechenbeispiele; im damals
geprüften Archiv gab es keine geeigneten Paare aus Live-Messung und Endergebnis.
Die Beobachtung darf sofort beginnen. Weder ein laufender Sammler noch eine
erreichte Stichprobengrösse schalten ein Modell, einen Markt oder einen Tipp frei.

## Was gespeichert wird

Verwendet werden `live_stat_archive.py`, ein begrenztes separates SQLite-Archiv
`live_stat_archive.db` und der lesende Abdeckungsbericht
`scripts/live_stat_archive_report.py`. Nur bereits eingegangene Daten aus dem
berechtigten, geöffneten Fußball-Live-Tab und bereits regulär bezogene Endstände
verwenden. Der 5-/1-Minuten-Abruftakt und das bestehende Anbieterbudget bleiben
unverändert; kein neuer Abruf, Nachholscan, Timer, Backup oder öffentlicher Tipp.

- Je Paket: feste Quelle API-Football und Archivversion 1, native Spiel-ID,
  Heim-/Auswärts-ID, Wettbewerb, bekannte Saison, geplanter Anstoss, erste
  UTC-Empfangszeit, Halbzeit, Minute und Nachspielzeit. Wiederholungen dürfen
  die erste Empfangszeit nicht verjüngen und Korrekturen bekommen einen eigenen
  Zeitstempel. Der Feed liefert keine belegte separate Generierungszeit.
- Je Team: Spielstand, Platzverweise, kumulierte Schüsse, Schüsse aufs Tor und
  Ecken; nicht belegte Zähler bleiben unbesetzt (**0 ist nicht null**), auch
  bei einem ungültigen oder mehrdeutigen Feld. xG-Abdeckung als Ja/Nein,
  verifizierter Regime-Fingerabdruck für Tore, Karten und VAR, sowie
  Eigentorzähler, sofern die Ereignisliste verifiziert ist. Lücken werden
  nicht aufgefüllt. Keine Quoten, Nutzerkennungen oder Rohantworten.
- Endbeleg: gleicher nativer Spielschlüssel, Status, Quelle und erste
  Empfangszeit des verifizierten Endstands; Tore und Ecken getrennt für die
  reguläre Spielzeit **einschliesslich Nachspielzeit**, ohne Verlängerung und
  Elfmeterschiessen. Version 1 verknüpft nur native `FT`-Belege und kennzeichnet
  Herkunft und Widerspruch separat. Ecken nie aus dem letzten Live-Zähler
  ableiten. Fehlt ein passender Beleg, bleibt die Auswertung dafür offen.

Der Writer begrenzt das Archiv auf 2.500 Spiele, höchstens 130 Zeitpunkte je
Spiel und 64 MiB Hauptdatei. Keine automatische Löschung. Der Bericht zeigt
die Auslastung; erreicht die Aufzeichnung das Limit vor dem Prüfende, ist
keine Aussage über die vollständige Stichprobe zulässig.

Die Stichprobe umfasst beobachtete Spiele, nicht alle angesetzten Spiele.
Auch Fenster ohne Tipps oder xG und ohne verwertbaren Zähler bleiben für die
Abdeckungszählung relevant. Falls ein regulärer Abrechnungspfad nur Spiele mit
öffentlichen Tipps liefert, ist dessen Endstandsabdeckung selektiv; Bericht
und Prüfstatus trennen Spiele mit/ohne öffentlichen Tipp und mit/ohne xG.

## Eingefrorene Auswertung

**Zeit und Einheit.** `T0` ist der protokollierte Beginn der prospektiven
Sammlung (UTC). Training und Entwicklung sind aufeinanderfolgende, nach
Anstoss getrennte Abschnitte ohne Spielüberschneidung. Der Trainingsschnitt
wird je Zweig beim ersten Zürcher Tageswechsel nach 150 geeigneten Spielen
mit Endbeleg fixiert. Der Entwicklungsschnitt liegt beim ersten Tageswechsel
nach weiteren 80 geeigneten Spielen mit Endbeleg; für beide Schritte nur
Belege bis zum Stichtag verwenden. Für Tore zählt dafür das Segment ohne xG.
Danach Version und Regeln einfrieren. Die ersten 400 Spiele mit geeignetem
Fenster, die erst danach anstossen, bilden je Zweig die blinde Prüfung in
Anstossreihenfolge (bei Zeitgleichheit native ID). Ihr Ende hängt nicht von
den Ergebnissen ab. Den Bericht einmal sieben Tage nach Ende erstellen.
Reicht die Stichprobe nicht, bleibt der Zweig aus. Eine weitere Prüfung
braucht einen neuen unberührten Zeitraum; kein nachträgliches Verschieben.

**Fenster.** Pro Spiel und Zweig höchstens der erste gültige Beobachtungspunkt
der Minuten 30–34, 60–64 und 75–79. Dazu der zeitlich nächste frühere gültige
Punkt mit 5–10 Minuten Abstand sowohl in der tatsächlich belegten Spielzeit
als auch in der Beobachtungszeit. Beide Punkte in derselben regulären Halbzeit,
mit gleicher Identität und Zählerdefinition. Durchgehender Regimebeleg:
kein Tor, Kartenwechsel mit Einfluss auf die Spielerzahl, VAR-Eingriff oder
ungeklärter Ereignissprung im Eingabefenster; gleicher Stand an beiden Enden
allein genügt nicht. Unplausible Uhren, rückläufige Zähler und uneindeutige
Teamzuordnung sperren das entsprechende Fenster. Schüsse und Ecken haben
getrennte Eignungsprüfungen; xG ist für keine von beiden Pflicht.

**Ziele und Vergleiche.** Die primären Ereignisse sind mindestens ein weiteres
Tor bzw. mindestens zwei weitere Ecken: Der beobachtete Stand am Prüfpunkt
bestimmt die feste Schwelle für den regulären Endstand. Spätere Tore,
Platzverweise und Korrekturen gehören zur echten Zukunft, nicht zu den
Eingaben. Nullfenster und nicht erreichte Schwellen bleiben in der Prüfung.
Andere Marktlinien oder Wettvorteile werden damit nicht nachgewiesen.

- **Tore:** Zwei disjunkte Zähler verwenden: Schüsse aufs Tor und Gesamtschüsse
  minus Schüsse aufs Tor. Die Umrechnungsraten nur aus früheren,
  nicht überlappenden, zeitlich und semantisch vergleichbaren Intervallen
  schätzen, die auch Tore enthalten dürfen; torfreie Eingabefenster allein
  wären als Trainingsziel ungeeignet. Eigentore dürfen nicht fälschlich
  einem Torschuss zugeordnet werden; der offizielle Endstand zählt sie dennoch.
  Der Primärvergleich für die Zielgruppe ohne xG ist eine historische
  Torerwartung ohne Live-Schüsse, bedingt auf Spielzeit, Spielstand und
  Platzverweise. Den festgehaltenen tatsächlichen Live-Pfad separat auf
  identischen Zeitpunkten mit exakt rekonstruierbaren Paaren vergleichen.
  Fehlende Vergleichsprognosen nicht als Fehler zählen; ohne gemeinsamen
  Nachweis keine Ablösung des bestehenden Pfads.
- **Ecken:** Jüngstes Eckentempo und Restspielzeit gegen die historische
  Eckenerwartung ohne jüngstes Eckentempo; gleiche Uhr und Spielstandslage.
  Kein Treffer aus dem Torzweig und kein Schuss-/xG-Ersatz für Eckendaten.

Historische Raten verwenden in beiden Zweigen dieselben Ausgangsstrata:
Prüfpunktgruppe, Heimführung/Remis/Auswärtsführung und Heimüberzahl/
Gleichzahl/Auswärtsüberzahl. Wie dünne Strata gepoolt werden,
welche Korrektur für vorhersehbare Nachspielzeit zulässig ist und welche
einzelne Modellversion gegen die jeweilige Basis antritt, wird ausschliesslich
aus Training und Entwicklung festgelegt und vor Beginn der Prüfung versioniert.
Der Spike extrapoliert nur bis Minute 90 und gibt bei echter Nullaktivität
eine Nullrate aus. Das ist weder ein Beleg für die Markt-Abrechnung
einschliesslich Nachspielzeit noch für zuverlässige 0/100-Prozent-Aussagen.

**Freigabeprüfung pro Zweig.** Baseline und Kandidat auf exakt denselben,
as-of reproduzierbaren Fällen rechnen. Pro Spiel zuerst über seine Prüfpunkte
mitteln, dann Spiele gleich gewichten. Mindestbasis: 300 gepaarte Prüfspiele,
darunter je mindestens 50 Spiele mit einem positiven bzw. negativen Ziel an
mindestens einem Prüfpunkt, und verifizierte Endbelege bei mindestens 80 %
der Spiele mit einem geeigneten Fenster dieses Zweiges. Für Tore gilt diese
Mindestbasis im primären Segment ohne xG. Fehlende Fenster, Endbelege und
Vergleichsabdeckung nach Quelle, Liga und Zeitabschnitt berichten; keine
Freigabe für unbelegte Segmente oder Übertragung auf unbeobachtete Spiele.

Primär muss der Brier-Score um mindestens 0,005 sinken; zudem muss die obere
einseitige 97,5-%-Grenze des gepaarten Deltas (10.000 Bootstrap-Ziehungen
ganzer Spiele, feste Saat 20261205) unter null liegen. Das berücksichtigt die
zwei primären Zweigprüfungen. Beim Log-Loss darf die obere Grenze derselben
Art nicht über +0,01 Nat pro Prognose liegen; für diesen Score Wahrscheinlichkeiten
auf `[10^-12, 1−10^-12]` beschränken und widersprochene 0/1-Prognosen separat
zählen. Die absolute Abweichung der spielgewichteten mittleren Prognose von
der ebenso gewichteten Zielhäufigkeit darf höchstens 5 Prozentpunkte betragen;
Kalibrierung über feste 0,1-Intervalle mit Fallzahlen und Unsicherheitsintervallen
berichten. Unzureichende Abdeckung, unklare Zeit-/Abrechnungsbelege oder eine
verfehlte Metrik lassen den betreffenden Zweig aus.

**Nächster Schritt:** Nach der ersten Erfassung die Abdeckung und Ursachen für
fehlende Live- bzw. Endbelege je Zweig prüfen, zunächst ohne Modellvergleich.
Erst nach dem eingefrorenen Vergleich kann ein bestandener Zweig separat zur
Freigabe vorgelegt werden. Prognosegüte ist keine Aussage über Rendite.
