"""Re-run the original test from saved history and compare with the original report."""
import json
import sys
from collections import Counter

import numpy as np

from pure_sr.backtesting_engine import Costs, run, segment_bounds
from pure_sr.configuration import COMBOS, StrategyParams
from pure_sr.entry_engine import SetupContext
from pure_sr.research import Research
from research.data import SYMBOLS, load, window


RAW = len(sys.argv) > 3 and sys.argv[3] == "raw"


def one(sym):
    bars, spec, end = load(sym, RAW)
    out = []
    for c in COMBOS:
        parent, entry = c
        first, last = window(bars, entry, end)
        seg = segment_bounds(first, last, .6, .2)
        z = seg["validation"][1]
        cut = {tf: b.cut(max(int(np.searchsorted(b.t, first)) - (700 if tf == entry else 100000), 0), len(b)).completed_by(z) for tf, b in bars.items()}
        for e in "ABCD":
            p = StrategyParams(engine=e)
            ctx = SetupContext(sym, cut[parent], cut[entry], cut, p, spec.point) if e == "A" else ctx.with_params(p)
            for t in run(ctx, spec, e, first, z, 1e7, .1, Costs(Research.typical_spread(ctx.entry, spec), 2))["trades"]:
                out.append((sym, "/".join(c), e, "dev" if t.signal_time < seg["development"][1] else "val", t.r, t.bar_time, t.side, t.exit_time,
                            t.ambiguous, t.exit_reason, t.spread_cost / t.risk_money, t.slippage_cost / t.risk_money, t.planned_rr))
    return out


if __name__ == "__main__":
    import pickle
    from multiprocessing import Pool
    with Pool(2) as pool:
        rows = [x for r in pool.imap(one, SYMBOLS) for x in r]
    pickle.dump(rows, open(sys.argv[1], "wb"))
    old = json.load(open(sys.argv[2]))
    for e in "ABCD":
        for g in ("dev", "val"):
            r = np.array([x[4] for x in rows if x[2] == e and x[3] == g])
            o = old["engines"][f"{e} {g}"]
            print(f"{e} {g}: original {o['n']} trades {o['avg_r']:+.4f}R | reproduced {len(r)} trades {r.mean():+.4f}R")
