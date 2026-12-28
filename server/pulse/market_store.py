"""Public BingX data only. Share the request budget and closed bars across local workers."""
import math
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from email.utils import parsedate_to_datetime

MINUTE = 60000
RATE_CODES = {418,429,100410,100421,109421,109429,100429,101209}


@contextmanager
def database():
    path = Path(os.environ.get("CTS_MARKET_DB", Path.home()/".cache"/"cts-g"/"market-v1.sqlite"))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS budget(id INTEGER PRIMARY KEY, ready REAL, cooldown REAL)")
        db.execute("INSERT OR IGNORE INTO budget VALUES(1,0,0)")
        db.execute("""CREATE TABLE IF NOT EXISTS minutes(symbol TEXT,t INTEGER,o REAL,h REAL,l REAL,c REAL,v REAL,
                    PRIMARY KEY(symbol,t)) WITHOUT ROWID""")
        db.commit()
        yield db
        db.commit()
    finally:
        db.close()


def throttle(delay=None):
    """Retry-After seconds or HTTP date. A shorter refusal never clears a previous ban."""
    try:
        seconds = float(delay)
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(str(delay)).timestamp()-time.time()
        except (ValueError,TypeError,OverflowError):
            seconds = 10
    with database() as db:
        db.execute("UPDATE budget SET cooldown=max(cooldown,?)",(time.time()+max(10,seconds),))


def acquire():
    # 12/s aggregate, no burst. Check again at dispatch after a sibling's refusal.
    with database() as db:
        while True:
            db.execute("BEGIN IMMEDIATE")
            ready, cool = db.execute("SELECT ready,cooldown FROM budget").fetchone()
            now = time.time()
            if now < cool:
                raise TimeoutError(f"BingX public cooldown until {cool:.2f}")
            if now >= ready:
                db.execute("UPDATE budget SET ready=?", (now+1/12,))
                return
            db.rollback()
            time.sleep(ready-now)


def missing(start, end, times):
    cursor = start
    for t in sorted(times):
        if cursor < t:
            yield cursor,t
        cursor = t+MINUTE
    if cursor < end:
        yield cursor,end


def history(symbol,start,end,fetch,allow_short=False):
    """Half-open UTC milliseconds. Commit each valid page, even if a later page fails."""
    if start%MINUTE or end%MINUTE or start>=end or end>int(time.time()*1000):
        raise ValueError("closed minute boundaries required")
    with database() as db:
        found = {r[0]:list(r) for r in db.execute(
            "SELECT t,o,h,l,c,v FROM minutes WHERE symbol=? AND t>=? AND t<?",(symbol,start,end))}
        for first,last in missing(start,end,found):
            for cursor in range(first,last,1000*MINUTE):
                stop=min(last,cursor+1000*MINUTE)
                page={}
                for r in fetch("/openApi/swap/v3/quote/klines",symbol=symbol,interval="1m",
                               startTime=cursor,endTime=stop-1,limit=(stop-cursor)//MINUTE):
                    t=int(r["time"])
                    if not cursor<=t<stop:
                        continue
                    o,h,l,c,v=(float(r[k]) for k in ("open","high","low","close","volume"))
                    if t%MINUTE or not math.isfinite(o+h+l+c+v) or not (0<l<=min(o,c)<=max(o,c)<=h and v>=0):
                        raise ValueError(f"{symbol}: invalid candle {t}")
                    row=[t,o,h,l,c,v]
                    if t in page and page[t]!=row:
                        raise ValueError("conflicting duplicate candle")
                    page[t]=row
                db.executemany("INSERT OR IGNORE INTO minutes VALUES(?,?,?,?,?,?,?)",
                               ((symbol,*r) for r in page.values()))
                db.commit()
                found.update(page)
    if len(found)!=(end-start)//MINUTE:
        if allow_short and found and max(found)==end-MINUTE and len(found)==(end-min(found))//MINUTE:
            return [found[t] for t in sorted(found)]
        raise ValueError(f"{symbol}: incomplete minute series")
    return [found[t] for t in range(start,end,MINUTE)]


def closed_page(api, path, extra, boundary):
    """Match Pulse's history page contract, including short listing histories."""
    symbol = extra["symbol"]
    end = min(boundary, int(extra.get("endTime",boundary-1))+1)
    start = end-int(extra["limit"])*MINUTE

    def request(endpoint, **params):
        body = api.public(endpoint,params)
        if body.get("error") or str(body.get("code"))!="0" or not isinstance(body.get("data"),list):
            raise OSError("market history unavailable")
        return body["data"]

    try:
        rows = history(symbol,start,end,request,allow_short=True)
        return path,extra,dict(code=0,data=[dict(zip(("time","open","high","low","close","volume"),r)) for r in rows])
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        return path,extra,dict(error=True,code=-1,msg=type(exc).__name__)


class TickMinute(list):
    """OHLCV with optional observed millisecond price ranges, no generated ticks."""


def attach_ticks(path, symbol, bars, times):
    import json
    if not Path(path).exists():
        return 0
    count=0
    with open(path) as stream:
        for line in stream:
            events=json.loads(line)
            if not events:
                continue
            first,last=events[0]["T"]//MINUTE,events[-1]["T"]//MINUTE
            previous=0
            seen=set()
            groups={}
            for e in events:
                t=e["T"]
                if not isinstance(t,int) or t<previous or e["s"]!=symbol or e["id"] in seen:
                    raise ValueError("wrong market, duplicate ID or unordered ticks")
                seen.add(e["id"])
                previous=t
                price,qty=float(e["p"]),float(e["q"])
                if not math.isfinite(price+qty) or min(price,qty)<=0:
                    raise ValueError("invalid tick")
                minute=t//MINUTE
                if first<minute<last:
                    groups.setdefault(minute,[]).append((t,price,qty))
            for minute,rows in groups.items():
                i=(minute*60-times[0])//60
                if i<0 or i>=len(times) or times[i]!=minute*60:
                    continue
                prices=[p for _,p,_ in rows]
                expected=[prices[0],max(prices),min(prices),prices[-1],math.fsum(q for _,_,q in rows)]
                if not all(math.isclose(x,y,rel_tol=1e-10) for x,y in zip(expected,bars[i])):
                    continue
                ticks=[]
                for t,p,_ in rows:
                    if ticks and ticks[-1][0]==t:
                        _,lo,hi=ticks[-1]
                        ticks[-1]=(t,min(lo,p),max(hi,p))
                    else:
                        ticks.append((t,p,p))
                if hasattr(bars[i],"ticks"):
                    if bars[i].ticks!=ticks:
                        raise ValueError("conflicting tick snapshots")
                    continue
                bars[i]=TickMinute(bars[i])
                bars[i].ticks=ticks
                count+=1
    return count
