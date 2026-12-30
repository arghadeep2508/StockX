"""The practice desk: one person's strategies, orders, positions and safety limits.

There is no background thread. advance() moves the practice clock by the real time that has passed
since the last call, so the day waits while no StockX page is open.
"""
import threading
import time

from .backtest import fill
from .costs import charges
from .market import CLOSE, OPEN, SLOTS, STEP, Candle, clock, minutes, tick
from .risk import Limits, Throttle, check, rupees
from .rules import LAST_EXIT, Ctx, RuleStrategy, sentence, stop_price, target_price, to_code, validate

CAPITAL = 500000
SPEEDS = {"slow": 10.0, "normal": 4.0, "fast": 1.0}  # real seconds for each 5 minute candle
TICKS = 4
MAX_GAP = 30.0  # a longer silence counts as the page being closed

STARTERS = [
    {"name": "Opening range breakout", "stock": "RELIANCE", "candle": 5, "qty": 120, "stop_pct": 1.0, "target_pct": None, "exit_time": "15:10",
     "conditions": [{"type": "price_above", "level": "or_high"}, {"type": "time_before", "time": "11:00"}]},
    {"name": "EMA 9/21 crossover", "stock": "HDFCBANK", "candle": 5, "qty": 100, "stop_pct": 1.0, "target_pct": None, "exit_time": "15:10",
     "conditions": [{"type": "ema_above", "fast": 9, "slow": 21}, {"type": "time_after", "time": "10:00"}]},
    {"name": "RSI mean reversion", "stock": "INFY", "candle": 5, "qty": 50, "stop_pct": 1.5, "target_pct": 1.5, "exit_time": "15:10",
     "conditions": [{"type": "rsi_below", "value": 30}]},
]


class DeskError(ValueError):
    pass


class Desk:
    def __init__(self, market, store, coded=None, now=time.monotonic, head_start=0):
        self.lock = threading.RLock()
        self.market, self.store, self.coded, self.now = market, store, coded or {}, now
        saved = store.load()
        self.limits = Limits(saved.get("limits"), saved.get("pending"))
        self.rules = saved.get("rules")
        self.on = saved.get("on", {})
        self.next_id = saved.get("next_id", 1)
        self.trades = saved.get("trades", [])
        self.killed = saved.get("killed", False)
        self.speed = saved.get("speed", "normal")
        self.run = saved.get("run", 0)  # counts practice days, since dates can come round again
        self._carry = 0.0
        if self.rules is None:
            self.rules = {}
            for r in STARTERS:
                self.on[self._add(validate(r, market.stocks()))] = True
        # Prices are drawn once, so each practice day is the next one in the list.
        self.first = max(4, len(market.days(market.stocks()[0])) - 40)
        self.last = min(len(market.days(s)) for s in market.stocks()) - 1
        self.day_no = saved.get("day_no", self.first - 1)
        self.playing = True
        self._start_day(saved.get("today"))
        while self.i < head_start and not self.over:
            self._tick()
        self.save()

    # ---- saving -----------------------------------------------------------------
    def save(self):
        self.store.save({"limits": self.limits.active, "pending": self.limits.pending, "rules": self.rules, "on": self.on,
                         "next_id": self.next_id, "trades": self.trades[-500:], "killed": self.killed, "speed": self.speed,
                         "day_no": self.day_no, "run": self.run, "end": self.market.end.isoformat(), "today": self._today()})

    def _today(self):
        """The unfinished day, so closing StockX or reloading the page doesn't lose it. Orders are stored once, by id."""
        return {"i": self.i, "k": self.k, "prices": self.prices, "orders": self.orders, "bought": sorted(self.bought), "realised": self.realised,
                "capped": self.capped, "over": self.over, "oid": self.oid, "curve": self.curve,
                "positions": [{**p, "exits": [o["id"] for o in p["exits"]]} for p in self.positions.values()],
                "queue": [{**q, "order": q["order"]["id"]} for q in self.queue]}

    def _restore(self, d):
        by_id = {o["id"]: o for o in d["orders"]}
        for k in ("i", "k", "prices", "orders", "realised", "capped", "over", "oid", "curve"):
            setattr(self, k, d[k])
        self.bought = set(d["bought"])
        self.positions = {p["stock"]: {**p, "exits": [by_id[i] for i in p["exits"]]} for p in d["positions"]}
        self.queue = [{**q, "order": by_id[q["order"]]} for q in d["queue"]]

    # ---- strategies -------------------------------------------------------------
    def _add(self, rule):
        rid = f"rule:{self.next_id}"
        self.next_id += 1
        self.rules[rid] = rule
        return rid

    def strategy(self, sid):
        if sid in self.rules:
            return RuleStrategy(self.rules[sid])
        if sid in self.coded:
            return self.coded[sid]
        raise DeskError("That strategy no longer exists")

    def strategies(self):
        return {**{k: RuleStrategy(v) for k, v in self.rules.items()}, **self.coded}

    def save_rule(self, raw, sid=None):
        with self.lock:
            rule = validate(raw, self.market.stocks())
            if sid is None:
                if len(self.rules) >= 50:
                    raise DeskError("You can keep up to 50 rules. Delete one first.")
                sid = self._add(rule)
                self.on[sid] = False
            elif sid in self.rules:
                self.rules[sid] = rule
            else:
                raise DeskError("Only rules made here can be changed. Edit Python strategies in their file.")
            self.save()
            return sid

    def delete_rule(self, sid):
        with self.lock:
            if sid not in self.rules:
                raise DeskError("That rule no longer exists")
            if any(p["sid"] == sid for p in self.positions.values()):
                raise DeskError("This rule has an open position. Close it first.")
            if any(b["sid"] == sid for b in self.queue):
                raise DeskError("This rule is buying right now. Try again in a moment.")
            del self.rules[sid]
            self.on.pop(sid, None)
            self.save()

    def switch(self, sid, on):
        with self.lock:
            self.strategy(sid)
            self.on[sid] = bool(on)
            self.save()

    # ---- the day ----------------------------------------------------------------
    def _start_day(self, unfinished=None):
        """Begin the next day, or carry on with one that was saved."""
        if not unfinished:
            self.day_no += 1
            self.run += 1
        if self.day_no > self.last:
            self.day_no = self.first
        self.i, self.k = 0, 0
        self.prices, self.past, self.full = {}, {}, {}
        for s in self.market.stocks():
            days = self.market.days(s)
            self.full[s] = days[self.day_no][1]
            self.past[s] = days[self.day_no - 3:self.day_no]
            self.prices[s] = self.full[s][0].o
        self.date = self.market.days(self.market.stocks()[0])[self.day_no][0]
        self.partial = {}
        self.positions, self.orders, self.queue, self.bought = {}, [], [], set()
        self.realised, self.capped, self.over, self.oid = 0.0, False, False, 0
        self.curve = [0]
        if unfinished:
            self._restore(unfinished)
        else:
            self.limits.new_day()
        self.throttle = Throttle(now=self._market_seconds)
        self._last = self.now()

    def _market_seconds(self):
        """The order limit counts market time, so a fast practice clock doesn't trip it."""
        return (self.i * TICKS + self.k) * STEP * 60 / TICKS

    def new_day(self):
        with self.lock:
            if not self.over:
                self._close_all("You started a new day, so StockX closed this position.")
                self._fill_queue(at_once=True)
            self._start_day()
            self.playing = True
            self.save()

    @property
    def time(self):
        return OPEN + self.i * STEP

    def advance(self):
        with self.lock:
            now = self.now()
            gap, self._last = now - self._last, now
            if not self.playing or self.over:
                self._carry = 0.0
                return
            if gap > MAX_GAP:
                gap = 0.0
            self._carry += gap
            step = SPEEDS[self.speed] / TICKS
            while self._carry >= step and not self.over:
                self._carry -= step
                self._tick()

    def _tick(self):
        """Move one step along the price path of the current candle."""
        for s, day in self.full.items():
            path = day[self.i].path()
            was, self.prices[s] = (None if self.k == 0 else self.prices[s]), path[self.k]
            seen = path[:self.k + 1]
            c = day[self.i]
            self.partial[s] = Candle(c.t, c.o, max(seen), min(seen), path[self.k], c.v * (self.k + 1) // TICKS)
            self._watch(s, was)
        if self.k == 0:
            self._fill_queue()
        self._watch_cap()
        self.k += 1
        if self.k == TICKS:
            self.k, self.i = 0, self.i + 1
            self._candle_closed()

    def _watch(self, stock, was):
        """Fill a stop or target when the price passes through it."""
        p = self.positions.get(stock)
        if not p or p.get("closing"):
            return
        price = self.prices[stock]
        if price <= p["stop"]:
            self._sell(p, fill("Sell", price if was is None else p["stop"]), "stop", "The price fell to the stop.")
        elif p["target"] is not None and price >= p["target"]:
            self._sell(p, tick(price if was is None else p["target"]), "target", "The price reached the target.")

    def _candle_closed(self):
        last = self.i >= SLOTS
        for p in list(self.positions.values()):
            if not p.get("closing") and self.time >= minutes(p["exit_time"]):
                self._queue_sell(p, "time", f"It was {p['exit_time']}, the rule's exit time.")
        if last:
            self._fill_queue(at_once=True)
        elif not self.killed and not self.capped:
            for sid, st in self.strategies().items():
                if not self.on.get(sid) or sid in self.bought or st.stock not in self.full:
                    continue
                if self.time >= minutes(st.exit_time) or (self.time - OPEN) % st.candle:
                    continue
                ctx = Ctx(self.past[st.stock], self.full[st.stock][:self.i], st.candle)
                try:
                    go = bool(ctx.today) and st.should_buy(ctx)
                except Exception as e:  # your own Python code must not stop the desk
                    self.on[sid] = False
                    self._order(st.stock, "Buy", st.qty, ctx.close, "Blocked", st.name, sid,
                                f"The Python code stopped with an error: {type(e).__name__}: {e}", "StockX switched this strategy off.")
                    continue
                if go:
                    self.bought.add(sid)
                    self._buy(st.stock, st.qty, st.stop_pct, st.target_pct, st.exit_time, st.name, sid, st.why() + ".")
        self.curve.append(round(self.pnl(), 2))
        if last:
            self.over = True
        self.save()

    # ---- orders -----------------------------------------------------------------
    def _order(self, stock, side, qty, price, status, by, sid, why, means, kind="market"):
        self.oid += 1
        o = {"id": self.oid, "time": clock(min(self.time, CLOSE)), "stock": stock, "side": side, "qty": qty, "price": tick(price),
             "status": status, "by": by, "sid": sid, "why": why, "means": means, "kind": kind}
        self.orders.append(o)
        return o

    def _desk_view(self):
        waiting = [q for q in self.queue if q["side"] == "Buy"]
        held = set(self.positions) | {q["stock"] for q in waiting}
        used = sum(p["qty"] * p["entry"] for p in self.positions.values()) + sum(q["qty"] * q["price"] for q in waiting)
        soon = sum(q["qty"] * (q["price"] - q["stop"]) for q in waiting)
        return {"killed": self.killed, "capped": self.capped, "open": not self.over and self.time < LAST_EXIT, "held": held,
                "cash": CAPITAL + self.realised - used, "if_stops": self.if_stops() - soon}

    def _buy(self, stock, qty, stop_pct, target_pct, exit_time, by, sid, why):
        price = self.prices[stock]
        q = {"side": "Buy", "stock": stock, "qty": qty, "price": price, "stop": stop_price(price, stop_pct), "stop_pct": stop_pct,
             "target_pct": target_pct, "exit_time": exit_time, "by": by, "sid": sid}
        no = check(q, self._desk_view(), self.limits.active)
        if not no and not self.throttle.ok():
            no = "Too many orders in one second.", "StockX stays under 10 a second, the limit for unregistered algos."
        if no:
            return self._order(stock, "Buy", qty, price, "Blocked", by, sid, f"StockX stopped this before it was sent. {no[0]}", no[1])
        q["order"] = self._order(stock, "Buy", qty, price, "Waiting", by, sid, why, "It buys at the next price.")
        self.queue.append(q)
        return q["order"]

    def _queue_sell(self, p, kind, why):
        p["closing"] = True
        o = self._order(p["stock"], "Sell", p["qty"], self.prices[p["stock"]], "Waiting", p["by"], p["sid"], why, "It sells at the next price.")
        self.queue.append({"side": "Sell", "stock": p["stock"], "kind": kind, "why": why, "order": o})

    def close(self, stock):
        with self.lock:
            p = self.positions.get(stock)
            if not p:
                raise DeskError(f"You don't hold {stock}")
            if not p.get("closing"):
                self._queue_sell(p, "hand", "You closed this position yourself.")

    def _fill_queue(self, at_once=False):
        todo, self.queue = self.queue, []
        for q in todo:
            if q["side"] == "Sell":
                p = self.positions.get(q["stock"])
                if p:
                    self._sell(p, fill("Sell", self.prices[q["stock"]]), q["kind"], q["why"], q["order"])
                continue
            if at_once:
                q["order"].update(status="Cancelled", means="The day ended before it could buy.")
                continue
            price = fill("Buy", self.prices[q["stock"]])
            stop, target = stop_price(price, q["stop_pct"]), target_price(price, q["target_pct"])
            q["order"].update(price=price, status="Done", means=f"You hold {q['qty']} shares, with a stop at {rupees(stop, 2)}.")
            cost = charges("Buy", q["qty"], price)
            self.realised -= cost
            p = {"stock": q["stock"], "qty": q["qty"], "entry": price, "stop": stop, "target": target, "exit_time": q["exit_time"],
                 "by": q["by"], "sid": q["sid"], "time": clock(self.time), "cost": cost, "slot": self.i, "exits": []}
            p["exits"].append(self._order(p["stock"], "Sell", p["qty"], stop, "Waiting", p["by"], p["sid"],
                                          f"This is the stop for your {p['qty']} {p['stock']} shares. It sells only if the price falls to {rupees(stop, 2)}.",
                                          f"If it hits, this trade loses about {rupees(p['qty'] * (price - stop))} before charges.", "stop"))
            if target is not None:
                p["exits"].append(self._order(p["stock"], "Sell", p["qty"], target, "Waiting", p["by"], p["sid"],
                                              f"This is the target for your {p['qty']} {p['stock']} shares. It sells only if the price rises to {rupees(target, 2)}.",
                                              f"If it hits, this trade makes about {rupees(p['qty'] * (target - price))} before charges.", "target"))
            self.positions[p["stock"]] = p
            # The buy happens at this candle's open, so the open itself cannot also hit the stop.

    def _sell(self, p, price, kind, why, order=None):
        cost = charges("Sell", p["qty"], price)
        gross = (price - p["entry"]) * p["qty"]
        net = round(gross - cost - p["cost"], 2)
        self.realised += gross - cost
        del self.positions[p["stock"]]
        said = f"This trade {'made' if net > 0 else 'lost'} {rupees(abs(net))} after charges."
        for o in p["exits"]:
            if o["kind"] == kind:
                order = o
            else:
                o.update(status="Cancelled", means="It was no longer needed once the shares were sold.")
        if order is None:
            order = self._order(p["stock"], "Sell", p["qty"], price, "Done", p["by"], p["sid"], why, said)
        order.update(status="Done", price=price, why=why, means=said, done=clock(min(self.time, CLOSE)))
        self.trades.append({"day": self.date, "run": self.run, "sid": p["sid"], "by": p["by"], "stock": p["stock"], "qty": p["qty"], "buy": p["entry"],
                            "sell": price, "in": p["time"], "out": clock(min(self.time, CLOSE)), "why": kind, "gross": round(gross, 2),
                            "cost": round(cost + p["cost"], 2), "net": net})
        self.save()

    # ---- safety -----------------------------------------------------------------
    def _close_all(self, why):
        """Cancel waiting buys and sell every position at the current price."""
        for q in self.queue:
            q["order"].update(status="Cancelled", means=why)
        self.queue = []
        for p in list(self.positions.values()):
            p["closing"] = True
            self._sell(p, fill("Sell", self.prices[p["stock"]]), "stopped", why)

    def _watch_cap(self):
        if not self.capped and self.pnl() <= -self.limits.active["cap"]:
            self.capped = True
            self._close_all(f"Today's loss reached your {rupees(self.limits.active['cap'])} cap, so StockX closed everything.")

    def kill(self):
        with self.lock:
            self.killed = True
            self._close_all("You pressed the kill switch.")
            self.save()

    def resume(self):
        with self.lock:
            self.killed = False
            self.save()

    def set_limits(self, new):
        with self.lock:
            self.limits.change(new)
            self._watch_cap()
            self.save()

    def set_clock(self, playing=None, speed=None):
        with self.lock:
            if speed is not None:
                if speed not in SPEEDS:
                    raise DeskError("Unknown speed")
                self.speed = speed
            if playing is not None:
                self.playing = bool(playing)
            self.save()

    # ---- what the screens show ----------------------------------------------------
    def open_pnl(self, p):
        return (self.prices[p["stock"]] - p["entry"]) * p["qty"]

    def pnl(self):
        """Today's result: closed trades and charges so far, plus open positions at the current price."""
        return self.realised + sum(self.open_pnl(p) for p in self.positions.values())

    def if_stops(self):
        return self.realised + sum((p["stop"] - p["entry"]) * p["qty"] for p in self.positions.values())

    def candles(self, stock):
        done = self.full[stock][:self.i]
        live = self.partial.get(stock)
        return done + ([live] if live and self.k and not self.over else [])

    def eagle(self):
        """Plain facts about your own rules and trades. Never a tip to buy or sell."""
        notes = []
        if self.capped:
            notes.append({"text": "Your daily loss cap closed everything today. That is the cap doing its job.", "sid": None})
        near = sorted(self.positions.values(), key=lambda p: (self.prices[p["stock"]] - p["stop"]) / p["entry"])
        for p in near[:1]:
            notes.append({"text": f"{p['stock']} is {rupees(self.prices[p['stock']] - p['stop'], 2)} above its stop. "
                                  f"If the stop hits, that trade loses about {rupees((p['entry'] - p['stop']) * p['qty'])}.", "sid": p["sid"]})
        for sid, st in self.strategies().items():
            last = [t["net"] for t in self.trades if t["sid"] == sid][-5:]
            lost = sum(n <= 0 for n in last)
            if len(last) == 5 and lost >= 3:
                notes.append({"text": f"{st.name} lost on {lost} of its last 5 trades, {rupees(sum(last))} in all.", "sid": sid})
        blocked = [o for o in self.orders if o["status"] == "Blocked"]
        if blocked:
            notes.append({"text": f"StockX blocked {len(blocked)} order{'s' * (len(blocked) != 1)} today to keep you inside your limits.", "sid": None})
        if not notes:
            notes.append({"text": "Nothing needs your attention. Your rules are watching for their signals.", "sid": None})
        return notes[:3]

    def state(self):
        with self.lock:
            view = self._desk_view()
            day_trades = [t for t in self.trades if t["run"] == self.run]
            strategies = []
            for sid, st in self.strategies().items():
                p = next((p for p in self.positions.values() if p["sid"] == sid), None)
                done = [t["net"] for t in day_trades if t["sid"] == sid]
                strategies.append({"id": sid, "name": st.name, "stock": st.stock, "on": bool(self.on.get(sid)), "code": sid in self.coded,
                                   "when": st.why(), "traded": bool(p or done),
                                   "today": round(sum(done) + (self.open_pnl(p) - p["cost"] if p else 0), 2)})
            return {
                "date": self.date, "time": clock(min(self.time, CLOSE)), "playing": self.playing, "speed": self.speed, "over": self.over,
                "killed": self.killed, "capped": self.capped, "pnl": round(self.pnl(), 2), "capital": CAPITAL,
                "at_risk": round(max(0.0, -self.if_stops()), 2), "if_stops": round(self.if_stops(), 2),
                "used": round(sum(p["qty"] * p["entry"] for p in self.positions.values()), 2), "cash": round(view["cash"], 2),
                "limits": self.limits.active, "pending": self.limits.pending, "strategies": strategies,
                "positions": [{**{k: p[k] for k in ("stock", "qty", "entry", "stop", "target", "by", "sid", "time", "slot")},
                               "price": self.prices[p["stock"]], "pnl": round(self.open_pnl(p) - p["cost"], 2), "closing": bool(p.get("closing"))}
                              for p in self.positions.values()],
                "orders": self.orders[::-1], "curve": self.curve, "eagle": self.eagle(),
                "stocks": [{"stock": s, "price": self.prices[s], "prev": self.past[s][-1][1][-1].c} for s in self.full]}

    def rule_detail(self, sid):
        with self.lock:
            if sid in self.rules:
                r = self.rules[sid]
                return {"id": sid, "rule": r, "code": to_code(r), "sentence": sentence(r)}
            s = self.strategy(sid)
            return {"id": sid, "rule": None, "name": s.name, "stock": s.stock, "why": s.why(), "qty": s.qty, "stop_pct": s.stop_pct,
                    "target_pct": s.target_pct, "exit_time": s.exit_time, "file": sid.split(":")[1] + ".py"}
