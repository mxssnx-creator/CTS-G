# Welche TP-Auswahl trägt in den folgenden Stunden?

Bei mindestens 20 eigenen Abschlüssen je Richtung und TP lieferte die feste Reihenfolge in den späteren sechs Wochen die meisten positiven Stunden der drei direkt verglichenen Regeln. Die Sortierung nach eigenem Exec-PF verringerte den Drawdown, erhöhte aber die Zahl der Verluststunden. Keine Regel erreichte insgesamt PF 1.

| Auswahl | Abschlüsse | Stunden + / − | Netto-PF | PF bei 15 bp | Max. Drawdown |
|---|---:|---:|---:|---:|---:|
| Referenz ohne Mindestzahl | 2.939 | 291 / 386 | 0,8924 | 0,8001 | 175,73 |
| Ab 20, kleinster TP zuerst | 2.938 | 292 / 384 | 0,8938 | 0,8014 | 173,73 |
| Ab 20, Real-PF | 2.754 | 291 / 385 | 0,8915 | 0,8041 | 178,26 |
| Ab 20, Exec-PF | 2.705 | 289 / 391 | 0,8939 | 0,8082 | 168,24 |
| Ab 20 und Exec-PF über 1,05, Real-PF | 1.146 | 145 / 204 | 0,8383 | 0,7651 | 130,96 |
| Ab 20 und Exec-PF über 1,05, Exec-PF | 1.143 | 143 / 207 | 0,8782 | 0,8028 | 105,55 |

Der Drawdown misst den Rückgang der realisierten Ergebnisse in Prozentpunkten eines konstanten Einzelpositionsnominals. Die kleineren Portfolios setzen weniger Kapital um. Der Vergleich verwendet 10 bp Gesamtkosten und weitere 5 bp im Stresstest.

## Paarvergleich vor der Belegungsprüfung

Jedes ursprüngliche Signal zählt einmal. Maßgeblich sind nur die gleichzeitig verfügbaren Ziele bei der ersten zulässigen Aufnahme. Von 3.668 Signalen mit ausreichender Historie hatten 2.060 mehrere Ziele. Bei 1.508 wählten Real und Exec verschiedene Ziele. Exec erzielte 462 bessere, 470 schlechtere und 576 gleiche Ergebnisse. Der mittlere Unterschied betrug +3,10 bp pro abweichender Wahl. Er wechselte über die Wochen das Vorzeichen. In der dritten Woche allein überstieg die Summe der Vorteile den Gesamteffekt aller sechs Wochen.

| Woche | Unterschiedliche Wahlen | Exec minus Real in bp je Wahl | Portfolio-PF Real | Portfolio-PF Exec |
|---|---:|---:|---:|---:|
| 1 | 191 | −12,86 | 0,9763 | 0,8748 |
| 2 | 111 | +5,07 | 0,7046 | 0,7804 |
| 3 | 357 | +15,51 | 0,8858 | 0,9132 |
| 4 | 194 | −1,49 | 1,0123 | 1,0225 |
| 5 | 304 | −0,02 | 0,7955 | 0,8206 |
| 6 | 351 | +3,80 | 0,9043 | 0,8893 |

## Daten und Grenzen

Die Auswertung nutzt die [zwölf Wochen mit 32 Symbolen](stage-overlap.md) erneut. Ein Aktivitätspfad je TP und Richtung liefert die Real- und Exec-Papierhistorie. Real berücksichtigt die letzten fünf abgeschlossenen Positionen, Exec alle bisherigen eigenen Abschlüsse seit Beginn der Studie. Nur strikt vor der Entscheidung geschlossene Positionen zählen. Die erste Hälfte dient als Vorlauf für die zweite, und die Historie wächst während der Prüfung weiter. Diese Zeiträume wurden schon in anderen Studien untersucht.

Alle Reihenfolgen vergleichen gleichzeitig verfügbare Ziele je Symbol. Bei Gleichstand hat der kleinere TP Vorrang. Höchstens vier Positionen sind gleichzeitig offen, davon eine je Symbol. Die historische PF-Schwelle 1,05 ist eine zusätzliche Versuchsbedingung. Von 23.842 Kandidaten in der zweiten Hälfte fehlten nur elf die 20 Abschlüsse, aber 18.224 weitere scheiterten an der PF-Schwelle. Papierergebnisse sind kein Nachweis echter Ausführungen. Die Core-Qualifikation und die Handelsvorgaben bleiben unverändert.

[Alle Varianten und Wochen](exec-evidence.json) · Reproduktion mit `python scripts/exec_evidence.py ../minutes`
