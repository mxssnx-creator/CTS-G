# Longer 10-second futures history

**Use Gate.io's native archive for same-venue history.** Its public bucket lists USDT perpetual 10-second candle directories from November 2019 through December 2026. November uses monthly files. December 29 is available as a daily file. The REST endpoint supplies the most recent 10,000 ten-second candles, about 27 hours and 47 minutes. [Gate archive index](https://gateio-public-data.s3.amazonaws.com/?prefix=futures_usdt%2Fcandlesticks_10s%2F&delimiter=%2F&max-keys=100) · [November BTC file](https://gateio-public-data.s3.amazonaws.com/futures_usdt/candlesticks_10s/202611/BTC_USDT-202611.csv.gz) · [Gate API reference](https://github.com/gateio/gateapi-python/blob/master/docs/FuturesApi.md#list_futures_candlesticks)

**Gate's public raw futures trades resolve older archive gaps.** The September and October 2026 raw files verified 5,318 empty intervals across two 20-day captures and increased coverage to all 15 audited symbols in both. The importer supports this reconciliation with `--source gate-repair`. [Raw-trade coverage and reproduction](../gate-trade-archive-10s/README.md)

| Source | Best use | Verified evidence |
| --- | --- | --- |
| Gate.io native candle archive | Same-venue historical replay | BTC and NEAR each supplied 172,800 usable buckets for November 1–20 UTC after reconciliation |
| Tardis Gate.io Futures trades | Rebuild unresolved candles on the same exchange | The public BTC sample for November 1 contained 232,671 trades, with no trades in the 138 buckets absent from that day's Gate candle archive |
| Binance Vision USD-M trades and aggregate trades | Free independent-venue research | BTC aggregate trades for November 11 produced all 8,640 buckets with continuous aggregate IDs. The separate raw file skipped trade IDs |
| Bybit public trade archive | Free independent-venue research | The BTCUSDT index listed 2,472 daily files from March 25, 2020 through December 30, 2026 |

Gate archives omit some 10-second buckets. The importer carries the last trade price forward with zero volume only where the observed 10-second bars reproduce the venue's full one-minute open, high, low, close and volume. A 15-symbol audit counted 2,488,100 native candles, 93,486 verified empty intervals and 10,414 unresolved intervals. The loader withheld the 13 incomplete symbols. BTC and NEAR completed a replay with ten days of prehistory and ten trading days. Its ratio control produced 24 passing Base Set-hours, one passing Main Set-hour and zero closes. [Complete audit](archive-coverage.json) · [November Gate replay](gate-november/index.html)

Tardis publishes an exchange catalog with Gate.io Futures coverage starting in July 2020. A licensed trade archive is the same-venue option for resolving dates beyond the verified public samples. For cross-venue research, use the relevant exchange's contract and fee assumptions. [Tardis catalog](https://api.tardis.dev/v1/exchanges/gate-io-futures) · [Tardis BTC sample](https://datasets.tardis.dev/v1/gate-io-futures/trades/2026/11/01/BTC_USDT.csv.gz) · [Binance BTC verification](binance-aggregate-check.json) · [Binance public-data reference](https://github.com/binance/binance-public-data#usd-m-futures) · [Bybit futures archive](https://public.bybit.com/trading/BTCUSDT/)

## Reproduce the verified Gate sample

```sh
python -B scripts/fetch_10s_archive.py --source gate \
  --start 2026-11-01 --end 2026-11-21 \
  --cache gate-archive-cache --out gate-november BTC-USDT NEAR-USDT
```

The end date is exclusive. Use `--audit-only` to compare broader symbol coverage without building candle files. For recent, uninterrupted data collection, the existing capture tool can fetch new completed intervals before the rolling REST window ages out. [Archive importer](../../scripts/fetch_10s_archive.py) · [Recent capture tool](../../scripts/fetch_gate_10s.py)

To build an independent Binance sample, use the aggregate-trade archive. The importer checks sequence continuity before constructing candles.

```sh
python -B scripts/fetch_10s_archive.py --source binance-agg \
  --start 2026-11-11 --end 2026-11-12 \
  --cache binance-archive-cache --out binance-10s BTC-USDT
```
