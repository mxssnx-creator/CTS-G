"""Public market trades only. One snapshot per symbol, no exchange credentials."""
import concurrent.futures, json, pathlib, sys
import httpx

def capture(symbol):
    r = httpx.get('https://open-api.bingx.com/openApi/swap/v2/quote/trades',
                  params={'symbol':symbol,'limit':1000},timeout=20)
    r.raise_for_status()
    rows = r.json()['data']
    unique = {x['fillId']:x for x in rows}
    return sorted((dict(T=int(x['time']),s=symbol,p=x['price'],q=x['qty'])
                   for x in unique.values()),key=lambda x:x['T'])

if __name__ == '__main__':
    folder = pathlib.Path(sys.argv[1])
    symbols = sorted(p.stem for p in folder.glob('*-USDT.bin'))
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for trades in pool.map(capture,symbols):
            print(json.dumps(trades),flush=True)
