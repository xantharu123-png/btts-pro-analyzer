# Marktforschung, 30.12.2026 · archivbasiert

[Bericht](C:/Projekt/BetBoy/output/marktforschung-20261230/Auswertung/Bericht.md) ·
[Marktvergleich](C:/Projekt/BetBoy/output/marktforschung-20261230/Auswertung/Preise.md).
Nur Forschung. Kein App-Import, kein zusätzlicher Abruf, kein Timer, keine Aktivierung.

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
& $labPy -B -X utf8 -m scripts.market_lab.report --root $archiveRoot --receipts "$archiveRoot/marktforschung-20261230/Messung-v3.json" --out "$archiveRoot/marktforschung-20261230/Replay-01"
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

Separat 16.373 erledigte BetBoy-Prognosen/2.605 Spiele, keine Auswahl nur der Hauptkarten.
Erste Entscheidung pro Sport/Spiel/Markt, keine späteren Ersatzpreise. Zeitlich kausale
Prognosen vor Anstoss, Ergebnis- und Preisidentität abgeglichen. Für den Modellvergleich
muss ein frühes Ergebnis vor dem Schnitt bekannt sein, ein späteres Modell erst ab Schnitt
vorliegen. Je Version und Markt gegen frühe geglättete Konstante und als Zusatzversuch
zehn Prozentpunkt breite Kalibrierung mit zehn Pseudobeobachtungen um die Modellchance.
Paarvergleich auf identischen Spielen. 50 Grund- und 49 Kalibriervergleiche mit mindestens
zehn entscheidenden Tagen; explorativ zweiseitiger Vorzeichentest über Spieltage mit
Holm über beide Familien. Er prüft das typische Tagesvorzeichen, nicht den Mittelwert.
Abhängigkeiten über Tage und bereits untersuchte Daten bleiben Einschränkungen.

Nur Gast unter 1,5 (eine Fussballfassung): A 197, B 231/344, Brier 0,2070 statt 0,2209;
Differenz +0,0139 (Tagesbootstrap 95 % +0,0087 bis +0,0193), korrigiertes p=0,0178.
Spät nur 7/14 bepreist getroffen, −3,63 Einheiten (−25,9 %, sieben Tage, kein Intervall).
Keine Kalibrierkorrektur besteht die Gegenprobe.

Preise: nur archivierter ausführbarer Einstieg, Abruf ab Modellzeit bis Entscheidung vor
Spielbeginn, Anbieterstand bei Erfassung höchstens 45 Minuten alt; keine E-Sport-Preise.
Erster Abruf, bei Gleichzeitigkeit Buch-ID statt Höhe; keine Ersatzquote. Ab 1,20:
85/161 auf 60 Spielen (26 Tage), −30,10 Einheiten, −18,70 % (95 % per 1.000 Ziehungen
ganzer Tage −30,52 bis −3,64 %; unter zehn Tagen kein ROI-Intervall). Keine zufällige
Teilstichprobe. Kontrollreihen der Hauptkarten und NHL-Linien sind frühere, separat
datierte Archivtests, nie addieren. 49 BetBoy-Fussballverträge lassen sich semantisch
zuordnen, 26 mit gültigen Preisen. Kein einziger Katalogpreis vom 28.12. wurde auf
frühere Ereignisse übertragen. Kein historischer SpinBetter-Renditenachweis.
