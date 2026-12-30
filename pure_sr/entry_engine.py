"""The entry engine. One code path serves live signals, the backtester and the chart.

evaluate(j, side) answers a single question using only data whose closing time is not
later than the close of entry candle j. Nothing here can place an order.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace

import numpy as np

from .conflict_resolution import BREAKOUT, CONFLICT, Resolution, resolve, track_level
from .configuration import StrategyParams, judge_timeframes
from .engulfing_engine import engulf_mask
from .liquidity_sweep import Sweep, classify
from .market_data import Bars
from .support_resistance import Zone, build_zones
from .swing_detection import find_swings
from .volume_engine import rvol, wick_mask

BUY, SELL = "BUY", "SELL"


@dataclass
class Signal:
    symbol: str
    side: str
    engine: str
    parent_tf: str
    entry_tf: str
    zone: Zone
    target: Zone
    bar: int                 # confirming candle index
    bar_time: int            # its open time
    time: int                # its close time: first moment the signal exists
    ref_price: float         # its close (bid)
    sl: float
    tp: float
    rejection_bar: int
    rejection_time: int
    rvol: float
    sweep: Sweep | None
    sweep_time: int | None
    resolution: Resolution

    @property
    def key(self) -> str:
        """Identity of the TRADE. Two parent timeframes confirming the same candle share it."""
        raw = f"{self.symbol}|{self.entry_tf}|{self.side}|{self.bar_time}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def rr(self, entry: float) -> float:
        risk = entry - self.sl if self.side == BUY else self.sl - entry
        reward = self.tp - entry if self.side == BUY else entry - self.tp
        return reward / risk if risk > 0 else -1.0


@dataclass
class Verdict:
    status: str              # signal | blocked | rejected | none
    reason: str = ""
    signal: Signal | None = None
    zone: Zone | None = None
    label: str = ""


class SetupContext:
    def __init__(self, symbol: str, parent: Bars, entry: Bars, middle: dict, params: StrategyParams,
                 point: float, _zones=None):
        self.symbol, self.parent, self.entry, self.point = symbol, parent, entry, point
        self.p = params
        want = judge_timeframes(parent.tf, entry.tf)
        self.judges = {tf: parent if tf == parent.tf else middle[tf] for tf in want
                       if tf == parent.tf or middle.get(tf) is not None and len(middle[tf])}
        self.missing_judges = [tf for tf in want if tf not in self.judges]
        self.zones, self.parent_swings = _zones or build_zones(parent, params)
        self._tracks: dict = {}
        z = self.zones
        self._za = np.array([x.available for x in z], dtype=np.int64)
        self._zd = np.array([min(x.expires, x.dead_at or x.expires) for x in z], dtype=np.int64)
        self._zb, self._zt = np.array([x.bottom for x in z]), np.array([x.top for x in z])
        self._zs = np.array([x.support for x in z], dtype=bool)
        self._prepare()

    def with_params(self, params: StrategyParams) -> "SetupContext":
        """Same market data with other entry rules; zones are reused when unaffected."""
        same = all(getattr(params, k) == getattr(self.p, k) for k in (
            "pivot_left", "pivot_right", "atr_period", "min_swing_atr", "zone_width_atr", "zone_max_age",
            "equal_level_atr", "major_swing_atr", "major_touches", "accept_closes", "accept_strong_atr",
            "accept_buffer_atr", "reclaim_closes", "reclaim_window"))
        out = SetupContext(self.symbol, self.parent, self.entry, self.judges, params, self.point,
                           (self.zones, self.parent_swings) if same else None)
        if same:
            out._tracks = self._tracks
        return out

    def _prepare(self):
        b, p = self.entry, self.p
        self.atr = b.atr(p.atr_period)
        self.rvol = rvol(b.volume, p.rvol_lookback)
        args = (p.wick_mode, p.wick_body_ratio, p.wick_range_ratio, p.close_location, self.point)
        self.wick = {BUY: wick_mask(b.o, b.h, b.l, b.c, True, *args), SELL: wick_mask(b.o, b.h, b.l, b.c, False, *args)}
        with np.errstate(invalid="ignore"):
            self.high_volume = self.rvol >= p.rvol_threshold
        tol = p.engulf_tolerance_atr * self.atr
        self.engulf = {s: engulf_mask(b, s == BUY, p.engulf_mode, tol) for s in (BUY, SELL)}
        sw = find_swings(b, p.pivot_left, p.pivot_right, p.atr_period, 0.0)
        self._es = {}
        for s, kind in ((BUY, "low"), (SELL, "high")):
            k = [x for x in sw if x.kind == kind]
            self._es[s] = (np.array([x.confirm_index for x in k], dtype=int), np.array([x.price for x in k]))
        self.entry_swings = sw

    def rejection(self, side: str, engine: str) -> np.ndarray:
        return self.wick[side] if engine == "B" else self.wick[side] & self.high_volume

    # ---- zone queries ---------------------------------------------------------------
    def zones_at(self, when: int, support: bool | None = None) -> np.ndarray:
        m = (self._za <= when) & (when < self._zd)
        return np.flatnonzero(m if support is None else m & (self._zs == support))

    def resolution(self, z: Zone, when: int) -> Resolution:
        states = {}
        for tf, bars in self.judges.items():
            if tf == self.parent.tf:
                tr = z.parent_track
            else:
                key = (z.id, tf)
                tr = self._tracks.get(key)
                if tr is None:
                    end = min(int(bars.close_t[-1]), z.expires, z.dead_at or z.expires)
                    tr = self._tracks[key] = track_level(bars, z.edge, z.support, z.available, end, self.p)
            states[tf] = tr.at(when)
        r = resolve(z.support, states, self.p.block_on_pending)
        if self.missing_judges:
            return Resolution(r.label, False, f"No {', '.join(self.missing_judges)} history to check for a breakout", states)
        return r

    # ---- decisions ------------------------------------------------------------------
    def candidates(self, engine: str) -> list[tuple[int, str]]:
        out = []
        for side in (BUY, SELL):
            rej = self.rejection(side, engine)
            if engine == "C":
                idx = np.flatnonzero(rej)
            else:
                near = np.zeros(len(rej), bool)
                for k in range(1, self.p.max_bars_to_engulf + 1):
                    near[k:] |= rej[:-k]
                idx = np.flatnonzero(self.engulf[side] & near)
            out += [(int(j), side) for j in idx]
        return sorted(out)

    def _touched(self, i: int, side: str) -> list[Zone]:
        """Valid zones candle i overlaps, known before candle i opened. Best first."""
        b, t0 = self.entry, int(self.entry.t[i])
        idx = self.zones_at(int(b.close_t[i]), side == BUY)
        idx = idx[(self._za[idx] <= t0) & (b.l[i] <= self._zt[idx]) & (b.h[i] >= self._zb[idx])]
        return sorted((self.zones[k] for k in idx), key=lambda z: (-z.touch_count(t0), -z.available))

    def sweep_for(self, z: Zone, side: str, i: int, j: int) -> Sweep | None:
        """Latest sweep of the zone edge, or of an entry-timeframe swing inside the zone."""
        b, p, a = self.entry, self.p, max(0, i - self.p.sweep_lookback)
        ci, px = self._es[side]
        n = np.searchsorted(ci, a, "left")          # confirmed before the window opens
        inside = px[max(0, n - 200):n]
        inside = inside[(inside >= z.bottom) & (inside <= z.top)]
        strong = p.accept_strong_atr * (self.atr[a] if self.atr[a] > 0 else np.inf)
        found = []
        for level in {z.edge, *inside.tolist()}:
            found += [s for s in classify(b, level, side == BUY, a, j, p.accept_closes, strong)
                      if s.is_sweep and b.t[s.start] >= z.available]
        if not found:
            return None
        pick = min if side == BUY else max
        deepest = pick(s.extreme for s in found)
        return max((s for s in found if s.extreme == deepest), key=lambda s: s.end)

    def target_for(self, side: str, price: float, when: int) -> tuple[Zone | None, str]:
        idx = self.zones_at(when, side == SELL)
        idx = idx[self._zt[idx] > price] if side == BUY else idx[self._zb[idx] < price]
        ok = [self.zones[k] for k in idx if self.zones[k].parent_track.at(when) != BREAKOUT]
        name = "Resistance" if side == BUY else "Support"
        if not ok:
            return None, f"No valid opposing {name} zone to use as the target"
        z = min(ok, key=lambda z: z.bottom) if side == BUY else max(ok, key=lambda z: z.top)
        if (side == BUY and z.bottom <= price) or (side == SELL and z.top >= price):
            return None, f"Price is already inside the opposing {name} zone"
        return z, ""

    def evaluate(self, j: int, side: str, engine: str | None = None) -> Verdict:
        engine = engine or self.p.engine
        b, p, buy = self.entry, self.p, side == BUY
        rej = self.rejection(side, engine)
        if engine == "C":
            pairs = [j] if rej[j] else []
        else:
            if not self.engulf[side][j]:
                return Verdict("none")
            pairs = [i for i in range(j - 1, max(-1, j - 1 - p.max_bars_to_engulf), -1) if rej[i]]
        when = int(b.close_t[j])
        first: Verdict | None = None
        for i in pairs:
            later = b.c[i + 1:j + 1]
            if len(later) and (later.min() < b.l[i] if buy else later.max() > b.h[i]):
                first = first or Verdict("rejected", "A candle closed beyond the rejection candle before confirmation")
                continue
            for z in self._touched(i, side):
                if not z.alive(when):
                    continue
                v = self._judge(i, j, side, engine, z, when)
                if v.status == "signal":
                    return v
                if first is None or (first.status == "rejected" and v.status == "blocked"):
                    first = v
        return first or Verdict("none")

    def _judge(self, i, j, side, engine, z: Zone, when) -> Verdict:
        b, p, buy, c = self.entry, self.p, side == BUY, float(self.entry.c[j])
        level = (z.bottom if p.reclaim_mode == "inside" else z.top) if buy else (z.top if p.reclaim_mode == "inside" else z.bottom)
        if (c < level) if buy else (c > level):
            return Verdict("rejected", f"Close did not reclaim the {z.kind} zone", zone=z)
        if p.session_filter:
            hour, s, e = when // 3600 % 24, p.session_start, p.session_end % 24
            if not (s <= hour < e if s < e else hour >= s or hour < e):
                return Verdict("rejected", "Outside the selected trading session", zone=z)
        r = self.resolution(z, when)
        if not r.allowed:
            return Verdict("blocked", r.reason, zone=z, label=CONFLICT)
        sweep = self.sweep_for(z, side, i, j)
        if engine == "D" and sweep is None:
            return Verdict("rejected", "No liquidity sweep before the confirmation", zone=z)
        atr = float(self.atr[j]) if self.atr[j] > 0 else 0.0
        if buy:
            sl = min(float(b.l[i:j + 1].min()), sweep.extreme if sweep else np.inf) - p.sl_buffer_atr * atr
        else:
            sl = max(float(b.h[i:j + 1].max()), sweep.extreme if sweep else -np.inf) + p.sl_buffer_atr * atr
        if p.sl_mode == "structure":        # never inside the zone: the level itself must fail first
            sl = min(sl, z.bottom - p.sl_buffer_atr * atr) if buy else max(sl, z.top + p.sl_buffer_atr * atr)
        target, why = self.target_for(side, c, when)
        if target is None:
            return Verdict("rejected", why, zone=z)
        tp = target.bottom - p.tp_buffer_atr * atr if buy else target.top + p.tp_buffer_atr * atr
        sig = Signal(self.symbol, side, engine, self.parent.tf, b.tf, z, target, j, int(b.t[j]), when, c,
                     float(sl), float(tp), i, int(b.t[i]), float(self.rvol[i]),
                     sweep.as_reversal() if sweep else None, int(b.t[sweep.start]) if sweep else None, r)
        rr = sig.rr(c)
        if rr < p.min_rr:
            return Verdict("rejected", f"Reward-to-risk {rr:.2f} is below the {p.min_rr:g} minimum", sig, z)
        return Verdict("signal", "", sig, z)


def with_engine(p: StrategyParams, engine: str) -> StrategyParams:
    return replace(p, engine=engine)
