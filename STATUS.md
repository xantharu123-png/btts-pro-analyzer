# STATUS

Knappe, fortlaufende Statusseite. Bei jeder Übergabe oder jedem Release den Abschnitt
„Stand“ ersetzen, nicht anhängen; Historie steht in `TODO_AKTUELL.md` und
`PC_WECHSEL_UEBERGABE.md`. Regeln und Einstieg: `AGENTS.md`.

## Stand: 02.01.2027 – Kettenvergleich lokal geprüft

Arbeitskopie `C:/Projekt/BetBoy/betboy-app/.worktrees/kettenvergleich-20270102`,
Branch `codex/kettenvergleich-20270102` ab `fdf0705` (#264). Nur Simulation:
erste gemeinsame vier Erst-Haupttipps mit echten frischen Buchmacherpreisen
ab 1,20 im regulären Tages-/Quotenlauf. Top 3 nach Anpfiff gegen dieselben
Einzelwetten, alle vier in Modellreihenfolge gegen Einzel und Viererkombi.
Netto, Rendite, negative Serien und Totalverluste nur auf vollständig
geklärten gemeinsamen Tagen. Belege separat in `chain_trial.db`, keine
Rückfüllung. [Messvertrag und Betrieb](docs/audits/2027-01-02-kettenvergleich.md).

Lokal: je 428 gezielte Tests unter gate und floor, Ruff, Diffcheck und 1.920
Auszahlungsvergleiche mit einer separaten Saldenrechnung bestanden. Vollsuite
auf `7f08791` + Nachtests inklusive CLI-Korrektur `823a97a`:
19.867 bestanden, 115 Untertests bestanden, 99 übersprungen, keine ungeklärten Fehler. Lokale Prüfberichte:
`C:/Projekt/BetBoy/output/kettenvergleich-20270102`. Die ursprünglichen
Fehlerberichte bleiben getrennt erhalten. Zeitgrenzen unverändert.

Freigabe: nach grüner PR-CI den geprüften Stand per Fast-Forward auf dem VPS
ausrollen, nur die App neu starten. Nach dem ersten geeigneten regulären
Lauf `lead_receipt.chain_trial` und `python -B -m chain_trial` lesen.
Keine Rückfüllung, kein Extrascan oder Backup. Laufzeit des Berichts mit
wachsender Zahl von Vergleichstagen beobachten.

### Vorherige Veröffentlichung · 02.01.2027 – Quotenabrufe und NHL-Nachtfenster (#264)

Branch `codex/regular-price-clock-20270102`, Basis `dd2490d` (#263).
Die reguläre Preisauffrischung liest fällige Pakete auch für abgelaufene
Modellpreise desselben Spiels und zählt die Spiel-ID nur einmal. Der
Nachtpfad trennt fortbestehende NHL-Modelle vom fehlenden Tagesstatus.
Die Auswertung trennt jetzt frische von früher bestätigten Preisen innerhalb
der drei Stunden. Keine neuen Anfragen oder Timer, keine Preislockerung,
kein Rückfüllen alter Preise und keine Änderung der Modellrechnung.

Prüfung: unter beiden Preisregeln je 1.024 identische Tests und 26 Untertests
grün. Details und Grenzen: [Quotentakt](docs/audits/2027-01-02-quotentakt.md).
Offen für den Betrieb: im nächsten regulären Lauf mit
Preisüberschneidung `shared_markets` und `shared_quotes` prüfen; nachts
`lead_receipt.status` und `price_followup` mit den vorhandenen Belegen
abgleichen. Keine Anbieterabfrage dazu auslösen.

### Vorherige Veröffentlichung · 01.01.2027 – Marktbelege · PR #263

[PR #263](https://github.com/xantharu123-png/btts-pro-analyzer/pull/263):
`codex/market-evidence-20270101` bei `19e7d02` nach sechs grünen regulären
CI-Prüfungen auf `main` gemergt (`dd2490d`, identischer Git-Dateibaum).
Lokal identische 808 Test-IDs unter `gate` und `floor` grün, Ruff und Diff-Prüfung bestanden.
Keine vollständige Regression für #263 bestätigt: manuelle CI-Vollsuite nicht
gestartet, lokale Vollsuite auf E: wegen Laufwerksfehlern abgebrochen
(WinError 3 und 1392 im QA-Bereich `E:/Projekt/BetBoy/QA-quoten-20270101-1810`).
Vor erneutem Volltest funktionierendes Laufwerk und freien Platz sicherstellen.

VPS: `34eae4c` → `dd2490d` (Fast-Forward, 19:25 Uhr Zürich). Isolierte
Quoten-/Statistikprüfung bestanden. Nur BetBoy-App neu gestartet; interner und
öffentlicher Healthcheck erneut HTTP 200/ok. Keine Worker gestartet, kein Backup,
keine geänderten Veröffentlichungen beim Deploy. Lesetest im Produktionsarchiv:
16.453 Modelle / 15.879 entschieden (02.11.–31.12.2026), Bericht validiert;
Handball 108 Heimfälle in fünf Ligen, Volleyball 28 Angebote / 19 angezeigte.

[Analyse und Prüfanleitung](docs/audits/2027-01-01-marktbelege.md). Der Katalog bleibt preisblind:
Die erste Veröffentlichung bleibt unverändert. Der reguläre Preisworker erfasst spätere
Angebote separat für dasselbe Modell. Anbieter- und Abrufzeit sind getrennt. Die Forschung
vergleicht zusätzlich den ausführbaren Punkt im ersten Paket mit der alten Kontrollreihe.
Ergänzt: Handball-Heimsiege je Liga und Monat, Volleyball-Satzhandicaps mit echten Preisen
beim ersten Angebot sowie bestätigte Pausen- und Endstatistiken aus vorhandenen Fußball-Daten.
NHL-Rückrechnung: kein stabiles Plus des Außenseiterprofils. Keine Modelländerung.

Letzte verifizierte Produktion vor dieser Freigabe: PR #262, GitHub und VPS `34eae4c`.
[Vorheriger NHL-Bericht](docs/audits/2027-01-01-nhl-teamtore.md). Lokaler Audit:
[Marktbilanz](C:/Projekt/BetBoy/output/marktbilanz-20270101/BetBoy-Marktbilanz.html)
mit 1.664 Titeln, 42.338 Auswahlen, 509 Titeln mit direktem Zeitvergleich.
Das neue Register `wettfinder_regular_price.db` enthält aus den regulären
Läufen bis 02.01. 06:16 Uhr drei erfasste Pakete mit 3 + 11 + 6 Belegen.

### Vorherige Veröffentlichung · codex/nhl-neutral-20270101 · NHL und NBA

NHL: Die 60-Minuten-Verteilung aus demselben Angriff-/Abwehrmodell benötigt
keine Siegerchance inklusive OT/SO. Auf neutralem Eis ist der Heimterm null.
Bei fehlendem Sieger bleiben die Torlinien als Modellvergleich sichtbar;
keine erfundene Favoriten-/Außenseiterrolle, kein Nachtrag als Haupttipp.
NBA: Die laufende US-Spielrunde verwendet nach einer Vorschau die aktuelle
Anbieterseite. Abgelaufene Downloadseiten für Endstände nicht erneut verwenden.
Vier reservierte Abrufe, Zeitstempel-, Paarungs- und Quellenprüfungen bleiben.

Lokale Vollsuite (616 Dateien, Abgleich per Test-ID einschliesslich isolierter
Nachtests): 19.768 bestanden, 102 übersprungen. Details im Prüfbericht.

Nach Freigabe im nächsten regulären 03:35-Lauf NBA-Slate, die Zeitstempel
und die gespeicherten Endstände prüfen. Bei nächstem neutralem NHL-Spiel
Tagesdatei, Linien und Preisprotokoll gemeinsam prüfen. Keine Sonderläufe.
[Einzelheiten und Grenzen](docs/audits/2027-01-01-nhl-neutral-nba.md).

### Vorherige Veröffentlichung · codex/marktforschung-20261230

[Forschungsstand](C:/Projekt/BetBoy/output/marktforschung-20261230/Gesamt/Uebersicht.md)
und [Betrieb, Grenzen und Nachweise](docs/audits/2026-12-30-marktforschung.md).
8 Sportarten, 74 Pakete, 1.664 Titel, 42.338 Auswahlen. Die festen Referenzen und die
täglich neu gelesenen Prognosen sind getrennt. 509 Titel mit direktem Zeitvergleich,
230 Vergleiche unter Annahmen, 92 zusätzliche Titel mit ersten Abschnittszählungen.
Kein Modellwechsel, keine automatische Freigabe, kein Abruf beim Anbieter.
Regelbetrieb: am Ende des 03:35-Laufs nach Veröffentlichung, nie im Quotenlauf.
Journal: `market_research`; letzter vollständiger Bericht mit eigener Uhr
`runtime_reports/market_lab_latest.json.gz`. Benötigt einmalig die private geprüfte
Referenz `runtime_state/market-research-dc8a100fb22f.jsonl.gz` ausserhalb von Git.
Keine Produktionsdatenbank kopieren oder einen Dienst für den Nachweis vorziehen.

Geprüfter Code 5b23a76. Vollsuite und Wiederholung über 88 Dateien: 19.757
bestanden, 99 übersprungen. Sämtliche 19.856 Test-IDs abgeglichen, 11/11
anfangs fehlgeschlagene Fälle jetzt grün. 453 gezielte Tests je Preisregel.
Freigabeweg: CI, PR-Merge, privates Referenzpaket prüfen, isolierter VPS-Test
und beide Healthchecks. Den ersten echten Lauf anschliessend separat am Journal
und am Berichtszeitpunkt prüfen. Lokale Prüfbelege: C:/Projekt/BetBoy/output/marktforschung-20261230/.

### Vorherige Veröffentlichung · codex/basketball-perioden-20261230

[Hockey und Basketball](docs/audits/2026-12-30-hockey-und-basketballperioden.md):
7/7 NHL-Tage beendet; Zusatzfilter entfernt nur zwei Gewinner, bleibt aus.
1.186 historische Prüfspiele: kleines Gruppensignal insbesondere bei NHL-Dritteln,
kein einzelner neuer Markt unabhängig bestätigt. Kein Modellwechsel.
Release auf Basis fd2a7dd: Basketball-Viertel und Verlängerungen separat
aus bestehenden Antworten erfassen. Keine Vermischung mit Modell oder Quote.
RisikoBet zeigt eine Torhistorie je sichtbarem Spiel; Basismärkte bleiben separat.
Windows: SQLite-Pfade mit Sonderzeichen korrigiert und Live-Index gegen
gleich grosse Neuschreibungen bei gleicher Änderungszeit abgesichert.

Vollsuite plus gezielte Nachprüfung: 19.648 eindeutige Tests bestanden,
99 Skips, 115 Untertests bestanden (Einzelläufe und Abgleich im Bericht).
Nach Veröffentlichung: Abdeckung pro Quelle erst im regulären Lauf prüfen.
Keine zusätzlichen Abrufe, keine Sicherung, keine Schwellwertänderung.

Wettarten-Nachprüfung lokal: [Bericht](C:/Projekt/BetBoy/output/wettarten-nachpruefung-20261230/Ergebnis.md).
74 Pakete und 42.338 Positionen abgeglichen. 509/1.664 Titel mit mindestens
einer direkt zählbaren Ereignisdefinition (342 vollständig), 260 nur bedingt,
145 nur Grenzen, 44 nur Vergleich, 706 offen. Kein historischer SpinBetter-ROI.
Der Marktkatalog selbst ändert weder App noch VPS.

### Vorherige Veröffentlichung · codex/ecktempo-20261230

[PR #258](https://github.com/xantharu123-png/btts-pro-analyzer/pull/258)
gemergt: main und VPS fd2a7dd, 08:57 MEZ. 6 CI-Prüfungen und 686
gezielte Tests je Preisvertrag grün. Isolierter Vorabtest und beide
Healthchecks ok, Veröffentlichungsdateien unverändert. Kein Extrascan
oder Backup. Keine vollständige lokale Regression: drei unveränderte
Archivtests scheitern bei # im Temp-Pfad, alle drei ohne # bestanden.
Tägliche Kontrolle auf diesem Gerät ab 31.12., 05:10 Europe/Zurich.
Erste echte Tripel und Endstände sind noch nicht nachgewiesen.

Auf a23342a (#257): [prospektiver Vergleich](docs/superpowers/plans/2026-12-30-ecktempo.md)
für Sieg bzw. Eckballmehrheit + Gesamtecken. Nur die Messung ist zur
Veröffentlichung bestimmt, weiterhin v1 in der App. Regulärer Tageslauf:
erste gemeinsame Prognose vor Anpfiff in corner_tempo_v1.db an das
Original gebunden, Abrechnung aus corner_joint_v1.db. Prüfung morgens:
corner_joint_review.json → tempo; fehlende Profile nicht nachtragen.
Kein Anbieterabruf und keine Quoten im Modell. Offene Aufgabe: erst bei
bestandenem Vergleich je Familie die Umstellung getrennt prüfen und testen.

[Eckentempo](docs/audits/2026-12-30-ecktempo.md): 3.018 Abschnitte aus
114 Spielen. Ecken je 90 bei Führung 4,17, Gleichstand 5,13, Rückstand 5,03.
Am 29.12. auf denselben 27 Spielen 5/27 v1, 7/27 mit Tempo, 8/27 mit
Zustandskorrektur. Erst ein Tag; indirekt 3.184 statt 3.185 auf 9.014.
Kein Wechsel. Weitere Spieltage aus regulären Messungen nötig.

[#257 · Eckenmehrheit und Gesamtecken](docs/audits/2026-12-30-eckenmehrheit.md):
41/41 Vorabspiele vom 29.12. abgerechnet. Eckenmehrheit 17, Linie 21,
Kombi 8 statt 14,09 erwarteten Treffern. Torsieg + Gesamtecken 11/41.
Alternative im Archiv 3.167 statt 3.185 Top-Treffer auf 9.014 Spielen;
kein stabiler Vorteil, deshalb kein Wechsel. Nur lokale Analyse und Doku.
Offen: weitere reguläre Spieltage und echte Kombipreise getrennt auswerten.

### Vorheriger Stand #257 – codex/kombimodelle-20261229

[Kombimodelle](docs/audits/2026-12-29-kombimodelle.md) auf 602e4d4 (#256).
Wettfinder → Analyse anzeigen: 12/1X/X2 + beide Teams treffen: Ja
und zwei Eckfamilien (je 8 Varianten). Nur Modellvergleich, unabhängig
von Quoten. Keine neuen Abrufe oder Tipps. 631 gezielte Tests je
Preisregel bestanden; isolierter Leser vor Anpfiff bei Benfica–Sporting
mit allen 19 Werten geprüft. Kein automatischer SpinBetter-Import ohne
Freigabe. Freigabeweg: grüne CI, isolierter VPS-Test, nur App-Neustart.
Die 41 Eckspiele sind abgerechnet, echte Kombinationsquoten weiter
separat prüfen. [Preisdiagnose
#256](docs/audits/2026-12-29-kombiquoten-abruf.md) bleibt aktiv.

### Vorheriger Stand #253 – codex/eckkombis-20261229

[Eckkombis](docs/audits/2026-12-29-eckkombis.md), Basis 6346cf4 (#252).
Folgeauftrag: reguläre Live-Profile und preisblinde Vorabmessung der
beiden Familien (Torsieg bzw. Eckenmehrheit mit Gesamtecken). 14
trainierte Ligen, 20.453 Lern- und 8.319 spätere Spiele. Keine neuen
Abrufe, keine öffentlichen Tipps. Offen: erste echte Kombipreise und
Abrechnung im Journal sowie Profilabdeckung in corner_joint_review.json
nach den regulären Läufen prüfen. Keine Flanken aus Schüssen ableiten.
Tenniszugang und weitere Prüfungen wie unten.

### Vorheriger Stand #252 – codex/volleyball-qualitaet-20261228

[Volleyball-Hybrid v3](docs/audits/2026-12-28-volleyball-hybrid.md) auf
#251: Ballpunkte, knappe Sätze, Gegner und teambezogener Heimvorteil
bis 2:2, dann bedingte Siegerchance wie v2. [Erster Versuch](docs/audits/2026-12-28-volleyball-qualitaet.md)
mit separater Fünftsatz-Gleichung bleibt nur im Offlinevergleich.
796 Trainingsspiele und 2.007 spätere Vergleichsspiele: 1.444 statt
1.420 simulierte Haupttreffer. Alle Prüfregeln bestanden; kein Renditebeleg.

V1/V2 weiter lesbar; v3 ab nächster regulärer Veröffentlichung. Sondermärkte
nutzen die Satzpfade. Keine neuen Abrufe, keine neue Preisregel, kein Backup.
279 gezielte Tests je Preisregel, Ruff und historischer Kartenvergleich grün.
Release nur nach grüner CI und isolierter Prüfung des Merge-Stands auf dem VPS.
Danach v3 und Prognosen an neuen Spieltagen separat prüfen.

Produktionsbasis #251: Schussmehrheit, Fußball-Sondermärkte und
NHL-Spielerpunkte im Modellvergleich. Neue Namen und passende Angebote
im regulären Betrieb prüfen. [Live-Automatik #249](docs/audits/2026-12-28-live-automatik.md):
`automatic_new` und Abrechnung beim nächsten regulären Signal prüfen.
Tenniszugang (403) offen. V4, E-Sport und NHL getrennt weiter messen.

### Vorheriger Stand #246

[NHL-Außenseiterprofil](docs/audits/2026-12-28-nhl-aussenseiter.md)
auf Basis von [#245](docs/audits/2026-12-27-nhl-quotenpaket.md) (`ee7d513`).
Wettfinder: Außenseiter +1,5 und über 1,5 Teamtore bei engem Modellfavoriten
und mindestens 4/5 knappen oder gewonnenen Spielen hellblau hervorheben.
Keine Änderung von Haupttipps, Modell, Preisgrenze, Timern oder Abrufbudgets.
Lokal 622 Tests je Preisregel und Ruff grün. Release nur nach grüner CI
und isolierter VPS-Prüfung; keine Extrascans oder Backups.

Nächste reguläre Abrechnung: unter `nhl_lines_review.underdog_profile`
die gepaarten Renditen gegen Favoritensieg ab 1,20 prüfen. Spielbeginn
ab 28.12. 09:00 Zürich. Ergebnisse ohne Preispaar nicht als Gewinn zählen.
NHL-60%-Studie separat; für beide Teams 2+ weiter keine Ersatzquoten.

### Vorheriger Stand #243

[NHL-Linien und Renditevergleich](docs/audits/2026-12-27-nhl-maerkte.md):
Basis #242 (`09ace77`). Teamtore und Gesamttore, Handicap ±1,5, beide Teams
2+, Sieg und Doppelchance aus derselben Prognose. Zusätzliche Modellmärkte
im Wettfinder, kein Austausch der Haupttipps. Offline 180 Spiele, darunter 35
im jüngeren Fenster. Kein historischer Renditenachweis für die neuen Linien.
Erster regulärer All-Sport-Quotenlauf nach Release: `sources.team_sports.nhl_lines`
und `nhl_lines_review` prüfen. Nach Endständen `by_pick` mit echten
Angeboten ab 1,20 und gepaarten Siegpreisen vergleichen. Kein BTTS als 2+.
Keine Extrascans, Backups oder Änderung der getrennten NHL-60%-Prüfung.

Lokal 642 Regressionstests je Preisregel; nach Namensformatierung nochmals
130 je Regel, inkl. neuem Test. Ruff grün. Freigabe nur nach grüner CI.

### Vorheriger Stand #242

[Einzelangebote zu Kombimärkten](docs/audits/2026-12-27-kombiquoten-beleg.md):
Basis #241 (`db79b50`). Nachtlauf 03:35 erfolgreich; von 13 passenden
1X-Fällen 3 archiviert, 2 direkt vergleichbar, noch offen. Gasttorvergleich
+6 auf 97. Im Tageskatalog 0 genaue Preise bei 29 Modellwerten für 1X und
unter 4,5. Historische Vier-Märkte-Prüfung separat im Arbeitsbaum
`vier-maerkte-20261227`: keine Regel für eine Umstellung bestätigt.

Einzelangebote aus vorhandenen Seiten aufbewahren. Der reguläre Quotenlauf
wertet Favorit mit Remis + unter 4,5 nach der Abrechnung automatisch aus
(`football_compound_review`, neue Modellpaare ab 28.12. um 00:00 Zürich).
385 Tests je Preisregel grün. Keine Modell- oder Anzeigeänderung, kein
Extrascan oder Backup. Betrieb: echte Buchmacherbelege nach dem ersten
regulären Lauf prüfen, keine fehlenden Quoten durch Median ersetzen.
[1X-Prüfung #241](docs/audits/2026-12-26-doppelchance-auswahl.md) läuft weiter.

### Vorheriger Produktionsstand und weitere Prüfungen

[Live-Statistik ohne Zuschauer](docs/audits/2026-12-26-live-hintergrund.md)
live als #239 (`32743cd`). Erster regulärer Lauf 11:05 MEZ: drei Messpunkte
aus einem HTTP-200-Paket. Western Sydney mit Statistiken, Bali und Java
ohne Messwerte. Unterscheidung leerer Anbieterlisten und lokaler Ablehnung
im Journal ergänzt; keine Rohdaten, Zusatzanfragen oder gelockerten Prüfungen.
Hintergrund nur für bekannte Spiele im Zeitfenster, Zweiminutentakt.
Zusammen mit dem Live-Tab 500 Abrufe je UTC-Tag. Keine Tipps ohne Zuschauer
verbuchen. 309 Tests je Preisregel, Ruff grün. Veröffentlichung nur bei
grüner CI; fehlende Werte nur bei regulärem Lauf über das Journal zuordnen.
Keine Extrascans, Datenkopien oder Backups.

[Modellaudit](docs/audits/2026-12-26-modellaudit.md): E-Sport und Live
weiter parallel prüfen, Fallenfilter nicht aktiviert, Formstärke 3/4.
Unabhängige Gasttor-, 3er- und Live-Studien nicht vorzeitig öffnen. Alle elf
NHL-Spiele vom 22./23.12. zugeordnet; 3/7 Spieltage, Vergleich weiterführen.
Fußball ab 80 % an neuen Tagen prüfen. Im Nachtlauf NBA-Frische und Volleyball
insbesondere Frankreich kontrollieren. Tennis: zuletzt 403 bei SofaScore und ESPN,
SportStatsAPI nicht eingerichtet. Zugriff Euro-Hockey weiter eingeschränkt.

[RisikoBet v4](docs/audits/2026-12-22-risikobet-auswahl.md): drei von 55 Paaren
entschieden, alle mit Marktwechsel. Identische Märkte gesondert auswerten.
[Abrechnung #234](docs/audits/2026-12-22-risikobet-heimvorteil.md):
offene Zuordnungen prüfen. Heimvorteil in 897 Spielen getestet, keine Änderung.

### Weiterhin offen aus dem Volleyball-Release

Basis c6fa298 (#232). [Volleyball: Satzverteilung bei festem Markt](docs/audits/2026-12-22-volleyball-feste-maerkte.md).
Neue Tagesdateien v2: korrigierte 3:0- und 3:2-Chance, unverändertes
Spielprofil, Sieger und erster Satz. Bestehende v1 nicht umrechnen.
2.007 Spiele, Brier der sechs Endstände 0,74510 → 0,74008,
weiter 1.420 Haupttreffer. 455 Tests je Preisregel grün. Den
[gekoppelten Wechsel zu strengeren Linien](docs/audits/2026-12-22-volleyball-satzverteilung.md)
nicht übernehmen. Nach regulärem Lauf v2 und Karte/Beleg vergleichen,
Italien auf neuen Tagen beobachten. Kein Extrascan oder Backup.

[Volleyball: Favoritensieg vor Außenseiter +1,5](docs/audits/2026-12-22-volleyball-favorit.md).
Live mit #232: auf denselben 424 Spielen 275 statt 209 Treffer. Nur die
Reihenfolge geändert. Unveränderte Schätzungen und Preisregel, keine historischen
Quoten. 384 Tests pro Preisregel. Bestehende Belege nicht umschreiben.
Nach dem nächsten regulären Tageslauf prüfen, ob die neuen Hauptmärkte
und echten Anzeigen übereinstimmen. Sieger gegen +1,5 auf neuen Tagen prüfen.
Lokale Preisdiagnose und Handball-Arbeit im Worktree sportvergleich-20261222
bleiben getrennt; nicht Teil dieses Releases.
[Live, Volleyball und Nachtlauf](docs/audits/2026-12-21-live-volleyball-nachtlauf.md).
Seit dem letzten Detail am 12.12. 22:01 keine Live-Abrufe. Nur beim echten
Öffnen prüfen; kein Hintergrundscan. Archivfehler melden den Fehlertyp.
Volleyball: sechs Spielpläne am 22.12. im Archiv, v2-Nachweis noch offen.
Nachtlauf: Basketball-Fehler zwischen US-Spieltag, Vorschau und Ergebnisplatz
getrennt. Nach veralteter Antwort aktueller US-Tag ohne Datumsparameter,
unverändert höchstens vier reguläre Abrufe. Am 22.12. laut Morgenprüfung
vier erfolgreiche Abrufe, darunter sieben Endstände im vierten Abruf.

[Handball-Linien und Rolltest](docs/audits/2026-12-21-handball-linien.md).
Handicap und Teamtore als Modellalternativen in allen fünf Ligen. Unverändertes 1X2.
Ab dem nächsten regulären Lauf mit passenden Spielen: eingefrorene Prognosepaare
pro Liga gegen den bisherigen Heim-/Gast-Vergleich auswerten (line_comparison;
Details: python -B handball_line_study.py --prospective). Noch keine neue
Spielkarte im gespeicherten 36-Stunden-Fenster; erste echte Anzeige nachprüfen.

[Sportbilanz und Prüfungen](docs/audits/2026-12-21-sportbilanz.md).
Reguläre Hauptkarten aller Seiten und tatsächlich dargestellte Karten getrennt
auswerten. Handball und Volleyball bleiben Modellkarten. Keine rückwirkende
Aufwertung der früheren Erstseitenbelege. NHL-Prüfung ab 20.12. 09:46 mit
ursprünglichem Nenner fortsetzen, Entscheidungen nach REG/OT/SO aufschlüsseln.
Keine NHL-Regeländerung. Die
Fußball-Hervorhebung ab 80 % aus #227 bleibt unverändert.

Betrieb nach Merge/Deploy: beim nächsten regulären Lauf neue Seitenbelege,
NBA-Endstände aus dem vierten Abruf und Volleyball-Ligenstatus prüfen.
Am 22.12. vor der Umstellung 19 Volleyballkarten für heute und morgen gelesen.
22.12. 09:25 Zürich: fünf Nachtspiele und die drei vorab markierten NHL-Spiele
separat auswerten. Keine zusätzlichen Scans, Backups oder Änderungen am Timer.

### Früherer Stand vom 11.12.2026

**EuroLeague:** Wettfinder-Karten schreiben geprüfte Clubnamen im Titel,
in der Auswahl und in den Begründungen aus. Kennungen für Modell,
Quoten und Abrechnung bleiben unverändert.
[Quelle und Prüfung](docs/audits/2026-12-11-euroleague-klarnamen.md).

**Kartenbegründungen:** Der Wettfinder übernimmt passende, vor der
Berechnung belegte Fußballergebnisse aus dem gespeicherten Tagesstand.
Teamtore zeigen Trefferhäufigkeiten für beide Teams; das Gegenrisiko steht
getrennt von einem tatsächlichen Contra. Handball erklärt den modellierten
Torabstand auf Basis der Ligaergebnisse. Modelle und Tippauswahl bleiben gleich.
[Prüfbeispiele und Abnahme](docs/audits/2026-12-11-kartenbegruendung.md).

**Live-Wettfinder:** Bei gültiger, aktueller Spieluhr vor Minute 15 zeigt
BetBoy «Noch zu früh für einen Live-Tipp». Ab Minute 15 gehört tatsächlich
fehlendes xG nur in die Spielstatistik des ausgewählten Spiels. Modell,
Ticker-Takt und Tippbelege bleiben unverändert.
[Anzeigeregel und Regression](docs/audits/2026-12-10-live-xg-anzeige.md).

**Wettfinder: unbestätigte Europapokal-Prognosen** bleiben bei allen
betroffenen Spielen im geschlossenen «Modellvergleich». Der Preisfilter
befördert keinen Ersatzmarkt aus einer nicht bestätigten Modellbasis.
Kein Merken, Promo-Angebot oder neuer Haupttipp-Beleg für diese Prognosen.
Die bereits gespeicherten Prognosen und Quotenregeln bleiben unverändert.
[Vertrag und Abnahme](docs/audits/2026-12-10-europapokal-modellvergleich.md).

**Produktionsaudit und Reparaturen:** [Befund](docs/audits/2026-12-10-produktionsaudit-auswertung.md).
Die Tennis-Fehlerdiagnose erhält Ursache und HTTP-Status beider Quellen
beim Doppel-Ausfall; Ablauf, Abrufe und Fehlerstatus bleiben gleich.
RisikoBet öffnet die Tennis-/E-Sport-Ergebnisdatei auch bei URI-Sonderzeichen
im Pfad weiterhin schreibgeschützt. Kein nachgewiesener Vorteils- oder
Modellwechsel. Offen: Anbieterantworten im nächsten Tennis-Lauf, Fußball
am 11.12. um 03:35 und erste echte Live-Eingabe für das Forschungsarchiv.

**Fußball-Nachtlauf:** Der Kontextplaner überspringt ausschließlich ausdrücklich
nicht validierte RisikoBet-Transferzeilen mit `validation: null`. Am 10.12.
blockierte gerade so eine Partie den weiteren Ablauf. Die gespeicherten
Prognosen, Tipp- und Quotenregeln bleiben unverändert. Je 264 gezielte Tests
unter `floor` und `gate` bestanden. Seit 10.12. 09:15 Uhr mit `c1a7d45`
live. Der fachliche Gesamtlauf steht noch aus.
[Nachweis](docs/audits/2026-12-10-fussball-nachtlauf-pool.md).

**Team unter 2,5:** [Archivvergleich](docs/audits/2026-12-10-heimteam-drei-plus-tore.md).
Auf gerenderten Hauptkarten 9/17 Treffer am 7.–9.12.; im Modellarchiv
gab es den jüngsten 3+-Ausschlag vor allem bei Heimteams. Drei ältere
Zeitblöcke zeigen das nicht. Keine Änderung an Modell oder Marktfreigabe.

### Vorheriger Release #201

**Live-Ticker: Messwerte für den Backtest.** Reguläre Live-Detailpakete
liefern pro Team Schüsse, Schüsse aufs Tor und Ecken mit Spielminute.
Das separate begrenzte Forschungsarchiv verknüpft dazu belegte reguläre
Endstände und Endecken aus dem Ticker oder der ohnehin laufenden Abrechnung.
Keine neuen API-Aufrufe, kein neuer Timer, keine Änderung an den Live-Tipps.
[Vorab festgelegte Prüfung](docs/audits/2026-12-05-live-tore-ecken-datenerfassung.md).

### Vorheriger Release #200

**Wettfinder: NHL-Klarnamen.** Spieltitel und Siegerauswahl verwenden die
ausgeschriebenen Teamnamen, wenn die native NHL-Team-ID und das Kürzel im
geprüften Identitätskatalog übereinstimmen. Modellwerte, Quoten und Belege
bleiben unverändert.

**Live-Modelle (Offline-Prüfung):** Die Rechenproben für Tore aus Schüssen
und Schüssen aufs Tor sowie für Ecken aus Eckballtempo und Restzeit bestehen
synthetische Tests. Im geprüften Produktionsarchiv gab es für beide Modelle
keine geeigneten Paare aus Live-Messung und Endergebnis; keine Aktivierung.

### Wettfinder-Seitennavigation

**Wettfinder-Seitennavigation:** Bei mehreren
Seiten stehen die Seitenzahlen und Sprünge zur ersten, vorherigen, nächsten und
letzten Seite synchron ober- und unterhalb der Spiele. Das Seiten-Dropdown
entfällt. Spielreihenfolge, Kartengruppierung und Preisregeln bleiben unverändert.

### Vorheriger Release #198

**Wettfinder-Karten und Alt-Regressionen:** Die Hauptauswahl bleibt offen;
«Weitere Tipps» enthält die Alternativen. Kontext, Form, Hinweise und
die Kombimarkt-Modellübersicht teilen sich «Analyse anzeigen». Kein Wechsel
der Reihenfolge, Modellierung oder Quote. Die 14 auf `main` reproduzierten
Tests prüfen wieder die geltenden Verträge für NBA-Zeitraum, Hockey- und
Quotenzuordnung, 15K, Doublebet, Quoten-Abschlusszeit, Updater und Tennis.
Die neue CI-Regression führt diese Fälle bei jedem PR aus. Im Tennis-Vorfilter
werden beschädigte Modell-Metadaten pro Zeile zurückgehalten, ohne gültige
Nachbarspiele zu verwerfen oder auf gerundete Werte zurückzufallen; das
Journal protokolliert nur die Anzahl der verworfenen Zeilen.
Kein Backup oder Extrascan; die Basketball-Nachprüfung bleibt am 06.12. um 04:45 CET.

### Vorheriger Release #197

**Wettfinder-Spielkarten:** Pro Spiel bleibt die erstplatzierte Auswahl
sichtbar; die Alternativen samt Merken-Aktion stehen unter «Weitere Tipps».
Modelle, Prüfregeln und die Reihenfolge der Spiele bleiben unverändert.
**RisikoBet Basketball:** Der Nachtlauf am 05.12. veröffentlichte null
Basketball-Snapshots (`source_failed:RuntimeError`). Der gespeicherte
ESPN-Historienfehler 403 vom 04.12. belegt nicht die Ursache am 05.12.
Fehler beim bestehenden Spielplanabruf von ESPN und EuroLeague werden nach
Ausrollen dieses Patches mit Zeitraum und Status im Dienstjournal erfasst,
ohne Nutzdaten oder zusätzliche API-Abrufe. Beim nächsten regulären Lauf
Journal und Basketball-Snapshots gemeinsam prüfen.

**Release-Prüfung:** Vollsuite offline (18.005 Fälle): 17.882 bestanden,
99 übersprungen, 24 fehlgeschlagen. 14 Abweichungen wurden auf identischer
`main`-Basis wiederholt, neun bestanden im Einzelreplay auf beiden Ständen
und ein Speicherreserven-Test nach Freigabe eigener temporärer Testdateien.
Die betroffenen 674 Tests bestanden je unter `gate` und `floor`. Keine
Änderung anderer Fachpfade oder Ausblendung von Vollsuite-Fehlern.

[Handball-Nachtlauf unabhängig vom Hauptlauf](docs/audits/2026-12-05-handball-nachtlauf.md):
Bei einem abgeschlossenen, aber fehlerhaften Wettfinder-Lauf bleibt die
reguläre Handball-Aktualisierung möglich. Ein echter Abbruch sowie die
bestehenden Zeit- und Anbieterlimits bleiben wirksam; der Hauptlauf meldet
seinen Fehler weiterhin. Kein Nachholscan, keine Änderung der Zeitpläne.

[Live-Tipps aus der jüngsten Spielphase](docs/audits/2026-12-04-live-juengste-phase.md):
Der Live-Ticker vergleicht alle unterstützten offenen Märkte ohne Vorabprognose.
Sieg und gleichwertiges −0,5-Handicap werden nur einmal gewertet.
Der aktuelle Spielstand bleibt im Vergleich gleich; ohne belegte Veränderung
in der jüngsten Phase gibt es keinen neuen Tipp. Ein späterer Anpfiff ist
kein Ausschlussgrund: Maßgeblich sind belegte Live-Spielminuten. Die Anzeige
unterscheidet laufende Sammlung, fehlende Statistik und widersprüchliche
Live-Daten vom geprüften Spiel ohne Tipp. Der 5-/1-Minuten-Abruf
bleibt unverändert. Kein Extrascan, Backup oder Eingriff in die 3er-Auswertung.

**Promo-Filter (Wettfinder → Ansicht):** «Prämie sammeln» filtert
Fussball-Einzelwetten und 2er-/3er-Kombis ab 1,50 **pro Tipp**,
mit CHF 20 Echtgeld als Mindesteinsatz pro Schein. Kombis
enthalten unterschiedliche Spiele beim selben Buchmacher;
ihre Gesamtquote ist nur das Produkt der gespeicherten Einzelquoten.
«Freiwette einsetzen» bleibt auf Einzelangebote von 1,80 bis 3,00
beschränkt. Beide Modi lesen nur vorhandene, spielfest zugeordnete
und zeitlich belegte Angebote. Sie buchen keine Wetten und bestätigen
keine Aktionsberechtigung. Doublebet, Modellwahrscheinlichkeiten,
Tipplisten, die separate 3er-Studie und reguläre Jobs bleiben unverändert.
Kein Extrascan oder Backup.

[Handball: sichtbare Modellprognosen und Anzeigebelege](docs/audits/2026-12-02-handball-sichtbarkeit.md):
Die Karten hängen nicht mehr von einem 1X2-Angebot ab und bleiben reine
Modellprognosen. Die Bilanz zählt neue, tatsächlich ausgegebene Handballkarten,
nicht den internen Modellpool. Preise, Aufrufbudget und andere Sportarten
unverändert. Keine Rückdatierung und kein Extrascan.

[Europapokal-Kombis und europäisches Hockey](docs/audits/2026-12-02-uefa-kombis-hockey-historie.md):
Neue Tageskombis übernehmen keinen explizit unvalidierten Heimatliga-Transfer.
Wettfinder-Modelle und Originalscheine unverändert. DEL, National League,
SHL und Liiga: Saison korrekt, Historie vom API-Hockey-Zugang verweigert;
kein Ersatz mit alten/anderen Ligadaten. Keine neuen Anbieterabrufe.

[Quotenfreie Kombiprüfung und Treffer je Segment](docs/audits/2026-12-02-quotenfreie-kombis.md):
Der getrennte Archivvergleich von 18 Originalscheinen (25.11.–01.12.)
liefert keine Freigabe für den neuen Filter: 7 perfekte Scheine im Ist,
keine verbleibende Kombi bei der strengen Prüfung. Die Berichte können
regelkonform erneut auf spätere abgeschlossene Tage angewandt werden.
Die laufende Auswahl bleibt unverändert, es ist kein Freigabeartefakt aktiv.

[Tageskombis: kurze Scheine zuerst](docs/audits/2026-12-02-tageskombis-kurz.md).
Neue 4er–6er nur nach einem 3er desselben Tags und ohne schwächeren
Einzeltipp als dessen schwächster Auswahl; keine Spielwiederholung.
Der 3er steht vor den optionalen längeren Scheinen. Die Auswertung zählt
Einzeltreffer, komplett getroffene Scheine und Scheine mit genau einem
Fehltipp getrennt. Schon veröffentlichte Scheine bleiben unverändert.

### Fußball-Kombimärkte vom 01.12.2026

[Fußball-Kombimärkte](docs/audits/2026-12-01-fussball-kombimaerkte.md):
98 definierte Resultat-Kombis werden im regulären Wettfinder-Lauf aus der
vorhandenen Torverteilung berechnet und getrennt je Spiel als Modellübersicht
angezeigt. Echte Preise nur bei exakter Bindung und ab 1,20; keine zusätzlichen
Abrufe und keine Aufwertung zu Tipps ohne getrennten Qualitätsnachweis.
Ein ausdrücklich gestarteter erster Wettfinder-Lauf erzeugt die neue
Kombimarkt-Datei auch dann, wenn Fußball für den Tag vor dem Release
schon abgeschlossen war; Timer und Fehler-Wartezeit bleiben unverändert.
BetBoy erkennt die nachgewiesenen API-Football-Vorabformate für
[Resultat & BTTS sowie Resultat & Gesamttore](docs/audits/2026-12-01-kombiquoten-native.md).
Der reguläre Quotenlauf protokolliert jetzt getrennt, ob diese Markttypen
geliefert wurden und ob eine exakte Auswahl daraus bepreist werden konnte.
Auch ein ohnehin fälliger RisikoBet-Preisabruf kann Kombiquoten auswerten,
wenn gespeicherte Wettfinder-Modellzeilen dasselbe Spiel, denselben Termin
und die Teamrollen eindeutig belegen. Keine zusätzliche Abfrage.

### Abrechnung und Marktbindung vom 01.12.2026

[Abrechnung und Marktbindung](docs/audits/2026-12-01-sportabrechnung.md):
Torbereichspreise bleiben an Termin und Teamrollen gebunden; der N1-Import
verwechselt Einzelmärkte nicht mit Resultat-Kombis. Defekte Tenniszeilen
werden einzeln ausgeschlossen, Satzabrechnungen validiert und geschützt.
Separater Hinweis auf unvollständige Basketball-/Hockey-Daten im jeweiligen
Sportfilter. Verifizierte Endstände und Spielrevisionen werden nur dem
zutreffenden Modellbeleg zugeordnet. Keine neuen Sportabrufe oder Programme
zur Ergebnisbeschaffung, keine Änderung an Modellen, Quotenuntergrenze oder
Freigaben.

### E-Sport-Release vom 01.12.2026

[E-Sport-Audit und technische Reparatur](docs/audits/2026-12-01-esports-audit.md):
Verifizierte Termin-, Gegner- oder Best-of-Änderungen nehmen die veraltete
Auswahl aus Wettfinder und RisikoBet, ohne den Erstbeleg umzuschreiben.
Fehlerhafte historische Serien und Forfaits zählen nicht als gespielte Siege;
Quotenbudget-Abbrüche täuschen keine frische oder vollständig leere Abdeckung vor.
Ein vergleichbarer Elo-Ansatz mit Zeitgewichtung wird im bestehenden Tageslauf
parallel gemessen; Modellwerte, öffentliche Freigaben und API-Takte bleiben
unverändert. Kader-, Map- und Formeffekte sowie Marktvorteil bleiben bis zu
passenden, unabhängigen Vergleichsdaten offen.

### Voriger Stand: 30.11.2026

[Wettfinder-Übersicht und Folgetag](docs/audits/2026-11-30-wettfinder-vielfalt.md):
Sieger-/Doppelchance- und andere Sportauswahlen direkt nach Anpfiff,
„Ab 70 %“ separat. Tennis-Folgetag liest zulässige Modelle als reine Vorschau;
der reguläre E-Sport-Lauf berücksichtigt heute/morgen im bestehenden Budget.
Keine Modell- oder Quotenfreigaben gelockert. Neue Prognosen erst nach den
regulären Läufen; keine zusätzlichen Scans oder Backups.

[Wochenend-Nachprüfung](docs/audits/2026-11-30-wochenende-nachpruefung.md):
Stand `fd8c15c` bestätigt. Lokal: interne Live-Paarmessung (aus, bis explizit
aktiviert), trennscharfe Hauptkarten- und Doppelchance-Auswertung sowie
Doublebet-Archivtest. Keine Änderung der Auswahlregeln oder der Anzeige.
Offen: prospektiver Live-Vergleich und erster echter Handball-Quotennachlauf;
Doublebet-D1-Stichprobe unter Mindestumfang. Kein neuer Produktionsrelease.

### Handball-Release vom 29.11.2026

[Handball-Quoten-Nachlauf](docs/audits/2026-11-29-handball-quoten-nachlauf.md):
Einzelgründe im Nachtlauf, danach im bestehenden Quotenlauf höchstens zwei
gezielte Nachprüfungen für gespeicherte Spiele. Modell, 1,20-Grenze und erste
Preisbelege bleiben unverändert. Die Offline-Studie für Torlinien und Handicaps
umfasst 97 vergleichbare November-Spiele, aber noch keine belastbaren
Liga-Intervalle und keine Marktpaare. Diese Märkte bleiben nicht öffentlich.

### Wettfinder-Release vom 29.11.2026

[Torbereich-Vergleich](docs/audits/2026-11-29-torbereiche-vergleich.md):
„Bester je Wettart“ vergleicht Torbereiche nach Torseite und Breite, nicht
größere gegen enthaltene kleinere Bereiche. Die 70-%-Übersicht bleibt gleich;
bei ausgefilterten Handball-Karten verweist sie auf den eigenen Sportfilter.
Fehlender Preisbeleg wird nicht als nachweislich tiefe Quote bezeichnet.
Der [Auswahlketten-Audit](docs/audits/2026-11-29-wettfinder-auswahlkette.md)
ergänzt den verlorenen Torbereich-Preisbeleg und die Rotation der
Hockey-/Basketball-Quoten unter unveränderten Limits. Native Teamtorlinien
aus ohnehin erhaltenen Seiten können 1–3 stützen, ohne eine Quote vorzutäuschen.
Release-Branch `codex/torbereiche-vergleich-20261129`, PR #178. Kein
Extrascan oder Backup. Die getrennten Live-,
Kombi- und Audit-Branches bleiben unverändert (`12cd3bc`, `c773365`, `3dcfa53`).

### Voriger Stand: 27.11.2026

[Doppelchance-Audit](docs/audits/2026-11-27-doppelchance-tippentstehung.md):
Die Wettfinder-Karte nennt Heim/Gast und Remis im Klartext. Den vollständigen
Split liefert nur dieselbe exakt gebundene Modellrechnung; beim alten Bestand
bleibt die belegte Gesamtchance mit Gegenrisiko sichtbar. Eine Doppelchance
gegen den wahrscheinlichsten Einzel-Ausgang bleibt als Alternative, ist aber
mit belegter 1X2-Verteilung kein Haupttipp oder Highlight. Der reguläre
Vormatch-Abrechner hält widersprüchliche Endstände oder Spiel-IDs offen.
Keine Modell-, Quoten-, API-Takt-, Backup- oder Schema-Migration.

### Voriger Stand: 26.11.2026

[Live ohne Vorabprognose](docs/superpowers/plans/2026-11-26-live-ohne-vorab.md):
Der automatische Ticker wertet alle unterstützten offenen Fußballmärkte mit
geprüften aktuellen Spieldaten aus, auch für UEFA-Spiele ohne Vorabzeile.
Kein neuer Abruf, Timer oder Backup. Die öffentliche Ausgabe bleibt eine
unkalibrierte Modellschätzung; ältere Live-Belege behalten ihre Version.
Lokal 733 Tests je Preisregel bestanden (je ein Skip); unabhängiger Gegencheck grün.

[Doppelchance-Formvergleich](docs/audits/2026-11-26-doppelchance-ligen.md):
Der reguläre Fußballlauf hält die bereits berechneten 1X2-Chancen mit und ohne
die 25-%-Formmischung kompakt nebeneinander fest. Die Ergebnisabfrage bleibt
unverändert; nur ohnehin belegte 90-Minuten-Endstände fließen in den internen
Ligabericht ein. Produktionsmodell, Anzeige und Quotenregeln sind unverändert.
Erste echte Paare und Endstände beim nächsten fälligen regulären Lauf prüfen;
keine Modellumstellung allein aufgrund der Diagnose.

### Voriger Stand: 25.11.2026

Produktion nach letzter Release-Prüfung: `37711a9` (#173), ohne Änderung der
Top-Tipp-Regel. [NHL-Prüfung](docs/audits/2026-11-25-nhl-top-messung.md):
84 archivierte Spiele vom 12.–24.11., davon 8 Modellfavoriten ab 70 %,
noch kein passender Preisbeleg zur ersten Prognose. Abnahme der neuen
Preisaufnahme im planmäßigen Lauf offen.

[Sportarten-Audit außerhalb NHL](docs/audits/2026-11-25-sportarten-ausserhalb-nhl.md)
und Reparaturbranch `codex/sportdaten-reparatur-20261125`: Native
Hockeyquoten sperren widersprüchliche Team-/Liga-Bindungen auch im Cache,
in alten Zeilen und bei Abrufpause. E-Sport speichert Anbieterzeit und
Abruf getrennt; reine Abrufbelege zählen nicht als Ausführung.
NBA berücksichtigt beide lokalen Datumsbereiche und verwendet bei
bestätigtem Monats-HTTP-400 einen begrenzten Tagesabruf im selben Job.
Europäische Hockey-Saisonhistorie fehlt weiterhin: vier bestätigte
Tarifablehnungen für 2026, null Resultate. Liga-Diagnose am bestehenden
Pfad ergänzt. Abnahme von NBA-/E-Sport-Daten im regulären Lauf offen.
Keine neuen Modell- oder Tippgrenzen; Cricket bleibt ausgenommen.

[Handball-Europa](docs/audits/2026-11-25-handball-europa.md):
fünf Herrenligen über API-SPORTS, eigener Wettfinderfilter. Live-Prüfung:
450 Endstände zur Modellbildung, drei Prognosen, eine sichtbare Auswahl,
null abgerechnete Marktpaare. Auf `codex/handball-audit-fixes-20261125`
Quotenzeit am Empfang, unveränderte Altbelege und neuer Prognosestand bei
bestätigter Verlegung, strenger gepaarter Marktvergleich. Form und Remis
werden ohne Quoten getrennt untersucht; kein bewiesener Modellvorteil,
keine Produktionsumstellung, kein TOP oder Schein. Der reguläre Lauf
stellt allein den kompakten Studieninput bereit.
591 gezielte Regressionstests je Preisregel und Ruff bestanden.

### Voriger Stand: 24.11.2026

Live-Fußball: Der Ticker vergleicht 54 Auswahlen aus Tor-, Ergebnis- und
Handicap-Märkten. Vor Minute 15 kein Tipp; danach mindestens 55 % Modellchance
und 5 Prozentpunkte Zugewinn gegenüber demselben Spielstand zur selben Minute
ohne Live-Beobachtungen. Automatischer Fokus nach diesem Zugewinn. Das ist
eine Anzeigeregel, kein Nachweis für Wettvorteil. Vormatch-Berechnungen,
Anbietertakt und manuelle Rotkarten-Suche unverändert.
[Prüfbedingungen und Release-Abnahme](docs/audits/2026-11-24-live-klare-signale.md).

### Voriger Stand: 23.11.2026

Wettfinder: optionale Ansicht „Bester je Wettart“, je Spiel und Marktgruppe
höchste Modellchance aus dem bereits angebotenen, kohärenten Katalog. Eigener
Anzeige-Regler (standardmäßig 0 %, keine zusätzliche Schwelle); Übersicht 70 %
und Tennis-Seitenbox unverändert. Eigene Kategorieauswahl und Seitennummern.
Keine neuen Haupttipp-Belege durch den alternativen Filter. Keine Änderung an
Modell, Quotenprüfung, Scheinregeln, Joblauf oder Anbieterabruf.

Tageskombis: Neue öffentliche Scheine verwenden jede Partie nur einmal über
alle Größen und begrenzen gleiche Marktgruppen auf 2/2/2/3 Positionen.
Originalscheine sowie Modell, Preisregel und interne Vergleichssuche bleiben
unverändert. Bereits alle vier Scheine für den 23.11. um 03:48 CET gespeichert;
neue Spieltagsauswahl erst nach Release im nächsten regulären Tageslauf.
Marktvielfalt der Hauptkarten: 68/87 Fußball-Haupttipps vs. 340/903
verfügbare Fußballmärkte waren reine Torlinien (20.–22.11.).
[Auswertung und Ursachen](docs/audits/2026-11-23-fussball-marktvielfalt.md).
Unabhängig davon: erste produktive Tagesdatei für den Live-Vorabpfad #164
bleibt eine getrennte Abnahme.

### Voriger Stand: 22.11.2026

Live: #162 (`48534ee`) liefert die Stadionstatistiken und bislang Vorabwerte für
20 Fußballspiele. Folgekorrektur auf `codex/live-alle-modellierten-spiele`, nicht deployed:
Der Tageslauf übergibt für jedes geeignete modellierte Ligaspiel ein Torpaar,
unabhängig von den öffentlichen Marktkarten. Die letzte reine VPS-Dateiprobe
um 18:16 CET ergab mit dem neuen Leser 37 statt 20 Spielgrundlagen, keine
Zählung von Tipps. Grenzen, Teststand und ausstehende Produktionsabnahme:
[Prüfbeleg](docs/audits/2026-11-22-live-fussball-alle-modellierten-spiele.md).

Vorheriger Produktionsstand am 22.11. um 16:35 CET: `9a3e5bd`, mit
Ladezustand (#159) und Live-Entwurf 3 ([PR #160](https://github.com/xantharu123-png/btts-pro-analyzer/pull/160)).
Die Ligaübersicht und die Details zeigen bestätigte Platzverweise pro Team mit Minute,
auch ohne Tipp. Explizite Bankkarten werden gekennzeichnet und begründen keine Überzahl.
Der normale Scanner berücksichtigt auch die Gelb-Rot-Minute; Gruppendaten nutzen für
beide Schätzer dieselbe Halbzeituhr. Auswahlmärkte und Schwellen bleiben unverändert.
Produktionsnachweis für diese frühere Version: [Release-Beleg #161](https://github.com/xantharu123-png/btts-pro-analyzer/pull/161).

Der vorherige Release #156 (`c7c6f23`) enthält den Ticker
aus #155 sowie Liga-Cache und Anstoßanzeige aus #154. Die Ligaprüfung
holt nur die Abdeckung je Saison; sie ersetzt keine Abfrage von Ausfällen,
Aufstellungen oder Quoten. Im Betriebsjournal nach Füllen des Caches: 16
verschiedene Liga-/Saisonabfragen für 32 Shadow-Kontextprüfungen.

Budgetkorrektur (`codex/football-budget-reconcile-20261122`): Am 22.11. um
13:02 CET bestätigte das Journal 1.040 Fußballabrufe, 6.460 Rest beim Anbieter,
aber nur 1.971 in BetBoy. Nahe 00:00 UTC stammten die ersten Restzähler noch
vom Vortag. Normale Spielantworten dürfen den Rest nicht erhöhen. Sperrt eine
widersprüchliche Schätzung die Hintergrundreserve, prüft der nächste fällige
Shadow-Lauf das Anbieterkonto höchstens einmal je UTC-Tag, ohne neuen Timer
und ohne Sportscan. Ein unbestätigter Kontostand lockert die Sperre nicht.
Der reguläre Lauf um 13:32 CET bestätigte 6.417 Abrufe Rest beim Anbieter,
6.416 lokal statt zuvor 1.928. Der Live-Tab unterscheidet Reserve, eigenes
Tageslimit und fehlende Daten.
Kein grüner Gesamttest behauptet: der bekannte unabhängige Hockeyfehler
steht unten. Aktueller Prüf- und Freigabestand: `TODO_AKTUELL.md`.

Neuer Stand auf `codex/live-automatische-auswahl`: Die Live-Seite nutzt die
Inhaltsbreite ohne Wettartwahl oder Prozentregler. Sie öffnet den wahrscheinlichsten
unter den unterstützten aktuellen Modellvorschlägen. Die Spielstandliste bleibt
chronologisch, ein angeklicktes Spiel bleibt im Fokus; Rückkehr zur Automatik per
Knopfdruck. Kandidatenbildung und Anzeige nutzen denselben Spielstand. Kein
zusätzlicher Anbieterabruf; Merge und Deployment separat nachweisen.

Live-Ladeanzeige (`codex/live-ladezustand`, auf Basis des veröffentlichten
PR #157): Ohne gültigen Spielstand zeigt die Oberfläche beim Abruf „Live-Spielstände
werden geladen …“. Eine leere Liste ist erst nach einer erfolgreichen Suche
ein Ergebnis. Gleichzeitige Zuschauer teilen sich denselben Abruf.

Fußball-Liveticker: Ein geöffneter, berechtigter Live-Tab stößt die Spielsuche
(5 Minuten) und gruppierte Spielstände (1 Minute) an. Ohne Zuschauer erfasst
der Statistikdienst alle zwei Minuten nur bereits bekannte Paarungen.
Zusammen höchstens 500 Live-Abrufe pro UTC-Tag; Sportjobs und Reserve gehen vor.
Score und Modellbeleg werden getrennt: unpassende oder alte Daten erzeugen keinen
Tipp. [Plan und Abnahme](docs/superpowers/plans/2026-11-22-live-ticker.md).
Ein synthetischer Test ist kein Nachweis für einen echten laufenden Anbieterstand.

„Kombis des Tages“: Der einzige Balken zeigt **Ø Modellchance je Einzeltipp**, den
Durchschnitt der gespeicherten Einzelchancen (heutiger 3er: 83 %). Er ist keine
Gewinnchance des gesamten Scheins. Fehlt eine gemeinsame Buchmacherquote, steht kein
Platzhalter unter dem Schein. Auswahlen, Preisprüfung und intern geprüfte Kombireferenz bleiben unverändert.

Rechte Spalte „Deine Wetten“ ([PR #151](https://github.com/xantharu123-png/btts-pro-analyzer/pull/151)):
Doublebet (heute und Vorschau), Tennis und Tageskombis zeigen den Markt mit Mannschaft,
Spieler oder Spielbezug. Beispiel aus dem Originalschein: **FC Augsburg: Unter 2,5 Tore**;
bei Konyaspor–Beşiktaş betrifft die Doublebet-Linie die Eckbälle von Konyaspor.
Die Beschriftung ändert weder Modellergebnisse noch Reihenfolge, Quoten oder gespeicherte Scheine.
Prüfung: alle 96 Fußball-Marktschlüssel; eigene Anzeige- und Archivtests für die rechte Spalte.
Unabhängig davon bleiben lokal der Eishockey-Test `test_native_conflicting_role_ids_fail_before_any_request`
und unter explizitem `floor` zwei ältere Quotenanzeige-Erwartungen der Hauptkarte offen
(`test_second_market_stays_visible_without_repeating_the_whole_match`,
`test_card_first_level_shows_minimum_odds_and_price_status`). Diese Änderung betrifft keine dieser Funktionen.

Fußball-Live: [interner Nachweis für tatsächlich angezeigte Auswahlen](docs/audits/2026-11-21-live-tippbilanz.md), keine Bilanz oder Erfassungsmeldung im Kundentab. Die Korrekturen aus `88be814` an Ereignisabruf und Abrechnung bleiben bestehen. Frühere Anzeigen ohne gespeicherten Beleg werden nicht rückwirkend gezählt.

Festgehaltene Referenz: `363ed54` ([Referenz-Tag](https://github.com/xantharu123-png/btts-pro-analyzer/tree/betboy-referenz-2026-11-21)); PR #144 und #145 sind enthalten. Der separate [Referenzbericht](https://github.com/xantharu123-png/btts-pro-analyzer/blob/4b43265897e816651d5221ca5c24c61be76ce033/docs/audits/2026-11-21-wettfinder-referenz.md) enthält die 14 Freitagsbelege und die Regeln für faire Vergleiche.
PR #147 ist seit 12:16 CET als `6a8ab15` live. Die nachfolgende Korrektur macht die ursprünglich gewünschte Tagesauswahl direkt unter „Deine Wetten“ sichtbar: bis zu je ein 3er, 4er, 5er und Jackpot-6er samt Vorab-Modellschätzung. Keine versteckte Anlaufphase, kein Einsatz, keine zusätzlichen Anbieterabrufe. Ein begonnener Schein bleibt am Spieltag sichtbar, nicht als neuer Vorschlag. [Aktuelle Produktregel](docs/superpowers/specs/2026-11-21-tageskombis.md).

| Bereich | Status |
|---|---|
| Produktion (VPS) | `87f2434` live seit 18.11.2026 13:06 CET (Ratenlimit der Nebensportarten: höchstens neun Abrufe je Minute und Sportart, Hintergrundläufe warten nach einem 429 einmal 30 Sekunden, keine Einzelabrufe in eine Sperre, PR #141; mit dabei die Doku aus PR #140; No-Backup-Fast-forward von `b85e2d9`, Beleg `output/release-20261118-1/`; nie unter `555797b` zurückrollen); davor `b85e2d9` live seit 17.11.2026 21:17 CET (Wettfinder-Karte und Raster wie RisikoBet, zweite Runde, PR #139; mit dabei die Doku aus PR #136 und #138; No-Backup-Fast-forward von `d321d74`, Beleg `output/release-20261117-2/`; nie unter `555797b` zurückrollen); davor `d321d74` live seit 17.11.2026 13:44 CET (Nachtlauf veröffentlicht heute zuerst, Fussball für morgen folgt mit einem zweiten Schreiben, PR #137, Gesamtaudit Befund H5; No-Backup-Fast-forward von `fb38329`, Beleg `output/release-20261117-1/`; nie unter `555797b` zurückrollen); davor `fb38329` live seit 16.11.2026 09:15 CET (Kleinstaaten-Sperre: keine Unter-Tor-Tipps in Länderspielen gegen Kleinstaaten, PR #133; No-Backup-Fast-forward von `2b572e0`, Beleg `output/release-20261116-2/`; nie unter `555797b` zurückrollen); davor `2b572e0` live seit 16.11.2026 00:33 CET (Wettfinder: Kontext als kleine Zeile einmal je Spiel, PR #130; No-Backup-Fast-forward von `7f35c23`, Beleg `output/release-20261116-1/`; nie unter `555797b` zurückrollen); davor `7f35c23` live seit 15.11.2026 22:02 CET (Wettfinder im RisikoBet-Stil: offene Spielkarten mit RisikoBet-Zeilen, PR #129; No-Backup-Fast-forward von `d19e755`, Beleg `output/release-20261115-2/`; nie unter `555797b` zurückrollen); davor `d19e755` live seit 15.11.2026 14:36 CET (NHL-Spiele des Folgetags gehören bis 06:00 Uhr zum laufenden Tag, PR #127; No-Backup-Fast-forward von `7efa8f5`, Beleg `output/release-20261115-1/`; nie unter `555797b` zurückrollen); davor `7efa8f5` live seit 13.11.2026 22:12 CET (Nachtspiele: Fussballzeilen des Folgetags mit Anstoss vor 04:30 Uhr werden im Lauf davor als Evidenz gespeichert, PR #125; mit dabei das berichtigte Fallenfilter-Skript aus PR #123; No-Backup-Fast-forward von `9aee28d`, Beleg `output/release-20261113-1/`; nie unter `555797b` zurückrollen); davor `9aee28d` live seit 12.11.2026 08:44 CET (Doublebet nimmt A-Länderspiele ohne Verletzungsdaten auf, Policy v16; No-Backup-Fast-forward von `4f00d0f`, Beleg `output/release-20261112-1/`; nie unter `555797b` zurückrollen); davor `4f00d0f` live seit 11.11.2026 14:15 CET (Doublebet nimmt das Eishockey-Modell auf, Policy v15; Team-Quoten zuerst für Spiele mit Modell; No-Backup-Fast-forward von `555797b`, Beleg `output/release-20261111-3/`; nie unter `555797b` zurückrollen); davor `555797b` live seit 11.11.2026 09:02 CET (Doublebet/15K mit Morgen-Vorschau, Eishockey/Basketball/E-Sport mit morgen; No-Backup-Fast-forward von `544c299`, Beleg `output/release-20261111-2/`, das vorbereitete Release `-1` nur mit PR #114 wurde nie ausgerollt); davor `544c299` live seit 10.11.2026 21:04 CET (Wettfinder listet immer auch morgen; No-Backup-Fast-forward von `bae99ee`, Beleg `output/release-20261110-4/`); davor `bae99ee` seit 16:32 CET (NHL-Spielplan ab Vortag, Beleg `output/release-20261110-3/`; Quotenlauf 21:15: 6 von 6 NHL-Spielen zugeordnet, 12 Quoten von je 9 Buchmachern); davor `fa7205f` live seit 10.11.2026 14:32 CET (Wettfinder startet mit der Liste ab 70 %; No-Backup-Fast-forward von `5c3ada9`, Beleg `output/release-20261110-2/`); davor `5c3ada9` live seit 10.11.2026 11:43 CET (Ergebnisse auch in jedem Quotenlauf, Spiele der letzten 72 Stunden zuerst; No-Backup-Fast-forward von `0353dde`, Beleg `output/release-20261110-1/`; erster Quotenlauf 12:15 mit 155 Ergebnissen, Exit 0); davor `0353dde` seit 07.11.2026 20:54 CET (Shadow-Historien mit festem Namen, Budgetschutz ist Datenstatus; No-Backup-Fast-forward von `b5b082d`, Beleg `output/release-20261107-3/`); davor `b5b082d` seit 20:23 CET (Formstärke ist Produktionsbasis, Prognose-Version `legacy-form-strength-joint-calibration-v1`, Beleg `output/release-20261107-2/`); davor `c207b86` seit 09:16 CET (Wiederholung bei API-Timeouts, RisikoBet ohne Anpfiff-Abbruch, Beleg `output/release-20261107-1/`); davor `c8f8b22` seit 06.11.2026 10:38 CET (Formstärke ausgeschaltet mit Messskript, Beleg `output/release-20261106-1/`); davor `6cbdb4d` seit 05.11.2026 21:15 CET (Tennis-Tipps erst ab 60 % Modellchance, Plan-Schritt 7; Plan-Schritt 2 verworfen, Beleg `output/release-20261105-5/`); davor `45ab325` seit 18:03 CET (Ligastärke im Europapokal-Heimatliga-Transfermodell, Plan-Schritt 1, Beleg `output/release-20261105-4/`); davor `03ce254` seit 13:22 CET (Wettfinder-Schieberegler Mindest-Modellchance, Start 50 %, Beleg `output/release-20261105-3/`); davor `b9cedc4` seit 11:58 CET (Doublebet-Tageskontext gilt 24 Stunden, Beleg `output/release-20261105-2/`); davor `022eaaa` seit 07:55 CET (Folgetag listet auch einen Teilscan, Beleg `output/release-20261105-1/`); davor `88e28dc` seit 03.11.2026 14:52 CET (Doublebet statt 3 a day, Quote um 2,00, Policy v14, Beleg `output/release-20261103-5/`); davor `a0a4a76` seit 13:32 CET (15K je Spiel der wahrscheinlichste Markt mit Leg-Quote ab 1,25, Beleg `output/release-20261103-4/`); davor `9eddc5c` seit 08:44 CET (15K erst filtern, dann auf fünf kürzen, Beleg `output/release-20261103-3/`); davor `9c958f5` seit 08:06 CET (15K höchstens fünf Spiele, Ticketpool fünf Zeilen, Beleg `output/release-20261103-2/`); davor `963fe91` seit 07:07 CET (Tennisbox behält „Heute“, Beleg `output/release-20261103-1/`); davor `f5b2613` seit 02.11.2026 23:33 CET (66 Ligen und Wettfinder-Folgetag, Beleg `output/release-20261102-1/`); davor `edf4d6f` seit 01.11.2026 13:57 CET (Shadow-Tipps auf verschobene oder abgesagte Spiele ungültig, Beleg `output/release-20261101-2/`); davor `71dd528` seit 08:06 CET (Tennis-Live-Vorbereitung 512 MiB und 30 Minuten, Beleg `output/release-20261101-1/`); davor `7dd875f` seit 31.10.2026 10:05 CET (Shadow-Modellgrenze 70 %, Policy v12, Beleg `output/release-20261031-2/`); davor `472846d` seit 08:36 CET (Shadow-Tipps ohne Quote, Policy v11, Beleg `output/release-20261031-1/`); davor `caedd05` seit 30.10.2026 20:47 CET (Shadow-Altersgrenze 24 h, Policy v10, Beleg `output/release-20261030-3/`); davor `d43c81a` seit 20:08 CET (Shadow-Bewertung nach Gewinn/Verlust zur geholten Quote, Beleg `output/release-20261030-2/`); davor `fd29323` seit 30.10.2026 09:22 CET (Shadow-Mindestquote 1,30, Policy v9, Beleg `output/release-20261030-1/`); davor `0d9a4e8` seit 29.10.2026 14:43 CET (Shadow-Altersgrenze 12 h, Policy v8, Beleg `output/release-20261029-1/`); davor `8c28a34` seit 28.10.2026 11:02 CET (Massnahmen 4, 7, 9 und No-Vig-CLV, Beleg `output/release-20261028-3/`); davor `94d0812` seit 07:12 CET (Shadow-Schlussquote letzter Marktstand, Policy v7, Beleg `output/release-20261028-2/`); davor `a0747a4` seit 00:32 CET (Tennis-Exit, Beleg `output/release-20261028-1/`); davor `ff8f0df` seit 25.10.2026 23:58 CET (Release 9, No-Backup-Fast-forward von `68235ec`; Release 8 `68235ec` um 23:25 mit byte-geprüfter Unit-Installation von `49d43ef`; Belege `output/release-20261025-8/` und `-9/` ausserhalb Git); Massnahme 3 (Budget als Aufschub, Tennis-Fallausschluss, Timer holen nach, Fehlschlag-Alarm, Shadow-Exit nur bei Betriebsfehlern); Quotenlauf fällig ab 2 h 45 min; dreistufige Preisprüfung der 1,20-Grenze (Median, Tor-Bereiche über Linien, Modellschutz ab 65 %); Shadow mit Trefferquote nach Tracker-Code, Hybrid-Warm-up vor der Bewertung, Protokoll der veröffentlichten Tipps und HAC-Intervallen; App-Lader hält Preisabweichungen je Zeile zurück, 15K-Snapshot mit Zeilen-Uhr, Preisregel 1,20 nur im Hintergrund, öffentliche Tipps rücken nach jedem Quotenlauf nach, unbepreiste Tipps bleiben öffentlich, Hauptauswahl je Spiel nach Modellwahrscheinlichkeit, Freigabe ohne Aufstellungspflicht, Pro-Tarif, Shadow-Kohorten mit Policy v6 |
| `origin/main` | Stand nach Merge der Übergabe an Codex vom 19.11.2026 (nur Doku, mit der Lesung der ersten Nacht nach dem Ratenlimit-Release); enthält das Release-Protokoll 20261118-1 (nur Doku); enthält PR #141, das Ratenlimit der Nebensportarten (`docs/audits/2026-11-18-ratenlimit-suche-morgen.md`, live seit 18.11.2026 13:06); enthält das Release-Protokoll 20261117-2 (nur Doku); enthält PR #139, die Wettfinder-Karte wie RisikoBet (`docs/audits/2026-11-15-wettfinder-risikobet-stil.md`, Nachtrag 17.11., live seit 17.11.2026 21:17), und PR #136, den Gesamtaudit vom 16.11.; enthält das Release-Protokoll 20261117-1 (nur Doku); enthält PR #137, den Nachtlauf „heute zuerst“ (`docs/audits/2026-11-16-nachtlauf-heute-zuerst.md`, live seit 17.11.2026 13:44); enthält den Reparatur-Vorab-Plan und das Release-Protokoll 20261116-2 (nur Doku); enthält PR #133, die Kleinstaaten-Sperre (`docs/audits/2026-11-16-kleinstaaten-sperre.md`, live seit 16.11.2026 09:15); enthält das Release-Protokoll 20261116-1 (nur Doku); enthält PR #130, die Kontextzeile im Wettfinder und das Protokoll von Release 20261115-2 (Kontext als kleine Zeile einmal je Spiel statt Abzeichen bei jedem Markt, live seit 16.11.2026 00:33); enthält PR #129, den Wettfinder im RisikoBet-Stil (offene Spielkarten mit RisikoBet-Zeilen, `docs/audits/2026-11-15-wettfinder-risikobet-stil.md`, live seit 15.11.2026 22:02); enthält das Release-Protokoll 20261115-1 (nur Doku) und PR #127, die NHL-Spätspiele vom 15.11.2026 (NHL-Spiele des Folgetags gehören bis 06:00 Uhr zum laufenden Tag, `docs/audits/2026-11-15-nhl-spaetspiele.md`; live seit 15.11.2026 14:36); enthält das Release-Protokoll 20261113-1 (nur Doku) und PR #125, die Nachtspiel-Abrechnung vom 13.11.2026 (Fussballspiele vor 04:30 Uhr werden schon im Lauf davor als Evidenz gespeichert, `docs/audits/2026-11-13-nachtspiele-abrechnung.md`; App-Code, live erst nach Release); enthält PR #124 (vollständige Übergabe an Codex, nur Doku), PR #106 (Plan Google Play), PR #123 (Fallenfilter-Berichtigung: Einstiegsquote über die Auswahl; nur Messskript, Test und Doku, nicht live), PR #122 (Übergabe an Codex vom 13.11.2026, nur Doku, mit der Vorsprung-Analyse vom 12.11.), PR #121 (Protokoll, Release 20261112-1), PR #120 (Doublebet mit Länderspielen ohne Verletzungsdaten, live), PR #119 (Protokoll, Release 20261111-3), PR #118 (Doublebet mit Eishockey, Modellzeilen zuerst bepreist, live), PR #117 (Übergabe an Codex), PR #116 (Protokoll, Release 20261111-2), PR #115 (Morgen für Eishockey, Basketball, E-Sport, live), PR #114 (Doublebet/15K Morgen-Vorschau, live), PR #113 (Protokoll, Releases 20261110-3/-4), PR #112 (Folgetag immer, live), PR #111 (NHL-Spielplan ab Vortag, live), PR #110 (Protokoll, Release 20261110-2), PR #109 (Liste ab 70 %, live), PR #108 (Protokoll, Release 20261110-1), PR #107 (Abrechnung im Quotenlauf, live), PR #105 (Fallenfilter vorab festgelegt, Startelf widerlegt), PR #104 (Protokoll, Release 20261107-3), PR #103 (Shadow-Historien, Budgetschutz, live), PR #102 (Formstärke Produktionsbasis, Wetter widerlegt), PR #101 (Timeout-Wiederholung, RisikoBet-Anpfiff, live), PR #100 (Protokoll, Release Formstärke aus), PR #99 (Formstärke ausgeschaltet, Messskript), PR #98 (Formstärke-Test), PR #97 (Schritt 3 Ausfälle/Ruhetage), PR #96 (Protokoll, Release Tennis), PR #95 (Tennis-Tipps ab 60 %, Plan-Schritt 2 verworfen), PR #92 (Plan „bessere Prognosen“ und Basiswerte), PR #94 (Protokoll, Release Ligastärke), #93 (Ligastärke Europapokal), PR #91 (Protokoll, Release Mindest-Modellchance), #90 (Wettfinder-Mindest-Modellchance), PR #89 (Protokoll, Release Tageskontext), #88 (Doublebet-Tageskontext 24 Stunden), PR #87 (Protokoll, Release Folgetag Teilscan), #86 (Folgetag Teilscan), PR #85 (Protokoll, Release Doublebet), #84 (Doublebet), PR #83 (Protokoll, Release 15K Leg-Quote), #82 (15K Leg-Quote ab 1,25 je Spiel), PR #81 (Protokoll, Release 15K filtern), #79 (15K erst filtern, dann fünf), PR #80 (Protokoll, Release 15K fünf), #78 (15K fünf Spiele), PR #77 (Protokoll, Release Tennisbox), #76 (Tennisbox „Heute“), PR #75 (Protokoll, Release 66 Ligen/Folgetag), #74 (Wettfinder-Folgetag), PR #73 (66 Ligen), PR #72 (Protokoll, Release Ungültigkeit), #71 (Shadow-Ungültigkeit für verschobene oder abgesagte Spiele), PR #70 (Protokoll, Release Tennis), #68 (Tennis-Live-Vorbereitung 512 MiB und 30 Minuten), PR #67 (Protokoll, Release v12), #66 (Shadow-Modellgrenze 70 %), PR #65 (Protokoll, Release v11), #64 (Shadow-Tipps ohne Quote), PR #63 (Protokoll, Release v10), #62 (Shadow-Altersgrenze 24 h), PR #61 (Protokoll, Release Bewertung), #60 (Shadow-Bewertung nach Gewinn/Verlust), PR #59 (Protokoll, Release v9), #58 (Shadow-Mindestquote 1,30), PR #57 (Protokoll, Morgenprüfung), #56 (Protokoll, Release v8), #55 (Shadow-Altersgrenze 12 h), PR #54 (Protokoll, Bet365-Zeitstempel), #53 (Protokoll), PR #52 (Protokoll), #51 (Protokoll), #50 (No-Vig-CLV), #49 (Massnahme 7, Teil), #48 (Massnahme 9), #47 (Massnahme 4), #46 (Protokoll), #45 (Shadow-Schlussquote), PR #44 (Protokoll), #43 (Tennis-Exit), PR #42 (Protokoll), #41 (Shadow-Exit), PR #40 (Protokoll), #39 (Massnahme 3, live), PR #38 (Protokoll), #37 (Quotenlauf-Toleranz), PR #36 (Protokoll), #35 (Übergabe), PR #34 (dreistufige Preisprüfung, live), #33 (Protokoll), #32 (Massnahme 2), PR #31 (Protokoll), #30 (Massnahme 1), PR #29 (Gesamtaudit), #28 (Protokoll), #27 (Lader-Preis-Uhr), PR #26 (Protokoll), #25 (Nachrücken), PR #24 (Protokoll), #23 (E-Sport-Preisstatus), PR #22 (Protokoll), #21 (keine 1,20-Hinweise), PR #20 (Protokoll), #19 (Hauptauswahl, Karte), #18 (Protokoll), #17 (App-Lader), PR #12 (Zähler-Fix), #14 (Preisregel 1,20), #15 (Freigabekontext), #16 (Protokoll), PR #10 (Frischeregel 3 h, Policy v6), PR #7 (`fd45176`, live), #8/#9 (Doku), enthält PR #1 (`62e6e73`), #2 (`24837c3`), #3 (`08b7473`), #4 (`9b0382f`), #5 (`be6258c`, Hybrid-Aktivierung vorbereitet), #6 (`a6661a6`, Edge-Cap-Protokoll); Quick-CI grün |
| Offene Claude-Branches | keine; Sicherungspunkt-Tag `modell-sicherung-2026-11-05` auf `03ce254`. Plan: Schritte 1, 7 und Formstärke live; Schritte 2, 3, 5 widerlegt; Schritt 6 (Marktmischung) vom Owner abgelehnt; Schritt 4 (Hybrid) wird mit `scripts/form_strength_measurement.py` gegen die Produktion gemessen; Messung beider in rund drei Wochen; Startelf am 09.11.2026 widerlegt (`docs/audits/2026-11-09-aufstellungen-widerlegt.md`); Fallenfilter am 09.11.2026 vorab festgelegt, gemessen auf Tipps ab 10.11., Auswertung 30.11. (`docs/audits/2026-11-09-fallenfilter-vorab.md`); Zuordnung der Einstiegsquote am 13.11.2026 berichtigt (Nachtrag im selben Dokument) |
| Codex-Worktree | `.worktrees/audit-repairs-20261013`, 7 unveröffentlichte Commits, 18 ungesicherte Änderungen; muss `main` einmergen (`docs/handoffs/2026-10-21-codex-auftrag.md`) |
| Hauptcheckout `betboy-app` | veraltet, fremdes WIP; nicht benutzen |

## Erledigt auf dem Audit-Branch

- Daily3: Mindestquote je Auswahl, Vormerkung nur ab Mindestquote (aktiv; `BETBOY_DAILY3_RESERVATION_MINIMUM=0` schaltet ab).
- Karte: Mindestquote und Preisstatus auf erster Ebene.
- Rechtsfooter mit 18+ und Spielsucht-Hilfe; Rechtslinks aus Env, sonst Platzhalter.
- Kundenzugang fail-closed, sobald `BETBOY_PORTAL_INTERNAL_TOKEN` gesetzt ist.
- Marktbenchmark, Mischungsgewicht, optionales Markt-Gate (aus), Dixon-Coles mit Varianten (Opt-in), FDR über Ligen (an), Tennis-Populationsfit (Option), CI, Lockfiles.
- Shadow-Pfad: zweite Kohorte mit dem Hybrid (`BETBOY_SHADOW_HYBRID_BASIS`, an) und Edge-Cap-Protokoll je Tipp (`shadow_edge_cap`, 8 pp, nie angewendet); seit 25.10. Trefferquoten nach Tracker-Code, HAC-Intervalle und Protokoll der veröffentlichten Tipps (`shadow_published`).

## Kernbefunde

- 0 von 112 Liga×Markt-Zellen schlagen den No-Vig-Closing-Markt; Preispolicy-Replay ROI −5,5 %.
- Mischungsgewicht Modell/Markt out-of-sample 0,00.
- **Vorsprung-Analyse 12.11.2026** (`docs/audits/2026-11-12-vorsprung-gegen-buchmacher.md`, nur gelesen): Auf 6 365 abgerechneten eigenen Auswahlen mit Einstiegsquote ist das Modell in jeder Marktart schlechter als die faire Marktchance, nur bei Ecken gleichauf; wo das Modell „Wert“ sieht, verlieren die Wetten 10 bis 17 %. Von sechs Ideen zeigt nur die Preisjagd ohne Modell ein Plus (Bestpreis gegen faire Pinnacle-Chance, 1X2, 7 Saisons, 18 686 Wetten, +3,5 % [+1,2; +5,9]), gesichert nur mit sehr vielen Buchmachern und in der Saison 2025/26 negativ. Owner-Entscheid 12.11.2026: nicht messen, nicht bauen, nicht erneut vorschlagen.
- Kohärenter Hybrid `dixon_coles_hl365_hybrid` (eine Matrix: DC-Struktur, Legacy-Torsumme) ist das beste Modell: 148 Zellen signifikant besser als Legacy, 111 schlechter; im Release-Gate 262 statt 224 glaubwürdige Zellen, kein Markt verliert. Venue-spezifisches DC (H4) widerlegt; kein Modell schlägt den Markt.
- Marktwahrscheinlichkeit (No-Vig, Shin/Power) liegt jetzt aus den gespeicherten Buchmacher-Partitionen vor; die Edge-Kappung (Default aus) nutzt sie.
- **Preisregel seit 23.10.2026 (Owner):** Tipps erscheinen nach Modell- und Kontextgates; Buchmacherquoten sind kein Gate mehr und werden nicht gezeigt, nur die 1,20-Grenze sperrt im Hintergrund (`BETBOY_PRICE_POLICY`, Default `floor`; `docs/audits/2026-10-23-preisregel-1-20.md`). Grund: seit 10.10. null öffentliche Tipps, weil die 45-Minuten-Frische nie erreichbar war. Dazu zwei weitere Sperren behoben: Freigabekontext braucht keine bestätigten Aufstellungen mehr (Scan läuft Stunden vor Anpfiff), und die Hypothesenfamilie darf ein Vielfaches von 96 sein (FDR über Ligen; die starre 96 hatte seit 20.10. jede Freigabe blockiert). Der App-Lader akzeptiert seit PR #17 unbepreiste öffentliche Tipps; vorher verwarf er das ganze Dokument und die Website blieb leer.
- **Hauptauswahl seit 23.10.2026 abends (Owner):** je Spiel führt die Auswahl mit der höchsten Modellwahrscheinlichkeit (gleiche Teilnehmer und Modellrevision), nicht mehr der statistische Lead des Produzenten; weder Karte noch Eingabemasken (Daily3-Vormerkung, Manuelle Suche, Tennis, Meine Tipps) nennen eine Mindestquote, Tennis-Tab und Multi-Sport-Suche zeigen keine Buchmacherquote mehr; die 1,20-Grenze wirkt nur im Hintergrund und begründet nur Ablehnungen (`docs/audits/2026-10-23-hauptauswahl-wahrscheinlichkeit.md`).
- **E-Sport-Preisstatus (25.10.2026):** Die E-Sport-Quotenanbindung speicherte den alten Code `OBSERVED`, der App-Lader verwarf deshalb am 25.10. ab 06:15 das ganze Tagesdokument (Website leer). Seit PR #23 folgt der gespeicherte Status der aktiven Preisregel (mit Ausführungsfeldern bei `PLAYABLE`), und der Lader akzeptiert Altzeilen mit `OBSERVED` ohne Ausführungsfelder (`docs/audits/2026-10-23-preisregel-1-20.md`, Nachtrag).
- **Nachrücken seit 25.10.2026 (Owner):** Jeder Quotenlauf besetzt die bis zu drei öffentlichen Tipps und die 15K-Liste nach der Auswahlregel des Nachtscans neu (`wettfinder_automation._republish_floor_candidates`); vorher leerte er beide Listen bis zum nächsten Scan. Unbepreiste veröffentlichte Zeilen werden zu öffentlichen Tipps, die Tipps leben so lange wie das Modelldokument (statt 150 Minuten), und die Karte blendet nur noch Prognosen mit Marktquote unter 1,20 aus statt jede ohne Quote (`docs/audits/2026-10-25-tipp-nachruecken.md`).
- **Massnahme 1 des Gesamtaudits (25.10.2026):** Der App-Lader hält Preis- oder Statusabweichungen je Zeile zurück (Zähler `price_inconsistent_rows`) statt das ganze Dokument zu verwerfen; Struktur- und Identitätsfehler bleiben fail-closed. Behaltene Quoten im Quotenlauf werden unter `floor` klassifiziert, der 15K-Snapshot bewertet jede Zeile mit ihrer Preis-Uhr und dem Floor-Status (vorher strukturell leer), das Nachrücken prüft denselben Fehlerzähler wie der Lader, Budgetmeldungen sind keine Betriebsfehler (`docs/audits/2026-10-25-lader-je-zeile.md`). Übrige Audit-Massnahmen: `AUDIT_BERICHT_2026-10-25_CLAUDE.md` §5.
- **Massnahme 2 des Gesamtaudits (25.10.2026):** Der Shadow misst wieder: Trefferquoten vergleichen den Tracker-Code `Won` (vorher `WIN`, immer 0), das Hybrid-Warm-up läuft vor der Bewertung (früheste Anpfiffe zuerst) und fehlende Artefakte lassen ein Spiel bis zum letzten Versuch offen statt es abzuhaken (seit 22.10. `artifacts_warmed: 0`); fehlgeschlagene Bauten sind je Tag markiert. Neue Tabelle `shadow_published` protokolliert je Lauf exakt die veröffentlichten Tipps und die 15K-Liste (Preisstatus, Öffnungsquote bei `PLAYABLE`) und rechnet Tormärkte aus dem Endstand ab; Edge-Cap-Gruppen und die paarweise Hybrid-Differenz tragen HAC-Intervalle (`docs/audits/2026-10-25-shadow-massnahme-2.md`). Offen aus S5: No-Vig-CLV.
- **Dreistufige Preisprüfung seit 25.10.2026 abends (Owner):** Die 1,20-Grenze prüft den mittleren statt den besten Buchmacherpreis; Tor-Bereiche ohne direkte Quote werden über die Über/Unter-Linien desselben Spiels bewertet (`reference_price_bound`, Marge 6 %); ohne jeden Preisbeleg wird eine Auswahl ab 65 % Modellwahrscheinlichkeit zurückgehalten. Anlass: Hauptauswahlen wie „Hammarby 1–4 Tore“ (Buchmacher 1,15) und „Ajax über 2,5 Ecken“ ohne geprüfte Quote; am 25.10. waren 16 von 46 Hauptauswahlen ungeprüft (`docs/audits/2026-10-25-preispruefung-dreistufig.md`).
- **Quotenlauf-Fälligkeit mit Toleranz seit 25.10.2026 abends (Owner):** Der Drei-Stunden-Quotenlauf gilt 15 Minuten früher als fällig (`SCHEDULED_PRICE_DUE_GAP` 2 h 45 min). Vorher wurde der Versuchsstempel rund 30 Sekunden nach dem Timer gesetzt, und jeder zweite Lauf fand nichts Fälliges (25.10.: 06:15 154, 09:15 464, 12:15 0, 15:15 270, 18:15 0 geprüfte Fussballzeilen; Gesamtaudit D2). Kosten: etwa doppelt so viele Quotenabrufe je Tag (`docs/audits/2026-10-25-quotenlauf-toleranz.md`).
- **Massnahme 3 des Gesamtaudits (25.10.2026 abends, Owner):** Budget und Identitätslücken der Team-/E-Sport-Quoten sind Datenstatus (`budget_deferred`, `identity_gaps`); nur Fussball/Tennis entscheiden den Exit-Code des Quotenlaufs. Der Tennis-Tagesscan schliesst einen Fall über dem Rohzeilen-Limit mit Diagnose aus statt den Tag zu verlieren (`LiveCaseAdmissionExceeded`, `prepare_excluded`). Timer `wettfinder/tennis/esports/quotes` holen verpasste Läufe nach (`Persistent=true`), die sechs Kerneinheiten alarmieren bei Fehlschlag (`OnFailure=betboy-alert@%n.service`, Helfer `scripts/betboy_alert.py`: Journal, `runtime_state/ops_alerts.jsonl`, Telegram sobald Token und Chat-ID in `/etc/betboy/betboy.env` stehen). Pins in Bootstrap und Updater nachgeführt (`docs/audits/2026-10-25-betrieb-massnahme-3.md`). Nachtrag: Der Shadow-Runner endet nur noch bei Betriebsfehlern mit Exit 1 (Datenstatus wie „Quote fehlt; Retry“ lösen keinen Alarm aus); Alarm-Instanzen heissen `betboy-alert@<unit>.service.service`.
- **Shadow-Schlussquote seit 28.10.2026 (Owner):** Die Schlussquote ist der letzte Bet365-Marktstand vor Anpfiff: abgerufen in den letzten 15 Minuten, Anbieter-Zeitstempel höchstens drei Stunden alt, Abrufzeit und Alter gespeichert. Ein Schlussstand, der den Öffnungsstand wiederholt, zählt nicht als CLV-Evidenz (`closing_without_new_market_state`). Policy `shadow-model-first-v7`. Vorher: 0 Schlussquoten in 119 Läufen, weil API-Football die Quoten nur etwa alle drei Stunden aktualisiert (`docs/audits/2026-10-28-schlussquote-letzter-marktstand.md`). Nachtrag 29.10.: Der Stempel `update` gilt je Spiel, wandert mit Preisänderungen und kann bei Anpfiff älter als drei Stunden sein; der erste v7-Tipp blieb deshalb ohne Schlussquote (`docs/audits/2026-10-29-bet365-zeitstempel.md`). Owner-Entscheid 29.10. (Option B): Öffnung und Schluss dürfen einen Bet365-Stand bis zwölf Stunden Alter tragen, Policy `shadow-model-first-v8`. Owner-Entscheid 30.10.: Ein Shadow-Tipp braucht eine Bet365-Öffnungsquote von mindestens 1,30 (`SHADOW_MIN_ODDS`), darunter entsteht kein Tipp; Policy `shadow-model-first-v9` (`docs/audits/2026-10-30-shadow-mindestquote.md`). Owner-Entscheid 30.10. abends: Bewertet wird nach Gewinn und Verlust zur einmal geholten Quote (Prüfstufe nach 1000 abgerechneten Tipps), Schlussquote und CLV laufen nur noch im Hintergrund (`docs/audits/2026-10-30-shadow-bewertung-ergebnis.md`). Owner-Entscheid 30.10. spätabends: Altersgrenze 24 Stunden für Öffnung und Schluss, Policy `shadow-model-first-v10`, weil viele Spiele nur den nächtlichen Bet365-Stempel tragen (`docs/audits/2026-10-30-shadow-altersgrenze-24h.md`).
- Hybrid-Aktivierung vorbereitet: eigene Prediction-Version und Vertragssignatur, ORIGINAL-Erfassung und Replay für die Hybrid-Basis, Shadow-Kohorte neben Legacy (`docs/superpowers/plans/2026-10-22-hybrid-aktivierung.md`). Produktionsbasis bleibt Legacy.
- **Shadow sammelt keine Evidenz** (`docs/audits/2026-10-22-shadow-befund.md`): API-Football-Limit seit 19.10. bei 100 Aufrufen je Tag (vorher 7 500), dadurch keine Spielpläne ab 21.10.; die Zehn-Minuten-Frischeregel der Öffnungsquote hatte seit Anfang Oktober jede Protokollierung blockiert (2 Tipps seit 1.9.). Owner-Entscheidung 23.10.: Öffnungsquote bis drei Stunden Provider-Alter, Alter je Tipp im Ledger, Policy `shadow-model-first-v6` (`docs/audits/2026-10-23-oeffnungsquote-frischeregel.md`). Das API-Kontingent ist seit 23.10. wieder Pro (7 500/Tag); der lokale Zähler übernimmt ein höheres Providerlimit seit demselben Tag sofort (`api_budget`, `scripts/api_budget_resync.py`).

## Offen

| Wer | Was |
|---|---|
| Claude/Owner | Gesamtaudit 16.11.2026 (`AUDIT_BERICHT_2026-11-16_CLAUDE.md`): Punkt 1 im Kern umgesetzt (Nachtlauf veröffentlicht heute zuerst, Hintergrundschritt zuletzt; live seit 17.11.2026 13:44 als `d321d74`, PR #137). Die erste Nacht am 18.11. ist geprüft (siehe die Zeile zum Nachtlauf). Offen aus Punkt 1: am Fr 20.11. die Stufenzeiten lesen (dieser Lauf sucht den vollen Samstag schon als morgen), die Zeitprüfung vor der Suche für morgen ist nicht gebaut. Punkt 2 Telegram-Token (Owner), danach Punkte 3 bis 15 nach Owner-Entscheid. Kernbefund: Das Modell trifft im Mittel wie angesagt, verliert zur Quote aber 7,7 %; die Auswahl nach höchster Modellchance wählt die Überschätzungen (Doublebet, 15K). Rohbefunde lokal unter `C:/Projekt/BetBoy/output/audit-20261116/` |
| Owner | Wirkung der dreistufigen Preisprüfung beobachten (Hauptauswahlen ohne Quote, Anteil zurückgehaltener Bereiche); offen bleibt, dass die 1,20-Grenze Auswahlen knapp darüber zulässt (25.10.: 14 von 46 Hauptauswahlen mit 80 % oder mehr) |
| Owner | `TELEGRAM_BOT_TOKEN` und `TELEGRAM_CHAT_ID` in `/etc/betboy/betboy.env` hinterlegen, damit der Fehlschlag-Alarm nicht nur im Journal und in `runtime_state/ops_alerts.jsonl` steht |
| Owner | Impressum/Datenschutz/AGB ausfüllen, prüfen lassen, URLs setzen |
| Codex/Claude | Tennis-Tagesscan: seit 28.10. speichert er wieder (56 Prognosen, eine übergrosse WTA-Partie mit Diagnose ausgeschlossen) und endet dabei mit Exit 0; am 29.10. 00:05 erneut `success`/Exit 0 mit einem Fallausschluss, kein Alarm. Das Rückhaltlimit von 128 MB löste am 26.10., 27.10. und 01.11. nach 60 bis 70 Fällen aus (`live tennis output/reference retention exceeded`); seit 01.11.2026 08:06 gelten 512 MiB und 1800 Sekunden, Scan-Schritt 39 Minuten (PR #68, `docs/audits/2026-11-01-tennis-rueckhaltlimit-512.md`). Offen: Nachtlauf 2.11. prüfen |
| Codex | Branch integrieren, Konflikte lösen, Prüfbefehle, Release vorbereiten (`docs/handoffs/2026-10-21-codex-auftrag.md`) |
| Claude | Wettfinder mit 66 Ligen und Folgetag (PR #73, #74, live seit 02.11. 23:33): Tageslauf 3.11. geprüft (33 min, heute 18 und morgen 14 Fussballspiele, Seite 54/29). 15K seit 3.11. 13:32: höchstens fünf Spiele, je Spiel der wahrscheinlichste Markt mit Leg-Quote ab 1,25 (PR #78, #79, #82) |
| Claude | Doublebet (PR #84, live seit 03.11. 14:52): die ersten Tage beobachten, Anzahl Auswahlen und Trefferquote gegen 50 % (`docs/audits/2026-11-03-doublebet.md`); Stand 19.11.: 7 von 19 Auswahlen seit 03.11. gewonnen (Tipp-Archiv, jede gezeigte Auswahl einmal gezählt; schlichte Zählung, keine vorab festgelegte Prüfung) |
| Claude | Länderspiel-Modell gegen Kleinstaaten (Fehler vorab bestätigt, PR #132; Kandidaten 1 bis 3 am 16.11.2026 nicht erfüllt, Kandidat 3 multiplikativ insgesamt besser, Berichte `docs/audits/2026-11-16-laenderspiele-reparatur-*.md`): Owner „Bis März planen“, Plan `docs/superpowers/plans/2026-11-16-laenderspiel-modell-bis-maerz.md`. Bis Mitte Dezember Daten neu holen (13 API-Abrufe, Owner-OK), Diagnose nur auf Entwurfsdaten bis 30.06.2025, Vorab-Regel Kandidat 4 (gegnerbereinigt); Prüfung auf 01.07.2025–18.11.2026; Sperre bleibt bis zu einer bestandenen Prüfung |
| Claude | Wettfinder im RisikoBet-Stil (`docs/audits/2026-11-15-wettfinder-risikobet-stil.md`, live seit 15.11.2026 22:02): Live-Seite geprüft, Kontext stand als grosses Abzeichen bei jedem Markt; Kontextzeile live seit 16.11.2026 00:33 (Server-Render 23:00-Daten: 15 Spiele, 27 Zeilen, 0 Abzeichen, 11 Kontextzeilen). Nach dem Nachtlauf vom 16.11. die Live-Seite auf Desktop und Handy ansehen; zwischen Mitternacht und dem Nachtlauf ist die Liste leer, weil das Tagesdokument noch vom Vortag ist |
| Claude/Owner | Wettfinder wie RisikoBet, zweite Runde (Owner 17.11.2026: „sieht nicht wirklich wie das vom RisikoBet aus“; `docs/audits/2026-11-15-wettfinder-risikobet-stil.md`, Nachtrag 17.11.): Karten zu zweit nebeneinander, Details in der RisikoBet-Reihenfolge (Tabelle „Multigoal & Sieg-Kombis“, Form als Textzeile, Schublade „Analyse anzeigen“), keine Ergebniskacheln, „Tipp merken“ als kleiner Knopf. **Live seit 17.11.2026 21:17 CET** als `b85e2d9` (Release 20261117-2, PR #139). Nach dem Release auf der Live-Seite angesehen: Wettfinder in Desktop- und Handybreite, Fussball, Eishockey und Basketball, RisikoBet, Doublebet und 15K ohne Fehler. Offen: Rückmeldung des Owners zur Live-Seite. Die rechte Spalte (Doublebet, Tennis) ist geblieben; ob sie bleibt, entscheidet der Owner |
| Claude | Nachtlauf „heute zuerst“ (`docs/audits/2026-11-16-nachtlauf-heute-zuerst.md`, Gesamtaudit Befund H5): **live seit 17.11.2026 13:44 CET** als `d321d74` (Release 20261117-1). Wirksam für den Nachtlauf ab Mi 18.11. 03:35, für die Quotenläufe ab 17.11. 15:15. **Erste Nacht 18.11. geprüft, nur gelesen:** Stufenfolge wie entworfen, Exit 0, Start 03:35:31, erstes Schreiben 03:41:30 (alte Reihenfolge in der Nacht davor 03:49:15), Tipp-Belege 03:41:31, Suche für morgen 03:41:31 bis 03:42:18, `football_appearances` 362 s, Ende 03:48:20; Evidenz 26 gespeichert, 0 abgelehnt; `closing_evidence` der Quotenläufe 03:15 und 06:15 ohne Ablehnung; `MemoryPeak` ist an der Einheit nicht gesetzt. Abweichung: `sources.football.next_day.status` war `scanned_partial` mit 34 Betriebsfehlern und 0 Spielen für den 19.11. (`decision_at` fehlt deshalb zu Recht); Ursache ist ein Ratenlimit, siehe die Zeile darunter. Offen: am Fr 20.11. die Stufenzeiten lesen |
| Claude/Owner | Ratenlimit bei der Suche für morgen (`docs/audits/2026-11-18-ratenlimit-suche-morgen.md`, Owner 18.11.2026 „Ja, reparieren“): In 12 von 19 Minuten seit 08.11., in denen die Preisauffrischung für Teamsport zehn oder mehr Eishockey-Abrufe schickte, lehnte der Anbieter die nächsten Fussball-Abrufe mit HTTP 429 ab, nach neun oder weniger nie (0 von 15). Am 18.11. dauerte die Sperre rund 20 Sekunden und traf die Suche für morgen: 34 von 66 Ligen fehlten. Reparatur in drei Teilen: höchstens neun Abrufe je Minute und Sportart (ein ausgelassenes Spiel kommt im nächsten Lauf zuerst dran), Hintergrundläufe warten nach einem 429 einmal 30 Sekunden und fragen erneut, keine Einzelabrufe in eine Sperre. Zweimal unabhängig geprüft, kein Befund über „niedrig“, die bestätigten Punkte sind eingearbeitet; 28 Tests, 44 Mutationsproben gefangen. **Live seit 18.11.2026 13:06 CET** als `87f2434` (PR #141, Release 20261118-1). Wirksam für die Quotenläufe ab 18.11. 15:15, für den Nachtlauf ab Do 19.11. 03:35; der Lauf am Fr 20.11. 03:35 sucht den vollen Samstag als morgen. **Erste Nacht 19.11. geprüft, nur gelesen:** seit dem Release 960 Abrufe ohne HTTP 429 (am 18.11. waren es 40), Eishockey höchstens 9 Abrufe in 60 Sekunden; 6 Quotenläufe, der Nachtlauf und 112 Shadow-Läufe mit Exit 0, kein Alarm; Suche für morgen `listed` mit 66 Ligen, 62 gefundenen und 41 gelisteten Spielen, 0 Betriebsfehlern (696 s; Lauf 03:35:01 bis 03:59:34, erstes Schreiben 03:40:57); die Preisauffrischung der Nacht prüfte 7 statt 8 Eishockey-Spiele; nach dem Lauf von 06:15 warteten 7 Eishockey-Spiele ohne Quote in `minute_deferred`, Engpass ist die Obergrenze von 8 Spielen je Sportart und Lauf bei 22 Spielen im Fenster. Offen, nur lesen: die Nacht auf Fr 20.11. und das Wochenende 21./22.11. (Laufzeit, 429, Verbrauch) und ob die Warteliste über den Tag leer wird. Nicht Teil der Reparatur: Die manuelle Eishockey-Suche in der App über 14 Tage schickt 16 Abrufe ohne Pause und kann die Sperre weiter auslösen. Owner-Entscheid offen: Ein bezahlter Tarif für Eishockey und Basketball würde die Grenze von zehn Abrufen je Minute heben; nötig ist er nicht |
| Claude | NHL-Spätspiele (`docs/audits/2026-11-15-nhl-spaetspiele.md`, live seit 15.11.2026 14:36): ab dem Nachtlauf vom 16.11. prüfen, ob ein NHL-Spiel um 04:00 am Folgetag Prognose und Ergebnis bekommt (belegt am 18.11.: die beiden Spiele um 04:00 haben Prognose und Ergebnis), und die API-Hockey-Abrufe je Tag beobachten. Rotherham–Crawley und Walsall–Barnet (14.11.) sind verschoben (`PST`), ihre 12 Tipps bleiben bis zum Nachholspiel offen |
| Claude | Nachtspiel-Abrechnung (`docs/audits/2026-11-13-nachtspiele-abrechnung.md`, live seit 13.11.2026 22:12): am 15.11. belegt, beide Nachtspiele (Querétaro–Monterrey, Chapecoense–Vasco) haben Prognose und Ergebnis; bisher: im Nachtlauf vom 14.11. `forecast_evidence_night_games` prüfen (erste Nachtspiele am 15.11.) und beim nächsten Nachtspiel, ob das Ergebnis kommt. Seit 01.11. bekamen 4 von 4 Fussballspielen nach Mitternacht nie ein Ergebnis; die 9 Kolumbien-Spiele vom 12.11. sind verschoben (7 auf 14.11. 21:30), ihre Tipps zu Recht offen |
| Codex | Übergabe vom 19.11.2026 (Owner: „detaillierte Übergabe an Codex machen“; ein Übernahmetermin ist nicht genannt): `docs/handoffs/2026-11-19-claude-uebergabe-codex.md` lesen und mit der Prüfliste in Abschnitt 1 beginnen (Stand, Nacht auf Fr 20.11., Wochenende 21./22.11., Warteliste der Eishockey-Quoten, Fallenfilter zählen); 30.11. Fallenfilter/Formstärke/Liste ab 70 % auswerten, Mitte Dezember Länderspiel-Modell Kandidat 4, Ende Dezember Doublebet-Bandprüfung, Tennis morgen (Schritt 3b), alte Testfehler, nie unter `555797b` zurückrollen |
| Codex | API-Hockey läuft nahe an der Tagesgrenze von 100 Abrufen (10.11. 16, 11.11. 49, 12.11. 83); prüfen, ob am Wochenende Abrufe gesperrt wurden (`api_budget_events`, `decision = BLOCKED`), Ursache noch nicht untersucht (Übergabe, Abschnitt 10, Risiko 4) |
| Codex/Claude | Fallenfilter: Owner-Entscheid „B“ vom 13.11.2026 umgesetzt, die Einstiegsquote wird über die Auswahl zugeordnet statt über die `forecast_id` (Nachtrag in `docs/audits/2026-11-09-fallenfilter-vorab.md`). Stand 13.11. 10:01: 58 abgerechnete Tipps, 3 Fallen, 4 übrige mit Quote, 51 ohne Quote; nötig sind 150 Fallen. Am 16.11. und nach dem 22.11. neu zählen, nur Anzahl; das erste volle Liga-Wochenende nach der Länderspielpause liegt voraussichtlich am 21./22.11. Seit Release 20261113-1 (13.11. 22:12) liegt das berichtigte Skript auf dem Server; der normale Befehl `scripts/trap_filter_measurement.py --count-only` reicht (13.11. 22:13: 60 abgerechnet, 3 Fallen, 4 übrige mit Quote, 53 ohne; 19.11. 08:57: 430 abgerechnet, 46 Fallen, 152 übrige mit Quote, 232 ohne). Trefferquoten hat niemand angesehen |
| Claude | Heute und morgen, Schritt 1 (live seit 10.11.2026 21:04, wirkt ab Nachtlauf 11.11., `docs/audits/2026-11-10-folgetag-immer.md`): Wettfinder listet immer auch morgen; Verbrauch an Wochenend-Tagen beobachten; Schritt 2 (Doublebet/15K-Vorschau) und 3 (Tennis, Eishockey, E-Sport, RisikoBet) offen |
| Claude | Heute und morgen, Schritt 2 (live seit 11.11.2026 09:02, `docs/audits/2026-11-11-morgen-vorschau-doublebet-15k.md`): Doublebet und 15K zeigen morgen als reine Vorschau, Vormerken und 15K-Ticket nur am Spieltag, morgen nie Tipp, Evidenz, Archiv oder Shadow; nach Release beobachten, wie oft die Doublebet-Vorschau leer bleibt |
| Claude | NHL-Quoten (live seit 10.11.2026 16:32, `docs/audits/2026-11-10-nhl-spielplan-vortag.md`): Quotenlauf 21:15 ordnete 6 von 6 Spielen zu (12 Quoten, je 9 Buchmacher); Tennis-Zuordnung (`IDENTITY_MISMATCH`) braucht Owner-OK für einen Abruf der Ereignisliste |
| Claude | Heute und morgen, Schritt 3a (live seit 11.11.2026 09:02, Morgen-Zeilen ab Nachtlauf 12.11., `docs/audits/2026-11-11-morgen-teamsport-esport.md`): Eishockey, Basketball und E-Sport listen morgen als Modellauswahl, RisikoBet bleibt bei heute; App und Worker gemeinsam ausrollen (alter Lader verwirft Morgen-Zeilen dieser Sportarten); offen: Tennis (Schritt 3b), volle E-Sport-Abdeckung für morgen |
| Claude | Liste ab 70 % (live seit 10.11.2026 14:32, `docs/audits/2026-11-10-liste-ab-70.md`): Wettfinder-Regler startet bei 70 %; Rückblick 72,3 % Treffer bei Quote um 1,28; auf neuen Tipps mit `output/quoten-20261109/hit_by_model.py` nachmessen |
| Claude | Abrechnung (live seit 10.11.2026, `docs/audits/2026-11-10-abrechnung-quotenlauf.md`): in den nächsten Tagen beobachten, dass Spiele vom Vorabend am Morgen abgerechnet sind; 5 Fussballspiele vom 1. bis 8.11. und 26 Tennisspiele aus September/Oktober bleiben ohne Ergebnis |
| Claude | Fallenfilter (`docs/audits/2026-11-09-fallenfilter-vorab.md`): bis zur Auswertung nur `scripts/trap_filter_measurement.py --count-only`, am 30.11.2026 auswerten, zusammen mit der Formstärke-Messung |
| Claude | `ops_alerts.json` und `disk_status.json` in der App anzeigen (Betriebsstatus); No-Vig-CLV steht seit 28.10. im Shadow-Artefakt (`no_vig_clv`) |
| Owner | Gestaltung (Massnahme 7): Zahlenformat Punkt oder Komma, Begriffe, Raster, 15K-Währung, Daily3-Slogan (`docs/audits/2026-10-28-massnahme-7-oberflaeche.md`); Aufbewahrung der Kontextquittungen, WAL, `user_version` (`docs/audits/2026-10-28-massnahme-9-plattenwaechter.md`) |
| Codex | Linux-Vollnachweis über die VPS-QA-Launcher (Gruppen A/B); der 7-GB-GitHub-Runner trägt die Suite auch halbiert nicht (Exit 137), zusätzlich 21 runner-spezifische Fehlschläge in `test_native_context_*` |
| Owner | Shadow-Artefakt `hybrid_cohort` beobachten (`paired.difference.lower_bound`, `artifacts_warmed`, `leagues_pending`, seit 28.10. `no_vig_clv`); Aktivierung erst nach dem Prüfplan (300 Paare, untere HAC-Grenze der CLV-Differenz über 0). Stand 29.10.: 0–7 Shadow-Tipps pro Tag (Bet365-Quote ≤ 3 h beim Öffnen fehlt oft); erster v7-Tipp (28.10., Legacy) ohne Schlussquote, weil der letzte Bet365-Stand vor Anpfiff älter als drei Stunden war; 300 Paare so kaum erreichbar. Befund 29.10.: API-Football stempelt je Spiel in Sammelläufen 2–4 h auseinander, die 3-Stunden-Grenze hat keinen Puffer (`docs/audits/2026-10-29-bet365-zeitstempel.md`); Owner-Entscheid 29.10.: Option B, 12 h für Öffnung und Schluss, Policy v8; danach beobachten, wie viele Tipps und Paare mit neuem Marktstand entstehen. Stand 30.10. 07:47: 2 v8-Tipps (beide legacy, Hybrid 0), beide Schlussquoten erfasst (Alter 228/288 min), beide ohne neuen Marktstand (gleicher Stempel wie die Öffnung), daher noch keine CLV-Evidenz. Owner-Entscheid 30.10.: Mindestquote 1,30 im Shadow (Policy v9, live seit 30.10. 09:22), weil Tipps zu 1,17/1,25 nichts über das Modell sagen. Owner-Entscheid 30.10. abends: Bewertung nach Gewinn/Verlust zur geholten Quote, Prüfstufe 1000 abgerechnete Tipps je Kohorte (`results`, `hybrid_cohort.paired_results`); erster v9-Tipp 1565519 Unter 3,5 zu 1,44, Schlussstand wieder unverändert |
| Owner | Edge-Cap: Shadow protokolliert seit 22.10. je Tipp bestanden/nicht bestanden (`edge_cap` im Run-Artefakt, seit 25.10. mit `passed_clv`/`failed_clv`); Entscheidung nach 300 abgerechneten Tipps je Gruppe (`docs/superpowers/plans/2026-10-21-edge-cap.md`) |
| Owner | `published_tips` im Shadow-Artefakt beobachten (veröffentlichte Tipps und 15K-Liste, Anteil mit Quote, Trefferquote der Tormärkte); Tabelle `shadow_published` füllt sich ab dem ersten Lauf nach Release von Massnahme 2 |

## Wo nachlesen

`docs/handoffs/2026-11-19-claude-uebergabe-codex.md` (vollständige Übergabe an Codex, Stand 19.11.2026),
`AUDIT_BERICHT_2026-11-16_CLAUDE.md` (Gesamtaudit 16.11.: acht Rollen mit Gegenprüfung, frische Zahlen,
Massnahmenplan),
`AUDIT_BERICHT_2026-10-25_CLAUDE.md` (Gesamtaudit 25.10.: Logik, Mathematik, Statistik, Betrieb, UX; Massnahmenplan),
`AUDIT_BERICHT_2026-10-16_CLAUDE.md` (Befund 16.10.), `docs/audits/2026-10-19-audit-reparaturen.md`
(Protokoll mit Zahlen), `docs/handoffs/2026-10-20-claude-uebergabe.md` (Code-Übergabe),
`docs/audits/2026-10-17-claude-gegenpruefung.md` (Nutzerentscheidungen 17.10.).
