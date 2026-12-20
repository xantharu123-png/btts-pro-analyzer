# Volleyball und Spielbedeutung Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sechs Volleyballligen und belegte Spielsituation in BetBoy.
**Architecture:** Eigenständiger Satzrechner. Begrenzte Tagesquelle und gemeinsame Auswertung sportlicher Fakten im Wettfinder.
**Tech Stack:** Python 3.12, NumPy, pytest, Streamlit.
**Spec:** [Auftrag](../specs/2026-12-20-volleyball.md)

## Global Constraints

Modell vor Preis. Keine Zusatzscans, Backups, Live-Proben oder neuen Abhängigkeiten. Kein Schwellen-Tuning.

## Review Focus

1. +/- Handicap nicht vertauscht.
2. Doppeltes oder verlegtes Spiel gibt keine falsche Auswahl.
3. Einzelliga-Ausfall stoppt nicht das übrige Programm.
4. Titel ist nicht gleich Rotation; keine falsche Playoff-Logik.
5. Vorschau verschwindet zum Spielbeginn.

---

### Task 1: Satzmodell

**Files:** volleyball_model.py; tests/test_volleyball_model.py
**Interfaces:** forecast(game, history) -> Forecast | None
- [x] Test schreiben: test_set_lines: bei p=0,5 gilt P(+1,5)=0,6875, P(−1,5)=0,3125. test_cutoff: fehlende acht Spiele je Team, gleicher Zürcher Tag, falsche Endstände und Dubletten liefern keine zusätzliche Evidenz.
- [x] python -m pytest tests/test_volleyball_model.py -q → rot wegen fehlender Funktion.
- [x] Gewicht 2**(-Alter/180), Fenster 365, Ridge 2/4. Sechs disjunkte Endstände, Sieg, Satz 1, Satzhandicaps ±1,5/±2,5, Satzsummen.
- [x] Vorigen Test erneut starten → grün.
- [x] Nur geprüfte Dateien einchecken: git commit -m "BetBoy Satzmodell".

### Task 2: Quelle und Tageslauf

**Files:** volleyball_daily.py, wettfinder_automation.py; tests/test_volleyball_daily.py
**Interfaces:** scheduled_volleyball() -> dict, read_volleyball(now=...) -> tuple
- [x] Test schreiben: test_regular_only: kein Aufruf bei Force/Teilscan. test_revision: andere Startzeit verwirft alte Auswahl, fremde Liga, Timeout und veralteter Tag bleiben isoliert. test_floor: falsches Vorzeichen nicht binden.
- [x] python -m pytest tests/test_volleyball_daily.py -q → rot wegen fehlender Funktion.
- [x] Nur regulärer Tageslauf mit begrenztem Budget, Zeitlimit, API-SPORTS und eigener atomarer Datei, versionierte Eingabeprüfung.
- [x] Vorigen Test erneut starten → grün.
- [x] Nur geprüfte Dateien einchecken: git commit -m "BetBoy Quelle und Tageslauf".

### Task 3: Sportkontext

**Files:** match_stakes.py und vorhandene Datenpfade; tests/test_match_stakes.py
**Interfaces:** context facts for a pregame fixture
- [x] Test schreiben: test_title: Gleichstand noch erreichbar ist nicht entschieden; test_format: Playoffs kein Meisterbeweis; test_no_leakage: keine nachträglichen Ereignisse. test_sports: alle Sportarten und fehlende Daten.
- [x] python -m pytest tests/test_match_stakes.py -q → rot wegen fehlender Funktion.
- [x] Belegte Phase, Gegnervergleich, Terminfolge und Ausfälle nach Quelle trennen. Keine ungeprüften Faktoren in Modell-p.
- [x] Vorigen Test erneut starten → grün.
- [x] Nur geprüfte Dateien einchecken: git commit -m "BetBoy Sportkontext".

### Task 4: Wettfinder

**Files:** app.py, wettfinder_surface.py; tests/test_volleyball_ui.py
**Interfaces:** build_volleyball_cards(...) -> tuple
- [x] Test schreiben: test_group: ein Spiel, Alternativen, vollständige Namen und korrekte Handicap-Erklärung; test_time: nach Anpfiff unsichtbar, keine Geldfreigabe.
- [x] python -m pytest tests/test_volleyball_ui.py -q → rot wegen fehlender Funktion.
- [x] In Übersicht und Sportfilter mit bestehenden Ansichtsfunktionen; echte Anzeige nicht als Gewinn zählen.
- [x] Vorigen Test erneut starten → grün.
- [x] Nur geprüfte Dateien einchecken: git commit -m "BetBoy Wettfinder".

Release: Historienabgleich lokal, Regression und Ruff, PR mit CI; nur geprüften Merge per Fast-forward, App neu starten und beide Healthchecks verifizieren.
