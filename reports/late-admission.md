# Wie viel kostet ein später Einstieg?

Aufnahmen ab Minute 30 hatten in beiden Hälften des [Zwölfwochentests](open-carry.md) einen niedrigen PF. In den letzten sechs Wochen entfielen auf sie 550 von 2.939 Abschlüssen und 71,64 von 153,35 Nettoverlustpunkten. Die folgende Analyse verwendet die bereits untersuchten 32 Symbole und 43.232 simulierten Exec-Kandidaten. Sie liefert keine unabhängige Bestätigung für eine neue Handelsvorgabe.

| Minuten bis zur Aufnahme | Abschlüsse erste Hälfte | PF | Abschlüsse zweite Hälfte | PF |
|---|---:|---:|---:|---:|
| 0 | 1.315 | 0,8990 | 1.476 | 0,9070 |
| 1–4 | 160 | 1,2690 | 193 | 0,7671 |
| 5–14 | 256 | 0,8739 | 350 | 1,1477 |
| 15–29 | 263 | 0,6006 | 370 | 0,9862 |
| 30–59 | 403 | 0,5507 | 550 | 0,5870 |

## Volumen nach Alter

Nach Sichtung beider Hälften wurde die Variante mit einem Viertel der Größe ab Minute 30 separat untersucht. Sie erhöhte den PF in 11 von 12 Wochen. Nur eine Woche lag über 1. In der ersten Hälfte stieg der PF von 0,8444 auf 0,8721 bei unverändert 291 positiven Stunden.

| Zweite Hälfte | Abschlüsse | Volumen | PF | PF bei 15 bp | Stunden + / − | Netto | Max. Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|
| Referenz | 2.939 | 2.939 | 0,8924 | 0,8001 | 291 / 386 | −153,35 | 175,73 |
| Einheitlich verkleinert | 2.939 | 2.526,5 | 0,8924 | 0,8001 | 291 / 386 | −131,82 | 151,06 |
| Ab Minute 30 auf 25 % | 2.939 | 2.526,5 | 0,9231 | 0,8338 | 299 / 378 | −99,62 | 132,83 |

Bei gleichem Gesamtvolumen war der Drawdown um 12,1 % kleiner. Die schlechteste einzelne Stunde verschlechterte sich jedoch von −8,13 auf −8,93 Punkte. Netto und Drawdown sind Prozentpunkte eines festen Einzelpositionsnominals. Volumen bezeichnet die Summe der eingesetzten Positionsgrößen in Einheiten dieses Nominals.

## Auswahl nur anhand der ersten sechs Wochen

176 Varianten mit elf Altersgrenzen wurden verglichen. Pro Familie zählen zuerst mindestens 90 % der Abschlüsse, höherer PF und mindestens gleich gute positive und negative Stunden, Stress-PF, Netto und Drawdown. Unter qualifizierten Varianten entscheidet der höchste Stress-PF, dann die Zahl positiver Stunden. Für die neue Frist wird mangels qualifizierter Regel ein Vergleich bei mindestens 90 % Aktivität gezeigt.

| Regel ab Aufnahmealter | Qualifiziert / getestet | Spätere Abschlüsse | PF | Stunden + / − | Max. Drawdown |
|---|---:|---:|---:|---:|---:|
| Ab 5 min auf 10 % Größe | 24 / 44 | 2.939 | 0,8893 | 293 / 384 | 131,13 |
| Ab 50 min auslassen | 1 / 11 | 2.803 | 0,9176 | 293 / 374 | 143,64 |
| Ab 15 min höchstens weitere 30 min halten | 2 / 55 | 2.992 | 0,8753 | 290 / 386 | 196,20 |
| Ab 50 min neues Ziel und Stop mit 60 min Frist | 0 / 66 | 2.832 | 0,9130 | 296 / 379 | 150,82 |

Die Signalhistorie bleibt fix. Der frühere Ausstieg respektiert das ursprüngliche Ziel, den Stop und die ursprüngliche Frist. Die neue Frist berechnet Ziel und Stop gleicher Distanz ab dem tatsächlichen Aufnahmekurs. Bei gleichzeitigen Treffern in der Minutenkerze zählt der Stop zuerst. Nach Änderungen belegt jede Position ihren Platz bis zum simulierten Ausstieg. Maximal vier Positionen und eine je Symbol. Kosten für Ein- und Ausstieg zusammen 10 bp, im Stresstest 15 bp. Keine dieser Regeln ist als Standard aktiviert.

[Wochen und Varianten](late-admission.json) · Reproduktion mit `python scripts/late_admission.py ../minutes`
