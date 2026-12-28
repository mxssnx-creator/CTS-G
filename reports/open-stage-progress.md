# Offene Positionen und kontinuierlicher Stage-Fortschritt

CTS-K-N Stable-03 verarbeitet Main-Positionen direkt in der Real-Auswertung. Stable-16 übernimmt mit `opensForNextStage` bestätigte offene Positionen in die zur Set-ID passende Folgestufe. CTS-G verwendet dafür den bestehenden Last-N-Pfad des jeweiligen Sets. Der Papierscan übergibt offene Positionen mit ihrem Einstiegszeitpunkt, auch bei parallelem Scan und Auto Hold. Das Set veröffentlicht seine Entscheidung nach der eigenen Berechnung innerhalb desselben Replay-Zyklus. In der Set-Übersicht stehen offene Papierpositionen je Stufe und die Anzahl nachgehaltener offener Exec-Positionen beim jeweiligen Set.

- [CTS-K-N Stable-03 Real-Auswertung](https://github.com/mxssnx-creator/CTS-K-N/blob/ed13c6b377c430af810e0c882750d773982f1e2c/lib/trade-engine/stages/real-stage.ts)
- [CTS-K-N Stable-16 Übernahme offener Positionen](https://github.com/mxssnx-creator/CTS-K-N/blob/53c5b7c41bb25b00bec5e41242566932becb8dd3/lib/stage-lane-open-entries.ts)

## Beispiel aus dem Zyklustest

Das Test-Set verwendet Base 10, Main 4, Real 4 und Exec 5. Alle Abschlüsse im Beispiel sind profitabel. Das Nachbar-Set erhält keinerlei Ergebnisse aus diesem Pfad.

| Abgeschlossene Papierpositionen | Offene Position erreicht | Real-Abschlüsse für Exec | Exec bereit |
|---:|---|---:|---|
| 10 | Base | 0 | Nein |
| 14 | Main | 0 | Nein |
| 18 | Real | 0 | Nein |
| 22 | Real | 4 | Nein |
| 23 | Exec | 5 | Ja |

Der Einstieg erhält die Stufen, deren Bedingungen mit den davor geschlossenen Positionen erfüllt waren. Die Ansicht zeigt die offene Position im ausgewählten Pfad. Beim Abschluss ersetzt ihr Ergebnis den offenen Eintrag. Gleiche Zeitstempel sind kein früherer Abschluss. Die offenen Positionszahlen stehen separat vom PF, der geschlossene Ergebnisse benötigt. Real-PF über 1 und mindestens 20 ausgeführte Abschlüsse pro Set nach Exec End bleiben die Kriterien für die jeweilige Bewertung. Die Engine verarbeitet Papierpositionen, sobald der Marktdatenzyklus und ihre Set-Berechnung vorliegen.

## Verluststunden und neue Signalquellen

Auf 32 BingX-Symbolen über zwölf Wochen wurden VWAP-Rückeroberung, Geldfluss-Divergenz, Rücksetzer bei starkem Trend, Nachzügler gegenüber dem Markt und Ausbrüche mit Volumendruck geprüft. Pro Strategie und Ziel gab es 60 Kombinationen aus Quelle, Fenster, Richtung, Haltedauer und SL-Verhältnis. Der Test verwendet den nächsten Minuten-Open nach dem Signal. Eine Verluststunde setzt einen bis dahin bereits realisierten Nettoverlust der jeweiligen Elternstrategie voraus. Eine Vergleichsposition pro Strategie und Variante kann gleichzeitig offen sein.

Die Auswahl erfolgte getrennt für Axis+Block und Relate, für Forschungsstufen 1–32 mit Bruttozielen 0,2–3,3 %, sowie über drei Abschnitte von je 14 Tagen. Nur Relate-Stufe 8 mit Bruttoziel 0,9 % bestand in allen drei Trainingsabschnitten mit mindestens 20 Abschlüssen und PF über 1 bei 5 bp Zusatzkosten. Die Short-Geldfluss-Divergenz mit 32-Minuten-Fenster, 60 Minuten Haltedauer und SL-Faktor 1 erzielte in den späteren sechs Wochen 371 Abschlüsse, PF 0,833 und PF 0,718 unter Kostenstress. Die Auswahl brachte 147 positive und 164 negative Stunden innerhalb der Vergleichspositionen. Für keine Stufe ergab sich eine neue Standardeinstellung.

[Ergebnisse je Strategie und TP-Stufe](loss-sources.json) · Reproduktion mit `python scripts/loss_sources.py MINUTES EARLIER LATER`.

Der einstündige Replay auf zehn Symbolen und 20.004 Sets stimmte mit dem Kontrolllauf bei Einstiegsversuchen, Trades und Core überein. Alle 60 Engine-Abgleiche für Freigabe und Rangfolge bestanden. Beide Läufe hatten null simulierte Ausführungen und nur 300 Minuten Vorlauf. Die Tests für den Eintritt in Exec verwenden deshalb zusätzlich kontrollierte Folgen mit bekannten Abschlüssen.
