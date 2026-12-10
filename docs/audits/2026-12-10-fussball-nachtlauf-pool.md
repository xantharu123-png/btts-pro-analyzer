# Fußball-Nachtlauf: Unvalidierte Transferzeilen

## Befund und Reparatur

Der reguläre Lauf vom 10.12.2026 (Europe/Zurich) fand 42 Fußballspiele
und modellierte 41. Die erste Kontextgruppe mit 20 Spielen wurde geprüft.
Die nächste Gruppe enthielt nur Heart of Midlothian – Borac Banja Luka
(API-Football 1636422). Alle sechs Marktzeilen lagerten ausschließlich im
separaten RisikoBet-Quellpool: `cross_competition_unvalidated`,
`validation: null` und der ausdrückliche Sperrgrund für den nicht
validierten Heimatliga-Transfer. Der strikte Decoder lieferte erwartungsgemäß
keinen Kontextkandidaten. Der Planer hatte das Spiel trotzdem eingeplant.

Der dadurch ausgelöste `invalid_daily_pool` ließ den Wettfinder-Dienst um
03:58:15 Uhr mit Exit 1 enden. 24 Spiele mit 156 Fußball-Modellauswahlen
blieben gespeichert; die Fußball-Tippfreigabe und der Fußball-Folgetag
fielen aus. Daraus folgt nicht, dass ohne Fehler eine bestimmte Anzahl
Tipps die bestehenden Regeln bestanden hätte.

Der gemeinsame Planer für heute und morgen überspringt eine Zeile nur im
RisikoBet-Quellpool und nur bei der ausdrücklichen Kombination aus
Null-Validierung, nicht validierter Transferart und kanonischem Sperrgrund.
Eine sonstige Zeile desselben Spiels bleibt fällig. Aufdeckung echter
Leer-Batches, Dekodierung, Daten und Auswahlregeln bleiben unverändert.

## Nachweis

- Der lokale Regressionstest für heute und morgen reproduzierte den
  ausgelassenen Folgetagslauf bzw. dessen Fehlerstatus vor der Änderung.
  Danach sind beide Tage gelistet, das Transfer-Spiel bleibt im Quellpool
  und wird nicht als Tipp, Modellkarte oder 15K-Kandidat befördert.
- Ein Planertest prüft eine fehlende oder beschädigte Validierung, einen
  falschen Sperrgrund/Modellpfad, normale Wettfinder-Zeilen und das gemischte
  Spiel mit einer gültigen Kandidatenzeile.
- Je 264 betroffene Tests unter `floor` und `gate`; Ruff und
  `git diff --check` grün. Unabhängige Diff-Prüfung ohne Befund.
- Lesetest auf dem unveränderten Produktionsartefakt von `bf69de5` zu
  03:43:38.994104 und 03:48:04.719058: vorher Fälligkeitsliste
  `[1636422]`, 0 dekodierte Kandidaten; mit dem Fix `[]`. Keine
  Änderung an Dateiinhalt oder den sechs Quellzeilen.
- Der Produktionsnachweis erfordert den nächsten regulären Nachtlauf nach
  Veröffentlichung. Kein neuer Scan, Backup, Timer oder historische
  Neuschreibung.
