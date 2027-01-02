# BetBoy Kettenvergleich Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Reproduzierbare, gepaarte Messung im regulären Lauf.
**Architecture:** Separates Belegbuch mit bestehendem Einfrier- und Ergebnisvertrag.
**Tech Stack:** Python 3.12, SQLite, pytest.
**Spec:** docs/superpowers/specs/2027-01-02-kettenvergleich-design.md

## Global Constraints

Nur aktuelle Hauptkarten und vorhandene Daten; kein Netz im Messpfad. Keine neuen Timer oder sichtbaren Tipps.

### Task 1: Tagesrechnung und Verlustfolgen

**Files:** Create chain_trial.py, tests/test_chain_trial.py.
**Interfaces:** returns_for_day(slip, outcomes), summarize(days) für Aufgabe 2.

- [ ] pytest tests/test_chain_trial.py -q: Rot bei fehlender Rechnung. Reihenfolge,
  Verlust im ersten Schritt, Resteinsatz, Nullsaldo, Tages-ROI und Serien testen.
- [ ] Mit Dezimalarithmetik Gewinn und Verlust je Einheit berechnen. Derselbe Test grün.
- [ ] Lokaler Commit: testbare Kettenrechnung.

### Task 2: Gemeinsames Belegbuch und reguläre Messung

**Files:** Modify chain_trial.py, daily_accumulators.py, daily_accumulator_performance.py, tip_publication.py, tests/test_chain_trial.py.
**Interfaces:** record_trial und report nutzen die Tagesrechnung aus Aufgabe 1.

- [ ] pytest tests/test_chain_trial.py -q: Rot für Auswahl, Uhren, Belegbindung,
  Wiederholung, offene und ungültige Ausgänge, beide Worker-Einstiege.
- [ ] Vierer vor Start einfrieren. Ergebnisprüfung nur lesend und mit identischen
  Prognosen. Ausfälle der Messung vom Produkt isolieren.
- [ ] Dieselben Tests plus tests/test_tip_publication.py und tests/test_daily_accumulators.py grün.
- [ ] Lokaler Commit: reguläre Messung. Abschluss: beide Preisregeln testen, git diff --check.

## Review Focus

Zeitpfeil, gemeinsame Preise, eindeutige Teilnehmer, fester Einsatz, keine Selektionswechsel, keine Nebenwirkungen.
