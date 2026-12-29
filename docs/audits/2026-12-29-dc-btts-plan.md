# Doppelchance & beide treffen – Prüfplan vom 29.12.2026

Vor Auswertung der bedingten Treffer festgelegt. Rohe Saisonhäufigkeiten 12
waren aus der Vorprüfung bekannt, nicht die ausgewählten Spiele.

- BetBoy 6ff2ddc, 14 Football-Data-Ligen, ab 2019/20. Training bis 2023/24.
  Gewichte dann einfrieren. 2024/25 und 2025/26 getrennt und zusammen testen.
  Nur ältere Kalendertage; Standardkalibrierung darf wie im Tageslauf wachsen.
  Keine Marktpreise. Vorhersagevergleich auf denselben Spielen, nicht auf
  verschiedenen Filtern. Keine Behauptung historisch angezeigter Tipps.
- Gemeinsame Verteilung über BTTS-Heimsieg/Remis/Auswärtssieg/kein BTTS.
  Korrektur per multinomialer Regression mit log(p) als Offset, L2=100 auf
  standardisierte Merkmale, kein Tuning. Signale: schwächerer der beiden
  Angriffe (Tore/Saisonspiel), Gegentorquote des Modellfavoriten, Torquote
  des Außenseiters, geringe Remischance, Torerwartung der Begegnung und
  beidseitiger Tabellendruck. Favorit aus der aktiven Siegchance, nicht Quote.
  Mindestens fünf Saisonspiele je Team, Torstatistiken mit fünf Ligaspielen
  als Prior. Druck: für beide je ein drittes Team mit gleicher Spielzahl
  2–3 Punkte voraus, gewichtet nach Saisonfortschritt. Keine bewiesene
  Siegpflicht; Punkte nach 3/1/0, keine Sondersanktionen. Bei wiederholter
  Heim-/Gastpaarung (möglicher Ligateilung) Saison ab diesem Tag auslassen.
- Kontrolle ohne Druck. Hauptkriterium: weniger Brier-Fehler je Markt auf
  denselben Spielen in beiden Folgejahren und obere Grenze des gepaarten
  Wochen-Bootstraps unter null (95 % simultan für drei Märkte, Bonferroni);
  Log-Loss darf im Gesamtvergleich nicht steigen. Kontrolle der Auswahl
  ab 45,5 % bei beiden Modellen, pro Spiel und Markt genau eine Entscheidung.
  Für Übernahme muss zusätzlich der neue Filter beide Jahre über 45,5 %
  treffen, die untere gepaarte Wochenstichproben-Grenze der Trefferquote
  insgesamt darüber liegen und die Trefferquote gegenüber dem alten Filter
  insgesamt nicht sinken. Keine Freigabe aufgrund kleiner Teilgruppen oder
  einer verbesserten Auswahl allein. Mehrere Märkte nicht addieren.
  Nur bei Vorteil und mit konsistenter gemeinsamer Verteilung integrieren.
- Keine Rendite aus Beispielquoten. Vorhandene Live-Belege separat.
