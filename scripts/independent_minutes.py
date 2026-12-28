"""Load a separate 84-day USD-M minute panel from verified monthly archives."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import subprocess
import sys
import time
import zipfile
import numpy as np

SYMBOLS = 'ADA AVAX BCH BNB BTC DOGE ETH LINK SOL XRP'.split()
WIDE = sorted(SYMBOLS+'1000BONK 1000PEPE AAVE ARB ENA INJ LTC NEAR ONDO OP STRK SUI TAO UNI WIF WLD ZEC'.split())
BASE = 'https://data.binance.vision/data/futures/um/monthly/klines'
START = int(datetime(2025,4,1,tzinfo=timezone.utc).timestamp()*1000)
MINUTES = 84*1440


def fetch(folder,symbol,month):
    pair = symbol+'USDT'
    name = f'{pair}-1m-2025-{month:02d}.zip'
    path = folder/name
    for filename in (name+'.CHECKSUM',name):
        target = folder/filename
        if not target.exists():
            tmp = target.with_suffix(target.suffix+'.tmp')
            subprocess.run(['curl','-fsSL','--retry','2','--max-time','90',
                            f'{BASE}/{pair}/1m/{filename}','-o',str(tmp)],check=True)
            tmp.replace(target)
            time.sleep(.4)
    checksum,source = (folder/(name+'.CHECKSUM')).read_text().split()
    if source!=name or hashlib.sha256(path.read_bytes()).hexdigest()!=checksum:
        raise ValueError(f'Checksum failed for {name}')
    with zipfile.ZipFile(path) as archive, archive.open(path.stem+'.csv') as stream:
        if stream.readline().strip().split(b',')[:6]!=[b'open_time',b'open',b'high',b'low',b'close',b'volume']:
            raise ValueError(f'Unexpected header in {name}')
        return np.loadtxt(stream,delimiter=',',usecols=range(6))


def prepare(folder,symbols=SYMBOLS):
    folder = Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    def load(symbol):
        bars = np.vstack([fetch(folder,symbol,m) for m in (4,5,6)])[:MINUTES]
        if not np.array_equal(bars[:,0],START+60000*np.arange(MINUTES)):
            raise ValueError(f'Incomplete or misordered minutes for {symbol}')
        dest = folder/f'{symbol}-USDT.bin'
        bars.astype('<f8').tofile(dest.with_suffix('.tmp'))
        dest.with_suffix('.tmp').replace(dest)
        print(symbol,flush=True)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(load,symbols))


if __name__=='__main__':
    prepare(sys.argv[1],WIDE if '--wide' in sys.argv else SYMBOLS)
