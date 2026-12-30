"""Performance statistics. Nothing is reported that was not computed from actual trades."""
from __future__ import annotations

import math

import numpy as np

SESSIONS = (("Asia", 0, 7), ("London", 7, 13), ("New York", 13, 21), ("Late", 21, 24))
MIN_SAMPLE = 100


def session_of(t: int) -> str:
    h = t // 3600 % 24
    return next(n for n, a, b in SESSIONS if a <= h < b)


def _streak(flags):
    best = run = 0
    for f in flags:
        run = run + 1 if f else 0
        best = max(best, run)
    return best


def group(trades) -> dict:
    r, p = np.array([t.r for t in trades]), np.array([t.pnl for t in trades])
    gl = -p[p < 0].sum()
    return {"trades": len(trades), "win_rate": float((p > 0).mean() * 100) if len(p) else None,
            "net": float(p.sum()), "avg_r": float(r.mean()) if len(r) else None,
            "profit_factor": float(p[p > 0].sum() / gl) if gl > 0 else None}


def expectancy_ci(r: np.ndarray, n: int = 4000, seed: int = 7, when=None) -> tuple[float, float, float]:
    """95% bootstrap interval of mean R, and the share of resamples at or below zero.
    With `when`, whole calendar weeks are resampled, because trades in the same week are not independent."""
    rng = np.random.default_rng(seed)
    if when is not None:
        _, i = np.unique(np.asarray(when, dtype=np.int64) // 604800, return_inverse=True)
        if i.max() >= 9:
            s, c = np.bincount(i, r), np.bincount(i).astype(float)
            k = [rng.integers(0, len(s), (500, len(s))) for _ in range(n // 500)]
            means = np.concatenate([s[x].sum(axis=1) / c[x].sum(axis=1) for x in k])
            return float(np.quantile(means, .025)), float(np.quantile(means, .975)), float((means <= 0).mean())
    means = np.concatenate([r[rng.integers(0, len(r), (500, len(r)))].mean(axis=1) for _ in range(n // 500)])
    return float(np.quantile(means, .025)), float(np.quantile(means, .975)), float((means <= 0).mean())


def verdict(n: int, lo, hi) -> dict:
    if n < 30:
        return {"level": "none", "text": f"Only {n} trades. Far too few to judge."}
    if lo > 0 and n >= MIN_SAMPLE:
        return {"level": "positive", "text": f"Expectancy is above zero at 95% confidence over {n} trades in this "
                "period. Past data only; confirm it out of sample."}
    if hi < 0:
        return {"level": "negative", "text": f"Expectancy is below zero at 95% confidence over {n} trades. "
                "This setup lost money after costs."}
    return {"level": "inconclusive", "text": f"Inconclusive over {n} trades: the 95% range of average R "
            f"({lo:+.2f} to {hi:+.2f}) {'includes zero' if lo <= 0 else 'is positive but the sample is under 100'}."}


def analyse(trades, initial: float) -> dict:
    trades = sorted(trades, key=lambda t: t.exit_time)
    p, r = np.array([t.pnl for t in trades]), np.array([t.r for t in trades])
    out = {"initial_balance": initial, **group(trades)}
    if not trades:
        return out | {"verdict": verdict(0, 0, 0), "curve": []}
    eq = initial + np.cumsum(p)
    peak = np.maximum.accumulate(np.r_[initial, eq])[1:]
    dd = peak - eq
    lo, hi, tail = expectancy_ci(r, when=[t.signal_time for t in trades])
    wins = p > 0
    cost = float(np.mean([(t.spread_cost + t.slippage_cost + t.commission - t.swap) / t.risk_money for t in trades]))
    aw, al = (float(r[wins].mean()) if wins.any() else 0.0), (float(-r[p < 0].mean()) if (p < 0).any() else 0.0)
    out |= {
        "wins": int(wins.sum()), "losses": int((p < 0).sum()), "breakeven": int((p == 0).sum()),
        "gross_profit": float(p[wins].sum()), "gross_loss": float(-p[p < 0].sum()),
        "avg_win_r": aw, "avg_loss_r": -al, "median_win_r": float(np.median(r[wins])) if wins.any() else None,
        "best_r": float(r.max()), "worst_r": float(r.min()), "net_r": float(r.sum()),
        "breakeven_win_rate": 100 * al / (aw + al) if aw + al > 0 else None, "cost_r": cost, "before_cost_r": float(r.mean()) + cost,
        "final_balance": float(eq[-1]), "return_pct": float((eq[-1] / initial - 1) * 100),
        "expectancy_money": float(p.mean()), "ci_low": lo, "ci_high": hi, "p_value": max(tail, 1 / 4000),
        "max_drawdown": float(dd.max()), "max_drawdown_pct": float((dd / peak).max() * 100),
        "max_consecutive_wins": _streak(wins), "max_consecutive_losses": _streak(p < 0),
        "avg_duration_hours": float(np.mean([t.exit_time - t.entry_time for t in trades]) / 3600),
        "spread_cost": sum(t.spread_cost for t in trades), "commission_cost": sum(t.commission for t in trades), "swap_total": sum(t.swap for t in trades),
        "slippage_cost": sum(t.slippage_cost for t in trades),
        "ambiguous_tick": sum(t.ambiguous == "tick" for t in trades),
        "ambiguous_assumed": sum(t.ambiguous == "assumed SL" for t in trades),
        "forced_exit": sum(t.exit_reason == "END" for t in trades),
        "by_side": {s: group([t for t in trades if t.side == s]) for s in ("BUY", "SELL")},
        "by_session": {s[0]: group([t for t in trades if session_of(t.entry_time) == s[0]]) for s in SESSIONS},
        "by_combo": {c: group([t for t in trades if f"{t.parent_tf}/{t.entry_tf}" == c])
                     for c in sorted({f"{t.parent_tf}/{t.entry_tf}" for t in trades})},
        "verdict": verdict(len(trades), lo, hi),
        "curve": [{"t": t.exit_time, "equity": float(e), "drawdown": -float(d / k * 100)}
                  for t, e, d, k in zip(trades, eq, dd, peak)],
    }
    return out


def adjusted_p(p: float, tried: int) -> float:
    """Bonferroni: the more variants tried, the stronger the evidence must be."""
    return min(1.0, p * max(tried, 1))


def finite(x):
    """JSON-safe copy (NaN and infinity become null)."""
    if isinstance(x, dict):
        return {str(k): finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [finite(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    return None if isinstance(x, float) and not math.isfinite(x) else x
