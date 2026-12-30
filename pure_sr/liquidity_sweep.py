"""Liquidity sweeps: what happened after price traded beyond a level?

SWEEP_RECLAIM      wick beyond the level, same candle closes back inside
FAILED_BREAKOUT    closed beyond, but returned before the breakout was accepted
BREAKOUT_PENDING   closed beyond, not yet accepted and not yet back
BREAKOUT_ACCEPTED  enough closes beyond: a genuine breakout, not a sweep
SWEEP_REVERSAL     a sweep or failed breakout that an engulfing candle then confirmed
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

SWEEP_RECLAIM, FAILED_BREAKOUT = "SWEEP_RECLAIM", "FAILED_BREAKOUT"
BREAKOUT_PENDING, BREAKOUT_ACCEPTED = "BREAKOUT_PENDING", "BREAKOUT_ACCEPTED"
SWEEP_REVERSAL = "SWEEP_REVERSAL"


@dataclass(frozen=True)
class Sweep:
    kind: str
    level: float
    start: int      # first bar beyond the level
    end: int        # bar that resolved it
    extreme: float

    @property
    def is_sweep(self):
        return self.kind in (SWEEP_RECLAIM, FAILED_BREAKOUT, SWEEP_REVERSAL)

    def as_reversal(self):
        return replace(self, kind=SWEEP_REVERSAL)


def classify(b, level: float, below: bool, a: int, z: int, accept_closes: int,
             strong: float = np.inf) -> list[Sweep]:
    """All episodes beyond `level` in bars a..z inclusive. `strong` is a price distance."""
    out, start, ext, closes = [], None, 0.0, 0
    for k in range(max(a, 0), z + 1):
        far = b.l[k] if below else b.h[k]
        pierced = far < level if below else far > level
        gap = level - b.c[k] if below else b.c[k] - level
        if start is None:
            if not pierced:
                continue
            before = b.c[k - 1] if k else b.o[0]
            if before < level if below else before > level:      # price already lived beyond the level: nothing swept
                continue
            start, ext, closes = k, far, 0
        ext = min(ext, far) if below else max(ext, far)
        if gap > 0:
            closes += 1
            if closes >= accept_closes or gap >= strong:
                out.append(Sweep(BREAKOUT_ACCEPTED, level, start, k, float(ext)))
                start = None
        else:
            out.append(Sweep(FAILED_BREAKOUT if closes else SWEEP_RECLAIM, level, start, k, float(ext)))
            start = None
    if start is not None:
        out.append(Sweep(BREAKOUT_PENDING, level, start, z, float(ext)))
    return out
