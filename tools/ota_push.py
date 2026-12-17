#!/usr/bin/env python3
"""Push a firmware image to the P25 panel over WiFi OTA (POST /update/upload).

    python tools/ota_push.py --host 192.168.99.38 --file .pio/build/esp32-s3-devkitc-1/firmware.bin

Streams the file in 4 KB chunks (matching the device's chunk size), prints progress and the
device's JSON answer. The device verifies the image with esp_ota_end before making the slot
bootable and restarts 800 ms after a successful upload.
"""
import argparse
import http.client
import json
import os
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.99.38")
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument("--file", default=".pio/build/esp32-s3-devkitc-1/firmware.bin")
    ap.add_argument("--chunk", type=int, default=4096)
    ap.add_argument("--timeout", type=float, default=180.0, help="socket timeout for the upload")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if not os.path.isfile(args.file):
        print("file not found:", args.file)
        return 2
    size = os.path.getsize(args.file)
    with open(args.file, "rb") as f:
        head = f.read(16)
    if not head or head[0] != 0xE9:
        print("not an ESP app image (first byte 0x%s, expected 0xe9)" % (("%02x" % head[0]) if head else "??"))
        return 2

    # 1) ask the device what slot is standby and how big it is
    try:
        c = http.client.HTTPConnection(args.host, args.port, timeout=15)
        c.request("GET", "/update/info")
        r = c.getresponse()
        info = json.loads(r.read().decode("utf-8", "replace"))
        c.close()
    except Exception as e:
        print("GET /update/info failed:", e)
        return 3
    print("device build=%s running_slot=%s next_slot=%s next_size=%d"
          % (info.get("build"), info.get("running_slot"), info.get("next_slot"), info.get("next_size", 0)))
    if size > int(info.get("next_size", 0)):
        print("firmware too large: %d > %d (not uploading)" % (size, info.get("next_size", 0)))
        return 2

    # 2) stream the image
    conn = http.client.HTTPConnection(args.host, args.port, timeout=args.timeout)
    conn.putrequest("POST", "/update/upload")
    conn.putheader("Content-Type", "application/octet-stream")
    conn.putheader("Content-Length", str(size))
    conn.endheaders()
    sent = 0
    t0 = time.time()
    with open(args.file, "rb") as f:
        while True:
            buf = f.read(args.chunk)
            if not buf:
                break
            conn.send(buf)
            sent += len(buf)
            if not args.quiet:
                pct = sent * 100 // max(1, size)
                print("\r%3d%%  %d / %d  (%.1f KB/s)" % (pct, sent, size, sent / 1024.0 / max(0.001, time.time() - t0)), end="", flush=True)
    if not args.quiet:
        print()

    r = conn.getresponse()
    body = r.read().decode("utf-8", "replace").strip()
    conn.close()
    print("HTTP %d %s" % (r.status, body))
    try:
        j = json.loads(body)
    except Exception:
        j = {}
    if r.status == 200 and j.get("ok"):
        print("uploaded %d bytes to slot %s; device restarts in %s ms" % (j.get("bytes", size), j.get("slot"), j.get("reboot_in_ms")))
        return 0
    print("upload failed:", j.get("error", body))
    return 1


if __name__ == "__main__":
    sys.exit(main())
