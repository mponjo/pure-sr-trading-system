"""Has a higher timeframe accepted a breakout of this zone?

Each judging timeframe (the parent and everything between parent and entry) runs a
small state machine over its own completed closes. A lower-timeframe signal can only
pass when no judge is in BREAKOUT, and (by default) none has an unresolved close outside.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

import numpy as np

from .configuration import TF_SECONDS

HOLDING, PENDING, BREAKOUT, FAILED, RECLAIMED = "HOLDING", "PENDING", "BREAKOUT", "FAILED", "RECLAIMED"
_FRESH = 20   # judge bars for which a failed breakout / reclaim is still reported


@dataclass
class Track:
    tf: str
    times: list
    states: list
    fresh_sec: int

    def at(self, when: int) -> str:
        i = bisect_right(self.times, when) - 1
        if i < 0:
            return HOLDING
        s = self.states[i]
        return HOLDING if s in (FAILED, RECLAIMED) and when - self.times[i] > self.fresh_sec else s


def track_level(bars, edge: float, support: bool, start: int, end: int, p) -> Track:
    """State changes of a zone's outer edge on one timeframe for closes in (start, end]."""
    ct = bars.close_t
    a, z = np.searchsorted(ct, start, "right"), np.searchsorted(ct, end, "right")
    times, states = [], []
    if z > a:
        atr = np.nan_to_num(bars.atr(p.atr_period)[a:z])
        gap = edge - bars.c[a:z] if support else bars.c[a:z] - edge
        out = gap > p.accept_buffer_atr * atr
        if out.any():
            strong = gap >= p.accept_strong_atr * np.where(atr > 0, atr, np.inf)
            state, run_out, run_in = HOLDING, 0, 0
            first = int(np.argmax(out))
            for t, x, s in zip(ct[a + first:z].tolist(), out[first:].tolist(), strong[first:].tolist()):
                new = state
                if x:
                    run_out, run_in = run_out + 1, 0
                    if state != BREAKOUT:
                        new = BREAKOUT if run_out >= p.accept_closes or s else PENDING
                else:
                    run_out, run_in = 0, run_in + 1
                    if state == PENDING:
                        new = FAILED
                    elif state == BREAKOUT and run_in >= p.reclaim_closes:
                        new = RECLAIMED
                if new != state:
                    state = new
                    times.append(t)
                    states.append(new)
    return Track(bars.tf, times, states, _FRESH * TF_SECONDS[bars.tf])


@dataclass
class Resolution:
    label: str
    allowed: bool
    reason: str
    by_tf: dict


def resolve(support: bool, states: dict, block_pending: bool) -> Resolution:
    """states: judge timeframe -> state, highest timeframe first."""
    name, side = ("SUPPORT", "below support") if support else ("RESISTANCE", "above resistance")
    brk = "BEARISH BREAKOUT" if support else "BULLISH BREAKOUT"
    broken = [tf for tf, s in states.items() if s == BREAKOUT]
    if broken:
        return Resolution(brk, False, f"{', '.join(broken)} accepted a breakout {side}", states)
    pend = [tf for tf, s in states.items() if s == PENDING]
    if pend:
        return Resolution(f"{name} HOLDING", not block_pending,
                          f"{', '.join(pend)} last closed {side} and has not closed back inside", states)
    for s, label in ((RECLAIMED, "RECLAIM CONFIRMED"), (FAILED, "FAILED BREAKOUT")):
        tfs = [tf for tf, x in states.items() if x == s]
        if tfs:
            return Resolution(label, True, f"{tfs[0]} closed back inside after trading {side}", states)
    return Resolution(f"{name} HOLDING", True, f"No higher timeframe has closed {side}", states)


CONFLICT = "CONFLICT — TRADE BLOCKED"
