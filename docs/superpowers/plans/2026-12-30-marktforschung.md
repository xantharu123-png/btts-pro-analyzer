# Market research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replay and compare the full known sports offer and actual historical receipts.
**Architecture:** Two independent offline passes, integrity-bound catalogue and aggregate-only SQLite reader. Run and verify locally before publishing the research report to the designated output folder.
**Tech Stack:** Python standard library, pytest.
**Spec:** docs/superpowers/specs/2026-12-30-marktforschung-design.md

## Global Constraints
1664 titles, 42338 positions, 74 packages, 8 sports. No API, DB exports, backup, timer or live promotion. First model, then price ≥1.20 (one unit). No inference from dated sample prices.

## Review Focus
- Missing or swapped input identities must not masquerade as full coverage.
- No use of period B or odds in the research selection.
- Full and half outcomes and unknown data must stay distinct.
- Wrong game, changed start, price revisions or late price must not improve ROI.
- One fixture counted once for uncertainty; no evidence is not 0%.

### Task 1: Offline end-to-end experiment
**Files:** scripts/market_lab/{catalogue,receipts,report}.py, tests/test_market_lab.py; docs/audits/2026-12-30-marktforschung.md.
**Interfaces:** catalogue.review(titles, positions, ...) -> per-contract records; receipts.measure(db, ...) -> aggregate only; report CLI consumes both with local output dir.

- [x] Write test_catalogue_identity (reject missing and inconsistent), test_blind (different B unchanged choice), test_split (half and push), test_price (1.20 not 1.19, no later replacement), test_time (stale, conflicting or post-start evidence), test_report (missing stays blank; coverage).
- [x] Run python -m pytest tests/test_market_lab.py -q. Expected: failures from missing features.
- [x] Implement archive loader, frozen questions, chronological scoring, then price join and comparable grouped metrics, CLI, diagnostics and coverage report. Verify 1664 and 42338 against the independent originals.
- [x] Run python -m pytest tests/test_market_lab.py -q. Expected: pass. Run real archived evaluation, independent totals and document limitations.
- [x] Commit scoped code and tests locally.

## Final checks
Run project tests and git diff --check, expect no new failures. No publication or hot path changes.
