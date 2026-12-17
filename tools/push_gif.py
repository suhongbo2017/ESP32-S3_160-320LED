"""Push a GIF to the panel animation buffer (C 方案) and play it.

Device contract (frames are 128x64 RGB565 little-endian, 16384 B each):
    POST /anim/begin  {"frames":N,"delay_ms":d}
    POST /anim/frame?i=<idx>   body = 16384 B raw frame
    POST /anim/play   {"loop":true}
    POST /anim/stop
    GET  /anim/status

Usage:  python tools/push_gif.py --in a.gif --host 192.168.99.38
        python tools/push_gif.py --in a.gif --fit cover --fps 20 --max-frames 120 --once
        python tools/push_gif.py --host 192.168.99.38 --stop

Frame delay comes from the GIF (median of its per-frame delays, in ms); --fps overrides it.
The frame cap defaults to the device's own /anim/status max_frames; playback rate is read back from
the device's shown/elapsed_ms counters, so no external polling of `cur` is needed.
Frames are uploaded one by one and paced to the target fps, so the panel sees the rate it will play at.
"""
import argparse
import json
import statistics
import struct
import sys
import time
import urllib.error
import urllib.request

W, H = 128, 64
FRAME_BYTES = W * H * 2
DEFAULT_MAX_FRAMES = 100   # firmware ANIM_MAX_FRAMES; overridden by /anim/status max_frames


def log(msg):
    print(msg, flush=True)


def warn(msg):
    print(msg, file=sys.stderr, flush=True)


class Device:
    def __init__(self, host, timeout, retries):
        self.base = f"http://{host}"
        self.timeout = timeout
        self.retries = retries

    def _once(self, method, path, body=None, ctype="application/json"):
        req = urllib.request.Request(
            self.base + path,
            data=body,
            method=method,
            headers={"Content-Type": ctype} if body is not None else {},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, r.read().decode("utf-8", "replace").strip()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace").strip()

    def call(self, method, path, body=None, ctype="application/json", what=None):
        """Return (status, text). Retries network errors and 5xx; 4xx is final."""
        what = what or f"{method} {path}"
        last = (0, "")
        for attempt in range(1, self.retries + 1):
            try:
                status, text = self._once(method, path, body, ctype)
            except (urllib.error.URLError, OSError) as exc:
                last = (0, str(exc))
                warn(f"{what}: attempt {attempt}/{self.retries} failed: {exc}")
                if attempt < self.retries:
                    time.sleep(min(0.5 * attempt, 2.0))
                continue
            if status >= 500:
                last = (status, text)
                warn(f"{what}: attempt {attempt}/{self.retries} got HTTP {status} {text!r}")
                if attempt < self.retries:
                    time.sleep(min(0.5 * attempt, 2.0))
                continue
            return status, text
        return last


def load_frames(path, fit, max_frames, fps_override):
    from PIL import Image

    im = Image.open(path)
    total = getattr(im, "n_frames", 1)
    keep = total
    if max_frames and total > max_frames:
        warn(f"warning: {path} has {total} frames, cap {max_frames} -> truncating to {max_frames}")
        keep = max_frames

    frames, delays = [], []
    for i in range(keep):
        im.seek(i)
        frames.append(fit_rgb565(im.convert("RGB"), fit))
        d = im.info.get("duration")
        delays.append(int(d) if d else 100)
    im.close()

    if fps_override:
        fps, delay_ms = float(fps_override), int(round(1000.0 / float(fps_override)))
    else:
        delay_ms = max(10, int(statistics.median(delays)))
        fps = 1000.0 / delay_ms
    return frames, total, fps, delay_ms


def fit_rgb565(im, fit):
    from PIL import Image

    sw, sh = im.size
    if fit == "stretch":
        return to_rgb565(im.resize((W, H), Image.LANCZOS))
    k = min(W / sw, H / sh) if fit == "contain" else max(W / sw, H / sh)
    nw, nh = max(1, round(sw * k)), max(1, round(sh * k))
    im = im.resize((nw, nh), Image.LANCZOS)
    if fit == "cover":
        x0, y0 = (nw - W) // 2, (nh - H) // 2
        return to_rgb565(im.crop((x0, y0, x0 + W, y0 + H)))
    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    canvas.paste(im, ((W - nw) // 2, (H - nh) // 2))
    return to_rgb565(canvas)


def to_rgb565(im):
    raw = im.tobytes()
    buf = bytearray(FRAME_BYTES)
    for n in range(W * H):
        i = 3 * n
        c = ((raw[i] & 0xF8) << 8) | ((raw[i + 1] & 0xFC) << 3) | (raw[i + 2] >> 3)
        struct.pack_into("<H", buf, 2 * n, c)
    return bytes(buf)


def describe(status, text):
    if status == 413:
        return ("device buffer full (HTTP 413): it can hold fewer frames than requested - "
                f"lower --max-frames and try again; device says {text or '<empty body>'}")
    if status == 0:
        return f"no answer from device: {text}"
    if status >= 400:
        return f"device refused (HTTP {status}): {text or '<empty body>'}"
    return f"HTTP {status} {text!r}"


def dump_status(dev):
    status, text = dev.call("GET", "/anim/status", what="GET /anim/status")
    if status == 200:
        log(f"/anim/status -> {text}")
        try:
            st = json.loads(text)
        except ValueError:
            return None
        return st
    warn(f"/anim/status: {describe(status, text)}")
    return None


def device_cap(dev):
    """Frame count the device's /anim buffer can hold, from /anim/status max_frames."""
    status, text = dev.call("GET", "/anim/status", what="GET /anim/status")
    if status != 200:
        warn(f"cannot read device frame cap: {describe(status, text)}")
        return None
    try:
        cap = int(json.loads(text)["max_frames"])
    except (ValueError, KeyError, TypeError):
        warn(f"device did not report max_frames in /anim/status: {text!r}")
        return None
    return cap if cap > 0 else None


def playback_fps(st):
    """Real playback rate from the device's own counters: frames shown / elapsed time."""
    if not st:
        return None
    shown, elapsed = st.get("shown"), st.get("elapsed_ms")
    if not isinstance(shown, int) or not isinstance(elapsed, int) or elapsed <= 0:
        return None
    return shown * 1000.0 / elapsed


def main():
    ap = argparse.ArgumentParser(description="Upload a GIF to the panel /anim buffer and play it.")
    ap.add_argument("--in", dest="inp", help="GIF to upload")
    ap.add_argument("--host", default="192.168.99.38")
    ap.add_argument("--fit", default="contain", choices=["contain", "cover", "stretch"])
    ap.add_argument("--fps", type=float, help="override the GIF's own frame rate")
    ap.add_argument("--max-frames", type=int, default=None,
                    help=f"frames to send at most (default: the device's /anim/status max_frames, "
                         f"fallback {DEFAULT_MAX_FRAMES})")
    ap.add_argument("--loop", dest="loop", action="store_true", default=True)
    ap.add_argument("--once", dest="loop", action="store_false")
    ap.add_argument("--stop", action="store_true", help="only stop playback and exit")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=10.0)
    args = ap.parse_args()

    dev = Device(args.host, args.timeout, args.retries)

    if args.stop:
        status, text = dev.call("POST", "/anim/stop", b"{}", what="POST /anim/stop")
        if status != 200:
            warn(f"stop failed: {describe(status, text)}")
            return 1
        log(f"stopped -> {text!r}")
        dump_status(dev)
        return 0

    if not args.inp:
        ap.error("--in is required unless --stop is given")

    if args.max_frames is None:
        dev_cap = device_cap(dev)
        cap = dev_cap if dev_cap else DEFAULT_MAX_FRAMES
        log(f"frame cap {cap} (from /anim/status max_frames)" if dev_cap else
            f"frame cap {cap} (device did not report max_frames; firmware default)")
    else:
        cap = args.max_frames
        log(f"frame cap {cap} (--max-frames)")

    t0 = time.time()
    try:
        frames, total, fps, delay_ms = load_frames(args.inp, args.fit, cap, args.fps)
    except (OSError, ValueError) as exc:
        warn(f"cannot read {args.inp}: {exc}")
        return 2
    if not frames:
        warn(f"{args.inp} has no frames")
        return 2
    n = len(frames)
    log(f"{args.inp}: {total} frames in file, sending {n} ({W}x{H} RGB565, {FRAME_BYTES} B each)")
    log(f"decode+convert: {(time.time()-t0)*1000:.0f} ms, target {fps:.1f} fps (delay_ms={delay_ms})"
        + ("" if args.fps else f", from GIF median"))

    status, text = dev.call("POST", "/anim/begin",
                            json.dumps({"frames": n, "delay_ms": delay_ms}).encode(),
                            what="POST /anim/begin")
    if status != 200:
        warn(f"begin failed: {describe(status, text)}")
        return 1
    log(f"begin ok -> {text!r}")

    period = 1.0 / fps if fps > 0 else 0.0
    times = []
    t_up = time.time()
    for i, frame in enumerate(frames):
        t = time.time()
        status, text = dev.call("POST", f"/anim/frame?i={i}", frame,
                                ctype="application/octet-stream", what=f"POST /anim/frame?i={i}")
        if status != 200:
            warn(f"frame {i} failed: {describe(status, text)}")
            dev.call("POST", "/anim/stop", b"{}", what="POST /anim/stop")
            return 1
        dt = time.time() - t
        times.append(dt * 1000)
        log(f"  frame {i+1}/{n}  {dt*1000:6.1f} ms  {text!r}")
        if period and i + 1 < n:
            time.sleep(max(0.0, period - dt))
    up = time.time() - t_up

    status, text = dev.call("POST", "/anim/play",
                            json.dumps({"loop": bool(args.loop)}).encode(), what="POST /anim/play")
    if status != 200:
        warn(f"play failed: {describe(status, text)}")
        return 1
    log(f"play ok -> {text!r}")

    med = statistics.median(times) if times else 0.0
    log(f"uploaded {n} frames, {n*FRAME_BYTES} B, {up:.2f} s wall "
        f"({n/up:.1f} fps achieved), frame time median {med:.1f} ms "
        f"min {min(times):.1f} max {max(times):.1f}")
    log(f"fps set: {fps:.1f} (delay_ms={delay_ms}), loop={bool(args.loop)}")

    time.sleep(1.0)          # let the device accumulate shown/elapsed_ms so the readback is meaningful
    st = dump_status(dev)
    if st is not None:
        if st.get("frames") not in (None, n):
            warn(f"warning: device reports frames={st.get('frames')}, script sent {n}")
        pf = playback_fps(st)
        if pf is not None:
            log(f"playback: shown={st['shown']} elapsed_ms={st['elapsed_ms']} -> {pf:.2f} fps "
                f"(delay_ms={delay_ms} asks {fps:.1f} fps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
