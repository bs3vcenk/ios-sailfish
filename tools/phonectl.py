#!/usr/bin/env python3
"""Host side of the phone's USB link (kernel boot-arg sweetusb=2, xnu 0206 and 0208).

The phone is a USB Ethernet adapter (CDC ECM) whose DHCP server gives the computer
192.168.7.1; the phone is 192.168.7.2. macOS and Windows need no setup; on Linux without a
DHCP client on the interface use tools/sweet-usbnet.sh.

  phonectl.py wait [SECONDS]            until the phone answers (default 120 s); exit 1 if not
  phonectl.py log [FILE]                the kernel log from boot on, live (TCP 5141), until the
                                        phone goes away; also written to FILE
  phonectl.py tap X Y                   coordinates as in the bench script: 750 x 1334
  phonectl.py swipe X1 Y1 X2 Y2 [MS]
  phonectl.py drag X1 Y1 X2 Y2 MS HOLD
  phonectl.py key N [MS]                0 power, 1 volume up, 2 volume down, 3 home
  phonectl.py home
  phonectl.py shot OUT.png              the surface on the panel
  phonectl.py fastboot                  restart into the boot loader (takes about 12 s)
"""
import socket
import struct
import sys
import time
import zlib

PHONE = "192.168.7.2"
LOG_PORT, CTL_PORT = 5141, 5144


def connect(port, timeout=3.0):
    return socket.create_connection((PHONE, port), timeout=timeout)


def wait(seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            connect(CTL_PORT, 1.0).close()
            return True
        except OSError:
            time.sleep(0.5)
    return False


def log(path):
    out = open(path, "ab") if path else None
    s = connect(LOG_PORT)
    s.settimeout(15.0)          # the phone sends a line at least every few seconds
    try:
        while True:
            try:
                data = s.recv(65536)
            except socket.timeout:
                break
            if not data:
                break
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            if out:
                out.write(data)
                out.flush()
    except (KeyboardInterrupt, OSError):
        pass


def readline(s):
    line = b""
    while not line.endswith(b"\n"):
        c = s.recv(1)
        if not c:
            raise OSError("the phone closed the connection")
        line += c
    return line.decode().strip()


def command(text):
    s = connect(CTL_PORT)
    s.settimeout(30.0)
    s.sendall(text.encode() + b"\n")
    answer = readline(s)
    s.close()
    return answer


def png(path, width, height, bgra):
    rows = bytearray()
    for y in range(height):
        row = bgra[y * width * 4:(y + 1) * width * 4]
        rgb = bytearray(width * 3)
        rgb[0::3] = row[2::4]
        rgb[1::3] = row[1::4]
        rgb[2::3] = row[0::4]
        rows += b"\0" + rgb

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


def shot(path):
    s = connect(CTL_PORT)
    s.settimeout(30.0)
    s.sendall(b"shot\n")
    head = readline(s)
    if not head.startswith("SHOT "):
        return head
    width, height = (int(v) for v in head.split()[1:3])
    need, data = width * height * 4, bytearray()
    while len(data) < need:
        part = s.recv(min(1 << 20, need - len(data)))
        if not part:
            raise OSError("the phone closed the connection")
        data += part
    answer = readline(s)
    s.close()
    png(path, width, height, data)
    return "%s (%d x %d) %s" % (path, width, height, answer)


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    cmd, args = argv[1], argv[2:]
    try:
        if cmd == "wait":
            ok = wait(float(args[0]) if args else 120.0)
            print("phone up" if ok else "no answer from %s" % PHONE)
            return 0 if ok else 1
        if cmd == "log":
            log(args[0] if args else None)
            return 0
        if cmd == "shot":
            answer = shot(args[0] if args else "shot.png")
        elif cmd == "home":
            answer = command("key 3 100")
        else:
            answer = command(" ".join([cmd] + args))
    except OSError as e:
        print("phonectl: %s" % e, file=sys.stderr)
        return 1
    print(answer)
    return 0 if not answer.startswith("ERR") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
