# BetBoy – Reparatur und Modellvergleich nach dem Gesamtaudit, 28.12.2026

Basis [Gesamtaudit](2026-12-28-gesamt-audit.md), main 75cf32c. Keine Änderungen an
Anbietern, Timern, Budgets oder Passwortdateien. Archive nur lesend, keine
Neuabfragen, keine Kopien, kein Öffnen vorregistrierter separater Prüfungen.
Stichtag der Vergleichsrechnung 28.12.2026 10:26:20 UTC. Standardsicht,
internes Kandidatenarchiv, Live-Replay und Rendernachweise haben unterschiedliche Nenner.

## 1. E-Sport – Abrechnung und Prognose getrennt

- Ein nachträglich verspäteter Termin kann beim regulären Endstandsabruf
  mit exakt derselben Match-ID, Team-ID-Menge und Serienlänge sowie konsistenter
  vollständiger Zeitfolge und passendem Endergebnis entschieden werden.
  Bei belegtem Widerspruch auch ohne Planwechsel keine Wertung. Keine Umdeutung
  von Absagen, fehlenden Uhrzeiten bei Revisionen oder geänderten Teilnehmern.
  Die eingefrorene Prognose bleibt erhalten. Neue Terminbelege liegen gesondert
  in esports_shadow_clock_receipts (alter und neuer Stand, tatsächliche Zeiten,
  Quelle, Beobachtung). Bereits vorab überholte Paarungen bleiben ausgeschlossen.
- Gegenprobe für 28.11.–27.12., erste Hauptkarten: 139 = 27 WIN + 40 LOSS +
  1 VOID + 71 SUPERSEDED (kickoff). Nichts nachträglich als Treffer eingetragen.
  Der neue Status ist keine Behauptung einer Spielabsage. Ohne passenden
  Revisionseintrag zum Stichtag weiterhin offen.
- Gemeinsamer Zuverlässigkeitsfaktor auf 638 früheren Ergebnissen, 0,6882:
  Dezember 40/87, 24 Tage, Brier 0,26534 → 0,25609, Δ95 [−0,01679; −0,00160],
  Logloss 0,72577 → 0,70532. Erste Seite 29/50 (0,22765 → 0,22908), zweite
  11/37 (0,31626 → 0,29259). CS2 14/31 (0,27927 → 0,26551),
  Dota 2 20/38 (0,23510 → 0,23503), Valorant 6/18 (0,30517 → 0,28434),
  LoL 0 Beobachtungen. Nicht besser als konstante 50 % (Brier 0,25);
  nur bedingt beobachtete Endstände. Keine automatische Umkehr oder Sperre,
  keine Umstellung der Prozentwerte.

## 2. Live – Ligaprofil und Nachspielzeit

Die vorher definierte, vor November fixierte Ligareferenz stützt die
Resttorverteilung. Die zweite Hälfte verteilt ihre schon inklusive
Nachspielzeit gezählten Tore auf 45 Minuten plus Reserve. Keine Vorabtipps
oder Quoten als Eingang. Gleicher Spielstand und Zeithorizont, gleiche
Märkte, 55-%- und 5-Prozentpunkte-Regel unverändert. V4 nur im geprüften
Bereich (Liga mit Profil, reguläre Minute, keine Platzverweise/Eigentore,
bestätigte xG und gültiger Phasenvergleich). Außerhalb bleibt der bestehende
Pfad; ein fehlerhafter V4-Vergleich wechselt nicht intern zu V3 zurück.
Anzeige und Ledger tragen die V4-Kennung.

Rekonstruktion 26.–28.12.: je Spiel der erste gültige zusammenhängende
5–10-Minuten-Vergleich im bestehenden Archiv, kein Nachbilden eines Nutzers.
Nur unveränderte Regime, Spielstände und monotone Statistiken, keine
Schätzung fehlender Schüsse oder Torfolgen. Bei fehlendem Endstand wird kein
späterer Zeitpunkt als Ersatz gewählt. Brier kleiner = besser.

| Identischer Prüfgegenstand | n / Tage | Brier V3 → V4 | Δ95 | Logloss alt → neu |
|---|---:|---:|---:|---:|
| weiteres Tor, erstes Fenster | 59 / 3 | 0,18535 → 0,09408 | [−0,49834; −0,06479] | 0,5332 → 0,3307 |
| vorher führender Markt | 46 / 2 | 0,27161 → 0,25237 | [−0,05552; −0,01379] | 0,7470 → 0,7019 |
| neuer führender Markt | 41 / 2 | 0,25617 → 0,23697 | [−0,06903; −0,01066] | 0,7017 → 0,6689 |
| weiteres Tor ab Minute 45 | 46 / 2 | 0,25095 → 0,22950 | [−0,06215; −0,01649] | 0,7013 → 0,6567 |
| weiteres Tor ab Minute 75 | 36 / 2 | 0,25424 → 0,24268 | [−0,09670; −0,00383] | 0,7286 → 0,6812 |

Die Zeitfenster überlappen. Erstes Fenster: 50, 8 und 1 Spiele an drei Tagen;
bei V3-Hauptmärkten 40 und 6 Fälle mit Verbesserung an beiden Tagen.
26/46 vorher gegen 25/41 entscheidbare von 42 neuen Vorschlägen, ein nächster
Torschütze nicht aus dem Endstand ermittelbar. Das sind verschiedene
Auswahlen, kein gepaarter Trefferquotenbeweis. Ab Minute 75 nur 3 neue
Vorschläge (2/3), deren Brier sogar 0,1813 → 0,1887; kein Sonderbonus für
späte Tipps. Die V4-Entscheidung beruht auf dem vorab festgelegten
Wahrscheinlichkeitsvergleich, nicht auf der Zahl gewonnener Spiele.
Zwei bis drei Tage sind für eine verlässliche Streuung zu wenig, die
Bootstrap-Spannen sind rein beschreibend. Künftig tatsächliche V4-Belege
getrennt auswerten.

## 3. Preise und Kombis

- Preisgrenze erfüllt bedeutet nicht positiver Erwartungswert oder Einsatz;
  eine echte Unterschreitung bleibt abgelehnt. Keine Änderung der Auswahl.
- Öffentliche Tageskombis: sport_result vom Feld status für Vollständigkeit
  getrennt. Fehlende Beine oder Annullierungen verhindern die genaue
  Fehlerzahl, aber ein sicher verlorenes Bein verhindert schon den Gesamtsieg.
  28.11.–27.12. damit 15/34 sportlich gewonnen [28,9; 60,5 %], 19 verloren,
  eine offen; 15/32 vollständig [30,9; 63,6 %]. Kein Preis für einen kompletten
  Schein nachgewiesen. Nicht mit persönlichen Wettscheinen gleichsetzen.

## 4. Fußball

Ein gemeinsamer Entscheidungszeitpunkt pro Spiel für Gast über 0,5 und Gast
unter 1,5 / 2,5. Nur Produktionsbasis Formstärke. Ab 1.12. 123 vollständige
gemeinsame Zeitpunkte, keine widersprüchliche Verteilung, 71 ohne vorherige
Daten für beide Teamrollen. Bei 52 Partien (19 Tage) 0/1/2/3+ Gasttore:
erwartet 17,37/18,69/10,45/5,49, tatsächlich 23/15/10/4.
Test: gleicher Versatz der drei kumulierten Wahrscheinlichkeiten mit früheren
Restfehlern von Heimabwehr und Gästeangriff, 8 neutrale Vorbeobachtungen je
Rolle/Schwelle. Er verschiebt primär die Randklassen. Summierter Mehrklassen-
Brier Δ −0,00101 [−0,00776; +0,00449]. Kein belastbarer Vorteil; kein
Pauschalabschlag und keine Änderung am Fußballmodell.

## 5. NHL

Im vorhandenen NHL-Linienarchiv (zwei abgerechnete Spieltage) nur das erste
passende Quotenpaket und der gleiche Buchmacher mit beiden Preisen ab 1,20,
kein späterer Ersatzpreis. Gegen Sieg einschließlich OT/SO, gleicher Einsatz
von 1 je Spiel: Außenseiter +1,5 n=7 Δ +1,014 [0,850; 1,425], Außenseiter
über 1,5 Teamtore n=4 von 7 Δ +0,828 [0,703; 1,200], unter 6,5 n=6
Δ +1,052 [0,730; 1,695]. Differenz pro Paar, **nicht** der isolierte
Ertrag der Alternative. Zu wenig unabhängige Tage und viele Vergleiche:
keine Neugewichtung. Separater reservierter Profiltest unberührt.

## 6. Basketball und Tennis

Basketball 69 Trainingsfälle, Faktor 0,5123, 40/67 spätere Ergebnisse über
15 Tage. Brier 0,23367 → 0,23251, Δ95 [−0,01902; +0,01455], Logloss
0,65782 → 0,65700. Euroleague erste/zweite Seite 21/32 und 11/18, NBA-Slate
3/8 und 5/8, ESPN 0/1. Keine Übernahme.
Tennisjournal 28.12. 00:05–00:10 MEZ: Exit 1; ESPN ATP/WTA und SofaScore
HTTP 403, SportStatsAPI nicht konfiguriert. Owner: Tennis offen lassen.
Für leere Tennis- und E-Sport-Lader kein irreführender Wiederverwendungsstatus.
Ein leerer Pool ist kein Beweis für einen API-Fehler.

## 7. Handball und Volleyball

Handball erste angezeigte 1X2-Karten 64/90 [61,0; 79,5 %], 1 offen;
Brier 0,17921. Linienmessung (32 Paare in einer Woche, vorheriger Bericht)
weiter unter dem vorab definierten Umfang. Volleyball ab Regelwechsel
23.12. nur gerenderte Karten 18/23 [58,1; 90,3 %], Brier 0,17929.
Satzhandicap 6/9 [35,4; 87,9 %], Sieger und Satzanzahl jeweils 6/7
[48,7; 97,4 %]. Keine Hochstufung wegen kleiner positiver Serie.

## 8. Preisvertrags-Regression und Wiederholung

12 testspezifische gate-Verträge explizit, drei gemeinsame Fixtures mit
expliziten Kontextfeldern; keine bestehenden Prüfungen entfernt. Gegenprobe
floor bei 1,20 und 1,19. CI prüft betroffene Dateien und neue Tests unter
beiden Verträgen. Letzte lokale Regression 125 Testdateien je Regel 3.349 bestanden,
ein Skip und 32 bestandene Untertests. Keine Vollsuite.

Aus dem App-Pfad: `python -B -m scripts.audit_model_pairs --as-of 2026-12-28T10:26:20+00:00`.
Nur auf vorhandenem Datenbestand. Kein historisches Abbild: neu eingegangene
Korrekturen und NHL-Archivumfang können spätere Wiederholungen beeinflussen.
Vormodelle aus forecast_evidence.db, nicht aus persönlichen Wetten. Erste
kausal gültige Prognose je Spiel; Trainingsende 01.12. 00:00 Zürich, nur
vorher bekannte Endstände, spätere Entscheidungen bis einschließlich 27.12.
E-Sport ab 07.09., Basketball ab erstem Datensatz im Oktober, Fußball ab 07.11.
Gemeinsame lineare Kalibrierung für binäre Favoriten: Steigung relativ zu
0,5 per kleinsten Quadraten, auf [0,1] begrenzt. Vergleich gegen Bestand und
0,5. Keine Modellquoten. Δ95: empirische Perzentile aus 4.000 Ziehungen
ganzer belegter Tage (Startwert 20261228), Trefferintervalle Wilson 95 %,
keine Mehrfachtestkorrektur, Untergruppen nur deskriptiv.
