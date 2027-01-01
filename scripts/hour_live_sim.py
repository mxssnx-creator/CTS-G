#!/usr/bin/env python3
"""The volume-shock Sets through the real trader: recorded hourly candles, a stub venue that fills market orders at the candle's close and stops / targets inside the candle, and every
position the trader opened and closed compared with the order the replay has for it (entry, exit, reason). Nothing leaves the process.

    python3 -B scripts/hour_live_sim.py --data DIR [--data DIR] [--symbols 80] [--hours 1500] [--restart 0.5] [--tf 5]

Prints: positions, those that differ from the replay, the PF of both on the same positions, what was not opened and why, and the time per hour."""
import argparse, collections, glob, json, math, os, random, re, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["CTSG_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="hour-live-")
os.environ.setdefault("PULSE_CONN", "bingx-x02")
sys.path[:0] = [os.path.join(ROOT, "server", "pulse"), os.path.join(ROOT, "scripts", "regression")]
import hour_book as hb   # noqa: E402
import hour_live as hl   # noqa: E402
import trader as T       # noqa: E402
from exec_mirror import HedgeVenue   # noqa: E402

pt = T.pt
real_time = time.time
clock = [0.0]
TF, SEC = 60, 3600


class Venue(HedgeVenue):
    def __init__(self, history):
        super().__init__()
        self.history, self.at, self.prices = history, {s: {r[0]: r for r in rows} for s, rows in history.items()}, {}
        self.px = self.prices                                      # the trader reads its stream's prices from here

    def _fill(self, row, px, share=1.0):
        super()._fill(row, px if row["type"] != "MARKET" else self.prices[row["symbol"]], share)

    def get(self, path, extra=None):
        for key, q in self.net.items():
            self.net[key] = round(q, 6)                                   # the lot step: a venue holds no rest below it (3e-09 of a float sum read as a foreign position)
        out = super().get(path, extra)
        if path.endswith("/user/positions"):
            for row in out["data"]:
                row["avgPrice"] = str(self.prices[row["symbol"]])
        if path.endswith("/user/balance"):
            return {"code": 0, "data": {"balance": {"equity": "1000000", "balance": "1000000", "availableMargin": "1000000"}}}
        return out

    def delete(self, path, extra=None):
        self._spend()
        if str(extra["orderId"]) not in self.orders:                      # cancelled hours ago and forgotten here
            return {"code": 109421, "msg": "order not exist"}
        return super().delete(path, extra)

    def gather_public(self, reqs, timeout=4.0):
        out = []
        for path, e in reqs:
            if not path.endswith("/quote/klines") or e.get("interval") != hb.label(TF):
                out.append((path, e, {"code": 0, "data": []}))
                continue
            a, b = int(e["startTime"]) // (SEC * 1000), int(e["endTime"]) // (SEC * 1000)
            at = self.at[e["symbol"]]
            out.append((path, e, {"code": 0, "data": [{"time": h * SEC * 1000, "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]}
                                                      for h in range(a, b + 1) if (h + 1) * SEC <= clock[0] for r in (at.get(h),) if r]}))
        return out

    def _spend(self):
        """A ten-second candle is over soon: an order request takes its share of the client's budget (2.4 a second, 5 in hand) and 0.1 s for the answer."""
        if TF < 0:
            self.budget = min(5.0, self.budget + max(0.0, clock[0] - self.spent) * 2.4) - 1
            self.spent = clock[0]
            clock[0] += 0.1 + max(0.0, -self.budget / 2.4)
            self.until(int(clock[0] // SEC) - 1)                          # prices go on while the orders are on their way

    budget, spent, done, trader = 5.0, 0.0, None, None

    def until(self, hour):
        """Every candle that has closed since the last one, in turn."""
        self.done = hour - 1 if self.done is None else self.done
        while self.done < hour:
            self.done += 1
            self.candle(self.done)
            if self.trader is not None:
                self.trader.px.update(self.prices)

    def post(self, path, body):
        self._spend()
        return super().post(path, body)

    def batch_cancel(self, symbol, ids):
        self._spend()
        return {i for i in ids if HedgeVenue.delete(self, "", {"orderId": i})["code"] == 0 if i in self.orders}

    def batch_place(self, orders):
        self._spend()
        self.batches.append(list(orders))
        rows = []
        for o in orders:
            row = self._new(o)
            if o["type"] == "MARKET":
                self._fill(row, 0.0)
            rows.append({"orderId": row["orderId"], "clientOrderId": row["clientOrderId"], "symbol": row["symbol"], "code": 0})
        return {"code": 0, "data": {"orders": rows}}

    def candle(self, hour):
        """The working stops and targets this candle reaches: the stop first, a gap at the open."""
        rows = {s: v[hour] for s, v in self.at.items() if hour in v}
        fills = 0
        for want in ("STOP", "TAKE"):
            for oid, o in list(self.orders.items()):
                if o["status"] != "NEW" or not o["type"].startswith(want) or o["symbol"] not in rows:
                    continue
                _, op, hi, lo, _, _ = rows[o["symbol"]]
                level, long = float(o["stopPrice"]), o["positionSide"] == "LONG"
                hit = (lo <= level) if long == (want == "STOP") else (hi >= level)
                if hit:
                    gap = (op <= level) if long == (want == "STOP") else (op >= level)
                    self.trigger(oid, op if gap else level)
                    fills += 1
        for oid in [k for k, o in self.orders.items() if o["status"] == "CANCELED"]:
            del self.orders[oid]
        self.prices.update({s: r[4] for s, r in rows.items()})
        return fills


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", action="append", required=True)
    ap.add_argument("--symbols", type=int, default=80)
    ap.add_argument("--hours", type=int, default=1500)
    ap.add_argument("--restart", type=float, default=0.5, help="part of the test after which the trader is replaced by a new process on the same files (0 = never)")
    ap.add_argument("--config", default="{}", help="hourSets keys as JSON")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--lots", action="store_true", help="contracts with the lots and the smallest order of a real venue, not finer ones; the quantities are compared either way")
    ap.add_argument("--tf", type=int, default=60, choices=hb.FRAMES, help="minutes a candle, --tf=-10 for ten seconds; --config is then that frame's keys, --hours counts its candles")
    a = ap.parse_args()
    global TF, SEC
    TF, SEC = a.tf, hb.seconds(a.tf)
    read, beat, wait = (5.0, 0.5, 10.0) if TF > 0 else (0.1, 0.1, 2.1)      # of a ten-second candle the reads and cycles take their share
    files = {os.path.basename(f): f for d in reversed(a.data) for f in glob.glob(os.path.join(d, "*.json"))}
    history = {n[:-5]: hb.hourly(json.load(open(f)), TF) for n, f in sorted(files.items())[:a.symbols]}
    end = max(r[-1][0] for r in history.values())
    start = end - a.hours
    names = sorted(history)
    cfg = json.load(open(os.path.join(ROOT, "server", "pulse", "overlay-bingx-x02.json")))
    cfg.update({k: False for k in cfg if k.startswith("strat") and k not in ("stratBlock",)})
    cfg.update(execAllSets=True, stageLastN={"enabled": True}, hourSets={**json.loads(a.config), "enabled": True} if TF == 60 else {"enabled": True, "frames": [{**json.loads(a.config), "tf": TF if TF > 0 else hb.label(TF)}]}, symbols=names, symbolCap=0, symbolsDynamic=False, targetNotional=100.0, sizePctOfBalance=0, sizeMaxNotional=1e9, volumeFactor=1.0)
    runtime = os.environ["CTSG_RUNTIME_DIR"]
    path = os.path.join(runtime, "overlay.json")
    json.dump(cfg, open(path, "w"))
    pt.OVERLAY_PATH, pt.SYMBOLS[:], pt.dump_cts_settings = path, names, dict
    pt.BLOCK_PATH, pt.LEV_PATH, pt.OPEN_PATH, pt.TRADES_PATH = (os.path.join(runtime, x) for x in ("block.json", "lev.json", "open.json", "trades.jsonl"))
    pt.EQ_MIN = 0
    time.time, time.sleep = (lambda: clock[0]), (lambda s: clock.__setitem__(0, clock[0] + s))          # a wait passes on the simulated clock
    venue = Venue(history)
    if TF < 0:
        venue.TRAIL_BATCH = venue.ENTRY_BATCH = 5                         # as at BingX: five orders a request
        venue.LISTS_FIRED_ORDERS = True
    coarse = random.Random(5)
    def contract(s):
        if not a.lots:
            return pt.Contract(s, 1e-6, 1e-6, 6, 10, 0.0001, 150)
        step = 10.0 ** math.floor(math.log10(coarse.uniform(0.1, 2.5) / history[s][-1][4]))      # as at BingX: a lot is worth a cent to two dollars, nothing under two dollars
        return pt.Contract(s, step, step, max(0, -int(math.floor(math.log10(step)))), 10, 2.0, 150)
    contracts = {s: contract(s) for s in names}

    def boot():
        p = pt.Pulse(venue, contracts)
        pt.SYMBOLS[:] = names
        p.halted, p.available, p.equity, p.boot_ts = False, *([1e5] * 2 if a.lots else [1e6] * 2), 0.0
        p.hours.pause = lambda s: time.sleep(s)
        p.closed = type(p.closed)(p.closed, maxlen=20000)                      # the engine keeps its last 80 closes; a fall of the whole market closes more than that within one step
        p.hours.configure(cfg["hourSets"], pt.cost_as_frac(p.position_cost_pct))
        for frame in p.hours.frames.values():
            frame.pause = p.hours.pause
            if TF < 0:
                venue.trader = p
                frame.fetch = venue.gather_public                          # recorded candles, not Gate's
        return p

    clock[0] = start * SEC + wait
    venue.prices.update({s: next((r[4] for r in reversed(rows) if r[0] < start), rows[0][4]) for s, rows in history.items()})
    def book_of(q):
        return q.hours if TF == 60 else q.hours.frames[TF]

    p = boot()
    live, began, worst, slow, due, most, behind, errors = {}, real_time(), 0.0, 0.0, 0, 0, 0, collections.Counter()
    def audit(when):
        """Every open position has its own working stop at the venue: its side and direction, its quantity, its level; every working control order belongs to one open position."""
        used = set()
        for x in p.open.values():
            for oid, kind, level in ((x.sl_oid, "STOP", x.sl), (x.tp_oid, "TAKE", x.tp)):
                o = venue.orders.get(str(oid or "")) or {}
                if kind == "TAKE" and not oid:
                    if p.wants_tp(x):
                        faults[f"{when}: no target"] += 1
                    continue
                used.add(str(oid))
                audited[0] += 1
                if TF < 0 and o.get("status") == "FILLED":               # it has left at the venue, the book hears of it in the next candle
                    faults["(no fault) a filled exit not booked yet"] += 1
                    continue
                for what, bad in (("not working", o.get("status") != "NEW"), ("type", not str(o.get("type")).startswith(kind)), ("symbol or direction", (o.get("symbol"), o.get("positionSide")) != (x.symbol, x.side)),
                                  ("order side", o.get("side") != ("SELL" if x.side == "LONG" else "BUY")), ("quantity", abs(float(o.get("quantity") or o.get("origQty") or 0) - x.qty) > 2e-6),
                                  ("level", abs(float(o.get("stopPrice") or 0) / level - 1) > 2e-3 if level else True)):
                    if bad:
                        faults[f"{when}: {kind} {what}"] += 1
                        if len(shown) < 8:
                            shown.append((hour, when, kind, what, x.symbol, x.set_id, x.qty, level, dict(o)))
                        break
        used |= {oid for ids in p.__dict__.get("_leftover", {}).values() for oid in ids} | {str(x.sec_sl_oid) for x in p.open.values()}      # old ones waiting for their cancel
        for oid, o in venue.orders.items():
            if o["status"] == "NEW" and str(o["type"]).startswith(("STOP", "TAKE")) and oid not in used:
                faults[f"{when}: a control order without a position"] += 1

    sizes, ones = {}, []
    faults, audited, shown = collections.Counter(), [0], []
    for hour in range(start - 1, end + 1):
        t0 = real_time()
        clock[0] = max(clock[0], (hour + 1) * SEC + wait)
        if hour >= start:
            venue.until(hour)
        if a.restart and hour == start + int(a.hours * a.restart):
            live.update({(x.symbol, x.set_id): x for x in p.closed if x.set_id})
            before = {k: (v.qty, v.sl) for k, v in p.open.items()}
            p = boot()
            lost = len(before) - len(p.open)
            errors["positions lost by the restart"] += max(0, lost)
        p.px.update(venue.prices)
        p.last_px = dict(venue.prices)
        for _ in range(6):                                               # an empty answer of the venue is believed only after several reads
            p.adopt_exchange_positions()
            clock[0] += read
        book_of(p).tick(names, clock[0])
        still, over = 0, (hour + 2) * SEC + wait - 1.5
        for n in range(2000):                                            # the trader's own cycles, at its own pace of order changes, until every stop stands
            sent = venue.next
            p.manage()
            still = still + 1 if venue.next == sent else 0
            if TF < 0 and (clock[0] > over or still > 7):                # the next candle does not wait
                behind += clock[0] > over
                break
            if TF > 0 and still > 3 and not any(x.close_pending for x in p.open.values()):
                break
            clock[0] += beat
        slow = max(slow, n / 2)
        audit("after the stops")
        todo = p.hour_candidates(clock[0])
        due += len(todo)
        for _ in range(200):                                             # through the trader's own entry pass, a few orders a cycle as live
            if not p.hour_candidates(clock[0]):
                break
            p.maybe_entries()
            clock[0] += beat
        for conf, s, d, why, sid in todo.values():
            x = p.open.get(p.position_key(s, "LONG" if d > 0 else "SHORT", sid))
            if a.verbose:
                print(hour, sid, why, x and (x.entry, x.base_entry, x.sl_pct, x.sl, x.trail, p.opt_fracs(x)))
            if x is not None:
                sizes[s, sid] = x.qty * x.entry
                ones.append(p.sized_notional())
            elif (s, sid) in book_of(p).taken:
                errors["too small alone, opened with its next part"] += 1
            else:
                errors["not opened: " + str(getattr(p, "last_error", "") or "refused")[-80:]] += 1
        for _ in range(40):                                              # the stop of a new position follows its fill
            p.manage()
            clock[0] += beat
            if not any(x.close_pending or not x.sl_oid for x in p.open.values()):
                break
        audit("after the entries")
        most = max(most, len(p.open))
        live.update({(x.symbol, x.set_id): x for x in p.closed if x.set_id})
        worst = max(worst, real_time() - t0)
    took = real_time() - began
    held = {}
    for x in p.open.values():
        held[x.symbol, x.side] = held.get((x.symbol, x.side), 0.0) + x.qty
    apart = sum(1 for k in set(held) | {k for k, q in venue.net.items() if q > 0} if abs(held.get(k, 0.0) - venue.net.get(k, 0.0)) > 1e-5)
    stops = sum(1 for x in p.open.values() if (venue.orders.get(str(x.sl_oid)) or {}).get("status") != "NEW")
    book = hb.HourBook({**json.loads(a.config), "enabled": True, "tf": TF if TF > 0 else hb.label(TF)}, pt.cost_as_frac(p.position_cost_pct))
    _, closed = hb.replay(book, {s: [r for r in rows if r[0] > start - (hl.HISTORY_H if TF == 60 else hl.FRAME_HISTORY[TF] * 86400 // SEC)] for s, rows in history.items()})
    sim, volume, whole = {}, {}, {}                                  # whole: every order and every add in volumes of one order, its raises with it, all its parts together
    def both_ways(k, r, net, left, size):
        """`half`: every part that leaves early is a position of its own, and all are compared."""
        s = book.sets[r.set_i]
        steps = () if not book.half or s.step or book.entire_of(r.set_i) or size < 0 or size and not book.half[2] else (book.half[2],) if size else book.half[0]
        gone = [(-1 if size else n, steps[n]) for n in range(len(left))]
        sim[k] = r._replace(net=(net - sum(book._part(s, n) for n, _ in gone)) / (1 - book.half[3 if size else 1] * len(gone)) if gone else net)
        for n, at in enumerate(steps):
            part = k[0], k[1].replace("b" if size else ":@", f"p{round(at * s.stop, 4):g}" + ("b" if size else ":@"))
            sim[part] = sim[k] if n >= len(left) else r._replace(net=at * s.stop / 100 - book.cost, exit_hour=left[n], reason="tp")
            volume[part] = volume.get(k, 0)
    for r in closed:
        if r.volume and max(r.entry_hour, r.add_hour, *(x[1] for x in (*r.sizes, *r.dca))) >= start - 1:
            s = book.sets[r.set_i]
            k = r.symbol, hl.bundle_id(s.side, s.stop, r.entry_hour, False, TF, s.target, book.own_hours(s.stop, s.step, book.move_of(r.set_i)), book.move_of(r.set_i))
            if r.entry_hour >= start - 1:
                both_ways(k, r, r.net, r.half, 0)
                whole[k] = whole.get(k, 0) + r.volume * (1 + r.raised) * book.share_of(r.set_i)
            if r.add is not None and r.add_hour >= start - 1:
                b = r.symbol, hl.bundle_id(s.side, s.stop, r.entry_hour, True, TF, s.target, book.own_hours(s.stop, s.step, book.move_of(r.set_i)), book.move_of(r.set_i))
                sim[b] = r._replace(net=r.add, entry_hour=r.add_hour)
                volume[b] = volume.get(b, 0) + book.block[1] * r.volume
                whole[b] = whole.get(b, 0) + book.block[1] * r.volume * book.share_of(r.set_i)
            volume[k] = volume.get(k, 0) + r.volume
            for n, (size, at, net, much) in enumerate((*r.sizes, *((-x, *rest) for x, *rest in r.dca))):      # the Auto sizes that were made, and DCA: a position each
                if much and at >= start - 1:
                    b = r.symbol, hl.bundle_id(s.side, s.stop, r.entry_hour, size, TF, s.target, book.own_hours(s.stop, s.step, book.move_of(r.set_i)), book.move_of(r.set_i))
                    both_ways(b, r._replace(entry_hour=at), net, (r.parts[n][0],) if r.parts and size > 0 and r.parts[n][0] >= 0 else (), size)
                    volume[b] = volume.get(b, 0) + much * r.volume
                    whole[b] = whole.get(b, 0) + much * r.volume * book.share_of(r.set_i)
    a.one = sorted(ones)[len(ones) // 2] if ones else 1.0                # one volume, USDT
    made, parts, ratios = {}, {}, []
    for (symbol, name), q in sizes.items():                           # what every order opened with at the venue, its parts added up
        k = symbol, re.sub(r"p[0-9.]+(?=b|:@)", "", name)
        made[k] = made.get(k, 0.0) + q
        parts[k] = parts.get(k, 0) + 1
    for k in sorted(set(made) & set(whole)):
        ratios.append((made[k] / (whole[k] * a.one), k, round(made[k], 2), round(whole[k] * a.one, 2), parts[k]))
    ratios.sort()
    asked = math.fsum(x[3] for x in ratios)
    both, wrong, far = sorted(set(sim) & set(live)), [], 0.0
    for k in both:
        x, r = live[k], sim[k]
        gross, want = float(x.pnl_pct or 0), r.net + book.cost
        reason = {"time": "time", "sl": "sl", "tp": "tp"}.get(str(x.reason).split("-")[0], x.reason)
        far = max(far, abs(gross - want))
        if abs(gross - want) > 2e-4 or reason != r.reason:
            wrong.append((k, round(gross, 5), x.reason, round(want, 5), r.reason))
    pf = lambda v: round(sum(x for x in v if x > 0) / max(-sum(x for x in v if x <= 0), 1e-12), 3)
    print(json.dumps({"symbols": len(names), "minutes": TF, "candles": a.hours, "positionsDue": due, "closedLive": len(live), "closedReplay": len(sim), "compared": len(both), "differ": len(wrong), "largestGrossGap": round(far, 6),
                      "onlyLive": len(set(live) - set(sim)), "onlyReplay": len(set(sim) - set(live)), "pfLive": pf([float(live[k].pnl_pct or 0) - book.cost for k in both]),
                      "pfReplay": pf([sim[k].net for k in both]), "ordersOfParts": sum(x[4] > 1 for x in ratios), "askedUSDT": round(asked), "openedUSDT": round(math.fsum(x[2] for x in ratios)), "openedPerAsked": [round(ratios[int(q * (len(ratios) - 1))][0], 3) for q in (0, 0.05, 0.5, 0.95, 1)] if ratios else [], "pfByVolume": pf([volume.get(k, 1) * sim[k].net for k in both]), "mostOpen": most, "sidesWhereBookAndVenueDiffer": apart, "openWithoutWorkingStop": stops, "blockAdds": sum(hl.is_add(k[1]) for k in both), "errors": dict(errors), "controlsAudited": audited[0], "controlFaults": dict(faults),
                      "secondsPerHour": round(took / (a.hours + 1), 3), "slowestHour": round(worst, 2), "longestStopRound": slow, **({"candlesWithStopsLeft": behind} if TF < 0 else {})}, indent=1))
    for row in shown:
        print("control", row)
    for w in sorted(wrong, key=lambda w: -abs(w[1] - w[3]))[:10]:             # the largest gaps first
        print("differs", w)
    for k in sorted(set(sim) - set(live))[:5]:
        print("only replay", k, sim[k])
    for k in sorted(set(live) - set(sim))[:5]:
        print("only live", k, live[k].reason, live[k].pnl_pct)


if __name__ == "__main__":
    main()
