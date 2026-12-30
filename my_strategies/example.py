from stockx.coded import Strategy, at, known


class VwapPullback(Strategy):
    """Price came back above VWAP while the 9 EMA is over the 21 EMA."""
    name = "VWAP pullback (Python)"
    stock = "TATASTEEL"
    candle = 5
    qty = 400
    stop_pct = 0.8
    target_pct = 1.6
    exit_time = "15:00"

    def should_buy(self, c):
        return (c.crossed_above(c.vwap())
                and known(c.ema(21)) and c.ema(9) > c.ema(21)
                and c.time >= at("10:00") and c.time < at("14:00"))
