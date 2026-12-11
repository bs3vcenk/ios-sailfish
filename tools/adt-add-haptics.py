#!/usr/bin/env python3
"""Add /product/haptics to an ADT (copied from the D20AP tree: closed-loop 1,
supports-3rd-party-haptics 1). With it MobileGestalt reports closed-loop haptics
and iOS plays its haptics on the CoreAudio "Actuator" device (SweetAudio.driver ->
/dev/sweet-haptic, xnu 0201). After xaxaapple/ios-sweet tools/adt-add-haptics.py.

    tools/adt-add-haptics.py IN.adt OUT.adt
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adt  # noqa: E402


def walk(n):
    yield n
    for c in n.children:
        yield from walk(c)


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    blob = open(sys.argv[1], 'rb').read()
    root, end = adt.parse(blob)
    assert end == len(blob)
    product = [c for c in root.children if c.name == 'product']
    assert len(product) == 1
    product = product[0]
    if any(c.name == 'haptics' for c in product.children):
        raise SystemExit('already has /product/haptics')
    top = max(struct.unpack('<I', n.prop('AAPL,phandle')[:4])[0] for n in walk(root) if n.prop('AAPL,phandle'))
    hap = adt.Node()
    hap.props = [('closed-loop', 0, struct.pack('<I', 1)), ('name', 0, b'haptics\0'),
                 ('AAPL,phandle', 0, struct.pack('<I', top + 1)), ('supports-3rd-party-haptics', 0, struct.pack('<I', 1))]
    product.children.append(hap)
    out = adt.serialize(root)
    assert adt.parse(out)[1] == len(out)
    open(sys.argv[2], 'wb').write(out)
    print('%s: %u bytes (was %u), haptics phandle %u' % (sys.argv[2], len(out), len(blob), top + 1))


if __name__ == '__main__':
    main()
