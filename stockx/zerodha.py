"""Link a Zerodha account through Kite Connect v3, to check the login and read the free balance.

This version cannot place an order. There is deliberately no order call in this file.
Docs: https://kite.trade/docs/connect/v3/
"""
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.kite.trade"


class ZerodhaError(Exception):
    pass


def _http(method, path, form=None, auth=None):
    req = urllib.request.Request(API + path, method=method, data=urllib.parse.urlencode(form).encode() if form else None,
                                 headers={"X-Kite-Version": "3", **({"Authorization": auth} if auth else {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)["data"]
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e).get("message", "")
        except ValueError:
            said = ""
        raise ZerodhaError(f"Zerodha said: {said or e.reason}") from e
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
        raise ZerodhaError("Zerodha could not be reached. Check your internet and try again.") from e


class Zerodha:
    def __init__(self, store, http=_http):
        self.store, self.http = store, http

    def begin(self, key, secret):
        """Save the app key and secret on this computer and return Zerodha's login page."""
        key, secret = str(key).strip(), str(secret).strip()
        if not (key.isalnum() and secret.isalnum()):
            raise ZerodhaError("Copy the API key and API secret exactly as Kite Connect shows them.")
        self.store.save({"key": key, "secret": secret})
        return self.login_url()

    def login_url(self):
        return "https://kite.zerodha.com/connect/login?" + urllib.parse.urlencode({"v": 3, "api_key": self.store.load()["key"]})

    def finish(self, request_token):
        """Zerodha sends you back with a one-time token. Swap it for today's access."""
        s = self.store.load()
        if not s.get("key"):
            raise ZerodhaError("Enter your API key first.")
        check = hashlib.sha256((s["key"] + request_token + s["secret"]).encode()).hexdigest()
        d = self.http("POST", "/session/token", {"api_key": s["key"], "request_token": request_token, "checksum": check})
        self.store.save({**s, "token": d["access_token"], "user": d.get("user_name", "")})

    def status(self):
        s = self.store.load()
        if not s.get("key"):
            return {"state": "none"}
        if not s.get("token"):
            return {"state": "login", "login": self.login_url()}
        try:
            m = self.http("GET", "/user/margins", auth=f"token {s['key']}:{s['token']}")
        except ZerodhaError as e:
            # Access ends every morning, so an old token just means logging in again.
            return {"state": "login", "login": self.login_url(), "note": str(e)}
        return {"state": "linked", "user": s.get("user", ""), "free": m.get("equity", {}).get("net")}

    def forget(self):
        s = self.store.load()
        self.store.save({})
        if s.get("token"):
            try:
                self.http("DELETE", "/session/token?" + urllib.parse.urlencode({"api_key": s["key"], "access_token": s["token"]}))
            except ZerodhaError:
                pass  # it ends by itself the next morning
