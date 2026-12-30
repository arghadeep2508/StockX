# StockX

Write a trading rule in plain words, blocks or Python. Test it on past prices, then practise with it behind hard safety limits.

**This version trades practice money on made-up prices.** It has no way to place a real order.

## Start it on your computer

1. Install [Python](https://www.python.org/downloads/) 3.10 or newer. On Windows, tick "Add python.exe to PATH".
2. Double-click `start.bat`. On Mac or Linux, run `python3 run.py`.
3. Your browser opens at http://127.0.0.1:8000. Keep the black window open while you use StockX.

There is nothing else to install. Your rules, trades and limits are saved in the `data` folder. The practice day moves only while a StockX page is open. If you close StockX in the middle of a day, it carries on from there next time.

## What works

| Screen | What it does |
| --- | --- |
| Dashboard | Today's result, what you lose if every stop hits, a live candle chart, Eagle Eye notes |
| Strategies | Turn an idea into a rule, edit it as blocks, see it as Python, check its risk |
| Backtest | About six months of candles, with charges, and the last third shown apart |
| Orders | Every order, with why it was sent or why StockX blocked it, and a file of all trades |
| Broker | Link Zerodha to read your name and free balance, and set your safety limits |

Safety limits that every buy must pass: loss per trade, daily loss cap, open positions, free cash, one position in each stock, 10 orders a second. A tighter limit works at once. A looser one waits for the next trading day. The kill switch cancels waiting orders, closes every position and keeps trading off, even after a restart, until you press Resume trading.

## What is not built yet

- Real orders, live prices, Angel One and Dhan.
- Short selling, options and futures.
- Exchange holidays. Practice days are simply weekdays.

## Test on real prices

Save 5 minute candles as `data/prices/RELIANCE.csv` (use the stock's name) and start StockX again. Backtests of that stock then use your file. The practice day keeps its made-up prices.

```
datetime,open,high,low,close,volume
2026-12-01 09:15,1400.00,1403.50,1398.20,1402.10,51200
```

## Write a strategy in Python

Copy `my_strategies/example.py`, change it, and start StockX again. These files run as normal Python on your computer, so only add code you trust.

## Let Claude read your ideas (optional)

StockX understands common phrases by itself. For freer wording, Claude can write the rule. This uses your own Claude Console account and costs a little for each idea.

```
pip install -r requirements-ai.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

It sends your idea and the current made-up prices, nothing else. The model, Claude Opus 5.6, needs 30-day data retention on your account. If it declines a request, the API may answer with another Claude model.

## The online version

Try it at https://stockx-app.onrender.com.

Online, StockX runs inside each visitor's browser: the same Python code, run by [Pyodide](https://pyodide.org). No server has to stay awake, and each visitor's rules and trades stay in their own browser. The first visit downloads about 6 MB. Linking a broker is switched off online.

`render.yaml` sets it up as a free static site on [Render](https://render.com). For any other host, run `python -m stockx.bundle dist` and publish the `dist` folder.

## Rules it follows

Own account only. StockX never holds or pools anyone's money. Offering algos to other people needs exchange approval in India, so do not call this version SEBI approved or compliant. Past results do not promise future results.

## For developers

`python -m unittest` runs the tests. `stockx/risk.py` holds the safety checks, `stockx/desk.py` the practice day, `stockx/backtest.py` the backtest, `stockx/app.py` ties them together and `web/` holds the screens. Fonts are Anek Latin and Gloock, under the SIL Open Font License. `web/pyodide/` is Pyodide 314.0.8, unchanged apart from a removed source map line, under the Mozilla Public License 2.0.
