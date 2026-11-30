# Wettfinder-Übersicht und Folgetag (30.11.2026)

Die Übersicht hat **keine voreingestellte Mindest-Modellchance**. Bereits
zulässige Sieger-, Doppelchance- und andere Sportauswahlen stehen in denselben
chronologischen Spielblöcken. Bei mehreren vergleichbaren Tor- oder Ecklinien
pro Spiel bleibt die stärkste in der Übersicht; andere Marktarten bleiben
sichtbar. Kein Markt wird wegen Abwechslung künstlich zum Haupttipp. Die
separate Ansicht **Ab 70 %** behält die bisherige Untergrenze und kann auch
Tennis, Handball, Hockey, Basketball und E-Sport zeigen. **Bester je Wettart**
bleibt ein eigener Filter. Qualifikation, Quotenprüfung und Einsatzlogik
ändern sich nicht.

Die reguläre Aufzeichnung der ersten Standardseite verwendet ab diesem
Release dieselbe Auswahl wie die Übersicht. Vorhandene Belege und
Performance-Kohorten werden nicht nachträglich umgeschrieben.

- **Tennis:** Der reguläre Wettfinder liest gespeicherte, modellseitig
  zugelassene Tennisprognosen für den Folgetag. Eine separat versionierte
  Vorschau enthält keine Preise, keine Vormerkung, keine Quotenabfrage,
  keinen Tipp und keine Abrechnung. Kaputte Einzelzeilen bleiben einzeln
  zurück. Die bestehende WTA-/Erfahrungsprüfung wird nicht umgangen; die
  beim Audit vorhandenen WTA-Spiele erfüllten sie nicht.
- **E-Sport:** Der vorhandene Pre-Match-Job verwendet pro Spielart eine
  sortierte Upcoming-Seite statt zwei Abfragen für Upcoming und laufende
  Spiele. Je Zürcher Tag verarbeitet er höchstens sechs modellierbare
  Kandidaten pro Spielart. Das Historienlimit greift auch bei Formatierungs-
  und Providerfehlern. Dadurch verdrängen die ersten sechs Spiele heute
  nicht mehr jedes Spiel morgen. Live-, Quoten- und Abrechnungsweg bleiben
  unverändert. Der alte Zustand hatte für den 1. Dezember bereits fünf
  E-Sport-Spiele im Preis-Cache, aber keine Modellprognose an diesem Datum.

Neue Folgetagsprognosen werden erst aus den regulären Läufen veröffentlicht,
sofern verifizierte Eingaben vorliegen. Kein zusätzlicher Sportscan, keine
neuen Timer, keine Sicherung und keine Quotenersatzwerte.

Lokale Regression: je 872 Tests und 26 Untertests unter `floor` und `gate`.
Ein alter Textzähler-Test aus `test_workflow_integrity` scheitert auch
unverändert auf der Releasebasis (3 statt 4 bereits vorhandene
„Modellgrundlagen unvollständig“-Texte). Er ist nicht Teil dieser
Erfolgssumme und sein Testcode wurde nicht geändert. Ruff war grün.
