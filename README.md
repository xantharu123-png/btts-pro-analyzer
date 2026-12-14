# BetBoy

Persönliche Sportanalyse-App: Wettfinder, eigene Suche, RisikoBet, Daily3,
15K und manuell bestätigte Wettbuchhaltung. Modellschätzungen sind keine
Gewinnzusagen; Softwaretests belegen keine Überrendite.

Quellen im regulären Lauf: [Ball Exclusives](https://ballexclusives.com/data/)
für NBA-Spielplan und Ergebnisse, [PlayerWON](https://www.playerwon.ca/data/nhl/availability/)
für NHL-Kadermeldungen ohne API-Schlüssel. [Zuordnung, Zeitfilter und Grenzen](docs/audits/2026-12-14-nba-nhl-quellen.md).

## Wo weiterarbeiten?

- **Aktueller Stand auf einer Seite:** [STATUS.md](STATUS.md).
- **Aktiver Checkout:** `.worktrees/audit-repairs-20261013`, Branch
  `codex/audit-repairs-20261013`. Der ältere Hauptcheckout enthält fremde WIP.
- **Aktueller Abgleich:** [Audit vom 17.10.2026](docs/audits/2026-10-17-claude-gegenpruefung.md).
- **Aufbau, Start und Prüfung:** [ARCHITECTURE.md](ARCHITECTURE.md).
- **Arbeitsregeln für Codex/Claude und Audit-Stand:** [AGENTS.md](AGENTS.md); Reparatur-Branch
  `claude/audit-repairs-20261019` (Worktree `.worktrees/claude-audit-repairs-20261019`),
  Protokoll [docs/audits/2026-10-19-audit-reparaturen.md](docs/audits/2026-10-19-audit-reparaturen.md).
- **Restarbeiten:** jeweils oberster datierter Abschnitt in
  [TODO_AKTUELL.md](TODO_AKTUELL.md). Darunter steht historische Evidenz,
  keine zusätzliche aktuelle Freigabe.

Keine Secrets, Laufzeitdatenbanken, privaten Sicherungen oder QA-Ausgaben
committen. Keine automatische Bereinigung alter Checkouts. Produktion auf
dem VPS ist getrennt von GitHub; ein Push allein ist kein Deployment.
