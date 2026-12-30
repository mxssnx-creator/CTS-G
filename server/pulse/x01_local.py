"""Local screened x01 worker. Starts in monitor mode unless explicitly armed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import socket
from pathlib import Path
import time

import httpx
import numpy as np
from strategy_core import Bars
import pulse_trader as pulse
from bingx_fast import FastBingX, ErrorLog
from core_live import CoreLive, OPEN_ORDERS


def size(contract, px, equity, factor, mult, limit):
    if not all(math.isfinite(x) and x > 0 for x in (px, equity, factor, mult, limit)):
        return 0.
    unit = max(equity * factor * mult, contract.min_usdt * 1.01, contract.min_qty * px)
    qty = min(math.ceil(unit / px / contract.step), math.floor(limit / px / contract.step))
    qty = round(qty * contract.step, contract.qprec)
    return qty if qty >= contract.min_qty and contract.min_usdt <= qty * px <= limit else 0.


def account_read(api, path, params=None):
    """Retry a transient signed read once. Never replay a trading request."""
    result = api.get(path, params)
    if str(result.get("code")) in ("-1", "109400"):
        result = api.get(path, params)
    return result


def maximum_quote(api, symbol, side, permitted):
    """Confirm the venue maximum for the intended hedge side before entry."""
    if side not in ("LONG", "SHORT"):
        return None
    path = "/openApi/swap/v2/trade/leverage"
    for attempt in range(2):
        result = account_read(api, path, {"symbol": symbol})
        data = result.get("data")
        if not CoreLive.ok(result) or not isinstance(data, dict) or data.get("symbol") != symbol:
            return None
        try:
            maximum = float(data["max" + side.title() + "Leverage"])
            current = float(data[side.lower() + "Leverage"])
        except (TypeError, ValueError, KeyError):
            return None
        if not maximum.is_integer() or maximum <= 0 or not permitted():
            return None
        if current == maximum:
            return data
        if attempt:
            return None
        # A timeout may mask a successful change. Read back before deciding.
        api.post(path, {"symbol": symbol, "side": side, "leverage": int(maximum)})
    return None


def affordable_size(contract, px, equity, available, factor, mult, limit, side, quote, cost):
    """Return quantity and margin to reserve until the next balance snapshot."""
    if side not in ("LONG", "SHORT") or not isinstance(quote, dict) or quote.get("symbol") != contract.symbol:
        return 0., 0.
    try:
        leverage = float(quote[side.lower() + "Leverage"])
        value = float(quote["available" + side.title() + "Val"])
        volume = float(quote["available" + side.title() + "Vol"])
    except (KeyError, ValueError, TypeError):
        return 0., 0.
    if not all(math.isfinite(x) and x > 0 for x in (leverage, value, volume, available, equity, px, limit, cost)):
        return 0., 0.
    # Margin at actual side leverage plus round-trip fees, with 1% price headroom.
    rate = (1 / leverage + cost) * 1.01
    cap = min(limit, value, volume * px, min(equity, available) / rate)
    qty = size(contract, px, equity, factor, mult, cap)
    reserve = qty * px * rate
    if reserve > min(equity, available) or qty > volume:
        return 0., 0.
    return qty, reserve


def orders_clear(lots, rows):
    """Allow entries only when the exchange snapshot covers every open lot."""
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return False
    owned = {str(oid) for lot in lots for oid in (lot.sl_oid, lot.tp_oid) if oid}
    orders = {str(row.get("orderId") or row.get("orderID") or ""): row for row in rows}
    if len(orders) != len(rows) or not orders.keys() <= owned:
        return False
    used = set()
    for lot in lots:
        for oid, kind in ((lot.sl_oid, "STOP_MARKET"), (lot.tp_oid, "LIMIT")):
            if kind == "LIMIT" and not lot.tp:
                continue  # trailing-only exits still need the exchange stop
            key = str(oid)
            row = orders.get(key)
            if not row or key in used:
                return False
            used.add(key)
            if (row.get("symbol") != lot.symbol or row.get("positionSide") != lot.side
                    or row.get("side") != ("SELL" if lot.side == "LONG" else "BUY")
                    or row.get("type") != kind or row.get("status") != "NEW"):
                return False
            try:
                remaining = float(row["origQty"]) - float(row.get("executedQty", 0))
            except (TypeError, KeyError, ValueError):
                return False
            if not math.isclose(remaining, lot.qty, rel_tol=1e-8):
                return False
    return True


def entry_blocks(engine, armed, clear, equity, available, checked, expected):
    now = time.time()
    gates = {
        "disarmed": not armed,
        "orders": not clear,
        "equity": not (math.isfinite(equity) and equity > 0),
        "margin": not (math.isfinite(available) and available > 0),
        "staleBalance": now - checked > 40,
        "pending": bool(engine.pending),
        "foreign": bool(engine.foreign),
        "stalePositions": now - engine._held_at / 1000 >= 30,
        "history": engine.lane.stats['coins'] != expected,
    }
    return [reason for reason, blocked in gates.items() if blocked]


def slot_check(cand, contract, reference, now, cap):
    """Reject impossible entries before assigning scarce slots. Reprice at submission."""
    if not reference or reference[0] != cand.bar_ms:
        return "missing open"
    if not 0 <= now - cand.bar_ms <= 30000:
        return "late signal"
    px = reference[1]
    if not math.isfinite(px) or px <= 0:
        return "invalid open"
    if contract.min_usdt > cap or contract.min_qty * px > cap:
        return "contract minimum above cap"
    return ""


def entry_price(cand, reference, ticker, now):
    """Match replay's next-minute open against the executable side in bps."""
    if not reference or reference[0] != cand.bar_ms or not 0 <= now-cand.bar_ms <= 30000:
        return 0., "missing open or late signal"
    try:
        px = float(ticker["ask_price" if cand.dir > 0 else "bid_price"])
        age = now - int(ticker["time"])
        base = float(reference[1])
    except (ValueError, KeyError, TypeError):
        return 0., "invalid quote"
    if (ticker.get("symbol") != cand.symbol or not -500 <= age <= 3000
            or not (math.isfinite(px) and math.isfinite(base) and min(px, base) > 0)):
        return 0., "stale or invalid quote"
    drift = cand.dir * (px/base - 1) * 10000
    limit = min(10., 2.5 * cand.set.step)
    detail = f"delayMs={now-cand.bar_ms} open={base} quote={px} driftBps={drift:.2f} limit={limit}"
    # A large move in either direction invalidates the simulated entry.
    # A cheaper long or dearer short can already be crossing the planned stop.
    return (px if abs(drift) <= limit + 1e-8 else 0.), detail


def executable_check(cand, reference, market):
    """Public quote only. Sizing repeats this check after confirming leverage."""
    try:
        ticker = market('/openApi/swap/v2/quote/bookTicker',
                        {'symbol': cand.symbol})['data']['book_ticker']
        price, detail = entry_price(cand, reference, ticker, int(time.time()*1000))
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return "quote unavailable"
    if price:
        return ""
    return "price drift" if "driftBps=" in detail else detail


def watchdog(progress):
    """Report a responsive main loop only while lane cycles are finishing."""
    target = os.getenv("NOTIFY_SOCKET")
    if not target or time.monotonic() - progress > 120:
        return
    if target.startswith("@"):
        target = "\0" + target[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(b"WATCHDOG=1", target)
    except OSError:
        pass  # Supervisor failure must never interrupt protection.


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true')
    args = parser.parse_args()
    if pulse.CONN_SHORT != 'bingx-x01' or pulse.BASE != 'https://open-api.bingx.com':
        raise SystemExit('Requires PULSE_CONN=bingx-x01 and mainnet')
    os.umask(0o077)
    root = Path(pulse.DIR)
    root.mkdir(exist_ok=True, parents=True)
    lock = pulse.single_instance()
    cfg = json.loads(Path(__file__).with_name('overlay-bingx-x01.json').read_text())
    symbols = cfg['laneBook']['symbols']
    if (len(symbols) != 200 or len(set(symbols)) != 200 or cfg["symbolCap"] != 200 or set(cfg["symbols"]) != set(symbols) or cfg['coreMaxLots'] != 2 or cfg['coreMinuteSets']
            or cfg['hourSets']['enabled'] or cfg['laneBook']['profile'] != 'x01_screen'):
        raise SystemExit('Unexpected live profile')
    creds = json.loads(Path(os.environ['PULSE_CREDENTIAL_FILE']).read_text())
    api = FastBingX(creds['api_key'], creds['api_secret'], ErrorLog(str(root/'errors.jsonl')), base=pulse.BASE)
    for delay in (0, 1, 3):
        time.sleep(delay)
        mode = api.get('/openApi/swap/v1/positionSide/dual')
        if str(mode.get("code")) not in ("-1", "109400"):
            break
    if not CoreLive.ok(mode) or str(mode['data']['dualSidePosition']).lower() != 'true':
        raise SystemExit(f"Cannot confirm hedge mode (API code {mode.get('code')})")
    contracts = pulse.load_contracts(set(symbols))
    if set(symbols) != set(contracts):
        raise SystemExit(f'Unavailable contracts {set(symbols)-set(contracts)}')
    client = httpx.Client(timeout=8)

    def market(path, params):
        # Retry only idempotent public market reads on a transport failure.
        for attempt in range(2):
            try:
                result = client.get(pulse.BASE + path, params=params).json()
                break
            except httpx.TransportError:
                if attempt:
                    raise
                time.sleep(.25)
        if not CoreLive.ok(result):
            raise ValueError(f'public data error {result.get("code")}')
        return result

    def price(s):
        return float(market('/openApi/swap/v2/quote/price', {'symbol': s})['data']['price'])

    def log(msg):
        print(time.strftime('%FT%TZ', time.gmtime()), msg, flush=True)

    def settled(row):
        # Record the signal timestamp before another fill reuses the set.
        key = row["symbol"] + "|" + row["set_id"]
        record = {k: row[k] for k in ("t","symbol","side","qty","entry","exit","reason","set_id","hold_s")}
        record.update(signal_ms=engine.taken.get(key, 0), estimated_net_usdt=row["pnl"])
        try:
            with (root / "settlements.jsonl").open("a") as out:
                out.write(json.dumps(record) + "\n")
        except OSError as exc:
            log(f"Settlement journal error {type(exc).__name__}")

    def quantity(cand, mult):
        s = cand.symbol
        nonlocal available
        if entry_blocks(engine, armed(), clear, equity, available, checked, len(symbols)):
            return 0., 0.
        def permitted():
            return not entry_blocks(engine, armed(), clear, equity, available, checked, len(symbols))
        reference = engine.lane.entry_opens.get(s)
        if not reference or reference[0] != cand.bar_ms or not 0 <= int(time.time()*1000)-cand.bar_ms <= 30000:
            log(f"ENTRY skip {s} {cand.set.id} missing open or late signal")
            return 0., 0.
        quote = maximum_quote(api, s, engine.sizing_side, permitted)
        if not quote:
            log(f'Maximum leverage unconfirmed or entry blocked for {s} {engine.sizing_side}')
            return 0., 0.
        for attempt in range(2):
            ticker = market('/openApi/swap/v2/quote/bookTicker', {'symbol': s})['data']['book_ticker']
            now = int(time.time()*1000)
            px, detail = entry_price(cand, reference, ticker, now)
            if detail != "stale or invalid quote" or now-cand.bar_ms >= 29000 or not permitted():
                break
        log(f'ENTRY {"quote" if px else "skip"} {s} {cand.set.id} {detail}')
        if not px or not permitted():
            return 0., 0.
        # CoreLive serializes sizing. Concurrent entries cannot reuse this budget.
        qty, reserved = affordable_size(contracts[s], px, equity, available,
            cfg['volumeFactor'], mult, min(4., cfg['coreMaxOrderNotional']),
            engine.sizing_side, quote, engine.cfg.cost)
        if qty == 0:
            log(f'No affordable quantity for {s} {engine.sizing_side}')
        else:
            leverage = quote[engine.sizing_side.lower() + 'Leverage']
            log(f'Confirmed {s} {engine.sizing_side} {leverage}x reserved={reserved:.6f} USDT')
        available -= reserved
        return px, qty

    def armed():
        return (args.live and (root/'ARM').exists() and not (root/'PAUSE-bingx-x01').exists()
                and not (root/'STOP').exists() and not (root/'STOP-bingx-x01').exists())

    engine = CoreLive(api, str(root/'core-lots-bingx-x01.json'), 'G03x',
                      symbols=lambda: symbols, size=lambda *_: 0., entry_size=quantity,
                      fmt_px=lambda s,p: f'{p:.{contracts[s].pprec}f}',
                      fmt_qty=lambda s,q: f'{q:.{contracts[s].qprec}f}',
                      price=price, log=log, on_close=settled, market=market)
    engine.load(cfg)
    engine.lane_precheck = lambda c: slot_check(
        c, contracts[c.symbol], engine.lane.entry_opens.get(c.symbol),
        int(time.time()*1000), min(4., cfg["coreMaxOrderNotional"]))
    engine.lane_quote_check = lambda c: executable_check(
        c, engine.lane.entry_opens.get(c.symbol), market)
    engine.allow_entry_increase = False
    cache = root/'candles'
    cache.mkdir(exist_ok=True)
    for symbol in symbols:
        path = cache / (symbol + '.npy')
        if path.exists():
            bars = np.load(path, allow_pickle=False)
            if (bars.shape == (6,4320) and np.all(np.diff(bars[0]) == 60000)
                    and 60 <= time.time()-bars[0,-1]/1000 < 3600):
                engine.lane.bars[symbol] = Bars(bars[0].astype(np.int64), *bars[1:])
    equity, checked, last = 0., 0., 0.
    saved = 0
    clear = False
    available = 0.
    reads = ThreadPoolExecutor(max_workers=1)
    log(f'Loaded {len(symbols)} contracts and {len(engine.lane.books)} configurations')
    while True:
        try:
            engine.lane.start_minute(int(time.time()*1000))
            if time.time()-checked > 25:
                checked = time.time()
                equity = available = 0.
                clear = False
                snapshot = reads.submit(account_read, api, '/openApi/swap/v2/user/balance')
                orders = account_read(api, OPEN_ORDERS)
                if engine.ok(orders):
                    payload = orders.get('data')
                    rows = payload.get('orders') if isinstance(payload, dict) else payload
                    clear = orders_clear(list(engine.lots.values()), rows)
                result = snapshot.result()
                if engine.ok(result):
                    bal = result['data']['balance']
                    balance, current = float(bal['balance']), float(bal['equity'])
                    equity = min(balance, current) if math.isfinite(balance) and math.isfinite(current) else 0.
                    available = float(bal['availableMargin'])
                    if equity > 0:
                        log(f'ACCOUNT balance={balance} equity={current} available={available}')
            engine.refresh_positions()
            blocked = entry_blocks(engine, armed(), clear, equity, available, checked, len(symbols))
            allow = not blocked
            engine.step(allow_entries=allow)
            if engine.lane.stats['coins'] and time.time()-saved > 300:
                saved = time.time()
                for symbol, b in list(engine.lane.bars.items()):
                    path = cache / (symbol + '.npy')
                    np.save(cache/'temp.npy', np.stack((b.t,b.o,b.h,b.l,b.c,b.v)))
                    os.replace(cache/'temp.npy', path)
            if time.time()-last > 10:
                watchdog(engine.lane.last_progress)
                last = time.time()
                log(json.dumps(dict(lane=engine.lane.stats, allowed=allow, blocked=blocked, lots=len(engine.lots),
                                    protected=sum(bool(l.sl_oid) for l in engine.lots.values()),
                                    foreign=len(engine.foreign), ordersClear=clear, pending=len(engine.pending), errors=engine.stats['errors'])))
        except Exception as exc:
            log(f'cycle error {type(exc).__name__}')
        time.sleep(1)


if __name__ == '__main__':
    main()
