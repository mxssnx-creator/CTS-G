# x01 · Directional loss guards and longer End histories

31 December 2026. Comparison against 563d87d5. The old market-range test rejected entries when a high exceeded 101.25% of its low on any of the preceding five one-minute candles. The new x01 profile disables this test. All 28 screened Sets, the maximum of two positions and the one-position limit per market and side remain in place. The original Core source is retained. The Real variant can use the same extended End windows.

## Matched simulations

Values run from the old to the new profile. Entry counts include open positions. PF, net and drawdown use settled positions and the actual replay weights. Negative hours and days count only UTC periods with negative settled net. Boundary closes belong to the period just ended, so the first and last days may be partial. Idle periods are excluded.

| Markets × days | Entries | PF | Net | Max DD | Negative hours | Negative days | New PF +5 bp |
|---|---:|---:|---:|---:|---:|---:|---:|
| 200 × 7 | 240 → 278 | 1.027 → 1.279 | 0.02114 → 0.1662 | 0.158 → 0.08784 | 56 → 52 | 5 → 4 | 1.106 |
| 100 × 30 | 642 → 733 | 1.069 → 1.231 | 0.1835 → 0.4804 | 0.3361 → 0.2785 | 151 → 154 | 17 → 18 | 1.094 |
| 191 × 30 | 846 → 979 | 0.834 → 0.963 | -0.6619 → -0.1095 | 0.9212 → 0.4666 | 205 → 204 | 24 → 22 | 0.853 |
| 100 × 3 | 83 → 97 | 2.058 → 1.423 | 0.1688 → 0.08263 | 0.04036 → 0.06483 | 13 → 16 | 0 → 0 | 1.21 |
| 15 × 21 | 100 → 111 | 1.684 → 1.715 | 0.1836 → 0.1972 | 0.08716 → 0.09543 | 24 → 25 | 3 → 4 | 1.516 |
| 100 × 14 Nov | 325 → 358 | 1.059 → 1.068 | 0.07386 → 0.06898 | 0.2029 → 0.1494 | 59 → 68 | 7 → 10 | 0.936 |
| 100 × 10 Nov | 212 → 239 | 0.542 → 0.53 | -0.5139 → -0.3731 | 0.5283 → 0.3804 | 62 → 64 | 9 → 10 | 0.454 |
| 100 × 10 Oct | 199 → 224 | 0.933 → 0.874 | -0.04117 → -0.06444 | 0.1273 → 0.1406 | 39 → 46 | 5 → 5 | 0.715 |
| 60 × 14 Sep | 145 → 157 | 0.835 → 0.79 | -0.1134 → -0.1108 | 0.2738 → 0.2144 | 37 → 42 | 9 → 9 | 0.703 |

All tests used the same aligned BingX minute data within each comparison, three days of warm-up and 10 bp round-trip costs. The stress case subtracts another 5 bp per close. Net and DD are measured in units of base notional. Funding, exchange minimums, latency, liquidation and market depth are excluded. [Dates, market order and sampling limitations](X01-RELATIONS.md#matched-sizing-comparison) apply. The 191-market window uses the markets with full history. The tests overlap and influenced parameter selection. Several windows still lose money.

## Long and short trades

Each cell gives entries / PF. A dash means no positions.

| Markets × days | Long before | Long after | Short before | Short after | Positive / active hours after | Positive / active days after |
|---|---:|---:|---:|---:|---:|---:|
| 200 × 7 | 59 / 0.948 | 74 / 0.835 | 181 / 1.061 | 204 / 1.526 | 67 / 119 | 4 / 8 |
| 100 × 30 | 129 / 0.902 | 160 / 1.159 | 513 / 1.109 | 573 / 1.248 | 235 / 389 | 13 / 31 |
| 191 × 30 | 230 / 0.73 | 290 / 0.883 | 616 / 0.872 | 689 / 0.992 | 254 / 458 | 9 / 31 |
| 100 × 3 | 15 / 2.332 | 18 / 1.12 | 68 / 2.023 | 79 / 1.484 | 29 / 45 | 4 / 4 |
| 15 × 21 | — | — | 100 / 1.684 | 111 / 1.715 | 55 / 80 | 12 / 16 |
| 100 × 14 Nov | 36 / 1.872 | 55 / 0.966 | 289 / 0.994 | 303 / 1.089 | 109 / 177 | 5 / 15 |
| 100 × 10 Nov | 35 / 0.629 | 42 / 0.728 | 177 / 0.532 | 197 / 0.505 | 68 / 132 | 1 / 11 |
| 100 × 10 Oct | 25 / 1.477 | 33 / 0.879 | 174 / 0.897 | 191 / 0.873 | 67 / 113 | 5 / 10 |
| 60 × 14 Sep | 14 / 22.184 | 18 / 2.646 | 131 / 0.702 | 139 / 0.676 | 53 / 95 | 3 / 12 |

## Which changes affected entries

Each cell gives entries / PF. Filter off changes the range test alone. Period sizing adds rolling Block and Relate checks with Relate Overall. End 30 also preserves the boundary groups in Block training and adds 30 closes alongside the fitted End. The next columns compare adding 60 too, or adding the side guard to End 30 alone. More qualifying paths can occupy the available slots earlier, changing subsequent opportunities.

| Markets × days | Filter off | Period sizing | End 30 | End 30 + 60 | End 30 + side guard |
|---|---:|---:|---:|---:|---:|
| 200 × 7 | 282 / 1.212 | 282 / 1.263 | 281 / 1.301 | 288 / 1.458 | 278 / 1.279 |
| 100 × 30 | 725 / 1.135 | 725 / 1.23 | 735 / 1.216 | 737 / 1.193 | 733 / 1.231 |
| 191 × 30 | 980 / 0.938 | 980 / 0.969 | 977 / 0.987 | 989 / 0.994 | 979 / 0.963 |
| 100 × 3 | 97 / 1.403 | 97 / 1.434 | 97 / 1.423 | 94 / 1.285 | 97 / 1.423 |
| 15 × 21 | 111 / 1.821 | 111 / 1.715 | 111 / 1.715 | 111 / 1.715 | 111 / 1.715 |
| 100 × 14 Nov | 352 / 0.958 | 352 / 0.993 | 361 / 1.044 | 361 / 1.057 | 358 / 1.068 |
| 60 × 14 Sep | 153 / 0.809 | 153 / 0.821 | 157 / 0.79 | 157 / 0.79 | 157 / 0.79 |

### Directional guard sensitivity

The original daily guard already uses Set IDs containing L or S. The revised guard also checks the actual direction and excludes future closes. The added cross-Set guard tests only one direction at a time. Cells show entries / PF.

| Markets × days | 4 in 1h | 6 in 1h | 8 in 2h | 10 in 3h | 12 in 6h | 15 in 3h |
|---|---:|---:|---:|---:|---:|---:|
| 200 × 7 | 278 / 1.246 | 285 / 1.313 | 278 / 1.279 | 282 / 1.334 | 282 / 1.376 | 281 / 1.301 |
| 100 × 30 | 722 / 1.154 | 734 / 1.216 | 733 / 1.231 | 731 / 1.219 | 733 / 1.274 | 735 / 1.216 |
| 191 × 30 | 971 / 0.988 | 975 / 0.954 | 979 / 0.963 | 978 / 0.947 | 955 / 0.839 | 977 / 0.987 |

## Engine settings and verification

- The exact Set and side guard uses ten closes within 24 hours. The additional side guard uses eight closes within 120 minutes across x01 lane Sets. Both use a PF floor of 1.0, include the full oldest timestamp group and expire as evidence ages. A losing long group cannot pause shorts. Set `sideGuardN` to zero to isolate the original guard.
- Each primary End still uses 5, 10, 20 or 25 samples. `additionalEndN` adds 30 to every Set and supports per-step overrides. The kernel evaluates each length independently up to 60 on the same approved lane history. A passing window admits a path once. Overlap cannot duplicate orders or inflate its sample count.
- Block and Relate evaluate six relations using settled results. Negative trailing 24-hour net with at least 24 closes multiplies Block size by 0.55. Negative trailing one-hour net with at least six closes multiplies it by 0.75. Each check needs two distinct settlement times. Both reductions can apply, using the smallest scale across relations. Weak relations cannot earn a Block or Relate bonus. Other sizing components and order limits still apply. The reductions are trial settings.
- All nine final simulations ran from candles. Seven also matched a separate sweep reusing candidate histories on time, symbol, Set, exit, net and weight. The test suite checks the union of separate End evaluations against the simultaneous calculation, side-specific pauses, expiry, timestamp ties, and daily attribution.
- Run the same command from each revision with the same candle directory. For the 30-day comparisons use 43200 minutes and `--full-history-symbols`.

```sh
export PYTHONPATH="$PWD/server/pulse:$PWD/scripts"
python scripts/x01_replay.py "$CANDLES" --symbols 200 --minutes 10080 --report orders.json
python scripts/x01_audit.py orders.json
```
