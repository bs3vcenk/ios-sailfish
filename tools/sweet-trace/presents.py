#!/usr/bin/env python3
"""Cadence of what reaches the panel in a SWEET trace: gaps between the ends of consecutive presents (the flip), next to
the swap gaps, and the time from a swap to its flip. presents.py DIR TAG [FROM_MS TO_MS]"""
import array, collections, glob, re, sys
d, tag = sys.argv[1], sys.argv[2]
F, T = (float(sys.argv[3]), float(sys.argv[4])) if len(sys.argv) > 4 else (None, None)
meta = open(glob.glob(f'{d}/*-TRCM-{tag}.bin')[0], errors='replace').read().splitlines()
hm = re.match(r'H timebase (\d+) (\d+)', meta[0]); numer, denom = int(hm.group(1)), int(hm.group(2))
ms = lambda t: t * numer / denom / 1e6
W = array.array('Q'); raw = open(glob.glob(f'{d}/*-TRCE-{tag}.bin')[0], 'rb').read(); W.frombytes(raw[:len(raw) // 8 * 8])
ev = []; i = 0
while i < len(W):
    w0 = W[i]; nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > len(W): i += 1; continue
    if w0 & 0xff == 4: ev.append((W[i + 1], W[i + 3], W[i + 4]))
    i += nw
ev.sort(); t0 = ev[0][0]
if F is not None: ev = [e for e in ev if F <= ms(e[0] - t0) <= T]
def hist(name, ts):
    g = [ms(b - a) for a, b in zip(ts, ts[1:])]
    act = [x for x in g if x < 100]
    if not act: print(name, 'none'); return
    b = collections.Counter('<14' if x < 14 else '14-19.5' if x < 19.5 else '19.5-25' if x < 25 else '25-37' if x < 37 else '37+' for x in act)
    s = sorted(act)
    print(f'{name}: {len(act)} gaps, mean {sum(act) / len(act):.1f} ms, p50 {s[len(s) // 2]:.1f} p90 {s[len(s) * 9 // 10]:.1f} p99 {s[len(s) * 99 // 100]:.1f}; ' +
          ', '.join(f'{k}: {b[k]} ({100 * b[k] / len(act):.0f}%)' for k in ('<14', '14-19.5', '19.5-25', '25-37', '37+')))
swaps = {e[2]: e[0] for e in ev if e[1] == 2}
flips = [(e[0], e[2]) for e in ev if e[1] == 4]
hist('swaps (render thread)', sorted(swaps.values()))
hist('flips (panel)        ', [f[0] for f in flips])
lat = sorted(ms(t - swaps[n]) for t, n in flips if n in swaps)
if lat: print(f'swap to flip: p50 {lat[len(lat) // 2]:.1f} ms, p90 {lat[len(lat) * 9 // 10]:.1f}, max {lat[-1]:.1f}; {len(swaps) - len(lat)} swaps never shown')
