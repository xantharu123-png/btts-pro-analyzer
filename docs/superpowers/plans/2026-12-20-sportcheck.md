# Tennis, Handball und Fußball Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Unabhängige Spielpläne, belegte Stärken und ein überprüfbarer Hauptkartenvergleich.
**Architecture:** Geschichte nur lesen. Neue Angaben aus dem normalen Lauf, keine zusätzlichen Timer.
**Tech Stack:** Python 3.12, NumPy, pytest, SQLite.
**Spec:** [Sportcheck](../specs/2026-12-20-sportcheck-design.md)

## Global Constraints

Keine Extrascans, Backups, gekauften Zugänge, Preismerkmale oder neuen Auswahlgrenzen.

## Review Focus

- Ohne verwertbare Spielpläne ist ein Zugriffsausfall kein leerer Spieltag.
- Gleichnamige Spieler bei fremder Quelle dürfen keine Abrechnung bewirken.
- Nicht trennbare Gegnergruppen dürfen keine scheinbare Stärke erhalten.
- Nachträgliche Spiele oder Preise dürfen keine gespeicherten Gründe verändern.
- Fehlende Hauptkarten und offene Ergebnisse gehören nicht in den Nenner.

### Task 1: Handball

- [x] In `tests/test_handball_pilot_model.py` und `tests/test_handball_publication.py` Heimvorteil, gegensätzliche Stärken, untrennbare Gegner und unveränderte erste Berechnung prüfen.
- [x] Vorher/nachher `python -m pytest tests/test_handball_pilot_model.py tests/test_handball_publication.py -q`.
- [x] `handball_pilot_model.py`: Torabstand und Gesamtzahl → Angriffs-/Abwehrdifferenz. In `handball_pilot.py` einfrieren, in `handball_publication.py` validieren, in `wettfinder_surface.py` erklären.
- [x] Archiv je Ligatag ausschließlich mit davor beendeten Spieltagen vergleichen.

### Task 2: Tennis

- [x] In `tests/test_tennis_sportstats.py` Tagesgrenze, Einzel, Turnier, Belag, Provider-ID, reguläres Ende und Ausfall reproduzieren.
- [x] `python -m pytest tests/test_tennis_sportstats.py -q` vor/nach Umsetzung.
- [x] `tennis/sportstats.py` und `scripts/tennis_daily.py`: optionaler Spielplan-/Ergebnisadapter, begrenzte Antworten, konfigurierter Zugriff nur im Tageslauf. Eigener Namensraum auch in Publikation und Abrechnung.
- [x] Ohne Schlüssel keine externen Zugriffe auf neue Quelle; keine Freigabe ohne Quellennachweis.

### Task 3: Nachprüfung

- [x] `consumer_tip_performance.build_consumer_tip_performance_report`: 20.11.–12.12., erste Hauptkarte, eindeutige Spiele, getrennte Tage, Tagesbootstrap.
- [x] Bericht in `docs/audits/2026-12-20-sportcheck.md`, `python -m pytest tests -q`, `git diff --check`, `STATUS.md`. Keine ungefragte Veröffentlichung.
  Nachweis: Gruppenlauf mit einzeln abgeglichenen Nachtests (siehe Bericht); Freigabe zum Push und Deploy durch den Nutzer.
