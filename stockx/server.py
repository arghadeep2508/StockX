"""The web server, with Python's standard library only.

On your computer it runs StockX and answers only to this computer. Online it just hands out files, because there
StockX runs inside each visitor's browser (see bundle.py).
"""
import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import bundle
from .app import ROOT
from .zerodha import ZerodhaError

WEB = ROOT / "web"


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "StockX", "", "HTTP/1.1"
    timeout = 130  # longer than hosting proxies keep a connection, so they never reuse one we just closed
    app = None

    def log_message(self, *_):
        pass

    def _send(self, code, body, kind="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; " + ("" if self.app else "script-src 'self' 'wasm-unsafe-eval'; ") + "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Cache-Control", "no-store" if kind.startswith("application/json") else "no-cache")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _allowed(self):
        """Only pages served by StockX itself may use it, so another website can't press the buttons."""
        host = self.headers.get("Host", "")
        if host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return False
        origin = self.headers.get("Origin")
        return not origin or urlsplit(origin).netloc == host

    def do_GET(self):
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/healthz":
            return self._send(200, {"ok": True})
        if self.app is None:
            return self._file(url.path, bundle.extra(url.path))
        if not self._allowed():
            return self._send(403, {"error": "Not allowed"})
        if url.path == "/api/zerodha/callback":
            where = "/#broker"
            try:
                self.app.zerodha.finish(q.get("request_token", ""))
            except ZerodhaError:
                where = "/#broker-failed"
            return self._send(302, b"", "text/plain", [("Location", where)])
        if url.path.startswith("/api/"):
            return self._send(*self.app.answer(url.path[5:], q))
        self._file(url.path)

    def _file(self, path, made=None):
        if made:
            return self._send(200, *made)
        f = (WEB / (path.lstrip("/") or "index.html")).resolve()
        if not f.is_relative_to(WEB) or not f.is_file():
            return self._send(404, b"Not found", "text/plain")
        kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self._send(200, f.read_bytes(), {".js": "text/javascript", ".mjs": "text/javascript", ".woff2": "font/woff2", ".wasm": "application/wasm"}.get(f.suffix, kind))

    do_HEAD = do_GET

    def do_POST(self):
        if self.app is None:
            self.close_connection = True
            return self._send(404, {"error": "Not found"})
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            n = -1
        if not 0 <= n <= 65536:
            self.close_connection = True
            return self._send(413, {"error": "That is too big"})
        raw = self.rfile.read(n)
        # A JSON body can't be sent by a plain form on another website.
        if not self._allowed() or self.headers.get_content_type() != "application/json":
            return self._send(403, {"error": "Not allowed"})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self._send(400, {"error": "Could not read that"})
        self._send(*self.app.answer(urlsplit(self.path).path.removeprefix("/api/"), body=body))


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):  # a closed browser tab is normal
            super().handle_error(request, client_address)


def make_server(app, host, port):
    """Without an app, only the browser version's files are served."""
    return Server((host, port), type("H", (Handler,), {"app": app}))
