"""Local screened x01 worker. Starts in monitor mode unless explicitly armed."""
import argparse
import json
import math
import os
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
    unit = max(equity * factor, contract.min_usdt * 1.01, contract.min_qty * px)
    qty = min(math.ceil(unit * mult / px / contract.step), math.floor(limit / px / contract.step))
    qty = round(qty * contract.step, contract.qprec)
    return qty if qty >= contract.min_qty and contract.min_usdt <= qty * px <= limit else 0.


def entry_blocks(engine, armed, clear, equity, floor, available, checked, expected):
    now = time.time()
    gates = {
        "disarmed": not armed,
        "orders": not clear,
        "equity": not (math.isfinite(equity) and equity >= floor > 0),
        "margin": not (math.isfinite(available) and available >= 4),
        "staleBalance": now - checked > 40,
        "pending": bool(engine.pending),
        "foreign": bool(engine.foreign),
        "stalePositions": now - engine._held_at / 1000 >= 30,
        "history": engine.lane.stats['coins'] != expected,
    }
    return [reason for reason, blocked in gates.items() if blocked]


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
    if (len(symbols) != 150 or len(set(symbols)) != 150 or set(cfg["symbols"]) != set(symbols) or cfg['coreMaxLots'] != 2 or cfg['coreMinuteSets']
            or cfg['hourSets']['enabled'] or cfg['laneBook']['profile'] != 'x01_screen'):
        raise SystemExit('Unexpected live profile')
    creds = json.loads(Path(os.environ['PULSE_CREDENTIAL_FILE']).read_text())
    api = FastBingX(creds['api_key'], creds['api_secret'], ErrorLog(str(root/'errors.jsonl')), base=pulse.BASE)
    for delay in (0, 1, 3):
        time.sleep(delay)
        mode = api.get('/openApi/swap/v1/positionSide/dual')
        if mode.get('code') != -1:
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

    def quantity(s, px, mult):
        if entry_blocks(engine, armed(), clear, equity, floor, available, checked, len(symbols)):
            return 0.
        return size(contracts[s], px, equity, cfg['volumeFactor'], mult, min(4., cfg['coreMaxOrderNotional']))

    def armed():
        return (args.live and (root/'ARM').exists() and not (root/'PAUSE-bingx-x01').exists()
                and not (root/'STOP').exists() and not (root/'STOP-bingx-x01').exists())

    engine = CoreLive(api, str(root/'core-lots-bingx-x01.json'), 'G03x',
                      symbols=lambda: symbols, size=quantity,
                      fmt_px=lambda s,p: f'{p:.{contracts[s].pprec}f}',
                      fmt_qty=lambda s,q: f'{q:.{contracts[s].qprec}f}',
                      price=price, log=log, on_close=lambda row: log('settled'), market=market)
    engine.load(cfg)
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
    floor = available = 0.
    log(f'Loaded {len(symbols)} contracts and {len(engine.lane.books)} configurations')
    while True:
        try:
            if time.time()-checked > 25:
                checked = time.time()
                equity = available = 0.
                clear = False
                orders = api.get(OPEN_ORDERS)
                if engine.ok(orders):
                    owned = {oid for lot in engine.lots.values() for oid in (lot.sl_oid, lot.tp_oid) if oid}
                    rows = (orders.get('data') or {}).get('orders')
                    clear = isinstance(rows, list) and all(str(r.get('orderId')) in owned for r in rows)
                result = api.get('/openApi/swap/v2/user/balance')
                if engine.ok(result):
                    bal = result['data']['balance']
                    equity = min(float(bal['balance']), float(bal['equity']))
                    if not floor and equity > 0:
                        path = root/'equity-floor'
                        if not path.exists():
                            path.write_text(str(equity * .97))
                        floor = float(path.read_text())
                    available = float(bal['availableMargin'])
            blocked = entry_blocks(engine, armed(), clear, equity, floor, available, checked, len(symbols))
            allow = not blocked
            engine.step(allow_entries=allow)
            if engine.lane.stats['coins'] and time.time()-saved > 300:
                saved = time.time()
                for symbol, b in list(engine.lane.bars.items()):
                    path = cache / (symbol + '.npy')
                    np.save(cache/'temp.npy', np.stack((b.t,b.o,b.h,b.l,b.c,b.v)))
                    os.replace(cache/'temp.npy', path)
            if time.time()-last > 10:
                last = time.time()
                log(json.dumps(dict(lane=engine.lane.stats, allowed=allow, blocked=blocked, lots=len(engine.lots),
                                    protected=sum(bool(l.sl_oid) for l in engine.lots.values()),
                                    foreign=len(engine.foreign), ordersClear=clear, pending=len(engine.pending), errors=engine.stats['errors'])))
        except Exception as exc:
            log(f'cycle error {type(exc).__name__}')
        time.sleep(1)


if __name__ == '__main__':
    main()
