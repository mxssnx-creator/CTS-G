# Volumen bei verspäteter Aufnahme im Marktvergleich

Die vorab festgelegte [Regel](late-admission.md) reduziert ab 30 Minuten Verzögerung auf 25 % des Einzelvolumens. Auf 27 Märkten verbesserte sie den PF in sechs von zwölf Wochen. Bei gleichem Gesamtvolumen verlor sie 4,08 Punkte mehr als eine einheitliche Verkleinerung und erhöhte den maximalen Drawdown um 13,87 Punkte. Keine Aktivierung.

## 84 Tage vom 1. April bis 23. Juni 2025 UTC

| 27 Symbole | Abschlüsse | Volumen | PF | Stress-PF | Stunden + / − / 0 | Netto | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|
| Referenz | 3.516 | 3.516 | 0,7791 | 0,6711 | 435 / 576 / 1.005 | −295,57 | 335,43 |
| Einheitlich reduziert | 3.516 | 3.027 | 0,7791 | 0,6711 | 435 / 576 / 1.005 | −254,47 | 288,78 |
| Reduziert ab Minute 30 | 3.516 | 3.027 | 0,7872 | 0,6837 | 439 / 572 / 1.005 | −258,55 | 302,65 |

Von 652 späten Aufnahmen mit PF 0,6986 ausgehend wechselten zehn negative Stunden ins Plus und sechs positive ins Minus. Die übrigen 2.864 Abschlüsse hatten PF 0,7903. Die Referenz bestand vier Wochen mit PF über 1, die Altersregel drei. Die Volumeneinheit ist eine Position in voller Größe. Netto und Drawdown sind Prozentpunkte eines Einzelpositionsnominals.

Der erste Test auf zehn Symbolen ergab 120 Abschlüsse, davon zwölf verspätet. Der PF stieg von 0,7926 auf 0,8216. Die 21 positiven und 41 negativen Stunden blieben gleich. Der größere Test enthält dieselben zehn Märkte plus 17 weitere. Beide teilen den Zeitraum. Durch den geänderten Marktmedian und die größere Stichprobe verändern sich auch Eintrittssignale und Stufenfreigaben. Diese Tests sind keine zwei unabhängigen Bestätigungen.

## Stufen bei 27 Symbolen

| Stufe | Sets mit Abschlüssen / davon ≥20 | Mitgliedschaften | Ursprungssignale | Portfolioabschlüsse | Portfolio-PF | Stunden + / − |
|---|---:|---:|---:|---:|---:|---:|
| Vor Base | 64 / 64 | 534.366 | 36.173 | 26.900 | 0,3258 | 219 / 1.776 |
| Base | 64 / 64 | 258.120 | 20.394 | 14.557 | 0,6578 | 685 / 1.280 |
| Main | 64 / 64 | 91.222 | 8.856 | 7.049 | 0,7525 | 675 / 927 |
| Real | 64 / 62 | 56.975 | 6.192 | 5.067 | 0,7645 | 558 / 741 |
| Exec | 63 / 62 | 33.205 | 4.254 | 3.516 | 0,7791 | 435 / 576 |

Je Stufe eigenes Referenzportfolio. Die Setzahlen messen die Unterstützung über die gesamte Periode. Sie belegen keine gleichzeitige Core-Freigabe. Bei zehn Symbolen sank der PF zwischen Main und Real von 0,7463 auf 0,6442. Im größeren Test stieg er leicht.

## TP-Beiträge im gemeinsamen Exec-Portfolio

| TP | Abschlüsse | PF | PF Altersregel | Stress-PF Altersregel |
|---|---:|---:|---:|---:|
| 1 | 2 | – | – | 0,9418 |
| 2 | 53 | 0,2663 | 0,2663 | 0,1760 |
| 3 | 76 | 0,7803 | 0,7803 | 0,5843 |
| 4 | 68 | 0,3952 | 0,4033 | 0,3177 |
| 5 | 208 | 0,6074 | 0,6123 | 0,5060 |
| 6 | 198 | 0,5861 | 0,6047 | 0,5103 |
| 7 | 275 | 0,7002 | 0,6926 | 0,5909 |
| 8 | 283 | 1,1390 | 1,1726 | 1,0141 |
| 9 | 184 | 0,8411 | 0,8620 | 0,7445 |
| 10 | 202 | 0,7821 | 0,7560 | 0,6572 |
| 11 | 199 | 1,0906 | 1,1367 | 0,9973 |
| 12 | 170 | 0,8329 | 0,8659 | 0,7628 |

Der Strich kennzeichnet fehlende Verluste im Nenner. In dieser Zerlegung des gemeinsam begrenzten Exec-Portfolios lag TP 8 unter den ersten zwölf Stufen als einzige auch nach Zusatzkosten über 1. Die eigenen Einzelportfolios je TP liegen im [separaten Test](isolated-tp.md) darunter. Ein Lauf nur mit einzelnen Zielen erhält andere verfügbare Plätze.

## Prüfung und Grenzen

Alle 81 [Binance USD-M Monatsarchive](https://data.binance.vision/?prefix=data/futures/um/monthly/klines/) wurden per SHA-256 geprüft. Die 27 Zeitreihen umfassen jeweils 120.960 lückenlose Minuten. Je TP und Richtung gilt ein Pfad des Aktivitätsprofils aus dem [Papierreplay](open-carry.md), maximal vier Positionen und eine je Symbol. Ein zweiter Algorithmus prüfte die Auswahl in jeder Stufe, die einzelnen Exec-Ausgänge anhand der Kerzen sowie die Stunden- und Drawdownrechnung der beiden Exec-Varianten. Die Rechnung verwendet 10 bp Gesamtkosten und 15 bp unter Stress. Die Minutenauflösung begrenzt die Aussagekraft bei kleinen Zielen. Die Studie enthält keine echten BingX-Fills und keinen vollständigen X01-Lane-Baum.

```sh
python scripts/independent_minutes.py ../stress22/april-wide --wide
python scripts/age_holdout.py ../stress22/april-wide --wide
```

Für den kleineren Test ein separates Verzeichnis und beide Aufrufe ohne `--wide` verwenden. [Zehn Märkte](age-holdout.json) · [27 Märkte und alle 32 TP](age-holdout-wide.json) · [Zweiter Zeitraum und Wiederholungsprüfung](age-holdout-series.md)
