# TP1–4 research replay

Run `node run-micro-panel.mjs /path/to/bitget_data > micro-panel.csv` in this directory. Use the 20 symbols listed in the runner from [the archived public dataset](https://github.com/aleylien/OLDbacktester/tree/1e97512b01c48b00b792ffd0b89ce56ccf9c4e8b/assets_data/bitget_data). No account connection. Data are third-party Bitget-labelled OHLCV, not verified BingX executions.

Each symbol has 8640 consecutive five-minute bars. First 14 days for training, last 16 for evaluation, split on 10 May 2025 at 14:40 assuming UTC timestamps. Warm up each segment separately. The same evaluation interval was inspected during development. A new forward sample is needed before deployment.

Signals use the previous completed candles, evaluated every third bar. Flow, force and VWAP variants use price/volume features related to [these indicators](https://github.com/bukosabino/ta/blob/master/ta/volume.py). Failed breaks test rejection of the previous 20-bar range. No overlap within one symbol and profile. Ignore entries without room for the full horizon. Stop takes precedence on ambiguous bars. Round trip cost 0.10%, stress 0.15%. No funding, queue or market impact model.

| TP step | gross TP | tested SL | SL/TP |
|---|---|---|---|
|1|0.20%|0.10–1.00%|0.5–5|
|2|0.30%|0.15–1.50%|0.5–5|
|3|0.40%|0.20–1.60%|0.5–4|
|4|0.50%|0.25–2.00%|0.5–4|

These are research bounds. No live defaults changed.

- Screen selects among 576 settings per direction, signal and TP. Holds 15/30/60/120 minutes, SL ratios 1/1.5/2, trailing sample sizes off/6/12/24, skip 0/1/3 opportunities after wins or 0/1/3/5 after losses. Screen stages are cumulative tests on raw history. Zero N bypasses PF gates.
- Local retains the selected hold and pauses and refits stop and Base N (4/8/16) at each floor. Main, Real and Final use 4/4/6 completed parent examples at floors 1/1.05/1.10. Final uses stressed returns.
- Pooled uses the local bracket with Base N 12/24/48 and 12/8/12 downstream samples across symbols. Each direction and configuration is separate. Only completed outcomes update the parent histories. Skips remain symbol specific. These experimental cascades are separate from StageBook.
- Sizing comparisons use axisNet, blockNet3, axisBlockNet3 and terminal Relate individually on Final admissions by symbol. Small histories can leave all factors at one.

Positive and negative hours group by closing bar. Net and realized drawdown use a fixed unit per entry. PF is blank without losses. Rows overlap and cannot be summed as portfolio orders. No configuration passed both train and evaluation stress checks with adequate activity. No promotion.
