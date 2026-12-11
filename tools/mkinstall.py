#!/usr/bin/env python3
"""Build an INSTALL archive for the kernel's boot-time installer (xnu 0201,
bsd/dev/sailfish_install.c): mkboot.sh INSTALL=FILE adds it as payload blob INSTALL.

    mkinstall.py OUT [--kill-mediaserverd] [--dir PATH:MODE] [--file SRC:DEST:MODE]
                     [--rename FROM:TO] ...     (applied in the order given)

Modes are octal. Files are written only when their content differs; dirs are
made only when missing; a rename happens only when FROM exists and TO does not.
"""
import argparse
import struct


def entry(op, mode, path, path2=b'', data=b''):
    p = path.encode() + b'\0'
    p2 = (path2.encode() + b'\0') if path2 else b''
    e = struct.pack('<BBHIII', op, 0, mode, len(p), len(p2), len(data)) + p + p2 + data
    return e + b'\0' * (-len(e) % 4)


class Ordered(argparse.Action):
    def __call__(self, parser, ns, values, option_string=None):
        ns.ops = getattr(ns, 'ops', None) or []
        ns.ops.append((self.dest, values))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    ap.add_argument('--kill-mediaserverd', action='store_true')
    for o in ('dir', 'file', 'rename'):
        ap.add_argument('--' + o, action=Ordered, dest=o)
    a = ap.parse_args()
    ents = []
    for kind, v in getattr(a, 'ops', None) or []:
        if kind == 'dir':
            path, mode = v.rsplit(':', 1)
            ents.append(entry(2, int(mode, 8), path))
        elif kind == 'file':
            src, dest, mode = v.split(':')
            ents.append(entry(1, int(mode, 8), dest, data=open(src, 'rb').read()))
        else:
            src, dest = v.split(':')
            ents.append(entry(3, 0, src, dest))
    blob = b'SFINST01' + struct.pack('<II', len(ents), 1 if a.kill_mediaserverd else 0) + b''.join(ents)
    open(a.out, 'wb').write(blob)
    print('%s: %u entries, %u bytes' % (a.out, len(ents), len(blob)))


if __name__ == '__main__':
    main()
