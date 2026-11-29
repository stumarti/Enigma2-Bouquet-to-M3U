import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))
import boxview  # noqa: E402

SREF = "1:0:19:1B1D:802:2:11A0000:0:0:0:"
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class FakeOpenWebif(object):
    """Just enough of OpenWebif and the stream port for boxview."""

    def __init__(self, grab_bytes=b"JPEGDATA", require_auth=None):
        self.grab_bytes = grab_bytes
        self.require_auth = require_auth
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                query = dict(urllib.parse.parse_qsl(parsed.query))
                fake.requests.append((parsed.path, query,
                                      self.headers.get("Authorization")))
                if fake.require_auth and \
                        self.headers.get("Authorization") != fake.require_auth:
                    return self.reply(401, b"login", "text/plain")
                if parsed.path == "/grab":
                    return self.reply(200, fake.grab_bytes, "image/jpeg")
                if parsed.path == "/api/remotecontrol":
                    return self.reply(200, json.dumps({"result": True}).encode(),
                                      "application/json")
                if parsed.path == "/api/statusinfo":
                    return self.reply(200, json.dumps({
                        "currservice_serviceref": SREF,
                        "currservice_name": "BBC One",
                        "inStandby": "false"}).encode(), "application/json")
                if parsed.path == "/api/about":
                    return self.reply(200, json.dumps(
                        {"info": {"imagedistro": "pure2"}}).encode(),
                        "application/json")
                if parsed.path == "/" + SREF:
                    self.send_response(200)
                    self.end_headers()
                    try:
                        for _ in range(100):
                            self.wfile.write(b"\x47" * 188 * 10)
                            self.wfile.flush()
                            time.sleep(0.02)
                    except OSError:
                        pass
                    return
                self.reply(404, b"nope", "text/plain")

            def reply(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def paths(self):
        return [p for p, _, _ in self.requests]


class BoxviewTestCase(unittest.TestCase):

    def setUp(self):
        self.fake = FakeOpenWebif()
        self.addCleanup(self.fake.stop)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def run_cli(self, *argv):
        return boxview.main(["--box", "127.0.0.1",
                             "--port", str(self.fake.port),
                             "--stream-port", str(self.fake.port),
                             "--out-dir", self.dir] + list(argv))


class KeyCodeTest(unittest.TestCase):

    def test_names_and_codes(self):
        self.assertEqual(boxview.key_code("OK"), 352)
        self.assertEqual(boxview.key_code("menu"), 139)
        self.assertEqual(boxview.key_code("1"), 2)
        self.assertEqual(boxview.key_code("0"), 11)
        self.assertEqual(boxview.key_code("352"), 352)

    def test_unknown(self):
        with self.assertRaises(ValueError):
            boxview.key_code("selfdestruct")


class CommandsTest(BoxviewTestCase):

    def test_shot(self):
        path = self.run_cli("shot", "--mode", "osd", "--format", "jpg")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"JPEGDATA")
        self.assertTrue(path.startswith(self.dir))
        _, query, _ = self.fake.requests[-1]
        self.assertEqual(query["mode"], "osd")
        self.assertEqual(query["format"], "jpg")
        self.assertEqual(query["r"], "1280")

    def test_shot_to_named_file(self):
        out = os.path.join(self.dir, "sub", "me.png")
        self.assertEqual(self.run_cli("shot", "-o", out), out)
        self.assertTrue(os.path.isfile(out))

    def test_keys_then_shot(self):
        path = self.run_cli("key", "menu", "down", "ok", "--delay", "0",
                            "--shot", "--settle", "0")
        commands = [q["command"] for p, q, _ in self.fake.requests
                    if p == "/api/remotecontrol"]
        self.assertEqual(commands, ["139", "108", "352"])
        self.assertEqual(self.fake.paths()[-1], "/grab")
        self.assertTrue(os.path.isfile(path))

    def test_long_press(self):
        self.run_cli("key", "power", "--long")
        _, query, _ = self.fake.requests[-1]
        self.assertEqual(query, {"command": "116", "type": "long"})

    def test_record_frames_only(self):
        frames = self.run_cli("record", "-s", "1", "--fps", "4", "--no-video")
        names = sorted(os.listdir(frames))
        self.assertGreaterEqual(len(names), 3)
        self.assertEqual(names[0], "frame_00001.jpg")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_record_to_mp4(self):
        jpg = os.path.join(self.dir, "src.jpg")
        subprocess.check_call(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", "color=c=blue:s=65x37", "-frames:v", "1", jpg])
        with open(jpg, "rb") as f:
            self.fake.grab_bytes = f.read()
        mp4 = self.run_cli("record", "-s", "1", "--fps", "3")
        self.assertTrue(mp4.endswith(".mp4"))
        self.assertGreater(os.path.getsize(mp4), 0)

    def test_clip_saves_current_stream(self):
        path = self.run_cli("clip", "-s", "0.5")
        self.assertIn("/" + SREF, self.fake.paths())
        size = os.path.getsize(path)
        self.assertGreater(size, 0)
        with open(path, "rb") as f:
            self.assertEqual(f.read(1), b"\x47")

    def test_info(self):
        status = self.run_cli("info")
        self.assertEqual(status["currservice_name"], "BBC One")
        self.assertEqual(status["about"], {"imagedistro": "pure2"})

    def test_missing_box_address(self):
        with mock_env(BOXVIEW_HOST=None):
            with self.assertRaises(SystemExit):
                boxview.main(["shot"])

    def test_unreachable_box(self):
        with self.assertRaises(SystemExit) as cm:
            boxview.main(["--box", "127.0.0.1", "--port", "1",
                          "--out-dir", self.dir, "shot"])
        self.assertIn("can't reach the box", str(cm.exception))


class AuthTest(unittest.TestCase):

    def test_basic_auth_sent(self):
        box = boxview.Box("127.0.0.1", user="root", password="pw")
        fake = FakeOpenWebif(require_auth=box._auth)
        self.addCleanup(fake.stop)
        box.port = fake.port
        self.assertEqual(box.grab(), b"JPEGDATA")

    def test_login_required_message(self):
        fake = FakeOpenWebif(require_auth="Basic x")
        self.addCleanup(fake.stop)
        box = boxview.Box("127.0.0.1", port=fake.port)
        with self.assertRaises(SystemExit) as cm:
            box.grab()
        self.assertIn("BOXVIEW_USER", str(cm.exception))


class ServeTest(BoxviewTestCase):

    def setUp(self):
        super().setUp()
        box = boxview.Box("127.0.0.1", port=self.fake.port)
        self.view = ThreadingHTTPServer(("127.0.0.1", 0),
                                        boxview.make_view_handler(box))
        threading.Thread(target=self.view.serve_forever, daemon=True).start()
        self.addCleanup(self.view.server_close)
        self.addCleanup(self.view.shutdown)
        self.base = "http://127.0.0.1:%d" % self.view.server_address[1]

    def fetch(self, path, method="GET"):
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with _opener.open(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page(self):
        code, body = self.fetch("/")
        self.assertEqual(code, 200)
        self.assertIn(b"/screen.jpg", body)
        self.assertIn(b"press('ok')", body)

    def test_screen_modes(self):
        for path, mode in (("/screen.jpg", "all"), ("/osd.jpg", "osd"),
                           ("/video.jpg", "video")):
            with self.subTest(path=path):
                self.assertEqual(self.fetch(path), (200, b"JPEGDATA"))
                self.assertEqual(self.fake.requests[-1][1]["mode"], mode)

    def test_key(self):
        self.assertEqual(self.fetch("/key/ok", "POST")[0], 200)
        self.assertEqual(self.fake.requests[-1][1]["command"], "352")
        self.assertEqual(self.fetch("/key/bogus", "POST")[0], 400)
        self.assertEqual(self.fetch("/key/ok")[0], 404)  # GET can't press

    def test_info_and_404(self):
        code, body = self.fetch("/info")
        self.assertEqual(json.loads(body)["currservice_name"], "BBC One")
        self.assertEqual(self.fetch("/nope")[0], 404)

    def test_box_error_is_502(self):
        self.fake.stop()
        self.assertEqual(self.fetch("/screen.jpg")[0], 502)


class mock_env(object):
    """Temporarily set (or with None, remove) environment variables."""

    def __init__(self, **values):
        self.values = values
        self.saved = {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
