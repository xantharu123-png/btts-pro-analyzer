# NHL – Personaldaten und prospektiver Paarvergleich, 13.12.2026

Auftrag: Torhüter, Ausfälle und Belastung wirklich rechnen, Folgepartien nach neuen Endständen aktualisieren, kein Extrascan, kein Backup. Anschluss an #210 und [den Quellenvertrag](2026-10-16-nhl-source-intake.md).

## Vorab festgelegtes Verfahren

- Die letzte Mannschafts-Fangquote und Starts in 72 Stunden bleiben. Zusätzlich nur bei zwei vollständigen letzten Mannschaftsberichten: Anteil der Feldspieler-Eiszeit des vorletzten Spiels, dessen Spieler im letzten Spiel nicht eingesetzt wurden (Kaderwechsel, ausdrücklich keine aktuelle Verletzung). Die Einsatzzeit des bestätigten Torhüters und seine Fangquote aus den letzten zwei belegten Spielen berücksichtigen auch einen Wechsel; ohne Startbestätigung keine Zuordnung.
- Bestätigte Ausfälle: Anteil der letzten Feldspieler-Minuten mit gemeldetem Ausfall bei vollständiger Verfügbarkeit. Keine Nachricht ist kein Nullwert. Eindeutige IDs, konkrete Ansetzung und lokaler Empfang vor dem Start. Vertrauensgrenze: ausdrücklich durch den Betreiber geprüfte offizielle Quelle; keine Textsuche, kein Scraper, keine rückdatierten Nachrichten. Nur interner Import, kein Kundeneingang.
- Dieselbe gepaarte Regression wie #210, keine Quoten oder fest gesetzten Zuschläge. Pro Spiel und Faktorgruppe nur die erste belegte Vorabentscheidung, an zwei veröffentlichte Modellseiten gebunden. Abrechnung gegen genau den jeweils jüngsten nativen Endstand, Rücknahmen und Verlegungen ausschließen. Messung getrennt von Haupttipps und NHL-Top-Test. Kein Blick auf die Güte vor der vorab festgelegten Mindestgröße. Ein laufender Vergleich ist nicht der unabhängige D1/D2-Nachweis und schaltet kein Modell frei.
