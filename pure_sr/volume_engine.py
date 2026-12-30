"""Relative volume and rejection wicks, from completed candles only."""
from __future__ import annotations

import numpy as np


def rvol(volume: np.ndarray, lookback: int) -> np.ndarray:
    """volume[i] / mean(volume[i-lookback:i]). The current candle is not in its own average."""
    out = np.full(len(volume), np.nan)
    if len(volume) > lookback:
        m = np.lib.stride_tricks.sliding_window_view(volume, lookback).mean(axis=1)[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            out[lookback:] = np.where(m > 0, volume[lookback:] / m, np.nan)
    return out


def wick_mask(o, h, l, c, bullish: bool, mode: str, body_ratio: float, range_ratio: float,
              close_location: float, point: float) -> np.ndarray:
    rng, body = h - l, np.maximum(np.abs(c - o), point)   # a doji body counts as one point
    wick = np.minimum(o, c) - l if bullish else h - np.maximum(o, c)
    safe = np.where(rng > 0, rng, np.inf)
    loc = (c - l) / safe if bullish else (h - c) / safe
    big = wick >= body_ratio * body - 1e-12 if mode == "wick_body" else wick >= range_ratio * rng - 1e-12
    return (rng > 0) & (wick > 0) & big & (loc >= close_location)
