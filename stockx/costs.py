"""Zerodha NSE equity intraday charges, from https://zerodha.com/charges/ (checked 30 Dec 2026)."""
BROKERAGE_RATE, BROKERAGE_MAX = 0.0003, 20.0
STT_SELL = 0.00025
EXCHANGE = 0.0000307
SEBI = 10 / 1e7
STAMP_BUY = 0.00003
GST = 0.18
SLIPPAGE = 0.0002  # our guess: you fill 0.02% worse than the price you saw


def charges(side, qty, price):
    value = qty * price
    brokerage = min(value * BROKERAGE_RATE, BROKERAGE_MAX)
    exchange, sebi = value * EXCHANGE, value * SEBI
    total = brokerage + exchange + sebi + GST * (brokerage + exchange + sebi)
    total += value * (STT_SELL if side == "Sell" else STAMP_BUY)
    return round(total, 2)
