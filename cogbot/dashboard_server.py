"""Loopback-only authenticated workbench, shared by web and app windows."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
import sys
import secrets
import threading
import webbrowser

from .dashboard_api import Dashboard
from .sessions import sensitive

ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/mark.svg": ("mark.svg", "image/svg+xml")}


for asset, kind in (("xterm.js", "text/javascript"), ("xterm.css", "text/css")):
    if files("cogbot").joinpath("dashboard", asset).is_file():
        ASSETS["/" + asset] = asset, kind


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, body=None, kind="application/json"):
        if kind == "application/json":
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get_all("Host") != [self.server.host] or self.path not in ASSETS:
            return self.reply(404)
        name, kind = ASSETS[self.path]
        content = files("cogbot").joinpath("dashboard").joinpath(name).read_bytes()
        if name == "index.html" and "/xterm.js" in ASSETS:
            content = content.replace(b"<!-- terminal -->", b'<link rel="stylesheet" href="/xterm.css"><script defer src="/xterm.js"></script>')
        self.reply(200, content, kind)

    def do_POST(self):
        server = self.server
        if (self.path != "/api" or self.headers.get_all("Host") != [server.host]
                or self.headers.get_all("Origin") != [server.origin]
                or self.headers.get_content_type() != "application/json"
                or not secrets.compare_digest(self.headers.get("Authorization", "").encode(),
                                              ("Bearer " + server.key).encode())):
            return self.reply(403, {"error": "Open the private link printed by Cogbot."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4 * 1024 * 1024:
                return self.reply(413, {"error": "Request outside size limit."})
            data = json.loads(self.rfile.read(size))
            result = server.app.request(data)
        except (ValueError, OSError, RuntimeError) as exc:
            message = str(exc)[:2000]
            if sensitive(message, server.app.opts):
                message = "Sensitive output withheld."
            return self.reply(400, {"error": message})
        except (KeyError, IndexError, TypeError, AttributeError, RecursionError):
            return self.reply(400, {"error": "Invalid workbench request."})
        except Exception as exc:
            return self.reply(500, {"error": f"Action failed ({type(exc).__name__}). Check the local runtime."})
        self.reply(200, result)


class Server(ThreadingHTTPServer):
    def __init__(self, opts):
        self.app = Dashboard(opts)
        self.key = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", opts.listen_port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.host
        self.url = self.origin + "/#" + self.key

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(30)
        return sock, addr


def serve(opts, desktop):
    with Server(opts) as server:
        try:
            if desktop:
                from .desktop import window
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    return window(server.url)
                finally:
                    server.shutdown()
            print("Cogbot web · keep this link private · Ctrl+C to stop\n" + server.url, flush=True)
            if os.environ.get("COGBOT_DESKTOP_CHILD") == "1" and opts.no_open:
                # The controlling app holds the write end. EOF also cleans up after a crash.
                def watch_parent():
                    sys.stdin.buffer.read(1)
                    server.shutdown()
                threading.Thread(target=watch_parent, daemon=True).start()
            if not opts.no_open:
                webbrowser.open(server.url)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.app.close()
    return 0
