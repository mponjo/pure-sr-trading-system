"""Shared machinery: load setups, run a variant, clustered statistics."""
import numpy as np

from pure_sr.backtesting_engine import segment_bounds
from pure_sr.configuration import COMBOS
from pure_sr.research import Research
from pure_sr.swing_detection import find_swings
from research.data import SYMBOLS, load, window
from research.setups import COLS
from research.sim import CLOSE, FIXED, LIMIT, OPEN, TRAIL, simulate

C = {k: i for i, k in enumerate(COLS)}
NAMES = ["/".join(c) for c in COMBOS]
ENTRY = np.array([c[1] for c in COMBOS])
PARENT = np.array([c[0] for c in COMBOS])
TFS = ["M1", "M5", "M15", "H1", "H4", "D1"]
WEEK = 604800


class Lab:
    def __init__(self, rows, loader=load, spread=None, splits=True):
        """rows: setups array. Every row gets a split: 0 development, 1 validation, 2 sealed test."""
        self.r, self.feeds = rows, {}
        self.combo = rows[:, C["combo"]].astype(int)
        self.etf = np.array([TFS.index(x) for x in ENTRY])[self.combo]
        self.sym = rows[:, C["sym"]].astype(int)
        self.split = np.zeros(len(rows), int)
        for s in np.unique(self.sym):
            bars, spec, end = loader(SYMBOLS[s])
            for e in np.unique(self.etf[self.sym == s]):
                b = bars[TFS[e]]
                sp = np.maximum(b.spread, spread[SYMBOLS[s]] if spread else 0)
                if not spread:
                    first, last = window(bars, TFS[e], end)
                    a = int(np.searchsorted(b.t, first))
                    z = segment_bounds(first, last, .6, .2)
                    sp = np.maximum(sp, Research.typical_spread(b.cut(a, len(b)), spec))
                    if splits:
                        m = (self.sym == s) & (self.etf == e)
                        w = rows[m, C["when"]]
                        self.split[m] = np.where(w < z["development"][1], 0, np.where(w < z["validation"][1], 1, 2))
                sw = find_swings(b, 3, 3, 14, 0.0)
                lows, highs = ([(x.confirm_index, x.price) for x in sw if x.kind == k] for k in ("low", "high"))
                f = lambda v: (np.array([x[0] for x in v], np.int64), np.array([x[1] for x in v], float))
                self.feeds[s, e] = (b, sp * spec.point, spec.point, *f(lows), *f(highs))

    def run(self, idx, entry="open", sl="base", buf=.10, tp="zone", rr=2.0, min_rr=1.5, costs=True, wait=6, retrace=.5):
        """R results for the setups in idx (NaN = not taken), plus details."""
        r, out = self.r[idx], np.full((len(idx), 5), np.nan)
        buy, atr = r[:, C["buy"]] > 0, r[:, C["atr"]]
        ext = lambda *a: np.where(buy, np.fmin.reduce(a), np.fmax.reduce(a))
        g = lambda k: r[:, C[k]]
        level = {"base": ext(g("rej"), g("conf"), g("sweep")), "rejection": g("rej"),
                 "sweep": ext(np.where(np.isnan(g("sweep")), g("conf"), g("sweep")), g("conf")),
                 "structure": ext(g("rej"), g("conf"), g("sweep"), g("edge"))}[sl]
        stop = level + np.where(buy, -1, 1) * buf * atr
        zone_tp = g("target")
        target = zone_tp if tp == "zone" else np.full(len(r), np.nan)
        for (s, e), (b, sp, pt, li, lp, hi, hp) in self.feeds.items():
            m = (self.sym[idx] == s) & (self.etf[idx] == e)
            if not m.any():
                continue
            k = np.searchsorted(b.t, r[m, C["t"]].astype(np.int64)) + 1
            j = k - 1
            limit = b.c[j] - retrace * (b.c[j] - b.o[j])
            if costs:
                limit = np.where(buy[m], limit + sp[j], limit)     # order rests at the bid level in both directions
            x = simulate(b.o, b.h, b.l, b.c, sp if costs else np.zeros_like(sp), k, buy[m],
                         np.full(m.sum(), {"open": OPEN, "close": CLOSE, "retrace": LIMIT}[entry]), limit, wait, stop[m], target[m], rr,
                         TRAIL if tp == "trail" else FIXED, 2 * pt if costs else 0.0, li, lp, hi, hp, buf * atr[m],
                         float(min_rr), np.where(np.isnan(zone_tp[m]), np.where(buy[m], 1e18, -1e18), zone_tp[m]))
            out[m] = x
        return out

    def dedupe(self, idx):
        """One row per symbol, entry timeframe, candle and side: the highest parent timeframe wins."""
        r = self.r[idx]
        order = np.lexsort((self.combo[idx], r[:, C["buy"]], r[:, C["t"]], self.etf[idx], self.sym[idx]))
        key = np.c_[self.sym[idx], self.etf[idx], r[:, C["t"]], r[:, C["buy"]]][order]
        keep = np.r_[True, (np.diff(key, axis=0) != 0).any(axis=1)]
        return idx[np.sort(order[keep])]


def clustered(x, when, reps=2000, seed=1):
    """Mean and 95% interval, resampling whole calendar weeks because trades in a week are related."""
    ok = ~np.isnan(x)
    x, w = x[ok], (when[ok] // WEEK).astype(np.int64)
    if len(x) < 2:
        return dict(n=len(x), mean=np.nan, lo=np.nan, hi=np.nan, p=1.0, se=np.nan)
    _, i = np.unique(w, return_inverse=True)
    s, c = np.bincount(i, x), np.bincount(i).astype(float)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(s), (reps, len(s)))
    m = s[pick].sum(1) / c[pick].sum(1)
    return dict(n=len(x), mean=float(x.mean()), lo=float(np.quantile(m, .025)), hi=float(np.quantile(m, .975)),
                p=float(max((m <= 0).mean(), 1 / reps)), se=float(m.std()))
