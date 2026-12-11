#!/usr/bin/env python3
"""Symbol table of the dyld shared cache for trace.py.
  ipsw dyld symaddr CACHE --no-color > syms.txt      (about 90 s, 7 million lines)
  dsc-syms.py syms.txt [OUT]                          (default OUT: dsc-syms.pickle next to this script)
Keeps function symbols (local and exported) with the image they belong to."""
import os, pickle, re, sys

out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dsc-syms.pickle')
rx = re.compile(r'^(0x[0-9a-f]+):\s+\(([^)]*)\)\s+(.*)$')
syms = {}       # address -> (name, image or None)
for l in open(sys.argv[1], errors='replace'):
    m = rx.match(l.rstrip('\n'))
    if not m:
        continue
    addr = int(m.group(1), 16)
    if addr < 0x180000000:
        continue
    kind, rest = m.group(2), m.group(3)
    if kind != 'regular' and not any(s in kind for s in ('__TEXT.__text', '__stubs', '__auth_stubs', '__objc_stubs')):
        continue
    parts = rest.split('\t')
    name, image = parts[0].strip(), parts[1].strip() if len(parts) > 1 else None
    old = syms.get(addr)
    if old is None:
        syms[addr] = (name, image)
    elif image and not old[1]:
        syms[addr] = (old[0] or name, image)
addrs, names, last = sorted(syms), [], '?'
for a in addrs:
    name, image = syms[a]
    last = image or last
    names.append((name, last))
pickle.dump((addrs, names), open(out, 'wb'))
print(len(addrs), 'symbols ->', out)
