# Entry-Room/Risk-Filter: vier Quartale

Je Quartal wurden die ersten 42 Tage zur Auswahl und die folgenden 42 Tage als Holdout verwendet. Es wurden 256 Schwellenkombinationen zu verbleibendem Zielraum, Ziel/Stop-Verhältnis und maximalem Aufnahmealter durchsucht. Kandidaten werden anhand der bereits bekannten Entry-Geometrie gefiltert; abgeschlossene Sim-Ergebnisse dienen nur für vorherige Stichproben. Jedes Ergebnis ist ein separates Papierportfolio mit vier offenen Positionen und einer je Symbol.

| Quartal | Auswahl: Mindest-Raum / Mindest-RR / max. Alter | Orders Basis → Auswahl | PF Basis → Auswahl | Stress-PF Basis → Auswahl | Stunden + / − Basis → Auswahl | Netto Basis → Auswahl | DD Basis → Auswahl | Auswahl bestand Train + Holdout? |
|---|---|---:|---|---|---|---|---|---|
| April–Juni | 15 bp / 0 / 60 min | 1635 → 1626 | 0,7224 → 0,7260 | 0,6162 → 0,6198 | 203 / 276 → 205 / 274 | -168,59 → -166,24 | 177,19 → 174,22 | Nein |
| Juli–September | 50 bp / 0,5 / 60 min | 861 → 790 | 0,8406 → 0,8874 | 0,7170 → 0,7614 | 143 / 182 → 148 / 168 | -47,21 → -30,88 | 61,11 → 47,84 | Ja |
| Oktober–Dezember | 10 bp / 0 / 60 min | 1058 → 1053 | 0,8195 → 0,8213 | 0,7190 → 0,7208 | 155 / 198 → 155 / 198 | -80,96 → -80,04 | 104,00 → 104,00 | Ja |
| Januar–März | 10 bp / 0 / 60 min | 974 → 974 | 0,7618 → 0,7618 | 0,6557 → 0,6557 | 173 / 210 → 173 / 210 | -90,09 → -90,09 | 99,59 → 99,59 | Nein |

## Ergebnis

Nur Juli–September und Oktober–Dezember bestanden die kombinierte Trainings- und Holdout-Prüfung. Beide blieben mit PF 0,8874 beziehungsweise 0,8213 negativ; ihre Stress-PFs lagen bei 0,7614 und 0,7208. Im April–Juni verbesserte die angezeigte Regel das Holdout geringfügig, hatte aber die Trainingsauswahl nicht bestanden. Im Januar–März wurde praktisch keine Position entfernt.

Keine der für ein Holdout ausgewählten Regeln erreichte PF 1 oder Stress-PF 1. Die ausgewählten Schwellen wechselten zwischen Quartalen, und die Anzahl der Positionen sank dort, wo die Filter tatsächlich griffen. Kein Kandidat wird aktiviert.

Es handelt sich um Papierpositionen aus 1-Minuten-Bars und nicht um echte BingX-Fills. Der Test zeigt keinen verlässlichen Weg zu positiven Stunden oder mehr Orders.

## Reproduktion

Ein Quartalslauf lässt sich mit `PYTHONPATH=scripts python scripts/remaining_target.py ../stress22/<panel>` reproduzieren. Alle getesteten Parameter, Trainingswerte und wöchentlichen Resultate liegen im [JSON-Bericht](remaining-target-four-quarter.json).

[Rollierender TP-Ranking-Test](rolling-target-four-quarter.md) · [TP-Ergebnisse je Stufe](isolated-tp.md) · [Quartals- und Stage-Audit](age-holdout-series.md) · [Code und Tests](../scripts/remaining_target.py)
