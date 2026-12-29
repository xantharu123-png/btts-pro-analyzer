# 29.12.2026 – Englische Mannschaften und Eckkombis

Basis: #253, dedc960. Stichprobe: der komplette heutige Spielplan der fünf am
29.12. im Eckmodell vertretenen Wettbewerbe, vor dem ersten Anpfiff. Vergleich
aus dem Spielplan, dem API-Football-Saisonindex, den archivierten Spielbelegen
und den Football-Data-Saisonzeilen auf dem VPS. Zählung der technischen
Zuordnung am Stichtag, keine Schätzung einer Trefferquote.

| Liga | Paarungen | Bisher beide Teams zugeordnet | Mit Namensabgleich | Doppelte FT-Zeilen im alten Shadow-Cache |
|---|---:|---:|---:|---:|
| Premier League | 3 | 2 | 3 | 1 |
| Championship | 12 | 10 | 12 | 2 |
| League One | 12 | 6 | 12 | 7 |
| League Two | 12 | 8 | 12 | 5 |
| Portugal, Primeira Liga | 2 | 2 | 2 | – |

15 Namenspaare sind über je 11–16 eindeutige historische Heim-/Gast-Ergebnisse
mit Datum und Toren belegt. Die Übersetzung gilt pro Liga, nicht global.
Originalnamen, Pseudo-IDs und Ergebnisdaten werden nicht umgeschrieben.
Bei zwei konkurrierenden Zuordnungen keine Wahl nach Reihenfolge.
Der xG-Abgleich verwirft widersprüchliche Team-IDs und fremde Saisonzeilen.

Im Shadow-Cache war nur die erste Paarung einer Liga angebunden: bei einem
direkten Vergleich über IDs hatten 3 von 39 englischen Spielen beide Teams mit
mindestens fünf Zeilen, nach dem Abgleich 39 von 39. Das ist keine Zählung der
tatsächlich veröffentlichten Tipps. Aufwärmdateien bleiben bestehen; abgeleitete
Validierung und Kalibrierung der vier Ligen erhalten eine getrennte Kennung.

Der Offlinevergleich auf denselben Saisonspielen reproduziert alle 448
Einzelwerte der 28 schon protokollierten Eckmodelle exakt. Die weiteren 13
Spiele benötigen für eine neue prospektive Messung noch den nativen Status vor
Anpfiff. Keine Rückdatierung. Kein Preis wird aus Einzelmärkten zusammengesetzt:
bei der separaten Vormittagsdiagnose bot keine der 41 vollständigen Antworten
die beiden Kombinationen an. Keine Aussage zur Rendite oder zur Verfügbarkeit
bei anderen Anbietern.

Für die Studie darf der reguläre Tagesbericht zusätzlich bereits vorhandene
FT-Ergebnisse mit Endecken aus dem Live-Archiv nutzen. Bindung über Spiel,
Liga, beide Team-IDs, Anpfiff und Zeitfolge; Konflikte werden ausgeschlossen,
offene Spiele bleiben offen. Die reine Berichtsfunktion schreibt nichts.
Keine neue Anbieter-Schleife, keine Änderung der Modellgleichungen und kein
automatisch veröffentlichter Tipp aus der Studie.
