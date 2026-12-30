"""Support and resistance zones built from confirmed swings, in chronological order.

A zone's price range is fixed when it is created and never redrawn. Later swings that
land inside it add touches (each with its own timestamp), so any question about the
past can be answered with only what was known then.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field

import numpy as np

from .conflict_resolution import BREAKOUT, Track, track_level
from .swing_detection import Swing, find_swings


@dataclass
class Zone:
    id: str
    support: bool
    bottom: float
    top: float
    tf: str
    swing: Swing
    available: int
    expires: int
    touches: list = field(default_factory=list)     # availability times
    equal: list = field(default_factory=list)       # times an equal high/low was confirmed
    major_at: int | None = None
    dead_at: int | None = None                      # parent breakout never reclaimed
    parent_track: Track | None = None

    @property
    def edge(self):
        """Outer edge: the swing extreme itself. Trading beyond it is a sweep or a breakout."""
        return self.bottom if self.support else self.top

    @property
    def kind(self):
        return "Support" if self.support else "Resistance"

    def alive(self, when: int) -> bool:
        return self.available <= when < self.expires and (self.dead_at is None or when < self.dead_at)

    def touch_count(self, when: int) -> int:
        return bisect_right(self.touches, when)

    def describe(self, when: int) -> dict:
        n = self.touch_count(when)
        major = self.major_at is not None and self.major_at <= when
        return {"id": self.id, "kind": self.kind, "tf": self.tf, "bottom": self.bottom, "top": self.top,
                "from": self.available, "swing_time": self.swing.time, "touches": n, "major": major,
                "equal": bool(self.equal) and self.equal[0] <= when, "multi_touch": n >= 2}


FOREVER = 2 ** 62


def _bar_time(ct, i: int) -> int:
    """Close of parent bar i, or "not yet" when it lies beyond the data we have."""
    return int(ct[i]) if i < len(ct) else FOREVER


def _death(track: Track, ct, window: int):
    """First moment a parent-accepted breakout has gone unreclaimed for `window` parent bars."""
    for i, s in enumerate(track.states):
        if s == BREAKOUT:
            limit = _bar_time(ct, int(np.searchsorted(ct, track.times[i])) + window)
            nxt = track.times[i + 1] if i + 1 < len(track.times) else FOREVER
            if limit < FOREVER and nxt > limit:
                return limit
    return None


def build_zones(parent, p) -> tuple[list[Zone], list[Swing]]:
    swings = find_swings(parent, p.pivot_left, p.pivot_right, p.atr_period, p.min_swing_atr)
    if not len(parent):
        return [], swings
    ct = parent.close_t
    end = int(ct[-1])
    zones: list[Zone] = []
    live: list[Zone] = []
    for s in swings:
        now, sup = s.available, s.kind == "low"
        live = [z for z in live if z.alive(now)]
        width = p.zone_width_atr * s.atr
        home = next((z for z in reversed(live) if z.support == sup and z.bottom <= s.price <= z.top), None)
        eq = next((z for z in reversed(live) if z.support == sup
                   and abs(z.swing.price - s.price) <= p.equal_level_atr * s.atr), None)
        if eq is not None:
            eq.equal.append(now)
        if home is None:
            bot, top = (s.price, s.price + width) if sup else (s.price - width, s.price)
            home = Zone(f"{parent.tf}-{'S' if sup else 'R'}-{s.time}", sup, bot, top, parent.tf, s, now,
                        _bar_time(ct, s.confirm_index + p.zone_max_age))
            if eq is not None:
                home.equal.append(now)
            home.parent_track = track_level(parent, home.edge, sup, now, min(home.expires, end), p)
            home.dead_at = _death(home.parent_track, ct, p.reclaim_window)
            zones.append(home)
            live.append(home)
        home.touches.append(now)
        if home.major_at is None and (s.prominence >= p.major_swing_atr or len(home.touches) >= p.major_touches):
            home.major_at = now
    return zones, swings
