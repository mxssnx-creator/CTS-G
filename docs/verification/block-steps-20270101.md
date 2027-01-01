# Block counts 1 - 12 in steps, held until net positive (2027-01-01)

Owner: "Block steps means that block counts 1-12 step 1 over how many ongoing processing of the block num .. like block count 4.. 4,4,4 (3 steps) = 12 pos .. sequentially .. for each block count to further increase vol related to previous ..
and keep volume increased as at last one for specific block count lane until net positive .. systemwide".
Demo overlays only; nothing was started. Page: `reports/signals_block_steps_20270101.html`.

## 1. The rule

| block count 4, 3 steps | positions 1 - 4 | positions 5 - 8 | positions 9 - 12 | 13 and on |
|---|---|---|---|---|
| before, 1 level (the hourly and 10-second books) | 1 | 2 | 2 | 2 until the net is back at zero |
| before, more levels | 1 | +1 only if positions 1 - 4 lost | +1 only if positions 5 - 8 lost as well | as they stand |
| now, ratio 0.5 | 1 | 1.5 after a losing block | 2 as long as the lane is not net positive | 2, held until net positive, then 1 |

- Block counts 1 - 12 (before 1 - 6), each a lane of its own with its own blocks, net and results.
- A first block that loses starts it. **Every further block raises by one step until the lane is net positive**, whatever that block itself brought (before: only when it lost too). The last step is held.
- Volumes come from the ORIGINAL volume (1, 1 + ratio, 1 + 2 x ratio), never from the raised one. Exactly zero is not net positive.
- `steps` 3 is the setting; `levels` / `maxLevel` of earlier settings are steps - 1 and still read.
- In all books: `hourSets.overall` and `rounds` (`hour_book._Round`), `blockRounds` (`block_rounds.block_done`), the second 10-second book (`scripts/flash_audit.py`), the studies, desk settings and presets.
- "Block v2" (`block_rules`, adds to an open position at price steps) is another thing with the same word and is unchanged.

## 2. Hourly book, -Overall: before -> now

Block changes volumes, never which orders open, so both rules are read on the same recorded orders (`scripts/block_steps.py`). Before = ratio 1.0, raised by type x direction. Now = 3 steps, ratio 0.5, raised by the lanes of coin, direction, TP step and stop.

| group | year | orders | PF without Block | PF before -> now | net before -> now | drawdown without | drawdown before -> now | positive hours |
|---|---|---|---|---|---|---|---|---|
| volume shock | 2021 | 65,629 | 0.78 | 0.827 -> 0.812 | -4,706 -> -4,035 | 4,534 | 6,264 -> 5,125 | 41.9 -> 41.5 % |
| volume shock | 2022 | 116,670 | 0.797 | 0.786 -> 0.791 | -12,572 -> -9,764 | 12,273 | 18,294 -> 14,252 | 43.8 -> 44.0 % |
| volume shock | 2023 | 191,031 | 1.341 | 1.326 -> 1.321 | 27,336 -> 21,820 | 8,091 | 11,840 -> 10,132 | 42.2 -> 42.6 % |
| volume shock | 2024 | 182,122 | 1.413 | 1.242 -> 1.384 | 19,078 -> 23,699 | 8,141 | 16,482 -> 10,472 | 40.7 -> 40.7 % |
| volume shock | 2025 | 133,725 | 0.955 | 0.981 -> 0.992 | -1,458 -> -419 | 10,714 | 18,225 -> 11,205 | 40.4 -> 40.6 % |
| volume shock | 2026 | 175,684 | 0.838 | 0.86 -> 0.844 | -10,020 -> -9,073 | 12,149 | 18,008 -> 13,890 | 41.4 -> 41.2 % |
| indications | 2021 | 28,158 | 0.926 | 0.82 -> 0.913 | -3,161 -> -1,137 | 2,199 | 3,828 -> 2,705 | 45.0 -> 44.6 % |
| indications | 2022 | 56,725 | 0.684 | 0.694 -> 0.668 | -14,267 -> -12,061 | 13,519 | 19,703 -> 15,262 | 43.3 -> 43.6 % |
| indications | 2023 | 99,782 | 1.543 | 1.397 -> 1.507 | 22,466 -> 23,476 | 4,965 | 5,893 -> 5,842 | 45.3 -> 45.6 % |
| indications | 2024 | 79,392 | 1.386 | 1.246 -> 1.366 | 12,577 -> 14,481 | 5,450 | 8,572 -> 6,528 | 42.9 -> 42.7 % |
| indications | 2025 | 61,115 | 0.759 | 0.765 -> 0.753 | -11,640 -> -8,639 | 9,241 | 15,990 -> 10,328 | 38.8 -> 39.1 % |
| indications | 2026 | 66,440 | 0.828 | 0.911 -> 0.826 | -3,836 -> -6,013 | 8,451 | 9,165 -> 9,116 | 41.5 -> 41.9 % |
| both | all |  | 1.068 | 1.03 -> 1.063 | 19,797 -> 32,335 | 99,727 | 152,264 -> 114,857 (sum) | net without: 30,358 |

Drawdown lower in 12 of 12, PF higher in 6 of 12, net + 63 %.

**Block is a volume rule, not an edge:** against no Block it brings 6.5 % more net at 15 % more drawdown, PF 1.063 against 1.068. Before it cost a third of the net. Full ratio 1.0 (three steps = 3 volumes) lowers the PF and raises the drawdown everywhere.
The type lanes put all twelve counts into the same state (a market-wide hour closes dozens of orders of one type); only the coin lanes let the counts differ.

## 3. Classic grid, `blockRounds`

Lanes per Set, coin and direction, read on the same hourly orders, since there is no long recording of the classic packs here (they are switched off on both demo connections and on paper on the real-money overlays). Before = counts 1 and 2, ratio 1.0, four steps. Now = counts 1 - 12, ratio 0.1, three steps.

| group | year | orders | PF without Block | PF before -> now | net before -> now | drawdown without | drawdown before -> now | positive hours |
|---|---|---|---|---|---|---|---|---|
| volume shock | 2021 | 65,629 | 0.78 | 0.794 -> 0.773 | -6,996 -> -4,889 | 4,534 | 7,954 -> 5,325 | 42.2 -> 41.6 % |
| volume shock | 2022 | 116,670 | 0.797 | 0.793 -> 0.8 | -16,619 -> -9,376 | 12,273 | 23,822 -> 13,957 | 43.9 -> 43.8 % |
| volume shock | 2023 | 191,031 | 1.341 | 1.239 -> 1.302 | 26,970 -> 20,478 | 8,091 | 16,808 -> 9,406 | 42.6 -> 42.5 % |
| volume shock | 2024 | 182,122 | 1.413 | 1.423 -> 1.406 | 39,535 -> 23,935 | 8,141 | 13,026 -> 8,822 | 41.1 -> 40.9 % |
| volume shock | 2025 | 133,725 | 0.955 | 0.987 -> 0.958 | -1,231 -> -2,324 | 10,714 | 16,340 -> 11,545 | 40.6 -> 40.4 % |
| volume shock | 2026 | 175,684 | 0.838 | 0.795 -> 0.826 | -21,583 -> -10,542 | 12,149 | 27,203 -> 14,916 | 41.0 -> 41.0 % |
| indications | 2021 | 28,158 | 0.926 | 0.834 -> 0.907 | -3,044 -> -1,170 | 2,199 | 4,027 -> 2,450 | 44.5 -> 44.4 % |
| indications | 2022 | 56,725 | 0.684 | 0.66 -> 0.678 | -17,208 -> -11,239 | 13,519 | 21,319 -> 14,560 | 43.3 -> 43.7 % |
| indications | 2023 | 99,782 | 1.543 | 1.446 -> 1.513 | 31,618 -> 23,608 | 4,965 | 8,524 -> 5,320 | 45.5 -> 45.6 % |
| indications | 2024 | 79,392 | 1.386 | 1.258 -> 1.355 | 14,353 -> 13,418 | 5,450 | 9,272 -> 6,004 | 42.6 -> 42.9 % |
| indications | 2025 | 61,115 | 0.759 | 0.734 -> 0.754 | -12,980 -> -8,287 | 9,241 | 15,155 -> 9,993 | 39.0 -> 39.1 % |
| indications | 2026 | 66,440 | 0.828 | 0.798 -> 0.82 | -9,717 -> -6,027 | 8,451 | 12,854 -> 9,052 | 41.5 -> 41.9 % |
| both | all |  | 1.068 | 1.028 -> 1.054 | 23,098 -> 27,585 | 99,727 | 176,304 -> 111,350 (sum) | net without: 30,358 |

Smaller drawdown in every year, higher PF in 9 of 12, 19 % more net with less volume; still under no Block at all (1.068, net 30,358).
Real-money overlays keep counts 1 and 2 at ratio 1.0; they follow the new step rule as soon as that engine is updated and restarted.

## 4. 10-second book

22 months, 45 coins, 31,421 orders: PF 4.374 -> 4.373, net 1,274 -> 1,273, drawdown 44.9 both, positive hours 82 % of 33. Practically no difference: its falls recover before a second block ends. The second, independent book agrees on all 161,901 orders.

## 5. Cost

Twelve counts instead of six: 46.7 -> 48.2 s and 523 -> 540 MB on 30 coins x 7 months; one lookup a relation holds all counts, a verdict is computed once per result.

Checks: `hour-sets.block-counts-one-to-twelve-run-in-steps-until-net-positive`, `block_structure.block-rounds-*` (4, 4, 4 by hand, 300 random books), mutants `block steps:` and `block rounds:`.
