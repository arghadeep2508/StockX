"""Strategies you write in Python. Put a .py file in my_strategies and restart StockX.

These files run as normal Python on your computer, so only add code you trust.
"""
import importlib.util
import inspect

from .market import minutes as at  # noqa: F401  (used by strategy files)
from .rules import validate


def known(x):
    """True when an indicator has enough candles to give a value."""
    return x is not None


class Strategy:
    name = stock = ""
    candle, qty, stop_pct, target_pct, exit_time = 5, 1, 1.0, None, "15:10"

    def should_buy(self, c):
        raise NotImplementedError

    def why(self):
        return (self.__doc__ or "Its Python code gave a buy signal").strip().splitlines()[0].rstrip(".")


def load(folder, stocks):
    """Return ({id: strategy}, [problems])."""
    found, problems = {}, []
    for path in sorted(folder.glob("*.py")) if folder.exists() else []:
        try:
            spec = importlib.util.spec_from_file_location(f"my_strategies_{path.stem}", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for cls in vars(mod).values():
                if inspect.isclass(cls) and issubclass(cls, Strategy) and cls.__module__ == mod.__name__:
                    s = cls()
                    s.__doc__ = cls.__doc__
                    # Same checks as a block rule; the condition here is only a stand-in.
                    clean = validate({k: getattr(s, k) for k in ("name", "stock", "candle", "qty", "stop_pct", "target_pct", "exit_time")}
                                     | {"conditions": [{"type": "price_above", "level": "vwap"}]}, stocks)
                    s.exit_time = clean["exit_time"]
                    found[f"code:{path.stem}:{cls.__name__}"] = s
        except Exception as e:  # a broken strategy file must not stop StockX
            problems.append(f"{path.name}: {type(e).__name__}: {e}")
    return found, problems
