# Können Einstiegspausen negative Stunden vermeiden?

Keine der 54 Kombinationen erfüllte die Auswahlbedingungen. In allen sechs späteren Wochen blieb der PF beider Vergleichsvarianten unter 1. Die Modelle erreichten eine ROC-AUC von 0,504 und 0,498 auf Zeitfenstern mit positivem oder negativem Ergebnis. Bei 0,5 entspricht die Rangfolge Zufall. Keine Aktivierung.

| Spätere sechs Wochen | Abschlüsse | Stunden + / − / 0 | PF | PF mit 5 bp Zusatzkosten | Netto | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|
| Ohne Pause | 2.939 | 291 / 386 / 331 | 0,8924 | 0,8001 | −153,35 | 175,73 |
| Stündlich, Entscheidungsbäume ab 70 % | 2.916 | 292 / 384 / 332 | 0,8968 | 0,8040 | −145,54 | 172,85 |
| Alle 15 Minuten, Modellmittel ab 75 % | 2.926 | 288 / 385 / 335 | 0,8982 | 0,8051 | −143,77 | 164,87 |

Netto und Drawdown in Prozentpunkten eines konstanten Einzelpositionsnominals nach 10 bp Kosten. Abgerechnet wird nach Abschlussstunde. Von den 386 negativen Stunden der Referenz markierte die stündliche Variante vorab nur vier. Sie markierte auch eine positive Stunde. Bereits offene Positionen laufen weiter. Die Pause betrifft ausschließlich neue Einstiege bis zur nächsten Prüfung. Dadurch kann sich die spätere Belegung der vier Plätze ändern.

## Verfahren

Grundlage sind die [43.232 geprüften Exec-Kandidaten](weekly-admission.md) aus 32 Symbolen im Minutenmodell. Dieselben zwölf Wochen wurden bereits in anderen Tests untersucht. Die ersten zwei Wochen dienen dem Start, vier der Auswahl und sechs dem Vergleich. Das Modell wird wöchentlich aus bis zu sechs vorangegangenen Wochen neu geschätzt. Jede Prognose betrifft die nächsten 60 Minuten. Viertelstündliche Prognosen überlappen sich. Die Ergebnistabelle zählt ausschließlich getrennte UTC-Stunden.

Als Merkmale dienen Tageszeit, Wochenrhythmus, Marktbreite, Renditen, Streuung sowie Abschlüsse und Ergebnisse des ungefilterten Papierportfolios über 1, 4 und 24 Stunden. Am Entscheidungszeitpunkt selbst endende Kerzen und Abschlüsse bleiben außen vor. Gleiches gilt beim Training für noch laufende Prognosefenster. Je Intervall werden logistische Regression, Gradient Boosting und deren Mittelwert mit neun Schwellen getestet.

Für die Auswahl müssen mindestens 90 % der Abschlüsse erhalten bleiben, der PF steigen und Stress-PF, Stundenbilanz in beiden Richtungen, Nettoergebnis und Drawdown mindestens gleich gut bleiben. Da keine Variante bestand, zeigt die Tabelle je Intervall bei mindestens 90 % Aktivität den höchsten Saldo positiver minus negativer Stunden der Auswahlphase, bei Gleichstand den höheren Stress-PF. Die Schwellen sind Modellwerte, keine nachgewiesenen Verlustwahrscheinlichkeiten.

Reproduktion mit den ursprünglichen Minutendateien und installiertem NumPy und scikit-learn.

```sh
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python scripts/hour_forecast.py ../minutes > reports/hour-forecast.json
```

[Wochen und Auswahlwerte](hour-forecast.json)
