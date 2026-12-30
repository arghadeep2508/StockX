"""Eagle Eye: turn an idea in plain words into a rule.

read_idea() works with no internet. ask_claude() is used only when the `anthropic` package is installed and you
have signed in to Claude. Either way the result goes through rules.validate(), and a person has to switch it on.
"""
import json
import re

from .rules import LEVELS, RuleError, validate

NAMES = {"RELIANCE": r"reliance|ril", "HDFCBANK": r"hdfc ?bank|hdfc", "INFY": r"infosys|infy", "TATASTEEL": r"tata ?steel",
         "SBIN": r"sbi|sbin|state bank", "ITC": r"itc", "ICICIBANK": r"icici ?bank|icici", "LT": r"l ?& ?t|larsen|\blt"}
UP = r"above|over|break(?:s|ing|out)?|cross(?:es)?|goes past|higher than"
DOWN = r"below|under|drops?|falls?|lower than"


def _time(h, m, ap):
    h, m = int(h), int(m or 0)
    if ap == "pm" and h < 12 or not ap and 1 <= h <= 3:
        h += 12
    return f"{h}:{m:02d}"


def read_idea(text, price_of):
    """Return (rule, notes). Notes say what was assumed. Raises RuleError when no signal was found."""
    t = " " + text.lower().replace("’", "'") + " "
    notes, conds = [], []
    if re.search(r"\b(short|sell first|short.?sell)\b", t):
        raise RuleError("StockX only buys first and sells later. Try an idea that starts with buying.")
    if re.search(r"\b(options?|futures?|call|put|nifty|banknifty)\b", t):
        raise RuleError("This version trades shares only, not options, futures or an index.")
    m = re.search(r"\b(macd|bollinger|supertrend|volume|stochastic|adx|fibonacci|news|results|gap|candlestick|doji|hammer|trailing)\b", t)
    if m:
        raise RuleError(f"StockX can't use \"{m[1]}\" in a rule yet. It knows price levels, VWAP, RSI, EMA crosses and times.")
    stock = next((s for s, rx in NAMES.items() if re.search(rf"\b(?:{rx})\b", t)), None)
    if not stock:
        stock = "RELIANCE"
        notes.append("You didn't name a stock I know, so I used RELIANCE.")
    down = lambda bit: bool(re.search(DOWN, bit)) and not re.search(UP, bit)

    m = re.search(r"rsi\D{0,40}?(\d{1,2})", t)
    if m:
        conds.append({"type": "rsi_below" if re.search(DOWN, m[0]) or int(m[1]) < 50 and not re.search(UP, m[0]) else "rsi_above", "value": int(m[1])})
    m = re.search(r"(\d{1,3})\s*(?:/|and|over|above|crosses above|crosses|ema crosses above the|ema crosses the|ema crosses above|ema crosses|ema and)?\s*(\d{1,3})\s*(?:ema|moving)", t) \
        or re.search(r"ema\s*(\d{1,3})\D{1,20}(\d{1,3})", t)
    if m and int(m[1]) != int(m[2]):
        a, b = sorted((int(m[1]), int(m[2])))
        conds.append({"type": "ema_below" if re.search(r"crosses (below|under)", t) else "ema_above", "fast": a, "slow": b})
    for rx, hi, lo in ((r"(first|opening)[^,.]{0,25}(minutes?|min|range|high|low)", "or_high", "or_low"),
                       (r"(yesterday|previous day|prev(ious)? ?day)", "prev_high", "prev_low"), (r"vwap", "vwap", "vwap")):
        m = re.search(rf"(.{{0,30}}){rx}(.{{0,14}})", t)
        if m:
            low = bool(re.search(r"\blows?\b", m[0])) or (hi == lo and down(m[1]))
            conds.append({"type": "price_below" if low and not re.search(r"above", m[1]) else "price_above", "level": lo if low else hi})
    m = re.search(r"(?:first|opening) (\d+) ?min", t)
    if m and m[1] != "15":
        notes.append("The opening range is always the first 15 minutes here.")
    if not conds:
        raise RuleError("I couldn't find a buy signal in that. Try naming one: the first 15 minute high, yesterday's high, VWAP, an RSI level, or an EMA cross.")
    for word, kind in (("before", "time_before"), ("after", "time_after")):
        m = re.search(rf"\b{word} (\d{{1,2}})(?:[:.](\d\d))? ?(am|pm)?(?! ?(?:min|%|shares|candles))", t)
        if m:
            conds.append({"type": kind, "time": _time(*m.groups())})
    m = re.search(r"(\d+(?:\.\d+)?) ?%[^,.%]{0,12}(?:stop|loss)|(?:stop|loss)[^,%]{0,15}?(\d+(?:\.\d+)?) ?%", t)
    stop = float(m[1] or m[2]) if m else 1.0
    if not m:
        notes.append("You didn't give a stop, so I set it 1% below the buy price.")
    m = re.search(r"(\d+(?:\.\d+)?) ?%[^,.%]{0,12}(?:target|profit|gain)|(?:target|profit|gain)[^,%]{0,15}?(\d+(?:\.\d+)?) ?%", t)
    target = float(m[1] or m[2]) if m else None
    m = re.search(r"(\d[\d,]*) (?:shares?|qty|quantity)", t)
    qty = int(m[1].replace(",", "")) if m else max(1, int(1500 / (price_of(stock) * stop / 100)))
    if not m:
        notes.append(f"You didn't say how many shares, so I chose {qty}, which risks about ₹1,500.")
    m = re.search(r"(?:exit|sell|close)[^,.%]{0,20}?(?:at|by) (\d{1,2})(?:[:.](\d\d))? ?(am|pm)?(?! ?%)", t)
    name = {"or": "Opening range breakout", "prev": "Yesterday's level", "vwap": "VWAP signal"}.get(conds[0].get("level", "").split("_")[0]) \
        or ("RSI signal" if "rsi" in conds[0]["type"] else f"EMA {conds[0]['fast']}/{conds[0]['slow']} cross")
    rule = {"name": f"{name}, {stock}", "stock": stock, "candle": 15 if re.search(r"15.?min(ute)? candles?", t) else 5, "conditions": conds[:5],
            "qty": qty, "stop_pct": stop, "target_pct": target, "exit_time": _time(*m.groups()) if m else "15:10"}
    return validate(rule, NAMES), notes


CONDITION = {"type": "object", "additionalProperties": False, "required": ["type", "level", "value", "fast", "slow", "time"], "properties": {
    "type": {"type": "string", "enum": ["price_above", "price_below", "rsi_below", "rsi_above", "ema_above", "ema_below", "time_before", "time_after"]},
    "level": {"type": ["string", "null"], "enum": [*LEVELS, None]}, "value": {"type": ["number", "null"]},
    "fast": {"type": ["integer", "null"]}, "slow": {"type": ["integer", "null"]}, "time": {"type": ["string", "null"]}}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["possible", "message", "notes", "rule"], "properties": {
    "possible": {"type": "boolean"}, "message": {"type": "string"}, "notes": {"type": "array", "items": {"type": "string"}},
    "rule": {"type": "object", "additionalProperties": False,
             "required": ["name", "stock", "candle", "conditions", "qty", "stop_pct", "target_pct", "exit_time"], "properties": {
                 "name": {"type": "string"}, "stock": {"type": "string", "enum": list(NAMES)}, "candle": {"type": "integer", "enum": [5, 15]},
                 "conditions": {"type": "array", "items": CONDITION}, "qty": {"type": "integer"}, "stop_pct": {"type": "number"},
                 "target_pct": {"type": ["number", "null"]}, "exit_time": {"type": "string"}}}}}
SYSTEM = """You turn a retail trader's idea into one intraday, buy-first share rule for StockX.

The first condition is the trigger: it is true only on the candle where it becomes true. The other conditions must also hold then. \
Levels: or_high and or_low are the high and low of 9:15 to 9:30; prev_high and prev_low are yesterday's; vwap is today's VWAP. \
RSI uses 14 candles. Times are Indian market time as H:MM; the first condition can't be a time. Set the fields a condition doesn't use to null.

Write what the person asked for and nothing more. If the idea needs something these conditions can't express (short selling, options, news, other \
indicators), set possible to false and say in `message`, in one plain sentence, what is missing. When they left something out, use a 1% stop, \
no target, a 15:10 exit and a share count that risks about ₹1,500, and list each assumption in `notes` as a short plain sentence. \
Never suggest which stock to buy or say that a rule will make money."""


def claude_ready():
    try:
        import anthropic
        client = anthropic.Anthropic()
        return bool(client.api_key or client.auth_token or client.credentials)
    except Exception:  # not installed, or not signed in
        return False


def ask_claude(text, prices):
    """The same job as read_idea, done by Claude. Raises RuleError with words to show."""
    import anthropic
    try:
        reply = anthropic.Anthropic(timeout=90).beta.messages.create(
            model="claude-opus-5-6", max_tokens=16000, system=SYSTEM, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": f"Recent prices: {json.dumps(prices)}\n\nThe idea: {text}"}])
    except anthropic.APIError as e:
        raise RuleError(f"Claude could not be reached ({type(e).__name__}).") from e
    if reply.stop_reason != "end_turn":
        raise RuleError("Claude could not turn that into a rule. Try saying it another way.")
    try:
        out = json.loads("".join(b.text for b in reply.content if b.type == "text"))
    except ValueError as e:
        raise RuleError("Claude's answer could not be read. Try again.") from e
    if not out["possible"]:
        raise RuleError(out["message"])
    return validate(out["rule"], NAMES), out["notes"]
