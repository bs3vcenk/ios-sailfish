#!/usr/bin/env python3
"""Analyse a SWEET trace (xnu 0203): frame pacing, CPU time per thread and per frame, call trees.
  trace.py DIR [--tag N] [--kernel KERNEL] [--gl DYLIB] [--tree NAME_OR_TID ...] [--root SYMBOL] [--min PCT] [--frames]
DIR holds NN-TRCM-N.bin and NN-TRCE-N.bin from dump-pull.py."""
import argparse, array, bisect, collections, glob, os, pickle, re, struct, subprocess, sys

H = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument('dir')
ap.add_argument('--tag', default='0')
ap.add_argument('--kernel', default=None)
ap.add_argument('--gl', default=os.path.join(H, '../../tools/sweetgl/out/sweetgl-unpadded.dylib'))
ap.add_argument('--tree', action='append', default=[])
ap.add_argument('--min', type=float, default=1.5)
ap.add_argument('--top', type=int, default=30)
ap.add_argument('--frames', action='store_true')
ap.add_argument('--from-ms', type=float, default=None)
ap.add_argument('--to-ms', type=float, default=None)
ap.add_argument('--flat', type=int, default=40)
ap.add_argument('--all', action='append', default=[])
ap.add_argument('--root', default=None, help='with --tree: cut every stack to start at this symbol (substring); samples without it are left out')
ap.add_argument('--q', action='append', default=[], help='TID:must,!mustnot,... inclusive symbols of matching samples')
a = ap.parse_args()

meta = open(glob.glob(f'{a.dir}/*-TRCM-{a.tag}.bin')[0], errors='replace').read().splitlines()
raw = open(glob.glob(f'{a.dir}/*-TRCE-{a.tag}.bin')[0], 'rb').read()
W = array.array('Q')
W.frombytes(raw[:len(raw) // 8 * 8])
hm = re.match(r'H timebase (\d+) (\d+) kslide (\S+) words (\d+) dropped (\d+) period (\d+)', meta[0])
numer, denom = int(hm.group(1)), int(hm.group(2))
period_ms = int(hm.group(6)) * numer / denom / 1e6
ms = lambda t: t * numer / denom / 1e6
procs, threads = {}, {}
for l in meta[1:]:
    p = l.split(' ', 3)
    if p[0] == 'P':
        q = l.split(' ')
        procs[int(q[1])] = (' '.join(q[2:-2]), int(q[-2], 16), int(q[-1], 16))
    elif p[0] == 'T':
        threads[int(p[2])] = (int(p[1]), p[3] if len(p) > 3 else '-')
slide = max((v[2] for v in procs.values()), default=0)

samples, switches, events = [], collections.defaultdict(list), []
i, n = 0, len(W)
while i < n:
    w0 = W[i]
    nw = (w0 >> 16) & 0xffff
    if w0 == 0 or nw < 3 or i + nw > n:
        i += 1
        continue
    typ, cpu, pid = w0 & 0xff, (w0 >> 8) & 0xff, w0 >> 32
    ts, tid = W[i + 1], W[i + 2]
    pl = W[i + 3:i + nw]
    if typ == 1:
        samples.append((ts, cpu, pid, tid, None, list(pl)))
    elif typ == 2:
        pl = list(pl)
        z = pl.index(0) if 0 in pl else len(pl)
        samples.append((ts, cpu, pid, tid, pl[:z], pl[z + 1:]))
    elif typ == 3:
        switches[cpu].append((ts, tid, pid & 0x7fffffff, bool(pid & 0x80000000), pl[0], pl[1]))
    elif typ == 4:
        events.append((ts, pl[0], pl[1], pl[2], tid, pid))
    i += nw
allts = [s[0] for s in samples] + [e[0] for e in events]
T0, T1 = min(allts), max(allts)
if a.from_ms is not None or a.to_ms is not None:
    lo = T0 + (a.from_ms or 0) * 1e6 * denom / numer
    hi = T0 + (a.to_ms * 1e6 * denom / numer if a.to_ms is not None else T1 - T0)
    samples = [s for s in samples if lo <= s[0] <= hi]
    events = [e for e in events if lo <= e[0] <= hi]
    for c in switches:
        switches[c] = [s for s in switches[c] if lo <= s[0] <= hi]
    T0, T1 = lo, hi
dur = ms(T1 - T0)
print(f'trace: {dur:.0f} ms, {len(samples)} samples ({period_ms:.2f} ms each), {sum(len(v) for v in switches.values())} switches, '
      f'{len(events)} events, dropped {hm.group(5)}')

# ---- symbols
dsc_a, dsc_n = [], []          # without dsc-syms.pickle (dsc-syms.py) shared cache addresses stay unnamed
if os.path.exists(os.path.join(H, 'dsc-syms.pickle')):
    dsc_a, dsc_n = pickle.load(open(os.path.join(H, 'dsc-syms.pickle'), 'rb'))


def load_nm(path, base=0):
    al, nl = [], []
    for l in subprocess.run(['nm', '-n', path], capture_output=True, text=True).stdout.splitlines():
        p = l.split(' ', 2)
        if len(p) == 3 and p[0] and p[1] in 'tTsS':
            al.append(int(p[0], 16) + base)
            nl.append(p[2])
    return al, nl


k_a, k_n = load_nm(a.kernel) if a.kernel else ([], [])


def find_gl_base():
    """sweetgl.dylib's load address in backboardd: the 16K-aligned base at which the sampled return
    addresses outside the shared cache follow BL/BLR instructions."""
    bb = [p for p, v in procs.items() if v[0] == 'backboardd']
    if not bb or not os.path.exists(a.gl):
        return 0
    data = open(a.gl, 'rb').read()
    r = subprocess.run(['otool', '-l', a.gl], capture_output=True, text=True).stdout
    m = re.search(r'sectname __text\s+segname __TEXT\s+addr (0x[0-9a-f]+)\s+size (0x[0-9a-f]+)\s+offset (\d+)', r)
    taddr, tsize, toff = int(m.group(1), 16), int(m.group(2), 16), int(m.group(3))
    rets = collections.Counter()
    for s in samples:
        if s[2] == bb[0]:
            for ra in s[5][2:]:
                if 0x100000000 <= ra < 0x180000000:
                    rets[ra] += 1
    if not rets:
        return 0
    lo, hi = min(rets) - tsize - taddr, max(rets)
    best = (0, 0)
    for base in range(max(lo, 0x100000000) & ~0x3fff, hi, 0x4000):
        ok = 0
        for ra in rets:
            off = ra - 4 - base - taddr
            if 0 <= off < tsize:
                w = struct.unpack_from('<I', data, toff + off)[0]
                ok += (w & 0xfc000000) == 0x94000000 or (w & 0xfffffc1f) == 0xd63f0000
        best = max(best, (ok, base))
    if os.environ.get('SWEET_TRACE_DEBUG'):
        print(f'sweetgl base: {best[0]} of {len(rets)} return addresses fit at {best[1]:#x}')
    return best[1] if best[0] > len(rets) * 0.3 else 0


gl_base = find_gl_base()
gl_a, gl_n = load_nm(a.gl, gl_base) if gl_base else ([], [])
gl_end = gl_base + 0x1400000
print(f'shared cache slide {slide:#x}, sweetgl at {gl_base:#x}')
symcache = {}


def sym(addr, pid, kernel=False):
    key = (addr, pid if not (0x180000000 <= addr - slide < 0x300000000) else 0, kernel)
    r = symcache.get(key)
    if r is not None:
        return r
    if kernel:
        i = bisect.bisect_right(k_a, addr) - 1
        r = 'k:' + (k_n[i] if k_a and i >= 0 else hex(addr))
    else:
        u = addr - slide
        if 0x180000000 <= u < 0x300000000:
            i = bisect.bisect_right(dsc_a, u) - 1
            r = f'{dsc_n[i][1]}:{dsc_n[i][0]}' if i >= 0 and u - dsc_a[i] < 0x80000 else f'dsc:{u:#x}'
        elif gl_a and gl_base <= addr < gl_end:
            i = bisect.bisect_right(gl_a, addr) - 1
            r = 'gl:' + gl_n[i]
        else:
            name, mh, _ = procs.get(pid, ('?', 0, 0))
            r = f'{name}+{addr - mh:#x}' if mh and mh <= addr < mh + 0x4000000 else f'?:{addr & ~0xfff:#x}'
    symcache[key] = r
    return r


def stack_of(s):
    """root-first symbol list"""
    ts, cpu, pid, tid, k, u = s
    out = []
    if u:
        pc, lr, frames = u[0], u[1] if len(u) > 1 else 0, u[2:]
        out = [sym(f - 4, pid) for f in reversed(frames)]
        spc = sym(pc, pid)
        if lr and (not frames or lr != frames[0]):
            slr = sym(lr - 4, pid)
            if slr != spc and not slr.startswith(('?', 'dsc:')) and (not out or out[-1] != slr or True):
                if not out or slr != out[-1] or True:
                    out.append(slr)
        out.append(spc)
    if k is not None:
        out.append('[kernel]')
        out += [sym(f - 4, 0, True) for f in reversed(k[1:])]
        out.append(sym(k[0], 0, True))
    return out


def tname(tid):
    pid, name = threads.get(tid, (None, '-'))
    return f'{procs.get(pid, ("?",))[0] if pid is not None else "?"}/{tid}' + (f' "{name}"' if name not in ('-', '') else '')


# ---- CPU time per thread from the switch records
run = collections.Counter()
tpid = {}
intervals = collections.defaultdict(list)     # tid -> [(start, end)]
idle = 0
for cpu, sw in switches.items():
    for j, (ts, tid, pid, is_idle, old, ostate) in enumerate(sw):
        end = sw[j + 1][0] if j + 1 < len(sw) else T1
        if is_idle:
            idle += end - ts
            continue
        run[tid] += end - ts
        tpid[tid] = pid
        intervals[tid].append((ts, end))
ncpu = max(len(switches), 1)
print(f'\nCPU: {100 - 100 * ms(idle) / (dur * ncpu):.0f}% busy over {ncpu} CPUs')
byproc = collections.Counter()
for tid, t in run.items():
    byproc[procs.get(tpid[tid], (f'pid{tpid[tid]}',))[0]] += t
print('by process (ms of CPU per second of trace): ' + ', '.join(f'{k} {ms(v) / dur * 1000:.0f}' for k, v in byproc.most_common(12)))
print('top threads:')
for tid, t in run.most_common(a.top):
    print(f'  {ms(t) / dur * 1000:7.1f} ms/s  {tname(tid) if tid in threads else procs.get(tpid[tid], ("pid%d" % tpid[tid],))[0] + "/" + str(tid)}')

# ---- frames
EV = {1: 'vsync', 2: 'swap', 3: 'present>', 4: 'present<', 5: 'submit', 6: 'wait>', 7: 'wait<', 8: 'touch', 9: 'fence', 10: 'mark', 11: 'trace', 12: 'frame>', 13: 'frame<'}
swaps = [e for e in events if e[1] == 2]
if len(swaps) > 2:
    gaps = [ms(swaps[j + 1][0] - swaps[j][0]) for j in range(len(swaps) - 1)]
    act = [g for g in gaps if g < 100]
    hist = collections.Counter(min(int(g / 16.667 + 0.5), 6) for g in act)
    print(f'\nframes: {len(swaps)} swaps; {len(act)} gaps < 100 ms: mean {sum(act) / max(len(act), 1):.1f} ms = {1000 * len(act) / max(sum(act), 1):.1f}/s while animating')
    print('  gap in vsyncs: ' + ', '.join(f'{k}: {v} ({100 * v / len(act):.0f}%)' for k, v in sorted(hist.items())))
    rt = collections.Counter(e[4] for e in swaps).most_common(1)[0][0]
    print(f'  swapping thread: {tname(rt)}')

    def cpu_in(tid, t0, t1):
        iv = intervals.get(tid, [])
        j = bisect.bisect_left(iv, (t0, 0)) - 1
        tot = 0
        for s, e in iv[max(j, 0):]:
            if s >= t1:
                break
            tot += max(0, min(e, t1) - max(s, t0))
        return tot
    for tid in intervals:
        intervals[tid].sort()
    # per frame: CPU of the main threads
    busy = [(swaps[j][0], swaps[j + 1][0]) for j in range(len(swaps) - 1) if ms(swaps[j + 1][0] - swaps[j][0]) < 100]
    tot_t = sum(e - s for s, e in busy)
    print(f'  per frame (over {len(busy)} animating frames, {ms(tot_t):.0f} ms):')
    per = []
    for tid in [t for t, _ in run.most_common(14)]:
        c = sum(cpu_in(tid, s, e) for s, e in busy)
        per.append((c, tid))
    for c, tid in sorted(per, reverse=True)[:12]:
        print(f'    {ms(c) / len(busy):6.2f} ms CPU/frame ({100 * c / tot_t:3.0f}% of one core)  {tname(tid)}')
    waits = []
    open_w = {}
    for e in events:
        if e[1] == 6:
            open_w[e[4]] = e[0]
        elif e[1] == 7 and e[4] in open_w:
            waits.append((open_w.pop(e[4]), e[0], e[4]))
    wsum = sum(min(e, be) - max(s, bs) for s, e, _ in waits for bs, be in [(s, e)])
    inb = sum(e - s for s, e, _ in waits if any(bs <= s < be for bs, be in busy[:0])) if False else 0
    wb = 0
    bi = 0
    for s, e, _ in sorted(waits):
        while bi < len(busy) and busy[bi][1] <= s:
            bi += 1
        if bi < len(busy) and busy[bi][0] <= s:
            wb += e - s
    print(f'    fence waits: {len(waits)}, {ms(wb) / max(len(busy), 1):.2f} ms/frame inside animating frames')
    pres = []
    ps = None
    for e in events:
        if e[1] == 3:
            ps = e[0]
        elif e[1] == 4 and ps is not None:
            pres.append(e[0] - ps)
            ps = None
    if pres:
        pres.sort()
        print(f'    present (scale + flip): {len(pres)}, median {ms(pres[len(pres) // 2]):.2f} ms, p90 {ms(pres[len(pres) * 9 // 10]):.2f} ms')
    fence = [e for e in events if e[1] == 9]
    gb = 0
    for j in range(len(fence) - 1):
        if fence[j][2] != fence[j][3]:
            gb += fence[j + 1][0] - fence[j][0]
    print(f'    GPU busy (fence behind submit, 1 ms ticks): {100 * ms(gb) / dur:.0f}% of the trace')
    def pct(v, q):
        v = sorted(v)
        return v[min(int(len(v) * q), len(v) - 1)] if v else 0
    rc = [ms(cpu_in(rt, s, e)) for s, e in busy]
    print(f'    swapping thread CPU per frame: median {pct(rc, .5):.1f}, p75 {pct(rc, .75):.1f}, p90 {pct(rc, .9):.1f}, p99 {pct(rc, .99):.1f} ms')
    top2 = [t for t, _ in run.most_common(3) if t != rt][:1]
    for t in top2:
        ac = [ms(cpu_in(t, s, e)) for s, e in busy]
        print(f'    {tname(t)} CPU per frame: median {pct(ac, .5):.1f}, p75 {pct(ac, .75):.1f}, p90 {pct(ac, .9):.1f}, p99 {pct(ac, .99):.1f} ms')
    # frames that missed 60 Hz pace: was the swapping (render) thread busy the whole time, or waiting for something?
    slow = [(s, e) for s, e in busy if ms(e - s) >= 21]
    if slow:
        rb = [ms(cpu_in(rt, s, e)) / ms(e - s) for s, e in slow]
        bound = sum(1 for x in rb if x >= 0.8)
        print(f'    frames slower than 60 Hz pace: {len(slow)} of {len(busy)}; in {bound} of them the swapping thread was on a CPU '
              f'>= 80% of the gap (render-bound), in {len(slow) - bound} it mostly waited')
        others = collections.Counter()
        for s, e in slow:
            if ms(cpu_in(rt, s, e)) / ms(e - s) >= 0.8:
                continue
            for tid in [t for t, _ in run.most_common(40)]:
                if tid != rt:
                    others[tid] += cpu_in(tid, s, e)
        tot_w = sum(e - s for s, e in slow if ms(cpu_in(rt, s, e)) / ms(e - s) < 0.8) or 1
        print('      while it waited, CPU went to: ' + ', '.join(f'{tname(t)} {100 * c / tot_w:.0f}%' for t, c in others.most_common(5)))
    if a.frames:
        print('\n  frame list: start ms, gap, render-thread CPU, events')
        for j in range(len(swaps) - 1):
            s, e = swaps[j][0], swaps[j + 1][0]
            evs = [x for x in events if s <= x[0] < e and x[1] in (1, 3, 4, 5, 6, 7, 8)]
            print(f'   {ms(s - T0):9.1f} {ms(e - s):6.1f} {ms(cpu_in(rt, s, e)):6.1f}  ' +
                  ' '.join(f'{EV[x[1]]}@{ms(x[0] - s):.1f}' for x in evs[:40]))

# ---- call trees
sel = a.tree or [str(t) for t, _ in run.most_common(4)]
bytid = collections.defaultdict(list)
for s in samples:
    bytid[s[3]].append(s)
for want in sel:
    tids = [t for t in bytid if str(t) == want or want in tname(t)]
    ss = [s for t in tids for s in bytid[t]]
    if not ss:
        continue
    print(f'\n=== {want}: {len(tids)} thread(s), {len(ss)} samples = {len(ss) * period_ms / dur * 1000:.0f} ms CPU per second')
    root = {}
    selfc, incl = collections.Counter(), collections.Counter()
    for s in ss:
        st = stack_of(s)
        if a.root:
            k = next((j for j, f in enumerate(st) if a.root in f), None)
            st = st[k:] if k is not None else None
        if not st:
            continue
        selfc[st[-1]] += 1
        for f in set(st):
            incl[f] += 1
        node = root
        for f in st:
            ent = node.setdefault(f, [0, {}])
            ent[0] += 1
            node = ent[1]
    tot = len(ss)
    mod = collections.Counter()
    for f, c in selfc.items():
        mod[f.split(':', 1)[0] if ':' in f else f.split('+')[0]] += c
    print('-- self by module: ' + ', '.join(f'{k} {100 * v / tot:.1f}%' for k, v in mod.most_common(14)))
    # where the time goes, by the outermost bucket each sample falls in
    buckets = collections.Counter()
    for s in ss:
        st = stack_of(s)
        b = 'other'
        if any('SweetGPUUserClient' in f for f in st):
            b = 'kernel: GPU submit/wait/bo calls'
        elif '[kernel]' in st:
            b = 'kernel: other'
        elif any(f.startswith('gl:') for f in st):
            b = 'Mesa + shim (user)'
        elif any(f.startswith('QuartzCore:') for f in st):
            b = 'QuartzCore and below (user)'
        buckets[b] += 1
    print('-- buckets: ' + ', '.join(f'{k} {100 * v / tot:.1f}%' for k, v in buckets.most_common()))
    print(f'-- self (top {a.flat})')
    for f, c in selfc.most_common(a.flat):
        print(f'  {100 * c / tot:5.1f}%  {f[:140]}')
    print(f'-- inclusive (top {a.flat + 30})')
    for f, c in incl.most_common(a.flat + 30):
        print(f'  {100 * c / tot:5.1f}%  {f[:140]}')
    print(f'-- tree (>= {a.min}%)')

    def walk(node, depth):
        for f, (c, kids) in sorted(node.items(), key=lambda kv: -kv[1][0]):
            if 100 * c / tot < a.min:
                continue
            chain = [f]
            while len(kids) >= 1:
                (f2, (c2, k2)), = sorted(kids.items(), key=lambda kv: -kv[1][0])[:1]
                if c2 < c * 0.97:
                    break
                chain.append(f2)
                kids = k2
            label = ' > '.join(x.split(':', 1)[-1][:70] if len(chain) > 1 else x[:150] for x in chain[-4:])
            if len(chain) > 4:
                label = f'(+{len(chain) - 4}) ' + label
            print(f'  {"  " * min(depth, 40)}{100 * c / tot:5.1f}%  {label}')
            walk(kids, depth + 1)
    walk(root, 0)

# ---- ad-hoc query: --q "TID|substr[,!substr...]" prints inclusive symbols of the matching samples

for q in a.q:
    tidq, conds = q.split(':', 1)
    conds = conds.split(',')
    ss = [s for s in samples if str(s[3]) == tidq]
    inc, selfc, n = collections.Counter(), collections.Counter(), 0
    for s in ss:
        st = stack_of(s)
        ok = all((c[1:] not in ' '.join(st)) if c.startswith('!') else (c in ' '.join(st)) for c in conds)
        if not ok:
            continue
        n += 1
        selfc[st[-1]] += 1
        for f in set(st):
            inc[f] += 1
    print(f'\n=== query {q}: {n} of {len(ss)} samples ({100 * n / max(len(ss), 1):.1f}%)')
    print('-- self')
    for f, c in selfc.most_common(25):
        print(f'  {100 * c / max(len(ss), 1):5.1f}%  {f[:150]}')
    print('-- inclusive')
    for f, c in inc.most_common(60):
        print(f'  {100 * c / max(len(ss), 1):5.1f}%  {f[:150]}')

# ---- --all SUBSTR: share of all samples (and per thread) whose stack contains SUBSTR
for sub in a.all:
    hit, per = 0, collections.Counter()
    for s in samples:
        if any(sub in f for f in stack_of(s)):
            hit += 1
            per[s[3]] += 1
    print(f'\n=== --all {sub}: {hit} of {len(samples)} samples ({100 * hit / max(len(samples), 1):.1f}% of all CPU time)')
    for tid, c in per.most_common(8):
        print(f'  {100 * c / max(len(bytid[tid]), 1):5.1f}% of {tname(tid) if tid in threads else tid}')
