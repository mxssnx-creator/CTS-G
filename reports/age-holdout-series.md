# Zeitlich getrennte Prüfung der festen Volumenregel

Die Regel verkleinert Positionen ab 30 Minuten nach Signaleröffnung auf 25 %. April bis Juni diente der ersten Bewertung. Juli bis September und Oktober bis Dezember sind spätere, überschneidungsfreie Perioden mit denselben 27 Binance USD-M Märkten. Die Regel und ihre Parameter blieben fix.

| Zeitraum | Orders | Späte Orders | Volumen | PF | Stress-PF | Positiv | Negativ | Leer | Netto | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Apr–Jun, Referenz | 3.516 | 652 | 3.516 | 0,7791 | 0,6711 | 435 | 576 | 1.005 | −295,57 | 335,43 |
| Apr–Jun, 25 % ab 30 min | 3.516 | 652 | 3.027 | 0,7872 | 0,6837 | 439 | 572 | 1.005 | −258,55 | 302,65 |
| Jul–Sep, Referenz | 2.050 | 334 | 2.050 | 0,7061 | 0,6052 | 289 | 426 | 1.301 | −233,03 | 252,01 |
| Jul–Sep, 25 % ab 30 min | 2.050 | 334 | 1.799,5 | 0,7142 | 0,6171 | 290 | 425 | 1.301 | −209,02 | 229,30 |
| Okt–Dez, Referenz | 2.315 | 359 | 2.315 | 0,7395 | 0,6543 | 329 | 465 | 1.222 | −287,00 | 297,19 |
| Okt–Dez, 25 % ab 30 min | 2.315 | 359 | 2.045,75 | 0,7627 | 0,6792 | 336 | 458 | 1.222 | −240,58 | 251,35 |

Netto und Drawdown in Prozentpunkten eines konstanten Einzelpositionsnominals. Die Regel verbesserte den PF in 6, 8 und 9 von jeweils 12 Wochen. Im April–Juni drehten zehn negative Stunden ins Plus und sechs positive ins Minus. In Juli–September waren es sechs und fünf. Im Oktober–Dezember waren es acht negative Stunden ins Plus und eine positive Stunde ins Minus.

Bei gleichem Gesamtvolumen schnitt eine einheitliche Verkleinerung in April–Juni und Juli–September bei Netto und Drawdown besser ab. Im letzten Zeitraum erreichte sie PF 0,7395, Netto −253,62 und Drawdown 262,62. Die Altersregel erreichte dort PF 0,7627, Netto −240,58 und Drawdown 251,35. Die Altersauswahl hatte in dieser Periode einen zusätzlichen Vorteil. Der PF blieb aber in allen drei Zeiträumen unter 1.

## Stage-Ergebnisse

Jeweils eigene Portfolios mit höchstens vier offenen Positionen und einer je Symbol.

| Stage | Sets mit Orders / mindestens 20 | Orders Jul–Sep | PF Jul–Sep | + / − Jul–Sep | Orders Okt–Dez | PF Okt–Dez | + / − Okt–Dez |
|---|---:|---:|---:|---:|---:|---:|---:|
| Vor Base | 64 / 64 | 20.429 | 0,3206 | 311 / 1.644 | 23.122 | 0,2926 | 219 / 1.777 |
| Base | 64 / 64 | 10.933 | 0,6699 | 704 / 1.162 | 13.226 | 0,6831 | 690 / 1.262 |
| Main | 64 / 63 | 4.908 | 0,7085 | 552 / 799 | 5.598 | 0,7444 | 594 / 874 |
| Real | 62 / 62 | 3.376 | 0,7306 | 445 / 596 | 3.653 | 0,7543 | 456 / 648 |
| Exec | 62 / 60 | 2.050 | 0,7061 | 289 / 426 | 2.315 | 0,7395 | 329 / 465 |

Der PF fiel von Real zu Exec auch im letzten Zeitraum. Die Stage-Gates beruhen auf historischen Stichproben und garantieren keinen späteren Gesamt-PF über 1.

## Isolierte TP-Stufen mit eigener Kapazität

Keine kombinierte TP-Stufe erreichte in einem der drei Zeiträume PF 1. Im späteren Juli–September-Zeitraum erreichte auch keine getrennte Long- oder Short-Stufe Stress-PF 1. Im Oktober–Dezember lag Short TP 30 mit 285 Orders bei PF 1,1495 und Stress-PF 1,0371. Dieselbe Stufe lag in den zwei früheren Perioden bei Stress-PF 0,7125 und 0,5988. Das ist kein stabiles Signal für eine Freigabe. April–Juni Long TP 13 hatte PF 1,0191 und Stress-PF 0,8892. In Juli–September betrug ihr PF 0,6728.

Jede TP-Zeile nutzt eine eigene Begrenzung auf vier Positionen und eine je Symbol. Die Einzelresultate lassen sich wegen gemeinsam genutzter Plätze nicht zu einem parallel ausführbaren Gesamtportfolio addieren.

[Alle TP-Ergebnisse für drei Zeiträume](isolated-tp.md) · [Kompletter erster Zeitraum](age-holdout-wide.json) · [Zweiter Zeitraum](age-holdout-jul-sep.json) · [Dritter Zeitraum](age-holdout-oct-dec.json) · [SHA-256-Datenmanifest mit 243 verifizierten Archiven](market-data-manifest.csv)
