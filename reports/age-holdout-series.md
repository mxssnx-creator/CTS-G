# Zeitlich getrennte Prüfung der festen Volumenregel

Die Regel verkleinert Positionen ab 30 Minuten nach Signaleröffnung auf 25 %. April bis Juni diente der ersten Bewertung. Juli bis September ist eine spätere, überschneidungsfreie Validierung mit denselben 27 Binance USD-M Märkten. Die Regel und ihre Parameter blieben fix.

| Zeitraum | Orders | Späte Orders | Volumen | PF | Stress-PF | Positiv / negativ / leer | Netto | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Apr–Jun, Referenz | 3.516 | 652 | 3.516 | 0,7791 | 0,6711 | 435 / 576 / 1.005 | −295,57 | 335,43 |
| Apr–Jun, 25 % ab 30 min | 3.516 | 652 | 3.027 | 0,7872 | 0,6837 | 439 / 572 / 1.005 | −258,55 | 302,65 |
| Jul–Sep, Referenz | 2.050 | 334 | 2.050 | 0,7061 | 0,6052 | 289 / 426 / 1.301 | −233,03 | 252,01 |
| Jul–Sep, 25 % ab 30 min | 2.050 | 334 | 1.799,5 | 0,7142 | 0,6171 | 290 / 425 / 1.301 | −209,02 | 229,30 |

Netto und Drawdown in Prozentpunkten eines konstanten Einzelpositionsnominals. Beide Zeiträume haben 12 Wochen. Die Regel verbesserte den PF in 6 Wochen der ersten Periode und 8 Wochen der zweiten. Sie drehte im Juli–September sechs negative Stunden positiv und fünf positive Stunden negativ. Sie reduzierte keinen der Nettoverluste auf null.

Bei gleichem Gesamtvolumen schnitt eine einheitliche Verkleinerung in beiden Perioden besser bei Netto und Drawdown ab. Im zweiten Zeitraum betrug PF 0,7061, Netto −204,56 und Drawdown 221,22. Die Altersregel brachte zwei positive und zwei negative Stunden mehr ins Plus, ihr Netto war 4,46 Punkte schlechter und der Drawdown 8,08 Punkte höher. Niedrigere Größe erklärt den größten Teil der Verbesserung. Der Vorteil der Altersauswahl bleibt klein. Keine Aktivierung.

## Stufen in der zweiten Periode

| Stage | Sets mit Orders / mindestens 20 | Orders | PF | Positiv / negativ |
|---|---:|---:|---:|---:|
| Vor Base | 64 / 64 | 20.429 | 0,3206 | 311 / 1.644 |
| Base | 64 / 64 | 10.933 | 0,6699 | 704 / 1.162 |
| Main | 64 / 63 | 4.908 | 0,7085 | 552 / 799 |
| Real | 62 / 62 | 3.376 | 0,7306 | 445 / 596 |
| Exec | 62 / 60 | 2.050 | 0,7061 | 289 / 426 |

Der PF fiel von Real zu Exec. Trotz PF-Minimums an den Stufengates blieb der spätere Portfolio-PF unter 1. Das Gate zählt historische Stichproben zum Entscheidungszeitpunkt und garantiert keine späteren Abschlüsse über der Gewinnschwelle.

## Isolierte TP-Stufen mit eigener Kapazität

Alle 32 TP-Stufen wurden pro Zeitraum separat auf 27 Symbolen geprüft. Jedes Portfolio nutzt eine eigene Begrenzung auf vier Positionen und eine je Symbol. Die Einzelresultate lassen sich wegen der gemeinsam genutzten Kapazität nicht als parallel ausführbares Gesamtportfolio addieren.

- April–Juni erreichte keine kombinierte TP-Stufe PF 1.
- Juli–September erreichte ebenfalls keine kombinierte Stufe PF 1.
- Keine getrennte Long- oder Short-Stufe erreichte in Juli–September Stress-PF 1.
- In April–Juni war Long TP 13 der einzige PF knapp über 1 mit 1,0191. Nach 5 bp Zusatzkosten sank er auf 0,8892. In Juli–September hatte diese Stufe PF 0,6728.

[Alle TP-Ergebnisse für beide Zeiträume](isolated-tp.md) · [Kompletter erster Zeitraum](age-holdout-wide.json) · [Zweiter Zeitraum](age-holdout-jul-sep.json) · [SHA-256-Datenmanifest mit 162 verifizierten Archiven](market-data-manifest.csv)
