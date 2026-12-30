# Marktforschung, 30.12.2026 · archivbasiert

[Übersicht](C:/Projekt/BetBoy/output/marktforschung-20261230/Gesamt/Uebersicht.md) ·
[Bericht](C:/Projekt/BetBoy/output/marktforschung-20261230/Gesamt/Bericht.md) ·
[Marktvergleich](C:/Projekt/BetBoy/output/marktforschung-20261230/Gesamt/Preise.md).
Nur Forschung. Kein zusätzlicher Abruf, kein neuer Timer, keine Änderung der Tippauswahl.
Der nachfolgende Betriebsauftrag ergänzt die ursprüngliche lokale Auswertung.

## Reguläre Verarbeitung (Folgeauftrag, 30.12.)

- Nach Rückkehr des regulären Wettfinder-Dienstes aus der Publikation und nach den
  bestehenden Nebenaufgaben. Nur unveränderter Tagesaufruf, keine Quotenläufe,
  erzwungenen Läufe oder UI. Status im JSON-Journal unter `market_research`.
- Ein privater Prozess mit höchstens 240 Sekunden, spätestens bis Minute 58 des
  Dienstes; unter 30 Sekunden Restbudget oder unter 5 GiB freiem Platz Start auslassen.
  Linux: 1 GiB Adressraum, niedrigere CPU-Priorität. Keine API-Zugangsdaten vererben.
  Ein Fehler ändert den Rückgabewert des Tageslaufs nicht. Nur eine vollständige
  Berechnung ersetzt atomar `runtime_reports/market_lab_latest.json.gz`. Bei Fehler
  den letzten Bericht anhand von `as_of` als älter erkennen; nicht als neu zählen.
- Feste Referenz: historische Zählungen, Identitäten und Regeln aus dem Angebot vom
  28.12. Die 1.664 Fragen, alle Linien, Grenzen, Alternativlesarten und 132.300
  Vergleichszeilen werden neu berechnet. Die unveränderten Altfälle sind keine neuen
  unabhängigen Beobachtungen. Keine übertragbaren Angebotspreise.
- Beweglicher Teil: letzte 60 **vollständige** Zürcher Tage für BetBoy-Belege
  (30/30), danach separat die passenden Preise ab 1,20. Die Trefferquote und
  Rendite der bepreisten Teilmenge stehen in `receipts` unter `priced_hit`
  und `roi` (Einheiten je Einsatz), getrennt von `hit`. Nullwert ohne Preis
  ist kein 0-%-Ergebnis. `contracts` verbindet nur geprüfte Marktdefinitionen,
  keine Preise von BetBoy mit SpinBetter-Spielen. `sections` verwendet bestätigte
  Basketball-Abschnitte zum aktuellen Stichtag.
- `independent` niemals mit diesen Belegen addieren: Handball je Saison/Liga vor
  dem Anwurf eingefrorene Paare, Volleyball angebotene/angezeigte Karten über
  denselben Datumsbereich, NHL-Linien seit Messbeginn mit ihrer eigenen Buchregel.
  Kein Modell wechselt durch diese Auswertungen.

Private Referenz aus dem lokalen geprüften Archiv einmalig mit
`python -B -m scripts.market_lab.reference C:/Projekt/BetBoy/output <neuer-Pfad>`
erzeugen. Kein Rohdatenexport vom Server. Vor dem Tagesbetrieb wird ausschliesslich
das geprüfte Paket unter `runtime_state/market-research-dc8a100fb22f.jsonl.gz` benötigt,
Eigentümer betboy, 0600. SHA-256 in `scripts/market_lab/daily.py`. Kein automatischer
Download oder Ersatz bei fehlenden/geänderten Daten. Dateien ausserhalb von Git.
Unter identischen v4-Aggregaten und mit neun historischen NBA-Endständen alle
fachlichen Werte der 42.338 Linien, 1.664 Titel, 132.300 Kontrollen und 8.789
Szenarien gegen die lokale Ausgabe abgeglichen (Wettpaarbeschriftungen ausgenommen).

### Gegenprüfung vor Freigabe

- Die Rechnungen binden die Auswahl an die Wettart aus dem produktiven Katalog
  bzw. an den gewählten Teilnehmer. Fussball-IDs in den drei historischen Schreibweisen
  zählen einmal, widersprechende Kennungen nicht. Exakte Preisziele einschliesslich
  gelber Karten aus `exact_market_target`. Keine Übertragung auf einen anderen Markt.
- Regression: 60 Zürcher Tage vom 31.10. bis einschliesslich 29.12.2026,
  Stichtag 30.12.2026 15:47:41 UTC. Vor und nach den Korrekturen alle Felder
  des Archivberichts gleich: 17.262 Prognosen, 16.679 abgerechnet, 37 mit
  belegtem Preis. Das ist ein anderes Startdatum als in der Messung unten.
  Nur der Leser auf dem VPS: 495.768 → 106.956 KiB Spitzenverbrauch mit
  identischer Zeitgrenze. Nur die Metadaten der Auswahl im Fenster sortieren;
  ältere Termine weiter auf Verlegungen prüfen. Lesetransaktion vor der
  statistischen Nachberechnung schliessen.

### Windows-Regression

Der lange Windows-Lauf hatte bei der Sammlung noch 5698c20. Bei Ausführung
der Markttests verwendete er bereits die strengere Prüfung des kanonischen
Auswahltexts. Alle elf dadurch betroffenen Test-IDs wurden unabhängig mit dem
alten Testdatensatz (`1` statt `Heimsieg`) reproduziert; allein der kanonische
Text genügte für 36/36 der alten Fälle. 5b23a76 umfasst auch die zusätzlichen
Gegentests. Auf diesem feststehenden Code alle 88 Testdateien mit direktem
Bezug zur Forschung oder zum Tageslauf erneut geprüft: 2.805 bestanden (auch
alle elf betroffenen IDs), 7 Windows-Symlink-Skips. Die Wiederholung nicht
zur Vollsuite addieren.

Vollsuite: 19.673 bestanden, elf genannte Fehler, 99 übersprungen, 115 Untertests
bestanden. Die zehn Warnungen betreffen `record_property` im JUnit-Format xunit2.
Wiederholung: zusätzlich 73 zuvor noch nicht eingesammelte Tests. Zusammen
19.757 bestanden, 99 übersprungen, kein offener Fehler. Abgleich jedes
Testnamens aus `pytest tests --collect-only` am Endstand mit der Vereinigung
beider JUnit-Berichte: 19.856 eindeutige IDs in 615 Dateien, keine fehlende
oder zusätzliche ID. Das ist ein kombinierter Nachweis, kein weiterer
vollständiger Durchlauf auf nur einem Commit.

## Lauf und Abgrenzung

Aus dem Root dieses Worktrees, venv des Hauptcheckouts. Die lokalen Auditdaten sind **nicht**
im Git-Repo, sondern unter C:/Projekt/BetBoy/output: wettarten-audit-20261229,
wettarten-nachpruefung-20261230, spinbetter-20261228/vollkatalog und
hockey-top5-20261016/source-2023-01.json. Das sind die unbeweglichen historischen Referenzen.
Der Hockey-Leser ist nur für diese geprüfte Ordnerstruktur mit den vier festgelegten
Regeldateien zulässig. Nicht auf fremde Datenverzeichnisse anwenden. Laufziel muss neu sein.
Die Seite Bericht.md entsteht erst am Ende.

```powershell
$labPy = "C:/Projekt/BetBoy/betboy-app/.venv/Scripts/python.exe"
$archiveRoot = "C:/Projekt/BetBoy/output"
& $labPy -B -X utf8 -m scripts.market_lab.report --root $archiveRoot --receipts "$archiveRoot/marktforschung-20261230/Messung-v4.json" --out "$archiveRoot/marktforschung-20261230/Replay-01"
```

Für neue Spieltage nur das **bestehende** Belegarchiv lesen. Ohne Datumsargumente
vergleicht der Leser die letzten zwei Blöcke zu je 30 abgeschlossenen Zürcher Spieltagen.
Beispiel mit vorhandener SSH-Berechtigung (nur Summen auf stdout, kein DB-Export):

```powershell
Get-Content -Raw -Encoding UTF8 scripts/market_lab/receipts.py |
  ssh -T -o BatchMode=yes betboy-vps 'sudo -n -u betboy nice -n 15 timeout 165 /opt/betboy/venv/bin/python -I -B - /opt/betboy/app/runtime_state/forecast_evidence.db' |
  & $labPy -B -X utf8 -m scripts.market_lab.report --root $archiveRoot --receipts - --out "$archiveRoot/marktforschung-20261230/Neu-01"
```

Für den Bericht: statt der dynamischen Tage am Ende des Remote-Aufrufs zusätzlich die vier
Argumente `2026-11-01 2026-12-01 2026-12-30 2026-12-30T14:00:00+00:00`. Bis-Datum exklusiv.
Für exakte Reproduktion die gespeicherten Aggregate verwenden, nicht ein später verändertes Archiv.

## Abdeckung und Modellvergleich

33 Angebotstafeln vom 28.12. (32 Spiele + Sondertafel), kein Anspruch auf das gesamte
weltweite Angebot. 1.664 Titel, 74 Pakete, 42.338 Auswahlen. Gegen ursprüngliche Titel,
Sport, Partie, ID und Auswahl abgeglichen. 342 Titel voll, 167 teilweise direkt zählbar,
260 nur bedingt, 145 mit Grenzen, 44 nur Vergleich, 706 offen. 15.771 direkt abrechenbare
Auswahlen, davon 15.767 zeitlich vergleichbar. Es sind **keine** unabhängigen Wetten.
Wiederholte Linien bleiben nachvollziehbar, werden aber nie als zusätzliche Ergebnisse
zur Schätzung einer Wahrscheinlichkeit gepoolt. Bei den 73 Handballtiteln passen die
Turniere (u.a. dänischer Frauenpokal) nicht zum Männerarchiv. Die 3.794 Reihen der
Männerligen bleiben Teil der 132.300 Zusatzvergleiche, nicht Ersatzpreise oder Treffer.

Archivzeitblöcke gemäss Quelle (Fussball November → Dezember, Hockey 2023/24 vor →
ab 01.01.24, übrige siehe Testzeit und Quellarchiv). Pro Auswahl aus A:
(W + HW/2 + 1)/(W + HW/2 + L + HL/2 + 2). Push separat. B bleibt unberührt.
Vertreter pro Titel nach Wilson-Untergrenze voller A-Treffer unter allen entschiedenen
Scheinen, Gleichstand n und Quell-ID; keine Verwendung als Tipp. Brier und Wilson 95 %
nur binär unter Ausschluss der Rückgaben. Kein binäres Intervall bei halben Auszahlungen.
Reihenfolge.csv rotiert über Sportarten nach n_A. Alle Fälle laufen unabhängig davon.

Separat 16.126 erledigte BetBoy-Prognosen/2.358 Spiele, keine Auswahl nur der Hauptkarten.
Erste Entscheidung pro Sport/Spiel/Markt, keine späteren Ersatzpreise. Zeitlich kausale
Prognosen vor Anstoss, Ergebnis- und Preisidentität abgeglichen. Für den Modellvergleich
muss ein frühes Ergebnis vor dem Schnitt bekannt sein, ein späteres Modell erst ab Schnitt
vorliegen. Je Version und Markt gegen frühe geglättete Konstante und als Zusatzversuch
zehn Prozentpunkt breite Kalibrierung mit zehn Pseudobeobachtungen um die Modellchance.
Paarvergleich auf identischen Spielen. 48 Grund- und 47 Kalibriervergleiche mit mindestens
zehn entscheidenden Tagen; explorativ zweiseitiger Vorzeichentest über Spieltage mit
Holm über beide Familien. Er prüft das typische Tagesvorzeichen, nicht den Mittelwert.
Abhängigkeiten über Tage und bereits untersuchte Daten bleiben Einschränkungen.

Nur Gast unter 1,5 (eine Fussballfassung): A 197, B 231/344, Brier 0,2070 statt 0,2209;
Differenz +0,0139 (Tagesbootstrap 95 % +0,0087 bis +0,0193), korrigiertes p=0,0171.
Spät nur 5/8 bepreist getroffen, −0,40 Einheiten (−5,0 %, fünf Tage, kein Intervall).
Keine Kalibrierkorrektur besteht die Gegenprobe.

Preise: nur archivierter ausführbarer Einstieg, Abruf ab Modellzeit bis Entscheidung vor
Spielbeginn, Anbieterstand bei Erfassung höchstens 45 Minuten alt; keine E-Sport-Preise.
Erster Abruf, bei Gleichzeitigkeit Buch-ID statt Höhe; keine Ersatzquote. Ab 1,20:
20/37 auf 21 Spielen (11 Tage), −3,06 Einheiten, −8,27 % (95 % per 1.000 Ziehungen
ganzer Tage −37,20 bis +32,89 %; unter zehn Tagen kein ROI-Intervall). Keine zufällige
Teilstichprobe. Kontrollreihen der Hauptkarten und NHL-Linien sind frühere, separat
datierte Archivtests, nie addieren. 49 BetBoy-Fussballverträge lassen sich semantisch
zuordnen, 14 mit gültigen Preisen. Kein einziger Katalogpreis vom 28.12. wurde auf
frühere Ereignisse übertragen. Kein historischer SpinBetter-Renditenachweis.

## Gegenprüfung

Vorversionen v2/v3 verworfen: Der Belegschreiber markiert unter mehreren Büchern
regelmässig den Bestpreis als spielbar. Ab v4 wird zuerst der früheste unbearbeitete
Eintrag (gleichzeitig: Buch-ID als Text) gebunden, erst danach das Spielbarkeitsmerkmal
und der Preis geprüft. Kein Nachrücken. Diese Bedingung macht die 37 weiterhin zu
einer selektiven Teilmenge, nicht zum Marktdurchschnitt. Nur Fussball verbleibt
in dieser Preismessung. Für Marktrichtung/Anbieter gelten explizite Bindungen.
247 ältere Mannschaftsbelege ohne tatsächliche Startzeit sind nicht in der Bilanz.
Tennis und E-Sport haben keinen tatsächlichen Start im Ergebnisvertrag; dort
bleiben Termin, vollständige Zuordnung und Ergebniszeit die prüfbaren Belege.
15 unveränderliche Datendateien (inkl. Basketball-Regelszenarien) und vier Regelfiles
sind über SHA-256 gebunden.
Die Quellwerte sind Zähler, keine unabhängige Wiederbeschaffung von Rohereignissen.
Die frühere Kartenprüfung „Strikt“ und der ältere NHL-Vergleich haben eigene
Preisregeln und Datumsgrenzen; sie wurden nicht nach v4 umgerechnet.

## Erweiterung am 30.12. · 15:26 UTC

Ein gemeinsamer Bericht zählt alle Titel einmal. Die Angebotsauswertung in
Auswahlen.csv und die Restbefunde sind der unveränderte Ausgangsbestand. Die
Abschnittsmessung ist eine eigene Spalte im [Forschungsstand](C:/Projekt/BetBoy/output/marktforschung-20261230/Gesamt/Forschungsstand.csv).
Die 509 zeitlich direkt prüfbaren Titel und ihre Preisbilanz ändern sich nicht.

- Von 260 nur bedingt auswertbaren Titeln haben 230 jetzt einen zeitlichen
  Vergleich unter Annahmen, die übrigen 30 nicht. Über alle (auch teilweise
  direkt zählbaren) Titel: 5.912 von 7.760 bedingten Auswahlen mit beiden Zeiten;
  8.789 Szenarien. Dieselben Regeln und Quellen pro Zeitpaar. 652 NHL-, DEL-
  und NL-Zeilen aus dem archivierten Saisonverlauf gesondert nachgerechnet.
- Bei 340/815 Auswahlen mit mehreren Szenarien liegt die Häufigkeit je nach
  Annahme auf verschiedenen Seiten von 50 %. Keine Gewinnschwelle. Vergleich
  von Regelzählungen unter gleicher Quellenkennung, Zeitraum und Stichprobengrösse,
  nicht notwendigerweise identischen Einzelspielen. Keine nachträgliche Regelauswahl.
- 145 Titel nur mit Grenzen, weitere 44 nur in anderer Vergleichsgruppe.
  Für 3.371 teilweise entscheidbare Linien liegen Extremwerte statt Hochrechnungen
  vor. Die Grenzen für 626 liegen höchstens zehn Prozentpunkte auseinander.
- Von 706 ursprünglich offenen Titeln sind 92 jetzt eine erstmalige NBA-Zählung,
  614 sind weiterhin offen. Kein Transfer dieser Ergebnisse auf die EuroLeague.
  Quellen: API-Basketball aus dem bestehenden Archiv, nur Revisionen bis
  30.12.2026 15:26:39 UTC. Neun gültige Belege am selben UTC-Spieltag.
  908 Angebotspositionen, 635 verschiedene Paare aus Titel und Auswahl.
  Viertel 1: Heim 5/9 (Wilson 95 % 26,7–81,1 %), X 1/9 (2,0–43,5 %),
  Gast 3/9 (12,1–64,6 %). Das sind Häufigkeiten, keine Modelltreffer.
  Reguläre Viertel, Halbzeiten aus Viertelpaaren. Verlängerung nur im Endabgleich.
  Ein Spieltag ermöglicht keinen unabhängigen Test. Kein Preisansatz.

### Wiederholung mit optionalen Basketball-Abschnitten

Bestehende Datenbank auf dem VPS nur über den bereits installierten Leser mit
`mode=ro` öffnen. Das lokale Skript wird via stdin ausgeführt, nicht installiert.
Rückgabe sind Häufigkeiten je Liga und Abschnitt, keine Spiel- oder DB-Kopie.
Neue Ausgabe in einem noch nicht existierenden Verzeichnis. Für eine neue
Preismessung Messung-v4.json durch eine getrennt geprüfte Belegmessung ersetzen.

```powershell
Get-Content -Raw -Encoding UTF8 scripts/market_lab/basket_sections.py |
  ssh -T -o BatchMode=yes betboy-vps 'sudo -n -u betboy nice -n 15 timeout 35 /opt/betboy/venv/bin/python -I -B - --server' |
  & $labPy -B -X utf8 -m scripts.market_lab.report --root $archiveRoot --receipts "$archiveRoot/marktforschung-20261230/Messung-v4.json" --basketball - --out "$archiveRoot/marktforschung-20261230/Neu-02"
```

Ohne `--basketball` bleibt es beim Katalog ohne zusätzliche Viertelergebnisse.
Die Messung hat keinen Timer und aktiviert keine Wetten. Die vollständige
Windows-Suite wurde vor den Erweiterungen eingesammelt. Separater Lauf:
`tests/test_market_lab.py`, `tests/test_market_lab_limits.py`,
`tests/test_market_lab_sections.py`, `tests/test_basketball_periods.py`,
`tests/test_basketball_api_periods.py` – 157 bestanden. Die bisherigen CSVs und
Preistabellen wurden byteweise gegen den ursprünglichen v4-Lauf verglichen.
