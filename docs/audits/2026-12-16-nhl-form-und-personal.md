# NHL: Form, Belastung und Personal · 16.12.2026

## Historische 60-%-Frage

Feste vom Nutzer vorgegebene Grenze am **ungerundeten** Modellwert; keine
Suche nach einem günstigsten Grenzwert. Nur NHL, Sieg inklusive OT/SO.
Zeitfenster nach Spielbeginn Europe/Zurich. 95-%-Wilson-Intervalle je Quote;
wiederkehrende Teams und gemeinsame Spieltage können die Unsicherheit erhöhen.

| Quelle | unter 60 % (Ø p) | ab 60 % (Ø p) |
| --- | --- | --- |
| Frühe Modellpaare | 46/93 = 49,5 % [39,5–59,4] (54,7 %) | 50/74 = 67,6 % [56,3–77,1] (66,9 %) |
| Erste veröffentlichte Hauptkarten | 23/57 = 40,4 % [28,6–53,3] (54,6 %) | 42/59 = 71,2 % [58,6–81,2] (66,6 %) |

1. Frühe archivierte **Prognosen**, kein Nachweis einer sichtbaren Karte.
   01.10.–11.11.2026, Stichtag 20.11. 00:00 MEZ (vor Pilot und NHL-Top).
   forecast_evidence.db: H2H, native 202602-IDs, sports-prematch-research-v1,
   team-sport-descriptive-v1. Je Spiel erste vollständige kausale Zwei-Seiten-Revision
   (identischer Snapshot, Zeiten und Teams; Summe 1; keine gleich hohen Seiten),
   Favorit gegen belegte native Schlussabrechnung. Unter 60 % im Oktober
   26/54 und im November 20/39, darüber 29/47 und 21/27. 167 eindeutige Spiele.
2. Hauptkarten im regulären Wettfinder, 21.11.–16.12.2026 bis 20:21 MEZ.
   consumer_tips.db: wettfinder_default_event_leads, erste belegte Karte je Spiel.
   Bis 15.12. Verbraucherbericht in Fünf-Tage-Fenstern, am laufenden Tag
   Einzelbindung an forecast_id und kausale Abrechnung. Gleiche Modellversion.
   116 entschieden, 2 unverknüpft ausgeschlossen, keine doppelten Spiele.
   21.11.–03.12. unter 60 % 3/10 vs. ab 60 % 11/14; 04.–16.12. 20/47 vs.
   31/45. Brier insgesamt je Gruppe 0,2692 vs. 0,1945 (unterschiedliche
   Ausgangswahrscheinlichkeiten, kein gepaarter Modelltest).

Das schwächere Segment blieb in beiden Datenquellen hinter seiner mittleren
Prognose zurück. Kein unabhängiger Nachweis einer optimalen Sperre, kein
Renditetest. 57 der 116 Hauptkarten wären entfallen, davon auch 23 Treffer.
Keine Filteränderung. Keine Quoten, kein Öffnen des gesperrten NHL-Top-
Marktvergleichs oder der Kontext-Güteprüfung.

## Echte Berechnung, getrennt von der Freigabe

- In Tageslauf, Aktualisierung nach neuem Endstand und späterer Personalrechnung:
  nhl-form-load-personnel-v4. Für beide Mannschaften die letzten fünf
  Ligaergebnisse derselben Saison und Spielart minus der jeweils **vor** der
  Spielwoche berechneten Siegchance gegen genau diesen Gegner. Heimrecht und
  Angriffs-/Abwehrstärken stecken bereits im Grundmodell. Überstunden/Shootout
  gehören zum Siegergebnis, nicht zu den regulären Toren. Ein nicht rechtzeitig
  vorliegendes Ergebnis oder eine fehlende Vorerwartung stoppt dieses Fenster.
- Belastung: Starts während 72 Stunden und Spiele an aufeinanderfolgenden
  US-Ostküsten-Kalendertagen. Kein gemessener Erholungsschlaf, keine individuelle
  Diagnose. Aktiver bestätigter Torhüter: gehaltene Schüsse / Schüsse gegen ihn
  summiert aus bis zu fünf fortlaufend belegten Teamspielen, eigene Eiszeit in
  den letzten 72 Stunden. Kein Schluss vom späteren Ziel-Boxscore auf den Starter.
  Eine Lücke innerhalb der 72 Stunden macht dessen Belastung unbekannt,
  ältere Lücken brechen den Rückblick ab. Vorhandene Bankplätze sind 0 Minuten.
- Pro Herkunft getrennte Ausfallgröße: ESPN meldet Anzahlen, nicht Spieler-
  oder Eiszeit-IDs. Zeitanteile von bestätigten Ausfällen bzw. gemeldeten
  Abwesenheiten aus anderen Quellen werden damit nicht gemischt.
- Gepaarte regularisierte logistische Korrektur mit eingefrorener Grundchance
  als Offset. Je exakter Gruppe mindestens 40 vollständige Trainingspaare mit
  Variation; keine frei gesetzten Prozentpunkte. Getrennte Schätzungen für
  Form + Belastung, zusätzlich Starter, zusätzlich Ausfallquelle und vollständige
  Kombination. Ein Teilmodell wird nicht als vollständige Kombination gezählt.

### Messung und Grenzen

Die ersten gebundenen Paare je Spiel und Gruppe werden im vorhandenen
trials_v1 gespeichert, getrennt von v3. Beide Modellseiten, Start, Uhr,
Eingabehash, Feldbereiche und Übereinstimmung der Korrektur geprüft.
Abdeckung über nhl_trial_log.coverage(root, now, version=nhl_context_fit.VERSION);
keine Güte vor Öffnung. Neu eingegangene Teamergebnisse oder Rücknahmen seit
dem Modellstand warten auf die beidseitige Aktualisierung. Maximal acht
Torhüter- und zwei Ausfallversuche täglich wie bisher. Letzter Torhüter-Slot
geschützt wie der freie Ausfall-Slot. Kein neuer Dienst.

Am 16.12. vor der Änderung 500 gepaarte Trainingsfälle für Spielanzahl,
nur einer für die Fangquote des bestätigten Starters im Zwei-Spiele-Fenster,
null für Ausfälle. Fehlende Ausfälle bleiben unbekannt. Keine nachträgliche
Auffüllung der Vorabbelege mit Endberichten. Öffentliche p und das unveränderte
Original bleiben bis zum unabhängigen Freigabenachweis getrennt. Auch 40
Trainingsfälle oder 200 gemischte Gruppen sind keine Freigabe: mindestens
200 unberührte unterschiedliche Spiele der passenden Gruppe plus D1/D2 nötig.
Der generische Vertrag für reguläre Hockey-Tore ist keine Zulassung für diesen
H2H-Siegermarkt. Keine automatische Umschaltung.
