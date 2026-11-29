import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "box-update.sh")
REPO = "/stumarti/Enigma2-Bouquet-to-M3U"
PKG = "enigma2-plugin-extensions-bouquettom3u"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
SHELL = shutil.which("dash") or shutil.which("sh")

# Fake receiver commands. The fake opkg drains stdin, like a command that
# prompts would, to prove the script survives being piped into sh.
FAKE_OPKG = """#!/bin/sh
cat >/dev/null
echo "opkg $*" >> "$CALLS"
if [ "$1" = status ] && [ -z "${NOT_INSTALLED:-}" ]; then
    echo "Status: install ok installed"
fi
exit 0
"""
FAKE_LOG = """#!/bin/sh
echo "$(basename "$0") $*" >> "$CALLS"
"""


def branch_tarball(top):
    """A tarball shaped like GitHub's branch archives (built from this tree)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT,
                      pax_headers={"comment": COMMIT}) as tar:
        for rel in ("CONTROL/control", "src/BouquetToM3U"):
            tar.add(os.path.join(ROOT, rel), arcname=top + "/" + rel,
                    filter=lambda t: None if "__pycache__" in t.name else t)
    return buf.getvalue()


class FakeGitHub(object):

    def __init__(self):
        self.files = {
            REPO + "/releases/latest/download/%s.ipk" % PKG: b"IPK",
            REPO + "/archive/refs/heads/main.tar.gz":
                branch_tarball("Enigma2-Bouquet-to-M3U-main"),
            REPO + "/archive/refs/heads/claude/feature.tar.gz":
                branch_tarball("Enigma2-Bouquet-to-M3U-claude-feature"),
        }
        files = self.files

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = files.get(self.path)
                self.send_response(200 if body else 404)
                self.end_headers()
                self.wfile.write(body or b"")

            def log_message(self, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@unittest.skipUnless(SHELL and shutil.which("curl"), "needs sh and curl")
class BoxUpdateTest(unittest.TestCase):

    def setUp(self):
        self.github = FakeGitHub()
        self.addCleanup(self.github.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        for name, body in (("opkg", FAKE_OPKG), ("init", FAKE_LOG),
                           ("sleep", FAKE_LOG)):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(body)
            os.chmod(path, 0o755)

        self.plugin = os.path.join(self.tmp, "BouquetToM3U")
        os.makedirs(os.path.join(self.plugin, "__pycache__"))
        with open(os.path.join(self.plugin, "__init__.py"), "w") as f:
            f.write('__version__ = "1.2.0"\n')
        self.calls = os.path.join(self.tmp, "calls")
        open(self.calls, "w").close()

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        env.update(PATH=self.bin + os.pathsep + env["PATH"],
                   NO_PROXY="127.0.0.1", no_proxy="127.0.0.1",
                   BTM_GITHUB=self.github.url, BTM_PLUGIN_DIR=self.plugin,
                   CALLS=self.calls, **extra)
        return env

    def run_script(self, *args, piped=False, **env):
        if piped:  # like `wget -qO- .../box-update.sh | sh -s -- ARGS`
            with open(SCRIPT, "rb") as f:
                return subprocess.run([SHELL, "-s", "--"] + list(args),
                                      stdin=f, env=self.env(**env),
                                      capture_output=True, text=True,
                                      timeout=60)
        return subprocess.run([SHELL, SCRIPT] + list(args),
                              stdin=subprocess.DEVNULL, env=self.env(**env),
                              capture_output=True, text=True, timeout=60)

    def calls_made(self):
        with open(self.calls) as f:
            return f.read().splitlines()

    def installed_version(self):
        with open(os.path.join(self.plugin, "__init__.py")) as f:
            for line in f:
                if line.startswith("__version__"):
                    return line.split('"')[1]

    def test_latest_release(self):
        r = self.run_script("--no-restart")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls_made()
        self.assertEqual(len(calls), 1)
        self.assertRegex(calls[0], r"^opkg install /tmp/bouquettom3u\.\w+/%s\.ipk$"
                         % PKG)

    def test_branch_copies_sources_and_stamps_version(self):
        r = self.run_script("--branch", "main", "--no-restart")
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("plugin.py", "generator.py", "httpserver.py",
                     "plugin.png"):
            self.assertTrue(os.path.isfile(os.path.join(self.plugin, name)),
                            name)
        with open(os.path.join(ROOT, "CONTROL", "control")) as f:
            base = [l.split()[1] for l in f if l.startswith("Version:")][0]
        self.assertEqual(self.installed_version(), base + "+git.0123456")
        self.assertIn("Installed main (%s+git.0123456)." % base, r.stdout)
        # Stale bytecode is replaced by freshly compiled files.
        self.assertTrue(any(n.startswith("plugin.")
                            for n in os.listdir(os.path.join(self.plugin,
                                                             "__pycache__"))))

    def test_branch_name_with_slash(self):
        r = self.run_script("--branch", "claude/feature", "--no-restart")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.plugin, "plugin.py")))

    def test_branch_requires_installed_package(self):
        r = self.run_script("--branch", "main", NOT_INSTALLED="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Install the release first", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.plugin, "plugin.py")))

    def test_unknown_branch(self):
        r = self.run_script("--branch", "nope", "--no-restart")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Download failed", r.stderr)
        self.assertEqual(self.installed_version(), "1.2.0")

    def test_restarts_enigma2_by_default(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls_made()[-3:], ["init 4", "sleep 3", "init 3"])

    def test_piped_into_sh_survives_stdin_readers(self):
        r = self.run_script("--branch", "main", piped=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        # The fake opkg drained stdin; the script still ran to the end.
        self.assertEqual(self.calls_made()[-3:], ["init 4", "sleep 3", "init 3"])
        self.assertIn("+git.0123456", self.installed_version())

    def test_bad_option(self):
        r = self.run_script("--frobnicate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown option", r.stderr)

    def test_temp_dir_cleaned_up(self):
        before = set(os.listdir("/tmp"))
        self.run_script("--branch", "main", "--no-restart")
        leftovers = {n for n in set(os.listdir("/tmp")) - before
                     if n.startswith("bouquettom3u.")}
        self.assertEqual(leftovers, set())


if __name__ == "__main__":
    unittest.main()
