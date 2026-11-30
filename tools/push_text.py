"""Push one UTF-8 text to the panel, rate limited and retried.

Usage:  python tools/push_text.py --host 192.168.99.38 --text "你好 hello"
        python tools/push_text.py --host 192.168.99.38 --text "..." --colour "#00ff00" --align center
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def post(url, body, content_type, timeout):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": content_type})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace").strip(), (time.time() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.99.38")
    ap.add_argument("--text", required=True)
    ap.add_argument("--colour", default="#ffffff")
    ap.add_argument("--align", default="left", choices=["left", "center", "right"])
    ap.add_argument("--y", type=int, default=0)
    ap.add_argument("--throttle", type=float, default=1.0, help="seconds between pushes")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=8.0)
    args = ap.parse_args()

    url = f"http://{args.host}/text"
    payload = json.dumps({"text": args.text, "color": args.colour,
                          "align": args.align, "y": args.y}).encode("utf-8")
    for attempt in range(1, args.retries + 1):
        try:
            code, body, ms = post(url, payload, "application/json", args.timeout)
            print(f"ok  HTTP {code} {body!r} in {ms:.0f} ms (attempt {attempt})")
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
