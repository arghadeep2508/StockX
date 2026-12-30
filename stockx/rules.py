"""Rules: the one format used by the block builder, Eagle Eye, backtests and the practice desk."""
import math
import re

from .market import CLOSE, OPEN, STEP, clock, grouped, minutes, tick

LEVELS = {"or_high": "the high of 9:15 to 9:30", "or_low": "the low of 9:15 to 9:30",
          "prev_high": "yesterday's high", "prev_low": "yesterday's low", "vwap": "VWAP"}
LAST_EXIT = minutes("15:10")


class RuleError(ValueError):
    pass


class Ctx:
    """What a strategy may look at when a candle closes. It holds no future prices."""

    def __init__(self, past_days, today, size=STEP):
        self.size = size
        self.today = grouped(today, size)
        self._raw = today
        self._past = past_days[-3:]
        self._prev = past_days[-1][1] if past_days else []
        self._closes = None

    @property
    def close(self):
        return self.today[-1].c

    @property
    def before(self):
        """The previous close, today only."""
        return self.today[-2].c if len(self.today) > 1 else None

    @property
    def time(self):
        return self._raw[-1].t + STEP

    def _slice(self, start, end):
        a, b = minutes(start), minutes(end)
        return [c for c in self._raw if a <= c.t < b] if self.time >= b else []

    def high(self, start, end):
        xs = self._slice(start, end)
        return max(c.h for c in xs) if xs else None

    def low(self, start, end):
        xs = self._slice(start, end)
        return min(c.l for c in xs) if xs else None

    def prev_high(self):
        return max((c.h for c in self._prev), default=None)

    def prev_low(self):
        return min((c.l for c in self._prev), default=None)

    def vwap(self):
        vol = sum(c.v for c in self._raw)
        return sum((c.h + c.l + c.c) / 3 * c.v for c in self._raw) / vol if vol else None

    def closes(self):
        if self._closes is None:
            self._closes = [c.c for _, day in self._past for c in grouped(day, self.size)] + [c.c for c in self.today]
        return self._closes

    def ema(self, n, back=0):
        xs = self.closes()
        xs = xs[:len(xs) - back] if back else xs
        if len(xs) < n:
            return None
        k, e = 2 / (n + 1), sum(xs[:n]) / n
        for x in xs[n:]:
            e += (x - e) * k
        return e

    def rsi(self, n=14, back=0):
        xs = self.closes()
        xs = xs[:len(xs) - back] if back else xs
        if len(xs) <= n:
            return None
        moves = [b - a for a, b in zip(xs, xs[1:])]
        up = sum(max(m, 0) for m in moves[:n]) / n
        down = sum(max(-m, 0) for m in moves[:n]) / n
        for m in moves[n:]:
            up, down = (up * (n - 1) + max(m, 0)) / n, (down * (n - 1) + max(-m, 0)) / n
        return 100.0 if down == 0 else 100 - 100 / (1 + up / down)

    def level(self, name):
        return {"or_high": lambda: self.high("9:15", "9:30"), "or_low": lambda: self.low("9:15", "9:30"),
                "prev_high": self.prev_high, "prev_low": self.prev_low, "vwap": self.vwap}[name]()

    def crossed_above(self, level):
        return level is not None and self.before is not None and self.before <= level < self.close

    def crossed_below(self, level):
        return level is not None and self.before is not None and self.before >= level > self.close


def _num(v, lo, hi, what, whole=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise RuleError(f"{what} must be a number")
    if not lo <= v <= hi:
        raise RuleError(f"{what} must be between {lo:g} and {hi:g}")
    if whole and v != int(v):
        raise RuleError(f"{what} must be a whole number")
    return int(v) if whole else float(v)


def _time(v, lo, hi, what):
    try:
        t = minutes(v)
    except (ValueError, TypeError, AttributeError):
        raise RuleError(f"{what} must be a time such as 11:00") from None
    if not lo <= t <= hi:
        raise RuleError(f"{what} must be between {clock(lo)} and {clock(hi)}")
    return clock(t)


def _condition(c, first):
    if not isinstance(c, dict):
        raise RuleError("A condition is missing")
    k = c.get("type")
    if k in ("price_above", "price_below"):
        if str(c.get("level")) not in LEVELS:
            raise RuleError("Choose a price level")
        return {"type": k, "level": c["level"]}
    if k in ("rsi_below", "rsi_above"):
        return {"type": k, "value": _num(c.get("value"), 1, 99, "RSI")}
    if k in ("ema_above", "ema_below"):
        fast = _num(c.get("fast"), 2, 100, "The fast EMA", True)
        slow = _num(c.get("slow"), 3, 200, "The slow EMA", True)
        if fast >= slow:
            raise RuleError("The fast EMA must be shorter than the slow EMA")
        return {"type": k, "fast": fast, "slow": slow}
    if k in ("time_before", "time_after"):
        if first:
            raise RuleError("Start with a price, RSI or EMA condition, not a time")
        return {"type": k, "time": _time(c.get("time"), OPEN + STEP, CLOSE - STEP, "The time")}
    raise RuleError("Choose a condition")


def validate(raw, stocks):
    """Return a clean rule, or raise RuleError with words the user can act on."""
    if not isinstance(raw, dict):
        raise RuleError("The rule is empty")
    name = re.sub(r"\s+", " ", str(raw.get("name") or "")).strip()
    if not 1 <= len(name) <= 60:
        raise RuleError("Give the rule a name of up to 60 letters")
    if not isinstance(raw.get("stock"), str) or raw["stock"] not in stocks:
        raise RuleError("Choose a stock from the list")
    if raw.get("candle", 5) not in (5, 15):
        raise RuleError("Candles can be 5 or 15 minutes")
    conds = raw.get("conditions")
    if not isinstance(conds, list) or not 1 <= len(conds) <= 5:
        raise RuleError("A rule needs one to five conditions")
    target = raw.get("target_pct")
    return {"name": name, "stock": raw["stock"], "candle": raw.get("candle", 5),
            "conditions": [_condition(c, i == 0) for i, c in enumerate(conds)],
            "qty": _num(raw.get("qty"), 1, 100000, "Shares", True),
            "stop_pct": _num(raw.get("stop_pct"), 0.1, 10, "The stop"),
            "target_pct": None if target in (None, "") else _num(target, 0.1, 30, "The target"),
            "exit_time": _time(raw.get("exit_time", "15:10"), OPEN + 30, LAST_EXIT, "The exit time")}


def describe(c, first=False):
    k = c["type"]
    if k in ("price_above", "price_below"):
        return f"the price {'goes' if first else 'is'} {k[6:]} {LEVELS[c['level']]}"
    if k in ("rsi_below", "rsi_above"):
        return f"RSI {'goes' if first else 'is'} {k[4:]} {c['value']:g}"
    if k in ("ema_above", "ema_below"):
        return f"the {c['fast']} EMA {'crosses' if first else 'is'} {k[4:]} the {c['slow']} EMA"
    return f"the time is {k[5:]} {c['time']}"


def sentence(rule):
    return " and ".join(describe(c, i == 0) for i, c in enumerate(rule["conditions"]))


class RuleStrategy:
    """A rule from the block builder. The first condition triggers, the others must also be true."""

    def __init__(self, rule):
        self.rule = rule
        self.name, self.stock, self.qty = rule["name"], rule["stock"], rule["qty"]
        self.candle, self.stop_pct = rule["candle"], rule["stop_pct"]
        self.target_pct, self.exit_time = rule["target_pct"], rule["exit_time"]

    def why(self):
        s = sentence(self.rule)
        return s[0].upper() + s[1:]

    def should_buy(self, ctx):
        return all(self._ok(c, ctx, i == 0) for i, c in enumerate(self.rule["conditions"]))

    @staticmethod
    def _ok(c, ctx, trigger):
        k = c["type"]
        if k == "time_before":
            return ctx.time < minutes(c["time"])
        if k == "time_after":
            return ctx.time >= minutes(c["time"])
        up = k.endswith("above")
        if k.startswith("price"):
            lv = ctx.level(c["level"])
            if trigger:
                return ctx.crossed_above(lv) if up else ctx.crossed_below(lv)
            return lv is not None and (ctx.close > lv if up else ctx.close < lv)
        if k.startswith("rsi"):
            now, was, edge = ctx.rsi(14), ctx.rsi(14, 1), c["value"]
        else:
            f, s, pf, ps = ctx.ema(c["fast"]), ctx.ema(c["slow"]), ctx.ema(c["fast"], 1), ctx.ema(c["slow"], 1)
            if None in (f, s, pf, ps):
                return False
            now, was, edge = f - s, pf - ps, 0
        if now is None or (trigger and was is None):
            return False
        if up:
            return now > edge and (not trigger or was <= edge)
        return now < edge and (not trigger or was >= edge)


def stop_price(entry, pct):
    return tick(entry * (1 - pct / 100))


def target_price(entry, pct):
    return None if pct is None else tick(entry * (1 + pct / 100))


def to_code(rule):
    """The same rule as Python. Saved in my_strategies, it runs exactly like the blocks."""
    level = {"or_high": 'c.high("9:15", "9:30")', "or_low": 'c.low("9:15", "9:30")', "prev_high": "c.prev_high()",
             "prev_low": "c.prev_low()", "vwap": "c.vwap()"}
    lines = []
    for i, x in enumerate(rule["conditions"]):
        k = x["type"]
        op, was = (">", "<=") if k.endswith("above") else ("<", ">=")
        if k.startswith("price"):
            lv = level[x["level"]]
            word = "above" if op == ">" else "below"
            lines.append(f"c.crossed_{word}({lv})" if i == 0 else f"known({lv}) and c.close {op} {lv}")
        elif k.startswith("rsi"):
            lines.append((f"known(c.rsi(14, 1)) and c.rsi(14, 1) {was} {x['value']:g} and " if i == 0 else "known(c.rsi(14)) and ")
                         + f"c.rsi(14) {op} {x['value']:g}")
        elif k.startswith("ema"):
            f, s = x["fast"], x["slow"]
            lines.append(f"known(c.ema({s}, 1)) and "
                         + (f"c.ema({f}, 1) {was} c.ema({s}, 1) and " if i == 0 else "") + f"c.ema({f}) {op} c.ema({s})")
        else:
            lines.append(f"c.time {'<' if k == 'time_before' else '>='} at(\"{x['time']}\")")
    body = "\n                and ".join(lines)
    cls = re.sub(r"[^A-Za-z0-9]", "", rule["name"].title())
    cls = "MyRule" + cls if not cls or cls[0].isdigit() else cls
    return f'''from stockx.coded import Strategy, at, known


class {cls}(Strategy):
    name = {rule["name"]!r}
    stock = {rule["stock"]!r}
    candle = {rule["candle"]}
    qty = {rule["qty"]}
    stop_pct = {rule["stop_pct"]:g}
    target_pct = {rule["target_pct"]}
    exit_time = {rule["exit_time"]!r}

    def should_buy(self, c):
        return ({body})
'''
