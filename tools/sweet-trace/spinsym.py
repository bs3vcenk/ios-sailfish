#!/usr/bin/env python3
"""tools/sweet-trace/spinsym.py SPINDUMP.txt [OUT.txt]: names for the frames of a spindump report taken on the phone
(`spindump NAME 5 10 -file F`). Shared cache frames come from tools/sweet-trace/dsc-syms.pickle and the report's
"slide" line; frames in SweetMetal and sweetgl.dylib from `nm` of the builds on the Mac (SWEETMTL_BIN / SWEETGL_BIN
name other files)."""
import bisect, os, pickle, re, subprocess, sys
H = os.path.dirname(os.path.abspath(__file__))
R = os.path.join(H, '../..')
dsc_a, dsc_n = pickle.load(open(os.path.join(R, 'tools/sweet-trace/dsc-syms.pickle'), 'rb'))

def nm(path):
    if not os.path.exists(path):
        return None
    out = subprocess.run(['nm', '-n', '--defined-only', path], capture_output=True, text=True).stdout
    syms = []
    for line in out.splitlines():
        p = line.split(None, 2)
        if len(p) == 3 and p[1] in 'tTsSdDbB':
            syms.append((int(p[0], 16), p[2]))
    syms.sort()
    base = min((a for a, n in syms if n == '__mh_execute_header' or n == '__mh_bundle_header' or n == '__mh_dylib_header'),
               default=0)
    return [a - base for a, n in syms], [n for a, n in syms]

local = {
    'SweetMetal': nm(os.environ.get('SWEETMTL_BIN', os.path.join(R, 'tools/sweetmtl/out/ios/SweetMetal.unstripped'))),
    'sweetgl.dylib': nm(os.environ.get('SWEETGL_BIN', os.path.join(R, 'tools/sweetgl/out/sweetgl.dylib'))),
}

def demangle(names):
    try:
        out = subprocess.run(['rustfilt'], input='\n'.join(names), capture_output=True, text=True).stdout.splitlines()
        if len(out) == len(names):
            return out
    except OSError:
        pass
    try:
        out = subprocess.run(['c++filt'], input='\n'.join(names), capture_output=True, text=True).stdout.splitlines()
        if len(out) == len(names):
            return out
    except OSError:
        pass
    return names

text = open(sys.argv[1], errors='replace').read()
m = re.search(r'slide (0x[0-9a-f]+)', text)
slide = int(m.group(1), 16)
frame = re.compile(r'\?\?\? \(([^()]+?) \+ (\d+)\) \[(0x[0-9a-f]+)\]')
cache = {}

def name(lib, off, addr):
    key = (lib, off)
    if key in cache:
        return cache[key]
    t = local.get(lib)
    if t:
        i = bisect.bisect_right(t[0], off) - 1
        r = '%s+%d' % (t[1][i], off - t[0][i]) if i >= 0 else None
    elif lib in local or lib in ('Maps',):
        r = None
    else:
        u = addr - slide
        i = bisect.bisect_right(dsc_a, u) - 1
        n = dsc_n[i]
        n = n if isinstance(n, str) else n[0]
        r = '%s+%d' % (n, u - dsc_a[i]) if u - dsc_a[i] < 0x40000 else None
    cache[key] = r
    return r

found = sorted({(g.group(1), int(g.group(2)), int(g.group(3), 16)) for g in frame.finditer(text)})
raw = [name(*f) or '???' for f in found]
nice = dict(zip([(f[0], f[1]) for f in found], demangle(raw)))
out = frame.sub(lambda g: '%s (%s)' % (nice[(g.group(1), int(g.group(2)))][:150], g.group(1)), text)
open(sys.argv[2], 'w').write(out) if len(sys.argv) > 2 else sys.stdout.write(out)
