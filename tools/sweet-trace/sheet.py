#!/usr/bin/env python3
"""Contact sheet of a run's USB screenshots (the PNGs tools/phonectl.py writes: 8-bit RGBA, filter 0), each a third
of its size. sheet.py RUNDIR OUT.png [COLS [FIRST [LAST]]]"""
import glob, struct, sys, zlib


def load(path):
    d = open(path, 'rb').read()
    pos, idat, w, h = 8, b'', 0, 0
    while pos < len(d):
        n, kind = struct.unpack('>I4s', d[pos:pos + 8])
        body = d[pos + 8:pos + 8 + n]
        if kind == b'IHDR':
            w, h, depth, ctype = struct.unpack('>IIBB', body[:10])
            assert depth == 8 and ctype in (2, 6), (depth, ctype)
            bpp = 4 if ctype == 6 else 3
        elif kind == b'IDAT':
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    stride = w * bpp + 1
    rows = []
    for y in range(0, h - 2, 3):
        assert raw[y * stride] == 0, 'filtered PNG'
        r = raw[y * stride + 1:(y + 1) * stride]
        rows.append(bytes(r[i] for x in range(0, w - 2, 3) for i in (x * bpp, x * bpp + 1, x * bpp + 2)))
    return rows


files = sorted(glob.glob(sys.argv[1] + '/s-*.png'))
cols = int(sys.argv[3]) if len(sys.argv) > 3 else 6
files = files[int(sys.argv[4]) if len(sys.argv) > 4 else 0:(int(sys.argv[5]) + 1) if len(sys.argv) > 5 else None]
tiles = [load(f) for f in files]
tw, th = len(tiles[0][0]) // 3 + 4, len(tiles[0]) + 4
nrows = (len(tiles) + cols - 1) // cols
out = bytearray()
blank = b'\xff' * (tw * 3)
for r in range(nrows):
    for y in range(th):
        out += b'\0'
        for c in range(cols):
            i = r * cols + c
            if i < len(tiles) and 2 <= y < th - 2 and y - 2 < len(tiles[i]):
                out += b'\xff' * 6 + tiles[i][y - 2] + b'\xff' * 6
            else:
                out += blank


def chunk(t, b):
    return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b))


open(sys.argv[2], 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', cols * tw, nrows * th, 8, 2, 0, 0, 0)) +
                              chunk(b'IDAT', zlib.compress(bytes(out), 6)) + chunk(b'IEND', b''))
print(len(tiles), 'shots ->', sys.argv[2])
