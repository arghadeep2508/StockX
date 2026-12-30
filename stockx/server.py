"""The StockX web server. Python's standard library only.

On your computer it answers only to this computer. Online (STOCKX_ONLINE=1) every visitor gets a private practice
desk in memory, and linking a broker or adding price files is switched off.
"""
import csv
import datetime as dt
import io
import json
import mimetypes
import secrets
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import backtest, coded, ideas
from .desk import Desk
from .market import SimulatedMarket, load_csv
from .rules import RuleError, RuleStrategy, sentence, to_code, validate
from .store import FileStore, MemoryStore
from .zerodha import Zerodha, ZerodhaError

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HEAD_START = 21  # begin the first practice day at 11:00, so the screens have something to show
MAX_DESKS, IDLE = 200, 2 * 3600


class NotFound(Exception):
    pass


class App:
    def __init__(self, data, online=False):
        self.online, self.data = online, Path(data)
        self.testing = threading.Semaphore(2)
        self.desks, self.lock = {}, threading.Lock()
        store = MemoryStore() if online else FileStore(self.data / "desk.json")
        end = store.load().get("end")
        self.market = SimulatedMarket(dt.date.fromisoformat(end) if end else dt.date.today() - dt.timedelta(days=1))
        self.coded, self.problems = coded.load(ROOT / "my_strategies", self.market.stocks())
        self.zerodha = None if online else Zerodha(FileStore(self.data / "zerodha.json"))
        self.claude = not online and ideas.claude_ready()
        self.prices = {}
        if not online:
            self.desk = Desk(self.market, store, self.coded, head_start=0 if end else HEAD_START)
            for f in sorted((self.data / "prices").glob("*.csv")):
                if f.stem in self.market.stocks():
                    try:
                        self.prices[f.stem] = load_csv(f)
                    except ValueError as e:
                        self.problems.append(str(e))

    def desk_for(self, sid):
        """Return (desk, new session id or None)."""
        if not self.online:
            return self.desk, None
        with self.lock:
            now = time.monotonic()
            for k in [k for k, v in self.desks.items() if now - v[1] > IDLE]:
                del self.desks[k]
            if sid in self.desks:
                self.desks[sid][1] = now
                return self.desks[sid][0], None
            if len(self.desks) >= MAX_DESKS:
                del self.desks[min(self.desks, key=lambda k: self.desks[k][1])]
            sid = secrets.token_urlsafe(24)
            self.desks[sid] = [Desk(self.market, MemoryStore(), self.coded, head_start=HEAD_START), now]
            return self.desks[sid][0], sid

    # ---- answers ----------------------------------------------------------------
    def get(self, path, q, desk):
        if path == "/api/state":
            desk.advance()
            with desk.lock:
                stock = q.get("stock") if q.get("stock") in self.market.stocks() else "RELIANCE"
                return {**desk.state(), "online": self.online, "claude": self.claude, "problems": self.problems,
                        "chart": {"stock": stock, "candles": [[c.t, c.o, c.h, c.l, c.c] for c in desk.candles(stock)]}}
        if path == "/api/strategy":
            return desk.rule_detail(q.get("id", ""))
        if path == "/api/zerodha":
            return self.zerodha.status() if self.zerodha else {"state": "online"}
        raise NotFound

    def post(self, path, b, desk):
        do = {"/api/kill": desk.kill, "/api/resume": desk.resume, "/api/new-day": desk.new_day}.get(path)
        if do:
            desk.advance()
            do()
        elif path == "/api/clock":
            desk.advance()
            desk.set_clock(b.get("playing"), str(b["speed"]) if "speed" in b else None)
        elif path == "/api/limits":
            desk.set_limits({k: b[k] for k in ("cap", "per", "pos") if k in b})
        elif path == "/api/close":
            desk.close(str(b.get("stock")))
        elif path == "/api/switch":
            desk.switch(str(b.get("id")), b.get("on") is True)
        elif path == "/api/save":
            return {"id": desk.save_rule(b.get("rule"), str(b["id"]) if b.get("id") else None)}
        elif path == "/api/delete":
            desk.delete_rule(str(b.get("id")))
        elif path == "/api/check":
            rule = validate(b.get("rule"), self.market.stocks())
            price = desk.prices[rule["stock"]]
            return {"rule": rule, "price": price, "risk": round(rule["qty"] * price * rule["stop_pct"] / 100, 2),
                    "sentence": sentence(rule), "code": to_code(rule)}
        elif path == "/api/idea":
            text = str(b.get("text", "")).strip()
            if not 3 <= len(text) <= 500:
                raise RuleError("Write your idea in up to 500 letters.")
            if self.claude:
                try:
                    rule, notes = ideas.ask_claude(text, dict(desk.prices))
                    return {"rule": rule, "notes": notes, "by": "Claude"}
                except RuleError as e:
                    if "reached" not in str(e):
                        raise
            rule, notes = ideas.read_idea(text, desk.prices.get)
            return {"rule": rule, "notes": notes, "by": "StockX"}
        elif path == "/api/backtest":
            st = RuleStrategy(validate(b["rule"], self.market.stocks())) if b.get("rule") else desk.strategy(str(b.get("id")))
            own = self.prices.get(st.stock)
            with self.testing:
                r = backtest.run(st, own or self.market.days(st.stock))
            return {**r, "name": st.name, "stock": st.stock, "qty": st.qty, "simulated": not own}
        elif path == "/api/zerodha/begin" and self.zerodha:
            return {"login": self.zerodha.begin(b.get("key", ""), b.get("secret", ""))}
        elif path == "/api/zerodha/forget" and self.zerodha:
            self.zerodha.forget()
        else:
            raise NotFound
        return {"ok": True}

    @staticmethod
    def tax_csv(desk):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["PRACTICE TRADES, simulated prices. Not for a tax return."])
        w.writerow(["Day", "Stock", "Shares", "Bought at", "Time in", "Sold at", "Time out", "Before charges", "Charges", "After charges", "Strategy"])
        for t in desk.trades:
            by = "'" + t["by"] if t["by"][:1] in "=+-@\t" else t["by"]  # stop a spreadsheet reading a name as a formula
            w.writerow([t["day"], t["stock"], t["qty"], t["buy"], t["in"], t["sell"], t["out"], t["gross"], t["cost"], t["net"], by])
        return out.getvalue().encode("utf-8-sig")


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "StockX", "", "HTTP/1.1"
    timeout = 30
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
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Cache-Control", "no-store" if kind.startswith("application/json") else "no-cache")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _allowed(self):
        """Only pages served by StockX itself may use it, so another website can't press the buttons."""
        host = self.headers.get("Host", "")
        if not self.app.online and host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return False
        origin = self.headers.get("Origin")
        return not origin or urlsplit(origin).netloc == host

    def _desk(self):
        sid = None
        try:
            jar = SimpleCookie(self.headers.get("Cookie", ""))
            sid = jar["stockx"].value if "stockx" in jar else None
        except CookieError:
            pass
        desk, new = self.app.desk_for(sid)
        return desk, [("Set-Cookie", f"stockx={new}; Path=/; HttpOnly; Secure; SameSite=Lax")] if new else []

    def _answer(self, make):
        extra = []
        try:
            desk, extra = self._desk()
            return self._send(200, make(desk), extra=extra)
        except NotFound:
            code, said = 404, "Not found"
        except (ValueError, ZerodhaError) as e:  # RuleError and DeskError are ValueErrors written for people
            code, said = 400, str(e)
        except Exception as e:
            print(f"StockX error on {self.path.split('?')[0]}: {type(e).__name__}: {e}", flush=True)
            code, said = 500, "Something went wrong inside StockX. Look at its window for details."
        self._send(code, {"error": said}, extra=extra)

    def do_GET(self):
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/healthz":
            return self._send(200, {"ok": True})
        if not self._allowed():
            return self._send(403, {"error": "Not allowed"})
        if url.path == "/api/trades.csv":
            desk, extra = self._desk()
            return self._send(200, self.app.tax_csv(desk), "text/csv; charset=utf-8",
                              [*extra, ("Content-Disposition", 'attachment; filename="stockx-practice-trades.csv"')])
        if url.path == "/api/zerodha/callback" and self.app.zerodha:
            where = "/#broker"
            try:
                self.app.zerodha.finish(q.get("request_token", ""))
            except ZerodhaError:
                where = "/#broker-failed"
            return self._send(302, b"", "text/plain", [("Location", where)])
        if url.path.startswith("/api/"):
            return self._answer(lambda desk: self.app.get(url.path, q, desk))
        f = (WEB / (url.path.lstrip("/") or "index.html")).resolve()
        if not f.is_relative_to(WEB) or not f.is_file():
            return self._send(404, b"Not found", "text/plain")
        kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self._send(200, f.read_bytes(), {".js": "text/javascript", ".woff2": "font/woff2"}.get(f.suffix, kind))

    do_HEAD = do_GET

    def do_POST(self):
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
        self._answer(lambda desk: self.app.post(urlsplit(self.path).path, body, desk))


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):  # a closed browser tab is normal
            super().handle_error(request, client_address)


def make_server(app, host, port):
    return Server((host, port), type("H", (Handler,), {"app": app}))
