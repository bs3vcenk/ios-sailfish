#!/usr/bin/env python3
"""Where the late frames of a SWEET trace are: every flip gap of 19.5..100 ms, classed by what was going on.
late.py DIR TAG [-v] [APP]      (APP: process name of the app in front, default SpringBoard)
  start    the gap holds the first touch of a gesture (no touch for 300 ms before it)
  down     the finger is down and moving (touch events inside the gap)
  sparse   nobody was working on a frame: no thread of backboardd or the app ran for 35 % of the gap
           (a redraw that came when it came, not a frame that missed its refresh), or a late frame right next to one
  first    one of the first 3 frames after the screen was still (no flip for 100 ms), no finger
  free     animation running with no finger down"""
import array, bisect, collections, glob, re, sys
a_ = [x for x in sys.argv[1:] if x != '-v']; verbose = '-v' in sys.argv
d, tag, app = a_[0], a_[1], a_[2] if len(a_) > 2 else 'SpringBoard'
meta = open(glob.glob(f'{d}/*-TRCM-{tag}.bin')[0], errors='replace').read().splitlines()
hm = re.match(r'H timebase (\d+) (\d+)', meta[0]); numer, denom = int(hm.group(1)), int(hm.group(2))
procs, threads = {}, {}
for l in meta[1:]:
    q = l.split(' ')
    if q[0] == 'P': procs[int(q[1])] = ' '.join(q[2:-2])
    elif q[0] == 'T': threads[int(q[2])] = int(q[1])
W = array.array('Q'); raw = open(glob.glob(f'{d}/*-TRCE-{tag}.bin')[0], 'rb').read(); W.frombytes(raw[:len(raw) // 8 * 8])
ev, sw = [], collections.defaultdict(list); i = 0
while i < len(W):
    w0 = W[i]; nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > len(W): i += 1; continue
    typ, cpu, pid = w0 & 0xff, (w0 >> 8) & 0xff, w0 >> 32
    if typ == 4: ev.append((W[i + 1], W[i + 3]))
    elif typ == 3: sw[cpu].append((W[i + 1], W[i + 2], bool(pid & 0x80000000)))
    i += nw
ev.sort(); t0 = ev[0][0]
ms = lambda t: (t - t0) * numer / denom / 1e6
ui = {t for t, p in threads.items() if procs.get(p, '') in ('backboardd', app)}
runs = []
for cpu, s in sw.items():
    for j, (ts, tid, idle) in enumerate(s):
        if not idle and tid in ui and j + 1 < len(s): runs.append((ms(ts), ms(s[j + 1][0]), tid))
runs.sort()
def busiest(a, b):
    c = collections.Counter(); j = max(bisect.bisect_left(runs, (a - 200,)), 0)
    for s, e, tid in runs[j:]:
        if s >= b: break
        if e > a: c[tid] += min(e, b) - max(s, a)
    return max(c.values(), default=0)
flips = [ms(t) for t, k in ev if k == 4]
touch = [ms(t) for t, k in ev if k == 8]
starts = [t for p, t in zip([-1e9] + touch, touch) if t - p > 300]
rows = []; run = 0
for a, b in zip(flips, flips[1:]):
    g = b - a
    if g >= 100: run = 0; rows.append(None); continue
    run += 1
    lo, hi = bisect.bisect_left(touch, a), bisect.bisect_right(touch, b)
    s = bisect.bisect_left(starts, a - 20)
    if s < len(starts) and starts[s] <= b: c = 'start'
    elif hi > lo: c = 'down'
    elif g >= 19.5 and busiest(a, b) < 0.35 * g: c = 'sparse'
    elif run <= 3: c = 'first'
    else: c = 'free'
    rows.append([a, g, c])
for j, r in enumerate(rows):       # a late frame next to a sparse redraw belongs to the same quiet phase
    if r and r[1] >= 19.5 and r[2] in ('first', 'free'):
        if any(0 <= k < len(rows) and rows[k] and rows[k][2] == 'sparse' and rows[k][1] >= 40 for k in (j - 1, j + 1)): r[2] = 'sparse.'
tot = collections.Counter(); late = collections.Counter()
for r in rows:
    if not r: continue
    a, g, c = r; c = c.rstrip('.')
    tot[c] += 1
    if g >= 19.5:
        late[c] += 1
        if verbose: print(f'  {a:9.1f} ms  gap {g:5.1f}  {c}')
n = sum(tot.values()) - tot['sparse']; nl = sum(late.values()) - late['sparse']
print(f'{n} frames, {nl} late ({100 * nl / n:.1f}%): ' + ', '.join(f'{c} {late[c]}/{tot[c]}' for c in ('start', 'down', 'first', 'free')) +
      f'; left out: {tot["sparse"]} sparse redraws')
