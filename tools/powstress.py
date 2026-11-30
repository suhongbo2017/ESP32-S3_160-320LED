#!/usr/bin/env python3
"""P2.5 panel power stress: N full-white frames at brightness 255, AGC budget configurable.

The white frame is what browns the board out, so this is the measurement that shows how much
headroom the 5 V rail really has once the hardware changes.

    python tools/powstress.py                 # 100 frames, AGC off (pwr 100), report
    python tools/powstress.py --frames 20 --budget 60
    python tools/powstress.py --port COM4     # also capture the [PWR] serial lines

Everything is reported from what the device answers: no numbers are assumed.
"""
import argparse
import json
import os
import struct
import subprocess
import sys
import time

WHITE = 0xFFFF


def http(host, path, method="GET", body=None, ctype=None, timeout=20):
    cmd = ["curl", "-s", "-m", str(timeout), "-w", "\n%{http_code}", "-X", method, host + path]
    if body is not None:
        if ctype:
            cmd += ["-H", "Content-Type: " + ctype, "--data-binary", body]
        else:
            cmd += ["-H", "Content-Type: application/json", "--data", body]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout.rsplit("\n", 1)
    text = out[0].strip()
    code = out[1].strip() if len(out) > 1 else "000"
    return code, text


def status(host):
    code, text = http(host, "/status")
    return json.loads(text) if code == "200" else {}


def white_frame():
    return struct.pack("<H", WHITE) * (128 * 64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="http://192.168.99.38")
    ap.add_argument("--frames", type=int, default=100)
    ap.add_argument("--budget", type=int, default=100, help="AGC budget %% (100 = AGC off)")
    ap.add_argument("--bright", type=int, default=255)
    ap.add_argument("--seconds", type=int, default=600, help="boost window")
    ap.add_argument("--port", default=None, help="serial port for [PWR]/[RST] lines, e.g. COM4")
    args = ap.parse_args()

    ser = None
    if args.port:
        import serial  # pyserial

        ser = serial.Serial(args.port, 115200, timeout=0.2)
        time.sleep(5.5)          # opening the port resets the ESP32; let it boot
        ser.reset_input_buffer()
        ser.write(b"pwr %d\n" % args.budget)
        time.sleep(0.6)
        ser.write(b"boost %d\n" % args.seconds)
        time.sleep(0.6)
        ser.write(b"bright %d\n" % args.bright)
        time.sleep(0.8)
        ser.reset_input_buffer()
    else:
        print("set AGC budget / boost / brightness over serial for a clean run; "
              "falling back to HTTP only")

    code, text = http(args.host, "/boost", "POST", '{"seconds":%d,"cap":255}' % args.seconds)
    print("boost:", code, text)
    code, text = http(args.host, "/bright?n=%d" % args.bright, "POST")
    print("bright:", code, text)

    before = status(args.host)
    uptime0 = before.get("uptime_ms", 0)
    frame = white_frame()
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_white.rgb565")
    with open(tmp, "wb") as f:
        f.write(frame)
    ok = fail = 0
    t0 = time.time()
    for i in range(args.frames):
        code, _ = http(args.host, "/image", "POST", "@" + tmp, "application/octet-stream")
        if code == "200":
            ok += 1
        else:
            fail += 1
            print("  frame %d -> HTTP %s" % (i + 1, code))

    after = status(args.host)
    print("\nframes: %d ok, %d failed in %.1f s" % (ok, fail, time.time() - t0))
    print("uptime: %s -> %s  (monotonic: %s)" % (uptime0, after.get("uptime_ms"),
                                                 after.get("uptime_ms", 0) > uptime0))
    for k in ("build", "cap", "bright", "frame_mean", "eff_bright", "agc_budget", "est_mA",
              "i_full_mA", "boost_left_s", "heap", "maxalloc"):
        if k in after:
            print("  %-12s %s" % (k, after[k]))
    if fail or after.get("uptime_ms", 0) <= uptime0:
        print("RESULT: reset or failures during the run")

    if ser:
        ser.write(b"pwr 60\n")
        time.sleep(0.4)
        ser.write(b"boost off\n")
        time.sleep(0.4)
        blob = ser.read(65536).decode("utf-8", "replace")
        ser.close()
        lines = [l for l in blob.splitlines() if l.startswith(("[PWR]", "[RST]"))]
        print("\nserial (last 12 of %d):" % len(lines))
        for l in lines[-12:]:
            print("  " + l)
    else:
        http(args.host, "/boost", "POST", '{"cancel":true}')


if __name__ == "__main__":
    sys.exit(main())
