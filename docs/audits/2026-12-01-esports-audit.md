# E‑Sport: Datenreparatur und getrennte Modellprüfung

Baseline: Produktion `23f7018`, normaler Lauf am 01.12.2026. Keine neuen
Sport- oder Anbieterabrufe für die Analyse, keine Datenbankkopie.

## Was entschieden und was repariert wurde

- Neue, überprüfbare Spielinformationen setzen den alten E‑Sport-Beleg bei
  abweichendem Gegnerpaar, Serienformat oder Termin außer Kraft. Die
  gespeicherte erste Prognose bleibt unverändert; sie wird weder erneut
  angezeigt noch als Treffer/Fehlschlag für die veränderte Partie gewertet.
  Wettfinder und RisikoBet filtern auch ihre bereits publizierten Ansichten.
  Der alte Beleg wird nicht durch eine rechnerisch unbelegte Auswahl ersetzt.
- Der Scanner zählt ungültige Identitäten nicht gegen das bestehende Budget
  für die historische Prüfung. Explizite Forfaits, doppelte/ungültige
  Gegnerpaare und widersprüchliche Ergebnisse fließen nicht als Historie ein.
  Explizit bestätigte Forfaits mit gebundener Identität werden im Modellarchiv
  neutral behandelt. Das ist keine Aussage zur Buchmacherabrechnung.
- Ein Budgetabbruch mitten im Quotenlauf ist kein erfolgreicher Leerabruf.
  Wenn keine neuen Preise erhoben wurden, bleiben alte, weiterhin zeitlich
  begrenzte Belege mit ihrem tatsächlichen Abrufzeitpunkt erhalten. Es wird
  keine unbekannte Quote ergänzt. Nur ein vollständiger Leerabruf darf den
  beobachteten Bestand auf null setzen.

## Qualitätsnachweis, nicht Wettbilanz

Basis sind erste gespeicherte Vorab-Modellprognosen im VPS-Schattenarchiv,
nicht die auf dem Bildschirm ausgewählten Karten und keine platzierten
Wetten. 417 von 714 normal beendeten Prognosen trafen (58,4 %, deskriptives
95-%-Wilsonintervall 54,8–62,0 %; Abhängigkeiten innerhalb der Turniere nicht
berücksichtigt). Die angezeigte Modellwahrscheinlichkeit lag im Mittel bei
63,3 %. Vor der Korrektur waren 95 bereits gestartete Vorgänge noch offen;
94 davon waren mehr als eine Woche alt. Für das Vorhersagefehler- oder
Renditeurteil werden offene Fälle nicht als Siege oder Verluste gezählt.

Explorativer, strikt zeitlich getrennter Vergleich (`esports_model_audit.py`):
Training September/Oktober nach Zürcher Spieltag und nur bereits vor November
bekannten Endständen (534 verwendbare Fälle). Novemberprüfung 97/170 Treffer
(57,1 %, Wilson 49,5–64,3 %), davon in der Untergruppe mit Rohmodellchance ab
70 %: 27/45 (60,0 %, Wilson 45,5–73,0 %), bei durchschnittlich 76,4 % Modellchance.
Bereits bekannte Rohzahlen motivierten diese Nachprüfung; sie ist kein neuer
prospektiver Freigabetest.

| Schätzung | Brier (kleiner ist besser) | Log-Loss |
| --- | ---: | ---: |
| Unverändertes Elo | 0,2526 | 0,7025 |
| 50 % konstant | 0,2500 | 0,6931 |
| Historische Trefferquote 58,8 % konstant | 0,2453 | 0,6838 |
| Nur mit früheren Daten angepasste Schrumpfung Richtung 50 % | 0,2463 | 0,6862 |

Der einfachere historische Vergleich ist hier besser. Die Schrumpfung
erzeugt weder bessere Auswahlrichtungen noch einen bewiesenen Marktvorteil.
Der getrennte strenge Marktvergleich fand nur 1 passendes Ereignis unter
641 abgerechneten, kausalen E‑Sport-Auswahlen im Evidenzarchiv. Kein belastbarer
Renditevergleich und keine Freigabe daraus.

## Was die nächsten regulären Läufe messen

Der 60-Tage-Vergleich reduziert den Elo-Einfluss vergangener Serien mit der
Zeit (nach 60 Tagen halb). Er verwendet dieselbe Auswahl, dieselben
verifizierten Serien und keine Quoten. Der normale Job speichert pro neuem
Erstbeleg nur die Vergleichswahrscheinlichkeit, Beleg-Hash, Zeitpunkt und
Varianten-ID. Keine Rohhistorienkopie, keine neuen Timer oder Abrufe.
`esports_model_audit.py` bewertet Paare erst nach einem passenden Endstand und
weist Disziplin und Serienformat getrennt aus. Nichts aktiviert sich
automatisch. Die vor dem Release aufgezeichneten alten Signale behalten ihre
Werte; sie eignen sich mangels erhaltenem vollem Rohinput nicht für eine
nachträgliche Neuberechnung der Zeitgewichtung.

Die Wirkung von Kadern, Ersatzspielern, spielbezogenen Maps/Veto,
Patch und Belastung bleibt offen. Turnierkader sind keine bestätigte
Aufstellung einer konkreten Partie. Keine pauschalen Ersatzwerte und keine
zusätzlichen Wettmärkte, bevor der Basispfad und exakte Marktpaare tragen.
