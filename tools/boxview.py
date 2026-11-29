#!/usr/bin/env python3
"""boxview: see and drive an Enigma 2 receiver from your desktop.

A development aid for the plugin. Everything goes through OpenWebif on
the box (screen grabs, remote-control keys, status) and the box's stream
port, so nothing extra is installed on the receiver. Python 3 standard
library only; ffmpeg is used for MP4 output if it is on PATH.

    python3 tools/boxview.py shot                    # screenshot -> debug/
    python3 tools/boxview.py key menu down ok --shot # press keys, then grab
    python3 tools/boxview.py record -s 10            # 10 s of screen grabs
    python3 tools/boxview.py clip -s 10              # 10 s of the live stream
    python3 tools/boxview.py info                    # channel, standby, image
    python3 tools/boxview.py serve                   # live view on localhost

The box address comes from --box or $BOXVIEW_HOST. If OpenWebif needs a
login, set $BOXVIEW_USER and $BOXVIEW_PASSWORD.
"""

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_OUT = "debug"

# Linux input key codes, as OpenWebif's /api/remotecontrol expects them.
KEYS = {
    "power": 116, "ok": 352, "exit": 174, "back": 174, "menu": 139,
    "up": 103, "down": 108, "left": 105, "right": 106,
    "red": 398, "green": 399, "yellow": 400, "blue": 401,
    "info": 358, "epg": 365, "help": 138, "text": 388,
    "audio": 392, "video": 393, "tv": 377, "radio": 385,
    "volup": 115, "voldown": 114, "mute": 113,
    "chup": 402, "chdown": 403, "next": 407, "previous": 412,
    "play": 207, "pause": 119, "stop": 128, "record": 167,
    "rewind": 168, "fastforward": 208,
    "0": 11, "1": 2, "2": 3, "3": 4, "4": 5,
    "5": 6, "6": 7, "7": 8, "8": 9, "9": 10,
}


def key_code(name):
    """Key name (case-insensitive) or a raw numeric code."""
    name = str(name).lower()
    if name.isdigit() and len(name) > 1:
        return int(name)
    if name in KEYS:
        return KEYS[name]
    raise ValueError("unknown key %r (known: %s, or a numeric code)"
                     % (name, ", ".join(sorted(KEYS))))


class Box(object):
    """Thin client for OpenWebif and the stream port on a receiver."""

    def __init__(self, host, port=80, stream_port=8001, user=None,
                 password=None, timeout=15):
        self.host = host
        self.port = port
        self.stream_port = stream_port
        self.timeout = timeout
        self._auth = None
        if user:
            token = base64.b64encode(
                ("%s:%s" % (user, password or "")).encode()).decode()
            self._auth = "Basic " + token
        # Talk to the box directly, never through a configured proxy.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}))

    def url(self, path, port=None, **params):
        url = "http://%s:%d%s" % (self.host, port or self.port, path)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return url

    def _open(self, url, timeout=None):
        req = urllib.request.Request(url)
        if self._auth:
            req.add_header("Authorization", self._auth)
        try:
            return self._opener.open(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SystemExit("OpenWebif wants a login: set BOXVIEW_USER "
                                 "and BOXVIEW_PASSWORD")
            raise

    def get(self, path, **params):
        with self._open(self.url(path, **params)) as resp:
            return resp.read()

    def get_json(self, path, **params):
        return json.loads(self.get(path, **params))

    def grab(self, mode="all", fmt="jpg", width=1280):
        """Screen grab. mode: all (video + menus), osd (menus only) or video."""
        # The t parameter defeats any caching between grabs.
        return self.get("/grab", format=fmt, mode=mode, r=width,
                        t=int(time.time() * 1000))

    def press(self, name, long=False):
        params = {"command": key_code(name)}
        if long:
            params["type"] = "long"
        return self.get_json("/api/remotecontrol", **params)

    def status(self):
        return self.get_json("/api/statusinfo")

    def stream_url(self, sref=None):
        if sref is None:
            sref = self.status().get("currservice_serviceref", "")
        if not sref:
            raise SystemExit("no service is playing (is the box in standby?)")
        return self.url("/" + sref, port=self.stream_port)

    def save_stream(self, path, seconds, sref=None):
        """Copy the raw transport stream for `seconds`. Returns bytes saved."""
        deadline = time.time() + seconds
        size = 0
        with self._open(self.stream_url(sref), timeout=seconds + 15) as resp, \
                open(path, "wb") as out:
            while time.time() < deadline:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                size += len(chunk)
        return size


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def _out_path(args, default_name):
    if args.output:
        path = args.output
    else:
        path = os.path.join(args.out_dir, default_name)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path


def cmd_shot(box, args):
    data = box.grab(args.mode, args.format, args.width)
    path = _out_path(args, "shot-%s.%s" % (_stamp(), args.format))
    with open(path, "wb") as f:
        f.write(data)
    print(os.path.abspath(path))
    return path


def cmd_key(box, args):
    for i, name in enumerate(args.keys):
        if i:
            time.sleep(args.delay)
        box.press(name, long=args.long)
        print("pressed %s" % name)
    if args.shot:
        time.sleep(args.settle)
        args.output = None
        return cmd_shot(box, args)
    return None


def cmd_record(box, args):
    """Screen grabs at a fixed rate; encoded to MP4 when ffmpeg exists."""
    frames_dir = os.path.join(args.out_dir, "record-%s" % _stamp())
    os.makedirs(frames_dir)
    interval = 1.0 / args.fps
    deadline = time.time() + args.seconds
    count = 0
    while time.time() < deadline:
        started = time.time()
        data = box.grab(args.mode, "jpg", args.width)
        count += 1
        with open(os.path.join(frames_dir, "frame_%05d.jpg" % count),
                  "wb") as f:
            f.write(data)
        time.sleep(max(0.0, interval - (time.time() - started)))
    print("%d frames in %s" % (count, os.path.abspath(frames_dir)))

    ffmpeg = shutil.which("ffmpeg")
    if args.no_video or not ffmpeg or count == 0:
        if not args.no_video and not ffmpeg:
            print("ffmpeg not found: kept the frames only")
        return frames_dir
    path = _out_path(args, os.path.basename(frames_dir) + ".mp4")
    subprocess.check_call([
        ffmpeg, "-y", "-loglevel", "error", "-framerate", str(args.fps),
        "-i", os.path.join(frames_dir, "frame_%05d.jpg"),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", path])
    print(os.path.abspath(path))
    return path


def cmd_clip(box, args):
    """Raw recording of the live channel (video only, no menus)."""
    path = _out_path(args, "clip-%s.ts" % _stamp())
    size = box.save_stream(path, args.seconds, args.sref)
    print("%s (%d KB)" % (os.path.abspath(path), size // 1024))
    return path


def cmd_info(box, args):
    status = box.status()
    try:
        status["about"] = box.get_json("/api/about").get("info", {})
    except Exception as e:  # older OpenWebif or restricted; status is enough
        status["about_error"] = str(e)
    print(json.dumps(status, indent=2, sort_keys=True))
    return status


VIEW_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>boxview</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{margin:0;background:#111;color:#ddd;font:14px system-ui,sans-serif}
 main{max-width:1280px;margin:0 auto;padding:12px}
 img{width:100%;background:#000;display:block}
 .keys{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
 button{padding:8px 12px;border:0;border-radius:4px;background:#333;color:#eee}
 .red{background:#9f1313}.green{background:#1f771f}
 .yellow{background:#a08500}.blue{background:#18188b}
 #status{opacity:.7}
</style></head><body><main>
<img id="screen" alt="receiver screen">
<div class="keys">{{BUTTONS}}</div>
<div id="status"></div>
<script>
const img = document.getElementById("screen");
const status = document.getElementById("status");
function refresh() { img.src = "/screen.jpg?t=" + Date.now(); }
img.onload = () => { status.textContent = "Updated " +
  new Date().toLocaleTimeString(); setTimeout(refresh, {{INTERVAL}}); };
img.onerror = () => { status.textContent = "Grab failed, retrying";
  setTimeout(refresh, 3000); };
async function press(k) {
  const r = await fetch("/key/" + k, {method: "POST"});
  status.textContent = r.ok ? "Pressed " + k : "Key failed: " + r.status;
  setTimeout(refresh, 400);
}
refresh();
</script></main></body></html>
"""

VIEW_BUTTONS = ["power", "menu", "exit", "up", "down", "left", "right", "ok",
                "red", "green", "yellow", "blue", "info", "epg", "chup",
                "chdown", "volup", "voldown"]


def make_view_handler(box, interval_ms=1000):
    buttons = "".join(
        '<button class="%s" onclick="press(\'%s\')">%s</button>' % (k, k, k)
        for k in VIEW_BUTTONS)
    page = (VIEW_PAGE.replace("{{BUTTONS}}", buttons)
            .replace("{{INTERVAL}}", str(int(interval_ms))).encode())

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _fail(self, e):
            self._send(502, ("box error: %s\n" % e).encode(), "text/plain")

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            try:
                if path == "/":
                    self._send(200, page, "text/html; charset=utf-8")
                elif path in ("/screen.jpg", "/osd.jpg", "/video.jpg"):
                    mode = {"/screen.jpg": "all", "/osd.jpg": "osd",
                            "/video.jpg": "video"}[path]
                    self._send(200, box.grab(mode), "image/jpeg")
                elif path == "/info":
                    self._send(200, json.dumps(box.status()).encode(),
                               "application/json")
                else:
                    self._send(404, b"not found\n", "text/plain")
            except Exception as e:
                self._fail(e)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            if not path.startswith("/key/"):
                return self._send(404, b"not found\n", "text/plain")
            try:
                box.press(path[len("/key/"):])
                self._send(200, b"ok\n", "text/plain")
            except ValueError as e:
                self._send(400, ("%s\n" % e).encode(), "text/plain")
            except Exception as e:
                self._fail(e)

        def log_message(self, format, *args):
            return

    return Handler


def cmd_serve(box, args):
    server = ThreadingHTTPServer((args.bind, args.view_port),
                                 make_view_handler(box, args.interval))
    host, port = server.server_address[:2]
    print("boxview on http://%s:%d/  (screen.jpg, osd.jpg, video.jpg, info,"
          " POST key/<name>)  Ctrl-C to stop" % (host, port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        prog="boxview", description=__doc__.split("\n\n")[0])
    p.add_argument("--box", default=os.environ.get("BOXVIEW_HOST"),
                   help="receiver IP or hostname (default: $BOXVIEW_HOST)")
    p.add_argument("--port", type=int, default=80, help="OpenWebif port")
    p.add_argument("--stream-port", type=int, default=8001)
    p.add_argument("--out-dir", default=DEFAULT_OUT,
                   help="where files go (default: ./debug)")
    sub = p.add_subparsers(dest="command", required=True)

    def grab_opts(sp):
        sp.add_argument("--mode", choices=("all", "osd", "video"),
                        default="all",
                        help="all = video + menus, osd = menus only")
        sp.add_argument("--width", type=int, default=1280)

    sp = sub.add_parser("shot", help="save a screenshot")
    grab_opts(sp)
    sp.add_argument("--format", choices=("jpg", "png"), default="png")
    sp.add_argument("-o", "--output")
    sp.set_defaults(func=cmd_shot)

    sp = sub.add_parser("key", help="press remote-control keys")
    sp.add_argument("keys", nargs="+", help="e.g. menu down ok, or 352")
    sp.add_argument("--long", action="store_true", help="long press")
    sp.add_argument("--delay", type=float, default=0.5,
                    help="seconds between keys")
    sp.add_argument("--shot", action="store_true",
                    help="take a screenshot afterwards")
    sp.add_argument("--settle", type=float, default=1.0,
                    help="seconds to wait before that screenshot")
    grab_opts(sp)
    sp.add_argument("--format", choices=("jpg", "png"), default="png")
    sp.set_defaults(func=cmd_key, output=None)

    sp = sub.add_parser("record", help="screen grabs over time (to MP4)")
    sp.add_argument("-s", "--seconds", type=float, default=10)
    sp.add_argument("--fps", type=float, default=2)
    sp.add_argument("--no-video", action="store_true",
                    help="keep the frames, don't make an MP4")
    sp.add_argument("-o", "--output", help="MP4 path")
    grab_opts(sp)
    sp.set_defaults(func=cmd_record)

    sp = sub.add_parser("clip", help="record the live stream (no menus)")
    sp.add_argument("-s", "--seconds", type=float, default=10)
    sp.add_argument("--sref", help="service reference (default: current)")
    sp.add_argument("-o", "--output")
    sp.set_defaults(func=cmd_clip)

    sp = sub.add_parser("info", help="current channel, standby, image")
    sp.set_defaults(func=cmd_info)

    sp = sub.add_parser("serve", help="live view in a browser")
    sp.add_argument("--bind", default="127.0.0.1",
                    help="address to listen on (default: this PC only)")
    sp.add_argument("--port", dest="view_port", type=int, default=8765)
    sp.add_argument("--interval", type=int, default=1000,
                    help="refresh interval in ms")
    sp.set_defaults(func=cmd_serve)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.box:
        raise SystemExit("set the receiver address with --box or BOXVIEW_HOST")
    box = Box(args.box, args.port, args.stream_port,
              os.environ.get("BOXVIEW_USER"),
              os.environ.get("BOXVIEW_PASSWORD"))
    try:
        return args.func(box, args)
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit("can't reach the box at %s: %s" % (args.box, e))


if __name__ == "__main__":
    main()
