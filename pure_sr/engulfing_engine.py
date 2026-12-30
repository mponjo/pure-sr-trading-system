"""Engulfing confirmation, always measured against the immediately preceding candle."""
from __future__ import annotations

import numpy as np


def engulf_mask(b, bullish: bool, mode: str, tol: np.ndarray | float) -> np.ndarray:
    """body: engulfs the previous real body. body_opposite: previous candle must also be the
    other colour. range: closes beyond the previous candle's whole range as well."""
    out = np.zeros(len(b), bool)
    if len(b) < 2:
        return out
    tol = np.nan_to_num(np.broadcast_to(tol, len(b))[1:])
    o, c, po, pc = b.o[1:], b.c[1:], b.o[:-1], b.c[:-1]
    ptop, pbot = np.maximum(po, pc), np.minimum(po, pc)
    if bullish:
        m = (c > o) & (o <= pbot + tol) & (c >= ptop)
    else:
        m = (c < o) & (o >= ptop - tol) & (c <= pbot)
    m &= np.abs(c - o) > ptop - pbot
    if mode == "body_opposite":
        m &= pc < po if bullish else pc > po
    elif mode == "range":
        m &= c > b.h[:-1] if bullish else c < b.l[:-1]
    out[1:] = m
    return out
