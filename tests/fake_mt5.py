"""TEST DOUBLE ONLY. Stands in for the MetaTrader5 package so order handling can be tested
without a broker. The application never imports this file."""
from types import SimpleNamespace as NS

import numpy as np

from pure_sr.configuration import TF_ORDER

DT = np.dtype([("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
               ("tick_volume", "u8"), ("spread", "i4"), ("real_volume", "u8")])


def to_rates(b):
    r = np.zeros(len(b), DT)
    for k, v in (("time", b.t), ("open", b.o), ("high", b.h), ("low", b.l), ("close", b.c),
                 ("tick_volume", b.tick_volume), ("spread", b.spread), ("real_volume", b.real_volume)):
        r[k] = v
    return r


class FakeMT5:
    TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL, ORDER_TIME_GTC = 1, 0, 1, 0
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN, COPY_TICKS_INFO = 0, 1, 2, 1

    def __init__(self, data=None, specs=None, now=1_700_000_000, balance=10_000.0):
        for i, tf in enumerate(TF_ORDER):
            setattr(self, f"TIMEFRAME_{tf}", tf)
        self.data, self.now = data or {}, now
        self.specs = specs or {"XAUUSDm": dict(digits=3, point=.001, tick=.1, contract=100)}
        self.online, self.login, self.mode, self.algo = True, 111, 0, True
        self.balance, self.equity = balance, balance
        self.quotes = {n: (2000.0, 2000.2) for n in self.specs}
        self.sent, self.pos, self.deal_list = [], [], []
        self.reply = 10009

    def initialize(self, *a, **k): return self.online
    def shutdown(self): pass
    def last_error(self): return (1, "Success")
    def terminal_info(self): return NS(connected=self.online, trade_allowed=self.algo) if self.online else None

    def account_info(self):
        return NS(login=self.login, server="Test-Server", company="Test", trade_mode=self.mode, currency="USD", leverage=500,
                  balance=self.balance, equity=self.equity, profit=0.0, margin=0.0, margin_free=self.equity,
                  margin_mode=2, trade_allowed=True, trade_expert=True)

    def symbols_get(self): return [NS(name=n, path=f"Forex\\{n}") for n in self.specs]
    def symbol_select(self, n, on): return True

    def symbol_info(self, n):
        s = self.specs.get(n)
        return s and NS(name=n, digits=s["digits"], point=s["point"], trade_tick_size=s["point"], trade_tick_value=s["tick"],
                        trade_tick_value_loss=s["tick"], trade_tick_value_profit=s["tick"], trade_contract_size=s["contract"],
                        volume_min=.01, volume_max=200.0, volume_step=.01, volume_limit=0.0, trade_stops_level=s.get("stops", 0),
                        trade_freeze_level=0, spread=s.get("spread", 200), trade_mode=4, filling_mode=1)

    def symbol_info_tick(self, n):
        b, a = self.quotes[n]
        return NS(time=self.now, bid=b, ask=a)

    def copy_rates_from_pos(self, n, tf, pos, count):
        r = self.data.get((n, tf))
        return None if r is None else r[:np.searchsorted(r["time"], self.now, "right")][-count:]

    def copy_rates_range(self, n, tf, a, z):
        r = self.data.get((n, tf))
        return None if r is None else r[(r["time"] >= a.timestamp()) & (r["time"] <= min(z.timestamp(), self.now))]

    def copy_ticks_range(self, *a): return None
    def positions_get(self): return tuple(self.pos)
    def history_deals_get(self, a, z): return tuple(self.deal_list)
    def order_calc_margin(self, kind, n, lots, price): return lots * 100

    def order_calc_profit(self, kind, n, lots, a, z):
        s = self.specs[n]
        return (z - a) * (1 if kind == 0 else -1) / s["point"] * s["tick"] * lots

    def order_check(self, r): return NS(retcode=0, comment="Done")

    def order_send(self, r):
        self.sent.append(r)
        if self.reply is None:
            return None
        if self.reply == 10009 and "position" in r:
            self.pos = [p for p in self.pos if p.ticket != r["position"]]
        elif self.reply == 10009:
            self.pos.append(NS(ticket=len(self.sent), symbol=r["symbol"], type=r["type"], volume=r["volume"], price_open=r["price"],
                               price_current=r["price"], sl=r["sl"], tp=r["tp"], profit=0.0, swap=0.0, magic=r["magic"], time=self.now))
        return NS(retcode=self.reply, order=len(self.sent), price=r["price"], comment="test")
