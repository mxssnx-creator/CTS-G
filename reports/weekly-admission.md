# Wöchentliche Schätzung der Nettorendite vor dem Einstieg

Die unabhängige Prüfung der [Exec-Kandidaten](open-carry.md) bestätigte für alle 43.232 Einträge über 32 Symbole die Einstiegs- und Ausstiegskurse im Minutenmodell sowie die Abrechnung mit 10 bp Kosten. Eine erneute Berechnung mit anderer Positionsgröße reproduzierte sämtliche übrigen Kennzahlen.

Zwei Wochen dienen dem Start der Schätzung, vier der Auswahl und sechs dem späteren Vergleich. Jede Woche werden Ridge-Regression und Gradient Boosting mit höchstens sechs Wochen zuvor geschlossener Positionen neu angepasst. Das Modell nutzt nur vor der Aufnahme bekannte Merkmale, darunter Marktbreite, relative Rendite, Volumen, Kerzenspanne und Alter der Position. Gleichzeitige Kandidaten je Symbol teilen sich ein Trainingsgewicht. Das Portfolio erlaubt höchstens vier Positionen und eine je Symbol. Die Märkte und Zeiträume wurden schon in früheren Auswertungen verwendet.

Von 16 Varianten für Rangfolge und Mindestprognose erfüllte nur Gradient Boosting ohne wirksame Schwelle die Auswahlbedingungen. Diese verlangen mindestens 90 % der Abschlüsse sowie einen höheren PF bei mindestens gleich guten Stundenwerten, Nettoertrag und Drawdown. Die weiteren 60 Varianten reduzieren das Volumen schwächerer Prognosen. Die Auswahl maximiert den niedrigsten wöchentlichen PF nach zusätzlichen 5 bp Kosten über die vier Auswahlwochen. Der beste Wert lag bei 0,9392. Bei einer Ridge-Prognose unter 5 bp sank die Größe auf 5 %.

| Spätere sechs Wochen | Abschlüsse | Positive / negative Stunden | PF | Stress-PF | Gesamtvolumen | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|
| Feste Reihenfolge | 2.939 | 291 / 386 | 0,8924 | 0,8001 | 2.939 | 175,73 |
| Rangfolge nach Gradient Boosting | 2.894 | 293 / 384 | 0,8967 | 0,8050 | 2.894 | 165,87 |
| Größe nach Ridge-Prognose | 2.764 | 295 / 384 | 0,8420 | 0,7681 | 830,75 | 87,75 |
| Dieselben Ridge-Trades mit einheitlicher Größe | 2.764 | 291 / 388 | 0,8852 | 0,7984 | 830,75 | 56,28 |

Volumen in Referenzeinheiten, Drawdown in Prozentpunkten eines festen Referenzvolumens. Die gleichmäßige Größe wurde nachträglich zur Kontrolle des Volumeneffekts berechnet. Der PF der variablen Größe fiel von 1,1702 in der Auswahl auf 0,8420 im Vergleich. Nur eine von sechs Wochen erreichte PF über 1. Keine Variante wurde für den Betrieb übernommen.

[Ergebnisse je Woche](weekly-admission.json) · Reproduktion mit NumPy und scikit-learn 1.8.0 über `OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python scripts/weekly_admission.py MINUTES`.
