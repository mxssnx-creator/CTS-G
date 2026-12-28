# Bybit, Pionex and OrangeX (2026-12-26)

Owner: "Make ByBit,OrangeX,Pionex fully work.. exchange api, settings , progresses etc fully.."

## What works, and how far it is proven

| | Bybit | Pionex | OrangeX |
|---|---|---|---|
| Connections | `bybit-x01`, `bybit-x02` (demo) | `pionex-x01` | `orangex-x01` |
| Demo | yes | none | none |
| Public API read live from here | no, country block | yes | yes |
| Private API with a real key | never | never | never |
| Stub venue: signature, orders, stops, fills, lost answers, live trader from entry to close | yes | yes | yes |
| Stop is moved in place | yes | yes | no: new stop first, then the old one is cancelled |
| Position mode | read | read | seen in positions and orders; before the first one stated by the operator (`hedge_confirmed`) |
| Income list (deposits are kept out of the drawdown) | yes | no | no |

Live public read, 08:37 UTC and later: Pionex 483 contracts, 482 tickers in 0.5 s; OrangeX 675 contracts, 675 tickers in 1.3 s; depth and prices by WebSocket on both. A dummy key is answered with "invalid key" on both, so the request
format is accepted that far. Of the 100 coins of x02, 88 trade on Pionex and 91 on OrangeX. Price against BingX: median gap 0.05 % (305 coins) and 0.044 % (413 coins), none over 3 %.

## Defects found on the way

- Bybit: the client switched the position mode by itself, against the owner's rule. It reads it now, and a one-way account refuses the start.
- Bybit: no order book, no quantities at the best price, no lookup by client id, no list of trading income, and another form of `batch_cancel` than the trader calls: moving stops in batches would have failed.
- Bybit demo: its wallet is USDT, so the check for a VST wallet would have refused every start. The rule is per venue now; the host stays pinned.
- The account check at the start and every five minutes ran for BingX only. It runs for every connection.
- OrangeX refuses the 31st price channel of a connection and then sends nothing at all: one connection per 30 coins.
- `deploy/bybit-up.sh` copied the repo's overlays over those of the running engines. `deploy/venue-up.sh` leaves them alone.

## Before real money

1. A key of the owner per venue (trade futures, read wallet, no withdrawal), hedge mode set on the website.
2. `bybit-x02` first: it is the only one of the three with virtual funds, and it needs a machine Bybit does not block.
3. Assumed, not read: Pionex taker fee 0.05 %. OrangeX publishes no request limits (8 a second used) and no error codes (read by their words).
4. The results of the books on BingX say nothing yet about fills on these venues.

## Checks

Regression 885 pass, 0 fail; 58 of 58 injected faults (`bybit:`, `venues:`) caught. The trader was built with the shipped Pionex and OrangeX overlays on the real public APIs and a dummy key: contracts, 1-hour candles for all 21 coins and the
best price came back, and because the account could not be read it allows no entry.
