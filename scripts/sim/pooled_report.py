#!/usr/bin/env python3
"""Readable summary of pooled.py output."""
from __future__ import annotations

import sys

import numpy as np

z = np.load(sys.argv[1])
acc, streams, cfgs, cost = z["acc"], z["streams"], z["cfgs"], float(z["cost"])
n, wins, gp, gl = (acc[..., k] for k in range(4))


def pf(g, l):
    return g / np.maximum(l, 1e-12)


def block(label, sel_s, sel_c):
    a = acc[np.ix_(sel_s, sel_c)].sum(axis=(0, 1))
    out = []
    for p in (0, 1):
        nn, w, g, l = a[p]
        out.append(f"n={int(nn):>9} wr={w / max(nn, 1) * 100:5.1f}% PF={g / max(l, 1e-12):5.2f} net/trade={(g - l) / max(nn, 1) * 100:+.3f}%")
    print(f"{label:<28} train {out[0]} | test {out[1]}")


alls, allc = np.arange(len(streams)), np.arange(len(cfgs))
step = np.array([int(c.split(":")[0][1:]) for c in cfgs])
trail = np.array([c.split(":")[2] for c in cfgs])
lane = np.array([int(s.split("@")[1].split("m")[0]) for s in streams])
ind = np.array([s.split("@")[0] for s in streams])
mode = np.array([s.split(":")[1] for s in streams])
block("ALL", alls, allc)
for L in sorted(set(lane)):
    block(f"lane {L}m", alls[lane == L], allc)
for s in sorted(set(step)):
    block(f"step {s}", alls, allc[step == s])
for t in sorted(set(trail)):
    block(f"trail {t}", alls, allc[trail == t])
for i in sorted(set(ind)):
    for m in ("follow", "fade"):
        block(f"{i} {m}", alls[(ind == i) & (mode == m)], allc)

# Sets picked on train only, then judged on test
tr_pf, te_pf = pf(gp[..., 0], gl[..., 0]), pf(gp[..., 1], gl[..., 1])
for minpf, minn in ((1.05, 100), (1.15, 100), (1.3, 100), (1.15, 300)):
    mask = (n[..., 0] >= minn) & (tr_pf >= minpf)
    g, l, c = gp[..., 1][mask].sum(), gl[..., 1][mask].sum(), n[..., 1][mask].sum()
    share = (te_pf[mask] > 1).mean() if mask.any() else 0
    print(f"picked train PF>={minpf} n>={minn}: {mask.sum():>5} sets -> test PF={g / max(l, 1e-12):.2f} "
          f"n={int(c)} net/trade={(g - l) / max(c, 1) * 100:+.3f}% share>1={share * 100:.0f}%")

order = np.argsort(np.where(n[..., 0] >= 200, tr_pf, 0), axis=None)[::-1][:30]
print("\nTop 30 sets by train PF (n>=200)")
for f in order:
    si, ci = np.unravel_index(f, tr_pf.shape)
    print(f"  {streams[si]:<26} {cfgs[ci]:<20} train PF {tr_pf[si, ci]:.2f} n={int(n[si, ci, 0]):>6} | test PF {te_pf[si, ci]:.2f} n={int(n[si, ci, 1]):>6}")
