# Parallelversuch: Ketten und Einzelwetten

Vorab festgelegt: [Messvertrag](../superpowers/specs/2027-01-02-kettenvergleich-design.md).
Prospektiv ab Installation, keine Rekonstruktion aus dem früheren Systemvergleich.
Die erste Tagesgruppe mit vier passenden, unabhängigen Spielen bleibt erhalten.
Auch wenn drei Spiele bereits früher verfügbar sind, werden für den direkten
Vergleich die drei stärksten des gemeinsamen Vierers verwendet.

| Variante | Auswahl und Einsatz pro Zürcher Spieltag |
| --- | --- |
| chain3_kickoff | Top 3 nach Modell, dann Anpfiff aufsteigend. Bei Gleichstand zuerst höheres Modell, dann Spiel-ID. |
| singles3 | Identische drei Preise, je ein Drittel. |
| chain4_model | Vier nach Modell absteigend, dann Anpfiff und Spiel-ID. |
| singles4 | Identische vier Preise, je ein Viertel. |
| accumulator4 | Viererkombi, Gewinn nur bei vier Treffern; Bruttorückfluss = Produkt der Quoten. |

Kette: Startguthaben 1. Pro Schritt höchstens 1, bei geringerem Rest nur dieser.
Kein Nachschuss. Eine Einheit pro Tag und Variante, keine tägliche Wiederanlage.
Modellrechnung und Rangfolge unverändert. Der Preis entscheidet nur über die
Zulässigkeit; bei identischen Vierern entscheidet die Buchmacher-ID.
Simulation einer vorher festgelegten Reihenfolge, keine Live-Folgeaufträge.
Keine Behauptung zur tatsächlichen Verfügbarkeit bei SpinBetter, Mindestbeträgen,
Steuern oder Rundung. Keine Wetten platziert.

## Betrieb und Lesetest

Im Tages- und Quotenlauf nach Bestätigung der Standardkarten. Varianten verwenden
die erste belegte Hauptauswahl des Spiels (erste Seite) und dieselbe gebundene
Prognose. Nicht aus der Vorschau, nicht aus dem Modellpool. Für das Spiel
exakt passender Markt, Buchmacherangebot ab 1,20 und Beleg vor Anpfiff.
Anbieterstand höchstens 45, Abruf höchstens 35 Minuten alt beim Festschreiben;
kein Preis mit reinem Abrufzeitpunkt, abgeleitetem Preis oder früherer Revision.
Eine Seite mit unvollständiger Veröffentlichung reicht nicht. Keine neuen Timer.

Eigene Datei `runtime_state/chain_trial.db`, Prüfkennung `paired-default-chains-v1`.
Gleichzeitige Speicherung von Original und separater SHA-256-Prüfsumme im selben
Vorgang (Fehlererkennung, kein Schutz gegen absichtliche Änderung beider Tabellen).
Ein abweichender Beleg zählt als `rejected`. Die öffentliche Kombidatenbank bleibt getrennt.

Im Quotenjournal: `lead_receipt.chain_trial` bei regulärer Tagesansicht.
`waiting` = noch kein Vierer, `frozen` = Vierer festgehalten, keine Aussage über
den Ausgang. Die spätere Abrechnung verknüpft die revisionsgeprüften Ergebnisse
aus `forecast_evidence.db`. Der Quotenlauf erfasst die Karten vor seiner
Ergebnisverarbeitung. Aktuellen Stand nachher ohne Abruf aus dem Checkout lesen:

```
python -B -m chain_trial
```

`settled` = vollständig entschiedene Vergleichstage, `pending` = ohne eindeutige
Endstände, `void` = annulliert oder abweichender Anpfiff. Nur vollständig
gewertete Tage zählen für alle fünf Varianten. Auswertung nach Spieltag, nicht
nach Eingangszeit des Resultats. `roi` ist ein Anteil (0,05 = +5 %), bei n=0
null im JSON, nicht 0 %. `current_loss_streak` und `max_loss_streak` zählen
negative Tagessalden unter den gewerteten Tagen, `wipeouts` vollständige
Einsatzverluste, `max_drawdown_units` den Rückgang vom bisherigen Höchststand.
Eine Nachabrechnung kann historische Serien ändern. Kein automatischer Wechsel
der Einsatzregel und keine Gewinnprognose aus den Messdaten.

Lesekontrolle des vorhandenen VPS-Bestands am 02.01.2027, 08:47:57 Zürich,
vor Aktivierung: 20/20 Seiten-Haupttipps archivgebunden, 19 mit passender
Preisinformation, 0 gemeinsam frisch und ab 1,20. Eine Bestandsaufnahme, kein
Testergebnis zur Rendite. Kein Sport- oder Quotenabruf.

## Technische Prüfung

- Vollsuite Windows, Ausgangscode `7f08791`, alle 618 Testdateien in acht
  getrennten Gruppen. Quervergleich über Testmodul und Testname, einschliesslich
  der Nachtests, keine Doppelzählung. 19.867 bestanden, 115 Untertests bestanden, 99 übersprungen, keine ungeklärten Fehler.
- Vier Zeitüberschreitungen in `test_context_evaluator_cli`: Der Import des
  Rechenkerns lud NumPy und SciPy bereits vor der Argumentprüfung. Erst nach
  Prüfung der Eingaben laden (`823a97a`); alle sieben CLI-Tests inklusive
  Hilfe ohne wissenschaftliche Pakete bestanden. Zeitlimit unverändert.
- 200 Streamlit-Fehler einschliesslich Setup: fehlendes temporäres
  Skriptverzeichnis. Betroffene Module in frischen Testprozessen vollständig
  nachgeprüft. Für lange parallele Läufe unter Windows ein eigenes temporäres
  Verzeichnis je Testprozess verwenden.
- `test_real_sample_calls_actual_corpus_once` erreichte unter Parallelbelastung
  zweimal die 300-Sekunden-Grenze. Ohne konkurrierende Testprozesse 1.024
  Belege in 166,45 Sekunden bestanden; keine Zeit- oder Speichergrenze gelockert.
- Beide Preisregeln: je 428 gezielte Tests. Unabhängige Saldorechnung für
  ein festes Beispiel mit allen 16 Ergebnisfolgen × 24 Eingabereihenfolgen
  × 5 Varianten: 1.920 Übereinstimmungen. Kein Renditenachweis.
