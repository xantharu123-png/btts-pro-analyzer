# Handball wurde bei einem Fehler in RisikoBet übersprungen

Am 05.12.2026 lief der reguläre Wettfinder von 03:35:02 bis 04:23:52 Uhr
(Europe/Zurich) und meldete Exit 1. Im Abschlussartefakt stand genau
ein Betriebsfehler aus der Basketball-Quelle von RisikoBet
(`basketball: source_failed:RuntimeError`). Der Abschluss
erreichte den Handball-Abschnitt, dessen Bedingung aber den gesamten
Betriebsfehlerzähler für Handball verlangte. Alle fünf Liga-Dateien
behielten den Laufstempel 04.12.

Der reguläre Handball-Prozess wird nach einem abgeschlossenen Hauptlauf
unabhängig von dessen Ergebnisstatus versucht. Der Hauptlauf meldet
seinen Fehler unverändert. Ein echter Abbruch, die 55-Minuten-Grenze,
erzwungene Fußballläufe und nichtkanonische Pfade bleiben ausgeschlossen.
Der eigene Handball-Schlüssel, die Sperre, der einmalige Tagesversuch
und der bestehende Abrufrahmen bleiben unverändert.

Der Regressionstest stellt einen abgeschlossenen Teillauf nach, prüft
die Aufhebung der Hauptsperre und erwartet gleichzeitig Exit 1. Die
Negativtests decken einen echten Abbruch, das Zeitlimit und nicht
freigegebene Aufrufe ab. Diese Prüfung startet weder Anbieterabrufe
noch schreibt sie produktive Modell- oder Anzeigebelege.

Kein manueller Nachholscan. Der nächste planmäßige Lauf kann die
gespeicherten regulären Endstände nachziehen; eine Abrechnung des
04.12. ist mit dieser Codeänderung noch nicht belegt.
