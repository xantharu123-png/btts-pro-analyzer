# 27.12.2026 – Fußball: Buchmacherbelege für Kombimärkte

**Messung auf `codex/kombiquoten-beleg-20261227`, Basis #241 (`db79b50`).**
Keine zusätzliche Abfrage, keine Kopie von Produktivdaten, keine Änderung an
Modell, Preisgrenze, Sortierung, UI, Timer oder angezeigten Tipps.

## Befund vor der Änderung

- Regulärer Tageslauf am 27.12. (Zürich): 03:35–03:53 Uhr, Exit 0.
  1X-Parallelprüfung: 13 passende Spiele, 3 mit 1X-Eintrag, davon 2 mit dem
  Haupttipp vergleichbar, noch offen. Von den 10 ohne 1X-Eintrag: 3 nur
  Modellabweichung, 2 nur historische Validierung, 4 Validierung und Evidenz,
  1 alle drei Gründe. Das erklärt diese 10, nicht nachträglich die früheren 144.
  Gasttor-Vergleich: 6 neue Paare, 97 insgesamt. Keine Zwischenentscheidung.
- Einmalig den bestehenden Datenstand des Kombikatalogs gelesen: 647 bepreiste
  Marktzeilen (keine 647 Spiele): 515 Resultat + Gesamttore und 132 Resultat +
  beide treffen, jeweils nur 1/X/2. Unter 29 Modellwerten für 1X und unter 4,5
  keine exakt passende Quote. Aussage über den geprüften Katalog, nicht über
  das gesamte Buchmacherangebot.
- Die bisherige Datei `wettfinder_football_compounds.json` speichert einen
  rollierenden Median. Er ist keine Einzelquote. Aus diesen Daten lassen sich
  die ursprünglichen Angebote nicht zurückrechnen. Bei der separaten historischen
  Vier-Märkte-Prüfung (27.11.–25.12., anderer lokaler Arbeitsbaum
  `vier-maerkte-20261227`) fehlten Einzelbelege für die untersuchten
  DC/Tore-Kombis. Keine der vier Strategien bestand die Freigabekriterien.

## Vorab festgelegte Folgemessung

1. Bei vollständig geladenen regulären API-Football-Seiten die bereits geprüften
   Einzelangebote für die exakt projizierten Kombimärkte zusätzlich behalten.
   Keine Änderung an Requestliste, Seitenzahl, Pausen, Zuordnung oder Freigabe.
   Die normale JSON-Datei bleibt bei ihrem bisherigen Schema. Keine Rekonstruktion
   aus zwei Einzelwetten und kein Nachtragen aus älteren Medianen.
2. Separat in `runtime_state/football_compound_offers.db` das erste verfügbare
   Paket je Spiel, Termin, Modellzeit und Markt festhalten. Enthält Liga,
   geordnete Teams, Modellversion, Geltungsbereich, Modellwert, Erfassungszeit und
   je Buchmacher ID, Anbieterzeit, Abrufzeit, Dezimalquote, auch unter 1,20.
   Eine andere Linie kann später erstmals eintreffen. Der nächste Abruf derselben
   Linie ersetzt den ersten nicht. Obergrenze 256 MiB, kein automatisches Löschen.
   Fehler der optionalen Messung ändern die öffentliche Ausgabe nicht.
3. Vor Preisprüfung: Aus dem ersten Paar in `football_form_comparison.db`
   derselben Liga und Produktionsversion die Seite nur bei übereinstimmendem,
   eindeutigem Favoriten mit und ohne Form bestimmen. Heim: **1X und unter
   4,5**, Gast: **X2 und unter 4,5**. Kein Tipp bei Gleichstand oder Dissens.
   Keine andere Kombination als Ersatz. Verlegte Spiele mit mehreren gespeicherten
   Anstoßzeiten ausschließen.
4. Nur dann das erste passende Paket nach Berechnung beider Varianten, vor Anpfiff
   und für dieselbe Begegnung, Liga, Teams, Termin, Version und Geltungsbereich
   prüfen. Zuerst jüngste Anbieterzeit, dann jüngster Seitenabruf, dann kleinste
   numerische Buchmacher-ID. Median **und** so bestimmtes Einzelangebot mindestens
   1,20. Kein Wechsel zum besseren Preis. Anbieterzeit höchstens 45 min und
   Abruf höchstens 35 min bei Erfassung = frisch; ältere unter 24 h separat.
5. Nur validierte FT-Ergebnisse der bestehenden Paarabrechnung. Pro Fall eine
   hypothetische Einheit, Gewinn = Einzelquote minus eins, Verlust = minus eins.
   Getrennte Zähler für fehlende Preise, zu niedrige Preise, ausstehende
   Ergebnisse, frische und ältere Preise. Die reine Beobachtung belegt keine
   Platzierung. Ohne exakte Angebote ist die Rendite unbekannt, nicht 0 %.

Die reguläre systemd-Preisauffrischung `--quotes-only --quote-sport all`
wertet nach der bestehenden Abrechnung automatisch aus. Im Journal liefert
`football_compound_review` ab 28.12.2026 00:00 Zürich (27.12. 23:00 UTC)
nach Berechnungszeit getrennt je Markt: selected, missing, floor, open
und je fresh/older n, hits und net in Einheiten. Fehlende Gruppen enthalten
keine Fälle. Die Auswertung ist lesend, startet keinen eigenen Timer und
wird bei knapper Restlaufzeit übersprungen. Vor jedem
Modellwechsel weiterhin gegen Haupttipps auf denselben Spielen und späteren
Spieltagen prüfen, Unsicherheit nach Spieltag berücksichtigen. Die Folgemessung
ist keine automatische Freischaltung.

## Prüfung

385 Tests unter `gate`, dieselben 385 unter `floor`, jeweils bestanden.
Ruff für die geänderten Python-Dateien bestanden. Gezielte Tests, keine
Vollsuite. Neue Fälle u. a. Pagination, Widersprüche, Sperren, Mindestgrenze,
Rollen, Zeiten, Verlegungen, Ausfälle des Archivs und regulärer
`refresh_prices_only(quote_sport="all")` mit simuliertem Transport inklusive
zweitem, noch nicht fälligem Durchlauf. Keine Aussage zur künftigen Rendite.
Release: ausschließlich nach grüner CI, fixierter Merge-Baum, isolierte
Prüfung, Fast-Forward und nur App-Neustart. Kein Backup, kein Extrascan.
Reale Einzelbelege erst nach der regulären nächsten Preisauffrischung prüfen.
