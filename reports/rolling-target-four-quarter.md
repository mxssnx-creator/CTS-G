# Rollierende TP-Auswahl: vier Quartale

Je 84-Tage-Quartal dienen die ersten 42 Tage zur Auswahl und die folgenden 42 Tage als strikt spätere Prüfung. Die Daten sind 1-Minuten-Bars von 27 Binance-USD-Märkten. Das Ranking nutzt nur vorher abgeschlossene Papierpositionen und wählt unter gleichzeitig gültigen Signalen. Pro Variante gelten höchstens vier offene Positionen und eine je Symbol. Kosten sind in den simulierten Nettoergebnissen enthalten; der Stress-PF zieht weitere 5 bp je Exposure-Einheit ab.

## Auswahl mit mindestens 20 vorherigen Ergebnissen

| Quartal | Auswahlregel | Im Training qualifiziert | Orders Basis → Auswahl | PF Basis → Auswahl | Stress-PF Basis → Auswahl | Stunden + / − Basis → Auswahl | Netto Basis → Auswahl | Max. DD Basis → Auswahl |
|---|---|---:|---:|---|---|---|---:|---:|
| April–Juni | sofort/verzögert, N=30, Gewinnrate (niedriger zuerst) | 10 / 90 | 1635 → 1506 | 0,7224 → 0,7415 | 0,6162 → 0,6390 | 203 / 276 → 208 / 271 | -168,59 → -151,38 | 177,19 → 158,13 |
| Juli–September | sofort/verzögert, N=50, Gewinnrate (niedriger zuerst) | 18 / 90 | 861 → 828 | 0,8406 → 0,8152 | 0,7170 → 0,6997 | 143 / 182 → 150 / 180 | -47,21 → -55,69 | 61,11 → 66,01 |
| Oktober–Dezember | sofort/verzögert, N=30, normierter Netto-Score (niedriger zuerst) | 20 / 90 | 1058 → 1010 | 0,8195 → 0,8436 | 0,7190 → 0,7461 | 155 / 198 → 158 / 190 | -80,96 → -70,19 | 104,00 → 97,24 |
| Januar–März | je Symbol, N=20, PF (niedriger zuerst) | 10 / 90 | 974 → 965 | 0,7618 → 0,7743 | 0,6557 → 0,6669 | 173 / 210 → 174 / 206 | -90,09 → -84,06 | 99,59 → 93,56 |

## Ergebnis

Drei der vier strengeren, N≥20-Auswahlen verbesserten den Test-PF und senkten Verluststunden. Die Juli–September-Auswahl senkte Verluststunden nur um zwei, während PF, Netto und Drawdown schlechter wurden. Kein Test-Quartal erreichte PF 1 oder Stress-PF 1. Die ausgewählten Regeln wechselten zwischen Quartalen, daher gibt es keine stabile allgemeine Einstellung zur Aktivierung.

Ohne die N≥20-Beschränkung verbesserte der adaptive Suchlauf in allen vier Haltefenstern PF und Stunden, reduzierte aber auch die Zahl der Orders von insgesamt 4.528 auf 4.296. Die gefundenen Regeln wechselten dabei von einem hohen Netto-Score auf einen niedrigen Netto-Score und später auf niedrigen PF. Das Suchergebnis ist damit instabil und nicht für zusätzliche Standard-Lanes qualifiziert.

Die Anpassung verarbeitet vorhandene Papierkandidaten; sie erzeugt keine neuen Einstiege und belegt keine echten BingX-Fills. Diese Auswahl erreicht keine positiven Stunden als Garantie und lässt je Haltefenster 529 bis 683 Stunden ohne Abschluss. Keine Konfiguration wurde aktiviert.

## Reproduktion

Jeder einzelne Quartalslauf lässt sich mit `PYTHONPATH=scripts python scripts/rolling_target.py ../stress22/<panel>` reproduzieren. Die vier Panel-Ergebnisse und wöchentlichen Kennzahlen sind im [JSON-Bericht](rolling-target-four-quarter.json) gespeichert.

[TP-Ergebnisse je Stufe](isolated-tp.md) · [Quartals- und Stage-Audit](age-holdout-series.md) · [Code und Tests für die rollierende Auswahl](../scripts/rolling_target.py)
