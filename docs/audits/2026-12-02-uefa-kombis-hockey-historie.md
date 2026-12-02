# Europapokal in Tageskombis und europäische Hockey-Historie

Stichtag 02.12.2026, Zürich. Nur vorhandene Produktionsbelege,
keine Quotenprüfung, kein neuer Scan und keine Sicherung.

## Europapokal: Prognose ist keine freigegebene Kombi-Auswahl

Genaue Forecast-IDs der Original-Tageskombis vom 25.11.–01.12.
mit exakt gebundenen Abrechnungen und unverändertem Modellkontext.
Der Nenner enthält nur Fussball-Tipps dieser Originalscheine,
nicht sämtliche Europapokalspiele oder private Buchmacherwetten.

| Modellgrundlage im Original | Treffer | 95%-Wilson (beschreibend) |
|---|---:|---:|
| Heimatliga mit nicht validiertem Europapokal-Transfer | 7/10 (70,0 %) | 39,7–89,2 % |
| Gleicher Wettbewerb, Transferstatus bestanden | 43/53 (81,1 %) | 68,6–89,4 % |

Zehn unterschiedliche europäische Partien; sieben Treffer, drei Fehltipps.
Betroffen waren vier Originalscheine an zwei Tagen (drei mit genau
einem Fehltipp, einer mit mehreren). Der Rückblick simuliert keine
alternativen Scheine und belegt weder eine statistische UEFA-Schwäche
noch einen zukünftigen Wettvorteil.

Der bestätigte Fehler liegt in der Zulassung: Der allgemeine Wettfinder
darf nützliche vorläufige Modellwerte zeigen. Neue öffentliche
Tageskombis übernahmen dieselben Werte, obwohl der eingefrorene
Transfervertrag `provisional` und `release_eligible=false` auswies.
Neue öffentliche Tageskombis akzeptieren keine Fußballzeile mit
`cross_competition_provisional_forecast` oder dem älteren Status
`cross_competition_unvalidated`. Modellübersicht, echte validierte
Zeilen, interne Auswertungen und archivierte Originale sind unverändert.
Keine pauschale Liga-, Ergebnis- oder Wettartensperre.

## DEL und Schweizer National League: Ergebnisse verweigert

Der reguläre Lauf 02.12. bekam Spielpläne, aber beim Abruf der Historie
`GET /games` mit Liga und Saison bei vier Wettbewerben jeweils HTTP 200
mit dem gespeicherten Anbieterfehler `api_plan_error`: DEL (19),
National League (51), SHL (47), Liiga (16). Für DEL und National League
standen dieselben IDs und Saison 2026 im gespeicherten Anbieterkatalog
und in den Spielplanzeilen. Die [API-Hockey-Dokumentation](https://api-sports.io/documentation/hockey/v1)
definiert die Saison 2026/27 als `2026`; es ist kein Jahresversatz.

Vor den abgelehnten Historienabrufen meldete der reguläre Lauf noch 94
Hockey-Abrufe für den Anbietertag. Der konfigurierte API-SPORTS-Zugang
meldet das Einsteiger-Kontingent von 100 Hockey-Abrufen pro Tag. Die
[Anbieterbedingungen](https://api-sports.io/terms) sehen im Gratiszugang
Datenbeschränkungen vor. Fußball- und Handballzugang ersetzen keine
Freigabe dieser Hockey-Saisonhistorie. Im aktuellen produktiven
Historienregister liegt kein verwendbarer API-Hockey-Endstand vor.
Das Modell darf fehlende Ergebnisse nicht mit anderen Jahren, Ligen
oder Torwerten aus der NHL ersetzen.

Kein Programmfix kann die fehlende Zugriffsberechtigung ersetzen.
Historienzugriff für Hockey 2026/27 auf dem bereits für Hockey verwendeten
API-SPORTS-Konto freischalten lassen; der reguläre Lauf kann ihn dann
über den bestehenden Vertrag für beide Ligen nachweisen.
