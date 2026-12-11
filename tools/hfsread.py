#!/usr/bin/env python3
"""Read one file from the phone's HFS+ (HFSX) iOS root on userdata, read-only,
over adb from TWRP: volume header, catalog B-tree walk, file extents.
Usage: hfsread.py DEV /path/in/volume OUT      (copy a file)
       hfsread.py DEV /path/in/volume --ls     (list a folder)
       hfsread.py DEV /path/in/volume --extents  (block size, file size, then "start count" per extent)
       hfsread.py DEV /path/in/volume --cp-r OUTDIR [MAXBYTES]   (copy a folder tree; files larger, or
                                                               fragmented beyond 8 extents, are skipped)
"""
import base64, struct, subprocess, sys

DEV, PATH, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
cache = {}
CH = 1 << 20

def chunk(i):
    if i not in cache:
        cmd = f"dd if={DEV} bs={CH} skip={i} count=1 2>/dev/null | base64"
        out = subprocess.run(['adb', 'shell', cmd], capture_output=True, check=True).stdout
        cache[i] = base64.b64decode(b''.join(out.split()))
    return cache[i]

def rd(off, n):
    b = b''
    while n > 0:
        c = chunk(off // CH)
        o = off % CH
        part = c[o:o + n]
        if not part:
            raise IOError(f'short read at {off}')
        b += part
        off += len(part)
        n -= len(part)
    return b

vh = rd(1024, 512)
sig = vh[0:2]
assert sig in (b'H+', b'HX'), sig
bs = struct.unpack('>I', vh[40:44])[0]

def fork(off):
    size = struct.unpack('>Q', vh[off:off + 8])[0]
    ext = [struct.unpack('>II', vh[off + 16 + 8 * i: off + 24 + 8 * i]) for i in range(8)]
    return size, [e for e in ext if e[1]]

cat_size, cat_ext = fork(0x110)
ovf_size, ovf_ext = fork(0xc0)          # extents overflow file

def overflow_extents(file_id):
    """Extents of the data fork beyond the first 8, from the extents overflow B-tree (linear leaf scan)."""
    if not ovf_ext:
        return []
    h = fork_read(ovf_ext, 0, 512)
    nsize = struct.unpack('>H', h[32:34])[0]
    leaf = struct.unpack('>I', h[24:28])[0]
    found = []
    while leaf:
        b = fork_read(ovf_ext, leaf * nsize, nsize)
        nrec = struct.unpack('>H', b[10:12])[0]
        for i in range(nrec):
            o = struct.unpack('>H', b[nsize - 2 * (i + 1): nsize - 2 * i])[0]
            klen, ftype, fid, start = struct.unpack('>HBxII', b[o:o + 12])
            if fid == file_id and ftype == 0:
                rec = b[o + 2 + klen:o + 2 + klen + 64]
                found.append((start, [struct.unpack('>II', rec[8 * k:8 * k + 8]) for k in range(8)]))
        leaf = struct.unpack('>I', b[0:4])[0]
    found.sort()
    return [e for _, es in found for e in es if e[1]]

def fork_read(ext, off, n):
    out = b''
    base = 0
    for start, cnt in ext:
        length = cnt * bs
        if off < base + length and n > 0:
            o = off - base
            take = min(n, length - o)
            out += rd(start * bs + o, take)
            off += take
            n -= take
        base += length
    if n:
        raise IOError('beyond the fork extents (overflow extents not handled)')
    return out

hdr = fork_read(cat_ext, 0, 512)
root = struct.unpack('>I', hdr[16:20])[0]
node_size = struct.unpack('>H', hdr[32:34])[0]
cmp_type = hdr[14 + 37]          # keyCompareType: 0xBC binary (HFSX case-sensitive)

def node(n):
    b = fork_read(cat_ext, n * node_size, node_size)
    kind = struct.unpack('>b', b[8:9])[0]
    nrec = struct.unpack('>H', b[10:12])[0]
    offs = [struct.unpack('>H', b[node_size - 2 * (i + 1): node_size - 2 * i])[0] for i in range(nrec)]
    return kind, b, offs

def key_at(b, o):
    klen = struct.unpack('>H', b[o:o + 2])[0]
    parent = struct.unpack('>I', b[o + 2:o + 6])[0]
    nlen = struct.unpack('>H', b[o + 6:o + 8])[0]
    name = b[o + 8:o + 8 + 2 * nlen]
    return klen, (parent, name)

def lookup(parent, name):
    want = (parent, name.encode('utf-16-be'))
    n = root
    while True:
        kind, b, offs = node(n)
        if kind == 0:   # index
            child = None
            for o in offs:
                klen, k = key_at(b, o)
                if k <= want:
                    child = struct.unpack('>I', b[o + 2 + klen:o + 6 + klen])[0]
                else:
                    break
            if child is None:
                return None
            n = child
        elif kind == -1:  # leaf
            for o in offs:
                klen, k = key_at(b, o)
                if k == want:
                    d = o + 2 + klen
                    d += d & 1
                    return b[d:d + 248]
            return None
        else:
            raise IOError(f'unexpected node kind {kind}')

def listdir(parent):
    """(name, type) of every child of folder parent: descend to the first
    leaf that can hold (parent, ''), then follow forward links."""
    want = (parent, b'')
    n = root
    while True:
        kind, b, offs = node(n)
        if kind != 0:
            break
        child = struct.unpack('>I', b[offs[0] + 2 + key_at(b, offs[0])[0]:offs[0] + 6 + key_at(b, offs[0])[0]])[0]
        for o in offs:
            klen, k = key_at(b, o)
            if k < want:
                child = struct.unpack('>I', b[o + 2 + klen:o + 6 + klen])[0]
            else:
                break
        n = child
    out = []
    while n:
        kind, b, offs = node(n)
        for o in offs:
            klen, (par, name) = key_at(b, o)
            if par < parent:
                continue
            if par > parent:
                return out
            d = o + 2 + klen
            d += d & 1
            rtype = struct.unpack('>h', b[d:d + 2])[0]
            if rtype in (1, 2):
                out.append((name.decode('utf-16-be', 'replace'), 'dir' if rtype == 1 else 'file'))
        n = struct.unpack('>I', b[0:4])[0]
    return out

cnid = 2
parts = [p for p in PATH.split('/') if p]
def copy_tree(cnid, out, maxbytes):
    import os
    os.makedirs(out, exist_ok=True)
    total = 0
    for name, t in listdir(cnid):
        rec = lookup(cnid, name)
        if rec is None:
            continue
        child = struct.unpack('>I', rec[8:12])[0]
        dst = os.path.join(out, name)
        if t == 'dir':
            total += copy_tree(child, dst, maxbytes)
            continue
        fo = 88
        size = struct.unpack('>Q', rec[fo:fo + 8])[0]
        nblk = struct.unpack('>I', rec[fo + 12:fo + 16])[0]
        ext = [struct.unpack('>II', rec[fo + 16 + 8 * i: fo + 24 + 8 * i]) for i in range(8)]
        ext = [e for e in ext if e[1]]
        if sum(c for _, c in ext) != nblk:
            ext = ext + overflow_extents(child)
        if size > maxbytes or sum(c for _, c in ext) != nblk:
            print(f'skipped {dst} ({size} bytes{", fragmented" if sum(c for _, c in ext) != nblk else ""})', file=sys.stderr)
            continue
        open(dst, 'wb').write(fork_read(ext, 0, size) if size else b'')
        total += size
    return total

if OUT == '--cp-r':
    for p in parts:
        rec = lookup(cnid, p)
        if rec is None or struct.unpack('>h', rec[0:2])[0] != 1:
            sys.exit(f'not a folder: {p}')
        cnid = struct.unpack('>I', rec[8:12])[0]
    n = copy_tree(cnid, sys.argv[4], int(sys.argv[5]) if len(sys.argv) > 5 else 1 << 62)
    print(f'{PATH}: {n} bytes copied', file=sys.stderr)
    sys.exit(0)

if OUT == '--ls':
    for p in parts:
        rec = lookup(cnid, p)
        if rec is None or struct.unpack('>h', rec[0:2])[0] != 1:
            sys.exit(f'not a folder: {p}')
        cnid = struct.unpack('>I', rec[8:12])[0]
    for name, t in listdir(cnid):
        print(('d ' if t == 'dir' else '  ') + name)
    sys.exit(0)
rec = None
for i, p in enumerate(parts):
    rec = lookup(cnid, p)
    if rec is None:
        sys.exit(f'not found: {p} (under cnid {cnid})')
    rtype = struct.unpack('>h', rec[0:2])[0]
    cnid = struct.unpack('>I', rec[8:12])[0]
    if i < len(parts) - 1 and rtype != 1:
        sys.exit(f'{p} is not a folder (type {rtype})')
if struct.unpack('>h', rec[0:2])[0] != 2:
    sys.exit('not a file')
if OUT == '--extents':
    fo = 88
    size = struct.unpack('>Q', rec[fo:fo + 8])[0]
    total = struct.unpack('>I', rec[fo + 12:fo + 16])[0]
    ext = [struct.unpack('>II', rec[fo + 16 + 8 * i: fo + 24 + 8 * i]) for i in range(8)]
    ext = [e for e in ext if e[1]]
    if sum(c for _, c in ext) != total:
        sys.exit(f'overflow extents ({sum(c for _, c in ext)} of {total} blocks inline): not handled')
    print(bs, size)
    for st, c in ext:
        print(st, c)
    sys.exit(0)
fo = 88
size = struct.unpack('>Q', rec[fo:fo + 8])[0]
ext = [struct.unpack('>II', rec[fo + 16 + 8 * i: fo + 24 + 8 * i]) for i in range(8)]
data = fork_read([e for e in ext if e[1]], 0, size)
open(OUT, 'wb').write(data)
print(f'{PATH}: {size} bytes, cnid {cnid}, block size {bs}, cmp {cmp_type:#x}', file=sys.stderr)
