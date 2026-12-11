#!/usr/bin/env python3
"""Per-frame event counts of a SWEET trace: submits, fence waits, vsyncs between swaps. events.py DIR TAG"""
import array, collections, glob, re, sys
d, tag = sys.argv[1], sys.argv[2]
meta = open(glob.glob(f'{d}/*-TRCM-{tag}.bin')[0], errors='replace').read().splitlines()
hm = re.match(r'H timebase (\d+) (\d+)', meta[0]); numer, denom = int(hm.group(1)), int(hm.group(2))
ms = lambda t: t * numer / denom / 1e6
W = array.array('Q'); raw = open(glob.glob(f'{d}/*-TRCE-{tag}.bin')[0], 'rb').read(); W.frombytes(raw[:len(raw) // 8 * 8])
ev = []
i = 0
while i < len(W):
    w0 = W[i]; nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > len(W): i += 1; continue
    if w0 & 0xff == 4: ev.append((W[i + 1], W[i + 3], W[i + 4], W[i + 5], W[i + 2], w0 >> 32))
    i += nw
ev.sort()
swaps = [e for e in ev if e[1] == 2]
per = []
for a, b in zip(swaps, swaps[1:]):
    if ms(b[0] - a[0]) > 100: continue
    c = collections.Counter(e[1] for e in ev if a[0] <= e[0] < b[0])
    per.append((ms(b[0] - a[0]), c[5], c[6], c[1], c[8]))
n = len(per)
print(f'{n} animating frames: submits/frame mean {sum(p[1] for p in per) / n:.1f} (min {min(p[1] for p in per)}, max {max(p[1] for p in per)}), '
      f'fence waits/frame {sum(p[2] for p in per) / n:.2f}, touches/frame {sum(p[4] for p in per) / n:.2f}')
h = collections.Counter(min(p[1] // 5 * 5, 60) for p in per)
print('submits per frame histogram (bucket of 5): ' + ', '.join(f'{k}+: {v}' for k, v in sorted(h.items())))
subs = collections.Counter(e[5] for e in ev if e[1] == 5)
print('submits by pid:', dict(subs), ' total submits', sum(subs.values()), 'total swaps', len(swaps))
# time from submit to fence completion using fence ticks (1 ms resolution)
