# Reststrecke zum Ziel bei später Aufnahme

Die [Zwölfwochenstudie](open-carry.md) lieferte 43.232 mögliche Exec-Aufnahmen auf 32 Symbolen vor Entdoppelung und Kapazitätsgrenzen. Die Rechnung verwendet ausschließlich die zum Zeitpunkt der Aufnahme verfügbaren Preise und behält die ursprünglichen Stops und Ziele bei. Ein Symbol darf eine Position gleichzeitig haben, insgesamt sind vier zulässig.

256 Regeln prüfen nur bei später Aufnahme, ob die verbleibende Zielstrecke 10 bis 150 Basispunkte erreicht, das Verhältnis von Nettogewinn zu Stop-Risiko ausreicht und die Position höchstens 5 bis 60 Minuten alt ist. Keine erfüllte alle Auswahlbedingungen in den ersten sechs Wochen. Die im JSON gezeigte Variante mit 15 Basispunkten ist ein Vergleich.

35 zusätzliche Rangfolgen entscheiden bei gleichzeitigen Kandidaten desselben Symbols. Zehn behielten im ersten Zeitraum mindestens 90 % der Abschlüsse, verbesserten den PF und hielten oder verbesserten Nettoertrag, Drawdown, positive und negative Stunden sowie PF bei 5 bp Zusatzkosten. Die Auswahl priorisierte positive Stunden und danach den PF unter Kostenstress. Sie verwendet die Differenz zwischen Ziel- und Stop-Abstand relativ zum aktuellen Preis abzüglich 0,05 × Alter in Minuten / 60. Bei symmetrischen Zielen und Stops hängt diese Differenz vom Kursverlauf seit dem Einstieg ab. Bei Gleichstand gewinnt die kleinere TP-Stufe. Der zweite Zeitraum wurde schon in früheren Studien betrachtet.

| Zweite sechs Wochen | Abschlüsse | Positive Stunden | Negative Stunden | PF | PF mit 5 bp Zusatzkosten | Max. Drawdown¹ |
|---|---:|---:|---:|---:|---:|---:|
| Feste Reihenfolge | 2.939 | 291 | 386 | 0,8924 | 0,8001 | 175,73 |
| Auswahl nach Abstand und Alter | 2.938 | 293 | 384 | 0,8948 | 0,8026 | 172,38 |

¹ Prozentpunkte eines festen Referenzvolumens. Beide Varianten haben 331 Stunden ohne Nettoergebnis. Die Auswahl bleibt auf die Simulation beschränkt, da der PF in beiden Zeiträumen unter 1 liegt.

[Ergebnisdaten](remaining-target.json) · Reproduktion mit `python scripts/remaining_target.py MINUTES`.
