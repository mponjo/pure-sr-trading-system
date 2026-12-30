"""Independent re-implementation of the strategy, written as slow, literal loops straight from the
written rules. It shares NO strategy code with pure_sr, so agreement is evidence the fast engine is right."""
import datetime as dt

SEC = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800}
ORDER = ["M1", "M5", "M15", "H1", "H4", "D1", "W1", "MN1"]


def close_time(t, tf):
    if tf != "MN1":
        return t + SEC[tf]
    d = dt.datetime.fromtimestamp(t, dt.timezone.utc)
    return int(dt.datetime(d.year + d.month // 12, d.month % 12 + 1, 1, tzinfo=dt.timezone.utc).timestamp())


class Series:
    def __init__(self, b):
        self.tf = b.tf
        self.t, self.o, self.h, self.l, self.c = ([x.item() for x in a] for a in (b.t, b.o, b.h, b.l, b.c))
        self.v = [x.item() for x in b.volume]
        self.ct = [close_time(t, b.tf) for t in self.t]
        self.n = len(self.t)
        self._atr = {}

    def atr(self, i, period=14):
        if i < period:            # needs a full window (the first bar has no previous close)
            return None if i < period - 1 else self._calc(i, period)
        return self._calc(i, period)

    def _calc(self, i, period):
        if i not in self._atr:
            s = 0.0
            for k in range(i - period + 1, i + 1):
                hi, lo = self.h[k], self.l[k]
                if k > 0:
                    hi, lo = max(hi, self.c[k - 1]), min(lo, self.c[k - 1])
                s += hi - lo
            self._atr[i] = s / period
        return self._atr[i] if self.n > period else None


def states(s, edge, sup, born, stop_at):
    """(time, state) after every close from birth on, one bar at a time."""
    out, state, bad, good = [], "HOLDING", 0, 0
    for i in range(s.n):
        if s.ct[i] <= born:
            continue
        if s.ct[i] > stop_at:
            break
        a = s.atr(i) or 0.0
        gap = edge - s.c[i] if sup else s.c[i] - edge
        if gap > .05 * a:
            bad, good = bad + 1, 0
            if state != "BREAKOUT":
                state = "BREAKOUT" if bad >= 2 or (a > 0 and gap >= .5 * a) else "PENDING"
        else:
            bad, good = 0, good + 1
            state = {"PENDING": "FAILED", "BREAKOUT": "RECLAIMED"}.get(state, state)
        out.append((s.ct[i], state))
    return out


def zones_of(s):
    pivots = []
    for i in range(3, s.n - 3):
        a = s.atr(i + 3)
        if not a:
            continue
        for sup in (True, False):
            x = s.l if sup else s.h
            y = s.h if sup else s.l
            sign = -1 if sup else 1
            if all(sign * x[i] > sign * x[k] for k in range(i - 3, i)) and all(sign * x[i] >= sign * x[k] for k in range(i + 1, i + 4)):
                left = max(abs(y[k] - x[i]) if sign * (x[i] - y[k]) > 0 else -abs(y[k] - x[i]) for k in range(i - 3, i))
                right = max(abs(y[k] - x[i]) if sign * (x[i] - y[k]) > 0 else -abs(y[k] - x[i]) for k in range(i + 1, i + 4))
                if min(left, right) / a >= 1.0:
                    pivots.append((i + 3, i, "low" if sup else "high", x[i], a))
    pivots.sort(key=lambda p: (p[0], p[1], 0 if p[2] == "high" else 1))
    zones = []
    for conf, i, kind, price, a in pivots:
        now, sup = s.ct[conf], kind == "low"
        inside = [z for z in zones if z["sup"] == sup and z["born"] <= now < z["die"] and z["bot"] <= price <= z["top"]]
        if inside:
            inside[-1]["touch"].append(now)
            continue
        bot, top = (price, price + .35 * a) if sup else (price - .35 * a, price)
        die = s.ct[conf + 300] if conf + 300 < s.n else 1 << 60
        st = states(s, price, sup, now, min(die, s.ct[-1]))
        for k, (tm, x) in enumerate(st):               # dead once a breakout lasts 10 more parent bars
            if x == "BREAKOUT" and (k == 0 or st[k - 1][1] != "BREAKOUT"):
                j = s.ct.index(tm)
                if j + 10 < s.n and all(y == "BREAKOUT" for t2, y in st[k:] if t2 <= s.ct[j + 10]):
                    die = min(die, s.ct[j + 10])
                    break
        zones.append(dict(sup=sup, bot=bot, top=top, born=now, die=die, touch=[now], edge=price, st={s.tf: st}))
    return zones


def state_at(z, s, when):
    if s.tf not in z["st"]:
        z["st"][s.tf] = states(s, z["edge"], z["sup"], z["born"], min(s.ct[-1], z["die"]))
    cur = "HOLDING"
    for t, x in z["st"][s.tf]:
        if t > when:
            break
        cur = x
    return cur


def signals(bars, parent, entry, j0, point):
    """Engine A signals on entry bars j0.. : {(j, side): (sl, tp, rejection bar)}"""
    pa, e = Series(bars[parent]), Series(bars[entry])
    judges = [pa] + [Series(bars[tf]) for tf in ORDER[ORDER.index(entry) + 1:ORDER.index(parent)]]
    zones, out = zones_of(pa), {}
    pivots = {True: [], False: []}
    for i in range(3, e.n - 3):
        if e.atr(i + 3):
            if all(e.l[i] < e.l[k] for k in range(i - 3, i)) and all(e.l[i] <= e.l[k] for k in range(i + 1, i + 4)) and \
                    min(max(e.h[i - 3:i]) - e.l[i], max(e.h[i + 1:i + 4]) - e.l[i]) >= 0:
                pivots[True].append((i + 3, e.l[i]))
            if all(e.h[i] > e.h[k] for k in range(i - 3, i)) and all(e.h[i] >= e.h[k] for k in range(i + 1, i + 4)) and \
                    min(e.h[i] - min(e.l[i - 3:i]), e.h[i] - min(e.l[i + 1:i + 4])) >= 0:
                pivots[False].append((i + 3, e.h[i]))

    def rejection(i, buy):
        if i < 20:
            return False
        avg = sum(e.v[i - 20:i]) / 20
        rng, body = e.h[i] - e.l[i], max(abs(e.c[i] - e.o[i]), point)
        if avg <= 0 or e.v[i] / avg < 1.5 or rng <= 0:
            return False
        wick = min(e.o[i], e.c[i]) - e.l[i] if buy else e.h[i] - max(e.o[i], e.c[i])
        loc = (e.c[i] - e.l[i]) / rng if buy else (e.h[i] - e.c[i]) / rng
        return wick > 0 and wick >= body - 1e-12 and loc >= .5

    for j in range(max(j0, 25), e.n):
        top, bot = max(e.o[j - 1], e.c[j - 1]), min(e.o[j - 1], e.c[j - 1])
        if abs(e.c[j] - e.o[j]) <= top - bot:
            continue
        for buy in (True, False):
            if not ((e.c[j] > e.o[j] and e.o[j] <= bot and e.c[j] >= top) if buy else (e.c[j] < e.o[j] and e.o[j] >= top and e.c[j] <= bot)):
                continue
            now, done = e.ct[j], False
            for i in (j - 1, j - 2, j - 3):
                if done or not rejection(i, buy):
                    continue
                if any(e.c[k] < e.l[i] if buy else e.c[k] > e.h[i] for k in range(i + 1, j + 1)):
                    continue
                near = [z for z in zones if z["sup"] == buy and z["born"] <= e.t[i] and e.ct[i] < z["die"] and now < z["die"]
                        and e.l[i] <= z["top"] and e.h[i] >= z["bot"]]
                near.sort(key=lambda z: (-sum(t <= e.t[i] for t in z["touch"]), -z["born"]))
                for z in near:
                    if (e.c[j] < z["bot"]) if buy else (e.c[j] > z["top"]):
                        continue
                    if any(state_at(z, s, now) in ("BREAKOUT", "PENDING") for s in judges):
                        continue
                    a0 = max(0, i - 10)
                    known = [p for c, p in pivots[buy] if c < a0][-200:]
                    ext = []
                    for lv in {z["edge"], *[p for p in known if z["bot"] <= p <= z["top"]]}:
                        ext += [x for st, x in sweeps(e, lv, buy, a0, j) if e.t[st] >= z["born"]]
                    lows = e.l[i:j + 1] if buy else e.h[i:j + 1]
                    a = e.atr(j) or 0
                    sl = min([min(lows)] + ext) - .1 * a if buy else max([max(lows)] + ext) + .1 * a
                    opp = [w for w in zones if w["sup"] != buy and w["born"] <= now < w["die"]
                           and (w["top"] > e.c[j] if buy else w["bot"] < e.c[j]) and state_at(w, pa, now) != "BREAKOUT"]
                    if not opp:
                        continue
                    tp = min(w["bot"] for w in opp) if buy else max(w["top"] for w in opp)
                    if tp <= e.c[j] if buy else tp >= e.c[j]:
                        continue
                    if abs(tp - e.c[j]) / abs(e.c[j] - sl) < 1.5:
                        continue
                    out[j, "BUY" if buy else "SELL"] = (sl, tp, i)
                    done = True
                    break
    return out, e


def sweeps(e, lv, below, a, z):
    """(start bar, extreme) of each move beyond lv that came back before being accepted."""
    out, k = [], a
    strong = .5 * e.atr(a) if e.atr(a) else 1e99
    while k <= z:
        beyond = e.l[k] < lv if below else e.h[k] > lv
        prev = e.c[k - 1] if k else e.o[0]
        if not beyond or (prev < lv if below else prev > lv):
            k += 1
            continue
        start, ext, closes = k, e.l[k] if below else e.h[k], 0
        while k <= z:
            ext = min(ext, e.l[k]) if below else max(ext, e.h[k])
            g = lv - e.c[k] if below else e.c[k] - lv
            k += 1
            if g > 0:
                closes += 1
                if closes >= 2 or g >= strong:
                    break
            else:
                out.append((start, ext))
                break
    return out


def exit_of(e, spread, k, buy, fill, sl, tp, slip):
    """Walk forward one bar at a time. Stop first when both are touched."""
    for m in range(k, e.n):
        sp = 0 if buy else spread[m]
        hit_sl = e.l[m] <= sl if buy else e.h[m] + sp >= sl
        hit_tp = e.h[m] >= tp if buy else e.l[m] + sp <= tp
        if hit_sl:
            op = e.o[m] + sp
            px = (min(sl, op) if buy else max(sl, op)) if m > k else sl
            return m, px - slip if buy else px + slip
        if hit_tp:
            return m, tp
    return None, None
