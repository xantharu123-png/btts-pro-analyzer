# NHL: Tore bei neutralem Spielort · NBA: frische Spielpläne

Ausgangsstand: ba680c4. Keine Datenmigration, kein zusätzlicher Abruf,
keine Änderung an Timern, Marktgrenzen oder dem historischen Siegermodell.

## Vom Spielort zur Torlinie

Der alte Siegerpfad setzte ein passendes Verlängerungsmodell voraus. Die
NHL-Torlinien erhielten ihre beiden Parameter nur über zwei Siegerzeilen.
Das fehlende Heimrecht verhinderte so auch Prognosen für die reguläre Zeit.

Die Torverteilung aus Angriff, gegnerischer Abwehr und Basisrate ist separat
aus demselben Fit verfügbar. Der Ortsterm beträgt auf neutralem Eis für beide
Teams null, sonst wie bisher plus bzw. minus die Hälfte des Heimkoeffizienten.
Die beiden ungerundeten 60-Minuten-Massen reisen in den vorhandenen Feldern
des unveränderlichen Snapshots. Keine Prozentzahl aus einem Anzeigetext,
keine Quote im Modell. Fehlende Historie, unverbundene Gegner oder ein
fehlgeschlagener Fit ergeben weiterhin keine Prognose.

Nur für den Fall ohne Sieger gibt es im Tagesdokument die optionale Liste
`nhl_regulation_v1`. Sie enthält die vollständigen gebundenen Snapshots,
keine fingierten Siegerzeilen. Der Leser prüft Identität, Revision, Gültigkeit,
Trainingsumfang, Eingangszeit, eindeutiges Event und die Rückrechnung.
Der Preisjob verwendet die vorhandene Eventgruppe; eine Abweichung der
nativen IDs, Rollen, Mannschaften oder Zeit verhindert die Zuordnung.
Pro Linie zählt ihre eigene Preisuntergrenze. Keine Übernahme der Siegerquote.
Im Linienarchiv bezeichnet `regulation-only-v1` anstelle der Siegerchance
den gesonderten Vertrag. Alte Einträge behalten ihre Bedeutung.
Die Abrechnung entfernt das OT-/SO-Entscheidungstor. Weder Siegerpaar,
Favoritenrolle noch Außenseiterprofil werden hinzuerfunden.

### Kontrolle vom 31.12.2026

Alle acht NHL-Eingabe-Hashes des ursprünglichen Laufs mit den damals bereits
bekannten Ergebnisrevisionen reproduziert. Utah Mammoth – Colorado Avalanche
(2026020647), Stand 02:37:30 UTC: 1.200 Ligaspiele, darunter sechs neutral,
davon eines mit Verlängerung/Shootout; die 276 nicht neutralen OT/SO-Spiele
sind keine Stichprobe für einen neutralen Heimvorteil.
Unabhängige Kontrollrechnung mit direkter Poisson-Summe, ohne Endstand:

| Team | Erwartete Tore | Über 1,5 | Über 2,5 | Über 3,5 |
| --- | ---: | ---: | ---: | ---: |
| Utah Mammoth | 2,850385 | 77,74 % | 54,25 % | 31,93 % |
| Colorado Avalanche | 3,531590 | 86,74 % | 68,50 % | 47,02 % |

Das ist die mathematische Nachrechnung eines Falls, keine Stichprobe zur
Trefferquote, keine damals angezeigten Tipps und keine nachgetragenen Preise.

## Basketball

Am 01.01.2027 ab 02:41 UTC waren die Tagesseiten für die US-Daten 30.12.
und 31.12. laut Journal abgelaufen (`slate_clock_expired`). Die Termine
01.01. und 02.01. wurden dagegen geladen. Eine bereits erfolgreiche Vorschau
ist am Spieltag kein Grund, dieselbe Downloadansicht erneut zu laden.
Der vorhandene Termin für das aktuelle Eastern-Datum nutzt dann die aktuelle
Anbieterseite. Nach abgelaufenem Download nutzt der gebundene Ergebnistermin
die normale Datumsseite. Wiederverwendete Seiten verlangen Revalidierung.
Weiterhin maximal vier reservierte Abrufe, kein Retry, keine Änderung an
Datums-, Alters-, Identitäts- und Sperrprüfungen. Das ist keine Zusage, dass
der Anbieter stets frische Seiten liefert.

Nach dem nächsten normalen Nachtlauf `NBA-Slate` im Journal und die
Versuchs-/Erfolgszeiten in `history_requests` getrennt von den tatsächlich
eingegangenen Endständen prüfen. Für diesen Nachweis keinen Dienst anstossen.

## Prüfnachweis

- Regressionsfälle vor der Korrektur reproduziert. Geprüft wurden u. a.
  neutraler Platz und vertauschte Mannschaften, fehlende OT-Daten, ungültige
  Eingaben, Tageswechsel, Linienpreise und Abrechnung sowie die NBA-Routen
  für abgelaufene und bereits vorab geladene Tagesseiten.
- Windows, alle 616 Testdateien in acht Gruppen: 19.870 verschiedene Test-IDs.
  217 zunächst fehlgeschlagene IDs in unveränderten Testdateien separat mit
  den nötigen lokalen Dateirechten bzw. Git Bash geprüft. Nach Abgleich der
  JUnit-Berichte 19.768 bestanden, 102 übersprungen, keine ungeklärte ID.
  Untertests und wiederholte Tests nicht nochmals gezählt.
- Die isolierte Anzeigeprüfung unter der Produktions-Preisregel ergab im
  Testfall elf Torlinien in „Alle“ und „Eishockey“, ohne Sieger oder
  Wettvormerkung. Keine Aussage über tatsächlich angebotene Buchmacherpreise.
