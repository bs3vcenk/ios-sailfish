#!/usr/bin/env python3
"""CPU time a thread used in each frame (swap to swap) of a window of a SWEET trace, split by where it ran:
frames in which it ran only on CPU 2 (fast core) against the rest. appcost.py DIR TAG TID FROM_MS TO_MS [...more windows]"""
import array, bisect, collections, glob, re, sys
d, tag, TID = sys.argv[1], sys.argv[2], int(sys.argv[3])
wins = [(float(sys.argv[i]), float(sys.argv[i + 1])) for i in range(4, len(sys.argv) - 1, 2)]
meta = open(glob.glob(f'{d}/*-TRCM-{tag}.bin')[0], errors='replace').read().splitlines()
hm = re.match(r'H timebase (\d+) (\d+)', meta[0]); numer, denom = int(hm.group(1)), int(hm.group(2))
ms = lambda t: t * numer / denom / 1e6
W = array.array('Q'); raw = open(glob.glob(f'{d}/*-TRCE-{tag}.bin')[0], 'rb').read(); W.frombytes(raw[:len(raw) // 8 * 8])
sw, swaps, i = collections.defaultdict(list), [], 0
tmin = None
while i < len(W):
    w0 = W[i]; nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > len(W): i += 1; continue
    typ, cpu = w0 & 0xff, (w0 >> 8) & 0xff
    if typ == 3: sw[cpu].append((W[i + 1], W[i + 2]))
    elif typ == 4:
        tmin = W[i + 1] if tmin is None else min(tmin, W[i + 1])
        if W[i + 3] == 2: swaps.append(W[i + 1])
    i += nw
iv = []       # (start, end, cpu) of TID
for cpu, s in sw.items():
    for j in range(len(s) - 1):
        if s[j][1] == TID: iv.append((s[j][0], s[j + 1][0], cpu))
iv.sort(); swaps.sort()
t0 = min(min(s[0][0] for s in sw.values()), tmin)
fast, mixed = [], []
for a, b in zip(swaps, swaps[1:]):
    m = ms(a - t0)
    if not any(lo <= m <= hi for lo, hi in wins) or ms(b - a) > 60: continue
    per = collections.Counter()
    for s, e, c in iv[max(bisect.bisect_left(iv, (a, 0, 0)) - 1, 0):]:
        if s >= b: break
        per[c] += max(0, min(e, b) - max(s, a))
    tot = ms(sum(per.values()))
    if tot < 3: continue
    (fast if per[2] >= 0.97 * sum(per.values()) else mixed).append((tot, ms(b - a)))
def show(name, v):
    if not v: print(f'{name}: none'); return
    c = sorted(x[0] for x in v); g = sorted(x[1] for x in v)
    late = sum(1 for x in v if x[1] > 19.5)
    print(f'{name}: {len(v)} frames, thread CPU per frame mean {sum(c) / len(c):.1f} ms, p50 {c[len(c) // 2]:.1f}, p90 {c[len(c) * 9 // 10]:.1f}, max {c[-1]:.1f}; '
          f'frame gap p50 {g[len(g) // 2]:.1f}, late (> 19.5 ms) {late} = {100 * late / len(v):.0f}%')
show('only on CPU 2      ', fast)
show('partly on CPU 0/1/3', mixed)
