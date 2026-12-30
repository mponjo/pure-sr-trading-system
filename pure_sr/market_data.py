"""Bar containers and the cached feed. Strategy code only ever sees completed bars."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from .configuration import TF_SECONDS, tf_close


@dataclass
class Bars:
    tf: str
    t: np.ndarray        # open time, epoch seconds, broker server clock
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    tick_volume: np.ndarray
    real_volume: np.ndarray
    spread: np.ndarray   # points

    def __len__(self):
        return len(self.t)

    @cached_property
    def close_t(self):
        return tf_close(self.t, self.tf)

    @cached_property
    def volume_kind(self) -> str:
        rv = self.real_volume
        return "real" if len(rv) and np.mean(rv > 0) > 0.9 else "tick"

    @property
    def volume(self):
        return self.real_volume if self.volume_kind == "real" else self.tick_volume

    def atr(self, period: int):
        """Simple-average true range using bars up to and including each bar."""
        cache = self.__dict__.setdefault("_atr", {})
        if period not in cache:
            cache[period] = _atr(self.h, self.l, self.c, period)
        return cache[period]

    def cut(self, a: int, b: int) -> "Bars":
        return Bars(self.tf, *(x[a:b] for x in (self.t, self.o, self.h, self.l, self.c,
                                                self.tick_volume, self.real_volume, self.spread)))

    def completed_by(self, when: int) -> "Bars":
        return self.cut(0, int(np.searchsorted(self.close_t, when, side="right")))


def _atr(h, l, c, n):
    out = np.full(len(h), np.nan)
    if len(h) <= n:
        return out
    tr = np.empty(len(h))
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum(h[1:], c[:-1]) - np.minimum(l[1:], c[:-1])
    # windowed mean (not a running cumsum) so values never depend on older history
    out[n - 1:] = np.lib.stride_tricks.sliding_window_view(tr, n).mean(axis=1)
    return out


def bars_from_rates(rates, tf: str) -> Bars:
    """From a MetaTrader 5 structured array."""
    f = lambda k: np.asarray(rates[k], dtype=float)
    return Bars(tf, np.asarray(rates["time"], dtype=np.int64), f("open"), f("high"), f("low"), f("close"),
                f("tick_volume"), f("real_volume"), f("spread"))


def resample(b: Bars, tf: str) -> Bars:
    """Build a higher timeframe from a lower one (tests and offline checks only)."""
    if tf == "MN1":
        key = b.t.astype("datetime64[s]").astype("datetime64[M]").astype("datetime64[s]").astype(np.int64)
    elif tf == "W1":
        key = (b.t - 259200) // 604800 * 604800 + 259200   # weeks open Sunday, as in MT5
    else:
        key = b.t // TF_SECONDS[tf] * TF_SECONDS[tf]
    i = np.flatnonzero(np.r_[True, np.diff(key) > 0])
    e = np.r_[i[1:], len(b)] - 1
    return Bars(tf, key[i], b.o[i], np.maximum.reduceat(b.h, i), np.minimum.reduceat(b.l, i), b.c[e],
                np.add.reduceat(b.tick_volume, i), np.add.reduceat(b.real_volume, i),
                np.maximum.reduceat(b.spread, i))


def drop_coarse_history(b: Bars, block: int = 40) -> Bars:
    """Remove old history that the broker stores at a coarser step than the timeframe claims.

    Some brokers return ONE bar per day for H1 and H4 before mid-2021. Such a bar is labelled
    00:00 and would be treated as complete at 01:00 although it already contains the whole day, which is
    look-ahead. Everything up to the last coarse stretch is discarded.
    """
    if b.tf in ("D1", "W1", "MN1") or len(b) < 2 * block:
        return b
    d = np.diff(b.t)
    n = len(d) // block * block
    med = np.median(d[len(d) - n:].reshape(-1, block), axis=1)      # aligned to the newest bar
    bad = np.flatnonzero(med > 1.5 * TF_SECONDS[b.tf])
    if not len(bad):
        return b
    return b.cut(len(d) - n + (int(bad[-1]) + 1) * block + 1, len(b))


def is_stale(judge: Bars, entry: Bars) -> bool:
    """True when the entry timeframe proves a higher-timeframe bar has closed that we do not have yet."""
    if not len(judge) or not len(entry):
        return True
    opened = int(judge.close_t[-1])
    due = int(tf_close([opened], judge.tf)[0])
    k = int(np.searchsorted(entry.t, opened))
    return entry.close_t[-1] >= due and k < len(entry) and entry.t[k] < due


class MarketData:
    """Caches completed bars per symbol/timeframe and refetches only when a new bar is due."""

    def __init__(self, connector, history_bars=1200):
        self.mt5, self.history_bars = connector, history_bars
        self._cache: dict = {}
        self._lock = threading.Lock()

    def clear(self):
        with self._lock:
            self._cache.clear()

    def drop(self, symbol: str, tf: str):
        with self._lock:
            self._cache.pop((symbol, tf), None)

    def completed(self, symbol: str, tf: str, server_now: int) -> Bars | None:
        key = (symbol, tf)
        with self._lock:
            hit = self._cache.get(key)
        if hit is not None:
            bars, checked = hit
            next_close = int(tf_close(bars.close_t[-1:], tf)[0]) if len(bars) else 0
            # Nothing new can exist yet, or we just looked and the market is shut.
            if server_now < next_close or server_now - checked < min(5, TF_SECONDS[tf] // 12):
                return bars
        rates = self.mt5.rates_latest(symbol, tf, self.history_bars + 1)
        if rates is None or len(rates) == 0:
            return hit[0] if hit else None
        bars = drop_coarse_history(bars_from_rates(rates, tf)).completed_by(server_now)
        if hit is not None and len(hit[0]) and len(bars) and hit[0].t[-1] == bars.t[-1]:
            bars = hit[0]      # unchanged: keep object identity so contexts are reused
        with self._lock:
            self._cache[key] = (bars, server_now)
        return bars
