# Stable-23 · Block, Relate und Stage-Auswertung

Die Auswertung verwendet vorhandene simulierte Abschlüsse. Die Reihenfolge und die Ausstiege bleiben fest. Der Test variiert nur das Volumen. Die Strategien sind eigenständige Szenarien und dürfen nicht als zusätzliche Orders zusammengerechnet werden.

Je Strategie wurden 144 Kombinationen aus N = 20, 40, 80, 120, Reduktion ×0,5/0,75/1, Erhöhung ×1/1,05/1,1/1,2 und Verlustserie 0/1/2 getestet. Die Auswahl erfolgt im früheren Zeitraum. Bewertet werden die späteren Abschlüsse. Die Historie enthält nur vor Einstieg geschlossene Ergebnisse desselben Profils und TP-Schritts. Die CSV-Dateien haben keine Exec-Lane-ID. Diese Diagnose kann daher keine Core-Freigabe erteilen.

Axis+Block und Relate haben je sechs Wochen für Auswahl und Vergleich. Bei den übrigen Strategien wurden die letzten sechs Wochen halbiert. Über die Teilungsgrenze offene Orders sind bei dieser Halbierung ausgeschlossen. DD ist der maximale Rückgang in additiven Prozentpunkten eines Referenzvolumens, nach Abschlussminute. Stress zieht fünf Basispunkte je Volumeneinheit ab.

| Strategie | Stunden | Orders | PF vorher → nachher | DD vorher → nachher | + Stunden | − Stunden | Stress-PF danach |
|---|---:|---:|---:|---:|---:|---:|---:|
|Axis|504|534|1.1455 → 1.2298|26.9706 → 15.19|169 → 169|131 → 131|1.1103|
|Axis+Block|1008|1132|0.9928 → 1.0111|102.839 → 71.4482|313 → 314|246 → 245|0.9195|
|Base|504|681|1.0824 → 1.0775|18.9642 → 19.1769|181 → 182|157 → 156|0.9727|
|Block|504|681|1.0355 → 1.0312|28.9032 → 30.0685|181 → 182|157 → 156|0.9302|
|DCA|504|681|1.0859 → 1.0836|19.2231 → 19.4107|181 → 182|157 → 156|0.9777|
|DVA|504|681|1.064 → 1.0585|20.4036 → 21.6934|186 → 184|152 → 154|0.9552|
|Relate|1008|1371|1.019 → 0.9799|80.6926 → 81.9195|346 → 346|288 → 288|0.8901|

Kein Gewinner erfüllte in beiden Zeiträumen zugleich die Kriterien für PF, Stress-PF, Stunden, Nettoertrag und Drawdown. Die getesteten Größenänderungen bleiben im Offline-Vergleich.

## Auswertung der Stufen

Mit `--step-settlements` berichtet trade_sim die bei Einstieg bestandenen Stufen Base, Main, Real und Exec je TP-Schritt. Jede abgeschlossene Set-Beobachtung zählt je bestandener Stufe einmal, auch wenn mehrere Fenster gleichzeitig bestehen. Trailing wird nach Aktivierungsstufe gruppiert. Die vier Papiergruppen können dieselbe Position enthalten. Nur executed zählt ausgewählte Simulationstrades. Der Drawdown verwendet realisierte Minutensalden. Eine Nullstunde bleibt neutral.

Für die Einzelprüfung in core_by_lane müssen mindestens 20 Abschlüsse derselben Set-ID, Exec-Lane, Richtung und desselben Symbols den Core-PF 1,05 erreichen. Zusätzlich verlangt passedBoth mindestens 20 Post-Real-Beobachtungen mit PF über 1 je Set. Eine Freigabe auf einem Zeitraum allein aktiviert keinen Standard.

## Block und Relate

Jeder Zähler wartet auf alle Abschlüsse seines gefüllten Blocks. Andere Zähler und Symbole laufen parallel. active hält die ersten N Defizitblöcke auf Basisvolumen. Set und Overall behalten die Symbol-, Set-, Lane- und Richtungsgrenzen. Nur der anteilige tatsächlich zugelassene Zuschlag zählt zur Erholung. Der Rücksprung erfolgt erst bei positivem Saldo. Die neue Berechnungskennung trennt frühere Blockhistorien von der neuen Volumenzuordnung. Bei Relate mit Verlustauslöser begrenzt maxLossRun zusätzlich die laufende Verlustserie.

Reproduktion mit `python3 scripts/recovery23.py /workspace/earlier /workspace/study reports/recovery23.json`.

## Parallelität und Symbolgrenzen

N1 nimmt A auf, N2 nimmt A und B auf, N3 nimmt A, B und C auf. Schließt B zuerst, bleibt N2 bis zum Abschluss von A belegt. Danach können N1 und N2 mit D neu beginnen, während N3 auf C wartet. Andere Symbole führen diese Abfolge unabhängig aus. Der Test umfasst alle acht Relationen und N1 bis N6. Alte, symbolübergreifende Statistiken bleiben archiviert. Neue Auswertungen beginnen für die betroffenen Schlüssel mit leerer Historie.

## Separater Ticktest

`python3 scripts/tick_stress.py /workspace/stress22/ticks > reports/tick23.json` verwendet 17 281 eindeutige Trades von zehn Symbolen aus einem kurzen Zeitraum außerhalb des sechswöchigen Minutenarchivs. Die 240 Varianten prüfen TP1–4, fünf SL-Verhältnisse, sechs Intervalle und beide Signalrichtungen. Bei 10 s, TP1, SL-Verhältnis 1,5 und 0,11 % Kosten erreichte die direkte Variante PF 0,2432 aus 41 Abschlüssen mit 3,372 Prozentpunkten maximalem Drawdown. Die Umkehrvariante erreichte PF 0,0411 aus 38 Abschlüssen. Diese Stichprobe erlaubt keine Core-Freigabe.
