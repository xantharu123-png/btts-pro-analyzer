# NBA-Endstände und NHL-Ausfalllisten · 16.12.2026

Auslöser: Im regulären Lauf von 03:35 Uhr MEZ wurde der komplette NBA-Spieltag
14.12. (US-Ostzeit) wegen slate_stale verworfen. Die letzten beiden NHL-Versuche
bei PlayerWON meldeten HTTP 403. Dies sind Betriebsbelege, keine Trefferstatistik.

## NBA

- Weiter höchstens vier Abrufe im regulären Tageslauf für beide Zürcher Tage.
  Ball Exclusives liefert die drei überlappenden US-Spieltage. Wenn es noch
  offene, vor Spielbeginn bekannte Begegnungen gibt, geht der vierte Platz
  an die [NBA-Saisondatei](https://github.com/swar/nba_api/issues/665)
  ([Format](https://evanz.github.io/nba-lineup-model/data/season-discovery/)).
  Sonst bleibt der bisherige vierte Tagesabruf erhalten. Kein Zusatzabruf.
- Nur bekannte Spiele der letzten 72 Stunden, keine neue Spielsuche aus
  der Saisondatei. Die Tabelle nba_pregame_v1 in der bestehenden Ergebnishistorie
  hält dafür nur ID, Start, beide Mannschaftskürzel und Beobachtungszeit.
  Abgelaufene Zuordnungen werden im regulären Lauf nach drei Tagen verworfen.
  Keine Änderung an alten Belegen oder an der Struktur der veröffentlichten Karten.
- Abgleich der ursprünglichen Spiel-ID mit einer eindeutigen Paarung, UTC-Start,
  Heim- und Gastseite, NBA-Team-IDs, Saison, Liga, Finalstatus und Ergebnis inkl.
  Verlängerung. Doppelte Zuordnungen, zurückgezogene und schon erledigte Spiele
  bleiben unberührt. Quelle NBA.com und deren Spiel-ID bleiben neben dem
  internen NBA-Slate-Schlüssel erhalten. Kein Zurückdatieren auf Spielbeginn.
  Ohne passenden Vorabbeleg kann eine alte Lücke offen bleiben.

## NHL

- Bei konfiguriertem PuckAPI-Zugang unverändert. Ohne Schlüssel und nach einem
  protokollierten 401/403 bei PlayerWON wird beim nächsten fälligen Termin die
  [ESPN-NHL-Verletztenliste](https://py.sportsdataverse.org/docs/nhl/reference/site/other#espn_nhl_injuries)
  genutzt. Keine Wiederholung im selben Aufruf, kein Umgehen einer Sperre.
  Getrennte Herkunft, gemeinsames Limit von zwei Versuchen pro UTC-Tag.
- Die HTTP-Zeit bezeichnet den Stand der Antwort, nicht den Verletzungsbeginn.
  Alte, zukünftige oder undatierte Antworten sind nicht gültig. Keine Aussage
  bei fehlendem Verein, leerer Liste oder uneindeutigen Spielerkennungen.
  Nur eindeutig als ausgefallen bzw. gesperrt gemeldete Spieler zählen;
  Day-To-Day ist kein bestätigter Ausfall. Gespeichert werden zwei Anzahlen,
  keine Namen, Diagnosen, Spielerkennungen oder Freitexte.
- espn_out_count ist ein eigener Faktor im prospektiven Vergleich. ESPN-IDs
  werden nicht als NHL-IDs interpretiert, die Anzahl ist kein Eiszeitanteil.
  Die bisherige Mindestzahl, Paarprüfung und Variation gelten weiter.
  Keine Freigabe für öffentliche Wahrscheinlichkeiten.

## Abnahme

Netzfreie Tests mit strukturgleichen Beispielen, inklusive Tageswechsel,
widersprüchlicher Identitäten, fehlender Abdeckung und Abruflimits.
Nach dem Deploy im nächsten regulären Dienst prüfen: Herkunft und Anzahl
der NBA-Endstände, Fehler je Quelle sowie NHL received, listed und issues.
Kein manueller Sportlauf. Erfolgreiche Tests belegen weder den tatsächlichen
Anbieterzugang vom VPS noch eine Verbesserung der Prognosequalität.
