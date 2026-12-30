"""Confirmed swing highs and lows.

A swing at bar i exists only from the close of bar i+right. Every Swing carries
that moment as `available`; no consumer may use a swing before it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .market_data import Bars


@dataclass(frozen=True)
class Swing:
    kind: str          # "high" | "low"
    index: int
    time: int          # open time of the pivot bar
    price: float
    available: int     # epoch second at which confirmation completes
    confirm_index: int
    prominence: float  # in ATR
    atr: float         # ATR at confirmation


def pivot_mask(x: np.ndarray, left: int, right: int, high: bool) -> np.ndarray:
    """Strictly beyond the left bars, at least equal to the right bars (first of equals wins)."""
    n, out = len(x), np.zeros(len(x), bool)
    if n < left + right + 1:
        return out
    v = x if high else -x
    win = np.lib.stride_tricks.sliding_window_view(v, left + right + 1)
    mid = win[:, left]
    out[left:n - right] = (mid > win[:, :left].max(axis=1)) & (mid >= win[:, left + 1:].max(axis=1))
    return out


def find_swings(b: Bars, left: int, right: int, atr_period: int, min_atr: float) -> list[Swing]:
    atr, out = b.atr(atr_period), []
    for high in (True, False):
        x, y = (b.h, b.l) if high else (b.l, b.h)
        for i in np.flatnonzero(pivot_mask(x, left, right, high)):
            j = int(i) + right
            a = atr[j]
            if not a > 0:
                continue
            ls, rs = y[i - left:i], y[i + 1:j + 1]
            prom = min(x[i] - ls.min(), x[i] - rs.min()) if high else min(ls.max() - x[i], rs.max() - x[i])
            if prom / a < min_atr:
                continue
            out.append(Swing("high" if high else "low", int(i), int(b.t[i]), float(x[i]),
                             int(b.close_t[j]), j, float(prom / a), float(a)))
    out.sort(key=lambda s: (s.confirm_index, s.index, s.kind))
    return out
