from dataclasses import replace

import numpy as np
import pytest

from pure_sr.configuration import StrategyParams, judge_timeframes
from pure_sr.conflict_resolution import BREAKOUT, FAILED, HOLDING, PENDING, RECLAIMED, resolve, track_level
from pure_sr.engulfing_engine import engulf_mask
from pure_sr.entry_engine import BUY, SELL, SetupContext
from pure_sr.liquidity_sweep import BREAKOUT_ACCEPTED, BREAKOUT_PENDING, FAILED_BREAKOUT, SWEEP_RECLAIM, classify
from pure_sr.live_monitor import proximity
from pure_sr.support_resistance import build_zones
from pure_sr.swing_detection import find_swings, pivot_mask
from pure_sr.volume_engine import rvol, wick_mask

from .helpers import bars, random_market

P = StrategyParams()


# ---- swings -------------------------------------------------------------------------------
def test_pivot_needs_both_sides_and_first_equal_wins():
    x = np.array([1, 2, 3, 5, 5, 3, 2, 1.0])
    assert np.flatnonzero(pivot_mask(x, 2, 2, True)).tolist() == [3]
    assert not pivot_mask(np.array([1, 2, 3, 4, 5.0]), 2, 2, True).any()


def test_swing_is_available_only_after_confirmation_closes():
    b = random_market(3000)["M15"]
    for s in find_swings(b, 3, 3, 14, 1.0):
        assert s.available == b.close_t[s.index + 3]


# ---- zones --------------------------------------------------------------------------------
def test_zone_width_is_atr_normalised_and_anchored_on_the_swing():
    zones, _ = build_zones(random_market()["H1"], P)
    assert zones
    for z in zones:
        assert z.top - z.bottom == pytest.approx(P.zone_width_atr * z.swing.atr)
        assert z.edge == z.swing.price and z.touches[0] == z.available


def test_zones_never_repaint():
    full = random_market()["H1"]
    a, _ = build_zones(full, P)
    for n in (300, 700, 1100):
        cut = full.cut(0, n)
        when = int(cut.close_t[-1])
        b, _ = build_zones(cut, P)
        assert [z.describe(when) for z in a if z.alive(when)] == [z.describe(when) for z in b if z.alive(when)]


# ---- volume and wicks -----------------------------------------------------------------------
def test_rvol_excludes_the_current_candle():
    v = np.r_[np.full(20, 100.0), 300.0, 100.0]
    r = rvol(v, 20)
    assert np.isnan(r[19]) and r[20] == 3.0 and r[21] == pytest.approx(100 / 110)


def test_wick_definitions():
    f = lambda row, bull, mode="wick_body", br=1.0, rr=.4: bool(wick_mask(*(np.array([x], float) for x in row), bull, mode, br, rr, .5, .01)[0])
    hammer = (10, 10.6, 8, 10.5)
    assert f(hammer, True) and not f(hammer, False)
    assert f((10, 12, 9.4, 9.5), False)
    assert not f((10, 11, 9.9, 11), True)                      # no real wick
    assert not f((10, 14, 9, 9.9), True)                       # closes in the lower half
    assert f((10, 10.6, 8, 10.5), True, "wick_range") and not f((10, 11.0, 9.5, 10.9), True, "wick_range")


# ---- engulfing ------------------------------------------------------------------------------
def test_engulfing_definitions():
    b = bars([(10, 10.5, 8.5, 9), (9, 10.4, 8.9, 10.2), (10.2, 10.3, 9, 9.5), (9.6, 10.45, 9.4, 10.4)])
    assert engulf_mask(b, True, "body", 0).tolist() == [False, True, False, False]        # last opens inside the body
    assert engulf_mask(b, True, "body", 0.2).tolist() == [False, True, False, True]
    assert engulf_mask(b, True, "range", 0).tolist() == [False] * 4                        # 10.2 is below 10.5, 10.4 opens inside
    s = bars([(9, 10.5, 8.9, 10), (10, 10.2, 8, 8.5)])
    assert engulf_mask(s, False, "body_opposite", 0).tolist() == [False, True]


# ---- sweeps ---------------------------------------------------------------------------------
def _low(closes_lows):
    return bars([(c, max(c, 101), l, c) for c, l in closes_lows])


def test_sweep_kinds():
    k = lambda seq, n=2: [s.kind for s in classify(_low(seq), 100, True, 0, len(seq) - 1, n)]
    assert k([(101, 100.5), (100.5, 99)]) == [SWEEP_RECLAIM]
    assert k([(101, 100.5), (99.5, 99), (100.5, 99.2)]) == [FAILED_BREAKOUT]
    assert k([(101, 100.5), (99.5, 99), (99.4, 99)]) == [BREAKOUT_ACCEPTED]
    assert k([(101, 100.5), (99.5, 99)]) == [BREAKOUT_PENDING]
    assert k([(99, 98), (100.5, 98.5)]) == []                  # price already lived below


# ---- conflict resolution -----------------------------------------------------------------------
def _track(closes, **kw):
    pad = [(105, 106, 104, 105)] * 20
    b = bars(pad + [(c, c + 1, c - 1, c) for c in closes])
    return track_level(b, 100, True, int(b.close_t[19]), int(b.close_t[-1]), replace(P, accept_strong_atr=5, **kw)), b


def test_breakout_state_machine():
    t, b = _track([101, 99, 101, 99, 98.5, 101])
    assert t.states == [PENDING, FAILED, PENDING, BREAKOUT, RECLAIMED]
    assert t.at(int(b.close_t[20])) == HOLDING and t.at(int(b.close_t[24])) == BREAKOUT
    assert _track([101, 99], accept_closes=1)[0].states == [BREAKOUT]


def test_higher_timeframe_breakout_blocks_even_when_entry_timeframe_is_bullish():
    r = resolve(True, {"H4": HOLDING, "M15": BREAKOUT, "M5": HOLDING}, True)
    assert not r.allowed and r.label == "BEARISH BREAKOUT" and "M15" in r.reason
    assert not resolve(True, {"H4": PENDING}, True).allowed and resolve(True, {"H4": PENDING}, False).allowed
    assert resolve(False, {"H4": BREAKOUT}, True).label == "BULLISH BREAKOUT"
    assert resolve(True, {"H4": RECLAIMED}, True).label == "RECLAIM CONFIRMED"
    assert judge_timeframes("H4", "M5") == ["H4", "H1", "M15"]


# ---- full entry engine ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def market():
    return random_market()


@pytest.mark.parametrize("engine", "ABCD")
def test_signals_follow_every_rule(market, engine):
    p = replace(P, engine=engine, min_rr=1.0)
    ctx, n = SetupContext("T", market["H1"], market["M5"], market, p, .1), 0
    b = ctx.entry
    for j, side in ctx.candidates(engine):
        v = ctx.evaluate(j, side)
        if v.status != "signal":
            continue
        s, i, buy = v.signal, v.signal.rejection_bar, side == BUY
        n += 1
        assert (i == j) if engine == "C" else (i < j <= i + p.max_bars_to_engulf)     # always two separate candles
        if engine != "B":
            assert s.rvol >= p.rvol_threshold
        assert s.zone.support == buy and s.target.support != buy
        assert s.zone.available <= b.t[i] and b.l[i] <= s.zone.top and b.h[i] >= s.zone.bottom
        assert s.resolution.allowed and s.rr(s.ref_price) >= 1.0
        if engine == "D":
            assert s.sweep is not None
        ext = min(b.l[i:j + 1].min(), s.sweep.extreme if s.sweep else 9e9) if buy else max(b.h[i:j + 1].max(), s.sweep.extreme if s.sweep else 0)
        assert s.sl < ext if buy else s.sl > ext
        assert s.tp == (s.target.bottom if buy else s.target.top)
    assert n > 5


def test_no_lookahead_every_decision_is_identical_without_the_future(market):
    """The strongest check: delete everything after a candle and ask again."""
    p = replace(P, min_rr=1.0)
    full = SetupContext("T", market["H1"], market["M5"], market, p, .1)
    cands = [c for c in full.candidates("A") if c[0] > 4000]
    interesting = [c for c in cands if full.evaluate(*c).status != "none"]
    for j, side in interesting[:: max(1, len(interesting) // 60)]:
        when = int(full.entry.close_t[j])
        cut = {k: b.completed_by(when) for k, b in market.items()}
        past = SetupContext("T", cut["H1"], cut["M5"], cut, p, .1)
        a, b = full.evaluate(j, side), past.evaluate(len(cut["M5"]) - 1, side)
        assert (a.status, a.reason) == (b.status, b.reason)
        if a.signal:
            assert (a.signal.sl, a.signal.tp, a.signal.key, a.signal.zone.id) == (b.signal.sl, b.signal.tp, b.signal.key, b.signal.zone.id)


def test_proximity_matches_the_specification():
    assert proximity(4305, 4295, 4300, 10) == (5, 50.0)
    assert proximity(4298, 4295, 4300, 10) == (0, 100.0)
    assert proximity(4400, 4295, 4300, 10)[1] == 0


def test_structure_stop_is_never_inside_the_zone(market):
    p = replace(P, sl_mode="structure", min_rr=0.5)
    ctx, n = SetupContext("T", market["H1"], market["M5"], market, p, .1), 0
    for j, side in ctx.candidates("A"):
        v = ctx.evaluate(j, side)
        if v.signal and v.status == "signal":
            n += 1
            assert v.signal.sl < v.signal.zone.bottom if side == BUY else v.signal.sl > v.signal.zone.top
    assert n > 5
