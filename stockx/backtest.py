"""Backtest: decide on a closed candle, buy at the next open, pay real charges."""
from .costs import SLIPPAGE, charges
from .market import STEP, minutes, tick
from .rules import Ctx, stop_price, target_price


def exit_in(candle, stop, target):
    """First exit reached inside a candle, following its price path."""
    prev = None
    for p in candle.path():
        if p <= stop:
            return (p if prev is None else stop), "stop"
        if target is not None and p >= target:
            return (p if prev is None else target), "target"
        prev = p
    return None


def fill(side, price):
    return tick(price * (1 + SLIPPAGE if side == "Buy" else 1 - SLIPPAGE))


def run_day(strategy, past, candles):
    """At most one trade a day. Returns a trade or None."""
    entry, i, n = None, 0, len(candles)
    leave = minutes(strategy.exit_time)
    while i < n:
        c = candles[i]
        if entry:
            hit = exit_in(c, entry["stop"], entry["target"])
            if hit or i == n - 1 or c.t + STEP >= leave:
                if hit:
                    raw, why, t = hit[0], hit[1], c.t
                elif i == n - 1:
                    raw, why, t = c.c, "time", c.t + STEP
                else:
                    raw, why, t = candles[i + 1].o, "time", candles[i + 1].t
                # A target is a limit order, so it fills at its own price.
                out = tick(raw) if why == "target" else fill("Sell", raw)
                q = strategy.qty
                cost = round(charges("Buy", q, entry["price"]) + charges("Sell", q, out), 2)
                gross = round((out - entry["price"]) * q, 2)
                return {"in": entry["t"], "out": t, "buy": entry["price"], "sell": out, "qty": q, "why": why,
                        "gross": gross, "cost": cost, "net": round(gross - cost, 2)}
        elif c.t + STEP < leave and i + 1 < n and (c.t + STEP) % strategy.candle == 555 % strategy.candle:
            ctx = Ctx(past, candles[:i + 1], strategy.candle)
            if ctx.today and strategy.should_buy(ctx):
                nxt = candles[i + 1]
                price = fill("Buy", nxt.o)
                entry = {"t": nxt.t, "price": price, "stop": stop_price(price, strategy.stop_pct),
                         "target": target_price(price, strategy.target_pct)}
        i += 1
    return None


def _sum(trades):
    return {"trades": len(trades), "gross": round(sum(t["gross"] for t in trades), 2),
            "cost": round(sum(t["cost"] for t in trades), 2), "net": round(sum(t["net"] for t in trades), 2),
            "avg": round(sum(t["net"] for t in trades) / len(trades), 2) if trades else 0}


def run(strategy, days, warmup=3):
    """Test over whole days. The last third is reported apart from the rest."""
    trades = []
    for i in range(min(warmup, len(days) - 1), len(days)):
        t = run_day(strategy, days[max(0, i - 3):i], days[i][1])
        if t:
            trades.append({"day": days[i][0], **t})
    total = peak = fall = 0.0
    curve = [0]
    for t in trades:
        total += t["net"]
        curve.append(round(total, 2))
        peak = max(peak, total)
        fall = min(fall, total - peak)
    tested = [d for d, _ in days[min(warmup, len(days) - 1):]]
    split = tested[len(tested) * 2 // 3]
    months = {d[:7]: 0 for d in tested}
    for t in trades:
        months[t["day"][:7]] = round(months[t["day"][:7]] + t["net"], 2)
    wins = [t["net"] for t in trades if t["net"] > 0]
    losses = [t["net"] for t in trades if t["net"] <= 0]
    return {"trades": trades, "curve": curve, "months": [{"month": m, "net": v} for m, v in months.items()],
            "from": tested[0], "to": tested[-1], "split": split,
            "split_at": sum(t["day"] < split for t in trades), "all": _sum(trades),
            "early": _sum([t for t in trades if t["day"] < split]), "late": _sum([t for t in trades if t["day"] >= split]),
            "wins": len(wins), "losses": len(losses), "avg_win": round(sum(wins) / len(wins), 2) if wins else 0,
            "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0,
            "fall": round(fall, 2), "worst": min((t["net"] for t in trades), default=0)}
