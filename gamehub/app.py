"""Window (Edge WebView2) around ui/index.html. `--dev` serves the page for a normal browser
at http://127.0.0.1:8781/ ; add `--dry` to report launcher commands instead of running them."""
import json
import mimetypes
import os
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for _n in ("stdout", "stderr"):                 # windowed exe has no console
    if getattr(sys, _n) is None:
        setattr(sys, _n, open(os.devnull, "w", encoding="utf-8"))

if "--dev" in sys.argv:                         # testing never touches the real settings
    os.environ.setdefault("GAMEHUB_DATA", os.path.join(tempfile.gettempdir(), "gamehub-dev"))

from .api import DATA, Api  # noqa: E402

UI = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui"))
DEV_PORT = 8781
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml"}


def make_server(api, port, dev):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, data=b"", ctype="application/json", cache="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(data)

        def _local(self):                        # refuse other sites reaching us through DNS tricks
            return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}")

        def do_GET(self):
            path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
            if not self._local():
                return self._send(403)
            part = path.strip("/").split("/")
            if part[0] == "img" and len(part) == 4:
                full, cache = api._image(*part[1:]), "max-age=86400"
            else:
                full, cache = os.path.realpath(os.path.join(UI, path.lstrip("/") or "index.html")), "no-store"
                if not full.startswith(UI + os.sep):
                    full = None
            if not full or not os.path.isfile(full):
                return self._send(404)
            with open(full, "rb") as f:
                ext = os.path.splitext(full)[1].lower()
                ctype = TYPES.get(ext) or mimetypes.guess_type(full)[0] or "application/octet-stream"
                self._send(200, f.read(), ctype, cache)

        def do_POST(self):                       # browser testing only; the real window uses js_api
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            name = self.path.removeprefix("/api/")
            fn = None if name.startswith("_") else getattr(api, name, None)
            same = self.headers.get("Origin") == f"http://{self.headers.get('Host')}"
            if not dev or not self._local() or not same or not callable(fn):
                return self._send(403)
            self._send(200, json.dumps(fn(*json.loads(body or b"[]"))).encode())

    return ThreadingHTTPServer(("127.0.0.1", port), H)


def main():
    api = Api(dry="--dry" in sys.argv)
    if "--dev" in sys.argv:
        print(f"GameHub dev UI: http://127.0.0.1:{DEV_PORT}/", flush=True)
        make_server(api, DEV_PORT, True).serve_forever()
        return
    import ctypes
    import webview
    k, u = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    k.CreateMutexW(None, False, "GameHubWindow")
    if ctypes.get_last_error() == 183:                  # already open: show that window instead of a second one
        u.FindWindowW.restype = ctypes.c_void_p
        h = ctypes.c_void_p(u.FindWindowW(None, "GameHub"))
        u.ShowWindow(h, 9)
        u.SetForegroundWindow(h)
        return
    server = make_server(api, 0, False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api._window = webview.create_window("GameHub", f"http://127.0.0.1:{server.server_port}/?app=1&theme={api._cfg['prefs']['theme']}", js_api=api,
                          width=1380, height=880, min_size=(940, 620), background_color="#33383E" if api._cfg["prefs"]["theme"] == "glass" else "#F5FBFD")
    threading.Thread(target=api._refresh_lists, daemon=True).start()
    if not api._dry:
        api._jobs.restore()
    webview.start(gui="edgechromium", private_mode=False, storage_path=os.path.join(DATA, "web"))
    api._qr.stop()
    api._jobs.close()
