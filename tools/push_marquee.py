"""Start (or stop) a right-to-left marquee on the panel.

Usage:  python tools/push_marquee.py --text "滚动字幕 ABC 123"
        python tools/push_marquee.py --text "..." --speed-ms 80 --no-loop
        python tools/push_marquee.py --text "..." --speed-px 4     # legacy 1..8 unit
        python tools/push_marquee.py --stop
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def post(url, payload, timeout):
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace").strip(), (time.time() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.99.38")
    ap.add_argument("--text")
    ap.add_argument("--colour", default="#00ffff")
    ap.add_argument("--speed-ms", type=int, default=40,
                    help="ms per pixel, 20..300 (preferred)")
    ap.add_argument("--speed-px", type=int, default=None, choices=range(1, 9),
                    help="legacy speed 1..8, maps to 400/p ms/px")
    ap.add_argument("--no-loop", action="store_true")
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=8.0)
    args = ap.parse_args()

    if args.stop:
        url, payload = f"http://{args.host}/stop", None
    else:
        if not args.text:
            print("need --text (or --stop)", file=sys.stderr)
            return 2
        url = f"http://{args.host}/marquee"
        payload = {"text": args.text, "color": args.colour, "loop": not args.no_loop}
        if args.speed_px is not None:
            payload["speed_px"] = args.speed_px
        else:
            payload["speed_ms"] = max(20, min(300, args.speed_ms))

    for attempt in range(1, args.retries + 1):
        try:
            code, body, ms = post(url, payload, args.timeout)
            print(f"ok  HTTP {code} {body} in {ms:.0f} ms (attempt {attempt})")
            return 0
        except (urllib.error.URLError, OSError) as exc:
            print(f"fail attempt {attempt}/{args.retries}: {exc}", file=sys.stderr)
            if attempt == args.retries:
                break
            time.sleep(min(2.0 * attempt, 5.0))
    print("giving up: check [RST] lines on the panel's serial", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
