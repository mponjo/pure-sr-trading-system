"""Loads history saved by EXPORT_HISTORY.bat."""
import json
import os
from pathlib import Path

import numpy as np

from pure_sr.market_data import Bars, drop_coarse_history
from pure_sr.risk_manager import SymbolSpec

HISTORY = Path(os.environ.get("PSR_HISTORY", Path(__file__).resolve().parent.parent / "data" / "history"))
SYMBOLS = ["XAUUSD", "BTCUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURJPY",
           "GBPJPY", "ETHUSD", "XAGUSD"]
YEARS = {"M1": .5, "M5": 2, "M15": 4, "H1": 8, "H4": 10, "D1": 15}


def load(symbol, raw=False):
    """raw=True keeps the mislabelled daily bars, only to reproduce the original (flawed) report."""
    z = np.load(HISTORY / f"{symbol}.npz")
    end = int((HISTORY / "DONE.txt").read_text())
    bars = {}
    for tf in ("M1", "M5", "M15", "H1", "H4", "D1", "W1", "MN1"):
        g = lambda k: z[f"{tf}_{k}"].astype(float)
        t = z[f"{tf}_t"].astype(np.int64)
        bars[tf] = Bars(tf, t, g("o"), g("h"), g("l"), g("c"), g("tick_volume"), np.zeros(len(t)), g("spread")).completed_by(end)
    old = {tf: b.t for tf, b in bars.items()}
    if not raw:
        bars = {tf: drop_coarse_history(b) for tf, b in bars.items()}
    for tf, b in bars.items():
        b.original_t = old[tf]
    return bars, SymbolSpec(**json.loads(str(z["spec"]))), end


def window(bars, entry, end):
    """(first, last) of the tested period, as in the original engine test."""
    b = bars[entry]
    start = end - int(YEARS[entry] * 365.25 * 86400)
    t = getattr(b, "original_t", b.t)           # same calendar splits as the original run
    k = max(len(t) - 100000, 0)                 # which was capped at the terminal's 100,000 bars
    return max(start, int(t[k])), int(b.close_t[-1])
