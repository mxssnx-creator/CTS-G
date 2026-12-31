# Gate.io 10-second futures history from public trades

Gate's public raw USDT perpetual trades resolve the gaps in the native 10-second candle files for all 15 audited contracts in both September and October 2026. Each capture contains 20 calendar days and 2,592,000 ten-second buckets. The two captures add 5,318 verified empty intervals. Zero new traded candles were required for these repairs. [Per-symbol coverage](coverage.csv) · [Gate raw September files](https://gateio-public-data.s3.amazonaws.com/?prefix=futures_usdt%2Ftrades%2F202609%2F&max-keys=25) · [Gate raw October files](https://gateio-public-data.s3.amazonaws.com/?prefix=futures_usdt%2Ftrades%2F202610%2F&max-keys=25)

| Capture, UTC | Complete symbols with candles alone | After trade reconciliation | Unresolved before | Unresolved after |
| --- | ---: | ---: | ---: | ---: |
| September 1–20 | 5 / 15 | 15 / 15 | 2,066 | 0 |
| October 1–20 | 6 / 15 | 15 / 15 | 3,252 | 0 |

Gate can truncate fractional contract volume in the native archives. The importer adds the raw trade sizes as exact decimal quantities before comparing a bucket to the archive. It requires price agreement on overlapping ten-second candles and checks the minute against Gate's native one-minute candle. Where a whole one-minute candle is absent, it certifies an empty interval only when the trades on either side have consecutive IDs. Existing ten-second candles retain their values. Empty candles carry the previous trade price and cannot originate entries. The simulator checks the declared window and file hashes before loading ten-second data. [September audit before repair](september-native-coverage.json) · [October audit before repair](october-native-coverage.json) · [September candle manifest](september/inputs.json) · [October candle manifest](october/inputs.json)

The checked November and December raw trade prefixes returned no files for these 15 symbols. Gate's public 10-second candle archive remains available for those months. Tardis has Gate trade data for overlapping periods and Binance Vision supplies an independent-venue archive. [Other verified historical sources](../gate-10s-tp-low/historical-data.md)

## Reproduce the capture

```sh
python -B scripts/fetch_10s_archive.py --source gate-repair \
  --start 2026-10-01 --end 2026-10-21 --cache gate-archive-cache --out gate-october \
  AAVE-USDT ADA-USDT AVAX-USDT BCH-USDT BNB-USDT BTC-USDT DOGE-USDT DOT-USDT \
  ETH-USDT LINK-USDT LTC-USDT NEAR-USDT SOL-USDT SUI-USDT XRP-USDT
```

Use September 1 and September 21 for the September capture. The end date is exclusive. The importer keeps original compressed sources in the cache and records their hashes. Only verified symbols appear in the replay manifest.

## Fee attribution on the December control

The 1,345 settled positions reproduced on the corrected 15-symbol December capture had gross PF 1.095 and settled PF 0.374. TP1 and TP2 lost money before fees on the same fills. The combined break-even fee for the fixed set of fills was **0.00646% per side**, compared with the replay's **0.075% per-side taker rate**. The calculation keeps entries, exits, stage decisions and sizes fixed and answers how much fee those particular fills could absorb. The order ledger gives entry and exit prices, actual modeled fee on both fill notionals, TP and SL distances, and settled returns. [December trade-by-trade HTML](december/index.html) · [Fee attribution by TP step](fill-economics.csv)
