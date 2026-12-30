"""Save this terminal's candle history to data/history for offline research. Read-only."""
from __future__ import annotations

import json
import sys
import time

import numpy as np

from .configuration import COMBOS, DATA_DIR, TF_ORDER, TF_SECONDS, StrategyParams, judge_timeframes
from .engine_test import SYMBOLS, YEARS
from .market_data import bars_from_rates
from .mt5_connector import MT5Connector

FIELDS = ("t", "o", "h", "l", "c", "tick_volume", "spread")


def main():
    out, mt5, end = DATA_DIR / "history", MT5Connector(), int(time.time())
    if not mt5.ensure():
        print(mt5.message)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    p, start = StrategyParams(), {}
    for parent, entry in COMBOS:                       # the earliest bar any test needs
        a = end - int(YEARS[entry] * 365.25 * 86400)
        start[entry] = min(start.get(entry, end), a - TF_SECONDS[entry] * 700)
        for tf in judge_timeframes(parent, entry):
            start[tf] = min(start.get(tf, end), a - TF_SECONDS[parent] * int((p.zone_max_age + 40) * 1.5))
    for n, base in enumerate(SYMBOLS, 1):
        name, blob = mt5.resolve(base), {}
        for tf in TF_ORDER:
            b = bars_from_rates(mt5.rates_range(name, tf, max(start[tf], 0), end), tf)
            for f in FIELDS:
                x = getattr(b, f)
                blob[f"{tf}_{f}"] = x if f == "t" else x.astype(np.int32) if f in ("tick_volume", "spread") else x
        blob["spec"] = np.array(json.dumps(mt5.spec(name).to_dict()))
        np.savez_compressed(out / f"{base}.npz", **blob)
        print(f"[{n}/{len(SYMBOLS)}] {base} saved", flush=True)
    (out / "DONE.txt").write_text(str(end))
    print("FINISHED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
