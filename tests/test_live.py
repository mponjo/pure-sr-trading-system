"""The live scanner and the backtester must agree, signal for signal."""
from pure_sr.alerts import Alerts
from pure_sr.backtesting_engine import Costs, run
from pure_sr.configuration import AppConfig, StrategyParams
from pure_sr.entry_engine import SetupContext
from pure_sr.execution_engine import ExecutionEngine
from pure_sr.live_monitor import LiveMonitor
from pure_sr.mt5_connector import MT5Connector
from pure_sr.storage import Storage

from .fake_mt5 import FakeMT5, to_rates
from .helpers import random_market


def test_live_scanner_finds_the_backtest_signals_and_trades_them_once(tmp_path):
    m = random_market(9000)
    cfg = AppConfig(symbols=["XAUUSD"], combos=["H1/M5"], strategy=StrategyParams(min_rr=1.0))
    cfg.risk.max_spread_risk_fraction, cfg.risk.max_total_risk_percent = 1.0, 50
    cfg.risk.max_positions_per_symbol = cfg.risk.max_open_positions = 50
    cfg.risk.max_daily_loss_percent = cfg.risk.max_weekly_loss_percent = 100
    fake = FakeMT5({("XAUUSDm", tf): to_rates(b) for tf, b in m.items()}, balance=1e6)
    con, db = MT5Connector(module=fake), Storage(tmp_path / "l.db")
    ex = ExecutionEngine(con, db, Alerts(db), cfg)
    mon = LiveMonitor(con, cfg, db, Alerts(db), ex)
    ctx = SetupContext("XAUUSD", m["H1"], m["M5"], m, cfg.strategy, .001)
    want = [ctx.evaluate(j, s).signal for j, s in ctx.candidates("A") if j > 5000 and ctx.evaluate(j, s).status == "signal"][:6]
    assert len(want) == 6
    b = m["M5"]
    for s in want:
        for k in (s.bar - 1, s.bar, s.bar + 1):        # replay candle by candle around each signal
            fake.now = int(b.close_t[k]) + 2
            fake.quotes["XAUUSDm"] = (float(b.c[k]), float(b.c[k]) + .1)
            mon.cycle()
            if not ex.live:
                ex.start(ex.preflight(mon.server_now, ["XAUUSDm"])["token"], True, "", mon.server_now)
            mon.cycle()
    got = {x["time"]: x for x in db.signals(500)}
    for s in want:
        assert (got[s.time]["side"], got[s.time]["tp"]) == (s.side, s.tp)
    keys = [r["comment"] for r in fake.sent]
    assert len(keys) == len(set(keys)) and set(keys) == {f"PSR {s.key[:12]}" for s in want}
