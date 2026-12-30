"""Guarded order execution.

Live trading is off when the program starts and after any disconnect, account change or
settings change. It can only be switched on by start(), with a one-time code issued to the
confirmation dialog. The armed flag lives in memory only.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time

from .entry_engine import BUY, Signal
from .risk_manager import account_gate, position_size

log = logging.getLogger("pure_sr")
RETCODE_DONE = (10008, 10009, 10010)


class TradeRefused(Exception):
    """A safety check said no. The message is shown to the user."""


class ExecutionEngine:
    def __init__(self, mt5, storage, alerts, config):
        self.mt5, self.db, self.alerts, self.cfg = mt5, storage, alerts, config
        self._armed = threading.Event()
        self._order_lock = threading.Lock()
        self._nonce = None
        self.armed_account = self.armed_at = None
        self.emergency = False
        self.stop_reason = "Signal-only mode is the default"
        self._pl_cache = (0.0, None)

    @property
    def live(self) -> bool:
        return self._armed.is_set()

    # ---- arming ---------------------------------------------------------------------
    def preflight(self, server_now: int, symbols: list) -> dict:
        if not self.mt5.ensure():
            raise TradeRefused(self.mt5.message)
        a = self.mt5.account()
        if a is None:
            raise TradeRefused("No MT5 account is logged in")
        problems = self._permission_problems(a)
        if self.emergency:
            problems.append("Emergency stop is active. Reset it first.")
        if not symbols:
            problems.append("None of the selected instruments was found at this broker.")
        token = secrets.token_urlsafe(16)
        self._nonce = (token, time.monotonic() + 120, a["login"]) if not problems else None
        others = [p for p in self.mt5.positions() if p.magic != self.cfg.risk.magic]
        return {"token": token if not problems else None, "account": a, "symbols": symbols,
                "combos": self.cfg.combos, "engine": self.cfg.strategy.engine, "risk": self.cfg.risk.__dict__,
                "risk_money": self.cfg.risk.risk_money or a["equity"] * self.cfg.risk.risk_percent / 100, "problems": problems,
                "other_positions": len(others), "phrase": "REAL" if a["type"] != "Demo" else None}

    def start(self, token: str, understood: bool, phrase: str, server_now: int):
        nonce, self._nonce = self._nonce, None          # single use
        if not nonce or not secrets.compare_digest(nonce[0], token or "") or time.monotonic() > nonce[1]:
            raise TradeRefused("This confirmation has expired. Press START LIVE TRADING again.")
        if understood is not True:
            raise TradeRefused("Tick the box to confirm that real orders may be sent.")
        if self.emergency:
            raise TradeRefused("Emergency stop is active. Reset it first.")
        a = self.mt5.account() if self.mt5.ensure() else None
        if a is None or a["login"] != nonce[2]:
            raise TradeRefused("The MT5 account changed or disconnected while you were confirming.")
        if a["type"] != "Demo" and phrase != "REAL":
            raise TradeRefused("Type REAL to confirm trading on a real-money account.")
        problems = self._permission_problems(a)
        if problems:
            raise TradeRefused(" ".join(problems))
        self.armed_account, self.armed_at, self.stop_reason = a["login"], server_now, ""
        self._armed.set()
        self.alerts.system(f"LIVE TRADING STARTED on {a['type']} account {a['login']}", "warning")

    def stop(self, reason="Stopped by you"):
        self._nonce = None
        was, _ = self.live, self._armed.clear()
        if was:
            self.stop_reason = reason
            self.alerts.system(f"Live trading stopped: {reason}. Open positions keep their SL and TP.", "warning")

    def emergency_stop(self):
        self.emergency = True
        self._nonce = None
        self._armed.clear()
        self.stop_reason = "Emergency stop"
        self.alerts.system("EMERGENCY STOP. No new orders until it is reset.", "error")

    def reset_emergency(self):
        self.emergency = False
        self.stop_reason = "Emergency stop was reset; still in signal-only mode"

    def watch(self, connected: bool):
        """Called every cycle. Any doubt about the connection or account disarms trading."""
        if not self.live:
            return
        if not connected:
            return self.stop("MT5 connection lost")
        a = self.mt5.account()
        if a is None or a["login"] != self.armed_account:
            self.stop("The MT5 account changed")

    @staticmethod
    def _permission_problems(a):
        out = []
        if not a["algo_button"]:
            out.append("Algo Trading is off in MT5. Press the Algo Trading button in the MT5 toolbar.")
        if not a["trade_allowed"]:
            out.append("This account may not trade (an investor password gives read-only access).")
        if not a["trade_expert"]:
            out.append("The broker has disabled automated trading on this account.")
        return out

    # ---- account state ----------------------------------------------------------------
    def open_positions(self) -> list[dict]:
        out = []
        for p in self.mt5.positions(self.cfg.risk.magic):
            buy, spec = p.type == 0, self.mt5.spec(p.symbol)
            adverse = (p.price_open - p.sl if buy else p.sl - p.price_open) if p.sl else float("inf")
            out.append({"ticket": p.ticket, "symbol": p.symbol, "side": "BUY" if buy else "SELL", "lots": p.volume,
                        "entry": p.price_open, "price": p.price_current, "sl": p.sl, "tp": p.tp,
                        "profit": p.profit + p.swap, "time": p.time, "digits": spec.digits,
                        "risk": max(0.0, spec.money(adverse, p.volume)) if p.sl else float("inf")})
        return out

    def profit_loss(self, server_now: int, fresh=False) -> dict:
        """Realised result today and this week (server time), app trades and whole account."""
        at, val = self._pl_cache
        if val is not None and not fresh and time.monotonic() - at < 5:
            return val
        day = server_now - server_now % 86400
        week = day - ((day // 86400 + 3) % 7) * 86400           # Monday
        deals = [d for d in self.mt5.deals(day - 60 * 86400, server_now + 86400) if d.type in (0, 1)]
        # Manual closes lose the magic number, so follow the position id from the opening deal.
        mine = {d.position_id for d in deals if d.magic == self.cfg.risk.magic and d.entry == 0}
        net = lambda d: d.profit + d.commission + d.swap + getattr(d, "fee", 0.0)
        val = {n: sum(net(d) for d in deals if d.time >= t and (not own or d.position_id in mine))
               for n, t, own in (("day", day, True), ("week", week, True), ("day_all", day, False), ("week_all", week, False))}
        self._pl_cache = (time.monotonic(), val)
        return val

    # ---- orders -----------------------------------------------------------------------
    def on_signal(self, sig: Signal, name: str, server_now: int) -> str:
        """Try to trade a confirmed signal. Returns a sentence describing what happened."""
        if not self.live:
            return "Signal only: no order sent"
        with self._order_lock:
            if self.db.is_reserved(sig.key):
                return "Already handled: this setup has been sent once"
            try:
                req, lots, risk_money = self._validate(sig, name, server_now)
            except TradeRefused as e:
                self.alerts.trade(sig.symbol, f"{sig.side} not sent: {e}", ok=False)
                return f"Not sent: {e}"
            if not self.db.reserve(sig.key, self.armed_account, sig.symbol, sig.side, lots, req["price"], req["sl"], req["tp"]):
                return "Already handled: this setup has been sent once"
            if not self.live:                       # STOP pressed while validating
                self.db.finish(sig.key, "CANCELLED", message="Live trading was stopped first")
                return "Not sent: live trading was stopped"
            res = self.mt5.order_send(req)
            if res is None:
                msg = f"MT5 gave no answer ({self.mt5.last_error()}). Check MT5: the order may or may not exist. It will not be resent."
                self.db.finish(sig.key, "UNKNOWN", message=msg)
                self.stop("An order's outcome is unknown")
                self.alerts.trade(sig.symbol, msg, ok=False)
                return msg
            if res.retcode not in RETCODE_DONE:
                msg = f"Broker rejected the order ({res.retcode}: {res.comment})"
                self.db.finish(sig.key, "REJECTED", message=msg)
                self.alerts.trade(sig.symbol, msg, ok=False)
                return msg
            self._pl_cache = (0.0, None)
            filled = round(res.price or req["price"], self.mt5.symbol_raw(name).digits)
            self.db.finish(sig.key, "FILLED", res.order, filled, f"Risk {risk_money:.2f}")
            text = f"{sig.side} {lots:g} lots at {filled}, SL {req['sl']}, TP {req['tp']}, risk {risk_money:.2f}"
            self.alerts.trade(sig.symbol, text)
            return f"Order filled: {text}"

    def _validate(self, sig: Signal, name: str, server_now: int):
        r, buy = self.cfg.risk, sig.side == BUY
        a = self.mt5.account() if self.mt5.ensure() else None
        if a is None:
            raise TradeRefused("MT5 is not connected")
        if a["login"] != self.armed_account:
            self.stop("The MT5 account changed")
            raise TradeRefused("the MT5 account changed")
        problems = self._permission_problems(a)
        if problems:
            raise TradeRefused(problems[0])
        if sig.time < self.armed_at:
            raise TradeRefused("the signal was confirmed before live trading was started")
        if server_now - sig.time > r.max_signal_age_sec:
            raise TradeRefused(f"the signal is older than {r.max_signal_age_sec} seconds")
        raw, spec, tick = self.mt5.symbol_raw(name), self.mt5.spec(name), self.mt5.tick(name)
        if tick is None or server_now - tick.time > 60:
            raise TradeRefused("there is no fresh price; the market may be closed")
        if raw.trade_mode not in (4, 1 if buy else 2):     # FULL, LONGONLY, SHORTONLY
            raise TradeRefused(f"the broker does not allow new {sig.side} positions on {name} now")
        spread, price = tick.ask - tick.bid, tick.ask if buy else tick.bid
        sl, tp = spec.round_price(sig.sl if buy else sig.sl + spread), spec.round_price(sig.tp)
        risk = price - sl if buy else sl - price
        if risk <= 0 or (tp <= price if buy else tp >= price):
            raise TradeRefused("price has already passed the stop or the target")
        if r.max_spread_points and spread / spec.point > r.max_spread_points + 1e-9:
            raise TradeRefused(f"spread {spread / spec.point:.0f} points is above the {r.max_spread_points:g} limit")
        if spread > r.max_spread_risk_fraction * risk:
            raise TradeRefused(f"spread would cost {spread / risk:.0%} of the risk, limit {r.max_spread_risk_fraction:.0%}")
        drift = (tick.bid - sig.ref_price) * (1 if buy else -1)
        if drift > r.max_entry_drift_r * risk:
            raise TradeRefused("price has moved too far from the confirmation close")
        rr = sig.rr(price) if buy else (price - tp) / risk
        if rr < self.cfg.strategy.min_rr:
            raise TradeRefused(f"reward-to-risk at the current price is {rr:.2f}, minimum {self.cfg.strategy.min_rr:g}")
        gap = max(spec.stops_level, spec.freeze_level) * spec.point
        ref = tick.bid if buy else tick.ask
        if gap and min(abs(ref - sl), abs(ref - tp)) < gap:
            raise TradeRefused(f"SL or TP is closer than the broker's {spec.stops_level}-point minimum")
        size = position_size(spec, a["equity"], r.risk_percent, price, sl, tp, risk_money=r.risk_money)
        if not size.ok:
            raise TradeRefused(size.reason)
        lots, money = size.lots, size.risk_money
        real = self.mt5.loss_at_stop(name, buy, lots, price, sl)      # MT5 has the final word on money
        if real is not None and real > money * 1.0001:
            spec.tick_value_loss *= real / money
            size = position_size(spec, a["equity"], r.risk_percent, price, sl, tp, risk_money=r.risk_money)
            if not size.ok:
                raise TradeRefused(size.reason)
            lots, money = size.lots, size.risk_money
        pos = self.open_positions()
        if not a["hedging"] and any(p.symbol == name for p in self.mt5.positions()):
            raise TradeRefused(f"this is a netting account and {name} already has a position")
        pl, floating = self.profit_loss(server_now, fresh=True), sum(p["profit"] for p in pos)
        own = r.loss_limit_scope == "app"
        day, week = (pl["day"], pl["week"]) if own else (pl["day_all"], pl["week_all"])
        floating = floating if own else a["profit"]
        why = account_gate(r, a["equity"], pos, money, name, day + min(floating, 0), week + min(floating, 0),
                           a["balance"] - pl["day_all"], a["balance"] - pl["week_all"])
        if why:
            raise TradeRefused(why)
        margin = self.mt5.margin(name, buy, lots, price)
        if margin is None:
            raise TradeRefused("MT5 could not calculate the margin")
        if margin > a["margin_free"] * 0.95:
            raise TradeRefused(f"needs {margin:.2f} margin but only {a['margin_free']:.2f} is free")
        c = self.mt5.const
        fill = raw.filling_mode
        req = {"action": c("TRADE_ACTION_DEAL"), "symbol": name, "volume": lots,
               "type": c("ORDER_TYPE_BUY" if buy else "ORDER_TYPE_SELL"), "price": price, "sl": sl, "tp": tp,
               "deviation": r.deviation_points, "magic": r.magic, "comment": f"PSR {sig.key[:12]}",
               "type_time": c("ORDER_TIME_GTC"),
               "type_filling": c("ORDER_FILLING_FOK" if fill & 1 else "ORDER_FILLING_IOC" if fill & 2 else "ORDER_FILLING_RETURN")}
        chk = self.mt5.order_check(req)
        if chk is None or chk.retcode != 0:
            raise TradeRefused(f"MT5 pre-check failed ({chk.retcode}: {chk.comment})" if chk else f"MT5 pre-check failed ({self.mt5.last_error()})")
        return req, lots, money

    def close_all(self, confirmed: bool) -> list[str]:
        """Close this app's own positions. Other bots' and manual trades are never touched."""
        if confirmed is not True:
            raise TradeRefused("Closing positions needs explicit confirmation")
        self.stop("Closing all positions")
        out, c = [], self.mt5.const
        with self._order_lock:
            for p in self.mt5.positions(self.cfg.risk.magic):
                tick, raw = self.mt5.tick(p.symbol), self.mt5.symbol_raw(p.symbol)
                if tick is None or raw is None:
                    out.append(f"{p.symbol} #{p.ticket}: no price, not closed")
                    continue
                buy, fill = p.type == 0, raw.filling_mode
                res = self.mt5.order_send({
                    "action": c("TRADE_ACTION_DEAL"), "position": p.ticket, "symbol": p.symbol, "volume": p.volume,
                    "type": c("ORDER_TYPE_SELL" if buy else "ORDER_TYPE_BUY"), "price": tick.bid if buy else tick.ask,
                    "deviation": self.cfg.risk.deviation_points * 3, "magic": self.cfg.risk.magic, "comment": "PSR close",
                    "type_time": c("ORDER_TIME_GTC"),
                    "type_filling": c("ORDER_FILLING_FOK" if fill & 1 else "ORDER_FILLING_IOC" if fill & 2 else "ORDER_FILLING_RETURN")})
                ok = res is not None and res.retcode in RETCODE_DONE
                out.append(f"{p.symbol} #{p.ticket}: " + ("closed" if ok else f"NOT closed ({res.comment if res else self.mt5.last_error()})"))
        for line in out:
            self.alerts.trade("", line, ok="NOT" not in line and "not" not in line)
        return out or ["This app has no open positions"]
