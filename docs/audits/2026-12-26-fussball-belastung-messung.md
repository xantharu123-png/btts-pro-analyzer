# Spielbelastung und Rotation – Messung im regulären Fußballlauf

Stand 26.12.2026, Branch codex/spielbelastung-20261226. Nur Erhebung und
Vergleich, weder Auswahl- noch Preisänderung. Kein neuer Anbieterabruf.

## Warum 3 und 0?

Diagnose auf den identischen 386 abgerechneten Spielen in 39 Wettbewerben aus
dem [Kadervergleich](2026-12-26-fussball-kaderbreite.md), Testfenster
12.–25.12. UTC. Originale Formpaare, archivierte native Meldungen und ihre
Empfangszeiten. Für jede Heim- und Gastseite der erste fehlende Beleg;
Wilson-95%-Intervalle nur deskriptiv, Teams und Spieltage wiederholen sich.

| Grund | Teamseiten / 772 | 95 % |
|---|---:|---:|
| Weniger als drei belegte Startelfen in der Historie | 448 | 54,5–61,5 % |
| Kein belegtes vorheriges Spiel in sieben Tagen für die Wochenlast | 117 | 12,8–17,9 % |
| Mindestens ein Spiel ohne nutzbaren Spielerbericht | 95 | 10,2–14,8 % |
| Mindestens ein Stammspieler fehlt in einem Bericht | 74 | 7,7–11,9 % |
| Spieler gemeldet, Minuten fehlen | 3 | 0,1–1,1 % |
| Vollständig messbar | 35 | 3,3–6,2 % |

Von 35 vollständigen Teamseiten lagen nur sechs in denselben drei Partien
(3/386, 0,3–2,3 %). 104/386 hatten beidseitig mindestens drei frühere
Startelfen (22,8–31,6 %); nur 70/386 beidseitig die letzte (14,6–22,3 %).
Alle 386 Prognosen lagen mindestens zwei Stunden vor Anpfiff. Weder morgens
noch bis direkt vor Anpfiff war für das Zielspiel im ausgewerteten Kalender
eine Startelf vorhanden (0/386, 0–1,0 %). Das sagt nichts darüber, ob der
Anbieter überhaupt Aufstellungen hatte. Der bisherige Shadow-Pfad nutzte die
Detailantworten, übergab sie aber nicht dem Beobachtungsarchiv.

## Was im normalen Lauf passiert

- Die vorhandene Ligaanfrage umfasst beim regulären heutigen Vergleich zusätzlich
  sieben Tage, begrenzt auf dasselbe Saisonsegment. Die Auswahl selbst erhält
  nur den angefragten Tag. Keine zusätzliche Liga-, Einzel- oder Preisabfrage.
- Der reguläre Shadow übernimmt ausschließlich bereits abgerufene, identifizierte
  Spielantworten. Bestätigte Aufstellungen vor Anpfiff und Spielerminuten nach
  Spielende behalten die tatsächliche Empfangszeit. Eine leere Aufstellung kann
  eine frühere Meldung zurücknehmen. Keine Behauptung über nicht gelieferte Daten.
- Beim vorhandenen Sammelabruf mit maximal 20 IDs zählen fehlende Spielerberichte
  vor vollständigen Wiederholungen. Die jüngsten Plätze berücksichtigen möglichst
  beide Gegner der nächsten Partien; die Rotation älterer Lücken bleibt erhalten.
  Ein erst nach der Prognose eingegangener Bericht wird nicht zurückdatiert.
- Getrennt vom vollständigen Kadervergleich steht die Zahl der belegten Spieler
  mit ihrem mittleren Lastwert (90-Minuten-Einheiten, bei Stamm und Vor-Elf
  zeitgewichtet). Keine Hochrechnung auf fehlende Spieler. Wechsel auch nach
  längerer Pause zur direkt vorigen bekannten Partie innerhalb von 70 Tagen
  separat protokolliert. Unbekannte letzte Aufstellung nicht überspringen.

## Vergleich und Grenzen

Ab Prognosen vom 27.12.2026 (Zürich), frühestens mit dem ersten produktiven
Messlauf. Der Sammler nutzt die verifizierten `form_pairs` derselben
Produktionsversion. Vorhandene Daten aus dem rotierenden Fenster werden
nach Veröffentlichung der Tagesdatei im ohnehin laufenden Lesevorgang geprüft.
Keine Quoten, kein Wechsel des öffentlichen Modells. Vergleich zum festen
1X2-Kadermodell aus 571 früheren Spielen. Gewichte für noch nie belegte
Merkmale wie aktuelle Wechsel bleiben in dieser Version null. Die neuen
Daten erlauben erst in einer späteren, separat auszuwertenden Lernphase
eine Schätzung dieser Effekte. Eine Verbesserung ist nicht belegt.

`runtime_state/football_week_latest.json` ist ein separater interner Bericht,
nicht Teil der öffentlichen Prognosen. Bei Bedarf Erfassung von Kalender,
Shadow-Belegen und Vergleich mit `BETBOY_FOOTBALL_WEEK_CAPTURE=0` abwählen.

- `original`: nur bis zur jeweiligen Originalentscheidung empfangene Daten.
  `lineup`: separate Rekonstruktion mit Stand eine Minute vor Anpfiff gegen
  denselben ursprünglichen Produktionswert. Das ist kein vor Anpfiff an den
  Nutzer ausgespielter zweiter Tipp. Nie die beiden Gruppen summieren.
- Die letzten drei Tage und bereits erfasste kommende Spiele stehen unter
  `cases` mit beiden 1X2-Verteilungen. `paired_load` und `paired_rotation`
  zählen verfügbare Paare, auch bei gleicher Last bzw. null Wechseln.
- Die erste Merkmalszeile bleibt je unveränderter, eindeutiger Originalzeile
  gespeichert. Zeit, Teams, Modell, Wahrscheinlichkeiten und Eintragung sind
  gebunden, nicht das Ergebnis. Die kompakten Vektoren (keine Rohdaten oder
  Spielernamen) sind auf 32 MiB Gesamtdatei begrenzt. Ein Fehler darf die
  Tippveröffentlichung und andere Messungen nicht unterbrechen.
- `score` vergleicht kumulativ alle eindeutigen, mittlerweile entschiedenen
  Vektoren inkl. späterer Abrechnung, `prospective_score` nur vor Anpfiff
  berechnete Paare. `settled_support` trennt bekannt von informativ (Differenz
  ungleich null). Treffer, Brier und Log-Loss je Spiel; 95%-Näherungsintervalle
  für paarweise Verlustdifferenzen gruppiert nach UTC-Spieltag. Für die erste
  echte Wirksamkeitsprüfung gelten unverändert die Kriterien der Kaderstudie
  (je 30 informative Fälle in beiden Abschnitten, mindestens 200 Prüfspiele an
  zehn Tagen, beide Verlustintervalle zugunsten des Kandidaten). Kein
  automatisches Nachtrainieren, keine Aktivierung.
- Kontrolle nach dem ersten regulären Lauf: Journal `football_week`, im
  regulären Shadow `week_capture` und danach für bereits gestartete Spiele
  `lineup.cases` prüfen. Eventuelle Endstände nie aus Vorabdaten ableiten.

## Prüfung vor Integration

752 gezielte Regressionstests mit der bisherigen Preisregel, danach 203
gezielte Tests mit der produktiven Preisregel, abschließend 33 Tests zu
Messung und Erfassung inklusive Datenbankwechsel. Keine Vollsuite. Separater
lokaler Kalkulationstest (künstliche Daten, 200 zulässige Zielspiele, zwei
Zeitpunkte, kein Datenbanklesen): ca. 26 Sekunden, Python-Spitze ca. 67 MB.
Kein Produktionsbenchmark: die ergänzende Zeitmessung auf dem VPS wurde
vor der Ausführung blockiert. Kein zusätzlicher Anbieter- oder Modellscan,
keine Datenbankkopie, kein Backup.
