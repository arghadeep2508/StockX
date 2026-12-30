"""Candles: simulated prices, plus your own CSV files.

Times are minutes after midnight, so 9:15 is 555. A candle's `t` is when it opens.
"""
import csv
import datetime as dt
import math
import random
from dataclasses import dataclass
from pathlib import Path

OPEN, CLOSE, STEP = 555, 930, 5
SLOTS = (CLOSE - OPEN) // STEP
TICK = 0.05

# Made-up starting prices. They are near real price levels only so the screens look natural.
STOCKS = {"RELIANCE": 1400.0, "HDFCBANK": 985.0, "INFY": 1500.0, "TATASTEEL": 172.0,
          "SBIN": 980.0, "ITC": 402.0, "ICICIBANK": 1390.0, "LT": 4050.0}


@dataclass(frozen=True, slots=True)
class Candle:
    t: int
    o: float
    h: float
    l: float
    c: float
    v: int

    def path(self):
        """Order in which prices are visited inside the candle."""
        return (self.o, self.l, self.h, self.c) if self.c >= self.o else (self.o, self.h, self.l, self.c)


def tick(x):
    return round(round(x / TICK) * TICK, 2)


def clock(t):
    return f"{t // 60}:{t % 60:02d}"


def minutes(s):
    h, m = str(s).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("time")
    return h * 60 + m


def trading_days(end, n):
    """The n weekdays up to and including `end`. Exchange holidays are not known here."""
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out[::-1]


def _simulate_day(rng, start):
    """One made-up day. About a third of days lean one way, the rest wander."""
    vol = rng.uniform(0.0008, 0.0016)
    lean = rng.choice((0, 0, 1, -1)) * rng.uniform(0.0001, 0.0004)
    price = start * (1 + rng.gauss(0, 0.004))
    candles = []
    for i in range(SLOTS):
        busy = 1.6 if i < 6 else 1.2 if i > 65 else 0.9
        steps = [price]
        for _ in range(5):
            steps.append(steps[-1] * math.exp(lean / 5 + rng.gauss(0, vol * busy / math.sqrt(5))))
        o, c = tick(steps[0]), tick(steps[-1])
        h, l = max(o, c, tick(max(steps))), min(o, c, tick(min(steps)))
        candles.append(Candle(OPEN + i * STEP, o, h, l, c, int(rng.uniform(4000, 20000) * busy)))
        price = steps[-1]
    return candles


class SimulatedMarket:
    """Repeatable made-up prices: the same seed and end date give the same candles."""

    def __init__(self, end, days=130, seed=7):
        self.end, self.count, self.seed, self._cache = end, days, seed, {}

    def stocks(self):
        return list(STOCKS)

    def days(self, stock):
        if stock not in STOCKS:
            raise ValueError(f"No prices for {stock}")
        if stock not in self._cache:
            rng = random.Random(f"{self.seed}|{stock}|{self.end}")
            price, out = STOCKS[stock], []
            for d in trading_days(self.end, self.count):
                candles = _simulate_day(rng, price)
                price = candles[-1].c
                # Pull gently back to the starting level so half a year stays believable.
                price += (STOCKS[stock] - price) * 0.03
                out.append((d.isoformat(), candles))
            self._cache[stock] = out
        return self._cache[stock]


def load_csv(path):
    """Read 5 minute candles: datetime,open,high,low,close,volume with times like 2026-12-30 09:15."""
    days = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for n, row in enumerate(csv.DictReader(f), 2):
            try:
                when = dt.datetime.fromisoformat(row["datetime"].strip())
                o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
                v = int(float(row.get("volume") or 0))
            except (KeyError, ValueError, AttributeError, TypeError) as e:
                raise ValueError(f"{Path(path).name}, line {n}: could not read this row") from e
            if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c)) or h < max(o, c, l) or l > min(o, c):
                raise ValueError(f"{Path(path).name}, line {n}: the prices do not fit together")
            t = when.hour * 60 + when.minute
            if OPEN <= t < CLOSE:
                if (t - OPEN) % STEP:
                    raise ValueError(f"{Path(path).name}, line {n}: candles must start every 5 minutes from 9:15")
                day = days.setdefault(when.date().isoformat(), {})
                if t in day:
                    raise ValueError(f"{Path(path).name}, line {n}: this time appears twice")
                day[t] = Candle(t, o, h, l, c, v)
    if not days:
        raise ValueError(f"{Path(path).name}: no candles between 9:15 and 15:30")
    return [(d, [days[d][t] for t in sorted(days[d])]) for d in sorted(days)]


def grouped(candles, size):
    """Join 5 minute candles into bigger ones. Only finished groups are returned."""
    if size == STEP:
        return list(candles)
    need, out, bucket = size // STEP, [], []
    for c in candles:
        if bucket and (c.t - OPEN) // size != (bucket[0].t - OPEN) // size:
            bucket = []
        bucket.append(c)
        if len(bucket) == need:
            out.append(Candle(bucket[0].t, bucket[0].o, max(x.h for x in bucket), min(x.l for x in bucket),
                              bucket[-1].c, sum(x.v for x in bucket)))
            bucket = []
    return out
