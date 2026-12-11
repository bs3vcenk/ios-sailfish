#!/usr/bin/env python3
"""Pull the SWEET raw dump area (xnu 0203, bsd/dev/sweet_ufs.c) from a phone in TWRP.
  dump-pull.py OUTDIR
Writes OUTDIR/NN-TYPE-TAG.bin per section and OUTDIR/shot-TAG-LAYER.png for screenshots. Read-only on the phone
(dd from the userdata partition into /tmp, adb pull)."""
import os, struct, subprocess, sys, zlib

AREA_BLOCKS, BLOCK = 40000, 4096


def adb(*a):
    return subprocess.run(['adb', *a], capture_output=True, text=True, check=True).stdout.replace('\r', '')


def read_blocks(dev, first, count, dest):
    adb('shell', f'dd if={dev} of=/tmp/sweet-dump.bin bs={BLOCK} skip={first} count={count} 2>/dev/null')
    subprocess.run(['adb', 'pull', '/tmp/sweet-dump.bin', dest], capture_output=True, check=True)
    adb('shell', 'rm -f /tmp/sweet-dump.bin')


def png(path, w, h, bpr, bgra):
    rows = bytearray()
    for y in range(h):
        r = bytearray(bgra[y * bpr:y * bpr + w * 4])
        r[0::4], r[2::4] = r[2::4], r[0::4]
        r[3::4] = b'\xff' * w
        rows += b'\0' + r
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) +
                           chunk(b'IDAT', zlib.compress(bytes(rows), 6)) + chunk(b'IEND', b''))


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    dev = adb('shell', 'for d in /dev/block/by-name/userdata /dev/block/bootdevice/by-name/userdata; do [ -e $d ] && readlink -f $d && break; done').strip()
    size = int(adb('shell', f'blockdev --getsize64 {dev}').strip())
    base = size // BLOCK - AREA_BLOCKS
    read_blocks(dev, base, 1, f'{out}/directory.bin')
    d = open(f'{out}/directory.bin', 'rb').read()
    magic, version, n, stamp = struct.unpack_from('<8sIIQ', d, 0)
    if magic != b'SWEETDMP':
        sys.exit('no SWEETDMP directory (nothing dumped yet)')
    print(f'{n} sections, boot stamp {stamp}')
    for i in range(n):
        typ, tag, block, nbytes = struct.unpack_from('<IIQQ', d, 24 + 24 * i)
        name = struct.pack('>I', typ).decode('ascii', 'replace')
        path = f'{out}/{i:02d}-{name}-{tag}.bin'
        read_blocks(dev, base + block, (nbytes + BLOCK - 1) // BLOCK, path)
        with open(path, 'r+b') as f:
            f.truncate(nbytes)
        print(f'  {path}: {nbytes} bytes')
        if name == 'SHOT':
            b = open(path, 'rb').read()
            w, h, bpr, layer = struct.unpack_from('<4I', b, 0)
            png(f'{out}/shot-{tag}-{layer}.png', w, h, bpr, b[16:])
            os.remove(path)


main()
