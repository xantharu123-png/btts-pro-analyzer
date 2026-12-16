# Gasttor-Mischregel – prospektive Parallelprüfung v1

Festgelegt am 16.12.2026 vor der ersten Erfassung. Ausgangspunkt 2ae9012,
Hypothese aus der lokalen Heimfavoriten-Rückprobe. Nur Messcode.

- Ausschließlich regulärer Wettfinder-Tageslauf, nur der heutige Spieltag
  ab 17.12.2026 (Zürich), dieselben 31 nationalen Ligen wie im Archiv.
  Keine Vorschau, manuelle Suche, Wiederholung per Force oder Zusatzabfrage.
  Erstes vollständiges Paar vor Anpfiff je nativer Begegnung, mit den
  unveränderten Gewichten des Trainings vor 2026. Heimsieg laut Basis >50 %:
  alle 40 Basismärkte unverändert. Sonst gemeinsame Korrektur für Gast ohne
  Auswärtstor, Gastgeber ohne Heimgegentor und beide Gegnermerkmale. Nur
  vollständige Fälle in beiden Armen. Keine Quote, kein Eingriff in Tipps.
- Feste Kohorte: erste 1 000 vollständige Paare nach Anpfiff und Fixture-ID
  mit einem im regulären Formvergleich binnen sieben Tagen gültig
  zugeordneten FT. Erst nach Ablauf der sieben Tage jeweils mitzählen.
  Vorher keine Zwischenvergleiche öffnen. Keine Resultatabfragen ergänzen.
  Höchstens 3 000 gespeicherte Paare bis einschließlich 14.06.2027.
  Bei fehlender Deckung keine Freigabe. Abweichende Anpfiffe oder
  Identitäten nicht verbinden; weder Unentschieden noch Verlust schätzen.
- Mindestbreite: 20 UTC-Spieltage, 15 Ligen, 500 Fälle mit Heimsiegchance
  ≤50 %, 200 darüber. Mindestens 60 % der gespeicherten Paare bis zum
  Kohortenende mit passendem Resultat. Offene und nicht nutzbare Fälle
  getrennt berichten. Das ist eine Prüfung des abgerechneten Teilbestands.
- Gast über 0,5: Brier und Log-Loss müssen beide mit negativer oberer
  95-%-Grenze für die gepaarte Differenz sinken (UTC-Spieltage als Cluster).
  Absoluter Fehler im Mittel darf nicht steigen. Zusätzlich über die
  40 Märkte die vier bisherigen Kriterien aus form_strength_measurement:
  beide oberen Grenzen negativ (Ligen), Log-Loss besser in mindestens
  zwei Dritteln der Ligen, keine Verschlechterung über 2 Prozentpunkte je
  ausreichend besetztem Band, 1X2-Log-Loss nicht höher. Keine automatische
  Aktivierung, kein Nachjustieren nach Ansicht. Bei Erfolg getrennte
  produktive Implementierung mit Paritätstest, Review, CI und Deployment.
  Ohne Sieg bleibt das heutige Modell. Keine Aussage über Wettgewinn.

## Prüfung

Nach dem regulären Lauf auf dem VPS aus dem App-Verzeichnis nur
`/opt/betboy/venv/bin/python -B -m scripts.away_shadow_report` ausführen
(Konto betboy, kein Neustart). `stored`: rechtzeitig gespeicherte Paare,
`linked`: FT vorhanden, `eligible`: nach einheitlicher Wartezeit auswertbar.
Bei `collecting` keine Ergebniswerte ansehen. `insufficient` und
`not_passed` beenden den Versuch ohne Wechsel; `passed` erfordert die oben
beschriebene getrennte Umsetzung. Der Dienst protokolliert die zusätzliche
Erfassung als `away_goal_shadow`. Kleine eigene Datei im Laufzeitverzeichnis,
keine Veränderung an bestehenden Datenbankschemata oder dem Ergebnisabruf.

Offline-Gegenprobe auf 127 Archivspielen der Liga 164: alle 5 080
Marktwerte auf 1e-10 gleich zum ursprünglichen Replay; 43 Spiele unverändert,
84 mit gemeinsamer Korrektur. Parität ist kein Nachweis eines Vorteils.
