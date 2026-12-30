"""Test engines A-D on every timeframe pair with this terminal's own history. Read-only: never sends orders.

The best engine and pair is chosen on the oldest 60% only, checked on the next 20%, and only if it is still
positive there is the newest 20% opened. Each run writes a new data/engine_test_<time>.txt and .json.
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import replace

import numpy as np

from .backtesting_engine import run, segment_bounds
from .configuration import COMBOS, DATA_DIR, PAIRS, load_config
from .mt5_connector import MT5Connector
from .performance_analytics import expectancy_ci, finite
from .research import Research

SYMBOLS = PAIRS
YEARS = {"M1": .5, "M5": 2, "M15": 4, "H1": 8, "H4": 10, "D1": 15}
_STAMP = time.strftime("%Y-%m-%d_%H%M%S")      # every run keeps its own report
OUT, JSON = DATA_DIR / f"engine_test_{_STAMP}.txt", DATA_DIR / f"engine_test_{_STAMP}.json"


def stats(pairs) -> dict:
    r, w = np.array([x[0] for x in pairs], float), [x[1] for x in pairs]
    if not len(r):
        return {"n": 0}
    lo, hi, p = expectancy_ci(r, 2000, when=w)
    loss = -r[r < 0].sum()
    return {"n": len(r), "win": float((r > 0).mean() * 100), "avg_r": float(r.mean()), "lo": lo, "hi": hi,
            "p": max(p, 1 / 2000), "pf": float(r[r > 0].sum() / loss) if loss > 0 else None}


def line(name, s):
    if not s["n"]:
        return f"{name:<24} no trades"
    pf = f"{s['pf']:.2f}" if s["pf"] else "-"
    return f"{name:<24} {s['n']:>6} trades  win {s['win']:5.1f}%  avg {s['avg_r']:+.3f}R  95% [{s['lo']:+.2f}, {s['hi']:+.2f}]  PF {pf}"


def main(mt5=None, symbols=None, now=None):
    DATA_DIR.mkdir(exist_ok=True)
    cfg, mt5, log = load_config(), mt5 or MT5Connector(), []

    def say(text):
        print(text, flush=True)
        log.append(text)
        OUT.write_text("\n".join(log), encoding="utf-8")

    if not mt5.ensure():
        say(mt5.message)
        return 1
    lab = Research(mt5, cfg, None)
    end, t0 = int(now or time.time()), time.time()
    limit = cfg.risk.max_spread_risk_fraction
    job = {"spread": 0, "slippage": cfg.backtest.slippage_points, "commission": cfg.backtest.commission_per_lot}
    d, trades, periods, sealed = cfg.backtest, [], [], {}
    symbols = symbols or SYMBOLS

    def simulate(base, combo, bars, spec, a, z, engines):
        ctx = lab._context(base, combo, bars, z, cfg.strategy, spec.point)
        for e in engines:
            c = ctx.with_params(replace(cfg.strategy, engine=e))
            # A large balance so that minimum-lot limits do not hide trades; results are in R.
            res = run(c, spec, e, a, z, 1e7, .1, replace(lab._costs(job, spec, ctx.entry), max_spread_fraction=0.0))
            yield e, res["trades"]

    for n, base in enumerate(symbols, 1):
        cache = {}
        for combo in ("/".join(c) for c in COMBOS):
            etf = combo.split("/")[1]
            try:
                start = end - int(YEARS[etf] * 365.25 * 86400)
                name, bars = lab._load(base, combo, start, end, cfg.strategy, {k: v for k, v in cache.items() if k[1] != etf})
                spec = mt5.spec(name)
                first, last = max(start, int(bars[etf].t[0])), int(bars[etf].close_t[-1])
                seg = segment_bounds(first, last, d.dev_fraction, d.val_fraction)
                for e, ts in simulate(base, combo, bars, spec, first, seg["validation"][1], "ABCD"):
                    trades += [(base, combo, e, "dev" if t.signal_time < seg["development"][1] else "val",
                                (t.r, t.signal_time), (base, etf, t.bar_time, t.side),
                                (t.spread_cost + t.slippage_cost - t.swap) / t.risk_money, t.spread_cost / t.risk_money) for t in ts]
                periods.append((base, combo, time.strftime("%Y-%m-%d", time.gmtime(first)), len(bars[etf]),
                                lab.typical_spread(bars[etf], spec)))
                sealed[base, combo] = (first, last)
            except Exception as ex:
                say(f"  {base} {combo}: skipped ({ex})")
        say(f"[{n}/{len(symbols)}] {base} done, {time.time() - t0:.0f}s, {len(trades)} trades so far")

    groups = {}
    seen, cheap, costs = set(), {}, {}
    for base, combo, e, g, r, candle, cost, spread_share in trades:
        for key in ((None, combo, e, g), (base, combo, e, g)):
            groups.setdefault(key, []).append(r)
        if (e, candle) in seen:       # the same candle found through two parent timeframes is one trade
            continue
        seen.add((e, candle))
        groups.setdefault((None, None, e, g), []).append(r)
        costs.setdefault((e, g), []).append(cost)
        if spread_share <= limit:
            cheap.setdefault((e, g), []).append(r)
    pick = lambda sym=None, combo=None, eng=None, seg=None: groups.get((sym, combo, eng, seg), [])
    combos, table = ["/".join(c) for c in COMBOS], {}
    say("\nENGINES, all instruments and timeframes, each candle counted once (development / validation)")
    for e in "ABCD":
        for g in ("dev", "val"):
            table[f"{e} {g}"] = stats(pick(eng=e, seg=g))
            say(line(f"Engine {e} {g}", table[f"{e} {g}"]) + (f"  cost {np.mean(costs[e, g]):.3f}R" if (e, g) in costs else ""))
    say(f"\nSAME, but skipping trades whose spread costs more than {limit:.0%} of the risk (the live rule)")
    for e in "ABCD":
        for g in ("dev", "val"):
            table[f"{e} {g} cheap"] = stats(cheap.get((e, g), []))
            say(line(f"Engine {e} {g}", table[f"{e} {g} cheap"]))
    say("\nENGINE x TIMEFRAME, all instruments")
    cells = {}
    for c in combos:
        for e in "ABCD":
            cells[f"{c} {e}"] = {g: stats(pick(combo=c, eng=e, seg=g)) for g in ("dev", "val")}
            for g in ("dev", "val"):
                say(line(f"{c} {e} {g}", cells[f"{c} {e}"][g]))
    by_symbol = {f"{s} {c} {e}": {g: stats(pick(sym=s, combo=c, eng=e, seg=g)) for g in ("dev", "val")}
                 for s in symbols for c in combos for e in "ABCD"}
    ok = [k for k, v in cells.items() if v["dev"]["n"] >= 100]
    final = None
    if ok:
        best = max(ok, key=lambda k: cells[k]["dev"]["avg_r"])
        dv, vl = cells[best]["dev"], cells[best]["val"]
        say(f"\nBEST ON DEVELOPMENT: {best}  (chosen from {len(ok)}; p adjusted {min(1, dv['p'] * len(ok)):.3f})")
        if vl["n"] and vl["avg_r"] > 0:
            combo, e = best.split()
            rs = []
            for (base, c), (first, last) in sealed.items():
                if c != combo:
                    continue
                name, bars = lab._load(base, combo, first, end, cfg.strategy, {})
                a = segment_bounds(first, last, d.dev_fraction, d.val_fraction)["test"][0]
                for _, ts in simulate(base, combo, bars, mt5.spec(name), a, last, e):
                    rs += [(t.r, t.signal_time) for t in ts]
            final = stats(rs)
            say(line("SEALED TEST", final))
        else:
            say("It was not positive in validation, so the sealed test stays closed.")
    JSON.write_text(json.dumps(finite({"engines": table, "cells": cells, "by_symbol": by_symbol, "periods": periods, "sealed_test": final})), encoding="utf-8")
    say(f"\nFINISHED in {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
