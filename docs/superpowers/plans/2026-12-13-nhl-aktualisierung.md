# NHL-Aktualisierung Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Den letzten tatsächlichen NHL-Endstand in die nächste noch offene Partie übernehmen und Torhüter, Ausfälle und Belastung mit belegten Daten rechnen.

**Architecture:** Tageslauf und regulärer Preisworker nutzen die bereits eingelesene offizielle NHL-Historie. Die Preisquelle bestimmt nie Modellwerte. Personaldaten sind ein eigener zeitgebundener Prüfpfad, kein stiller Ersatz für fehlende Vorabmeldungen.

**Tech Stack:** Python 3.12, SQLite, pytest.

**Spec:** docs/audits/2026-10-16-nhl-source-intake.md sowie NHL-Auftrag vom 13.12.2026.

## Global Constraints

- Keine Extrascans, zusätzlichen Anbieteranfragen oder Backups; keine Änderung an anderen Sportarten.
- Kein Rückdatieren oder Umschreiben eingefrorener Belege. Nur gültige Vorabmeldungen; niemals die Starter der Zielpartie aus dem Endbericht ableiten.
- Keine numerische Personalfreigabe ohne zeitlich unabhängigen Nachweis (mindestens 200 Zielspiele und D1/D2); keine Änderung an der NHL-Top-Prüfung.

## Review Focus

- Datumswechsel Nordamerika/Zürich und Sommerzeit dürfen das Vorspiel nicht ausschließen.
- Verschobene oder bereits begonnene Spiele dürfen keine neue Prognose erhalten.
- Eine fehlerhafte NHL-Seite darf unabhängige Sportarten nicht blockieren.
- Zwei Quotenläufe mit identischer Historie dürfen nicht zweimal neu rechnen.
- Fehlende oder verspätete Personalmeldungen sind keine Bestätigung der Einsatzfähigkeit.

### Task 1: NHL-Folgepartien und belegter Kontext

**Files:** team_sport_prices.py, wettfinder_automation.py, scanners/hockey_scanner.py, nhl_refresh.py, tests/test_nhl_refresh.py, bei Bedarf Kontextmodul und zugehörige Tests.

- [ ] Im Offline-Test den Modellstand vor dem Vorspiel erstellen, danach echten Ergebnisparser und dieselbe Modellfunktion benutzen. Prüfen: ein neues Spiel, beide Seiten neu, keine Rückdatierung, Wiederholung ohne Änderung. Quellen- und Kontextgrenzen negativ prüfen.
- [ ] `python -m pytest tests/test_nhl_refresh.py -q` – rot mit unverändertem Modell bzw. fehlendem Kontext.
- [ ] Im regulären Ablauf Beobachtungszeit, native IDs und Spielzeit prüfen. Nur neue relevante Ergebnisse mit dem vorhandenen Modell verarbeiten. Belegte Eingaben getrennt von ungeprüften Effekten behandeln.
- [ ] `python -m pytest tests/test_nhl_refresh.py tests/test_nhl_overnight_window.py tests/test_team_sport_prices.py -q` – grün; angrenzende Tests und komplette CI ausführen.
- [ ] Geprüfte Änderungen isoliert committen, nach Review und grüner CI mergen und ohne erneuten Scan ausliefern.
