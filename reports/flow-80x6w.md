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

## Updated cost-inclusive step distances

The table above is the historical comparison at 521a797. Current code adds 11 bp to each price distance. The target is cost plus 10 bp per step. The initial stop is cost plus the ratio times the step distance, subject to its floor. Settlement deducts trading costs once. A stop at a 31 bp adverse price move therefore realizes a 42 bp loss before any additional slippage. Trailing activation and give-back remain separate settings.

The new run adds TP 1 and uses 2,880 combinations per window. No combination reached PF above one on both halves. Selection used the same development ranking independently, so the two tables may select different parameters.

| TP | Rule | SL | Dev PF | Holdout PF | Stress PF | Closes | Positive hours / active |
|---|---|---:|---:|---:|---:|---:|---:|
|1|dip 5 / 0.5% / 2.5|2.25|0.334|0.344|0.189|1849|128/470|
|2|dip 30 / 0.5% / 2.5|2.5|0.519|0.436|0.323|1311|149/425|
|3|dip 5 / 0.5% / 2.5|2.5|0.609|0.618|0.500|1835|187/467|
|4|reject 2 / 0.5% / 2.5|2.5|0.705|0.763|0.653|1022|189/372|
|5|reject 2 / 0.5% / 2.5|2.5|0.761|0.886|0.777|1021|206/373|
|6|reject 2 / 0.5% / 2.5|2.5|0.823|0.899|0.800|1018|206/371|
