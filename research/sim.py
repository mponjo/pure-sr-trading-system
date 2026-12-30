"""Trade simulator for the experiments. Same fill rules as the production backtester, each signal traded on its own."""
import numpy as np

try:
    from numba import njit
except ImportError:              # works without numba, only slower
    def njit(f):
        return f

OPEN, CLOSE, LIMIT = 0, 1, 2
FIXED, TRAIL = 0, 1


@njit
def simulate(o, h, l, c, sp, k0, buy, mode, limit, wait, sl_in, tp_in, rr, exit_mode, slip, lo_i, lo_p, hi_i, hi_p, buf, min_rr, base_tp):
    """Per setup: net R, exit bar, risk distance, entry spread, planned RR. NaN when no trade was taken.
    tp_in is a price, or NaN to use rr multiples of the risk. min_rr is checked against base_tp at the fill."""
    n, out = len(o), np.full((len(k0), 5), np.nan)
    for q in range(len(k0)):
        k, b, sl = int(k0[q]), buy[q], sl_in[q]
        if k >= n:
            continue
        if mode[q] == LIMIT:
            fill, e = np.nan, k
            while e < min(n, k + wait):
                if b:
                    if l[e] + sp[e] <= limit[q]:
                        fill = min(limit[q], o[e] + sp[e])
                        break
                    if h[e] >= base_tp[q]:       # target reached without us
                        break
                else:
                    if h[e] >= limit[q]:
                        fill = max(limit[q], o[e])
                        break
                    if l[e] + sp[e] <= base_tp[q]:
                        break
                e += 1
            if np.isnan(fill):
                continue
            k = e
        elif mode[q] == CLOSE:
            fill = c[k - 1] + sp[k] + slip if b else c[k - 1] - slip
        else:
            fill = o[k] + sp[k] + slip if b else o[k] - slip
        if not b:
            sl = sl + sp[k]
        risk = fill - sl if b else sl - fill
        if risk <= 0:
            continue
        plan = (base_tp[q] - fill if b else fill - base_tp[q]) / risk
        if min_rr > 0 and not plan >= min_rr:
            continue
        tp = tp_in[q] if not np.isnan(tp_in[q]) else (fill + rr * risk if b else fill - rr * risk)
        if (tp <= fill) if b else (tp >= fill):
            continue
        stop, left, got, m, ptr = sl, 1.0, 0.0, k, 0
        si, sprice = (lo_i, lo_p) if b else (hi_i, hi_p)
        if exit_mode == TRAIL:
            ptr = np.searchsorted(si, k)
        res = np.nan
        while m < n:
            s = 0.0 if b else sp[m]
            if left < 1.0:                       # runner: stop follows confirmed swings only
                while ptr < len(si) and si[ptr] < m:
                    x = sprice[ptr] - buf[q] if b else sprice[ptr] + buf[q] + sp[m]
                    if (x > stop) if b else (x < stop):
                        stop = x
                    ptr += 1
            if (l[m] <= stop) if b else (h[m] + s >= stop):
                op = o[m] + s
                px = stop if m == k else (min(stop, op) if b else max(stop, op))
                px = px - slip if b else px + slip
                res = got + left * ((px - fill) if b else (fill - px)) / risk
                break
            # In the candle that fills a resting order, its high or low may have come BEFORE the fill,
            # so a target there cannot be claimed. The stop still counts: the cautious choice.
            if left == 1.0 and not (mode[q] == LIMIT and m == k) and ((h[m] >= tp) if b else (l[m] + s <= tp)):
                if exit_mode == FIXED:
                    res = ((tp - fill) if b else (fill - tp)) / risk
                    break
                got, left = 0.5 * ((tp - fill) if b else (fill - tp)) / risk, 0.5
            m += 1
        if np.isnan(res):                        # still open at the end of data
            m = n - 1
            px = c[m] if b else c[m] + sp[m]
            res = got + left * ((px - fill) if b else (fill - px)) / risk
        out[q, 0], out[q, 1], out[q, 2], out[q, 3], out[q, 4] = res, m, risk, sp[k], plan
    return out
