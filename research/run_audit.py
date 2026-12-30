"""Compare the production engine with the independent reference, trade by trade."""
import sys
from collections import Counter

import numpy as np

from pure_sr.backtesting_engine import Costs, run
from pure_sr.configuration import StrategyParams
from pure_sr.entry_engine import SetupContext
from research import audit_reference as ref
from research.data import load

CASES = [("XAUUSD", "H4", "M15", 45000), ("EURUSD", "H1", "M5", 45000), ("BTCUSD", "D1", "H1", 45000), ("GBPJPY", "H1", "M15", 45000),
         ("USDCHF", "H1", "M1", 45000), ("XAGUSD", "D1", "M15", 45000), ("ETHUSD", "W1", "H4", 45000), ("AUDUSD", "M15", "M5", 45000)]


def one(case):
    sym, parent, entry, n = case
    bars, spec, end = load(sym)
    keep = max(0, len(bars[entry]) - n)
    bars[entry] = bars[entry].cut(keep, len(bars[entry]))
    t0 = int(bars[entry].t[0])
    for tf in bars:            # enough earlier context for every timeframe, identical for both engines
        if tf != entry:
            k = int(np.searchsorted(bars[tf].t, t0)) - 700
            bars[tf] = bars[tf].cut(max(k, 0), len(bars[tf]))
    p = StrategyParams()
    ctx = SetupContext(sym, bars[parent], bars[entry], bars, p, spec.point)
    fast = {}
    for j, side in ctx.candidates("A"):
        v = ctx.evaluate(j, side, "A")
        if v.status == "signal" and j >= 25:
            fast[j, side] = (v.signal.sl, v.signal.tp, v.signal.rejection_bar)
    slow, e = ref.signals(bars, parent, entry, 25, spec.point)
    same = [k for k in fast if k in slow and np.allclose(fast[k][:2], slow[k][:2], rtol=0, atol=spec.point / 100) and fast[k][2] == slow[k][2]]
    res = run(ctx, spec, "A", 0, end, 1e7, .1, Costs(10, 2))
    spread, slip, ok, off = np.maximum(bars[entry].spread, 10) * spec.point, 2 * spec.point, 0, []
    for t in res["trades"]:
        k, buy = int(np.searchsorted(bars[entry].t, t.entry_time)), t.side == "BUY"
        fill = e.o[k] + spread[k] + slip if buy else e.o[k] - slip
        m, px = ref.exit_of(e, spread, k, buy, fill, t.sl, t.tp, slip)
        if t.exit_reason == "END":
            ok += m is None
            continue
        r = ((px - fill) if buy else (fill - px)) / ((fill - t.sl) if buy else (t.sl - fill))
        good = abs(fill - t.entry) < 1e-9 and abs(px - t.exit) < spec.point and e.ct[m] == t.exit_time and abs(r - t.r) < .02
        ok += good
        if not good:
            off.append((t.entry_time, r, t.r, px, t.exit))
    return sym, f"{parent}/{entry}", len(fast), len(slow), len(same), len(res["trades"]), ok, off[:3], \
        [k for k in set(fast) ^ set(slow)][:5]


if __name__ == "__main__":
    from multiprocessing import Pool
    with Pool(2) as pool:
        for r in pool.imap(one, CASES):
            print(f"{r[0]} {r[1]}: engine {r[2]} signals, reference {r[3]}, identical {r[4]} | trades {r[5]}, exits identical {r[6]}", r[7] or "", r[8] or "", flush=True)
