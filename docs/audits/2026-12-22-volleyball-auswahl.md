# Volleyball: erster Markt nach Spielprofil · 22.12.2026

Auftrag: nicht mehr pauschal das Ereignis mit der geringsten Hürde anzeigen.
Vor dem Umbau am 22.12. um 08:06 Uhr Zürich standen in der gespeicherten
Tagesdatei 19/19 Spiele (heute und Vorschau) mit +2,5 an erster Stelle.
Das ist eine Bestandszählung, keine Bilanz angezeigter oder gewonnener Tipps.

## Vor dem Vergleich festgelegte Anzeigeregel

Der Favorit ergibt sich aus beiden ungekürzten Spielsiegchancen, nicht aus
der Quote oder dem Heimrecht. Dieselbe Verteilung über die sechs möglichen
Endstände und dieselbe Mindestpreisprüfung wie bisher. Nur die Auswahl ändert sich.

- Unter 60 % Siegchance für beide: Satzanzahl, höchste Modellchance zuerst.
- Ansonsten zuerst −2,5 (3:0), dann −1,5 (3:0 oder 3:1) beim Favoriten,
  jeweils nur ab 60 % für genau diese Linie.
- Wenn keine solche Linie verfügbar ist: +1,5 beim Außenseiter, wenn
  mindestens zwei eigene Sätze wahrscheinlicher sind als weniger. Sonst Sieg
  des Favoriten. +2,5 des Außenseiters bleibt als letzte passende Alternative.
- Nur Mehrheiten über 50 %. Keine passende Auswahl nach Mindestpreis und
  Anzeigefilter: kein Ersatz durch ein Favoriten-Plus. Der Detailvergleich
  behält sonstige Modellwerte. Keine neue Freigabe für Wettscheine.

Das ist eine Darstellungsregel, keine neu trainierte Strategie. Die
60-%-Grenze ist nicht anhand der Ergebnisse optimiert. Für die Tagesbilanz
zählt der eingefrorene Hauptmarkt, ein Aufruf nur bei identischer Karte.
Früher gespeicherte Belege bleiben unverändert, auch am Umstellungstag.

## Historischer Vergleich

`python -B -m scripts.volleyball_lead_replay C:/Projekt/BetBoy/output/volleyball-20261220`
liest ausschließlich 18 bereits vorhandene Liga-Saison-Dateien von API-Volleyball
für DE, FR, IT, PL, CH und TR. 2022/23 dient als Vorlauf. Ohne Endstand im
Zielspiel, rollend nur frühere Zürcher Spieltage, 365 Tage Rückblick. 85 bzw.
75 Spiele ohne Modell nicht berücksichtigt, jeweils gleich für beide Varianten.
Keine historischen Quoten: vor Preisfilter, keine Aussage über Rendite.
Die Daten wurden [bereits untersucht](2026-12-20-volleyball.md); keine
unabhängige Bestätigung. Deskriptive 95-%-Wilson-Intervalle, wiederkehrende Teams.

| Saison | Markt | Treffer | Anteil [95 %] | Ø Modell |
|---|---|---:|---:|---:|
| 23/24 | bisher | 927/996 | 93,1 [91,3;94,5] | 94,9 |
| 23/24 | neu | 679/996 | 68,2 [65,2;71,0] | 69,9 |
| 24/25 | bisher | 938/1011 | 92,8 [91,0;94,2] | 94,7 |
| 24/25 | neu | 675/1011 | 66,8 [63,8;69,6] | 69,3 |
| beide | bisher | 1865/2007 | 92,9 [91,7;94,0] | 94,8 |
| beide | neu | 1354/2007 | 67,5 [65,4;69,5] | 69,6 |

| Neuer Hauptmarkt | 23/24 Treffer · % [95 %] | 24/25 Treffer · % [95 %] |
|---|---:|---:|
| Favorit −1,5 | 284/371 · 76,5 [72,0;80,6] | 261/342 · 76,3 [71,5;80,5] |
| Favorit −2,5 | 34/47 · 72,3 [58,2;83,1] | 38/52 · 73,1 [59,7;83,2] |
| Favorit gewinnt | 122/178 · 68,5 [61,4;74,9] | 129/178 · 72,5 [65,5;78,5] |
| Außenseiter +1,5 | 103/196 · 52,6 [45,6;59,4] | 106/228 · 46,5 [40,1;53,0] |
| Über 3,5 Sätze | 136/204 · 66,7 [59,9;72,8] | 141/211 · 66,8 [60,2;72,8] |

Der einfachere Vergleichsmarkt verlangt nur einen Satz beim Favoriten.
Die geänderte Auswahl erfüllt das gewünschte Profil, erhöht aber nicht die
Trefferquote. Besonders +1,5 beim Außenseiter (24/25: Ø Modell 55,4 %)
und über 3,5 Sätze (Ø 74,7 %) werden überschätzt. Auf neuen Spieltagen
getrennt beobachten, nicht an diesen Saisons nachjustieren.

Technisch: 381 gezielte Tests je Preisregel, darunter beide Seiten,
Preis-Ausschlüsse, beide Sortierungen, Filter, Gruppierung, Erfassung und
Abrechnung. Produktionsbeispiel Istanbul GSK – Fenerbahce: aus denselben
gespeicherten Wahrscheinlichkeiten −1,5 mit 61,9 % statt +2,5 mit 96,8 %.
