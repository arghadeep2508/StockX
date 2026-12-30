import datetime as dt
import tempfile
import unittest
from pathlib import Path

from stockx import backtest, coded
from stockx.costs import charges
from stockx.desk import CAPITAL, Desk, DeskError
from stockx.market import Candle, SimulatedMarket, load_csv
from stockx.risk import Limits, Throttle, check, rupees
from stockx.rules import Ctx, RuleError, RuleStrategy, to_code, validate
from stockx.store import FileStore, MemoryStore

MARKET = SimulatedMarket(dt.date(2026, 12, 29))
RULE = {"name": "Test", "stock": "RELIANCE", "qty": 10, "stop_pct": 1.0, "conditions": [{"type": "price_above", "level": "or_high"}]}


def rule(**k):
    return validate({**RULE, **k}, MARKET.stocks())


class FlatMarket(SimulatedMarket):
    """Every stock sits at 100, except where a test sets the closing prices of the traded day."""

    def __init__(self, today):
        super().__init__(dt.date(2026, 12, 29), days=6)
        self.today = today

    def days(self, stock):
        flat = [Candle(555 + 5 * i, 100, 100, 100, 100, 1000) for i in range(75)]
        day, last = [], 100.0
        for i in range(75):
            c = float(self.today[min(i, len(self.today) - 1)]) if stock in ("RELIANCE", "INFY") else 100.0
            last = c if abs(c - last) > 10 else last  # a big move is a jump, not a slide
            day.append(Candle(555 + 5 * i, last, max(last, c), min(last, c), c, 1000))
            last = c
        return [(f"2026-12-0{d + 1}", flat) for d in range(5)] + [("2026-12-08", day)]


class Always:
    """Buys on the first closed candle."""
    candle, stop_pct, target_pct, exit_time = 5, 1.0, None, "15:10"

    def __init__(self, stock="RELIANCE", qty=100, **k):
        self.name, self.stock, self.qty = f"Always {stock}", stock, qty
        self.__dict__.update(k)

    def why(self):
        return "Test"

    def should_buy(self, c):
        return True


def desk(today, *strategies, store=None):
    d = Desk(FlatMarket(today), store or MemoryStore(), {f"code:t:{i}": s for i, s in enumerate(strategies)}, now=lambda: 0)
    d.on = {k: k.startswith("code") for k in d.strategies()}
    # The last practice day is the one with movement.
    while d.date != "2026-12-08":
        d._start_day()
    d.limits = Limits()
    return d


def ticks(d, n):
    for _ in range(n):
        d._tick()


class Costs(unittest.TestCase):
    def test_worked_example(self):
        # 100 shares at 1,000: brokerage 20 (capped), exchange 3.07, SEBI 0.10, GST 4.17, stamp 3 or STT 25
        self.assertAlmostEqual(charges("Buy", 100, 1000), 30.34, places=2)
        self.assertAlmostEqual(charges("Sell", 100, 1000), 52.34, places=2)

    def test_small_order_pays_percentage(self):
        self.assertLess(charges("Buy", 1, 100), 0.1)

    def test_rupees(self):
        self.assertEqual([rupees(156920), rupees(-10000), rupees(5), rupees(1234567.5, 2)], ["₹1,56,920", "−₹10,000", "₹5", "₹12,34,567.50"])


class Rules(unittest.TestCase):
    def test_bad_rules_are_refused(self):
        for bad in ({"qty": 0}, {"qty": 1.5}, {"qty": float("nan")}, {"qty": True}, {"stop_pct": 0}, {"stock": "TCS"}, {"conditions": []},
                    {"conditions": [{"type": "time_before", "time": "11:00"}]}, {"exit_time": "15:25"}, {"name": " "},
                    {"conditions": [{"type": "ema_above", "fast": 21, "slow": 9}]}, {"conditions": [{"type": "price_above", "level": "moon"}]}):
            with self.subTest(bad), self.assertRaises(RuleError):
                rule(**bad)

    def test_generated_code_trades_exactly_like_the_blocks(self):
        first = [{"type": "price_above", "level": "or_high"}, {"type": "price_below", "level": "vwap"}, {"type": "rsi_below", "value": 40},
                 {"type": "ema_above", "fast": 9, "slow": 21}, {"type": "price_above", "level": "prev_high"}]
        also = [{"type": "time_before", "time": "13:00"}, {"type": "ema_below", "fast": 5, "slow": 50}, {"type": "price_above", "level": "prev_low"}]
        days = MARKET.days("RELIANCE")[:30]
        some = 0
        for a in first:
            for extra in ([], also[:1], also[1:]):
                r = rule(conditions=[a, *extra], name='Quote " and \\ back')
                with tempfile.TemporaryDirectory() as tmp:
                    Path(tmp, "mine.py").write_text(to_code(r), encoding="utf-8")
                    found, problems = coded.load(Path(tmp), MARKET.stocks())
                self.assertEqual(problems, [])
                blocks = backtest.run(RuleStrategy(r), days)["trades"]
                self.assertEqual(blocks, backtest.run(next(iter(found.values())), days)["trades"])
                some += len(blocks)
        self.assertGreater(some, 50)

    def test_broken_strategy_file_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "bad.py").write_text("this is not python")
            found, problems = coded.load(Path(tmp), MARKET.stocks())
        self.assertEqual((found, len(problems)), ({}, 1))


class Backtest(unittest.TestCase):
    def test_no_peeking_at_later_prices(self):
        """Changing prices after a trade's entry must not change the entry."""
        st = RuleStrategy(rule())
        days = MARKET.days("RELIANCE")
        checked = 0
        for i in range(5, 40):
            t = backtest.run_day(st, days[i - 3:i], days[i][1])
            if not t:
                continue
            k = (t["in"] - 555) // 5
            changed = days[i][1][:k + 1] + [Candle(c.t, c.o * 1.2, c.h * 1.3, c.l * 1.1, c.c * 1.25, 1) for c in days[i][1][k + 1:]]
            t2 = backtest.run_day(st, days[i - 3:i], changed)
            self.assertEqual((t["in"], t["buy"]), (t2["in"], t2["buy"]))
            checked += 1
        self.assertGreater(checked, 10)

    def test_buys_at_next_open_not_signal_close(self):
        day = [Candle(555, 100, 101, 99, 100, 1), Candle(560, 105, 106, 104, 105, 1)] + [Candle(565 + 5 * i, 105, 106, 104.5, 105, 1) for i in range(73)]
        t = backtest.run_day(Always(), [], day)
        self.assertEqual((t["in"], t["buy"]), (560, 105.0))

    def test_gap_through_stop_fills_at_the_open(self):
        c = Candle(600, 90, 95, 88, 94, 1)
        self.assertEqual(backtest.exit_in(c, 99, None), (90, "stop"))

    def test_opening_range_is_hidden_until_it_ends(self):
        day = MARKET.days("RELIANCE")[5][1]
        self.assertIsNone(Ctx([], day[:2]).high("9:15", "9:30"))
        self.assertIsNotNone(Ctx([], day[:3]).high("9:15", "9:30"))

    def test_totals_add_up(self):
        r = backtest.run(RuleStrategy(rule()), MARKET.days("RELIANCE"))
        self.assertAlmostEqual(r["early"]["net"] + r["late"]["net"], r["all"]["net"], places=1)
        self.assertAlmostEqual(r["curve"][-1], r["all"]["net"], places=1)
        self.assertAlmostEqual(sum(m["net"] for m in r["months"]), r["all"]["net"], places=1)
        self.assertEqual(r["split_at"], r["early"]["trades"])


class Risk(unittest.TestCase):
    def ask(self, limits=None, **k):
        view = {"killed": False, "capped": False, "open": True, "held": set(), "cash": 500000, "if_stops": 0}
        buy = {"stock": "ITC", "qty": 100, "price": 400.0, "stop": 396.0}
        for a, b in k.items():
            (buy if a in buy else view)[a] = b
        return check(buy, view, {"cap": 10000, "per": 2500, "pos": 5, **(limits or {})})

    def test_each_limit_blocks(self):
        self.assertIsNone(self.ask())
        for k in ({"killed": True}, {"capped": True}, {"open": False}, {"stop": 400.0}, {"stop": 401.0}, {"qty": 700}, {"held": {"ITC"}},
                  {"held": set("ABCDE")}, {"cash": 39999}, {"if_stops": -9700}):
            with self.subTest(k):
                self.assertIsNotNone(self.ask(**k))

    def test_exactly_at_the_limit_is_allowed(self):
        self.assertIsNone(self.ask(qty=625))
        self.assertIsNone(self.ask(if_stops=-9600))

    def test_tighter_now_looser_tomorrow(self):
        x = Limits()
        x.change({"cap": 5000, "pos": 8})
        self.assertEqual((x.active["cap"], x.active["pos"], x.pending), (5000, 5, {"pos": 8}))
        x.new_day()
        self.assertEqual((x.active["pos"], x.pending), (8, {}))

    def test_bad_limits_change_nothing(self):
        x = Limits()
        for bad in ({"cap": 5000, "per": 1}, {"cap": "x"}, {"cap": float("nan")}, {"nope": 1}, {"pos": 2.5}):
            with self.subTest(bad), self.assertRaises(ValueError):
                x.change(bad)
        self.assertEqual(x.active, Limits().active)

    def test_ten_orders_a_second(self):
        t = [0.0]
        x = Throttle(now=lambda: t[0])
        self.assertEqual(sum(x.ok() for _ in range(15)), 10)
        t[0] = 1.0
        self.assertTrue(x.ok())


class DeskTests(unittest.TestCase):
    def test_matches_the_backtest(self):
        """The practice desk and the backtest must agree trade for trade."""
        d = Desk(MARKET, MemoryStore(), now=lambda: 0)
        d.rules, d.on = {"rule:1": rule(stop_pct=0.6, target_pct=1.2)}, {"rule:1": True}
        for _ in range(25):
            while not d.over:
                d._tick()
            d.new_day()
        days = MARKET.days("RELIANCE")
        want = [t for i in range(d.first, d.first + 25) if (t := backtest.run_day(d.strategy("rule:1"), days[i - 3:i], days[i][1]))]
        got = [(t["buy"], t["sell"], t["net"]) for t in d.trades]
        self.assertGreater(len(got), 8)
        self.assertEqual(got, [(t["buy"], t["sell"], t["net"]) for t in want])

    def test_stop_sells_and_only_once_a_day(self):
        d = desk([100, 100, 97], Always())
        ticks(d, 4 * 20)
        self.assertEqual([t["why"] for t in d.trades], ["stop"])
        self.assertEqual(d.positions, {})

    def test_kill_switch_closes_all_and_blocks_until_resume(self):
        d = desk([100], Always(), Always("INFY"))
        ticks(d, 6)
        self.assertEqual(len(d.positions), 2)
        d.kill()
        self.assertEqual((d.positions, d.queue), ({}, []))
        self.assertFalse([o for o in d.orders if o["status"] == "Waiting"])
        d.bought.clear()
        n = len(d.orders)
        ticks(d, 20)
        self.assertEqual(len(d.orders), n)
        d.resume()
        ticks(d, 6)
        self.assertTrue(d.positions)

    def test_kill_cancels_a_buy_still_waiting(self):
        d = desk([100], Always())
        ticks(d, 4)
        self.assertEqual(len(d.queue), 1)
        d.kill()
        ticks(d, 8)
        self.assertEqual((d.positions, d.orders[0]["status"]), ({}, "Cancelled"))

    def test_kill_survives_a_restart(self):
        store = MemoryStore()
        desk([100], Always(), store=store).kill()
        d = Desk(FlatMarket([100]), store, {"code:t:0": Always()}, now=lambda: 0)
        ticks(d, 12)
        self.assertTrue(d.killed)
        self.assertEqual(d.positions, {})

    def test_daily_cap_closes_everything_for_the_day(self):
        # Prices jump from 100 to 80, straight past the stops.
        d = desk([100, 100, 80], Always(qty=2000), Always("INFY", qty=2000))
        ticks(d, 4 * 30)
        self.assertTrue(d.capped)
        self.assertEqual(d.positions, {})
        d.bought.clear()
        n = len(d.orders)
        ticks(d, 12)
        self.assertEqual(len(d.orders), n)
        d.new_day()
        self.assertFalse(d.capped)

    def test_tightening_the_cap_acts_at_once(self):
        d = desk([100, 99.2], Always(qty=2000))
        ticks(d, 8)
        self.assertLess(d.pnl(), -1500)
        d.set_limits({"cap": 1000})
        self.assertTrue(d.capped)
        self.assertEqual(d.positions, {})

    def test_too_much_risk_is_blocked_with_a_reason(self):
        d = desk([100], Always(qty=2600))
        ticks(d, 8)
        self.assertEqual((d.positions, d.orders[0]["status"]), ({}, "Blocked"))
        self.assertIn("₹2,600", d.orders[0]["why"])

    def test_waiting_buys_count_against_limits(self):
        # Two signals on the same candle: together they would pass the cap.
        d = desk([100], Always(qty=2400), Always("INFY", qty=2400))
        d.limits.active["cap"] = 4000
        ticks(d, 5)
        self.assertEqual(sorted(o["status"] for o in d.orders if o["side"] == "Buy"), ["Blocked", "Done"])

    def test_day_ends_flat_and_money_adds_up(self):
        d = Desk(MARKET, MemoryStore(), now=lambda: 0)
        for _ in range(10):
            n = len(d.trades)
            while not d.over:
                d._tick()
            self.assertEqual(d.positions, {})
            self.assertFalse([o for o in d.orders if o["status"] == "Waiting"])
            self.assertAlmostEqual(d.pnl(), sum(t["net"] for t in d.trades[n:]), places=1)
            d.new_day()

    def test_faulty_python_strategy_is_switched_off(self):
        class Bad(Always):
            def should_buy(self, c):
                return 1 / 0
        d = desk([100], Bad())
        ticks(d, 12)
        self.assertEqual([o["status"] for o in d.orders], ["Blocked"])
        self.assertFalse(d.on["code:t:0"])

    def test_clock_waits_when_nobody_is_looking(self):
        t = [0.0]
        d = Desk(MARKET, MemoryStore(), now=lambda: t[0])
        t[0] = 4.0
        d.advance()
        self.assertEqual(d.i, 1)
        t[0] = 4000.0
        d.advance()
        self.assertEqual(d.i, 1)
        d.set_clock(playing=False)
        t[0] = 4004.0
        d.advance()
        self.assertEqual(d.i, 1)

    def test_rule_with_an_open_position_cannot_be_deleted(self):
        d = Desk(FlatMarket([100]), MemoryStore(), now=lambda: 0)
        d.positions["ITC"] = {"sid": "rule:1"}
        with self.assertRaises(DeskError):
            d.delete_rule("rule:1")

    def test_saved_to_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = FileStore(Path(tmp, "x", "desk.json"))
            d = Desk(MARKET, store, now=lambda: 0)
            sid = d.save_rule(RULE)
            self.assertFalse(d.on[sid])
            d2 = Desk(MARKET, store, now=lambda: 0)
            self.assertEqual(d2.rules, d.rules)
            self.assertEqual((d2.day_no, d2.run), (d.day_no, d.run))

    def test_a_day_carries_on_after_a_restart(self):
        """Stopping and starting at any moment must give the same day as never stopping."""
        plain, store, checked = Desk(MARKET, MemoryStore(), now=lambda: 0), MemoryStore(), 0
        d = Desk(MARKET, store, now=lambda: 0)
        for _ in range(4):
            n = 0
            while not plain.over:
                plain._tick()
                d._tick()
                n += 1
                if n % 7 == 0:
                    d.save()
                    checked += bool(d.positions or d.queue)
                    d = Desk(MARKET, store, now=lambda: 0)
            self.assertEqual((d.orders, d.trades, d.curve, d.over), (plain.orders, plain.trades, plain.curve, True))
            plain.new_day()
            d.new_day()
        self.assertGreater(checked, 10)

    def test_restart_cannot_undo_the_loss_cap(self):
        store = MemoryStore()
        d = desk([100, 100, 80], Always(qty=2000), Always("INFY", qty=2000), store=store)
        ticks(d, 4 * 30)
        d.set_limits({"cap": 20000})
        d2 = Desk(d.market, store, d.coded, now=lambda: 0)
        self.assertTrue(d2.capped)
        self.assertEqual(d2.limits.active["cap"], 10000)

    def test_damaged_file_is_kept_aside(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "desk.json")
            p.write_text("{oops")
            self.assertEqual(FileStore(p).load(), {})
            self.assertTrue(Path(tmp, "desk.damaged.json").exists())


class Csv(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "ITC.csv")
            p.write_text("datetime,open,high,low,close,volume\n" + text)
            return load_csv(p)

    def test_good_and_bad_files(self):
        self.assertEqual(self.read("2026-12-01 09:15,1,2,1,2,5\n")[0][1][0].h, 2)
        for bad in ("", "2026-12-01 09:15,1,1,2,2,5\n", "2026-12-01 09:17,1,2,1,2,5\n", "x,1,2,1,2,5\n", "2026-12-01 09:15,nan,2,1,2,5\n",
                    "2026-12-01 09:15,1,2,1,2,5\n" * 2):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.read(bad)


if __name__ == "__main__":
    unittest.main()
