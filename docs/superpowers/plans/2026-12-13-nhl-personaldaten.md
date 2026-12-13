# NHL-Personaldaten Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Vorabpersonal, Einsatzlast und Nachweis vor Spielbeginn im regulären NHL-Pfad.
**Architecture:** B1-Belege und Teamprognosen bleiben unverändert. Ein separater Paarvergleich verwendet die realen Zeitstempel.
**Tech Stack:** Python 3.12, SQLite, pytest
**Spec:** docs/audits/2026-12-13-nhl-personaldaten.md

## Global Constraints

Kein Extrascan, kein Backup. Keine Quote, keine Tippfreigabe, kein Öffnen des gesperrten Tests.

## Review Focus

- Wechsel des Keepers: frühere belegte Einsätze desselben Spielers zählen.
- Unvollständiger Spielbericht: keine erfundene volle Besetzung.
- Falsche oder verspätete Vorabmeldung: nicht übernehmen.
- Wiederholung, falsche Entscheidung oder abweichende Ansetzung: keine Doppelzählung.
- Korrigierter oder zurückgezogener Endstand: gegen letzte Revision prüfen.

### Task 1: Eiszeit und Torhüter
**Files:** nhl_comparison.py, tests/test_nhl_comparison.py
**Interfaces:** measure(path,target,history,cutoff,*,archive=None) -> dict, recorder(path,report) -> callback
- [ ] Keeperwechsel, fehlender Bericht, Einsatzwechsel testen: `assert side["rotation_share"] == .5`, `assert side["starter_save_rate"] == .9`.
- [ ] Run: python -m pytest tests/test_nhl_comparison.py -q. Expected: FAIL, rotation_share fehlt.
- [ ] _side(team,prior,current,start) um Eiszeiten und Keeperleistung aus den letzten zwei Berichten erweitern.
- [ ] Run: python -m pytest tests/test_nhl_comparison.py -q. Expected: PASS
- [ ] Commit: git commit -m "Measure NHL roster turnover and returning goalies"

### Task 2: Bestätigte Spielmeldungen
**Files:** nhl_personnel.py, tests/test_nhl_personnel.py
**Interfaces:** ingest(path,notice,now) -> dict; B1-Belege für measure, interne CLI ohne Netzwerk.
- [ ] Reale B1-Verknüpfung prüfen: `assert facts["out_share"] == 960/2073`, `with pytest.raises(ValueError): ingest(path, late, now)`.
- [ ] Run: python -m pytest tests/test_nhl_personnel.py -q. Expected: FAIL, fehlender Import.
- [ ] Implementiere ingest(path,notice,now) in nhl_personnel.py, nur exakte native ID, Ansetzung, offizielle Referenz und Beobachtungszeit, keine Rückdatierung.
- [ ] Run: python -m pytest tests/test_nhl_personnel.py -q. Expected: PASS
- [ ] Commit: git commit -m "Accept verified pregame NHL personnel receipts offline"

### Task 3: Dauerhafte Blindprüfung
**Files:** nhl_trial_log.py, wettfinder_automation.py, tests/test_nhl_trial_log.py
**Interfaces:** capture(document,root,now) -> dict; coverage(root,now) -> dict. Verwendet recorder und B1.
- [ ] Teste Nachlauf und Korrektur: `assert report["recorded"] == 1`, `assert coverage(root,now)["paired"] == 0` bei Rücknahme, identischer Wiederholung und falscher Ansetzung keine weitere Messung.
- [ ] Run: python -m pytest tests/test_nhl_trial_log.py -q. Expected: FAIL, kein Aufzeichner.
- [ ] Nach erfolgreichem Schreiben der Tages- und Preisläufe capture auf den aktuellen freigegebenen Datensatz anwenden. Vorabfälle mit exakten Seiten, Zeit, Modellhash und Faktoren sichern. Offline nur Zählung pro Gruppe gegen native Endstände.
- [ ] Run: python -m pytest tests/test_nhl_trial_log.py tests/test_nhl_refresh.py -q. Expected: PASS
- [ ] Commit: git commit -m "Keep blind NHL comparisons across regular publications"
