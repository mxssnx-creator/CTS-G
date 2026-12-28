# Kontinuierliche Übernahme in die Folgestufen

In den Last-N-Einstellungen aktiviert `continuous` die erneute Prüfung überlappender Positionen. Neue Standardeinstellungen und das X01-Profil im Repository verwenden sie. Das Minimal-Preset und bestehende Profile ohne diese Option verwenden die Einstiegsprüfung.

Jede qualifizierte Lane erzeugt alle konfigurierten Kindfenster. Eine Null lässt den jeweiligen Block aus. Long/0/0 prüft Long, ein leeres 0/0/0 hätte keine PF-Grundlage und wird ausgelassen. In der Hauptkonfiguration kommt Last 0 für Base, Main und Real hinzu. Das ermöglicht zusätzliche Long/Short/0-Pfade. Das Aktivitätsprofil und Stable-03 behalten ihre festen Fenster.

Eine bereits angelegte Papierposition kann bei einem früheren Abschluss eines anderen Mitglieds desselben Elternpfads nachrücken. Die Prüfung umfasst alle zum jeweiligen Zeitpunkt bekannten abgeschlossenen Ergebnisse. Der früheste gültige Zeitpunkt wird an die nächste Lane weitergegeben. Gemeinsam schließende Positionen können einander nicht mehr für den Übertritt qualifizieren. Die Mitgliedschaft zählt das Ergebnis der übernommenen Position beim Abschluss einmal je Pfad. Eine offene Position erhöht sofort den offenen Bestand, der PF benötigt ihren Abschluss. Die Auswahl im Handel erfolgt je Symbol und Richtung. Die Übernahme eröffnet keine zusätzlichen rückdatierten Börsenpositionen.

## Zyklus am 27. Dezember 2026 um 16:05 UTC

| Stufe | Gültige / erreichte Sets | Erreichte Lanes | Fenster vollständig | Validiert | % aller erreichten Lanes | % vollständiger Fenster | Fenster-PF | Papierabschlüsse im ausgewählten Pfad | Papier-PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base | 359 / 20.004 | 2.980.596 | 2.984 | 634 | 0,021 | 21,25 | 16,403 | 2.082 | 8,620 |
| Main | 80 / 359 | 73.850 | 13.092 | 3.241 | 4,389 | 24,76 | 28,615 | 411 | 8,600 |
| Real | 41 / 80 | 1.128.233 | 25.094 | 7.560 | 0,670 | 30,13 | 86,048 | 176 | 25,635 |
| Exec | 14 / 41 | 670.904 | 15.850 | 4.914 | 0,732 | 31,00 | 2.861,038 | 54 | keine Verluste |

Die Zahl der erreichten Lanes ergibt sich aus den jeweils qualifizierten Eltern und deren Menü. Die Anzahl kann sinken, weil Exec weniger Optionen hat als Real und die Stichproben je Pfad geprüft werden. Der Fenster-PF verwendet dieselben Positionen mehrfach über verwandte Fenster. Bei Exec entfielen auf 33.014 Fensterbelegungen insgesamt nur 0,0104 Verlustanteile. Das erklärt den hohen Quotienten. Die Papierabschlüsse summieren jeweils den ausgewählten Pfad je Set. Auch diese Positionen können über mehrere Sets dasselbe Marktsignal abbilden.

## Eine Stunde mit zehn Symbolen

Zwei Replays ergaben identische Handelsentscheidungen, vier Stop-Abschlüsse mit je −0,52 % und keine Core-Qualifikation. Der frühere Lauf hatte null Ausführungen. Der Versuch verwendete 300 verfügbare gegenüber 2.970 angeforderten Minuten Vorlauf und 120 Minuten pro Stage. Die beiden Änderungen an Lane-Menü und Übernahme wurden zusammen getestet. Für den Langzeitvergleich mit einem späteren Einstiegspreis siehe [Zwölfwochenstudie](open-carry.md).

Der unabhängige Test prüfte alle Pfade eines kleinen Gitters gegen eine chronologische Einzelberechnung. Bei durchgehend gültigen Eltern gab es 4, 28, 196 und 1.372 konfigurierbare Lanes. Die Zuordnungen und Aufnahmezeitpunkte stimmten auch mit Verlusten und überlappenden Positionen überein.

[Minutenwerte](continuous-stages.csv) · [Zyklusdetails](continuous-cycle.json)
