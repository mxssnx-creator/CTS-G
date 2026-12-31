# TP1–4 entry queue and August holdout

## Replay and live queue parity

Mirrored replay keeps paper-only Sets in stage evaluation and excludes them from order submission. It applies the research entry predicate to each candidate before admission. Replaying a configured position cap uses the live queue's confidence ordering and its side preference on the full batch of eligible entries. End, Pause and Next are evaluated once per Set and candle and remain independent of other Sets. The replay models position slots and paper returns. Live venue state, minimum lots, margin, and timing can change which orders fill.

The focused regression supplies two eligible packs and concurrent signals on two symbols. One pack remains paper-only. The higher-priority eligible symbol takes the last slot. The candidate screen can remove it and leave the other eligible symbol to take that slot. Both symbols share the same Set's End evaluation for that candle.

## August 11–20 UTC

The frozen replay uses 15 symbols, 10 days of prehistory, 16 Sets, one-minute candles and a fixed 0.10% round-trip paper cost with zero slippage. The two indications are mean stretch reversal and Micro ignition with trend. The x01 Base floors, later-stage PF rules and drawdown limits are held fixed. [Candle source](https://data.binance.vision/?prefix=data/futures/um/monthly/klines/)

| Profile | Distinct entry signals | Closed positions | Exec PF | Positive hours | Negative hours |
| --- | ---: | ---: | ---: | ---: | ---: |
| x01 windows, End off | 0 | 0 | — | 0 | 0 |
| Shorter windows, End off | 0 | 0 | — | 0 | 0 |
| Shorter windows, one-unit End cap | 0 | 0 | — | 0 | 0 |
| Shorter windows, one-unit cap and frozen entry screen | 0 | 0 | — | 0 | 0 |
| Diagnostic with Exec N 2–4 | 4 | 4 | 0.400 | 2 | 1 |
| Diagnostic with shorter Main, Real and Exec | 20 | 21 | 0.203 | 3 | 9 |
| Diagnostic with count-based Last N | 10 | 11 | 0.636 | 3 | 3 |

Each profile covers 240 hours. A distinct entry signal groups simultaneous entries on the same symbol and side. The ordinary x01 profile generated 3,953 indication signals and passed Base in 548 Set-hour samples. It reached Real in 22 Set-hour samples with zero full Real windows. The shorter profile passed Real in 12 Set-hour samples, with zero full Exec windows. The frozen entry screen had no eligible orders to evaluate in August.

The three diagnostics ran after those holdout results. The first uses Exec Short 2–4. The second also uses Main and Real Long 3, 4 and 6 with positive Short 0, 2 and 4. The third uses the shorter profile with count-based evidence across its 9,150 retained bars. Each disables End and preserves the same post-Base PF and drawdown policy. The 21-close profile passed Real with pooled post-stage PF 2.231 on its sampled paths and settled at PF 0.203. TP1 and TP2 had no closes in the shorter-window diagnostics.

- [August detailed HTML](2026-08/index.html)
- [August four-hour settlements](2026-08/four-hour.csv)
- [August counts and PF by profile](2026-08/profiles.csv)
- [August inputs and archive hashes](2026-08/inputs.json)
