# Kosten, Richtung und Ausstiege nach einer Exec-Freigabe

Die [Zwölfwochenstudie](open-carry.md) lieferte 43.232 simulierte Kandidaten. Pro Symbol durfte eine Position offen sein, insgesamt höchstens vier. Die Rechenläufe verwenden 32 Symbole und zwei bereits untersuchte Zeiträume von je 42 Tagen. Die Signale bleiben fix. Varianten mit eigenen Ausstiegszeiten belegen die verfügbaren Plätze bis zu ihrem jeweiligen Ausstieg.

## Kosten bei identischen Positionen

| Zeitraum | Abschlüsse | PF vor Kosten | PF nach 10 bp | Ø Bruttoertrag pro Abschluss |
|---|---:|---:|---:|---:|
| Erste sechs Wochen | 2.397 | 1,0760 | 0,8444 | 3,03 bp |
| Zweite sechs Wochen | 2.939 | 1,1098 | 0,8924 | 4,78 bp |

Bei konstantem Referenzvolumen ergibt der durchschnittliche Bruttoertrag die Kostenschwelle für ein ausgeglichenes Ergebnis. 10 bp sind die Modellannahme pro vollständiger Position. Die hypothetische Rechnung ohne Kosten ergab in der zweiten Hälfte 338 positive und 331 negative Stunden. Eine reine Richtungsumkehr bei denselben Ein- und Ausstiegskursen ergab nach Kosten PF 0,7248.

## Neue Stop- und Zielkurse

144 Kombinationen aus Richtung, sechs Haltedauern, vier Zielmultiplikatoren und drei Stop-Verhältnissen setzten den Ausgangskurs auf den Zeitpunkt der Exec-Aufnahme. Die maximale Haltedauer blieb bei 60 Minuten ab dem ursprünglichen Signal. Bei gleichzeitigen Treffern von Stop und Ziel innerhalb einer Minute hat der Stop Vorrang. Keine Variante verbesserte den Trainings-PF unter Beibehaltung von mindestens 90 % der Abschlüsse und mindestens gleich guten Ergebnissen bei Stunden, Nettoertrag, Drawdown und Kostenstress. Die im JSON ausgewiesene Variante hat den höchsten minimalen Stress-PF aus drei Trainingsabschnitten. Dieser Wert lag bei 0,6989.

## Limit-Einstieg

60 Varianten kombinierten zehn Limitabstände mit sechs Wartezeiten. Das Modell verlangt ein Durchhandeln des Limits und reserviert sofort einen Platz. Bei Ausstieg in der Einstiegsminute begrenzt der Schlusskurs den modellierten Ertrag. Die Reihenfolge der Kurse innerhalb der Minute und die tatsächliche Ausführungswahrscheinlichkeit sind unbekannt. Die Kostenannahme gilt auch für Limitorders.

Keine Variante bestand die Trainingsanforderungen. Bei der besten Stress-PF-Variante mit mindestens 90 % Aktivität (1 bp Abstand, eine Minute Wartezeit) kamen im zweiten Zeitraum 2.629 von 3.342 Versuchen zur Ausführung. 713 Versuche blieben offen bis zum Ablauf oder Ende des Elternsignals. Der PF sank auf 0,7464 bei 254 positiven und 392 negativen Stunden. Der maximale Drawdown stieg von 175,73 auf 359,87 Prozentpunkte des Referenzvolumens.

[Kosten- und Ausstiegsdaten](admission-exits.json) · [Limit-Simulation](limit-admission.json)

Reproduktion mit `python scripts/admission_exits.py MINUTES` und `python scripts/limit_admission.py MINUTES`.
