# Kombiquoten: Anbieterformat in der vorhandenen Quotensuche

Der manuelle Durchgang vom 01.12.2026 erledigte 43 reguläre Fußball-Quotenabrufe
für 43 verschiedene Spiele mit HTTP 200. Die gespeicherte Veröffentlichung
enthält 48 Modellpakete für heute und morgen, aber keine erfasste Kombiquote.
BetBoy speicherte die Rohantworten nicht. Weder HTTP 200 noch der leere
Kombiquotenbestand belegen, welche Kombimärkte in genau diesen Antworten standen.

Ein bereits vorhandener API-Football-Abzug vom 17.10.2026 bestätigt für zwei
Spiele in vollständigen Vorab-Quoteninventaren die Märkte 24
`Results/Both Teams Score` und 25 `Result/Total Goals`. Das native
Anbieterformat verwendet zusammengesetzte Werte wie `Home/Yes` und
`Away/Under 3.5`. BetBoy verlangte bislang eine ausgeschriebene Verknüpfung
und einen Zeitabschnitt im Marktnamen; der Parser verwarf dieses Format.

Die Zuordnung verlangt jetzt die exakte Vorab-ID **und** den passenden Namen,
eindeutiges Resultat, genaue Auswahl und alle bisherigen Spiel-, Zeit- und
Verfügbarkeitsprüfungen. Das ist kein Ersatzpreis aus Einzelwetten. Die neuen
Aliasregeln belegen keine Abdeckung von Doppelchance- oder Bereichskombis.

Die bestehenden Abrufe zählen im Journal künftig getrennt komplette
Spielantworten, gelieferte native Märkte 24/25 und exakt zugeordnete Quoten.
Kein Rohdatenarchiv, keine zusätzlichen API-Abrufe, keine Änderung an Modell
oder Preisuntergrenze. Nicht gespeicherte Quoten aus dem alten Durchgang werden
nicht nachträglich erfunden.

## 15:15-Lauf und Bindung ohne zusätzliche Abfrage

Der Lauf endete mit Exit 0. Alle 23 Fußball-Abfragen erreichten den Anbieter
mit HTTP 200. Fällig waren 43 RisikoBet-Preiszeilen zu diesen 23 Spielen und
keine regulären Fußball-Modellzeilen: Der manuelle Durchgang lag noch weniger
als drei Stunden zurück. Daher wurde keine der 23 ohnehin eingegangenen
Seiten im Kombipfad ausgewertet. Eine Aussage über die dort tatsächlich
enthaltenen Kombiquoten ist rückwirkend nicht möglich.

Die reguläre Fußball-Quotensuche verwendet gespeicherte Modellzeilen als
separaten Identitätsbeleg für bereits ausgewählte RisikoBet-Spiele. Heim-/Gast-
Reihenfolge und Namen, Fixture-ID, exakter Anstoß und Anbieterrevision müssen
zusammenpassen; bei widersprüchlichen Modellen wird keine Kombiquote
übernommen. Die Modellzeilen werden weder erneut angefragt noch als Preisprüfung
gestempelt. Unverändert: Auswahl der Abfragen, Rate-Limit, Preise und
Wahrscheinlichkeiten im bisherigen Pfad.
