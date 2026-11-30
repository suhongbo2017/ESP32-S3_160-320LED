"""Push one RGB565 frame to the panel, rate limited and retried.

Usage:  python tools/push_image.py --host 192.168.99.38 --pattern gradient
        python tools/push_image.py --host 192.168.99.38 --file frame.rgb565
Default throttle is 1 frame/second: continuous streams are a known limit (see README).
"""
import argparse
import os
import struct
import sys
import time
import urllib.error
import urllib.request
import uuid

W, H = 128, 64


def make(kind):
    out = bytearray()
    for y in range(H):
        for x in range(W):
            if kind == "solid":
                c = 0x07E0
            elif kind == "half":
                c = 0xF800 if y < 32 else 0x001F
            elif kind == "checker":
                c = 0xFFFF if ((x // 8) + (y // 8)) % 2 else 0x0000
            else:
                c = ((x * 31 // (W - 1)) << 11) | ((y * 63 // (H - 1)) << 5) | (x * 31 // (W - 1))
            out += struct.pack("<H", c)
    return bytes(out)


def multipart(data, field="img"):
    boundary = "----p25" + uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"frame.rgb565\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
    body += data + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.99.38")
    ap.add_argument("--file")
    ap.add_argument("--pattern", default="gradient", choices=["solid", "half", "checker", "gradient"])
    ap.add_argument("--throttle", type=float, default=1.0)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=15.0)
    args = ap.parse_args()

    data = open(args.file, "rb").read() if args.file else make(args.pattern)
    if len(data) != W * H * 2:
        print(f"need {W*H*2} bytes, got {len(data)}", file=sys.stderr)
        return 2
    body, ctype = multipart(data)
    url = f"http://{args.host}/image"

    for attempt in range(1, args.retries + 1):
        try:
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": ctype})
            t0 = time.time()
            with urllib.request.urlopen(req, timeout=args.timeout) as r:
                txt = r.read().decode("utf-8", "replace").strip()
                print(f"ok  HTTP {r.status} {txt!r} in {(time.time()-t0)*1000:.0f} ms (attempt {attempt})")
            time.sleep(args.throttle)
            return 0
        except (urllib.error.URLError, OSError) as exc:
            print(f"fail attempt {attempt}/{args.retries}: {exc}", file=sys.stderr)
            if attempt == args.retries:
                break
            time.sleep(min(2.0 * attempt, 5.0))
    print("giving up: device may be restarting; check [RST] lines on its serial", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
