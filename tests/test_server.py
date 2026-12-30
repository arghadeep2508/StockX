import hashlib
import http.client
import io
import json
import sys
import tempfile
import threading
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from stockx import ideas
from stockx.rules import RuleError
from stockx import bundle
from stockx.app import App
from stockx.server import make_server
from stockx.store import MemoryStore
from stockx.zerodha import Zerodha, ZerodhaError

RULE = {"name": "T", "stock": "ITC", "qty": 10, "stop_pct": 1, "conditions": [{"type": "price_above", "level": "vwap"}]}


class Web(unittest.TestCase):
    online = False

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        with mock.patch.object(ideas, "claude_ready", return_value=False):
            cls.app = None if cls.online else App(cls.tmp.name)
        cls.server = make_server(cls.app, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        c.request(method, path, None if body is None else json.dumps(body), h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        self.headers = r.headers
        return r.status, json.loads(raw) if r.headers["Content-Type"].startswith("application/json") else raw


class Local(Web):
    def test_pages_and_files(self):
        self.assertEqual(self.ask("GET", "/")[0], 200)
        for p in ("/../run.py", "/..%2frun.py", "/%2e%2e/run.py", "/../data/desk.json", "/nope"):
            self.assertEqual(self.ask("GET", p)[0], 404, p)

    def test_other_websites_are_refused(self):
        self.assertEqual(self.ask("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/kill", {}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/kill", {}, Content_Type="text/plain")[0], 403)
        self.assertFalse(self.app.desk.killed)

    def test_kill_and_resume(self):
        self.assertEqual(self.ask("POST", "/api/kill", {})[0], 200)
        self.assertTrue(self.ask("GET", "/api/state")[1]["killed"])
        self.ask("POST", "/api/resume", {})
        self.assertFalse(self.ask("GET", "/api/state")[1]["killed"])

    def test_make_test_and_delete_a_rule(self):
        code, r = self.ask("POST", "/api/save", {"rule": RULE})
        self.assertEqual(code, 200)
        self.assertEqual(self.ask("POST", "/api/backtest", {"id": r["id"]})[0], 200)
        self.assertEqual(self.ask("GET", f"/api/strategy?id={r['id']}")[1]["rule"]["qty"], 10)
        self.assertEqual(self.ask("POST", "/api/delete", {"id": r["id"]})[0], 200)
        self.assertEqual(self.ask("GET", f"/api/strategy?id={r['id']}")[0], 400)

    def test_bad_input_gets_a_plain_answer(self):
        for path, body in (("/api/save", {}), ("/api/save", {"rule": {**RULE, "qty": -5}}), ("/api/limits", {"cap": "lots"}),
                           ("/api/switch", {"id": "nope", "on": True}), ("/api/clock", {"speed": "warp"}), ("/api/idea", {"text": "hi there"}),
                           ("/api/check", {"rule": []}), ("/api/save", {"rule": {**RULE, "conditions": [{"type": "price_above", "level": []}]}}),
                           ("/api/save", {"rule": {**RULE, "stock": []}}), ("/api/close", {"stock": {}}), ("/api/switch", {"id": []})):
            with self.subTest(path=path, body=body):
                code, r = self.ask("POST", path, body)
                self.assertEqual(code, 400)
                self.assertTrue(r["error"])
        self.assertEqual(self.ask("POST", "/api/nope", {})[0], 404)

    def test_download_guards_against_formulas(self):
        self.app.desk.trades.append({"day": "d", "run": 0, "sid": "x", "by": "=1+1", "stock": "ITC", "qty": 1, "buy": 1, "sell": 1, "in": "", "out": "",
                                     "why": "", "gross": 0, "cost": 0, "net": 0})
        self.assertIn("'=1+1", self.ask("GET", "/api/trades")[1]["csv"])


class Online(Web):
    online = True

    def test_only_hands_out_files(self):
        code, page = self.ask("GET", "/", Host="stockx.example")
        self.assertEqual(code, 200)
        self.assertLess(page.index(b"browser.js"), page.index(b"app.js"))
        self.assertIn("wasm-unsafe-eval", self.headers["Content-Security-Policy"])
        self.assertEqual(self.ask("GET", "/pyodide/pyodide.asm.wasm")[0], 200)
        self.assertEqual(self.headers["Content-Type"], "application/wasm")
        for path in ("/api/state", "/api/zerodha", "/../run.py", "/data/desk.json"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)
        self.assertEqual(self.ask("POST", "/api/kill", {})[0], 404)

    def test_code_bundle_has_only_code(self):
        names = zipfile.ZipFile(io.BytesIO(self.ask("GET", "/code.zip")[1])).namelist()
        self.assertIn("stockx/app.py", names)
        self.assertTrue(all(n.endswith(".py") and n.split("/")[0] in ("stockx", "my_strategies") for n in names))

    def test_written_site_is_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle.write(Path(tmp))
            for name in ("index.html", "code.zip", "browser.js", "worker.js", "app.js", "pyodide/pyodide.mjs"):
                self.assertTrue(Path(tmp, name).is_file(), name)


class InBrowser(unittest.TestCase):
    def test_works_without_a_folder_or_broker(self):
        app = App(store=MemoryStore())
        code, state = app.answer("state", {})
        self.assertEqual((code, state["online"], state["time"]), (200, True, "11:00"))
        self.assertEqual(app.answer("zerodha", {}), (200, {"state": "online"}))
        self.assertEqual(app.answer("zerodha/begin", body={"key": "a", "secret": "b"})[0], 404)
        self.assertEqual(app.answer("kill", body={}), (200, {"ok": True}))


class ZerodhaTests(unittest.TestCase):
    def test_login_and_balance(self):
        calls = []

        def http(method, path, form=None, auth=None):
            calls.append((method, path, form, auth))
            return {"access_token": "tok", "user_name": "A"} if path == "/session/token" else {"equity": {"net": 1234.5}}
        z = Zerodha(MemoryStore(), http)
        self.assertEqual(z.status(), {"state": "none"})
        self.assertIn("api_key=key", z.begin("key", "secret"))
        self.assertEqual(z.status()["state"], "login")
        z.finish("req")
        self.assertEqual(calls[0][2]["checksum"], hashlib.sha256(b"keyreqsecret").hexdigest())
        self.assertEqual(z.status(), {"state": "linked", "user": "A", "free": 1234.5})
        self.assertEqual(calls[-1][3], "token key:tok")
        z.forget()
        self.assertEqual(z.status(), {"state": "none"})

    def test_expired_login_asks_again(self):
        def http(*a, **k):
            raise ZerodhaError("Token is invalid")
        z = Zerodha(MemoryStore(), http)
        z.store.save({"key": "k", "secret": "s", "token": "old"})
        self.assertEqual(z.status()["state"], "login")


class Ideas(unittest.TestCase):
    def read(self, text):
        return ideas.read_idea(text, lambda s: 1000.0)[0]

    def test_plain_words(self):
        r = self.read("Buy Infosys when RSI drops below 30 with a 1.5% stop and 2% target, 40 shares")
        self.assertEqual((r["stock"], r["conditions"], r["stop_pct"], r["target_pct"], r["qty"]),
                         ("INFY", [{"type": "rsi_below", "value": 30}], 1.5, 2, 40))
        r = self.read("9 ema crosses above 21 ema on hdfc bank after 10, exit at 2:30")
        self.assertEqual((r["conditions"], r["exit_time"]),
                         ([{"type": "ema_above", "fast": 9, "slow": 21}, {"type": "time_after", "time": "10:00"}], "14:30"))
        self.assertEqual(self.read("reliance falls below the first 15 minute low")["conditions"], [{"type": "price_below", "level": "or_low"}])

    def test_says_no_rather_than_guess(self):
        for text in ("hello", "short reliance below vwap", "buy nifty options", "buy itc when rsi below 30 and macd crosses"):
            with self.subTest(text), self.assertRaises(RuleError):
                self.read(text)

    def test_claude_answers_are_checked_like_any_rule(self):
        def run(stop_reason, out):
            reply = types.SimpleNamespace(stop_reason=stop_reason, content=[types.SimpleNamespace(type="text", text=json.dumps(out))])
            fake = mock.MagicMock(APIError=type("APIError", (Exception,), {}))
            fake.Anthropic.return_value.beta.messages.create.return_value = reply
            with mock.patch.dict(sys.modules, anthropic=fake):
                return ideas.ask_claude("idea", {})
        good = {"possible": True, "message": "", "notes": ["n"], "rule": {**RULE, "candle": 5, "target_pct": None, "exit_time": "15:10"}}
        self.assertEqual(run("end_turn", good)[0]["stock"], "ITC")
        for reason, out in (("refusal", good), ("schema_enforcement_failed", good), ("end_turn", {**good, "possible": False, "message": "No"}),
                            ("end_turn", {**good, "rule": {**good["rule"], "qty": 0}})):
            with self.assertRaises(RuleError):
                run(reason, out)


if __name__ == "__main__":
    unittest.main()
