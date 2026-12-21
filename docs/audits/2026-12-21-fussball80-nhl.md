# Fußball: 80-%-Markierung; NHL: Filter und Modellvergleich

Stand 21.12.2026, 09:01 Uhr Zürich, Produktionsbasis fb123c9. Nur vorhandene
Belege ausgewertet, keine Quoten im Modell, keine Anbieterabrufe.
Die neue Farbe betrifft allein den sichtbaren Fußball-Haupttipp im Wettfinder
ab ungerundeten 0,80. Kein Filter, keine neue Rangfolge oder Modelländerung.

## NHL ab 60 Prozent

Erste vor Spielbeginn veröffentlichte H2H-Hauptkarte je NHL-Spiel
(wettfinder_default_event_leads; inklusive Verlängerung und Penaltyschießen).
Vorperiode 23.11. 00:00 bis vor 20.12. 09:46 Zürich; nicht in die neue
Sieben-Spieltage-Prüfung einrechnen. 95-%-Wilson-Intervalle, deskriptiv.

| Gruppe | Treffer | Anteil [95 %] |
|---|---:|---:|
| Alle | 85/145 | 58,6 % [50,5–66,3] |
| A: ≥ 60 % | 51/73 | 69,9 % [58,6–79,2] |
| B: A plus Vorteil in Angriff und Abwehr | 49/65 | 75,4 % [63,7–84,2] |
| A ohne B | 2/8 | 25,0 % [7,1–59,1] |

71 der 73 Stärkevergleiche aus dem passenden Snapshot, zwei anhand der
bekannten Historie mit reproduzierter Vorabchance ergänzt. Nur acht
abweichende Entscheidungen, keine Regeländerung. Erstes neues Zeitfenster
bis 21.12. 06:00: A und B wählen dieselben fünf Spiele. Bei der Ablesung
drei davon entschieden (1/3), zwei offen. Kein Beleg für einen Zusatznutzen.

## Form und Belastung – historischer Paralleltest

89 entschiedene erste NHL-Hauptkarten vom 23.11. bis 12.12., vor dem
Torhüterarchiv. Jeweils dieselbe **tatsächlich veröffentlichte** Basischance
und derselbe Gegner. Ziel: Sieger, nicht Rendite. Je Variante höhere
Siegchance wählen. Historische Eingaben nur mit dem zum Modellzeitpunkt
bekannten Ergebnisstand; keine späteren Resultate als Trainingsdaten.
Form = Abweichung von der vorher erwarteten Leistung über fünf Spiele;
Belastung = Starts in 72 h und Spiel am Vortag (US-Ostzeit).
Bestehende regularisierte Logit-Korrektur (nhl_comparison.estimate), je
Ziel 227–353 vollständige frühere Spiele, Teamstärke je Trainingswoche vor
Wochenbeginn geschätzt. Kein Anpassen der Schwellen am Ergebnis.

| Variante | Richtig [95 % Wilson] | Brier ↓ | Log-Loss ↓ | Seitenwechsel |
|---|---:|---:|---:|---:|
| Öffentliche Basis | 51/89 [46,9–67,1 %] | 0,22380 | 0,63670 | 0 |
| Form | 50/89 [45,8–66,0 %] | 0,22447 | 0,63815 | 3 |
| Belastung | 52/89 [48,0–68,1 %] | 0,22354 | 0,63608 | 3 |
| Beides | 52/89 [48,0–68,1 %] | 0,22397 | 0,63701 | 5 |

Brier-Differenz kombiniert +0,00017 [−0,00450; +0,00448], Log-Loss
+0,00031 [−0,00935; +0,00942]. Gepaarter Tagesbootstrap über die 16
belegten Zürcher Tage, 10.000 Ziehungen, Seed 20261221, 95-%-Perzentile.
Belastung allein: Brier −0,00027 [−0,00500; +0,00400], Log-Loss
−0,00062 [−0,01048; +0,00838]. Bis 06.12. bessere Brier-Werte für
beide Belastungsvarianten, ab 07.12. schlechter, trotz 21 statt 20
Treffern aus 40. Kein stabiler Vorteil.

Zeitbindung: Nur bis latest_result_observed_at der jeweiligen Originalkarte
eingegangene Ergebnisse verwendet. Ein Schnitt bei modeled_at allein hätte
in 60 Fällen andere Eingaben geliefert. Mit dem Ergebnisstichtag stimmen
89/89 Modell-Eingabehashes und 89/89 Ausgangschancen (Toleranz 1e−9).
Die historische Prüfung ist explorativ, keine Öffnung des prospektiven Tests.

## Torhüter und Entscheidung

581 archivierte Saisonspiele, davon 420 vollständige Trainingsbeispiele für
Form und Belastung. Für 53 Spiele gab es Meldungen, bei 33 beide Starter.
Für 21 sind auch Fangquote und Eiszeit in den letzten 72 Stunden beidseitig
vor dem Anspiel belegt, alle 21 mit Form und Belastung. Unter 40
Trainingspaaren kein Fit, kein Ersatz durch geschätzte Starter.

Version nhl-form-load-personnel-v4 bleibt im regulären Parallelbetrieb.
41 Messungen zum Ablesezeitpunkt, 33 gepaart. Keine vorzeitige
Auswertung. [Prüfvertrag](2026-12-16-nhl-form-und-personal.md):
mindestens 200 unberührte Spiele der jeweiligen Gruppe und D1/D2.
Weder Filter noch Modell aktivieren.
