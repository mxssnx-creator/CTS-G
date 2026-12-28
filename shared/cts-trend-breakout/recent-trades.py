"""Public market trades only. One snapshot per symbol, no exchange credentials."""
import concurrent.futures, json, pathlib, sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/"scripts"))
from fetch_audit_market import get

def capture(symbol):
    rows = get('/openApi/swap/v2/quote/trades',symbol=symbol,limit=1000)
    unique = {x['fillId']:x for x in rows}
    return sorted((dict(id=str(x['fillId']),T=int(x['time']),s=symbol,p=x['price'],q=x['qty'])
                   for x in unique.values()),key=lambda x:x['T'])

if __name__ == '__main__':
    folder = pathlib.Path(sys.argv[1])
    symbols = sorted({p.stem for pattern in ('*-USDT.bin','*-USDT.json') for p in folder.glob(pattern)})
    target=pathlib.Path(sys.argv[2]) if len(sys.argv)>2 else None
    if target:
        target.mkdir(parents=True,exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for trades in pool.map(capture,symbols):
            if not trades:
                continue
            if target:
                with (target/(trades[0]["s"]+".ticks.ndjson")).open("a") as out:
                    print(json.dumps(trades),file=out)
            print(json.dumps(trades),flush=True)
