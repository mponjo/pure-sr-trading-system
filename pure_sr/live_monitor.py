"""Continuous scanner. Keeps running whether or not live trading is enabled."""
from __future__ import annotations

import logging
import threading
import time

from . import alerts as A
from .configuration import TF_SECONDS, judge_timeframes, parse_combo
from .conflict_resolution import CONFLICT
from .entry_engine import BUY, SELL, SetupContext
from .market_data import MarketData, is_stale
from .risk_manager import position_size

log = logging.getLogger("pure_sr")
# status -> (steps completed out of 5, alert stage)
STATUS = {"No setup": (0, 0), "Waiting for zone": (1, A.APPROACH), "Zone reached": (2, A.REACHED),
          "Volume rejection detected": (3, A.REJECTION), "Waiting for engulfing": (3, A.REJECTION),
          "Setup invalidated": (0, 0), "Trade blocked": (0, 0),
          "Confirmation completed": (4, A.CONFIRMED), "Entry available": (5, A.CONFIRMED)}


def proximity(price: float, bottom: float, top: float, radius: float) -> tuple[float, float]:
    """(distance to zone, proximity %). Closeness only; it says nothing about winning."""
    d = max(price - top, bottom - price, 0.0)
    return d, max(0.0, min(100.0, 100.0 * (1 - d / radius))) if radius > 0 else (100.0 if d == 0 else 0.0)


def assess(ctx: SetupContext, side: str, bid: float, ask: float, radius: float, now: int, risk) -> dict | None:
    """State of the best BUY or SELL opportunity for one symbol and timeframe pair."""
    b, p, j, buy = ctx.entry, ctx.p, len(ctx.entry) - 1, side == BUY
    if j < 0:
        return None
    when, eng = int(b.close_t[j]), p.engine
    out = {"side": side, "status": "No setup", "note": "", "signal": None, "volume": None, "label": "", "zone": None}
    if ctx.rvol[j] == ctx.rvol[j]:
        out["volume"] = {"rvol": float(ctx.rvol[j]), "high": bool(ctx.high_volume[j])}
    zone = None
    v = ctx.evaluate(j, side)
    if v.status == "signal":
        s, zone = v.signal, v.zone
        entry = ask if buy else bid
        sl = s.sl if buy else s.sl + (ask - bid)
        r = entry - sl if buy else sl - entry
        rr = ((s.tp - entry) if buy else (entry - s.tp)) / r if r > 0 else -1
        drift = (bid - s.ref_price) * (1 if buy else -1)
        why = ("the entry window has passed" if now - s.time > max(risk.max_signal_age_sec, TF_SECONDS[b.tf] * .25) else
               "price passed the stop" if r <= 0 else
               f"reward-to-risk is now {rr:.2f}" if rr < p.min_rr else
               "price has moved away from the entry" if drift > risk.max_entry_drift_r * r else "")
        out |= {"status": "Confirmation completed" if why else "Entry available", "signal": s, "entry": entry,
                "sl": sl, "tp": s.tp, "rr": rr, "note": f"Confirmed, but {why}" if why else s.resolution.reason}
    elif v.status == "blocked":
        zone = v.zone
        out |= {"status": "Trade blocked", "label": CONFLICT, "note": v.reason}
    else:
        if v.status == "rejected" and v.zone is not None:
            zone = v.zone
            out |= {"status": "Setup invalidated", "note": v.reason}
        elif eng != "C":
            rej = ctx.rejection(side, eng)
            for i in range(j, max(-1, j - p.max_bars_to_engulf), -1):
                hit = [z for z in ctx._touched(i, side) if z.alive(when)] if rej[i] else []
                if not hit:
                    continue
                zone, later = hit[0], b.c[i + 1:j + 1]
                if len(later) and (later.min() < b.l[i] if buy else later.max() > b.h[i]):
                    out |= {"status": "Setup invalidated", "note": "A candle closed beyond the rejection candle"}
                else:
                    left = p.max_bars_to_engulf - (j - i)
                    out |= {"status": "Volume rejection detected" if i == j else "Waiting for engulfing",
                            "note": f"Rejection at {ctx.rvol[i]:.1f}x volume. {left} candle{'s' * (left != 1)} left to engulf"}
                break
    if zone is None:
        idx = ctx.zones_at(when, buy)
        zs = sorted((ctx.zones[k] for k in idx), key=lambda z: (proximity(bid, z.bottom, z.top, radius)[0], -z.available))[:4]
        if not zs:
            return out
        zone = next((z for z in zs if ctx.resolution(z, when).allowed and proximity(bid, z.bottom, z.top, radius)[1] > 0), zs[0])
    dist, prox = proximity(bid, zone.bottom, zone.top, radius)
    res = ctx.resolution(zone, when)
    if out["status"] == "No setup" and prox > 0:
        if not res.allowed:
            out |= {"note": res.reason}
        elif prox >= 100:
            out |= {"status": "Zone reached", "note": "Waiting for a volume rejection candle"}
        else:
            out |= {"status": "Waiting for zone", "note": f"Price is approaching {zone.tf} {zone.kind.lower()}"}
    out |= {"zone": zone.describe(when), "distance": dist, "proximity": prox, "label": out["label"] or res.label,
            "judges": res.by_tf}
    return out


class LiveMonitor(threading.Thread):
    def __init__(self, mt5, config, storage, alerts, execution):
        super().__init__(daemon=True, name="monitor")
        self.mt5, self.cfg, self.db, self.alerts, self.exec = mt5, config, storage, alerts, execution
        self.data = MarketData(mt5, config.monitor.history_bars)
        self._halt, self._wake = threading.Event(), threading.Event()
        self._ctx: dict = {}
        self.lock = threading.Lock()
        self.rows, self.quotes, self.names, self.errors = [], {}, {}, {}
        self.account = self.positions = self.pl = None
        self.server_now, self.cycle_ms, self.last_cycle = 0, 0, 0.0
        self._was = None

    def reconfigure(self):
        """Settings changed: drop derived state, and never keep live trading running."""
        self.exec.stop("Settings changed")
        self.data.history_bars = self.cfg.monitor.history_bars
        self.data.clear()
        with self.lock:
            self._ctx, self.names, self.errors = {}, {}, {}
        self._wake.set()

    def halt(self):
        self._halt.set()
        self._wake.set()

    def run(self):
        while not self._halt.is_set():
            t0 = time.monotonic()
            try:
                self.cycle()
            except Exception as e:
                log.exception("Monitor cycle failed")
                self.errors["Scanner"] = str(e)
                self.exec.stop(f"Scanner error: {e}")
            self.cycle_ms, self.last_cycle = int((time.monotonic() - t0) * 1000), time.time()
            self._wake.wait(max(0.2, self.cfg.monitor.poll_seconds - (time.monotonic() - t0)))
            self._wake.clear()

    def cycle(self):
        ok = self.mt5.ensure()
        if ok != self._was:
            self.alerts.system("Connected to MetaTrader 5" if ok else f"MT5 disconnected: {self.mt5.message}",
                               "system" if ok else "error")
            self._was = ok
        self.exec.watch(ok)
        if not ok:
            with self.lock:
                self.rows, self.quotes, self.account, self.positions = [], {}, None, None
            return
        cfg, errors, quotes = self.cfg, {}, {}
        for base in cfg.symbols:
            if base not in self.names:
                self.names[base] = self.mt5.resolve(base)
            if self.names[base] is None:
                errors[base] = "Not offered by this broker"
                continue
            t = self.mt5.tick(self.names[base])
            if t is None:
                errors[base] = "No price yet"
            else:
                quotes[base] = t
        if quotes:
            self.server_now = max(self.server_now, max(int(t.time) for t in quotes.values()))
        self.account = self.mt5.account()
        rows = []
        for base, tick in quotes.items():
            try:
                rows += self._scan(base, self.names[base], tick)
            except Exception as e:
                log.exception("Scan failed for %s", base)
                errors[base] = str(e)
        positions, pl = self.exec.open_positions(), self.exec.profit_loss(self.server_now) if self.server_now else None
        rows.sort(key=lambda r: (-r["steps"], -(r["proximity"] or 0), r["symbol"]))
        with self.lock:
            self.rows, self.quotes, self.errors = rows, {b: (t.bid, t.ask) for b, t in quotes.items()}, errors
            self.positions, self.pl = positions, pl

    def context(self, base, name, parent, entry) -> SetupContext | None:
        need = [parent, entry, *judge_timeframes(parent, entry)]
        bars = {tf: self.data.completed(name, tf, self.server_now) for tf in dict.fromkeys(need)}
        if any(b is None or len(b) < 30 for tf, b in bars.items() if tf in (parent, entry)):
            return None
        late = [tf for tf, b in bars.items() if tf != entry and b is not None and is_stale(b, bars[entry])]
        if late:                       # wait one cycle rather than judge a signal with old closes
            for tf in late:
                self.data.drop(name, tf)
            old = self._ctx.get((base, parent, entry))
            return old[1] if old else None
        # Every timeframe must describe the same moment: nothing newer than the entry close.
        key, old = (base, parent, entry), self._ctx.get((base, parent, entry))
        stamp = tuple(int(b.t[-1]) if b is not None and len(b) else 0 for b in bars.values())
        if old and old[0] == stamp:
            return old[1]
        zones = (old[1].zones, old[1].parent_swings) if old and old[1].parent is bars[parent] else None
        ctx = SetupContext(base, bars[parent], bars[entry], bars, self.cfg.strategy, self.mt5.spec(name).point, zones)
        self._ctx[key] = (stamp, ctx)
        return ctx

    def _scan(self, base, name, tick):
        rows, cfg, spec = [], self.cfg, None
        for combo in cfg.combos:
            parent, entry = parse_combo(combo)
            ctx = self.context(base, name, parent, entry)
            row = {"symbol": base, "name": name, "combo": combo, "parent": parent, "entry_tf": entry, "bid": tick.bid,
                   "ask": tick.ask, "steps": 0, "proximity": None, "status": "Not enough history", "side": "", "note": ""}
            if ctx is None:
                rows.append(row | {"digits": self.mt5.spec(name).digits})
                continue
            spec = spec or self.mt5.spec(name)
            atr = ctx.parent.atr(cfg.strategy.atr_period)[-1]
            radius = float(cfg.monitor.approach_override.get(base) or cfg.monitor.approach_atr * atr)
            found = [x for x in (assess(ctx, s, tick.bid, tick.ask, radius, self.server_now, cfg.risk) for s in (BUY, SELL)) if x]
            found.sort(key=lambda x: (STATUS[x["status"]][0], x["status"] == "Trade blocked", x.get("proximity") or 0), reverse=True)
            for x in found:
                self._announce(base, name, combo, x, spec)
            best = found[0]
            sig = best.pop("signal")
            row |= best | {"digits": spec.digits, "steps": STATUS[best["status"]][0], "radius": radius,
                           "volume_kind": ctx.entry.volume_kind, "proximity": best.get("proximity")}
            if sig is not None:
                row |= self._money(spec, best)
            rows.append(row)
        return rows

    def _money(self, spec, x):
        eq = self.account["equity"] if self.account else 0
        z = position_size(spec, eq, self.cfg.risk.risk_percent, x["entry"], x["sl"], x["tp"],
                          risk_money=self.cfg.risk.risk_money)
        return {"lots": z.lots, "risk_money": z.risk_money, "reward_money": z.reward_money, "size_note": z.reason,
                "risk_points": abs(x["entry"] - x["sl"]) / spec.point, "reward_points": abs(x["tp"] - x["entry"]) / spec.point}

    def _announce(self, base, name, combo, x, spec):
        stage, z = STATUS[x["status"]][1], x["zone"]
        if stage == A.APPROACH and x["proximity"] < 50:
            stage = 0
        if z is None:
            return
        key, d = (base, combo, x["side"]), spec.digits
        zone = f"{z['tf']} {z['kind'].lower()} {z['bottom']:.{d}f} to {z['top']:.{d}f}"
        text = {0: "", 1: f"Approaching {zone} ({x['proximity']:.0f}% proximity)", 2: f"Reached {zone}",
                3: f"Volume rejection at {zone}. Waiting for engulfing",
                4: f"{x['side']} confirmed on {combo.split('/')[1]} at {zone}"}[stage]
        # A blocked or invalidated setup keeps its stage, so recovering does not repeat old alerts.
        if x["status"] not in ("Trade blocked", "Setup invalidated"):
            self.alerts.setup(key, z["id"], stage, base, f"{text} [{combo}]")
        s = x["signal"]
        if s is None:
            return
        sid = f"{s.key}-{s.parent_tf}"
        fresh = self.db.save_signal(sid, {
            "id": sid, "symbol": base, "side": s.side, "combo": combo, "engine": s.engine, "time": s.time,
            "entry": x["entry"], "sl": x["sl"], "tp": x["tp"], "rr": x["rr"], "rvol": s.rvol, "swept": s.sweep is not None,
            "zone": zone, "label": s.resolution.label, "digits": d})
        if self.exec.live and (fresh or not self.db.is_reserved(s.key)) and self.server_now - s.time <= self.cfg.risk.max_signal_age_sec:
            if (sid, "tried") not in self._ctx:
                self._ctx[(sid, "tried")] = True
                x["note"] = self.exec.on_signal(s, name, self.server_now)

    def snapshot(self) -> dict:
        with self.lock:
            return {"rows": self.rows, "errors": dict(self.errors), "positions": self.positions, "pl": self.pl,
                    "account": self.account, "server_now": self.server_now, "cycle_ms": self.cycle_ms,
                    "scan_age": time.time() - self.last_cycle if self.last_cycle else None}
