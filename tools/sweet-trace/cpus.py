#!/usr/bin/env python3
"""Which CPUs each busy thread ran on. cpus.py DIR TAG [N [FROM_MS TO_MS]]"""
import array, collections, glob, re, sys
d, tag = sys.argv[1], sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 12
F, T = (float(sys.argv[4]), float(sys.argv[5])) if len(sys.argv) > 5 else (None, None)
meta = open(glob.glob(f'{d}/*-TRCM-{tag}.bin')[0], errors='replace').read().splitlines()
hm = re.match(r'H timebase (\d+) (\d+)', meta[0]); numer, denom = int(hm.group(1)), int(hm.group(2))
ms = lambda t: t * numer / denom / 1e6
procs, threads = {}, {}
for l in meta[1:]:
    q = l.split(' ', 3)
    if q[0] == 'P': qq = l.split(' '); procs[int(qq[1])] = ' '.join(qq[2:-2])
    elif q[0] == 'T': threads[int(q[2])] = (int(q[1]), q[3] if len(q) > 3 else '')
W = array.array('Q'); raw = open(glob.glob(f'{d}/*-TRCE-{tag}.bin')[0], 'rb').read(); W.frombytes(raw[:len(raw) // 8 * 8])
sw = collections.defaultdict(list)
i = 0
while i < len(W):
    w0 = W[i]; nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > len(W): i += 1; continue
    typ, cpu, pid = w0 & 0xff, (w0 >> 8) & 0xff, w0 >> 32
    if typ == 3: sw[cpu].append((W[i + 1], W[i + 2], bool(pid & 0x80000000)))
    i += nw
per = collections.defaultdict(lambda: collections.Counter()); nsw = collections.Counter(); busy = collections.Counter(); span = 0
t0 = min(s[0][0] for s in sw.values())
if F is not None:
    lo, hi = t0 + F * 1e6 * denom / numer, t0 + T * 1e6 * denom / numer
    sw = {c: [x for x in s if lo <= x[0] <= hi] for c, s in sw.items()}
for cpu, s in sw.items():
    span = max(span, s[-1][0] - s[0][0])
    for j, (ts, tid, idle) in enumerate(s[:-1]):
        if not idle:
            per[tid][cpu] += s[j + 1][0] - ts; nsw[tid] += 1; busy[cpu] += s[j + 1][0] - ts
print('cpu busy: ' + ' '.join(f'{c}:{100 * busy[c] / span:.0f}%' for c in sorted(busy)))
for tid, c in sorted(per.items(), key=lambda kv: -sum(kv[1].values()))[:N]:
    pid, name = threads.get(tid, (None, ''))
    tot = sum(c.values())
    print(f'{ms(tot) / ms(span) * 1000:7.1f} ms/s {nsw[tid] / ms(span) * 1000:7.0f} sw/s  ' + ' '.join(f'{k}:{100 * c[k] / tot:3.0f}%' for k in range(4)) + f'  {procs.get(pid, "?")}/{tid} {name}')
