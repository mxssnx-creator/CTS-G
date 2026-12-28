# Zeitlich getrennte Prüfung der festen Volumenregel

Die aus einer älteren Untersuchung übernommene Regel verkleinert Positionen ab 30 Minuten nach Signaleröffnung auf 25 %. Die Parameter blieben für alle vier hier ausgewerteten Quartale unverändert. Jedes Quartal enthält dieselben 27 Binance USD-M Symbole und 84 Tage. Zwischen den Testfenstern liegen kalenderbedingte Lücken.

| Zeitraum | Orders | Volumen | PF vorher | PF Regel | Stress-PF | Positive Stunden | Negative Stunden | Netto | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| April–Juni | 3.516 | 3.027,00 | 0,7791 | 0,7872 | 0,6837 | 439 | 572 | -258,55 | 302,65 |
| Juli–September | 2.050 | 1.799,50 | 0,7061 | 0,7142 | 0,6171 | 290 | 425 | -209,02 | 229,30 |
| Oktober–Dezember | 2.315 | 2.045,75 | 0,7395 | 0,7627 | 0,6792 | 336 | 458 | -240,58 | 251,35 |
| Januar–März | 1.718 | 1.541,00 | 0,8372 | 0,8583 | 0,7457 | 298 | 345 | -84,78 | 98,05 |

Zusammen über die vier getrennten Zeitfenster kamen 9.599 Orders zusammen. Der PF stieg von 0,7625 auf 0,7772 und der Stress-PF von 0,6612 auf 0,6791. Das Volumen sank von 9.599,00 auf 8.413,25. Positive Stunden stiegen von 1.348 auf 1.363 und negative Stunden sanken von 1.815 auf 1.800. 4.901 der insgesamt 8.064 Stunden blieben leer. Das Ziel profitabler Stunden ist damit nicht erreicht. Netto summiert sich auf -919,59 gegenüber -792,93. Eine einheitliche Verkleinerung bei gleichem Gesamtvolumen summiert sich auf -805,91.

Die Altersregel verbesserte den PF in 6, 8, 9 und 8 von jeweils 12 Wochen. Sie drehte insgesamt 29 Verluststunden ins Plus und 14 Gewinnstunden ins Minus. In den zwei jüngsten Perioden half sie im Vergleich zur einheitlichen Größenreduktion auch bei PF und Netto. Alle vier Zeitfenster behalten Verluste. Drawdown wird je Zeitraum gemessen und nicht über die getrennten Fenster addiert.

## Stufen in den drei neueren Zeiträumen

### Juli–September

| Stage | Sets mit Orders / mindestens 20 | Orders | PF | Positive / negative Stunden |
|---|---:|---:|---:|---:|
| signal | 64 / 64 | 20.429 | 0,3206 | 311 / 1.644 |
| base | 64 / 64 | 10.933 | 0,6699 | 704 / 1.162 |
| main | 64 / 63 | 4.908 | 0,7085 | 552 / 799 |
| real | 62 / 62 | 3.376 | 0,7306 | 445 / 596 |
| exec | 62 / 60 | 2.050 | 0,7061 | 289 / 426 |

### Oktober–Dezember

| Stage | Sets mit Orders / mindestens 20 | Orders | PF | Positive / negative Stunden |
|---|---:|---:|---:|---:|
| signal | 64 / 64 | 23.122 | 0,2926 | 219 / 1.777 |
| base | 64 / 64 | 13.226 | 0,6831 | 690 / 1.262 |
| main | 64 / 62 | 5.598 | 0,7444 | 594 / 874 |
| real | 62 / 62 | 3.653 | 0,7543 | 456 / 648 |
| exec | 62 / 61 | 2.315 | 0,7395 | 329 / 465 |

### Januar–März

| Stage | Sets mit Orders / mindestens 20 | Orders | PF | Positive / negative Stunden |
|---|---:|---:|---:|---:|
| signal | 64 / 64 | 16.771 | 0,3330 | 347 / 1.548 |
| base | 64 / 64 | 9.722 | 0,6776 | 697 / 1.105 |
| main | 64 / 63 | 4.268 | 0,7982 | 585 / 726 |
| real | 62 / 62 | 2.783 | 0,7939 | 401 / 545 |
| exec | 62 / 61 | 1.718 | 0,8372 | 295 / 348 |

Die PF-Gates beschreiben die historische Stichprobe am Entscheidungszeitpunkt. Der realisierte Portfolio-PF liegt in jeder der drei dargestellten Phasen unter 1.

## TP-Stufen und verzögerte Short-Auswahl

Keine kombinierte TP-Stufe hielt PF 1 über alle vier Zeiträume. TP 5, 8 und 17 lagen im Januar–März bei PF 1,0113, 1,1348 und 1,0405, aber ihre Stress-PFs blieben unter 1. Separat betrachtet lagen Short TP 8 und TP 17 sowie Long TP 32 über Stress-PF 1. Alle drei Richtungsvarianten hatten in älteren Zeiträumen mindestens einen Stress-PF unter 1. Short TP 30 war nur im Oktober–Dezember nach Zusatzkosten profitabel und scheiterte in allen anderen Zeiträumen.

Für TP 30 Short wurden Symbole ausschließlich nach den April–September-Ergebnissen sortiert. Top 16 erreichte in Oktober–Dezember PF 1,2606 aus 241 Orders. Dieselbe Auswahl fiel in Januar–März auf 0,7939 aus 220 Orders. Top 3 lag mit 41 Orders bei 0,9888. Keine gefrorene Auswahl hielt PF 1 über beide späteren Testfenster.

[Alle isolierten TP-Werte](isolated-tp.md) · [Rollierender TP-Test über vier Quartale](rolling-target-four-quarter.md) · [Entry-Room/Risk-Test](remaining-target-four-quarter.md) · [Symbolauswahl](tp30-symbol-screen.md) · [Januar–März-Daten](age-holdout-jan-mar.json) · [SHA-256-Manifest für 324 Archive](market-data-manifest.csv)
