import json
import threading
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from pure_sr.alerts import Alerts
from pure_sr.configuration import AppConfig, ConfigError, config_from
from pure_sr.dashboard import App, create_app
from pure_sr.entry_engine import BUY, SELL, Signal
from pure_sr.execution_engine import ExecutionEngine, TradeRefused
from pure_sr.mt5_connector import MT5Connector, match_symbol
from pure_sr.storage import Storage

from .fake_mt5 import FakeMT5

NOW = 1_700_000_000
SYM = ["XAUUSDm"]


def signal(side=BUY, t=NOW, bar=0, **k):
    d = dict(sl=1993.0, tp=2021.0) if side == BUY else dict(sl=2007.0, tp=1979.0)
    return Signal("XAUUSD", side, "A", "H1", "M5", None, None, 5, t - 300 + bar, t, 2000.0, rejection_bar=4, rejection_time=t - 600,
                  rvol=2.0, sweep=None, sweep_time=None, resolution=None, **(d | k))


@pytest.fixture
def rig(tmp_path):
    fake, db, cfg = FakeMT5(now=NOW), Storage(tmp_path / "x.db"), AppConfig()
    return NS(mt5=fake, db=db, cfg=cfg, path=tmp_path / "x.db", ex=ExecutionEngine(MT5Connector(module=fake), db, Alerts(db), cfg))


def arm(r):
    r.ex.start(r.ex.preflight(NOW, SYM)["token"], True, "", NOW)
    assert r.ex.live


def test_live_trading_is_off_by_default_and_sends_nothing(rig):
    assert not rig.ex.live
    assert "Signal only" in rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    assert rig.mt5.sent == []


def test_start_needs_a_fresh_single_use_confirmation(rig):
    for args in (("", True), ("guess", True)):
        with pytest.raises(TradeRefused):
            rig.ex.start(*args, "", NOW)
    tok = rig.ex.preflight(NOW, SYM)["token"]
    with pytest.raises(TradeRefused):
        rig.ex.start(tok, False, "", NOW)
    with pytest.raises(TradeRefused):
        rig.ex.start(tok, True, "", NOW)          # token already consumed
    assert not rig.ex.live


def test_real_account_needs_the_typed_word(rig):
    rig.mt5.mode = 2
    p = rig.ex.preflight(NOW, SYM)
    assert p["phrase"] == "REAL"
    with pytest.raises(TradeRefused):
        rig.ex.start(p["token"], True, "", NOW)
    rig.ex.start(rig.ex.preflight(NOW, SYM)["token"], True, "REAL", NOW)
    assert rig.ex.live


@pytest.mark.parametrize("side", [BUY, SELL])
def test_order_has_stop_target_and_correct_size(rig, side):
    arm(rig)
    assert "filled" in rig.ex.on_signal(signal(side), "XAUUSDm", NOW)
    r = rig.mt5.sent[0]
    dist = abs(r["price"] - r["sl"])
    assert r["sl"] and r["tp"] and r["magic"] == rig.cfg.risk.magic
    assert r["volume"] * dist * 100 <= 100 + 1e-6 and (r["volume"] + .01) * dist * 100 > 100
    assert r["price"] == (2000.2 if side == BUY else 2000.0)


def test_same_signal_is_never_sent_twice(rig):
    arm(rig)
    rig.cfg.risk.max_positions_per_symbol = 9
    s = signal()
    ts = [threading.Thread(target=rig.ex.on_signal, args=(s, "XAUUSDm", NOW)) for _ in range(12)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert len(rig.mt5.sent) == 1
    # another parent timeframe confirming the same candle is the same trade
    rig.ex.on_signal(replace(s, parent_tf="H4"), "XAUUSDm", NOW)
    # ... and the lock survives a restart
    ex2 = ExecutionEngine(MT5Connector(module=rig.mt5), Storage(rig.path), Alerts(rig.db), rig.cfg)
    assert not ex2.live
    ex2.start(ex2.preflight(NOW, SYM)["token"], True, "", NOW)
    assert "Already handled" in ex2.on_signal(s, "XAUUSDm", NOW)
    assert len(rig.mt5.sent) == 1


def test_unknown_result_is_not_retried_and_stops_trading(rig):
    arm(rig)
    rig.mt5.reply = None
    assert "no answer" in rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    assert not rig.ex.live and rig.db.executions()[0]["status"] == "UNKNOWN"


@pytest.mark.parametrize("change,words", [
    (lambda r: setattr(r.mt5, "algo", False), "Algo Trading"),
    (lambda r: r.mt5.quotes.update(XAUUSDm=(2000.0, 2003.0)), "spread"),
    (lambda r: r.mt5.quotes.update(XAUUSDm=(2004.0, 2004.2)), "moved too far"),
    (lambda r: r.mt5.quotes.update(XAUUSDm=(1990.0, 1990.2)), "passed the stop"),
    (lambda r: setattr(r.mt5, "equity", 100.0), "Minimum lot"),
    (lambda r: r.mt5.specs["XAUUSDm"].update(stops=9000), "closer than"),
    (lambda r: setattr(r.cfg.strategy, "min_rr", 5.0), "reward-to-risk"),
])
def test_safety_checks_refuse(rig, change, words):
    arm(rig)
    change(rig)
    assert words in rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    assert rig.mt5.sent == []


def test_old_signals_are_not_traded(rig):
    arm(rig)
    assert "before live trading" in rig.ex.on_signal(signal(t=NOW - 30), "XAUUSDm", NOW)
    assert "older than" in rig.ex.on_signal(signal(t=NOW), "XAUUSDm", NOW + 100)
    assert rig.mt5.sent == []


def test_position_and_loss_limits(rig):
    arm(rig)
    rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    assert "maximum of 1 position" in rig.ex.on_signal(signal(bar=1), "XAUUSDm", NOW)
    rig.mt5.pos.clear()
    deal = lambda **k: NS(**{**dict(type=0, magic=rig.cfg.risk.magic, entry=0, position_id=7, profit=0, commission=0, swap=0, fee=0, time=NOW - 60), **k})
    # closed by hand, so the closing deal has no magic number; it must still count
    rig.mt5.deal_list = [deal(), deal(magic=0, entry=1, profit=-350.0)]
    assert "Daily loss limit" in rig.ex.on_signal(signal(bar=2), "XAUUSDm", NOW)
    rig.mt5.deal_list = [deal(magic=5), deal(magic=5, entry=1, profit=-350.0)]       # another bot's loss
    assert "filled" in rig.ex.on_signal(signal(bar=3), "XAUUSDm", NOW)
    assert len(rig.mt5.sent) == 2


def test_disconnect_and_account_change_disarm_and_never_rearm(rig):
    arm(rig)
    rig.ex.watch(False)
    assert not rig.ex.live
    rig.ex.watch(True)
    assert not rig.ex.live
    arm(rig)
    rig.mt5.login = 222
    rig.ex.watch(True)
    assert not rig.ex.live


def test_stop_keeps_positions_and_emergency_latches(rig):
    arm(rig)
    rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    rig.ex.stop()
    assert len(rig.mt5.pos) == 1 and not rig.ex.live
    rig.ex.emergency_stop()
    assert rig.ex.preflight(NOW, SYM)["token"] is None
    rig.ex.reset_emergency()
    assert not rig.ex.live and rig.ex.preflight(NOW, SYM)["token"]


def test_close_all_needs_confirmation_and_leaves_other_bots_alone(rig):
    arm(rig)
    rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    rig.mt5.pos.append(NS(ticket=99, symbol="XAUUSDm", type=0, volume=.1, price_open=1, price_current=1, sl=0, tp=0, profit=0, swap=0, magic=5, time=0))
    with pytest.raises(TradeRefused):
        rig.ex.close_all(None)
    rig.ex.close_all(True)
    assert [p.ticket for p in rig.mt5.pos] == [99]


def test_broker_symbol_mapping():
    names = ["XAUUSDm", "XAUUSD.x", "EURUSD", "EURUSDm", "XAUUSDT100", "BTCUSDm"]
    assert match_symbol("XAUUSD", names) == "XAUUSDm" and match_symbol("EURUSD", names) == "EURUSD"
    assert match_symbol("BTCUSDm", names) == "BTCUSDm" and match_symbol("ETHUSD", names) is None


def test_config_is_validated_and_has_no_live_or_password_setting():
    d = AppConfig().to_dict()
    assert config_from(json.loads(json.dumps(d))).to_dict() == d
    text = json.dumps(d).lower()
    assert "password" not in text and "live" not in text
    for bad in ({"risk": {"risk_percent": 50}}, {"live": True}, {"combos": ["M1/MN1"]}, {"strategy": {"rsi": 14}}, {"risk": {"risk_percent": "1"}}):
        with pytest.raises(ConfigError):
            config_from(d | bad)


def test_api_starts_signal_only_and_rejects_strangers(tmp_path, monkeypatch):
    monkeypatch.setattr("pure_sr.dashboard.save_config", lambda *_: None)
    core = App(AppConfig(), MT5Connector(module=FakeMT5(now=NOW)), tmp_path / "a.db")
    with TestClient(create_app(core, run_monitor=False)) as c:
        assert c.get("/api/state").status_code == 403 and c.post("/api/live/start", json={}).status_code == 403
        assert c.get("/", headers={"host": "evil.example"}).status_code == 403
        h = {"x-psr-token": core.token}
        assert c.get("/api/state", headers=h).json()["live"] is False
        core.monitor.names = {"XAUUSD": "XAUUSDm"}
        p = c.post("/api/live/preflight", headers=h, json={}).json()
        assert c.post("/api/live/start", headers=h, json={"token": p["token"], "understood": True}).json()["live"]
        assert c.post("/api/config", headers=h, json=core.cfg.to_dict()).status_code == 200
        assert c.get("/api/state", headers=h).json()["live"] is False       # settings change disarms


def test_missing_mt5_is_reported_not_faked(monkeypatch):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError("nope")) if n == "MetaTrader5" else real(n, *a, **k))
    m = MT5Connector()
    assert m.ensure() is False and not m.connected and "INSTALL.bat" in m.message


def test_fixed_money_risk_is_used_for_live_orders(rig):
    rig.cfg.risk.risk_money = 10
    arm(rig)
    rig.ex.on_signal(signal(), "XAUUSDm", NOW)
    r = rig.mt5.sent[0]
    assert 0 < r["volume"] * (r["price"] - r["sl"]) * 100 <= 10


def test_pairs_report(tmp_path):
    from pure_sr.research import Research
    from .fake_mt5 import to_rates
    from .helpers import random_market
    m = random_market(9000)
    fake = FakeMT5({("XAUUSDm", tf): to_rates(b) for tf, b in m.items()}, now=int(m["M5"].close_t[-1]))
    lab = Research(MT5Connector(module=fake), AppConfig(), Storage(tmp_path / "p.db"))
    body = lab._pairs(lab._parse({"kind": "pairs", "symbols": ["XAUUSD"], "combos": ["H1/M5"], "start": "2020-09-13", "end": "2020-10-20",
                                  "risk_money": 1000, "strategy": {"min_rr": 1.0}}))
    r = body["rows"][0]
    assert r["trades"] == r["wins"] + r["losses"] > 0 and r["net"] == pytest.approx(r["profit"] - r["loss"])
