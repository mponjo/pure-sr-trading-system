from dataclasses import replace

import numpy as np
import pytest

from pure_sr.backtesting_engine import Costs, _exit, _tick_order, run, segment_bounds
from pure_sr.configuration import StrategyParams
from pure_sr.entry_engine import SetupContext
from pure_sr.performance_analytics import adjusted_p, analyse, verdict
from pure_sr.risk_manager import SymbolSpec, position_size

from .helpers import bars, random_market

SPEC = SymbolSpec("T", 1, .1, .1, 1, 1, 10, .01, 100, .01)
P = replace(StrategyParams(), min_rr=1.0)


@pytest.fixture(scope="module")
def ctx():
    m = random_market()
    return SetupContext("T", m["H1"], m["M5"], m, P, .1)


def go(ctx, costs=Costs(), engine="A", **k):
    return run(ctx, SPEC, engine, 0, int(ctx.entry.close_t[-1]), 1e5, 1, costs, **k)


def test_entries_fill_at_the_next_open_with_costs(ctx):
    b, res = ctx.entry, go(ctx, Costs(5, 2))
    assert len(res["trades"]) > 5
    for t in res["trades"]:
        k = int(np.searchsorted(b.t, t.entry_time))
        assert t.entry_time >= t.signal_time and b.t[k - 1] == t.bar_time
        spread, slip = 100 * .1, .2                      # recorded spread is above the 5-point floor
        assert t.entry == pytest.approx(b.o[k] + spread + slip if t.side == "BUY" else b.o[k] - slip)
        assert t.exit_time > t.entry_time


def test_losses_never_exceed_plan_except_slippage_and_gaps(ctx):
    for t in go(ctx)["trades"]:
        assert t.risk_money <= 1e5 * 3 * .01
        assert t.r >= -1.5 and t.r <= t.planned_rr + 1e-6


def test_one_position_at_a_time_and_no_duplicates(ctx):
    tr = go(ctx, engine="C")["trades"]
    assert all(b.entry_time >= a.exit_time - 300 for a, b in zip(tr, tr[1:]))
    assert len({t.bar_time for t in tr}) == len(tr)


def test_costs_are_charged(ctx):
    free, dear = (go(ctx, Costs(0, 0, c))["trades"] for c in (0, 50))
    assert sum(t.commission for t in free) == 0 < sum(t.commission for t in dear)
    assert sum(t.r for t in dear) < sum(t.r for t in free)


def test_stop_wins_when_order_inside_a_candle_is_unknown():
    b = bars([(10, 12, 8, 10)])
    assert _exit(b, 0, True, 9, 11, np.zeros(1)) == (0, True, True)
    assert _tick_order((np.array([10, 11.2, 8]), np.array([10, 11.2, 8])), True, 9, 11) == "TP"
    assert _tick_order((np.array([10, 8, 11.2]), np.array([10, 8, 11.2])), True, 9, 11) == "SL"
    assert _tick_order(None, True, 9, 11) is None


def test_refuses_data_beyond_the_segment(ctx):
    with pytest.raises(ValueError, match="leakage"):
        run(ctx, SPEC, "A", 0, int(ctx.entry.close_t[-1]) - 1, 1e5, 1, Costs())


def test_segments_are_chronological():
    s = segment_bounds(0, 1000, .6, .2)
    assert s == {"development": (0, 600), "validation": (600, 800), "test": (800, 1000)}


def test_statistics_by_hand(ctx):
    base = go(ctx)["trades"][:4]
    ts = [replace(t, pnl=p, r=p / 100, exit_time=i) for i, (t, p) in enumerate(zip(base, (200, -100, -100, 300)))]
    a = analyse(ts, 1000)
    assert (a["trades"], a["wins"], a["losses"], a["win_rate"]) == (4, 2, 2, 50)
    assert a["net"] == 300 and a["profit_factor"] == 2.5 and a["avg_r"] == .75
    assert a["max_drawdown"] == 200 and a["max_drawdown_pct"] == pytest.approx(200 / 1200 * 100)
    assert a["max_consecutive_losses"] == 2 and a["verdict"]["level"] == "none"


def test_no_edge_claimed_without_evidence():
    assert verdict(50, .1, .5)["level"] == "inconclusive"
    assert verdict(500, -.1, .5)["level"] == "inconclusive"
    assert verdict(500, .1, .5)["level"] == "positive"
    assert adjusted_p(.01, 20) == .2


def test_position_size_uses_tick_value_and_rounds_down():
    gold = SymbolSpec("XAUUSDm", 3, .001, .001, .1, .1, 100, .01, 200, .01)
    s = position_size(gold, 10_000, 1, 2000, 1993, 2014)
    assert s.lots == .14 and s.risk_money == pytest.approx(98) and s.reward_money == pytest.approx(196)
    small = position_size(gold, 100, 1, 2000, 1993)
    assert not small.ok and "7.00" in small.reason           # never rounds up to the minimum lot
    jpy = SymbolSpec("USDJPYm", 3, .001, .001, .65, .65, 1e5, .01, 200, .01)
    assert position_size(jpy, 10_000, 1, 150, 149.8).lots == .76


def test_daily_bars_mislabelled_as_hourly_are_removed():
    """The broker returns one bar per day for H1 before mid-2021. Keeping them would be look-ahead."""
    from pure_sr.market_data import Bars, drop_coarse_history
    day = np.arange(300) * 86400
    hour = 300 * 86400 + np.arange(2000) * 3600
    t = np.r_[day, hour].astype(np.int64)
    x = np.ones(len(t))
    b = Bars("H1", t, x, x, x, x, x, x, x)
    clean = drop_coarse_history(b)
    assert clean.t[0] >= hour[0] and len(clean) > 1950
    assert (np.diff(clean.t) == 3600).all()
    assert len(drop_coarse_history(clean)) == len(clean)            # good history is untouched
    weekend = np.concatenate([w * 604800 + np.arange(120) * 3600 for w in range(20)]).astype(np.int64)
    y = np.ones(len(weekend))
    assert len(drop_coarse_history(Bars("H1", weekend, y, y, y, y, y, y, y))) == len(weekend)


def test_backtest_applies_the_live_spread_limit(ctx):
    every, few = go(ctx)["trades"], go(ctx, Costs(max_spread_fraction=.5))
    assert few["skipped"]["Spread too expensive for this stop"] > 0
    for t in few["trades"]:
        assert t.spread_cost / t.risk_money <= .5 + 1e-6 or t.side == "SELL"     # sells report the exit spread
    assert len(few["trades"]) < len(every)


def test_fixed_money_risk_caps_the_loss_at_the_stop():
    gold = SymbolSpec("XAUUSDm", 3, .001, .001, .1, .1, 100, .01, 200, .01)
    s = position_size(gold, 980, 1, 2000, 1997, risk_money=10)
    assert s.lots == .03 and s.risk_money == pytest.approx(9)          # 0.04 lots would lose 12
    assert not position_size(gold, 980, 1, 2000, 1985, risk_money=10).ok   # 0.01 lots would lose 15


def test_swap_modes():
    eur = SymbolSpec("EURUSDm", 5, 1e-5, 1e-5, 1, 1, 1e5, .01, 200, .01, swap_long=-7, swap_short=2, swap_mode=1)
    assert eur.swap_money(True, .5, 1.1, 3) == pytest.approx(-10.5) and eur.swap_money(False, .5, 1.1, 3) == pytest.approx(3)
    assert replace(eur, swap_mode=5, swap_long=-3.6).swap_money(True, 1, 1.0, 1) == pytest.approx(-10)
    assert replace(eur, swap_mode=0).swap_money(True, 1, 1, 5) == 0 and replace(eur, swap_mode=3).swap_money(True, 1, 1, 5) is None


def test_swap_is_charged_in_the_backtest(ctx):
    paid = run(ctx, replace(SPEC, swap_long=-50, swap_short=-50, swap_mode=4), "A", 0, int(ctx.entry.close_t[-1]), 1e5, 1, Costs())["trades"]
    held = [t for t in paid if t.exit_time // 86400 > t.entry_time // 86400]
    assert held and all(t.swap < 0 for t in held)
