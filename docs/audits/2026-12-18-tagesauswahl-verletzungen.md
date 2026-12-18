# 18.12.2026 – Fußball: Ausfälle bei Doublebet und öffentlichen Tageskombis

Auftrag: Keine pauschale Ablehnung allein wegen nicht abgedeckter oder
fehlender Verletzungsdaten. Nur bestätigte, spieler- und marktbezogene
Gegenargumente berücksichtigen. Neue öffentliche Tageskombis nutzen wie
Doublebet die Prüfungen des automatischen Laufs bis einschließlich 24 Stunden.

## Auswahl

- Doublebet v17, einschließlich der Vorschau, und neue öffentliche Kombi-Bausteine.
  Ohne Verletzungsbeleg weder Bonus noch Abzug, keine Behauptung „alle fit“.
  Fehlendes Wetter oder H2H, echte Vetos, Widersprüche und Zukunftsdaten
  bleiben Ausschlussgründe. Manuelle Prüfungen behalten das 75-Minuten-Fenster.
- Unveränderte Modellwerte, Preis- und Terminregeln. Keine Ersatzrichtung und
  keine erfundene prozentuale Wirkung. Keine rückwirkende Neuberechnung von
  veröffentlichten Scheinen. Der separate Vergleichspfad bleibt unverändert.
- Die Prüfung liest nur native API-Football-Belege, die zum Entscheidungszeitpunkt
  vorlagen: exakte Spiel-ID und Terminrevision, Team und Spieler-ID. Nur eine
  aktuelle, eindeutige Meldung „Missing Fixture“ (Ausfall oder Sperre) in der
  letzten zugehörigen Teamliste zählt. Fraglich, Rücknahme, Trainerentscheid,
  Transfer oder bestätigte Kaderzugehörigkeit zählen nicht als Ausfall.
- Rollenregel für die Auswahl, kein neu trainiertes Wahrscheinlichkeitsmodell:
  mindestens zwei Startelfeinsätze mit positiven regulären Minuten in derselben
  Rolle unter den letzten drei erfassten Kadernennungen des Spielers für genau
  dieses Team in 30 Tagen. Torhüter/Abwehr betreffen die Defensive, Stürmer
  den Angriff. Mittelfeld nur offensiv, wenn in den betreffenden Starts auch
  jeweils ein eigenes Tor oder eine Vorlage verzeichnet ist.
- Die Abrechnung der konkreten Wettart entscheidet die Richtung. Beispiel:
  Ein fehlender Heimstürmer spricht gegen Heimtore über 0,5, nicht pauschal
  gegen die ganze Begegnung. Ein fehlender Heimtorhüter kann gegen Gasttore
  unter 1,5 sprechen. Keine automatische Aufwertung der Gegenseite; kein
  pauschaler Ausfallfilter für Ecken, Karten oder uneindeutige Torbereiche.
- Ein partieller SQLite-Index auf vorhandenen Einsatzbelegen entsteht erst
  durch den nächsten regulären Fußball-Schreibvorgang für Einsätze/Ausfälle.
  Keine Datenspiegelung, kein Anbieterzugriff im Auswahlschritt. Vorhandene
  Altbestände ohne Index werden beim Seitenaufruf nicht vollständig durchsucht.
  Bis zum Indexaufbau bleibt die Spielerrolle unbekannt.

## Leseprobe vor Veröffentlichung

Am 18.12.2026 vormittags MEZ, gespeicherter Stand des Wettfinders auf dem VPS.
Bestandszählung, keine Hochrechnung: 781 Fußballmärkte aus 85 Spielen für
heute und morgen. 63 Spiele ohne abgedeckte Ausfallliste; bei 22 Spielen
127 gemeldete Ausfälle. Für 53 dieser Meldungen gab es frühere Einsatzbelege.
Bei sieben Spielen ließ sich eine relevante Rolle zuordnen.

Vor dem ersten regulären Indexaufbau wurden für diese Leseprobe dieselben
Spieler- und Ereignisschlüssel einmal im Speicher zugeordnet. Die Rollenprüfung
verwendete die vollständigen vorhandenen Einsatzbelege. Für den 18.12.:
zwei statt einer Doublebet-Auswahl. 118 Kombi-Bausteine aus 23 Spielen nach
Anwendung der Tagesfrist, davon 107 aus denselben 23 Spielen nach Prüfung
der Rollen. Das sind Kandidaten vor Belegbindung und Scheinauswahl, keine
nachträgliche Veröffentlichung und kein Beleg für eine höhere Trefferquote.

## Prüfnachweis

Je 415 gezielte Offline-Tests unter floor und gate, einschließlich der
aktuellen und zurückgezogenen Meldungen, unterschiedlicher Anbieter,
Startelf- und Rollenbelege, Markt-Richtung, 24-Stunden-Grenze,
Abgrenzung zum Vergleichspfad und unveränderter Preisregeln. Ruff grün.
Separate Prüfung nach dem nächsten regulären Schreiben: Existenz des
Teilindexes und tatsächlich veröffentlichte Scheine rein lesend kontrollieren.
