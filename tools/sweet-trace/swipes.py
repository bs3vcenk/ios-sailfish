#!/usr/bin/env python3
"""First frames after each touch-down in a SWEET trace: swap gaps with the CPU the render thread and the busiest
other thread used in each. swipes.py DIR TAG [NFRAMES]"""
import array, bisect, collections, glob, re, sys
d, tag = sys.argv[1], sys.argv[2]
NF = int(sys.argv[3]) if len(sys.argv) > 3 else 14
meta = open(glob.glob(f'{d}/*-TRCM-{tag}.bin')[0], errors='replace').read().splitlines()
hm = re.match(r'H timebase (\d+) (\d+)', meta[0]); numer, denom = int(hm.group(1)), int(hm.group(2))
ms = lambda t: t * numer / denom / 1e6
procs, threads = {}, {}
for l in meta[1:]:
    q = l.split(' ')
    if q[0] == 'P': procs[int(q[1])] = ' '.join(q[2:-2])
    elif q[0] == 'T': threads[int(q[2])] = int(q[1])
W = array.array('Q'); raw = open(glob.glob(f'{d}/*-TRCE-{tag}.bin')[0], 'rb').read(); W.frombytes(raw[:len(raw) // 8 * 8])
ev, sw = [], collections.defaultdict(list)
i = 0
while i < len(W):
    w0 = W[i]; nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > len(W): i += 1; continue
    typ, cpu, pid = w0 & 0xff, (w0 >> 8) & 0xff, w0 >> 32
    if typ == 4: ev.append((W[i + 1], W[i + 3], W[i + 4], W[i + 5], W[i + 2]))
    elif typ == 3: sw[cpu].append((W[i + 1], W[i + 2], bool(pid & 0x80000000)))
    i += nw
ev.sort()
iv = collections.defaultdict(list)
for cpu, s in sw.items():
    for j, (ts, tid, idle) in enumerate(s):
        if not idle and j + 1 < len(s): iv[tid].append((ts, s[j + 1][0]))
for t in iv: iv[t].sort()
def cpu_in(tid, a, b):
    v = iv.get(tid, []); j = max(bisect.bisect_left(v, (a, 0)) - 1, 0); tot = 0
    for s, e in v[j:]:
        if s >= b: break
        tot += max(0, min(e, b) - max(s, a))
    return ms(tot)
swaps = [e for e in ev if e[1] == 2]
rt = collections.Counter(e[4] for e in swaps).most_common(1)[0][0]
st = [e[0] for e in swaps]
downs = [e[0] for e in ev if e[1] == 8 and (e[2] & 3) == 3]
tot = collections.Counter({t: sum(e - s for s, e in v) for t, v in iv.items()})
main = [t for t, _ in tot.most_common(6) if t != rt and procs.get(threads.get(t), '') not in ('backboardd', 'kernel_task')][0]
print(f'render thread {rt}, app thread {procs.get(threads.get(main))}/{main}; per swipe: gap ms (render CPU / app CPU)')
allg = collections.defaultdict(list)
for dn in downs:
    k = bisect.bisect_left(st, dn)
    row = []
    for j in range(k, min(k + NF, len(st) - 1)):
        g = ms(st[j + 1] - st[j])
        if g > 150: break
        row.append(f'{g:4.0f}({cpu_in(rt, st[j], st[j + 1]):2.0f}/{cpu_in(main, st[j], st[j + 1]):2.0f})')
        allg[j - k].append(g)
    first = ms(st[k] - dn) if k < len(st) else -1
    print(f'  touch at {ms(dn - ev[0][0]):7.0f} ms, first swap +{first:3.0f} ms: ' + ' '.join(row))
print('mean gap by frame index after touch-down: ' + ' '.join(f'{sum(v) / len(v):.0f}' for i, v in sorted(allg.items())))
