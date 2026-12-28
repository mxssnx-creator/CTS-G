# Stable-23 · Stufen, PF und Volumen

Alle Werte stammen aus Offline-Tests. Jede Strategie ist ein eigenes Szenario. Die Daten belegen keine dauerhafte Profitabilität.

## Stufen und Lanes

Die unabhängige Neuberechnung von `scripts/full_lane_check.py` reproduzierte [die gespeicherten Werte](full-lane-check.json) aller drei Profile exakt. Die 70 vorab ausgewählten Papierpositionen aus der Short-Testreihe haben eine feste PF-Schwelle von 1,05. Die Zähler beziehen sich auf einen Entscheidungszeitpunkt. Die PF-Spalte zählt dieselbe Position pro Stufe nur einmal.

| Stufe | Geprüfte Lanes | Voll | Gültig | Gültig von voll | Positionen | PF |
|---|---:|---:|---:|---:|---:|---:|
| Base |445|445|60|13,48 %|38|1,303|
| Main |10 620|1 901|437|22,99 %|17|2,476|
| Real |154 261|1 737|528|30,40 %|11|3,930|
| Exec |46 992|433|118|27,25 %|6|kein Verlust|

Primary und Stable03 übernahmen zwei offene Testpositionen durch alle Stufen. Activity bestand nur Base. Kein Primary-Exec-Pfad hatte 20 eigene Abschlüsse. Die 118 gültigen Lanes liefern daher keine 118 Orders. [Auswertung und Einschränkungen](full-lane-check.md).

## TP1 auf 80 Symbolen

Die fokussierte RSI-Variante aus [dem Testplan](tp1-23-roster.json) nutzt ein 15-Minuten-Signal, Minutenkurse, 15 Minuten Haltelimit und 0,11 % Kosten. Zwei Zeiträume à 504 Stunden nach drei Tagen Vorlauf. Die Stufen enthalten Papierabschlüsse bei gültigem Eintritt. DD in additiven Prozentpunkten. Die Entwicklungsphase lief mit der früheren Rangprüfung, die zweite Phase mit vollständiger Pfadauswahl.

| Zeitraum | Stufe | Abschlüsse | PF | DD | Stunden +/− |
|---|---|---:|---:|---:|---:|
| Entwicklung | Base |281|0,384|24,505|19/36|
| Entwicklung | Main |66|0,532|4,344|3/8|
| Entwicklung | Real |5|0,469|0,640|1/1|
| Vergleich | Base |59|0,200|9,400|8/19|
| Vergleich | Main |3|0|0,960|0/1|
| Vergleich | Real |0|–|0|0/0|
| Beide jeweils | Exec und Executed |0|–|0|0/0|

Keine Top-Freigabe. Die großen Läufe für die gesamte Konfigurationsmenge sind separate Jobs.

## Einstellungen und Vergleich

* **Static Minimal PF Ratio** bestimmt den TP-Grundwert vor Grenzen und individuellen Vorgaben. 1 bis 10 in 0,2-Schritten, Standard 3. Formel `1 + TP in Prozent × Ratio / 10`. Für TP1, 2 und 5 sind das 1,03, 1,06 und 1,15. Bei x01 begrenzt 1,27 die statische Schwelle. Der separate Micro-Wert 1,01 hat beim manuellen Rückfall Vorrang. Minimal und Short verwenden ohne Set-Evidenz 1,24 und 1,27 (1,42 vor Begrenzung). Ein eigener gelernter PF kann diese Werte ersetzen.
* **Auto minimal PF Ratio** gewichtet den zugelassenen Orderanteil mit Exponent `1 − Ratio / 10`. Standard 4 ergibt 0,6. Der [Vergleich aller zehn Werte](pf23.json) bei statischer Ratio 3 liefert keinen profitablen Standard für alle drei TP-Stufen. Bei 4 lagen die PF für TP1, 4 und 12 bei 0,377, 0,612 und 0,694.
* **Relate Auto loss** lässt sich als eigene Policy anlegen. Nur qualifizierte Core-Lanes erhalten einen Zuschlag. Separate Historie je Set, Exec-Lane, Symbol, Seite und TP. Vorgabe 200 Abschlüsse, höchstens fünf Verluste hintereinander, mindestens 20 frühere Einstiege nach Verlusten, PF mindestens 1,10 in beiden Fenstern. Active überspringt die ersten K Verluststufen. Der Zuschlag je Stufe beträgt das Basisvolumen mal Ratio mal min(1, TP/(2 × SL)) mal (1 − 1/PF der Folgepositionen). Bei ausschließlich positiven Folgeergebnissen beträgt der letzte Faktor 1. Deckel der Vorlage 2×. [Die Probe](relate23.json) mit 200 und 400 Abschlüssen und Skip 0, 1, 2 ergab keine robuste Verbesserung. Die Vorlage bleibt deaktiviert.
* Die beiden Diagnosen verwenden 80 Minutenreihen, Richtung aus 30 Minuten Momentum, Einstieg am Folge-Open, 29 Minuten Haltedauer, bei Gleichzeitigkeit SL zuerst, 0,11 % Kosten und 21 Tage Auswertung nach 21 Tagen Vorlauf. Die 80 640 Testpositionen je TP sind keine Core-Orders. Reproduktion mit `scripts/pf_ratio_check.py` und `scripts/relate_loss_check.py` jeweils mit dem 45-Tage-ZIP als Argument.
* **Axis** verwendet 1,20× nach einem oder zwei Verlusten, wenn der Core qualifiziert ist und der PF der letzten 20 Abschlüsse über 1,20 liegt. Ab drei Verlusten sinkt der Faktor bei qualifiziertem Core auf 0,50. Bei fehlender Qualifikation gilt 1. Die Einstellung 1 deaktiviert die Anpassung. [Sieben Faktoren](axis23.json) auf zwei 504-Stunden-Abschnitten der älteren Simulation. Symbol, Profil und TP ersetzen in dieser Diagnose die fehlende Exec-Kennung. Späterer Abschnitt Axis PF 1,1455 → 1,1475, DD 26,9706 → 26,5017, 169/131 Stunden. Axis+Block PF 1,1267 → 1,1303, DD 34,8088 → 33,7039, 169/131 → 170/130 Stunden. Früherer Abschnitt unverändert mit PF unter 1. Nur ein Zuschlag bei Axis+Block und keiner bei Axis allein. 1,20 ist eine begrenzte Vorgabe ohne belastbaren Optimalitätsnachweis.
* **Forced** priorisiert verfügbare Kontrakte innerhalb des dynamischen Limits nach offenen Positionen. XRP, BCH, SOL und ZEC sind vorgegeben. AAVE, BTW, SKYAI und INJ erzielten in den zwei 6-Wochen-Archiven jeweils mit Axis+Block oder Relate einen PF über 1 in beiden Abschnitten. Für SUI, DOGE, ETH und WLD galt dies nur im späteren und im kombinierten Zeitraum. Auswahl auf diesen Daten, keine unabhängige Validierung. Die Liste erteilt keine Orderfreigabe.
