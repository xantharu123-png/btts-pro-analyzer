# BetBoy – Sportcheck vom 20.12.2026

Basis: Produktionsstand `9c96d37`. Ausschließlich regulär gespeicherte Daten.
Kein Anbieterabruf, kein Preisvergleich, kein neuer Scan. Prozentwerte der Bilanz
sind Treffer, keine Rendite. Die Intervalle der Trefferanteile sind Wilson-95-%-Intervalle;
mehrere Spiele eines Teams oder Tages können voneinander abhängen.

## Fußball: erste grüne Hauptkarte ab 80 %

Die Frage entstand anhand des 13.–19.12. (34/42, 81,0 %). Diese Woche ist
nicht Bestandteil des nachfolgenden Archivvergleichs. Vor der Abfrage festgelegt:
20.11.–12.12.2026, Zeit Europe/Zurich, ursprüngliche Wahrscheinlichkeit >= 0,80
gegen 0,60 bis < 0,80, nicht die gerundete Anzeige.

`consumer_tip_performance.build_consumer_tip_performance_report` über
`consumer_tips.db` und `forecast_evidence.db`, Oberfläche
`wettfinder_default_inventory`, `matchday.first_main_card.rows` mit
`sport == "football"` und nichtleerer Tipp-ID. Aus vier begrenzten Fenstern
(20.–26.11., 27.11.–03.12., 04.–10.12., 11.–12.12.) 611 verschiedene
Ereignisse, gleiche Modellversion `challenge-engine:legacy-form-strength-joint-calibration-v1`.
231 ohne protokollierte sichtbare Hauptkarte und 44 ohne archivierte Hauptkartenrolle
nicht rekonstruiert. Drei offene Fälle ausschließlich in der mittleren Gruppe.
22 Tage mit belegten Karten ab 21.11.; kein Treffer aus einem fehlenden Beleg abgeleitet.

| Modellgruppe | Treffer/entschieden | Treffer | Ø Modell | 95 % |
|---|---:|---:|---:|---:|
| Alle | 453/608 | 74,5 % | 75,1 % | 70,9–77,8 % |
| <60 % | 12/24 | 50,0 % | 44,7 % | 31,4–68,6 % |
| 60 bis <80 % | 330/441 | 74,8 % | 74,3 % | 70,6–78,7 % |
| ≥80 % | 111/143 | 77,6 % | 82,9 % | 70,1–83,7 % |

Gruppenunterschied +2,8 Prozentpunkte (95 % −5,8 bis +10,5); Treffer minus Modell
innerhalb der 80er-Gruppe −5,2 Punkte (−13,2 bis +1,3). Tagesbootstrap, 10.000 Ziehungen
mit Zurücklegen der 22 Spieltage, gekoppelter Vergleich, NumPy-Seed 20261220.
Auffälligkeiten ≥80 %: Gast trifft mindestens einmal 5/10 bei 8,25 erwarteten
Treffern; X2 2/6 bei 4,85; Heimteam unter 2,5 28/36 bei 29,74.
Explorative Untergruppen, kein eigenständiger Nachweis. Der Archivzeitraum wurde bereits
für andere Fragen genutzt: zeitlich getrennt, nicht blind prospektiv. Keine Modell- oder Filteränderung.

<details><summary>Tageswerte zum Nachrechnen</summary>

Je Datum: Treffer, entschiedene Spiele, Summe der Modellchancen (auf drei Stellen gerundet),
erst ≥80 %, dann 60 bis <80 %. Ohne offene Fälle.

```text
Tag        W  n  sum(p)  W  n  sum(p)
2026-11-21 12 15 12.255 29 34 25.438
2026-11-22 3 5 4.116 6 11 8.375
2026-11-23 4 4 3.269 10 11 8.417
2026-11-24 3 3 2.535 12 18 13.454
2026-11-25 1 1 0.834 6 10 7.43
2026-11-26 4 5 4.149 9 10 7.409
2026-11-27 7 8 6.651 11 15 11.389
2026-11-28 9 11 8.998 32 40 30.242
2026-11-29 13 17 13.997 20 33 24.941
2026-11-30 2 2 1.652 14 15 11.376
2026-12-01 2 2 1.722 15 18 12.958
2026-12-02 3 3 2.508 11 16 11.588
2026-12-03 0 1 0.802 7 9 6.726
2026-12-04 6 6 5.051 14 20 14.628
2026-12-05 2 5 4.183 30 37 27.214
2026-12-06 12 14 11.568 29 35 25.56
2026-12-07 2 7 5.729 15 19 14.427
2026-12-08 6 7 5.826 11 15 10.817
2026-12-09 5 7 5.904 6 13 9.191
2026-12-10 4 7 5.946 7 11 8.021
2026-12-11 6 7 5.756 9 15 10.961
2026-12-12 5 6 5.038 27 36 26.912
```

Mit NumPy die sechs numerischen Spalten in Tabelle `s` einlesen:

```python
rng = np.random.default_rng(20261220)
v = s[rng.integers(len(s), size=(10000, len(s)))].sum(axis=1)
print(np.percentile(v[:, 0]/v[:, 1] - v[:, 3]/v[:, 4], [2.5, 97.5]))
print(np.percentile((v[:, 0] - v[:, 2])/v[:, 1], [2.5, 97.5]))
```

</details>

## Handball: fünf Ligen, getrennter Angriff und Abwehr

596 Endstände aus den fünf regulären `handball_pilot*_2026.json` (20.12.,
04:11 Uhr MEZ, `study_input` v1), validiert mit `handball_model_study._parse_archive`.
Je Liga chronologisch nach lokalem Spieltag sortiert und gruppiert. Jeder Vergleich
verwendet ausschließlich frühere Spieltage. Nach Abschluss eines Tages dessen Spiele
der Historie hinzufügen. Es handelt sich um spätere Archivstände, nicht um die
damaligen Empfangszeiten oder nachträglich als angezeigt gezählte Karten.
278 eindeutige Spitzenprognosen nach den bestehenden Mindestvoraussetzungen.
Für jedes geprüfte Spiel Produktions-`predict_1x2` und lokale `predict_with_breakdown`
auf derselben Historie verglichen: identische Wahrscheinlichkeiten bzw. identische Enthaltung.

| Liga | Endstände | Alle | Ab 60 % | Ab 60 % und beides besser |
|---|---:|---:|---:|---:|
| Deutschland | 147 | 56/72 | 41/47 | 28/31 |
| Dänemark | 133 | 56/77 | 34/44 | 24/32 |
| Frankreich | 112 | 33/48 | 22/26 | 19/21 |
| Spanien | 112 | 31/48 | 13/18 | 11/14 |
| Ungarn | 92 | 27/33 | 22/25 | 17/19 |
| Gesamt | 596 | 203/278 | 132/160 | 99/117 |

Der bisherige Torabstand liefert den Heimterm und den Stärkeunterschied S.
Eine zweite lineare Anpassung auf die Gesamtzahl der Tore mit denselben
Gegnern und derselben Schrumpfung (6) liefert den Tempounterschied T.
Angriff = (S + T)/2, Abwehr = (S − T)/2, positive Werte zugunsten des
Heimteams. Die Summe mit dem Heimterm ist der ursprüngliche Torabstand.
Keine Aufteilung bei nicht identifizierbarem Spielplan. Neue Fälle speichern den
optionalen, versionierten Beleg vor dem Preisabruf. Keine Umschreibung alter Fälle.

Treffer: alle 73,0 % (67,5–77,9), ab 60 % 82,5 % (75,9–87,6), davon beide
Stärken strikt für dieselbe ausgewählte Seite 84,6 % (77,0–90,0), übrige
33/43 = 76,7 % (62,3–86,8). Die Doppelstärke-Gruppe hatte schon 75,8 %
durchschnittliche Modellchance, die übrigen 69,3 %. Nach Abzug dieser
Erwartungsdifferenz verbleiben +1,3 Prozentpunkte (95 % −12,8 bis +15,2,
Tagesbootstrap wie oben mit 35 Tagen). Kein belastbarer Zusatzvorteil.
Kein Zugriff auf die spätere Form-/Remis-Testperiode.

Heutige Stichprobe: vier von fünf deutschen Paarungen mit passendem
Quellenstand und reproduziertem 1X2-Vektor. Hannover-Burgdorf – SC Magdeburg:
Angriff 3,05 und Abwehr 1,73 Tore zugunsten des Gasts, Heimterm 0,95 für
Hannover; Wahrscheinlichkeit Magdeburg unverändert 79,7 %. Für eine früher
entschiedene Partie keine nachträgliche Rekonstruktion aus neueren Informationen.

## Tennis

13.–20.12.: acht aufeinanderfolgende reguläre Serverjournale mit HTTP 403
für SofaScore und beide ESPN-Spielpläne. Pro Tag blieben Abfragen für
28 ATP- und 41 WTA-Ergebnisgruppen zurückgestellt, nicht 69 nachgewiesene Spiele.
Das ist kein Beleg für einen leeren Turnierkalender.

[API-SPORTS](https://api-sports.io/) führt kein Tennis. Die [Ereignisliste von
The Odds API](https://the-odds-api.com/liveapi/guides/v4/) hat keine vollständige
Satz-/Abbruchhistorie. [SportStatsAPI Spielplan](https://sportstatsapi.com/docs/api/tennis-matches/),
[Beispiel für Codes und Endstatus](https://sportstatsapi.com/tennis-api/),
[private Nutzung mit Quellenlink](https://sportstatsapi.com/faq/).

Der Adapter ist nur mit privatem Zugang und `SPORTSTATSAPI_KEY` in der gemeinsamen
Serverumgebung vorgesehen, ohne Schlüssel inaktiv. Kein Rückgriff auf andere Konten.
Nur im Tageslauf, wenn beide bisherigen Spielplanquellen scheitern und keine Teilpaarungen
vorliegen. Maximal zwölf HTTP-Anfragen für den Ersatzdienst pro Lauf einschließlich
Ergebnisabfragen. Maximal fünf Aufrufe je 61 Sekunden im selben Worker und 1 MiB
pro Antwort. Der Anbieter begrenzt das gesamte Konto, nicht nur diesen Prozess.
Eigene Identität, Tour, Spieler, Startzeit und bestätigtes Satzergebnis
sind für die reguläre Abrechnung erforderlich. Kein automatischer Fremdabgleich für
offene ESPN-Ereignisse, keine Auswertung von Aufgaben als regulärer Sieg.
Alte ESPN-Fehler bleiben als Dienstfehler sichtbar, auch bei einer erfolgreichen Ersatzliste.
Der erste echte Lauf mit privatem Zugang und die Deckung durch den Anbieter sind offen.

## Technische Nachweise

Zwei fehlerhafte Testannahmen bei `floor` auch auf Basis `9c96d37` reproduziert.
Schlusskurs und Ausführbarkeit prüfen jetzt beide Preisregeln explizit;
die produktive Preislogik ist unverändert. Zusätzlich offline geprüft: Eine
ausgefallene Tour meldet Teilfehler ohne die andere Tour zu verlieren.
Eine abweichende Spielerbezeichnung trotz identischer Initialen und Nachnamen
verhindert die automatische Abrechnung. Vollsuite getrennt von den gezielten Tests.

Bei der Überprüfung der ersten Version nachgezogen: unbekannter Status ist ein
Fehler, Name und native Spieler-ID bilden ein Paar. Die erste unveränderliche
Modellrevision trägt `sportstats_players_v1` (zwei verschiedene IDs in A/B-Reihenfolge).
Fehlende, vertauscht gebundene oder veränderte IDs sperren die Ergebniszuordnung.
Die aktuelle Anzeige einschließlich morgen und die Tennis-Historie prüfen den Zugriff
auch beim Lesen. Die private Quelle geht nicht in den anonymisierten RisikoBet-Export:
der spätere Leser kann die Datenquelle dort nicht mehr erkennen und sperren.

Fußball: Auf `9c96d37` schlägt die Verifikation von Spielerbelegen in drei
Testfällen reproduzierbar fehl. Seit `7b53f60` erzeugt der Schreiber optional
`context_football_player_games`, die geschlossene Leseliste kannte den Index nicht.
Ab `20ce4fe` wird ausschließlich die erwartete Definition zusätzlich akzeptiert.
Vertauschte Spalten, andere Bedingung, andere Großschreibung des Filterwerts
und fremder Objekttyp bleiben gesperrt. Keine Migration oder Änderung der Daten.

Offline: 787 Tests je Preisregel (darunter 28 Adaptertests). 160 weitere
Tests der Kontextprüfung, drei plattformbezogene Überspringungen, drei durch
Sandbox-Pfade oder Hardlinks blockierte Tests separat außerhalb der Sandbox
bestanden. Der Gesamtlauf begann vor den Korrekturen, daher kein Vollnachweis.

## Nachprüfung vor dem Release

- Der erste Gesamtlauf begann vor der Indexkorrektur. Für den zweiten
  Durchgang wurden sämtliche Testdateien in fünf disjunkte Gruppen aufgeteilt.
  Abgleich: Testmodul, Klasse, parametrischer Testname und Vorkommen gegen
  `python -m pytest tests --collect-only -q`. Ein erfolgreicher Nachtest ersetzt
  nur das gleichnamige Ergebnis, ohne Nenner oder Zahl der Tests zu erhöhen.
- Unter Windows sank der freie Speicher während mehrerer Tests unter die
  vorgeschriebene Reserve von 4 GiB. Kein Grenzwert wurde verändert.
  Die drei vollständigen Tennis-Speicherdateien (225 Tests), die drei
  Belegdateien (159 Tests) und die betroffenen Diagnosetests wurden auf
  einem Laufwerk mit freier Reserve wiederholt. Alle Eingaben synthetisch.
- `test_idle_or_healthy_worker_never_probes_provider[True-headers1]`:
  bei `tmp_path_retention_policy=failed` konnte pytest den Pfad eines
  gelöschten Ledgers erneut vergeben. Die Test-Fixture räumt den pro Pfad
  gespeicherten Governor nun nach jeder Variante ab. Produktives API-Limit
  und Behandlung verschwundener Datenbanken unverändert.
- `test_cricket_country_can_match_only_unique_reviewed_provider_identity`:
  zwei Logo-Manifeste mit identischer Änderungszeit lieferten die alte ID
  aus dem Cache. Jetzt ist der Inhalt (höchstens 128 KiB gültige lokale
  Metadaten, Cachegröße 1) der Schlüssel. Der Regressionstest erzwingt
  dabei auch eine andere Zuordnung bei gleicher Dateigröße.
  Keine Bild-Downloads. Beide Korrekturen: `0df166e`.

### Testabgleich (Windows, Python 3.12)

| Gruppe | Fälle | Direkt bestanden | Übersprungen | Im Nachtest geklärt |
|---|---:|---:|---:|---:|
| 1 | 3.720 | 3.651 | 22 | 47 |
| 2 | 4.193 | 4.147 | 37 | 9 |
| 3 | 3.520 | 3.475 | 12 | 33 |
| 4 | 3.086 | 3.066 | 14 | 6 |
| 5 | 4.044 | 4.030 | 14 | 0 |
| Gesamt | 18.563 | 18.369 | 99 | 95 |

Abgleich mit der aktuellen Testliste: 18.563 eindeutige Fälle aus 558 Dateien,
0 fehlend, 0 überzählig; nach den Nachtests **18.464 bestanden**, 99
übersprungen, 0 offen. Zusätzlich 115 bestandene Untertests, nicht als
separate Fälle gezählt. Das ist ein vollständiger Abgleich mit Nachtests,
kein durchgehend grüner Einzelprozess. Übersprungene Prüfungen (z. B.
Linux-Dateirechte) sind keine Erfolge; es gab keinen Test am Sportanbieter.

Unabhängige Gegenprobe nach Rückkehr der freien Reserve auf C: alle 95
ursprünglich roten Fälle des Gruppenlaufs auf dem ursprünglichen Laufwerk
erneut bestanden (inklusive der zwei Korrekturen). Identische Test-IDs und
Parameter per JUnit abgeglichen. Keine zusätzlichen Fälle im Nenner.

### Erster, vor den Änderungen gestarteter Gesamtlauf

Der ältere Einzelprozess lief bis zum Ende (2:14:26, 18.393 bestanden,
40 fehlgeschlagen, 16 Fehler bei der Einrichtung, 99 übersprungen).
Er hatte 15 Fälle weniger eingesammelt als der spätere vollständige Lauf.
Abgleich aller 56 roten Test-IDs mit den späteren Protokollen: 56 bestanden,
keine ungeklärte ID.

- 28 Fälle aus vier Fußball-/Kontextmodulen: vor der Änderung importierter
  Schema-Prüfer, siehe Indexkorrektur oben.
- 8 Fälle der nativen Diagnose beim Unterschreiten der Speicherreserve;
  auch auf C: mit freier Reserve wieder bestanden.
- 19 Fälle mit Git-Zugriff (16 E-Sport, 2 Multigoal, 1 Produktprüfung).
  Reproduzierbar allein mit dem Challenge-Test zur externen Schlüsselpflicht
  vor dem Multigoal-Test der unveränderten Altmärkte: Windows verlor bei der
  vollständigen Wiederherstellung von `os.environ` leere geerbte Variablen,
  Git meldete einen fehlenden Konfigurationswert. Nur die ausdrücklich
  benötigten Variablen der Ledger-Tests ändern und zurücksetzen (`68e70ed`).
  Dieselbe Reihenfolge danach 2/2, gemeinsam sechs Testmodule mit 206/206
  sowie 53 Untertests bestanden. Keine Änderung an der Anwendung oder Git.
- 1 Test zum Kleinstaatenfilter: Der laufende Prozess las per
  `inspect.getsource` die Nachbarfunktion aus der zwischenzeitlich
  geänderten Datei. In einem frischen Prozess mit konsistentem Quellstand
  mehrfach bestanden. Weder Filter noch Test gelockert.
