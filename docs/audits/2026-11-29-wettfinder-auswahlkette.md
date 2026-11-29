# Wettfinder-Auswahlkette nach Sport und Markt

Produktionsprobe vom 29.11.2026, 19:49 Uhr Zürich (`2bb67ff`). Nur die
vorhandene Tagesdatei, Handball-Berichte und die Anzeigelogik gelesen;
keine zusätzlichen Sport- oder Quotenabfragen. Noch nicht gestartete
Auswahlen des gespeicherten Heute-/Morgen-Fensters, nicht Zahl der Spiele:

| Sport | Auswahlen geladen | Zulässig im Katalog | Übersicht ab 70 % | Bester je Wettart, 0 % |
|---|---:|---:|---:|---:|
| Fußball | 236 | 156 | 42 | 78 |
| Eishockey | 6 | 3 | 2 | 3 |
| E-Sport | 1 | 0 | 0 | 0 |
| Handball | 1 | 1 | 0 | 1 |
| Tennis | 0 | 0 | 0 | 0 |
| Basketball | 0 | 0 | 0 | 0 |
| Cricket | 0 | 0 | 0 | 0 |

Das sind verschiedene Stufen. Der Anzeigefilter kann eine bestehende
Handball-Auswahl verbergen, aber keine fehlende Tennis- oder Basketball-
Prognose erzeugen. Der Handball-Bericht bestätigte den regulären Lauf aller
fünf Ligen. Das Betriebsfenster umfasst die vorhandenen Modellstände, nicht
alle realen Veranstaltungen. Der [Torbereich-Audit](2026-11-29-torbereiche-vergleich.md)
belegt zusätzlich, warum schmale Torbereiche im früheren Ranking verloren gingen.

Ziel der Korrekturen sind Daten, reale Preisbelege und vergleichbare
Markt-Auswahl vor der Wahrscheinlichkeitssortierung. Fehlende Sport- oder
Marktabdeckung bleibt eine Daten-/Modelllücke. Ohne Vergleich an späteren
Spielständen kein Gewinn- oder Qualitätsnachweis; keine künstlichen
Sportplätze und keine Preiswirkung auf die Modellwahrscheinlichkeit.

## Bestätigte Fehler vor der Anzeige

- **Torbereiche:** Der gespeicherte abgeleitete Preisbeleg wurde beim
  Wiederaufbau der Auswahl nicht mitgeführt. Eine Prognose ab 65 % konnte
  dadurch trotz vorhandenem Preisbeleg aus dem Katalog fallen. Das Lesen
  übernimmt ausschließlich den Beleg derselben Partie, Auswahl und
  Modellrevision. Rohzeilen oder fremde Startzeiten sind kein Ersatz.
- **Teamtorbereich 1–3:** Bereits empfangene vollständige Angebotsseiten können
  passende Teamtorlinien 0,5 und 3,5 beitragen. Der Nachweis verwendet nur
  gemeinsam beobachtete Preise eines eindeutig identifizierten Buchmachers,
  prüft beide Seiten und den Zeitpunkt vor Anpfiff und bildet die Differenz
  pro Anbieter. Widersprüche und Teilseiten liefern keinen neuen Beleg. Es
  entsteht keine direkt platzierbare Quote, kein neuer Prognosemarkt und
  keine zusätzliche Anfrage.
- **Hockey/Basketball:** Der Nachtlauf übergab nur Preiszeilen aus den
  Spiel-Schnappschüssen, keine schon modellierten Zeilen. Damit griff seine
  eigene Modellpriorität nicht. Zudem konnten die ersten acht Spiele nach
  drei Stunden erneut alle Plätze belegen. Jetzt werden auch Modellzeilen
  übergeben. Innerhalb derselben Priorität kommen nach Minutenaufschüben
  zuerst noch nie bzw. am längsten nicht geprüfte Spiele. Cap, Pause,
  Wartelistenvorrang und Anbietertakt ändern sich nicht.
- **Nicht durch dieses Release gelöst:** Fehlende Tennis-/Basketball-Modelle
  im beobachteten Bestand und zusätzliche Handball-Märkte. Die neue
  Live-Druck-Berechnung bleibt separat, bis echte aufeinanderfolgende
  Live-Schnappschüsse gegen Endstände ausgewertet werden können.
