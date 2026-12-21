# Live, Volleyball und Nachtlauf · 21.12.2026

Basis: 25f3d68 (#229). Betriebsdaten ausschließlich lesend; Zeitangaben
in Europe/Zurich. Keine erneuten Providerabrufe, keine Kopie von Datenbanken.

## Live

- Letzte Details am 12.12. um 22:01:40,986, letzte Messung um 22:01:41,369.
  Das Archiv enthält 261 Messpunkte aus 30 Spielen. Im Budgetprotokoll vom
  13.12. bis 21.12. ca. 17:12 Uhr keine Live-Suche, keine Detailanfrage
  und keine Ablehnung. Im App-Journal seitdem kein Live-Ticker-Status.
  Das belegt **keinen aktiven Ticker**; ob ein Browser-Tab offen war,
  lässt sich daraus nicht beweisen. Kein Hinweis auf verlorene Pakete.
- Nur verbundene berechtigte Zuschauer lösen Aktualisierungen aus. Kein
  Hintergrunddienst. Offline: Nach neun Tagen Pause speichern zwei frische
  Details wieder zwei Minutenstände; keine Anfragen bei inaktiver Sitzung.
  Unerwartete Ausnahmen im Archivempfänger melden jetzt nur die Fehlerklasse,
  ohne Inhalt, Benutzerdaten oder Einfluss auf den Spielstand.
- Beim nächsten echten Öffnen den Zeitpunkt von Live-Ticker, letzten Abruf
  und Archiv vergleichen. Keine alten Messungen künstlich ergänzen.

## Volleyball

21.12. 04:01:14: ein Spielplanabruf, HTTP 200, interner Sammelcode
plan_denied (vor #228). Frankreich 63 zuerst; 66, 97, 113, 162 und 172
nicht angefragt. Keine Karten. Der ursprüngliche Code unterschied Tarif,
Schlüssel und Kontingent nicht sicher. Kein eigenständiger Volleyball-Zugang
in der Dienstumgebung, Aktivierung laut Owner unklar. Kein Konto gewechselt.
Keine Anbieterabfrage zum Testen, auch kein Statusabruf.

Die sechs Ligastände aus #228 werden im Dienstbericht nach Saison,
Spielplan, Vorjahreshistorie, optionalen Quoten, Modellzahl und Karten
getrennt. Nach einem Abrufstopp erhalten nicht abgefragte Quoten keine
fiktive Ablehnung mehr. Keine Änderung am Kartenformat oder an der Preisregel.


## Wettfinder 03:35 bis 04:01:15 · Exit 1

- Die Lauf-ID des Tagesdokuments stimmt mit RisikoBet überein. Dessen
  gespeicherter Lauf (03:41:40–03:47:23) enthält Basketball
  source_failed:RuntimeError, Eishockey source_partial und Cricket
  source_unconfigured. Nur der erste ist in der Gesamtsumme ein technischer
  Fehler. Fußball completed, Ergebnisabrechnung ohne eigenen technischen Fehler.
  Der Volleyballbericht wird erst danach erzeugt und setzt nicht den Exit-Code.
- Historie: 03:41:36 NBA-Slate US-Tag 20.12. älter als 24 Stunden;
  21. und 22.12. akzeptiert, 03:41:38 separater Ergebnisplatz NBA.com
  HTTP 403. Kein verwendbarer Basketball-Snapshot für heute. Die alte
  Übergabe aller Abruffehler an beide Tage erzeugt bei leerer Liste
  RuntimeError und verfälscht auch die Vorschau. Das lässt sich offline
  reproduzieren. Der archivierte Fehler enthält keinen ursprünglichen Stack.
- Nach abgelaufenem Vortag nutzt der reguläre Lauf beim aktuellen
  US-Ostküsten-Tag den [Standard-Spieltag von Ball Exclusives](https://ballexclusives.com/data/api/)
  ohne Datumsparameter statt der datierten Seite. Der Anbieter kann auch
  hier alte Daten liefern. Exaktes Datum, Aktualität, Identität, Limits
  und Abbrüche bei verweigertem Zugriff bleiben unverändert.
- Je Zürcher Tag zählen für den Spielplan die beiden überlappenden
  US-Tage. Ein früher Abbruch des Hosts betrifft weiterhin ausgefallene
  Folgetage. Fehler beim separaten vierten Ergebnisabruf bleiben im
  Abrufprotokoll und Dienstjournal, blockieren keine Spielpläne.
  Kein Ersatz durch alte Ansetzungen oder erfundene Ergebnisse.
- Nächster Nachweis: regulärer Lauf am 22.12., ab 03:35 Uhr. Echte
  Tagesantwort, Ergebnisplatz, RisikoBet, Vorschau und Exit separat prüfen.
  Der unabhängige Tennis-Dienst ist nicht Teil des Wettfinder-Exits.
