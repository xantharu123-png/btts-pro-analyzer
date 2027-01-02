# Reguläre Quoten: Abruf, Anbieterzeit und Nachtfenster

Stand 02.01.2027, Europe/Zurich. Diagnose vor der Änderung: VPS `dd2490d`,
Journal betboy-quotes, Quotenzeitstempel in der bestehenden Tagesdatei,
Prognose- und Preisregister, ausschließlich gelesen. Keine erneute Abfrage,
keine rückwirkende Einbuchung. Zählwerte der erfassten Läufe, keine Hochrechnung.

| Lauf | Rohquoten gesamt | Fußball | Folgebelege | Befund |
|---|---:|---:|---:|---|
| 01.01. 21:15 | 410 | 392 | 3 | NHL, Abrufzeit |
| 02.01. 00:15 | 398 | 388 | 0 | Nachtansicht, kein regulärer Tagesstatus |
| 02.01. 03:15 | 394 | 388 | 0 | Nachtansicht, kein regulärer Tagesstatus |
| 02.01. 06:15 | 118 | 92 | 6 | NHL, Abrufzeit; 290 beidseitig veraltet und 80 ohne Preis |

Die vier Läufe meldeten keine operativen Abruffehler. Der separate Tageslauf
hatte zusätzlich elf Fußballbelege um 03:50 geschrieben. Die Rohquoten sind
keine Zählung eindeutiger oder zu diesem Zeitpunkt angebotener Prognosen.

## Tageswechsel

Das Fehlen eines aktuellen Tagesstatus war in der gültigen NHL-Nachtansicht
beabsichtigt. Die Belegfunktion brach aber auch dort vor der Preisprüfung
ab. Nach außen wurde nur `unavailable` gemeldet. Vor der neuen Tagesdatei
um 03:44 gab es noch kein passendes veröffentlichtes Fußball-Tagesmodell.
Beide NHL-Linienanfragen für 2026020655 und 2026020656 meldeten in beiden
Läufen `empty_response`. Aus den Summen folgt kein nachweisbar verlorener
frischer Preis. Insbesondere ist eine Vorschau keine Tagesentscheidung.

Der Lader kennzeichnet jetzt die geprüfte Nachtansicht explizit, auch wenn
kein NHL-Spiel übrig ist. Nur die noch offenen nativen NHL-Modellkarten
dieser Ansicht können einen regulären Preisbeleg erhalten. Kein neuer
Haupttipp, kein Schein, keine Wiederveröffentlichung des Vortages. Fehlende
oder ungültige Tagesdaten bleiben `source_unavailable`. Das Journal
trennt `overnight` mit `price_followup` von einem technischen Ausfall.

## Bereits bezahlte Anbieterantwort

Beim 06:15-Lauf lagen zwischen Versuchsstempel und regulärem Abruf etwa 152
Minuten. Die Modelle wurden erst nach 165 Minuten erneut fällig (drei Stunden
abzüglich 15 Minuten Ausführungstoleranz). Die 92 fälligen RisikoBet-Märkte
gehörten zu 53 Spielen. Alle 464 direkt abfragbaren Fußballauswahlen des
Tages (davon 287 vorher spielbar) passten zu deren Spiel-ID, Rollen und
Anstoß. Die 65 anderen Märkte ohne direkte Zuordnung bleiben außen vor.
Die 688 einzelnen gespeicherten Preise der 92 RisikoBet-Märkte hatten
Anbieterzeiten über 45 Minuten (492 bis drei Stunden, 196 darüber). Dies
sagt nichts Sicheres über die damals nicht ausgelesenen anderen Märkte aus.

Jetzt werden weitere gültige Modellmärkte mit abgelaufenem Abruffenster
aus denselben Seiten mitgelesen. Keine zusätzliche Spiel-ID, Seite oder
Anfrage, keine Verschiebung des planmäßigen Abrufs. Höchstens 100 Märkte je
Spiel. Im Journal zählen Spiel-IDs statt verschiedener interner Bezeichnungen;
`shared_markets` und `shared_quotes` beziehen sich auf mitgelesene Märkte,
nicht automatisch auf frische Belege.

## Zeitregeln und Nachweis

Die laufende Auswertung `scripts.market_followup.review` trennt zum Stichtag
unter `regular_price_window` pro Sport und Markt: `fresh_now` (Abruf höchstens
35 Minuten, Anbieterstand höchstens 45 Minuten) und `last_verified_only`
(beim Speichern gültig, inzwischen älter, Abruf höchstens drei Stunden).
Als reine Abrufzeit identifizierte Quellen haben keine eigene Buchmacheruhr.
Ab Spielbeginn oder nach drei Stunden verschwindet der Preis aus diesem
Zeitfenster. Die historische Auswertung verwendet unverändert den ersten
exakt gebundenen gültigen Preis ab 1,20. Keine Neudatierung, kein Ersetzen
durch ein später besseres Angebot. Der nächste reguläre Lauf mit derselben
Konstellation ist der erste Produktionsnachweis für neue Folgebelege.
