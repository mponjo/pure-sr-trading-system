"""Settings, timeframes and supported timeframe combinations.

Everything a user can tune lives here. Live trading state is deliberately NOT a
setting: it is never read from or written to disk (see execution_engine.py).
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.json"

# name -> seconds. MN1 is variable length; see tf_close().
TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400,
              "D1": 86400, "W1": 604800, "MN1": 2592000}
TF_ORDER = list(TF_SECONDS)  # low -> high

COMBOS = [("MN1", "D1"), ("MN1", "H4"), ("W1", "H4"), ("W1", "H1"),
          ("D1", "H4"), ("D1", "H1"), ("D1", "M15"), ("H4", "M15"), ("H4", "M5"),
          ("H1", "M15"), ("H1", "M5"), ("H1", "M1"), ("M15", "M5"), ("M15", "M1")]

PAIRS = ["XAUUSD", "BTCUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURJPY",
         "GBPJPY", "ETHUSD", "XAGUSD"]

ENGINES = {
    "A": "Volume rejection + separate engulfing",
    "B": "Rejection + engulfing, no volume filter",
    "C": "Volume rejection only, no engulfing",
    "D": "Liquidity sweep + volume rejection + separate engulfing",
}


def tf_close(open_times, tf: str):
    """Moment each bar is complete, from its open time (epoch seconds)."""
    t = np.asarray(open_times, dtype=np.int64)
    if tf == "MN1":
        m = t.astype("datetime64[s]").astype("datetime64[M]") + 1
        return m.astype("datetime64[s]").astype(np.int64)
    return t + TF_SECONDS[tf]


def judge_timeframes(parent: str, entry: str) -> list[str]:
    """Timeframes whose closes can veto a signal: the parent and all between."""
    a, b = TF_ORDER.index(entry), TF_ORDER.index(parent)
    return TF_ORDER[a + 1:b + 1][::-1]


class ConfigError(ValueError):
    pass


@dataclass
class StrategyParams:
    # swings
    pivot_left: int = 3
    pivot_right: int = 3
    atr_period: int = 14
    min_swing_atr: float = 1.0        # minimum prominence of a swing, in ATR
    # zones
    zone_width_atr: float = 0.35
    zone_max_age: int = 300           # parent bars
    equal_level_atr: float = 0.10
    major_swing_atr: float = 3.0
    major_touches: int = 3
    # volume rejection candle
    rvol_lookback: int = 20
    rvol_threshold: float = 1.5
    wick_mode: str = "wick_body"      # wick_body | wick_range
    wick_body_ratio: float = 1.0
    wick_range_ratio: float = 0.40
    close_location: float = 0.50      # close must be in the rejecting half
    # engulfing candle
    engulf_mode: str = "body"         # body | body_opposite | range
    engulf_tolerance_atr: float = 0.0
    max_bars_to_engulf: int = 3       # engulfing within N candles of rejection
    reclaim_mode: str = "inside"      # inside | beyond
    # sweeps
    sweep_lookback: int = 10
    # breakout acceptance
    accept_closes: int = 2
    accept_strong_atr: float = 0.5
    accept_buffer_atr: float = 0.05
    reclaim_closes: int = 1
    reclaim_window: int = 10          # parent bars a broken zone may be reclaimed in
    block_on_pending: bool = True
    # trade geometry
    sl_mode: str = "signal"           # signal (original rule) | structure (also beyond the zone edge)
    sl_buffer_atr: float = 0.10
    tp_buffer_atr: float = 0.0
    min_rr: float = 1.5
    engine: str = "A"
    session_filter: bool = False
    session_start: int = 7            # server-time hour, inclusive
    session_end: int = 20             # exclusive


@dataclass
class RiskParams:
    risk_money: float = 0.0           # fixed loss at SL in account currency; 0 = use risk_percent
    risk_percent: float = 1.0
    max_open_positions: int = 3
    max_positions_per_symbol: int = 1
    max_total_risk_percent: float = 3.0
    max_daily_loss_percent: float = 3.0
    max_weekly_loss_percent: float = 6.0
    loss_limit_scope: str = "app"     # app | account
    max_spread_points: float = 0.0    # 0 = use the relative limit only
    max_spread_risk_fraction: float = 0.06  # spread may cost at most 6% of 1R; see research report
    max_entry_drift_r: float = 0.25   # price may move at most this far from signal
    max_signal_age_sec: int = 60
    deviation_points: int = 30
    magic: int = 26122601


@dataclass
class MonitorParams:
    poll_seconds: float = 2.0
    approach_atr: float = 0.5         # approach radius in parent ATR
    approach_override: dict = field(default_factory=dict)  # symbol -> price distance
    history_bars: int = 1200


@dataclass
class BacktestDefaults:
    initial_balance: float = 10000.0
    spread_points: float = 0.0        # floor under the recorded spread; 0 = live spread
    slippage_points: float = 2.0
    commission_per_lot: float = 0.0   # money per lot, round turn
    dev_fraction: float = 0.6
    val_fraction: float = 0.2


@dataclass
class AppConfig:
    symbols: list = field(default_factory=lambda: ["XAUUSD", "BTCUSD", "EURUSD", "GBPUSD", "USDJPY"])
    combos: list = field(default_factory=lambda: ["D1/H1", "H4/M15", "H1/M5"])
    strategy: StrategyParams = field(default_factory=StrategyParams)
    risk: RiskParams = field(default_factory=RiskParams)
    monitor: MonitorParams = field(default_factory=MonitorParams)
    backtest: BacktestDefaults = field(default_factory=BacktestDefaults)
    port: int = 8791
    mt5_path: str = ""   # only needed when several terminals are installed

    def to_dict(self):
        return asdict(self)


_CHOICES = {"wick_mode": ("wick_body", "wick_range"), "engulf_mode": ("body", "body_opposite", "range"),
            "reclaim_mode": ("inside", "beyond"), "sl_mode": ("signal", "structure"), "engine": tuple(ENGINES), "loss_limit_scope": ("app", "account")}
_RANGES = {"pivot_left": (1, 20), "pivot_right": (1, 20), "atr_period": (2, 100), "min_swing_atr": (0, 20),
           "zone_width_atr": (0.02, 3), "zone_max_age": (20, 5000), "rvol_lookback": (2, 200),
           "rvol_threshold": (0, 20), "wick_body_ratio": (0, 20), "wick_range_ratio": (0, 1),
           "close_location": (0, 1), "engulf_tolerance_atr": (0, 1), "max_bars_to_engulf": (1, 20),
           "sweep_lookback": (1, 200), "accept_closes": (1, 10), "accept_strong_atr": (0.05, 20),
           "accept_buffer_atr": (0, 5), "reclaim_closes": (1, 10), "reclaim_window": (1, 200),
           "sl_buffer_atr": (0, 5), "tp_buffer_atr": (0, 5), "min_rr": (0.1, 50),
           "session_start": (0, 23), "session_end": (1, 24), "risk_percent": (0.01, 10), "risk_money": (0, 1e6),
           "max_open_positions": (1, 50), "max_positions_per_symbol": (1, 10),
           "max_total_risk_percent": (0.01, 50), "max_daily_loss_percent": (0.1, 100),
           "max_weekly_loss_percent": (0.1, 100), "max_spread_points": (0, 1e7),
           "max_spread_risk_fraction": (0.01, 1), "max_entry_drift_r": (0, 1),
           "max_signal_age_sec": (5, 3600), "deviation_points": (0, 10000), "poll_seconds": (0.5, 60),
           "approach_atr": (0.05, 20), "history_bars": (300, 10000), "initial_balance": (10, 1e9),
           "spread_points": (0, 1e7), "slippage_points": (0, 1e6), "commission_per_lot": (0, 1000),
           "dev_fraction": (0.2, 0.8), "val_fraction": (0.1, 0.4), "port": (1024, 65535), "magic": (1, 2**31 - 1),
           "equal_level_atr": (0, 2), "major_swing_atr": (0, 50), "major_touches": (1, 20)}


def _build(cls, raw: dict, where: str):
    known = {f.name: f for f in fields(cls)}
    unknown = set(raw) - set(known)
    if unknown:
        raise ConfigError(f"{where}: unknown setting(s) {', '.join(sorted(unknown))}")
    obj = cls()
    for k, v in raw.items():
        cur = getattr(obj, k)
        if isinstance(cur, bool):
            if not isinstance(v, bool):
                raise ConfigError(f"{where}.{k} must be true or false")
        elif isinstance(cur, (int, float)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v):
                raise ConfigError(f"{where}.{k} must be a number")
            if isinstance(cur, int):
                if float(v) != int(v):
                    raise ConfigError(f"{where}.{k} must be a whole number")
                v = int(v)
            else:
                v = float(v)
            lo, hi = _RANGES.get(k, (-1e12, 1e12))
            if not lo <= v <= hi:
                raise ConfigError(f"{where}.{k} must be between {lo:g} and {hi:g}")
        elif isinstance(cur, str):
            if v not in _CHOICES.get(k, (v,)):
                raise ConfigError(f"{where}.{k} must be one of {', '.join(_CHOICES[k])}")
        elif not isinstance(v, type(cur)):
            raise ConfigError(f"{where}.{k} has the wrong type")
        setattr(obj, k, v)
    return obj


def strategy_from(raw: dict) -> StrategyParams:
    p = _build(StrategyParams, raw, "strategy")
    if p.session_filter and p.session_start == p.session_end % 24:
        raise ConfigError("strategy: session start and end are the same hour")
    return p


def config_from(raw: dict) -> AppConfig:
    raw = dict(raw)
    out = AppConfig()
    for name, cls in (("strategy", None), ("risk", RiskParams), ("monitor", MonitorParams), ("backtest", BacktestDefaults)):
        sub = raw.pop(name, {})
        setattr(out, name, strategy_from(sub) if cls is None else _build(cls, sub, name))
    top = _build(AppConfig, raw, "config")
    for c in top.combos:
        parse_combo(c)
    if not top.symbols or not top.combos:
        raise ConfigError("Select at least one instrument and one timeframe combination")
    if out.backtest.dev_fraction + out.backtest.val_fraction > 0.95:
        raise ConfigError("backtest: at least 5% of history must stay out of sample")
    for s, v in out.monitor.approach_override.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            raise ConfigError(f"monitor.approach_override.{s} must be a positive number")
    out.symbols, out.combos, out.port = list(dict.fromkeys(top.symbols)), list(dict.fromkeys(top.combos)), top.port
    out.mt5_path = top.mt5_path
    return out


def parse_combo(text: str) -> tuple[str, str]:
    parts = tuple(str(text).split("/"))
    if parts not in COMBOS:
        raise ConfigError(f"Unsupported timeframe combination: {text}")
    return parts


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    if not path.exists():
        cfg = AppConfig()
        save_config(cfg, path)
        return cfg
    try:
        return config_from(json.loads(path.read_text(encoding="utf-8-sig")))
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path.name} is not valid JSON: {e}") from e


def save_config(cfg: AppConfig, path: Path = CONFIG_PATH):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")
    os.replace(tmp, path)
