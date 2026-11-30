"""Write a 128x64 RGB565 little-endian frame for POST /image.

Usage:  python tools/gen_img.py out.rgb565 [solid|half|gradient|checker]
"""
import struct
import sys

W, H = 128, 64


def pixel(kind, x, y):
    if kind == "solid":
        return 0x07E0
    if kind == "half":
        return 0xF800 if y < 32 else 0x001F
    if kind == "checker":
        return 0xFFFF if ((x // 8) + (y // 8)) % 2 else 0x0000
    return ((x * 31 // (W - 1)) << 11) | ((y * 63 // (H - 1)) << 5) | (x * 31 // (W - 1))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "img.rgb565"
    kind = sys.argv[2] if len(sys.argv) > 2 else "gradient"
    with open(out, "wb") as f:
        for y in range(H):
            for x in range(W):
                f.write(struct.pack("<H", pixel(kind, x, y)))
    print(f"{out}: {W*H*2} bytes, pattern={kind}")


if __name__ == "__main__":
    main()
