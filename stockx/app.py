"""StockX itself: takes a request, uses the desk, gives an answer. The web server and the browser version both use this."""
import csv
import datetime as dt
import io
import threading
from pathlib import Path

from . import backtest, coded, ideas
from .desk import Desk
from .market import SimulatedMarket, load_csv
from .rules import RuleError, RuleStrategy, sentence, to_code, validate
from .store import FileStore
from .zerodha import Zerodha, ZerodhaError

ROOT = Path(__file__).resolve().parent.parent
HEAD_START = 21  # begin the first practice day at 11:00, so the screens have something to show


class NotFound(Exception):
    pass


class App:
    def __init__(self, data=None, store=None):
        """With a data folder this is StockX on your computer. With only a store it is the online version in a browser."""
        self.online = data is None
        self.testing = threading.Semaphore(2)
        store = store or FileStore(Path(data) / "desk.json")
        end = store.load().get("end")
        self.market = SimulatedMarket(dt.date.fromisoformat(end) if end else dt.date.today() - dt.timedelta(days=1))
        self.coded, self.problems = coded.load(ROOT / "my_strategies", self.market.stocks())
        self.zerodha = None if self.online else Zerodha(FileStore(Path(data) / "zerodha.json"))
        self.claude = not self.online and ideas.claude_ready()
        self.prices = {}
        self.desk = Desk(self.market, store, self.coded, head_start=0 if end else HEAD_START)
        for f in [] if self.online else sorted((Path(data) / "prices").glob("*.csv")):
            if f.stem in self.market.stocks():
                try:
                    self.prices[f.stem] = load_csv(f)
                except ValueError as e:
                    self.problems.append(str(e))

    def answer(self, path, q=None, body=None):
        """Return (status, answer) for one request. A body means something is being changed."""
        try:
            return 200, self.get(path, q or {}, self.desk) if body is None else self.post(path, body, self.desk)
        except NotFound:
            return 404, {"error": "Not found"}
        except (ValueError, ZerodhaError) as e:  # RuleError and DeskError are ValueErrors written for people
            return 400, {"error": str(e)}
        except Exception as e:
            print(f"StockX error on {path}: {type(e).__name__}: {e}", flush=True)
            return 500, {"error": "Something went wrong inside StockX."}

    # ---- answers ----------------------------------------------------------------
    def get(self, path, q, desk):
        if path == "state":
            desk.advance()
            with desk.lock:
                stock = q.get("stock") if q.get("stock") in self.market.stocks() else "RELIANCE"
                return {**desk.state(), "online": self.online, "claude": self.claude, "problems": self.problems,
                        "chart": {"stock": stock, "candles": [[c.t, c.o, c.h, c.l, c.c] for c in desk.candles(stock)]}}
        if path == "strategy":
            return desk.rule_detail(q.get("id", ""))
        if path == "trades":
            return {"csv": self.trades_csv(desk)}
        if path == "zerodha":
            return self.zerodha.status() if self.zerodha else {"state": "online"}
        raise NotFound

    def post(self, path, b, desk):
        do = {"kill": desk.kill, "resume": desk.resume, "new-day": desk.new_day}.get(path)
        if do:
            desk.advance()
            do()
        elif path == "clock":
            desk.advance()
            desk.set_clock(b.get("playing"), str(b["speed"]) if "speed" in b else None)
        elif path == "limits":
            desk.set_limits({k: b[k] for k in ("cap", "per", "pos") if k in b})
        elif path == "close":
            desk.close(str(b.get("stock")))
        elif path == "switch":
            desk.switch(str(b.get("id")), b.get("on") is True)
        elif path == "save":
            return {"id": desk.save_rule(b.get("rule"), str(b["id"]) if b.get("id") else None)}
        elif path == "delete":
            desk.delete_rule(str(b.get("id")))
        elif path == "check":
            rule = validate(b.get("rule"), self.market.stocks())
            price = desk.prices[rule["stock"]]
            return {"rule": rule, "price": price, "risk": round(rule["qty"] * price * rule["stop_pct"] / 100, 2),
                    "sentence": sentence(rule), "code": to_code(rule)}
        elif path == "idea":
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
        elif path == "backtest":
            st = RuleStrategy(validate(b["rule"], self.market.stocks())) if b.get("rule") else desk.strategy(str(b.get("id")))
            own = self.prices.get(st.stock)
            with self.testing:
                r = backtest.run(st, own or self.market.days(st.stock))
            return {**r, "name": st.name, "stock": st.stock, "qty": st.qty, "simulated": not own}
        elif path == "zerodha/begin" and self.zerodha:
            return {"login": self.zerodha.begin(b.get("key", ""), b.get("secret", ""))}
        elif path == "zerodha/forget" and self.zerodha:
            self.zerodha.forget()
        else:
            raise NotFound
        return {"ok": True}

    @staticmethod
    def trades_csv(desk):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["PRACTICE TRADES, simulated prices. Not for a tax return."])
        w.writerow(["Day", "Stock", "Shares", "Bought at", "Time in", "Sold at", "Time out", "Before charges", "Charges", "After charges", "Strategy"])
        for t in desk.trades:
            by = "'" + t["by"] if t["by"][:1] in "=+-@\t" else t["by"]  # stop a spreadsheet reading a name as a formula
            w.writerow([t["day"], t["stock"], t["qty"], t["buy"], t["in"], t["sell"], t["out"], t["gross"], t["cost"], t["net"], by])
        return out.getvalue()
