# Wie viele eigenständige Signale erreichen Exec?

Die zweite Hälfte des [Zwölfwochentests](open-carry.md) enthält 23.842 Exec-Mitgliedschaften aus 3.670 Ursprungssignalen. Allein durch Gleichgewichtung der Ursprungssignale fällt der PF von 0,9388 auf 0,8508. In der ersten Hälfte fällt er von 0,9192 auf 0,8070. Viele TP-Varianten eines Signals erhöhen hier den aggregierten PF. Innerhalb derselben Kombination von Symbol, Richtung, TP und ursprünglicher Einstiegsminute gab es in keiner Stufe einen doppelten Eintrag.

| Stufe | Sets | Mitgliedschaften | Ursprungssignale | PF alle | PF gleich gewichtet | Simulierte Abschlüsse | Portfolio-PF | Stunden + / − |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Vor Base | 64 | 404.218 | 23.502 | 0,8204 | 0,7818 | 20.346 | 0,2862 | 41 / 965 |
| Base | 64 | 183.902 | 14.906 | 0,8582 | 0,7985 | 9.697 | 0,7088 | 333 / 671 |
| Main | 64 | 61.514 | 6.918 | 0,9080 | 0,8181 | 5.090 | 0,8192 | 366 / 535 |
| Real | 62 | 39.395 | 5.079 | 0,9224 | 0,8219 | 3.901 | 0,8398 | 339 / 465 |
| Exec | 62 | 23.842 | 3.670 | 0,9388 | 0,8508 | 2.939 | 0,8924 | 291 / 386 |

Jede Zeile simuliert ein eigenes Portfolio in denselben sechs Wochen mit maximal vier offenen Positionen und einer je Symbol. Bei gleichzeitigem Eintritt hat der kleinste TP Vorrang. Die Stufen steigern den Portfolio-PF, aber von Main bis Exec entfallen auch 75 positive Stunden. Der historische Mindest-PF ist eine Eintrittsbedingung. Die folgenden Abschlüsse können ihn unterschreiten.

## Was wird gezählt?

Die 32 Symbole teilen sich je Richtung und TP ein Set. Ausgewertet wurde ein Last-N-Pfad des Aktivitätsprofils mit erneuter Prüfung offener Positionen in jeder Stufe. Die Prüfung umfasst die 32 Forschungsziele pro Richtung, keine vollständige Aufzählung aller Last-N-Kombinationen der Engine. Alle 43.232 Exec-Zeilen beider Hälften stimmten in Zeit, Symbol, TP, Richtung, Ursprungszeit, Abschluss und Nettoertrag mit dem früheren Replay überein.

Ein Ursprungssignal ist durch Symbol, Richtung und ursprüngliche Minute definiert. Bei Gleichgewichtung erhält jede Mitgliedschaft das Gewicht eins geteilt durch die Anzahl zugehöriger Ziele dieser Stufe. Diese Rechnung berücksichtigt auch spätere Aufnahmen und dient ausschließlich der rückblickenden Analyse. Der Portfoliovergleich nutzt nur bereits aufgenommene Ziele und rechnet ab dem tatsächlichen Aufnahmezeitpunkt mit 10 bp Kosten.

## Gleichzeitige TP-Freigaben als Filter

86 Varianten begrenzten die Zahl gleichzeitig aufgenommener Ziele je Ursprungssignal und bevorzugten kleine, große oder nahe bei Stufe 16 liegende Ziele. Keine erfüllte in den ersten sechs Wochen alle Kriterien. Bei mindestens 90 % der Abschlüsse sollten PF steigen und Stress-PF, Netto, Drawdown sowie positive und negative Stunden mindestens gleich gut bleiben.

Als Diagnose wurde bei mindestens 90 % Aktivität der größte Überschuss positiver über negative Stunden gewählt, bei Gleichstand der höhere Stress-PF. Die Auswahl bevorzugte Stufe 16 ohne Beschränkung der Anzahl. In den späteren sechs Wochen erreichte sie 2.740 Abschlüsse, PF 0,8965 und 291 positive gegenüber 388 negativen Stunden. Die Zahl der positiven Stunden blieb gleich, die negativen nahmen um zwei zu. Keine Aktivierung.

[Alle Ergebnisse](stage-overlap.json) · Reproduktion mit `python scripts/stage_overlap.py ../minutes` auf dem ursprünglichen 84-Tage-Datensatz.
