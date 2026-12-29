# Fünf Fußballkombis – 29.12.2026, Quotenlauf 18:15 MEZ

Stand des gelesenen Laufs: 6ee8c94 (#255), betboy-quotes.service,
Aufruf 9068228ba2c5489f8d8c7886d5187333, 18:15:11–18:19:56, Exit 0.
Bestandszählung, keine Stichprobenschätzung einer zukünftigen Lieferquote.

- 50 vollständige Spielantworten in der Doppelchance-Diagnose.
  Jeweils 0 für 12, 1X und X2 + beide treffen: Ja. Keine unklaren
  Titel oder Werte nach dem damaligen Suchmuster. 49 Zielspiele
  mit den gewöhnlichen Märkten 24 und 25, kein Beleg für eine der
  drei Doppelchancen. Die 1.470 aufgefrischten anderen Auswahlen
  sind keine Belege für diese Verträge.
- 28 von 41 vorab berechneten Eckkombispielen mit Prüfung in diesem
  Zeitfenster (corner_joint_v1.db). Weder Sieg nach Toren + Gesamtecken
  noch Sieg nach Ecken + Gesamtecken erkannt. Kein ähnlicher Titel
  gespeichert. Es geht um Über/Unter 9,5 oder 10,5, nicht um Einzelpreise.
- Die 13 nach dem Namensabgleich #254 separat modellierten Spiele fehlen
  in der eingefrorenen Tagesauswahl, ihren Preisversuchen und den
  RisikoBet-Preisbeobachtungen. Sie wurden um 18:15 nicht erneut
  angefragt. Die frühere Tagesprüfung der 13 vollständigen Preisblätter
  dokumentiert ebenfalls keine passende Quote. Kein rückdatierter Preis.
- Der Abruf über /odds setzt fixture und auf Folgeseiten page, keinen
  Wettart- oder Buchmacherfilter. Vorhandene Inventare vom 17.10.
  (1550148, 1584434) zeigen Einzelmärkte; der frühere Tagesbericht
  dokumentiert keinen der beiden Eckkombititel unter 343 Vorabtiteln.
  Kein Roharchiv des 18:15-Laufs. Weder „nie angeboten“ noch
  „heute definitiv übersehen“ ist damit belegt. Das SpinBetter-Angebot
  vom 28.12. ist kein Nachweis über die Lieferung durch API-Football.

## Offline nachgewiesene Fehler und Kontrolle im nächsten regulären Lauf

- Eindeutige Vollzeit-Titel mit DC bzw. BTTS, separat angegebene volle
  Spielzeit bei DC-Titeln, kompakte Auswahlen wie 1X+Yes und Schrägstrich
  zwischen den Bestandteilen beider englischen Eckkombititel erkennen.
  Kompakte und ausgeschriebene Widersprüche desselben Preises sperren.
- Einzelmarkt-IDs nicht umdeuten. Bei verschiedenen Familien unter einer
  unbekannten ID im selben Spiel deren Kombipreise sperren. Synonyme und
  andere eindeutige IDs bleiben möglich. Der Abruf prüft die ID-Konflikte
  über alle Seiten vor der Übergabe an beide Preisleser.
- Widersprüchliche Angaben zu Endpunkt, Zeilenzahl, Spiel oder Seite sind
  keine vollständigen Kombibelege. Die reguläre Einzelpreislogik bleibt.
- Journal football_compound_quotes: native_ids enthält die ersten 384
  verschiedenen positiven numerischen IDs bis 9999, aufsteigend, auch
  unbekannte Titel. native_ids_omitted zählt das Übermaß in diesem Bereich.
  inconsistent_pages_fixtures und conflicting_id_fixtures zählen Spiele.
  corner_joint: complete_fixtures, unbound (fehlende Modellbindung),
  unclear_title (ähnliche Überschrift ohne eindeutigen Vertrag),
  GOALS und CORNERS jeweils observed (Auswahl auf den vollständigen Seiten)
  und valid (mindestens ein nutzbarer Buchbeleg vor Datenbankzuordnung).
  dc_btts_yes zählt separat pro Doppelchance. Kein Rohtext im neuen Log.
- 587 Tests je Preisregel (gate und floor) in 15 betroffenen Testdateien.
  Keine neuen Zielspiele, keine Änderung am Modell, kein Extrascan,
  keine neue Sicherung. Echte Abdeckung durch reguläre Folgeläufe prüfen.
