# Fußball: Spielwoche ±7 Tage – Prüfplan vom 26.12.2026

Vor Auswertung festgelegt, Basis a3995b1, ohne Quoten. Hypothese: kurze Anstoßabstände,
nachgewiesene Startelfwechsel und unterschiedliche Belastung vor/nach wichtigen
Spielen erklären Abweichungen der unveränderten 1X2-Verteilung. Kein pauschaler Abschlag.

- Alle Klubwettbewerbe mit nativen IDs im bestehenden Beobachtungsbestand. Alle damaligen
  Prognosen der Produktionsversion aus form_pairs, je Partie einmal. Kontext spätestens
  bei captured_at, Ziel selbst ausschließen; keine späteren Rückschlüsse aus Endständen.
- Training ab 27.11. bis vor **12.12.2026 00:00 UTC**, inklusive Ergebnisbeleg vor Schnitt.
  Prüfung nur für spätere Prognosen mit Start ab Schnitt und Ergebnis vor 26.12. 00 UTC.
  Keine Optimierung auf dem Prüfteil. Offene, widersprüchliche oder verlegte Fälle ausweisen.
- Gemeinsames reguliertes 1X2-Offsetmodell (L2 = 10). Kalendertempo beider Teams,
  Wettbewerbswechsel, belegte Rotation/Minuten und Spielphase. Fehlend bleibt unbekannt:
  kein aus fehlenden Spielen abgeleiteter Ruhetag. Unbelegte Einflüsse verschieben nichts.
- Gleiches Spiel, gleicher Markt. Brier-Summe über drei Ausgänge und Log-Loss müssen
  beide sinken. Für Aktivierung zusätzlich obere Grenze des 95%-Intervalls (gepaart nach
  UTC-Spieltag, Normalapproximation) für beide Differenzen unter null, mindestens 200
  geprüfte Spiele auf mindestens zehn Tagen, mindestens 30 Vergleiche mit belegtem
  Folgetermin, 30 mit Startelfwechseln und 30 mit wettbewerbsübergreifenden Terminen.
  Ein nachträglich bekannter Spielplan beweist keinen nutzbaren Vorabvorteil.
- Keine Auswirkung auf angezeigte Tipps ohne bestandene Prüfung. Das Vorhandensein
  eines Spieltags allein ist kein Nachweis einer bestimmten Motivation.

## Ergebnis: keine Aktivierung

Der vorhandene, preisfreie Heim/Remis/Gast-Vektor bleibt **öffentlich unverändert**.
Das hier ist kein Test der grünen Hauptkarten oder eines Einsatzgewinns. Die
Vorhersage des wahrscheinlichsten Spielausgangs ist nicht der Tipp über alle Märkte.

- Quelle: reguläre Produktionsbelege in `football_form_comparison.db` (with_home,
  with_draw, with_away) und hashgeprüfte Inhaltsbezüge aus `context_models.db`
  (native `base_fixture`, Empfangsuhr), beide nur lesend. Keine Datenbankkopie.
  Vergleich am 26.12.2026, Version `challenge-engine:legacy-form-strength-joint-calibration-v1`.
- 1.446 Reihen: 28 mit mehrfacher Spiel-ID, 459 ohne rechtzeitige Entscheidung und
  2 mit widersprüchlicher Bindung ausgeschlossen. 571 im Training, 386 in der späteren
  Prüfung (39 Wettbewerbe, 13 UTC-Starttage). Nicht alle konfigurierten Ligen sind
  im Test vertreten. Das Form-Archiv umfasst Klubspiele, nicht die Nationalelf.
- Je **205/386 (53,1 %)** richtige 1X2-Spitzen, deskriptives Wilson-95%-Intervall
  48,1–58,0 %. Bei 104 Spielen hatten beide Seiten unterscheidbare Merkmale;
  je 48/104 (46,2 %, 36,9–55,7 %). Die anderen Spiele bleiben im Gesamtnenner.
- Der erste Durchlauf hatte 106 unterscheidbare Fälle. Nach der Gegenprüfung
  werden ausstehende Zwischenspiele nicht mehr übergangen. Die Testkriterien
  und Gewichte wurden nicht auf den Prüfteil abgestimmt. Wiederholungen nach
  Datenkorrekturen sind kein neuer unabhängiger Test.

| Kennzahl | Aktuell | Spielwoche | Änderung mit 95%-Intervall |
|---|---:|---:|---:|
| Brier | 0,593926 | 0,593923 | −0,000003 [−0,000824; +0,000819] |
| Log-Loss | 0,993878 | 0,993998 | +0,000120 [−0,001030; +0,001269] |

Bei beiden Kennzahlen ist weniger besser. Die Tagescluster-Intervalle sind bei
13 Tagen nur Näherungen. Der Vorteil ist **nicht belegt**.

## Was tatsächlich gemessen wurde

1. Je Klub alle **beobachteten** Spiele per nativer ID, exakt 168 Stunden vor und
   nach Anpfiff. Zugehörigkeit, Heim/Gast, Uhrzeit und letztes bekanntes Datum vor
   Prognose werden geprüft. Ein verschobener Termin ersetzt den alten auch jenseits
   des Fensters. Für kommende Spiele nur am selben Zürcher Tag erneut belegte NS-Termine.
   Kein behaupteter vollständiger Kalender; insbesondere ein später fehlender Eintrag
   ist kein Beleg für eine spielfreie Woche.
2. Spieltempo je Seite = Summe 1/(1 + Abstand in Tagen), davor und danach getrennt.
   Merkmal Wettbewerbswechsel beim jeweils nächsten/vorherigen Termin. Erfasste
   Anstoßabstände sind **kein** direkt gemessener Erholungszustand.
3. Wechsel der tatsächlich bekannten Startelf (auch zwischen zwei vorherigen Spielen),
   gemeldete Minuten der heutigen Elf bei vollständigem Nachweis. Kein aktuelles
   Aufgebot rückwirkend aus dem Endstand; bei fehlenden Minuten kein Nullersatz.
4. Belegte Spielphase: K.-o., Play-offs, Meister- und Abstiegsrunde gegenüber
   regulärer Runde bzw. Gruppenphase; Interaktion mit der Belastung und Rotation.
   Keine willkürliche Gewichtung einer Marke oder Liga. Keine Vorhersage von
   Schonung, Motivation oder Tabellenzielen. Die separate rechnerische Meisteranzeige
   der Bundesliga bleibt Anzeige. Fehlende/ungeklärte Phasen werden nicht geraten.
5. Merkmale nur im paarweisen Vergleich. Gemeinsame Logit-Korrektur (+η, 0, −η)
   auf die bestehende 1X2-Verteilung, η aus dem Training. Nicht belegte Merkmale
   erzeugen keinen Zuschlag. Keine zweite Schätzung der Grundverteilung.

Für 149/386 Fälle waren Anstoßabstände beidseitig bekannt (38,6 %, 33,9–43,5 %).
Davon 15 Fälle mit mindestens einem Wettbewerbswechsel, 15/386 insgesamt
(3,9 %, 2,4–6,3 %). Keine einzige beidseitig verwertbare Paarung für aktuelle
Startelfwechsel oder Folgetermine (je 0/386; oberes Wilson-Limit 1,0 %).
Auch im Training jeweils null, 17 Wechsel zwischen Wettbewerben. Lernbare
Signale waren damit überwiegend bisheriges Kalenderaufkommen und Wechsel der
Wettbewerbe. Eine Wirkung der aktuellen Rotation oder der konkreten Spielbedeutung
ist **nicht getestet**, wenn der zugehörige Koeffizient mangels Daten null bleibt.

Zusatzdiagnose eine Minute vor Anpfiff, nicht freigabefähig: 572 Trainingsfälle,
386 spätere Spiele, 205/386 für beide, Brier-Differenz −0,000005
[−0,000825; +0,000816], Log-Loss +0,000119 [−0,001029; +0,001266].
Gleiche Lücken. Diese Aussage gilt nur für die verwendeten nativen Belege,
nicht für alle Daten beim Anbieter.

## Betrieb und Wiederholung

- Lokal eingebaut, nicht veröffentlicht. Keine Änderung des Produktionsmodells,
  kein manueller Lauf, Backup oder Kopieren einer Produktionsdatenbank.
- `python -B -m scripts.football_week_report`, optional `--last-minute`. Nur aus
  dem App-Verzeichnis mit vorhandenen Archiven; `--window START SPLIT END` mit drei
  zeitzonenbewussten Zeitpunkten für getrennte spätere Prüfungen. Keine automatische
  Freischaltung. Die damalige Abdeckung kann nicht nachträglich befüllt werden.
- Für eine **separat freizugebende** Beobachtung ist
  `BETBOY_FOOTBALL_WEEK_CAPTURE=1` vorbereitet (Standard aus). Nur für den
  normalen Tageslauf mit Formvergleich. Ersetzt je abgefragter Liga den NS-Aufruf
  durch ein Datumsfenster derselben Saison; keine zusätzliche Anfrage, bisherige
  429-Regel. Die Sondertermine gehen ausschließlich in den existierenden
  Belegspeicher, nicht in Spielauswahl oder Preis-/Detailabfragen. Damit werden
  weder nicht abgefragte Pokale noch fehlende Aufstellungen ergänzt.
- 494 Tests + 32 Untertests je Preisregel, 15 betroffene Dateien, Ruff grün.
  Keine Vollsuite. Testdaten rein synthetisch, Rücktest nur auf echten Belegen.
