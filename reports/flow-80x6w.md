# Volume and close location on 80 BingX markets

The two 504-hour windows start on 15 November and 6 December 2026 at 17:00 UTC. Three days of prior minute bars precede development. Input SHA-256 is 16ce3a6794c2f7911a0cc278ffb2904b85af133f14ad24dabe4baadecd285570.

Run `python3 scripts/flow_sweep.py ARCHIVE OUTPUT_DIRECTORY`. The two JSON files contain all 2,400 combinations per window. The 48 rules combine continuation, rejection and trend pullbacks with moves over 2/5/15/30 minutes, move thresholds of 0.2/0.5% and volume multiples of 1.2/2.5 against the prior 30 minutes. Each uses ten nominal SL multiples (0.25 to 2.5) subject to the stop floor. Some tight stops coincide. The modeled round trip costs 11 bp plus 4 bp in stress. Separate long and short slots use completed minute closes, stop first on ambiguous candles, and reset at the split. TP 1 earns only 10 bp gross. These independent screens exclude stage qualification and live execution. Minute candles cannot resolve intraminute paths.

The highest development admission score per step gives the following holdout results. Each hour counts by settlement. Open trades are excluded from realized PF.

| TP | Rule | SL | Dev PF | Holdout PF | Stress PF | Closes | Positive hours / active |
|---|---|---:|---:|---:|---:|---:|---:|
|2|dip 15 / 0.5% / 2.5|2.5|0.320|0.290|0.149|2556|128/489|
|3|dip 5 / 0.5% / 2.5|2.5|0.513|0.531|0.393|1838|186/468|
|4|dip 5 / 0.5% / 2.5|2.5|0.621|0.645|0.527|1831|207/470|
|5|reject 2 / 0.5% / 2.5|2.25|0.690|0.766|0.654|1021|197/374|
|6|reject 2 / 0.5% / 2.5|2.5|0.769|0.867|0.760|1021|209/372|

Zero combinations cleared PF 1 in both periods. None are recommended for Top. Existing coordination settings are unchanged. The separate 874-source study is still in progress.
