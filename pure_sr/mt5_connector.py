"""The only module that talks to MetaTrader 5.

It attaches to the terminal you are already logged in to. It never asks for, reads or
stores a password. Every failure is reported; nothing is simulated when MT5 is absent.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

import numpy as np

from .configuration import TF_SECONDS
from .risk_manager import SymbolSpec

_TF = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15", "H1": "TIMEFRAME_H1",
       "H4": "TIMEFRAME_H4", "D1": "TIMEFRAME_D1", "W1": "TIMEFRAME_W1", "MN1": "TIMEFRAME_MN1"}
_SUFFIX = re.compile(r"^(m|c|z|r|k|t|\.[a-z0-9]{1,5}|[-_#+][a-z0-9]{0,5}|pro|raw|ecn)?$", re.I)
_STOCK = re.compile(r"stock|share|equit", re.I)


class MT5Error(RuntimeError):
    pass


def match_symbol(base: str, names) -> str | None:
    """Broker name for a base symbol: exact, then with a recognised suffix (XAUUSD -> XAUUSDm)."""
    names = list(names)
    for n in names:
        if n.upper() == base.upper():
            return n
    hits = [n for n in names if n.upper().startswith(base.upper()) and _SUFFIX.match(n[len(base):])]
    return min(hits, key=lambda n: (n[len(base):].lower() != "m", len(n), n)) if hits else None


class MT5Connector:
    def __init__(self, path: str = "", module=None):
        self._mt5, self._path, self._lock = module, path, threading.RLock()
        self._import_error = None
        self._next_try = 0.0
        self.connected, self.message = False, "Not connected yet"
        self._names, self._names_at = {}, 0.0

    # ---- connection -----------------------------------------------------------------
    def _module(self):
        if self._mt5 is None and self._import_error is None:
            try:
                import MetaTrader5
                self._mt5 = MetaTrader5
            except Exception as e:   # ImportError, or a DLL/NumPy mismatch
                self._import_error = str(e)
        return self._mt5

    def _fail(self, message):
        self.connected, self.message = False, message
        return False

    def ensure(self) -> bool:
        """Verify the link, attaching again if needed. Never enables trading."""
        m = self._module()
        if m is None:
            return self._fail("The MetaTrader5 Python package could not be loaded "
                              f"({self._import_error}). Run INSTALL.bat on Windows.")
        with self._lock:
            info = m.terminal_info()
            if info is None:
                if time.monotonic() < self._next_try:
                    return self.connected
                self._next_try = time.monotonic() + 5
                ok = m.initialize(self._path, timeout=15000) if self._path else m.initialize(timeout=15000)
                if not ok:
                    code, text = m.last_error()
                    return self._fail(f"MetaTrader 5 did not answer ({code}: {text}). Open MT5, log in to your "
                                      "account, and keep it running.")
                info = m.terminal_info()
            if info is None:
                return self._fail("MetaTrader 5 closed. Open it again and log in.")
            if m.account_info() is None:
                return self._fail("MT5 is open but no account is logged in. In MT5 use File > Login to Trade Account.")
            if not info.connected:
                return self._fail("MT5 is open but offline. Check the internet connection and the "
                                  "connection indicator at the bottom right of MT5.")
            self.connected, self.message = True, "Connected"
            return True

    def shutdown(self):
        if self._mt5 is not None:
            with self._lock:
                self._mt5.shutdown()

    def _call(self, name, *a, **k):
        m = self._module()
        if m is None:
            raise MT5Error("MetaTrader5 package is not available")
        with self._lock:
            return getattr(m, name)(*a, **k)

    def const(self, name):
        return getattr(self._module(), name)

    def last_error(self):
        return self._call("last_error")

    # ---- account --------------------------------------------------------------------
    def account(self) -> dict | None:
        a, t = self._call("account_info"), self._call("terminal_info")
        if a is None or t is None:
            return None
        mode = {0: "Demo", 1: "Contest", 2: "Real"}.get(a.trade_mode, "Unknown")
        return {"login": a.login, "server": a.server, "company": a.company, "type": mode, "currency": a.currency,
                "leverage": a.leverage, "balance": a.balance, "equity": a.equity, "profit": a.profit,
                "margin": a.margin, "margin_free": a.margin_free, "hedging": a.margin_mode == 2,
                "trade_allowed": bool(a.trade_allowed), "trade_expert": bool(a.trade_expert),
                "algo_button": bool(t.trade_allowed)}

    # ---- symbols --------------------------------------------------------------------
    def symbol_names(self) -> dict:
        """name -> path, excluding individual stocks."""
        if not self._names or time.monotonic() - self._names_at > 300:
            syms = self._call("symbols_get")
            if syms is None:
                raise MT5Error(f"Could not read symbols: {self.last_error()}")
            self._names = {s.name: s.path for s in syms if not _STOCK.search(s.path or "")}
            self._names_at = time.monotonic()
        return self._names

    def resolve(self, base: str) -> str | None:
        name = match_symbol(base, self.symbol_names())
        if name and not self._call("symbol_select", name, True):
            return None
        return name

    def spec(self, name: str) -> SymbolSpec:
        s = self._call("symbol_info", name)
        if s is None:
            raise MT5Error(f"MT5 has no information for {name}: {self.last_error()}")
        a = self._call("account_info")
        tick = s.trade_tick_size or s.point
        loss = s.trade_tick_value_loss or s.trade_tick_value
        return SymbolSpec(name, s.digits, s.point, tick, loss, s.trade_tick_value_profit or loss,
                          s.trade_contract_size, s.volume_min, s.volume_max, s.volume_step, s.trade_stops_level,
                          s.trade_freeze_level, float(s.spread), a.currency if a else "", s.volume_limit,
                          getattr(s, "swap_long", 0.0), getattr(s, "swap_short", 0.0), getattr(s, "swap_mode", 0))

    def symbol_raw(self, name):
        return self._call("symbol_info", name)

    def tick(self, name: str):
        t = self._call("symbol_info_tick", name)
        return None if t is None or t.bid <= 0 or t.ask <= 0 else t

    # ---- history --------------------------------------------------------------------
    def rates_latest(self, name, tf, count):
        return self._call("copy_rates_from_pos", name, self.const(_TF[tf]), 0, count)

    def rates_range(self, name, tf, start: int, end: int, cancelled=lambda: False):
        """History in chunks. MT5 downloads in the background, so empty answers are retried."""
        span, out, a = TF_SECONDS[tf] * 40000, [], start
        utc = lambda x: datetime.fromtimestamp(max(x, 0), tz=timezone.utc)
        while a < end:
            if cancelled():
                raise InterruptedError("Backtest cancelled")
            z, r = min(end, a + span), None
            for attempt in range(4):
                r = self._call("copy_rates_range", name, self.const(_TF[tf]), utc(a), utc(z))
                if r is not None and len(r):
                    break
                if out and r is not None:
                    break
                time.sleep(0.4 * (attempt + 1))
            if r is not None and len(r):
                out.append(r)
            a = z
        if not out:
            raise MT5Error(f"MT5 returned no {tf} history for {name} in this period ({self.last_error()}). "
                           "Choose later dates, or in MT5 open Tools > Options > Charts and raise 'Max bars in chart'.")
        r = np.concatenate(out)
        _, i = np.unique(r["time"], return_index=True)
        return r[i]

    def ticks(self, name, start: int, end: int):
        """(bid, ask) arrays for [start, end), or None when the broker has no ticks that far back."""
        utc = lambda x: datetime.fromtimestamp(x, tz=timezone.utc)
        t = self._call("copy_ticks_range", name, utc(start), utc(end), self.const("COPY_TICKS_INFO"))
        if t is None or len(t) == 0:
            return None
        t = t[(t["time_msc"] < end * 1000) & (t["bid"] > 0) & (t["ask"] > 0)]
        return (t["bid"], t["ask"]) if len(t) else None

    # ---- trading primitives (used by execution_engine only) ----------------------------
    def positions(self, magic: int | None = None):
        p = self._call("positions_get")
        if p is None:
            code, text = self.last_error()
            if code != 1:
                raise MT5Error(f"Could not read positions ({code}: {text})")
            return []
        return [x for x in p if magic is None or x.magic == magic]

    def deals(self, start: int, end: int):
        utc = lambda x: datetime.fromtimestamp(x, tz=timezone.utc)
        d = self._call("history_deals_get", utc(start), utc(end))
        if d is None:
            code, text = self.last_error()
            if code != 1:
                raise MT5Error(f"Could not read trade history ({code}: {text})")
            return []
        return list(d)

    def loss_at_stop(self, name, buy, lots, entry, sl):
        """MT5's own calculation, as a positive loss. None when it cannot be computed."""
        kind = self.const("ORDER_TYPE_BUY" if buy else "ORDER_TYPE_SELL")
        r = self._call("order_calc_profit", kind, name, lots, entry, sl)
        return None if r is None else -float(r)

    def margin(self, name, buy, lots, price):
        return self._call("order_calc_margin", self.const("ORDER_TYPE_BUY" if buy else "ORDER_TYPE_SELL"), name, lots, price)

    def order_check(self, request):
        return self._call("order_check", request)

    def order_send(self, request):
        return self._call("order_send", request)
