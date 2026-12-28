# TP 30 Short: eingefrorene Symbolauswahl

Die Auswahl wurde nach den April–September-Ergebnissen von TP 30 Short sortiert. Pro Symbol waren mindestens 20 historische Abschlüsse erforderlich. Die Rangfolge blieb für beide späteren Quartale eingefroren. Für jedes Quartal wurden die ausgewählten Signale auf höchstens vier gleichzeitige Positionen und höchstens eine Position je Symbol begrenzt. PF basiert auf den Nettoergebnissen nach 10 bp Gesamtkosten. Stress-PF zieht weitere 5 bp ab.

| Auswahl | Oktober–Dezember: Symbole / Orders / PF / Stress-PF / Netto / h+ / h− | Januar–März: Symbole / Orders / PF / Stress-PF / Netto / h+ / h− |
|---|---|---|
| all | 27 / 285 / 1.1495 / 1.0371 / 19.3034 / 65 / 69 | 27 / 256 / 0.7306 / 0.6445 / -32.2563 / 62 / 73 |
| top3 | 3 / 42 / 1.5850 / 1.4454 / 10.2534 / 27 / 15 | 3 / 41 / 0.9888 / 0.8646 / -0.1733 / 21 / 18 |
| top5 | 5 / 68 / 1.2614 / 1.1295 / 7.1163 / 31 / 27 | 5 / 59 / 0.7527 / 0.6593 / -6.4031 / 25 / 27 |
| top8 | 8 / 95 / 1.4472 / 1.3150 / 18.2846 / 37 / 36 | 8 / 98 / 0.8196 / 0.7235 / -7.9477 / 37 / 38 |
| top12 | 12 / 204 / 1.1490 / 1.0537 / 16.3530 / 59 / 64 | 12 / 170 / 0.8170 / 0.7284 / -15.0467 / 45 / 59 |
| top16 | 16 / 241 / 1.2606 / 1.1489 / 30.0830 / 63 / 64 | 16 / 220 / 0.7939 / 0.7051 / -21.4847 / 53 / 68 |
| top20 | 20 / 272 / 1.2403 / 1.1211 / 29.0091 / 63 / 67 | 20 / 229 / 0.7768 / 0.6876 / -23.7489 / 53 / 66 |
| trainPF>1 | 6 / 84 / 1.4291 / 1.2755 / 13.1424 / 36 / 33 | 6 / 75 / 0.7024 / 0.6149 / -10.1795 / 29 / 33 |
| trainPF>1.05 | 4 / 50 / 1.6548 / 1.4986 / 12.3160 / 31 / 16 | 4 / 47 / 0.6832 / 0.6059 / -7.6647 / 23 / 21 |

## Rangfolge aus April–September

| Rang | Symbol | Abschlüsse | PF | Stress-PF |
|---:|---|---:|---:|---:|
| 1 | STRK | 38 | 1.0706 | 0.9539 |
| 2 | ARB | 23 | 1.0669 | 0.9753 |
| 3 | WLD | 35 | 1.0638 | 0.9304 |
| 4 | INJ | 38 | 1.0546 | 0.9358 |
| 5 | ENA | 65 | 1.0465 | 0.9611 |
| 6 | WIF | 67 | 1.0130 | 0.8902 |
| 7 | UNI | 34 | 0.9991 | 0.8220 |
| 8 | 1000PEPE | 31 | 0.8344 | 0.7464 |
| 9 | XRP | 25 | 0.7802 | 0.6966 |
| 10 | ZEC | 102 | 0.7176 | 0.6341 |
| 11 | BCH | 59 | 0.5894 | 0.5021 |
| 12 | SUI | 30 | 0.5731 | 0.5065 |
| 13 | OP | 34 | 0.5564 | 0.4891 |
| 14 | 1000BONK | 59 | 0.5401 | 0.4939 |
| 15 | TAO | 38 | 0.5320 | 0.4756 |
| 16 | AAVE | 28 | 0.5272 | 0.4687 |
| 17 | BTC | 70 | 0.4872 | 0.3553 |
| 18 | LTC | 22 | 0.3268 | 0.2765 |
| 19 | BNB | 70 | 0.3106 | 0.2536 |
| 20 | SOL | 24 | 0.2075 | 0.1755 |

Top 20 und Top 24 sind identisch: Nur 20 der 27 Symbole erreichten die Mindestzahl von 20 Trainingsabschlüssen. Die PF-Schwelle über 1,05 wählte STRK, ARB, WLD und INJ. Diese vier brachten im Oktober–Dezember PF 1,6548 aus 50 Orders, fielen aber im Januar–März auf 0,6832 aus 47 Orders.

Die Top-16-Auswahl sah im ersten späteren Quartal gut aus und brach im nächsten Quartal ein: PF 1,2606 auf 0,7939, Stress-PF 1,1489 auf 0,7051. Das Auswahlverfahren ist daher nicht als Standard oder zusätzlich aktivierter Lane freigegeben. Der gesamte TP-30-Short-Portfoliovergleich ohne Symbolfilter fiel im Januar–März ebenfalls auf PF 0,7306.

Die gemessenen Stunden umfassen das ganze 84-Tage-Fenster. Null Stunden mit ausgeführtem Abschluss bleiben leer. Auch die besten Auswahlgruppen ließen mehr als 1.800 Stunden ohne Abschluss; ein PF über 1 in einem Quartal garantiert keine positiven Stunden.

[Quartalsauswertung und Stage-Bericht](age-holdout-series.md) · [TP-Ergebnisse je Stufe](isolated-tp.md) · [Trainings- und Testwerte als JSON](tp30-symbol-screen.json) · [Eingefrorene Januar-Prüfung als JSON](tp30-symbol-validation-jan-mar.json)
