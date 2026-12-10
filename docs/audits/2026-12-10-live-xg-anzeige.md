# Live-Wettfinder: Frühphase und fehlendes xG

Am 10.12.2026 wurden im regulären Ticker 166 gespeicherte Messpunkte aus
17 Spielen zwischen 21:02 und 21:15 Uhr (Zürich) geprüft. In 12 der 17 Spiele
fehlte beim ersten Messpunkt (Minute 1–3) mindestens ein xG-Wert. Beim nächsten
Messpunkt waren die Werte für alle zwölf dieser Spiele vorhanden. Die App
zeigte den fehlenden Modellinput, obwohl die Analyse vor Minute 15 ohnehin
keinen Tipp ausgeben durfte. Die Stichprobe belegt das Anzeigeproblem, nicht
eine allgemeine Abdeckungsquote des Anbieters.

- Bei frischem, gültigem Live-Spielstand in Minute 0–14 gilt derselbe Hinweis
  in der Liste und im Tippfeld: «Noch zu früh für einen Live-Tipp».
- Ab Minute 15 bleibt der Tippstatus bei fehlendem xG neutral; nur die
  Spielstatistik des ausgewählten Spiels erklärt die konkrete Lücke.
  Ungültige Daten und fehlende Detailstände behalten ihre eigenen Zustände.
- Keine Änderung der Modelle, Quoten, Abrufe, Archive oder Wettfreigabe.

Offline-Regression mit dem echten Analysepfad und der Spieltafel:
Minute 0, 2, 14 und 15, Statistik ohne xG, leerer und nur als Spielstand
vorliegender Stand, widersprüchliche Daten und Halbzeit. Ohne Tipp entsteht
kein Tippbeleg. Kein zusätzlicher Sportscan für die Prüfung.
