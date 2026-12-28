# Erneute Prüfung offener Papierpositionen

Der vorherige Patch zeigt den Fortschritt zum Einstieg auf dem ausgewählten Pfad. Diese Offline-Studie prüft, ob zunächst abgelehnte Positionen bei späterer Freigabe noch aufgenommen werden sollten. Die Aufnahme erfolgt frühestens beim nächsten Minuten-Open mit genügend vor diesem Zeitpunkt abgerechneten Ergebnissen. Die neu zugelassene Stufe erhält den Ertrag vom Aufnahmezeitpunkt bis zum Ausstieg des Eltern-Sets abzüglich 10 bp Kosten. Eine frühere Kursbewegung trägt keinen Gewinn zur neu aufgenommenen Stufe bei. Die Position behält den ursprünglichen Ausstiegszeitpunkt und das ursprüngliche Kursziel. Kurz vor dem Ausstieg kann dadurch sehr wenig Reststrecke bis zum Ziel verbleiben.

Die Vergleichsrechnung nutzt 32 BingX-Symbole, zwei bereits untersuchte Zeiträume von je 42 Tagen und die geschlossenen Minutenkerzen vor jedem Signal. Ein relativer Kursausschlag von mindestens 0,6 Prozentpunkten über 20 Minuten gegenüber dem Marktmedian und mindestens doppeltes Volumen gegenüber dem Mittel der vorangegangenen 60 Minuten lösen ein Gegensignal aus. Je Richtung und Forschungsstufe 1–32 gilt ein Bruttoziel von 0,2–3,3 %, ein gleich großer Stop und maximal 60 Minuten Haltedauer. Überschneidungen innerhalb eines Sets und Symbols sind ausgeschlossen. Das Ende jedes Zeitraums hat einen Vorlauf von 60 Minuten ohne neue Einstiege. Die zweite Periode übernimmt die abgeschlossene Historie aus der ersten.

Für das Aktivitätsprofil mit 0,5 bp Stress und 4+4 gilt in dieser Studie ein festes PF-Minimum von 1,05 bei sieben Tagen Historie. Main braucht für die Zusatzprüfung acht frühere Base-Abschlüsse. Der frühestmögliche Exec-Einstieg bei aufeinanderfolgenden profitablen Einzelpositionen liegt dadurch nach 10 + 8 + 4 + 5 = 27 Abschlüssen. Die Engine-Funktion für die Prüfung der Last-N-Fenster wird an jedem relevanten Minutenzeitpunkt aufgerufen. Die Studie verwendet feste Fenster und simulierte Ausstiege. Sie enthält keine Live-Fills oder Core-Freigaben.

| Zweite Periode | Abschlüsse | Davon später aufgenommen | Positive / negative Stunden | PF | Max. Drawdown |
|---|---:|---:|---:|---:|---:|
| Beim Einstieg prüfen | 1.424 | 0 | 198 / 268 | 0,858 | 128,44 |
| Vor Exec erneut prüfen | 1.679 | 368 | 203 / 292 | 0,845 | 165,04 |
| Vor jeder Stufe erneut prüfen | 2.939 | 1.463 | 291 / 386 | 0,892 | 175,73 |

Die Portfolioauswahl begrenzt auf vier parallele Positionen und eine je Symbol. Bei gleicher Uhrzeit entscheidet eine feste Reihenfolge nach Symbol, Ziel und Richtung. Der Drawdown ist in Prozentpunkten eines konstanten Referenznominals angegeben. Die Einzelzeilen je Ziel sind eigenständige Vergleichsläufe.

Die einzige Einzelvariante mit mindestens 20 Abschlüssen und PF über 1 nach 5 bp Zusatzkosten in beiden Perioden war Short auf Forschungsstufe 16 (brutto 1,7 %) mit Prüfung beim Einstieg. Der PF nach Zusatzkosten lag bei 1,062 und 1,010. Diese Auswahl erfolgte nach Sichtung beider Perioden.

[Ergebnisse je Ziel und Portfolio](open-carry.csv) · Reproduktion mit `python scripts/open_carry_study.py MINUTES` auf dem 84-Tage-Datensatz.

Zusätzlich wurden je Variante nur Ziele mit mindestens 20 Abschlüssen und PF über 1 nach Zusatzkosten im ersten Zeitraum ausgewählt. Im zweiten Zeitraum erreichte dieses Portfolio bei Prüfung zum Einstieg PF 0,909, bei erneuter Exec-Prüfung 0,879 und bei erneuter Prüfung aller Stufen 0,921. Die Studienvarianten blieben unter der Gewinnschwelle. Die Stufen-Engine bildet dagegen die Mitgliedschaft einer bereits eröffneten Papierposition mit ihrem ursprünglichen Ergebnis ab. Der Vergleich mit neuem Einstiegspreis isoliert, was bei einer tatsächlichen späteren Neueröffnung verdient worden wäre.
