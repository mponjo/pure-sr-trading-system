"""Position sizing from real symbol specifications, and account-level limits."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass


@dataclass
class SymbolSpec:
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value_loss: float     # account currency per tick per 1.0 lot, losing side
    tick_value_profit: float
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level: int = 0       # points
    freeze_level: int = 0
    spread_points: float = 0.0
    account_currency: str = "USD"
    volume_limit: float = 0.0
    swap_long: float = 0.0
    swap_short: float = 0.0
    swap_mode: int = 0

    def money(self, distance: float, lots: float, profit=False) -> float:
        """Account-currency value of a price move. Never uses an assumed pip value."""
        v = self.tick_value_profit if profit else self.tick_value_loss
        return distance / self.tick_size * v * lots

    def swap_money(self, buy: bool, lots: float, price: float, nights: int) -> float | None:
        """Overnight financing for a position (usually negative). None when the broker's mode is not supported."""
        rate = self.swap_long if buy else self.swap_short
        if not rate or not nights or self.swap_mode == 0:
            return 0.0
        if self.swap_mode == 1:                    # points per night
            return nights * self.money(abs(rate) * self.point, lots, rate > 0) * (1 if rate > 0 else -1)
        if self.swap_mode == 4:                    # account currency per lot per night
            return nights * rate * lots
        if self.swap_mode in (5, 6):               # yearly percent of the position's value
            return nights * self.money(price * abs(rate) / 100 / 360, lots, rate > 0) * (1 if rate > 0 else -1)
        return None

    def round_price(self, x: float) -> float:
        return round(round(x / self.tick_size) * self.tick_size, self.digits)

    def to_dict(self):
        return asdict(self)


@dataclass
class Sizing:
    lots: float
    risk_money: float
    reward_money: float
    ok: bool
    reason: str = ""


def position_size(spec: SymbolSpec, equity: float, risk_percent: float, entry: float, sl: float,
                  tp: float | None = None, commission_per_lot: float = 0.0, risk_money: float = 0.0) -> Sizing:
    """Largest lot size whose loss at the stop stays within the budget. Always rounds down."""
    dist = abs(entry - sl)
    per_lot = spec.money(dist, 1.0) + commission_per_lot if dist > 0 else 0.0
    if not (per_lot > 0 and math.isfinite(per_lot) and equity > 0 and spec.volume_step > 0):
        return Sizing(0, 0, 0, False, "Cannot price this stop: missing tick value or zero distance")
    budget = risk_money if risk_money > 0 else equity * risk_percent / 100
    rule = "the fixed loss per trade" if risk_money > 0 else f"{risk_percent:g}% of equity"
    steps = math.floor(budget / per_lot / spec.volume_step + 1e-9)
    cap = spec.volume_max if not spec.volume_limit else min(spec.volume_max, spec.volume_limit)
    lots = min(steps * spec.volume_step, math.floor(cap / spec.volume_step + 1e-9) * spec.volume_step)
    lots = round(lots, 8)
    if lots < spec.volume_min - 1e-9:
        need = per_lot * spec.volume_min
        return Sizing(0, need, 0, False,
                      f"Minimum lot {spec.volume_min:g} would risk {need:.2f} {spec.account_currency}, "
                      f"above the {budget:.2f} limit ({rule})")
    reward = spec.money(abs(tp - entry), lots, True) if tp is not None else 0.0
    return Sizing(lots, per_lot * lots, reward, True)


def account_gate(risk, equity: float, open_risk: list[dict], new_risk: float, symbol: str,
                 day_pl: float, week_pl: float, day_base: float, week_base: float) -> str | None:
    """Reason a new position is not allowed, or None. open_risk: [{symbol, risk}] for app positions."""
    if len(open_risk) >= risk.max_open_positions:
        return f"Maximum open positions reached ({risk.max_open_positions})"
    if sum(p["symbol"] == symbol for p in open_risk) >= risk.max_positions_per_symbol:
        return f"Already holding the maximum of {risk.max_positions_per_symbol} position(s) on {symbol}"
    if any(not math.isfinite(p["risk"]) for p in open_risk):
        return "An open position has no stop loss, so total exposure cannot be bounded"
    total, cap = sum(p["risk"] for p in open_risk) + new_risk, equity * risk.max_total_risk_percent / 100
    if total > cap + 1e-6:
        return f"Total open risk would be {total:.2f}, above the {cap:.2f} limit"
    for name, pl, base, pct in (("Daily", day_pl, day_base, risk.max_daily_loss_percent),
                                ("Weekly", week_pl, week_base, risk.max_weekly_loss_percent)):
        if pl <= -base * pct / 100:
            return f"{name} loss limit reached ({pl:.2f}, limit {base * pct / 100:.2f})"
    return None
