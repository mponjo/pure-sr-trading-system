"""Extract every setup once, with its features and price geometry, so that entries, stops and targets
can be compared on exactly the same signals. Uses the unmodified production engine for decisions."""
import sys
import time
from dataclasses import replace

import numpy as np

from pure_sr.conflict_resolution import BREAKOUT
from pure_sr.configuration import COMBOS, StrategyParams
from pure_sr.engulfing_engine import engulf_mask
from pure_sr.entry_engine import BUY, SetupContext
from pure_sr.research import Research
from research.data import SYMBOLS, load, window

COLS = ["sym", "combo", "eng", "j", "buy", "i", "t", "when", "status", "ref", "atr", "rej", "conf", "sweep", "edge", "ztop", "zbot",
        "target", "rvol", "wick_body", "wick_rng", "eng_body_atr", "opp", "rng_eng", "touches", "major", "prom", "zage", "vol_pct", "spread"]
STATUS = {"signal": 0, "no target": 1, "blocked": 2}


def extract(sym, combo, engines="ABC", data=None):
    bars, spec, end = data or load(sym)
    parent, entry = combo.split("/")
    first, last = window(bars, entry, end)
    p = replace(StrategyParams(), min_rr=-1e18)          # reward-to-risk is applied later, as an experiment
    cut = {}
    for tf, b in bars.items():
        a = int(np.searchsorted(b.t, first)) - (720 if tf == entry else 100000)
        cut[tf] = b.cut(max(a, 0), len(b))
    ctx = SetupContext(sym, cut[parent], cut[entry], cut, p, spec.point)
    b, out = ctx.entry, []
    typical = Research.typical_spread(b, spec)
    atr = ctx.atr
    long = np.full(len(b), np.nan)                       # ATR percentile among the previous 500 bars (causal)
    w = np.lib.stride_tricks.sliding_window_view(np.nan_to_num(atr), 500)
    long[499:] = (w[:, :-1] < w[:, -1:]).mean(axis=1)
    opp = {s: engulf_mask(b, s == BUY, "body_opposite", 0) for s in (BUY, "SELL")}
    rng = {s: engulf_mask(b, s == BUY, "range", 0) for s in (BUY, "SELL")}
    for eng in engines:
        for j, side in ctx.candidates(eng):
            if not first <= b.close_t[j] < last or j + 1 >= len(b):
                continue
            v = ctx.evaluate(j, side, eng)
            buy = side == BUY
            if v.status == "signal":
                st, z, i = "signal", v.zone, v.signal.rejection_bar
                target = v.signal.target.bottom if buy else v.signal.target.top
                sw = v.signal.sweep.extreme if v.signal.sweep else np.nan
            elif v.status == "blocked" or "opposing" in v.reason:
                st, z = ("blocked" if v.status == "blocked" else "no target"), v.zone
                rej = ctx.rejection(side, eng)
                cand = [j] if eng == "C" else [x for x in range(j - 1, max(-1, j - 1 - p.max_bars_to_engulf), -1) if rej[x]]
                i = next((x for x in cand if any(q is z for q in ctx._touched(x, side))
                          and not (x < j and (b.c[x + 1:j + 1].min() < b.l[x] if buy else b.c[x + 1:j + 1].max() > b.h[x]))), None)
                if i is None:
                    continue
                s = ctx.sweep_for(z, side, i, j)
                sw = s.extreme if s else np.nan
                tz, _ = ctx.target_for(side, float(b.c[j]), int(b.close_t[j]))
                target = np.nan if tz is None else (tz.bottom if buy else tz.top)
            else:
                continue
            body = max(abs(b.c[i] - b.o[i]), spec.point)
            wick = min(b.o[i], b.c[i]) - b.l[i] if buy else b.h[i] - max(b.o[i], b.c[i])
            when = int(b.close_t[j])
            out.append((SYMBOLS.index(sym), ["/".join(c) for c in COMBOS].index(combo), "ABC".index(eng), j, buy, i, b.t[j], when, STATUS[st],
                        b.c[j], atr[j], b.l[i] if buy else b.h[i], b.l[i:j + 1].min() if buy else b.h[i:j + 1].max(), sw, z.edge, z.top, z.bottom,
                        target, ctx.rvol[i], wick / body, wick / (b.h[i] - b.l[i]), abs(b.c[j] - b.o[j]) / atr[j], opp[side][j], rng[side][j],
                        z.touch_count(when), z.major_at is not None and z.major_at <= when, z.swing.prominence,
                        (when - z.available) / (cut[parent].close_t[-1] - cut[parent].t[-1]), long[j], max(b.spread[j + 1], typical)))
    return b, spec, np.array(out, float).reshape(-1, len(COLS))


def one(sym):
    t = time.time()
    data, all_rows = load(sym), []
    for combo in ("/".join(c) for c in COMBOS):
        b, spec, rows = extract(sym, combo, data=data)
        # store absolute bar time; bar index is rebuilt per timeframe when simulating
        all_rows.append(rows)
    return sym, np.vstack(all_rows), time.time() - t


if __name__ == "__main__":
    from multiprocessing import Pool
    with Pool(2) as pool:
        parts = []
        for sym, r, s in pool.imap_unordered(one, SYMBOLS):
            print(sym, len(r), f"{s:.0f}s", flush=True)
            parts.append(r)
    np.save(sys.argv[1], np.vstack(parts))
