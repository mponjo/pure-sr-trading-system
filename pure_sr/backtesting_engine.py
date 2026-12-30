"""Event-driven historical simulation over the same entry engine that runs live.

Bars are bid prices, as in MT5. Buys fill at the next candle's open plus spread; sells fill
at bid and exit at ask. Stops slip and gap; targets never fill better than their price.
If one candle contains both SL and TP, ticks decide when available, otherwise SL is assumed.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass

import numpy as np

from .entry_engine import BUY, SetupContext
from .risk_manager import SymbolSpec, position_size


@dataclass
class Costs:
    spread_points: float = 0.0       # floor under each bar's recorded spread
    slippage_points: float = 0.0
    commission_per_lot: float = 0.0
    max_spread_fraction: float = 0.0 # skip trades whose spread exceeds this share of the risk, as live does (0 = off)


@dataclass
class Trade:
    symbol: str
    engine: str
    parent_tf: str
    entry_tf: str
    side: str
    signal_time: int
    entry_time: int
    exit_time: int
    entry: float
    sl: float
    tp: float
    exit: float
    exit_reason: str      # SL | TP | END
    ambiguous: str        # "" | "tick" | "assumed SL"
    lots: float
    risk_money: float
    pnl: float
    r: float
    spread_cost: float
    commission: float
    swap: float
    slippage_cost: float
    planned_rr: float
    rvol: float
    swept: bool
    zone_bottom: float
    zone_top: float
    zone_from: int
    zone_label: str
    rejection_time: int
    bar_time: int
    sweep_time: int | None

    def to_dict(self):
        return asdict(self)


def _exit(b, k0, buy, sl, tp, spread):
    """First bar >= k0 touching SL or TP -> (index, hit_sl, hit_tp)."""
    k, step, n = k0, 128, len(b)
    while k < n:
        e = min(n, k + step)
        if buy:
            s, t = b.l[k:e] <= sl, b.h[k:e] >= tp
        else:
            s, t = b.h[k:e] + spread[k:e] >= sl, b.l[k:e] + spread[k:e] <= tp
        hit = s | t
        if hit.any():
            m = int(np.argmax(hit))
            return k + m, bool(s[m]), bool(t[m])
        k, step = e, step * 2
    return None


def _tick_order(ticks, buy, sl, tp):
    """Which side was touched first in a tick sequence of (bid, ask)? None if undecided."""
    if ticks is None or len(ticks[0]) == 0:
        return None
    px = ticks[0] if buy else ticks[1]
    s, t = (px <= sl, px >= tp) if buy else (px >= sl, px <= tp)
    si, ti = (int(np.argmax(x)) if x.any() else None for x in (s, t))
    if si is None and ti is None:
        return None
    return "SL" if ti is None or (si is not None and si <= ti) else "TP"


def run(ctx: SetupContext, spec: SymbolSpec, engine: str, start: int, end: int, balance: float,
        risk_percent: float, costs: Costs, ticks=None, progress=None, cancelled=lambda: False, risk_money: float = 0.0) -> dict:
    """Trade signals confirmed in [start, end). `ctx` must hold no bars beyond `end`."""
    b, p = ctx.entry, ctx.p
    if len(b) and b.close_t[-1] > end:
        raise ValueError("Backtest data extends past the segment end; refusing to risk leakage")
    pt = spec.point
    spread = np.maximum(b.spread, costs.spread_points) * pt
    slip = costs.slippage_points * pt
    trades, skipped, blocked = [], Counter(), Counter()
    equity, free_from, seen = balance, -1, set()
    cands = [(j, s) for j, s in ctx.candidates(engine) if start <= b.close_t[j] < end]
    for n, (j, side) in enumerate(cands):
        if n % 200 == 0:
            if cancelled():
                raise InterruptedError("Backtest cancelled")
            if progress:
                progress(n / max(len(cands), 1))
        v = ctx.evaluate(j, side, engine)
        if v.status == "none":
            continue
        if v.status != "signal":
            (blocked if v.status == "blocked" else skipped)[_bucket(v.reason)] += 1
            continue
        sig = v.signal
        if sig.key in seen:
            skipped["Duplicate signal"] += 1
            continue
        seen.add(sig.key)
        if j < free_from:
            skipped["A position was already open"] += 1
            continue
        k = j + 1
        if k >= len(b):
            continue
        buy = side == BUY
        fill = b.o[k] + spread[k] + slip if buy else b.o[k] - slip
        # Sells close at ask, so the stop is widened by the spread, exactly as the live engine does.
        sl = sig.sl if buy else sig.sl + spread[k]
        fill, sl, tp = float(fill), spec.round_price(sl), spec.round_price(sig.tp)
        risk = fill - sl if buy else sl - fill
        reward = tp - fill if buy else fill - tp
        if risk <= 0 or reward / risk < p.min_rr:
            skipped["Reward-to-risk too low at the actual fill price"] += 1
            continue
        if costs.max_spread_fraction and spread[k] > costs.max_spread_fraction * risk:
            skipped["Spread too expensive for this stop"] += 1
            continue
        if risk < spec.stops_level * pt:
            skipped["Stop closer than the broker minimum"] += 1
            continue
        size = position_size(spec, equity, risk_percent, fill, sl, tp, costs.commission_per_lot, risk_money)
        if not size.ok:
            skipped["Minimum lot exceeds the risk limit"] += 1
            continue
        hit, amb = _exit(b, k, buy, sl, tp, spread), ""
        exit_slip = 0.0
        if hit is None:
            m = len(b) - 1
            px, why = float(b.c[m] if buy else b.c[m] + spread[m]), "END"
        else:
            m, s, t = hit
            if s and t:
                order = _tick_order(ticks(int(b.t[m]), int(b.close_t[m])), buy, sl, tp) if ticks else None
                amb = "tick" if order else "assumed SL"
                s = order != "TP"
            if s:
                why, exit_slip = "SL", slip
                op = b.o[m] if buy else b.o[m] + spread[m]
                # A gap through the stop fills at the open. The entry bar opened at our own fill.
                worst = (min(sl, op) if buy else max(sl, op)) if m > k else sl
                px = float(worst - slip if buy else worst + slip)
            else:
                why, px = "TP", tp
        move = px - fill if buy else fill - px
        comm = costs.commission_per_lot * size.lots
        swap = spec.swap_money(buy, size.lots, fill, int(b.close_t[m] // 86400 - b.t[k] // 86400)) or 0.0
        pnl = spec.money(move, size.lots, move > 0) - comm + swap
        equity += pnl
        free_from = m
        trades.append(Trade(ctx.symbol, engine, sig.parent_tf, sig.entry_tf, side, sig.time, int(b.t[k]),
                            int(b.close_t[m]), fill, sl, tp, px, why, amb, size.lots, size.risk_money, pnl,
                            pnl / size.risk_money, spec.money(float(spread[k] if buy else spread[m]), size.lots),
                            comm, swap, spec.money(slip + exit_slip, size.lots), reward / risk, sig.rvol,
                            sig.sweep is not None, sig.zone.bottom, sig.zone.top, sig.zone.available,
                            f"{sig.zone.tf} {sig.zone.kind}", sig.rejection_time, sig.bar_time, sig.sweep_time))
        if equity <= 0:
            skipped["Account exhausted, run stopped"] += 1
            break
    return {"trades": trades, "final_equity": equity, "skipped": dict(skipped), "blocked": dict(blocked),
            "candidates": len(cands)}


def _bucket(reason: str) -> str:
    if reason.startswith("Reward-to-risk"):
        return "Reward-to-risk below minimum"
    if "accepted a breakout" in reason:
        return "Higher timeframe accepted a breakout"
    if "last closed" in reason:
        return "Unresolved higher-timeframe close outside the zone"
    return reason


def segment_bounds(start: int, end: int, dev: float, val: float) -> dict:
    a, b = start + int((end - start) * dev), start + int((end - start) * (dev + val))
    return {"development": (start, a), "validation": (a, b), "test": (b, end)}
