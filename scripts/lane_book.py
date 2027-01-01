"""Last-N lanes with a minimum profit factor, Pause and Next.

A lane starts shut. It judges only once it holds N closes, and it opens only when
that window's profit factor is at least its minimum. After a pass it holds for
Next results; after a fail it skips Pause results. Real is taught only by orders
that passed Base. No Axis, Block, Relate or DCA: the result is the parent fill.
"""
import math
import numpy as np
import numba as nb

# base N, base PF, base pause, base next, real N, real PF, real pause, real next
# Several windows per target: shorter ones open sooner, longer ones wait for more closes.
PRESETS = (
    (20, 0.8, 0, 1, 15, 1.00, 0, 1),
    (30, 0.8, 0, 1, 20, 1.00, 2, 2),
    (30, 0.8, 2, 2, 30, 1.00, 4, 3),
    (40, 0.8, 4, 2, 25, 1.00, 4, 4),
    (30, 0.8, 0, 1, 20, 1.10, 0, 1),
    (20, 1.0, 4, 2, 15, 1.10, 4, 2),
    (30, 0.8, 5, 3, 20, 1.05, 6, 3),
    (30, 0.8, 8, 3, 20, 1.00, 8, 4),
    (30, 1.0, 5, 2, 20, 1.20, 5, 3),
    (50, 0.8, 6, 4, 30, 1.00, 6, 6),
    (15, 1.0, 0, 1, 12, 1.25, 2, 2),
    (30, 0.8, 12, 5, 30, 1.15, 8, 5),
)
MAXN = 64
MIN_SAMPLES = (30, 60, 100, 160, 200)
DDT_CAPS = (8, 12, 18, 24)


@nb.njit(cache=True, inline="always")
def push_lane(ring, need, cnt, gain, loss, open_, left, y, pf, pause, nxt):
    """One close into a last-N lane. Returns the new count, gain, loss, open, left."""
    slot = cnt % need
    if cnt >= need:
        old = ring[slot]
        if old > 0.0:
            gain -= old
        else:
            loss += old
    ring[slot] = y
    if y > 0.0:
        gain += y
    else:
        loss -= y
    cnt += 1
    if left > 0:
        left -= 1
    elif cnt >= need:
        ok = gain >= pf * loss and gain > 0.0
        open_ = 1 if ok else 0
        left = (nxt - 1) if ok else pause
    return cnt, gain, loss, open_, left


def self_test():
    """The lane matches the hand worked Pause / Next cases, and it never opens under its minimum."""
    ring = np.zeros(8)
    cnt, gain, loss, open_, left = 0, 0.0, 0.0, 0, 0
    seen = []
    for y in (1.0, 1.0, 1.0, -1.0, -1.0, 0.1, 1.0, 1.0, 1.0):
        seen.append(open_)
        cnt, gain, loss, open_, left = push_lane(ring, 3, cnt, gain, loss, open_, left, y, 1.0, 2, 2)
    # shut, shut, shut, then the third +1 opens, the next close holds, the one after fails and pauses
    if seen[:6] != [0, 0, 0, 1, 1, 0]:
        raise SystemExit("pause/next lane mismatch: " + str(seen))
    ring[:] = 0
    cnt, gain, loss, open_, left = 0, 0.0, 0.0, 0, 0
    cnt, gain, loss, open_, left = push_lane(ring, 3, cnt, gain, loss, open_, left, 1.0, 1.0, 0, 1)
    cnt, gain, loss, open_, left = push_lane(ring, 3, cnt, gain, loss, open_, left, 1.0, 1.0, 0, 1)
    cnt, gain, loss, open_, left = push_lane(ring, 3, cnt, gain, loss, open_, left, -3.0, 1.0, 0, 1)
    if open_ or not (gain < loss):
        raise SystemExit("lane opened under its minimum PF")
    parent = np.zeros((2, 4))
    wrote = _slice_keeps(parent)
    if wrote != 1.25 or parent[1, 0] != 1.25:
        raise SystemExit("lane ring slice was copied, closes would be lost")
    _opt_test()
    print("lanes ok", flush=True)


@nb.njit(cache=True)
def _slice_keeps(parent):
    row = parent[1]
    push_lane(row, 3, 0, 0.0, 0.0, 0, 0, 1.25, 1.0, 0, 1)
    return row[0]


def _hour_ddt(nets):
    """Longest run of hours spent under the equity peak, in hours."""
    eq = np.cumsum(np.asarray(nets, np.float64))
    peak = np.maximum.accumulate(np.maximum(eq, 0.0))
    under = eq < peak - 1e-9
    best = cur = 0
    for flag in under:
        if flag:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def _score_book(stat, hours, mask, floor):
    """One kept-config book. None when it is too small or under its own minimum PF."""
    if not np.any(mask):
        return None
    row = stat[mask].sum(0)
    hh = hours[mask].sum(0)
    n, g, loss, wins = (float(x) for x in row)
    if n < 300 or g <= 0 or (loss > 0 and g + 1e-9 < floor * loss):
        return None
    nets = hh[:, 1] - hh[:, 2]
    hn = hh[:, 0]
    busy = hn >= 30
    good = busy & (nets > 0) & ((hh[:, 2] <= 0) | (hh[:, 1] >= hh[:, 2]))
    busy_n = int(busy.sum())
    good_n = int(good.sum())
    success = (good_n / busy_n) if busy_n else 0.0
    pos = np.clip(nets, 0, None)
    conc = float(pos.max() / pos.sum()) if float(pos.sum()) > 0 else 1.0
    active = hn >= 1
    cv = float(hn[active].std() / hn[active].mean()) if int(active.sum()) >= 2 and float(hn[active].mean()) > 0 else 9.0
    ddt = _hour_ddt(nets)
    pf = (g / loss) if loss > 0 else 99.0
    cover = min(busy_n, 12) / 12.0
    if conc <= 0.25 and cv <= 0.90:
        even = 1.0
    elif conc <= 0.40 and cv <= 1.40:
        even = 0.82
    else:
        even = 0.55
    if ddt <= 8:
        ddt_pen = 1.0
    elif ddt <= 12:
        ddt_pen = 0.92
    elif ddt <= 18:
        ddt_pen = 0.84
    elif ddt <= 24:
        ddt_pen = 0.62
    else:
        ddt_pen = 0.25
    size_bonus = min(1.08, math.log10(max(n, 300.0)) / math.log10(25000.0))
    score = (success ** 2.3) * cover * even * ddt_pen * size_bonus
    tight = 0
    for cap in DDT_CAPS:
        if ddt <= cap:
            tight = cap
            break
    return {
        "mask": mask, "row": row, "hh": hh, "score": score, "tight": tight,
        "n": n, "pf": pf, "busy": busy_n, "good": good_n, "success": success,
        "conc": conc, "cv": cv, "ddt": ddt, "floor": float(floor),
        "net": g - loss, "wins": wins,
    }


def _usable(book):
    """On only when at least half the busy hours are green and the book is not a two-hour streak."""
    if book["success"] < 0.50 or book["busy"] < 6 or book["n"] < 500 or book["ddt"] > 24:
        return False
    if book["success"] >= 0.55:
        return True
    return book["busy"] >= 10 or book["n"] >= 2500


def _opt_test():
    """A wide, mostly green book beats a two-hour spike, and a book under its minimum stays off."""
    stats = np.zeros((2, 6, 1, 4))
    hours = np.zeros((2, 6, 1, 24, 4))
    stats[0, 0, 0] = [400, 300, 80, 250]
    hours[0, 0, 0, 0] = [200, 160, 40, 120]
    hours[0, 0, 0, 1] = [200, 140, 40, 130]
    for c in range(4):
        stats[1, c, 0] = [800, 500, 400, 360]
        for h in range(12):
            hours[1, c, 0, h] = [60, 42 + (h + c) % 3, 32, 28]
    choice, step_on, keep, picked, _ph, meta, _avg, _trials = choose(stats, hours, np.array([1.0, 1.0]))
    if int(step_on[0]) != 1 or int(choice[0]) != 1 or int(keep[0].sum()) < 4:
        raise SystemExit("optimizer kept the thin book: " + str((choice, step_on, keep.sum(1), picked[:, 0])))
    if meta[0, 3] < 0.7 or picked[0, 0] < 3000:
        raise SystemExit("optimizer missed the wider book")
    choice2, on2, keep2, _p2, _h2, _m2, _a2, _t2 = choose(stats, hours, np.array([9.0, 9.0]))
    if int(on2[0]) != 0 or int(keep2.sum()) != 0:
        raise SystemExit("optimizer booked a book under its minimum")
    red = np.zeros((1, 1, 1, 4))
    red_h = np.zeros((1, 1, 1, 24, 4))
    for h in range(24):
        red_h[0, 0, 0, h] = [80, 90, 20, 55] if h < 7 else [80, 40, 55, 25]
    red[0, 0, 0] = red_h[0, 0, 0].sum(0)
    _c3, on3, keep3, _p3, _h3, _m3, _a3, _t3 = choose(red, red_h, np.array([1.0]))
    if int(on3[0]) != 0 or int(keep3.sum()) != 0:
        raise SystemExit("optimizer booked a book with about 30% green hours")


def choose(cfg_stats, cfg_hours, real_pf):
    """Per target, search lanes, minimum PF, minimum samples and drawdown length.

    The lane still refuses to open under its own minimum. Configs under the tested floor are dropped.
    The booked book is the single best test: high hourly success across the day, then a larger book,
    then more even hours, then a shorter drawdown. A book under half its busy hours green stays off.
    The best three tests that would have been allowed are averaged into a second default. That average
    is not itself simulated.
    """
    rows = np.asarray(PRESETS, np.float64)
    kcount, ncfg, nstep, _ = cfg_stats.shape
    choice = np.zeros(nstep, np.int16)
    step_on = np.zeros(nstep, np.int8)
    keep = np.zeros((nstep, ncfg), np.int8)
    picked = np.zeros((nstep, 4))
    picked_hour = np.zeros((nstep, 24, 4))
    meta = np.zeros((nstep, 9))
    avg = np.zeros((nstep, 10))
    trial_rows = []
    for s in range(nstep):
        found = []
        for k in range(kcount):
            stat = cfg_stats[k, :, s]
            hours = cfg_hours[k, :, s]
            n = stat[:, 0]
            g = stat[:, 1]
            loss = stat[:, 2]
            floors = []
            base_floor = round(float(real_pf[k]), 2)
            for floor in (base_floor, 1.00, 1.10, 1.20, 1.35, 1.50):
                floor = round(float(floor), 2)
                if floor + 1e-9 < base_floor or floor > 1.50 or floor in floors:
                    continue
                floors.append(floor)
            for floor in floors:
                clear = (g > 0) & ((loss <= 0) | (g >= floor * loss))
                hn, hg, hl = hours[:, :, 0], hours[:, :, 1], hours[:, :, 2]
                bad = ((hn >= 30) & ((hg - hl) <= 0)).any(1)
                for min_n in MIN_SAMPLES:
                    for clean, mask0 in ((0, clear), (1, clear & ~bad)):
                        book = _score_book(stat, hours, mask0 & (n >= min_n), floor)
                        if book is None:
                            continue
                        book["k"] = k
                        book["min_n"] = int(min_n)
                        book["clean"] = clean
                        found.append(book)
                        trial_rows.append((s, k, min_n, floor, book["n"], book["pf"], book["good"], book["busy"], book["ddt"], book["conc"], book["cv"], book["net"], 0, clean))
        found.sort(key=lambda b: (b["score"], b["success"], -b["ddt"], min(b["pf"], 4.0)), reverse=True)
        if not found:
            continue
        allowed = [b for b in found if _usable(b)]
        best = allowed[0] if allowed else found[0]
        choice[s] = best["k"]
        picked[s] = best["row"]
        picked_hour[s] = best["hh"]
        meta[s] = [best["min_n"], best["floor"], best["ddt"], best["success"], best["busy"], best["good"], best["conc"], best["cv"], best["clean"]]
        top = (allowed or found)[:3]
        avg[s, :8] = rows[[b["k"] for b in top]].mean(0)
        avg[s, 8] = float(np.mean([b["min_n"] for b in top]))
        avg[s, 9] = float(np.mean([b["floor"] for b in top]))
        if allowed:
            keep[s] = best["mask"]
            step_on[s] = 1
            for i in range(len(trial_rows) - 1, -1, -1):
                row = trial_rows[i]
                if row[0] == s and row[1] == best["k"] and row[2] == best["min_n"] and abs(row[3] - best["floor"]) < 1e-9 and row[13] == best["clean"]:
                    trial_rows[i] = row[:-2] + (1, row[13])
                    break
    if trial_rows:
        trials = np.asarray(trial_rows, np.float64)
    else:
        trials = np.zeros((0, 14))
    return choice, step_on, keep, picked, picked_hour, meta, avg, trials


def _params(rows):
    rows = np.asarray(rows, np.float64)
    return (rows[:, 0].astype(np.int32), rows[:, 1], rows[:, 2].astype(np.int32), rows[:, 3].astype(np.int32),
            rows[:, 4].astype(np.int32), rows[:, 5], rows[:, 6].astype(np.int32), rows[:, 7].astype(np.int32))


@nb.njit(cache=True, inline="always")
def _fill(is_trail, a_of, b_of, goal, tp, sl, sn, tr, rn, en_i, en, c, sd, e, i):
    if is_trail[e] != 0:
        return tr[c, sd, a_of[e], i], rn[c, sd, a_of[e], i]
    p = tp[c, sd, a_of[e], i]
    ss = sl[c, sd, b_of[e], i]
    ei = en_i[c, i]
    x = p
    if ss < x:
        x = ss
    if ei < x:
        x = ei
    if x >= 32000:
        return x, 0.0
    if ss <= p and ss <= ei:
        return x, sn[c, sd, b_of[e], i]
    if p <= ei:
        return x, goal[e]
    return x, en[c, sd, i]


@nb.njit(cache=True, inline="always")
def _add_stage(stage_exit, cfg_stage, ex, cfg, lv, y):
    stage_exit[ex, lv, 0] += 1.0
    cfg_stage[cfg, lv, 0] += 1.0
    if y > 0.0:
        stage_exit[ex, lv, 1] += y
        stage_exit[ex, lv, 3] += 1.0
        cfg_stage[cfg, lv, 1] += y
        cfg_stage[cfg, lv, 3] += 1.0
    else:
        stage_exit[ex, lv, 2] -= y
        cfg_stage[cfg, lv, 2] -= y


@nb.njit(cache=True)
def sweep_frame(owner, bstart, coin_of, dir_of, kind_of, frame_i, nk, warm, at, tp, sl, sn, tr, rn, en_i, en, is_trail, a_of, b_of, goal, base_n, base_pf, base_pause, base_next, real_n, real_pf, real_pause, real_next, tp_of, test, stats, hours, cfg_stats, cfg_hours):
    """Every preset at once. stats are the pool. cfg_stats is the same per indication config: n, gain, loss, wins."""
    n = at.shape[1]
    C = at.shape[0]
    E = len(goal)
    K = len(base_n)
    nstreams = len(coin_of)
    wide = kind_of.shape[0] // C + 2
    if wide < 4:
        wide = 4
    br = np.zeros((K, 2, E, MAXN))
    rr = np.zeros((K, 2, E, MAXN))
    bcnt = np.zeros((K, 2, E), np.int64)
    rcnt = np.zeros((K, 2, E), np.int64)
    bg = np.zeros((K, 2, E))
    bl = np.zeros((K, 2, E))
    rg = np.zeros((K, 2, E))
    rl = np.zeros((K, 2, E))
    bo = np.zeros((K, 2, E), np.int8)
    ro = np.zeros((K, 2, E), np.int8)
    bleft = np.zeros((K, 2, E), np.int32)
    rleft = np.zeros((K, 2, E), np.int32)
    ys = np.zeros((2, E))
    cls_ = np.zeros((2, E), np.int32)
    ok = np.zeros((2, E), np.int8)
    fire_s = np.empty((C, wide), np.int32)
    nfire = np.zeros(C, np.int16)
    seen = np.zeros(C, np.int32)
    coins_on = np.empty(C, np.int32)
    free = np.full((nstreams, 2, E), -1, np.int32)
    nslot = nstreams * 2 * E
    link = np.full(nslot, -1, np.int32)
    head = np.full(n, -1, np.int32)
    tail = np.full(n, -1, np.int32)
    ny = np.zeros(nslot)
    ncl = np.zeros(nslot, np.int32)
    nmask = np.zeros(nslot, np.int16)
    nex = np.zeros(nslot, np.int16)
    nside = np.zeros(nslot, np.int8)
    for t in range(warm, n + 1):
        if t > 0:
            node = head[t - 1]
            while node >= 0:
                nxt = link[node]
                y = ny[node]
                sd = nside[node]
                ex = nex[node]
                mask = nmask[node]
                for k in range(K):
                    need = base_n[k]
                    bcnt[k, sd, ex], bg[k, sd, ex], bl[k, sd, ex], bo[k, sd, ex], bleft[k, sd, ex] = push_lane(
                        br[k, sd, ex], need, bcnt[k, sd, ex], bg[k, sd, ex], bl[k, sd, ex], bo[k, sd, ex], bleft[k, sd, ex], y, base_pf[k], base_pause[k], base_next[k])
                    if mask & (1 << k):
                        need = real_n[k]
                        rcnt[k, sd, ex], rg[k, sd, ex], rl[k, sd, ex], ro[k, sd, ex], rleft[k, sd, ex] = push_lane(
                            rr[k, sd, ex], need, rcnt[k, sd, ex], rg[k, sd, ex], rl[k, sd, ex], ro[k, sd, ex], rleft[k, sd, ex], y, real_pf[k], real_pause[k], real_next[k])
                link[node] = -1
                node = nxt
            head[t - 1] = -1
            tail[t - 1] = -1
        if t >= n:
            continue
        ncoins = 0
        a0 = bstart[t]
        a1 = bstart[t + 1]
        for j in range(a0, a1):
            s = owner[j]
            c = coin_of[s]
            if seen[c] != t + 1:
                seen[c] = t + 1
                nfire[c] = 0
                coins_on[ncoins] = c
                ncoins += 1
            fs = nfire[c]
            if fs < wide:
                fire_s[c, fs] = s
                nfire[c] = fs + 1
        for ci in range(ncoins):
            c = coins_on[ci]
            op = at[c, t]
            if op < 0:
                continue
            for sd in range(2):
                for e in range(E):
                    x, y = _fill(is_trail, a_of, b_of, goal, tp, sl, sn, tr, rn, en_i, en, c, sd, e, t)
                    if x >= 32000:
                        ok[sd, e] = 0
                    else:
                        ok[sd, e] = 1
                        ys[sd, e] = y
                        cl = t + x
                        if cl >= n:
                            cl = n - 1
                        cls_[sd, e] = cl
            booked = t >= test
            nf = nfire[c]
            for j in range(nf):
                s = fire_s[c, j]
                sign = dir_of[s]
                kind = kind_of[s]
                for mode in range(2):
                    trade = sign if mode == 0 else -sign
                    sd = 0 if trade > 0 else 1
                    cfg = ((frame_i * nk + kind) * 2 + (0 if sign > 0 else 1)) * 2 + mode
                    for e in range(E):
                        if ok[sd, e] == 0 or t <= free[s, mode, e]:
                            continue
                        cl = cls_[sd, e]
                        free[s, mode, e] = cl
                        mask = 0
                        y = ys[sd, e]
                        step = tp_of[e]
                        for k in range(K):
                            if bo[k, sd, e] != 0:
                                mask |= 1 << k
                                if booked and ro[k, sd, e] != 0:
                                    H = (cl - test) // 360
                                    if H < 0:
                                        H = 0
                                    if H > 23:
                                        H = 23
                                    stats[k, step, 0] += 1.0
                                    hours[k, step, H, 0] += 1.0
                                    cfg_stats[k, cfg, step, 0] += 1.0
                                    cfg_hours[k, cfg, step, H, 0] += 1.0
                                    if y > 0.0:
                                        stats[k, step, 1] += y
                                        stats[k, step, 3] += 1.0
                                        hours[k, step, H, 1] += y
                                        hours[k, step, H, 3] += 1.0
                                        cfg_stats[k, cfg, step, 1] += y
                                        cfg_stats[k, cfg, step, 3] += 1.0
                                        cfg_hours[k, cfg, step, H, 1] += y
                                        cfg_hours[k, cfg, step, H, 3] += 1.0
                                    else:
                                        stats[k, step, 2] -= y
                                        hours[k, step, H, 2] -= y
                                        cfg_stats[k, cfg, step, 2] -= y
                                        cfg_hours[k, cfg, step, H, 2] -= y
                        slot = (s * 2 + mode) * E + e
                        ny[slot] = y
                        ncl[slot] = cl
                        nmask[slot] = mask
                        nex[slot] = e
                        nside[slot] = sd
                        link[slot] = -1
                        if head[cl] < 0:
                            head[cl] = slot
                        else:
                            link[tail[cl]] = slot
                        tail[cl] = slot
    return 0


@nb.njit(cache=True)
def report_frame(owner, bstart, coin_of, dir_of, kind_of, frame_i, nk, warm, at, tp, sl, sn, tr, rn, en_i, en, is_trail, a_of, b_of, goal, base_n, base_pf, base_pause, base_next, real_n, real_pf, real_pause, real_next, step_on, keep, tp_of, test, stage_exit, cfg_stage, cfg_exit, cfg_hour, cfg_min):
    """One chosen lane per exit. Parent fill only. Hour rows are n, wins, gain, loss."""
    n = at.shape[1]
    C = at.shape[0]
    E = len(goal)
    nstreams = len(coin_of)
    wide = 2 * nk
    if wide < 4:
        wide = 4
    br = np.zeros((2, E, MAXN))
    rr = np.zeros((2, E, MAXN))
    bcnt = np.zeros((2, E), np.int64)
    rcnt = np.zeros((2, E), np.int64)
    bg = np.zeros((2, E))
    bls = np.zeros((2, E))
    rg = np.zeros((2, E))
    rls = np.zeros((2, E))
    bo = np.zeros((2, E), np.int8)
    ro = np.zeros((2, E), np.int8)
    bleft = np.zeros((2, E), np.int32)
    rleft = np.zeros((2, E), np.int32)
    ys = np.zeros((2, E))
    cls_ = np.zeros((2, E), np.int32)
    ok = np.zeros((2, E), np.int8)
    fire_s = np.empty((C, wide), np.int32)
    nfire = np.zeros(C, np.int16)
    seen = np.zeros(C, np.int32)
    coins_on = np.empty(C, np.int32)
    free = np.full((nstreams, 2, E), -1, np.int32)
    nslot = nstreams * 2 * E
    link = np.full(nslot, -1, np.int32)
    head = np.full(n, -1, np.int32)
    tail = np.full(n, -1, np.int32)
    ny = np.zeros(nslot)
    ncl = np.zeros(nslot, np.int32)
    nflag = np.zeros(nslot, np.int8)
    ncfg = np.zeros(nslot, np.int16)
    nex = np.zeros(nslot, np.int16)
    nside = np.zeros(nslot, np.int8)
    opened = 0
    for t in range(warm, n + 1):
        if t > 0:
            node = head[t - 1]
            while node >= 0:
                nxt = link[node]
                y = ny[node]
                sd = nside[node]
                ex = nex[node]
                flag = nflag[node]
                bcnt[sd, ex], bg[sd, ex], bls[sd, ex], bo[sd, ex], bleft[sd, ex] = push_lane(
                    br[sd, ex], base_n[ex], bcnt[sd, ex], bg[sd, ex], bls[sd, ex], bo[sd, ex], bleft[sd, ex], y, base_pf[ex], base_pause[ex], base_next[ex])
                if flag & 1:
                    rcnt[sd, ex], rg[sd, ex], rls[sd, ex], ro[sd, ex], rleft[sd, ex] = push_lane(
                        rr[sd, ex], real_n[ex], rcnt[sd, ex], rg[sd, ex], rls[sd, ex], ro[sd, ex], rleft[sd, ex], y, real_pf[ex], real_pause[ex], real_next[ex])
                if flag & 4:
                    cfg = ncfg[node]
                    cl = ncl[node]
                    _add_stage(stage_exit, cfg_stage, ex, cfg, 0, y)
                    if flag & 1:
                        _add_stage(stage_exit, cfg_stage, ex, cfg, 1, y)
                    if flag & 2:
                        _add_stage(stage_exit, cfg_stage, ex, cfg, 2, y)
                        cfg_exit[cfg, ex, 0] += 1.0
                        if y > 0.0:
                            cfg_exit[cfg, ex, 1] += y
                            cfg_exit[cfg, ex, 3] += 1.0
                        else:
                            cfg_exit[cfg, ex, 2] -= y
                        H = (cl - test) // 360
                        if H < 0:
                            H = 0
                        if H > 23:
                            H = 23
                        cfg_hour[cfg, H, 0] += 1.0
                        if y > 0.0:
                            cfg_hour[cfg, H, 1] += 1.0
                            cfg_hour[cfg, H, 2] += y
                        else:
                            cfg_hour[cfg, H, 3] -= y
                        hm = (cl - test) // 6
                        if 0 <= hm < cfg_min.shape[1]:
                            cfg_min[cfg, hm] += y
                link[node] = -1
                node = nxt
            head[t - 1] = -1
            tail[t - 1] = -1
        if t >= n:
            continue
        ncoins = 0
        for j in range(bstart[t], bstart[t + 1]):
            s = owner[j]
            c = coin_of[s]
            if seen[c] != t + 1:
                seen[c] = t + 1
                nfire[c] = 0
                coins_on[ncoins] = c
                ncoins += 1
            fs = nfire[c]
            if fs < wide:
                fire_s[c, fs] = s
                nfire[c] = fs + 1
        for ci in range(ncoins):
            c = coins_on[ci]
            if at[c, t] < 0:
                continue
            for sd in range(2):
                for e in range(E):
                    x, y = _fill(is_trail, a_of, b_of, goal, tp, sl, sn, tr, rn, en_i, en, c, sd, e, t)
                    if x >= 32000:
                        ok[sd, e] = 0
                    else:
                        ok[sd, e] = 1
                        ys[sd, e] = y
                        cl = t + x
                        if cl >= n:
                            cl = n - 1
                        cls_[sd, e] = cl
            booked = 4 if t >= test else 0
            for j in range(nfire[c]):
                s = fire_s[c, j]
                sign = dir_of[s]
                kind = kind_of[s]
                for mode in range(2):
                    trade = sign if mode == 0 else -sign
                    sd = 0 if trade > 0 else 1
                    cfg = ((frame_i * nk + kind) * 2 + (0 if sign > 0 else 1)) * 2 + mode
                    for e in range(E):
                        if ok[sd, e] == 0 or t <= free[s, mode, e]:
                            continue
                        cl = cls_[sd, e]
                        free[s, mode, e] = cl
                        base = bo[sd, e] != 0
                        real = base and step_on[tp_of[e]] != 0 and ro[sd, e] != 0 and keep[tp_of[e], cfg] != 0
                        flag = (1 if base else 0) + (2 if real else 0)
                        slot = (s * 2 + mode) * E + e
                        ny[slot] = ys[sd, e]
                        ncl[slot] = cl
                        nflag[slot] = flag + booked
                        ncfg[slot] = cfg
                        nex[slot] = e
                        nside[slot] = sd
                        link[slot] = -1
                        if head[cl] < 0:
                            head[cl] = slot
                        else:
                            link[tail[cl]] = slot
                        tail[cl] = slot
                        opened += 1
    return opened


def compile_lanes():
    """Compile while the exit tables are still small."""
    n, C, E, K, T, S, R = 8, 1, 2, 2, 1, 1, 1
    owner = np.zeros(0, np.int32)
    bstart = np.zeros(n + 1, np.int64)
    coin = np.zeros(1, np.int32)
    dire = np.ones(1, np.int8)
    kind = np.zeros(1, np.int16)
    at = np.full((C, n), -1, np.int32)
    tp = np.full((C, 2, T, n), 32000, np.int16)
    sl = np.full((C, 2, S, n), 32000, np.int16)
    sn = np.zeros((C, 2, S, n), np.float32)
    tr = np.full((C, 2, R, n), 32000, np.int16)
    rn = np.zeros((C, 2, R, n), np.float32)
    en_i = np.full((C, n), 32000, np.int16)
    en = np.zeros((C, 2, n), np.float32)
    is_trail = np.zeros(E, np.int8)
    a_of = np.zeros(E, np.int16)
    b_of = np.zeros(E, np.int16)
    goal = np.array([0.001, 0.0])
    bn, bpf, bp, bx, rn_, rpf, rp, rx = _params(PRESETS[:K])
    tp_of = np.zeros(E, np.int16)
    stats = np.zeros((K, 2, 4))
    hours = np.zeros((K, 2, 24, 4))
    cfg_stats = np.zeros((K, 4, 2, 4))
    cfg_hours = np.zeros((K, 4, 2, 24, 4))
    sweep_frame(owner, bstart, coin, dire, kind, 0, 1, 100, at, tp, sl, sn, tr, rn, en_i, en, is_trail, a_of, b_of, goal, bn, bpf, bp, bx, rn_, rpf, rp, rx, tp_of, 4, stats, hours, cfg_stats, cfg_hours)
    step_on = np.ones(2, np.int8)
    keep = np.ones((2, 4), np.int8)
    report_frame(owner, bstart, coin, dire, kind, 0, 1, 100, at, tp, sl, sn, tr, rn, en_i, en, is_trail, a_of, b_of, goal,
                 np.array([30, 30], np.int32), np.array([0.8, 0.8]), np.zeros(2, np.int32), np.ones(2, np.int32),
                 np.array([20, 20], np.int32), np.array([1.0, 1.0]), np.zeros(2, np.int32), np.ones(2, np.int32),
                 step_on, keep, tp_of, 4, np.zeros((E, 3, 4)), np.zeros((4, 3, 4)), np.zeros((4, E, 4)), np.zeros((4, 24, 4)), np.zeros((4, 4)))
