# Offene Positionen und eigene Abschlüsse im X01-Fenstergitter

Der Test verwendet denselben Entscheidungszeitpunkt mit vier verschiedenen Vorlaufmengen. Die [Testdaten](lane-history.csv) sind die ersten 350 nach Abschlusszeit stabil sortierten Short-Papierpositionen von Forschungsstufe 16 des [Zwölfwochentests](open-carry.md), vor der Base-Auswahl. Die letzten 70 wurden als Beispiel mit erreichbaren Exec-Pfaden ausgewählt. Die Positionsnummer entspricht der Zeilenfolge. Gleiche Preise und Zeiten können bei verschiedenen Symbolen vorkommen.

## Vollständiger Vergleich für die letzten 70 Positionen

Die unabhängige Rechnung bildet die Fenster aus dem X01-Menü, wertet Long, Short und Last der Reihe nach aus und prüft offene Positionen erneut nach jedem früheren Abschluss. Die Engine und die Vergleichsrechnung stimmen bei den Zählern und für jeden gültigen Pfad bei Mitgliedern und Eintrittszeiten überein. Alle gültigen Pfade übernahmen eine noch offene und eine genau jetzt eintretende Testposition. Beide schließen später gleichzeitig. Eine dritte, zukünftige Position blieb zum Entscheidungszeitpunkt ausgeschlossen.

| Stufe | Erreicht | Fenster voll | Gültig | Anteil voll → gültig | Mitgliedschaften | Davon später aufgenommen | Verschiedene Positionen | PF der verschiedenen Positionen |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base | 445 | 445 | 60 | 13,48 % | 535 | 338 | 38 | 1,303 |
| Main | 10.620 | 1.901 | 437 | 22,99 % | 1.201 | 857 | 17 | 2,476 |
| Real | 154.261 | 1.737 | 528 | 30,40 % | 855 | 712 | 11 | 3,930 |
| Exec | 46.992 | 433 | 118 | 27,25 % | 166 | 145 | 6 | ohne Verlust |

Jeder gültige Base-Pfad erzeugte 177 Main-Prüfungen, jeder gültige Main-Pfad 353 Real-Prüfungen und jeder gültige Real-Pfad 89 Exec-Prüfungen. Der Rückgang der erreichten Pfade bei Exec folgt aus dem kleineren Menü. Die beiden parallelen Vergleichsprofile wurden getrennt geprüft. Activity erreichte nur Base, Stable03 alle vier Stufen.

## Mehr Vorlauf am gleichen Entscheidungszeitpunkt

Die erweiterte Prüfung zählt mit der Engine für jeden gültigen Exec-Pfad die eigenen abgeschlossenen Papierpositionen. Die unabhängig nachgerechnete Ereignisfolge oben bezieht sich auf die 70er-Stichprobe.

| Vorlauf | Gültig | Ohne eigene Abschlüsse | Gewählter Pfad, Abschlüsse | Maximal | ≥5 | ≥10 | ≥15 | ≥20 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 70 | 118 | 43 | 1 | 6 | 5 | 0 | 0 | 0 |
| 140 | 1.177 | 373 | 0 | 20 | 157 | 23 | 9 | 1 |
| 210 | 2.603 | 836 | 0 | 23 | 386 | 53 | 11 | 3 |
| 350 | 4.130 | 1.375 | 0 | 25 | 670 | 119 | 21 | 3 |

Die Engine bewertet für die Freigabe das Fenster der Elternstufe. Der gewählte Pfad kann deshalb noch keine eigenen Abschlüsse haben. Bei 350 Positionen erreichten drei andere Pfade mindestens 20, mit PF 0,422, 0,175 und 0,258. Die Größe der Stichprobe allein rechtfertigt keine Freigabe. Die Ergebnisse verschiedener Pfade dürfen für diese Schwelle nicht addiert werden.

Geprüft wurde die Stufenlogik mit festem Mindest-PF 1,05, den Stress- und Main-Filtern des jeweiligen Profils und dem gesamten vorgegebenen Vorlauf. Die Mitgliedschaft übernimmt den Papierertrag des Eltern-Sets. Das ist keine Bewertung einer späteren Neueröffnung, kein Nachweis echter Ausführungen und keine Core-Qualifikation. Der Test enthält weder dynamische PF-Anpassung noch eine Live-Verbindung.

Reproduktion mit `python scripts/full_lane_check.py` und `python scripts/lane_support.py`. [Pfaddetails](full-lane-check.json) · [Vorlaufvergleich](lane-support.json)
