# TP 1–4 bei unterschiedlicher Einstiegsverzögerung

Keine der 24 Varianten erreichte an einem der drei Tage einen Netto-PF von 1. Die höchste durchschnittliche Bruttorendite pro Abschluss betrug am jeweiligen Tag 1,604, 0,738 und 0,766 Basispunkte. Schon die angenommenen 10 Basispunkte für Ein- und Ausstieg zusammen übersteigen diese Werte deutlich. Die Rechnung lautet `10 + 10000 × net / n`. Auch ohne Kosten waren nur 8, 8 und 9 der 24 Varianten pro Tag positiv. Keine Änderung der Handelsvorgaben.

## Auswahl am 1. und 2. März 2025, Prüfung am 3. März

Je TP gewinnt der höhere der jeweils schlechteren Stress-PF aus den ersten beiden Tagen. Bei Gleichstand zählen zuerst die Mindestzahl positiver Stunden und dann die Mindestzahl der Abschlüsse. Die Kennung enthält TP, Verzögerung in Sekunden und Richtung relativ zum Signal. Ab der Spalte Abschlüsse gelten die Werte des dritten Tages. Der Drawdown ist der maximale Rückgang der realisierten kumulierten Ergebnisse in Prozentpunkten eines konstanten Einzelpositionsnominals. Er misst keinen Kontoverlust in Prozent.

| TP / s / Richtung | PF Tag 1 | PF Tag 2 | Abschlüsse | PF | PF bei 15 bp | Stunden + / − | Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1/60/-1 | 0,266 | 0,308 | 3444 | 0,369 | 0,160 | 0 / 24 | 328,67 |
| 2/10/-1 | 0,337 | 0,421 | 2207 | 0,472 | 0,308 | 0 / 24 | 230,53 |
| 3/60/-1 | 0,360 | 0,497 | 1673 | 0,561 | 0,401 | 1 / 23 | 156,60 |
| 4/1/1 | 0,374 | 0,555 | 1474 | 0,553 | 0,413 | 0 / 24 | 155,42 |

Die vier Reihen sind getrennte Simulationen. Das Stundenziel verlangt an jedem Tag 24 positive UTC-Stunden nach 10 bp Kosten, mindestens 20 Abschlüsse, keine ungeklärten Positionen und einen Stress-PF über 1. Der höchste Netto-PF am dritten Tag über alle Varianten betrug 0,582. Dieser nachträgliche Höchstwert ist kein Auswahlkriterium.

## Daten und Grenzen

34.470.813 aggregierte Trades aus [Binance USD-M Futures](https://data.binance.vision/?prefix=data/futures/um/daily/aggTrades/) für ADA, AVAX, BCH, BNB, BTC, DOGE, ETH, LINK, SOL und XRP gegen USDT. Alle 30 Tagesarchive bestanden die SHA-256-Prüfung mit je einer durchgehenden ID-Folge. Der Test isoliert die Signal- und Einstiegslogik außerhalb der CTS-G-Stufen. Es handelt sich um einen anderen Markt als BingX. Orderbuch, tatsächliche Ausführbarkeit und Funding sind nicht modelliert.

Nach 24 durchgehend belegten 10-Sekunden-Intervallen prüft das Modell Volumendruck, Preisabweichung, Impulse und Umkehr an vorherigen Extremen. Die Uhr startet am Intervallende. Einstieg zum ersten Trade nach mindestens 1, 10 oder 60 Sekunden mit weniger als 10 Sekunden zusätzlicher Wartezeit. Je Symbol eine Position, insgesamt höchstens vier. TP von 0,2 bis 0,5 % in Schritten von 0,1 Prozentpunkten, SL beim 1,5-Fachen. Gewinne am Ziel gedeckelt, bei gleichzeitigem Treffer in derselben Millisekunde zählt der ungünstigste Stoppkurs. Zeitende beim ersten Trade ab fünf Minuten. Tageswechsel ohne Übertrag und mit gemeinsamem Annahmeschluss. Keine ungeklärten Abschlüsse.

Reproduktion mit Python und NumPy, pro Tagesverzeichnis zehn ZIP-Dateien samt .CHECKSUM-Dateien in zeitlicher Reihenfolge der Verzeichnisse.

```sh
python scripts/tick_latency.py futures next third > reports/tick-latency.json
```

[Alle Tageswerte](tick-latency.json) · [Getrennte Auswertung der CTS-G-Stufen](continuous-stages.md)
