# TP-Auswahl nach vorherigen Abschlüssen

Die [Zwölfwochenstudie](open-carry.md) lieferte 43.232 simulierte Kandidaten. Bei gleichzeitigen Signalen desselben Symbols konkurrieren die TP-Stufen um einen Platz. Die Strategie darf bis zu vier Positionen halten. Die erste Hälfte dient der Auswahl, die zweite dem Vergleich. Beide Zeiträume wurden schon in früheren Studien untersucht.

144 Varianten kombinieren drei Gruppierungen, acht Stichprobenlängen von 5 bis 120, drei Kennzahlen und zwei Sortierrichtungen. Jede Gruppe trennt TP und Richtung. Die Gruppierungen verwenden alle Symbole zusammen, jedes Symbol einzeln oder einen separaten Verlauf für verzögerte Aufnahmen. Das Ranking verwendet strikt früher abgeschlossene Papierpositionen. Bei unvollständiger Stichprobe gilt ein neutraler Wert. Vergleichspositionen werden nur einmal als ausgewählte Order gezählt. Der Test verändert keine PF-Mindestwerte der vorhergehenden Stufen.

13 Varianten behielten in der ersten Hälfte mindestens 90 % der Orders und verbesserten PF bei mindestens gleich guten Stundenwerten, Nettoertrag, Drawdown und PF unter 5 bp Zusatzkosten. Die Auswahl priorisierte positive Stunden und danach PF unter Zusatzkosten. Eine zusätzliche Auswertung beschränkte dieselbe Suche auf mindestens 20 frühere Abschlüsse je Gruppe. Beide ausgewählten Regeln bevorzugten bei gleichzeitigen Kandidaten den niedrigeren jüngsten Papier-PF.

| Spätere sechs Wochen | Orders | Positive / negative Stunden | PF | PF mit Zusatzkosten | Max. Drawdown¹ |
|---|---:|---:|---:|---:|---:|
| Feste Reihenfolge | 2.939 | 291 / 386 | 0,8924 | 0,8001 | 175,73 |
| Letzte 5 je Symbol | 2.748 | 295 / 384 | 0,8936 | 0,8069 | 182,24 |
| Letzte 30 über alle Symbole | 2.743 | 295 / 384 | 0,8950 | 0,8079 | 180,71 |

¹ Prozentpunkte eines festen Referenzvolumens. Bei beiden Rangfolgen stieg die Zahl positiver Stunden in drei der sechs Wochen. In jeder Woche lag der PF unter 1. Beide Varianten verfehlten die Anforderungen für eine Aktivierung.

[Wochenwerte und Auswahl](rolling-target.json) · Reproduktion mit `python scripts/rolling_target.py MINUTES` auf dem 84-Tage-Datensatz.
