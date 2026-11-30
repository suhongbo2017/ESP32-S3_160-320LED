"""Send one notification to the panel (queued, capacity 8).

Usage:  python tools/push_notify.py --text "开会 10:30 会议室 A"
        python tools/push_notify.py --text "..." --colour "#00ff88" --hold-ms 5000
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def post(url, payload, timeout):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace").strip(), (time.time() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.99.38")
    ap.add_argument("--text", required=True)
    ap.add_argument("--colour", default="#ffffff")
    ap.add_argument("--align", default="center", choices=["center", "left"])
    ap.add_argument("--hold-ms", type=int, default=3000)
    ap.add_argument("--bg", default="#000000")
    ap.add_argument("--throttle", type=float, default=1.0)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=8.0)
    args = ap.parse_args()

    payload = {"text": args.text, "color": args.colour, "align": args.align,
               "hold_ms": args.hold_ms, "bg": args.bg}
    for attempt in range(1, args.retries + 1):
        try:
            code, body, ms = post(f"http://{args.host}/notify", payload, args.timeout)
            print(f"ok  HTTP {code} {body} in {ms:.0f} ms (attempt {attempt})")
            time.sleep(args.throttle)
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
