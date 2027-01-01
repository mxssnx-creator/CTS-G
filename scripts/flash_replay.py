#!/usr/bin/env python3
"""Replays the flash Sets (`flash` of a "10s" frame, server/pulse/hour_book.py) over Gate's public 10-second candles, with the engine's own book: one `HourBook.step` per candle.

  python3 scripts/flash_replay.py --data DIR --fetch 202609 202610 --symbols BTC-USDT ETH-USDT ...     # monthly archives into DIR, one float32 array a coin and month
  python3 scripts/flash_replay.py --data DIR [--config '{...}'] [--from 202601] [--to 202612] [--out result.json] [--events events.json]

A signal needs the majors to have moved about two percent within minutes, so only the hours around such moves are stepped (each with the full turnover history before it and until its last
order has closed); between them no Set can open anything. Orders are counted at one volume and as executed; `perEntry` counts a coin's signal once, with the mean of its orders."""
from __future__ import annotations

import argparse
import calendar
import gzip
import http.client
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "pulse"))
import hour_book as hb  # noqa: E402
import hour_live as hl  # noqa: E402

ARCHIVE = "https://gateio-public-data.s3.amazonaws.com/futures_usdt/candlesticks_10s"
CONTRACTS = "https://api.gateio.ws/api/v4/futures/usdt/contracts"
STEP = 10
BEFORE = hb.FLASH_MEAN + 40


def _get(url):
    for turn in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as answer:
                return answer.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                return None
        except (OSError, http.client.HTTPException):                   # a reply that broke off is asked again as well
            pass
        time.sleep(1 + turn)
    raise SystemExit(f"no answer: {url}")


def span(month):
    y, m = int(month[:4]), int(month[4:])
    return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp()) // STEP, calendar.monthrange(y, m)[1] * 86400 // STEP


def path_of(folder, symbol, month):
    return os.path.join(folder, f"{symbol.split('-')[0]}-{month}.npy")


def fetch(folder, symbols, months):
    """Open, high, low, close and turnover in USDT of every 10 seconds; a candle without a trade stands at the close before it with no turnover, before the listing there is none (nan)."""
    size = {c["name"]: float(c["quanto_multiplier"]) for c in json.loads(_get(CONTRACTS))}

    def one(job):
        symbol, month = job
        path, name = path_of(folder, symbol, month), symbol.replace("-", "_")
        if os.path.exists(path):
            return 0
        first, n = span(month)
        parts = [_get(f"{ARCHIVE}/{month}/{name}-{month}.csv.gz")]
        if parts[0] is None:                                           # the month still runs: its days
            parts = [_get(f"{ARCHIVE}/{month}/{name}-{month}{day:02d}.csv.gz") for day in range(1, n * STEP // 86400 + 1)]
            have = [i for i, p in enumerate(parts) if p]
            if have and have[0] and name == "BTC_USDT":              # the archive keeps the last twenty days of a running month only (found 2027-01-01: 1 - 11 December 2026 stood as "not listed yet" for every coin)
                print(f"{month}: no file yet for its days 1 - {have[0]}; fetch the month again once it is over")
        rows = [r.split(b",")[:6] for p in parts if p for r in gzip.decompress(p).splitlines() if r]
        if not rows:
            return 0
        x = np.array(rows, dtype="S24").astype(np.float64)
        at = (x[:, 0] // STEP).astype(np.int64) - first
        x, at = x[(at >= 0) & (at < n)], at[(at >= 0) & (at < n)]
        out = np.full((n, 5), np.nan)
        out[at] = np.c_[x[:, 5], x[:, 3], x[:, 4], x[:, 2], x[:, 1] * x[:, 2] * size.get(name, 1.0)]
        gap = ~np.isfinite(out[:, 3])
        last = np.maximum.accumulate(np.where(gap, -1, np.arange(n)))
        flat = gap & (last >= 0)
        out[flat, :4] = out[last[flat], 3][:, None]
        out[flat, 4] = 0
        np.save(path + ".part.npy", out.astype(np.float32))
        os.replace(path + ".part.npy", path)
        return 1

    with ThreadPoolExecutor(6) as pool:
        print(sum(pool.map(one, [(s, m) for m in months for s in symbols])), "arrays written")


class Tape:
    """One coin's months end to end, read from disk where asked."""

    def __init__(self, folder, symbol, months):
        self.parts = []
        for month in months:
            path = path_of(folder, symbol, month)
            if os.path.exists(path):
                self.parts.append((*span(month), np.load(path, mmap_mode="r")))

    def read(self, a, b):
        out = np.full((b - a, 5), np.nan, np.float64)
        for first, n, rows in self.parts:
            lo, hi = max(a, first), min(b, first + n)
            if lo < hi:
                out[lo - a:hi - a] = rows[lo - first:hi - first]
        return out


def busy(tapes, a, b, slow=False, book=None):
    """The candles at which the majors' median move over one of the flash windows (`slow`: the hour's too), now or up to three minutes ago, is as large as its signal asks for."""
    logs = np.stack([np.log(tapes[s].read(a, b)[:, 3]) for s in hb.FLASH_MAJORS if s in tapes])
    hot = np.zeros(b - a, bool)
    rush = any(x.group == 11 for x in book.sets) if book is not None else False
    for k, least in {**{row[1]: hb.FLASH_MARKET * 0.999 for row in hb.FLASH}, **({6: hb.RUSH[0][2] / 100 * 0.999} if rush else {}), **({row[1]: hb.SLOW_MARKET * 0.999 for row in hb.SLOW} if slow else {})}.items():
        moved = np.full(logs.shape, np.nan)
        moved[:, k:] = logs[:, k:] - logs[:, :-k]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")                          # a candle at which none of them traded
            hot |= np.nan_to_num(np.abs(np.nanmedian(moved, 0))) >= least
    at = np.flatnonzero(hot)
    out = np.zeros(b - a, bool)
    for shift in range(max(hb.FLASH_AGO) + 1):
        out[at[at + shift < b - a] + shift] = True
    return np.flatnonzero(out) + a


def run(folder, months, config, symbols=None, log=print, book=None):
    names = symbols or sorted({f.split("-")[0] + "-USDT" for f in os.listdir(folder) if f.endswith(".npy")})
    tapes = {s: t for s in names for t in (Tape(folder, s, months),) if t.parts}
    book = book or hb.HourBook({**config, "tf": "10s", "enabled": True}, 0.0012)
    slow = any(s.signal == hb.SLOW_AT for s in book.sets)
    first, end = span(months[0])[0], sum(span(months[-1]))
    hot = np.concatenate([busy(tapes, max(first, a - 200), min(end, a + 200000), slow, book) for a in range(first, end, 200000)])
    hot = np.unique(hot[hot >= first + BEFORE])
    closed, opened, k, t = [], [], 0, time.time()
    while k < len(hot):
        a = int(hot[k])
        while k + 1 < len(hot) and hot[k + 1] - hot[k] <= hb.FLASH_HOLD:
            k += 1
        last, k = int(hot[k]), k + 1
        rows = {}
        for s, tape in tapes.items():
            got = tape.read(a - BEFORE, min(end, last + hb.FLASH_HOLD + 2))
            if np.isfinite(got[:BEFORE + 1, 3]).all():
                rows[s] = got
                book.seed(s, [[a - BEFORE + i, r[0], r[1], r[2], r[3], r[4] / r[3]] for i, r in enumerate(got[:BEFORE].tolist())])
            else:
                book.forget(s)
        hotter = set(hot[(hot >= a) & (hot <= last)].tolist())
        lists = {s: got[BEFORE:].tolist() for s, got in rows.items()}
        for at in range(a, min(end, last + hb.FLASH_HOLD + 2)):
            who = lists if at <= last else [s for s in lists if book.holds(s)]
            if not who:
                break
            new, done = book.step(at, {s: (r[0], r[1], r[2], r[3], r[4] / r[3]) for s in who for r in (lists[s][at - a],) if r[3] == r[3]}, None if at in hotter else {s for s in who if book.holds(s)})      # an order that is open may still get its Block adds; there is no signal outside the busy candles
            opened += new
            closed += done
        for s in list(book.bars):
            book.forget(s)
    log(f"{len(tapes)} coins, {len(opened)} orders opened, {len(closed)} closed, {len(hot)} busy candles, {time.time() - t:.0f} s")
    return book, opened, closed


def pf(nets):
    gain, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    return round(gain / loss, 3) if loss > 0 else None


def figures(book, closed, executed):
    rows = [r for r in closed if r.volume or not executed]
    share = lambda r: book.share_of(r.set_i)
    size = lambda r: r.volume * (1 + r.raised) * share(r) if executed else 1.0
    adds = lambda r: [x * much * r.volume * share(r) for _, _, x, much in r.sizes if much] if executed else []      # the Block sizes that were made
    whole = lambda r: r.net * size(r) + sum(adds(r))
    hours, days, entry = {}, {}, {}
    for r in rows:
        hours[r.exit_hour // 360] = hours.get(r.exit_hour // 360, 0.0) + whole(r)
        days[r.entry_hour // 8640] = days.get(r.entry_hour // 8640, 0.0) + whole(r)
        entry.setdefault((r.symbol, r.entry_hour, book.sets[r.set_i].side), []).append(r.net)
    total = peak = draw = 0.0
    for h in sorted(hours):
        total += hours[h]
        peak = max(peak, total)
        draw = max(draw, peak - total)
    return {"orders": len(rows), "pf": pf([x for r in rows for x in (r.net * size(r), *adds(r))]), "wins": round(sum(r.net > 0 for r in rows) / max(1, len(rows)), 3), "signals": len(entry), "perEntry": pf([sum(v) / len(v) for v in entry.values()]),
            "hours": len(hours), "positiveHours": round(sum(x > 0 for x in hours.values()) / max(1, len(hours)), 3), "days": len(days), "positiveDays": round(sum(x > 0 for x in days.values()) / max(1, len(days)), 3),
            "adds": sum(len(adds(r)) for r in rows), "net": round(total, 3), "drawdown": round(draw, 3)}


def as_live(book, closed, rate=2.4, hand=5.0, each=0.7, late=2.0):
    """What of the executed orders a venue takes: the positions of every candle, bundled as the frame says (`bundle`), Block adds before entries, coin by coin in turn, the largest target first, while the client's request budget lasts (BingX: `rate` order
    requests a second, `hand` of them saved up; a position is a fifth of an entry request and half of one with its stop and target). `late`: seconds after the candle's close its orders are known. What does not open within
    the frame's twenty seconds never does. Figures of the positions that opened, `late` those that did not."""
    due, sets = {}, book.sets
    for r in closed:
        if r.volume:
            s, k = sets[r.set_i], book.share_of(r.set_i)
            for at, add, volume, net in ((r.entry_hour, 0.0, r.volume * (1 + r.raised) * k, r.net), *((at, size, r.volume * much * k, net) for size, at, net, much in r.sizes if much)):
                got = due.setdefault(at, {}).setdefault((r.symbol, s.side, add > 0, s.step, s.stop, r.entry_hour, add), [0.0, net, r.exit_hour])
                got[0] += volume
    waiting, opened, lost, left, now, asked = [], [], 0, hand, 0.0, 0
    candles = sorted(due)
    for k, at in enumerate(candles):
        rows = sorted(due[at].items())
        asked += len(rows)
        turns, start = {}, (at + 1) * STEP + late
        for i, volume, _ in sorted(hb.packed([(key[:3], key[3], key[4], got[0]) for key, got in rows], book.bundle, book.cost), key=lambda x: (-rows[x[0]][0][3], rows[x[0]][0][4], x[0])):
            coin = rows[i][0][0], rows[i][0][2]
            waiting.append((turns.setdefault(coin, 0 if coin[1] else hl.ADDS_FIRST), coin[0], at, i, volume, rows[i][0][3], rows[i][1][1], rows[i][1][2]))
            turns[coin] += 1
        waiting.sort()
        left, now = min(hand, left + (max(start, now) - now) * rate), max(start, now)
        until = (candles[k + 1] + 1) * STEP + late if k + 1 < len(candles) else math.inf
        while waiting and now < until:
            row = waiting.pop(0)
            if now > (row[2] + 1) * STEP + hl.FLASH_FRESH_S:
                lost += 1
                continue
            if left < each:
                now, left = now + (each - left) / rate, each
            left -= each
            opened.append(row)
    hours, steps = {}, {}
    for _, _, _, _, volume, step, net, end in opened:
        hours[end // 360] = hours.get(end // 360, 0.0) + volume * net
        steps.setdefault(step, []).append(volume * net)
    total = peak = draw = 0.0
    for h in sorted(hours):
        total += hours[h]
        peak = max(peak, total)
        draw = max(draw, peak - total)
    return {"asked": asked, "positions": len(opened), "late": lost + len(waiting), "pf": pf([x for v in steps.values() for x in v]), "hours": len(hours), "positiveHours": round(sum(x > 0 for x in hours.values()) / max(1, len(hours)), 3),
            "net": round(total, 3), "drawdown": round(draw, 3), "steps": {n: [len(v), pf(v)] for n, v in sorted(steps.items())}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--fetch", nargs="+", metavar="YYYYMM")
    ap.add_argument("--symbols", nargs="+")
    ap.add_argument("--config", default='{"flash": {}}')
    ap.add_argument("--from", dest="first", default="")
    ap.add_argument("--to", dest="last", default="999999")
    ap.add_argument("--out")
    ap.add_argument("--keep", metavar="FOLDER", help="write the book with its results into this folder (the engine's `hours` folder), so an engine with --overlay starts with them")
    ap.add_argument("--overlay", help="take the 10-second frame, and the cost, from this overlay instead of --config")
    a = ap.parse_args()
    if a.fetch:
        os.makedirs(a.data, exist_ok=True)
        return fetch(a.data, a.symbols or list(hb.FLASH_MAJORS), a.fetch)
    months = sorted({f[:-4].split("-")[-1] for f in os.listdir(a.data) if f.endswith(".npy")})
    months = [m for m in months if a.first <= m <= a.last]
    live = None
    if a.overlay or a.keep:
        with open(a.overlay) as f:
            overlay = json.load(f)
        engine = hl.HourLive(a.keep or "", None)
        engine.configure(hl.for_account(overlay["hourSets"], 0.0, {}), float(overlay.get("positionCostPct", 0.12)) / 100)
        live = engine.frames[-STEP]
    book, _, closed = run(a.data, months, json.loads(a.config), a.symbols, book=live and live.book)
    if a.keep:
        live._keep()
    steps = sorted({s.step for s in book.sets})
    out = {"months": months, "all": figures(book, closed, False), "executed": figures(book, closed, True), "live": as_live(book, closed),
           "steps": {f"{'long' if side > 0 else 'short'} {n}": figures(book, [r for r in closed if book.sets[r.set_i].step == n and book.sets[r.set_i].side == side], False) for side in (1, -1) for n in steps},
           "executedSteps": {n: figures(book, [r for r in closed if book.sets[r.set_i].step == n], True) for n in steps}}
    print(json.dumps(out, indent=1))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
