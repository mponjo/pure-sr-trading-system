import numpy as np

from pure_sr.market_data import Bars, resample


def bars(rows, tf="M15", vol=None, t0=1_699_999_200 // 900 * 900, spread=0):
    """rows: (open, high, low, close)"""
    from pure_sr.configuration import TF_SECONDS
    a = np.array(rows, float)
    n = len(a)
    v = np.full(n, 100.0) if vol is None else np.array(vol, float)
    return Bars(tf, t0 + np.arange(n, dtype=np.int64) * TF_SECONDS[tf], a[:, 0], a[:, 1], a[:, 2], a[:, 3], v, np.zeros(n), np.full(n, float(spread)))


def random_market(n=20000, seed=3, tf="M5"):
    rng = np.random.default_rng(seed)
    c = 2000 + np.cumsum(rng.normal(0, 1, n) * (1 + .5 * np.sin(np.arange(n) / 50)))
    o = np.r_[2000, c[:-1]]
    h, l = np.maximum(o, c) + rng.exponential(.7, n), np.minimum(o, c) - rng.exponential(.7, n)
    r = lambda x: np.round(x, 1)
    b = bars(np.c_[r(o), r(h), r(l), r(c)], tf, rng.gamma(2, 100, n), t0=1_600_000_000 // 86400 * 86400, spread=100)
    return {tf: b, **{t: resample(b, t) for t in ("M15", "H1", "H4", "D1") if t != tf}}
