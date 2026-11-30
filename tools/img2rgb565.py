"""Convert an image to a 128x64 RGB565 little-endian frame for POST /image.

Usage:  python tools/img2rgb565.py --in photo.jpg --out frame.rgb565 --fit contain --dither
        python tools/img2rgb565.py --in photo.png --post --fit cover
Output is exactly 16384 bytes: 128x64, row-major, each pixel 2 bytes little endian (RRRRRGGG GGGBBBBB).
"""
import argparse
import struct
import sys
import time
import urllib.error
import urllib.request
import uuid

from PIL import Image

W, H = 128, 64
SIZES = {"128x64": (128, 64), "256x128": (256, 128)}


def fit_image(im, mode, bg, w=W, h=H):
    im = im.convert("RGB")
    if mode == "stretch":
        return im.resize((w, h), Image.LANCZOS)
    canvas = Image.new("RGB", (w, h), bg)
    if mode == "cover":
        s = max(w / im.width, h / im.height)
    else:  # contain
        s = min(w / im.width, h / im.height)
    dw, dh = max(1, int(im.width * s)), max(1, int(im.height * s))
    canvas.paste(im.resize((dw, dh), Image.LANCZOS), ((w - dw) // 2, (h - dh) // 2))
    return canvas


def to565(im, dither, brightness, invert, w=W, h=H):
    raw = im.convert("RGB").tobytes()
    buf = [[0, 0, 0] for _ in range(w * h)]
    for i in range(w * h):
        r, g, b = raw[i * 3], raw[i * 3 + 1], raw[i * 3 + 2]
        if invert:
            r, g, b = 255 - r, 255 - g, 255 - b
        buf[i] = [max(0, min(255, r + brightness)), max(0, min(255, g + brightness)),
                  max(0, min(255, b + brightness))]
    out = bytearray(w * h * 2)
    for y in range(h):
        for x in range(w):
            i = y * w + x
            r, g, b = buf[i]
            r5 = min(31, max(0, round(r / 255 * 31)))
            g6 = min(63, max(0, round(g / 255 * 63)))
            b5 = min(31, max(0, round(b / 255 * 31)))
            c = (r5 << 11) | (g6 << 5) | b5
            out[i * 2] = c & 0xFF
            out[i * 2 + 1] = (c >> 8) & 0xFF
            if dither:
                er = r - r5 * 255 / 31
                eg = g - g6 * 255 / 63
                eb = b - b5 * 255 / 31
                for dx, dy, f in ((1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)):
                    xx, yy = x + dx, y + dy
                    if 0 <= xx < w and 0 <= yy < h:
                        j = yy * w + xx
                        for k, e in enumerate((er, eg, eb)):
                            buf[j][k] = max(0, min(255, buf[j][k] + e * f))
    return bytes(out)


def post_pixel(host, data, size, params, timeout=20.0):
    query = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
    url = f"http://{host}/pixel?{query}&size={size}"
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace").strip(), (time.time() - t0) * 1000


def post_frame(host, data, timeout=15.0):
    boundary = "----p25" + uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"img\"; filename=\"frame.rgb565\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + \
           f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"http://{host}/image", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace").strip(), (time.time() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", default="frame.rgb565")
    ap.add_argument("--fit", default="contain", choices=["contain", "cover", "stretch"])
    ap.add_argument("--dither", action="store_true")
    ap.add_argument("--brightness", type=int, default=0)
    ap.add_argument("--invert", action="store_true")
    ap.add_argument("--bg", default="#000000")
    ap.add_argument("--size", default="128x64", choices=list(SIZES))
    ap.add_argument("--post", action="store_true")
    ap.add_argument("--post-pixel", action="store_true")
    ap.add_argument("--style", default="pixel", choices=["photo", "pixel", "mono", "duo"])
    ap.add_argument("--blocks", type=int, default=None, choices=[1, 2, 4])
    ap.add_argument("--levels", type=int, default=None, choices=[2, 4, 6, 8, 16, 32])
    ap.add_argument("--contrast", type=int, default=0)
    ap.add_argument("--host", default="192.168.99.38")
    args = ap.parse_args()

    try:
        im = Image.open(args.src)
        im.seek(0)                       # GIF: first frame
    except Exception as exc:             # noqa: BLE001
        print(f"cannot open {args.src}: {exc}", file=sys.stderr)
        return 2

    bg = tuple(int(args.bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    w, h = SIZES[args.size]
    frame = to565(fit_image(im, args.fit, bg, w, h), args.dither, args.brightness, args.invert, w, h)
    if len(frame) != w * h * 2:
        print("internal error: wrong size", file=sys.stderr)
        return 3
    with open(args.out, "wb") as f:
        f.write(frame)
    print(f"{args.out}: {len(frame)} bytes ({w}x{h} RGB565 LE, fit={args.fit}, dither={args.dither})")
    if args.post_pixel:
        params = {"style": args.style, "blocks": args.blocks, "levels": args.levels,
                  "dither": 1 if args.dither else 0, "bright": args.brightness,
                  "contrast": args.contrast, "invert": 1 if args.invert else 0}
        try:
            code, body, ms = post_pixel(args.host, frame, args.size, params)
            print(f"posted /pixel: HTTP {code} {body} in {ms:.0f} ms")
        except (urllib.error.URLError, OSError) as exc:
            print(f"post failed: {exc}", file=sys.stderr)
            return 1
    if args.post:
        try:
            code, body, ms = post_frame(args.host, frame)
            print(f"posted: HTTP {code} {body} in {ms:.0f} ms")
        except (urllib.error.URLError, OSError) as exc:
            print(f"post failed: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
