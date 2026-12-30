"""Safety limits. Every buy passes through check() before it can reach a broker."""
import collections
import math
import time

DEFAULTS = {"cap": 10000, "per": 2500, "pos": 5}
RANGE = {"cap": (1000, 50000), "per": (200, 10000), "pos": (1, 10)}


def rupees(n, dp=0):
    """Indian digit grouping: 1,56,920."""
    neg, s = n < 0, f"{abs(n):.{dp}f}"
    whole, _, frac = s.partition(".")
    head, tail = whole[:-3], whole[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ("−" if neg and float(s) else "") + "₹" + ",".join(parts + [tail]) + ("." + frac if frac else "")


class Limits:
    """Tighter limits apply at once. Looser ones wait for the next trading day."""

    def __init__(self, active=None, pending=None):
        self.active = dict(DEFAULTS, **(active or {}))
        self.pending = dict(pending or {})

    def change(self, new):
        clean = {}
        for k, v in new.items():
            if k not in RANGE:
                raise ValueError("Unknown limit")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v != int(v):
                raise ValueError("Limits must be whole numbers")
            if not RANGE[k][0] <= v <= RANGE[k][1]:
                raise ValueError(f"That limit must be between {RANGE[k][0]} and {RANGE[k][1]}")
            clean[k] = int(v)
        for k, v in clean.items():
            self.pending.pop(k, None)
            if v < self.active[k]:
                self.active[k] = v
            elif v > self.active[k]:
                self.pending[k] = v

    def new_day(self):
        self.active.update(self.pending)
        self.pending = {}


class Throttle:
    """Stay under the 10 orders a second that brokers allow without exchange registration."""

    def __init__(self, per_second=10, now=time.monotonic):
        self.n, self.now, self.sent = per_second, now, collections.deque()

    def ok(self):
        t = self.now()
        while self.sent and t - self.sent[0] >= 1:
            self.sent.popleft()
        if len(self.sent) >= self.n:
            return False
        self.sent.append(t)
        return True


def check(buy, desk, limits):
    """Why this buy must not be sent, or None. `buy` has stock, qty, price and stop."""
    risk = buy["qty"] * (buy["price"] - buy["stop"])
    if desk["killed"]:
        return "The kill switch is on.", "Press Resume trading before placing new orders."
    if desk["capped"]:
        return "Today's loss cap was reached.", "Trading starts again on the next day."
    if not desk["open"]:
        return "The market is closed to new trades.", "New trades can start again on the next day."
    if buy["stop"] >= buy["price"] or risk <= 0:
        return "The stop is not below the buy price.", "Every trade needs a stop under the price you pay."
    if risk > limits["per"]:
        most = int(limits["per"] // (buy["price"] - buy["stop"]))
        return (f"It put {rupees(risk)} at risk, and your limit is {rupees(limits['per'])} a trade.",
                f"Buy {most} shares or fewer to stay inside the limit." if most else "Move the stop closer to stay inside the limit.")
    if buy["stock"] in desk["held"]:
        return f"You already hold {buy['stock']}.", "StockX keeps one open position in each stock."
    if len(desk["held"]) >= limits["pos"]:
        return f"You already have {len(desk['held'])} open positions, which is your limit.", "Close one before opening another."
    if buy["qty"] * buy["price"] > desk["cash"]:
        return (f"It costs {rupees(buy['qty'] * buy['price'])} and you have {rupees(desk['cash'])} free.",
                f"Buy {int(desk['cash'] // buy['price'])} shares or fewer.")
    worst = desk["if_stops"] - risk
    if worst < -limits["cap"]:
        return (f"If every stop hit, today would end at {rupees(worst)}, past your {rupees(limits['cap'])} loss cap.",
                "Wait for an open trade to close, or buy fewer shares.")
    return None
