"""Local web dashboard and application entry point (127.0.0.1 only)."""
from __future__ import annotations

import csv
import io
import logging
import logging.handlers
import secrets
import socket
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from dataclasses import asdict

import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .alerts import Alerts
from .configuration import (COMBOS, DATA_DIR, ENGINES, PAIRS, ROOT, TF_ORDER, TF_SECONDS, ConfigError, config_from,
                            judge_timeframes, load_config, parse_combo, save_config)
from .entry_engine import BUY, SELL, SetupContext
from .execution_engine import ExecutionEngine, TradeRefused
from .live_monitor import LiveMonitor
from .market_data import bars_from_rates
from .mt5_connector import MT5Connector, MT5Error
from .performance_analytics import finite
from .research import Research
from .storage import Storage
from .support_resistance import build_zones

log = logging.getLogger("pure_sr")
WEB = ROOT / "web"


class App:
    def __init__(self, cfg, mt5=None, db_path=None):
        self.cfg = cfg
        self.mt5 = mt5 or MT5Connector(cfg.mt5_path)
        self.db = Storage(db_path or DATA_DIR / "pure_sr.db")
        self.alerts = Alerts(self.db)
        self.execution = ExecutionEngine(self.mt5, self.db, self.alerts, cfg)
        self.monitor = LiveMonitor(self.mt5, cfg, self.db, self.alerts, self.execution)
        self.research = Research(self.mt5, cfg, self.db)
        self.token = secrets.token_urlsafe(24)
        self.started = time.time()

    def apply(self, new):
        for k in ("symbols", "combos", "strategy", "risk", "monitor", "backtest", "mt5_path", "port"):
            setattr(self.cfg, k, getattr(new, k))      # shared object: every module sees it
        self.monitor.reconfigure()

    def bars(self, base, tf, count, end=None):
        if not self.mt5.ensure():
            raise MT5Error(self.mt5.message)
        name = self.mt5.resolve(base)
        if name is None:
            raise MT5Error(f"{base} is not offered by this broker")
        if end is None:
            r = self.mt5.rates_latest(name, tf, count)
        else:
            r = self.mt5.rates_range(name, tf, end - count * TF_SECONDS[tf], end)
        if r is None or not len(r):
            raise MT5Error(f"MT5 has no {tf} history for {base} yet. Try again in a few seconds.")
        return name, bars_from_rates(r, tf)


def _candles(b):
    return [{"time": int(t), "open": o, "high": h, "low": l, "close": c, "volume": v}
            for t, o, h, l, c, v in zip(b.t, b.o.tolist(), b.h.tolist(), b.l.tolist(), b.c.tolist(), b.volume.tolist())]


def chart_payload(app: App, base, tf, parents, parent_for_signals, count):
    now, p = app.monitor.server_now or int(time.time()), app.cfg.strategy
    name, raw = app.bars(base, tf, count + 60)
    done, spec = raw.completed_by(now), app.mt5.spec(name)
    zones, swings, events = [], [], []
    for ptf in parents:
        _, pb = app.bars(base, ptf, app.cfg.monitor.history_bars)
        pb = pb.completed_by(now)
        zs, _ = build_zones(pb, p)
        when = int(pb.close_t[-1]) if len(pb) else 0
        zones += [z.describe(when) for z in zs if z.alive(when)]
    ctx = None
    if parent_for_signals and (parent_for_signals, tf) in COMBOS and len(done) > 40:
        bars = {}
        for t in judge_timeframes(parent_for_signals, tf):
            bars[t] = app.bars(base, t, app.cfg.monitor.history_bars)[1].completed_by(now)
        ctx = SetupContext(base, bars[parent_for_signals], done, bars, p, spec.point)
    if len(done) > 40:
        local = ctx or SetupContext(base, done, done, {}, p, spec.point, ([], []))
        first = max(0, len(done) - count)
        swings = [{"time": s.time, "price": s.price, "kind": s.kind} for s in local.entry_swings if s.index >= first and s.prominence >= p.min_swing_atr]
        if ctx:
            seen = set()
            for j, side in ctx.candidates(p.engine):
                if j < first:
                    continue
                v = ctx.evaluate(j, side)
                if v.status not in ("signal", "blocked"):
                    continue
                s = v.signal
                events.append({"time": int(done.t[j]), "type": "entry" if s else "blocked", "side": side, "note": v.reason})
                if s:
                    if (s.rejection_time, "r") not in seen:
                        seen.add((s.rejection_time, "r"))
                        events.append({"time": s.rejection_time, "type": "rejection", "side": side, "note": f"{s.rvol:.1f}x volume"})
                    if s.sweep_time and (s.sweep_time, "s") not in seen:
                        seen.add((s.sweep_time, "s"))
                        events.append({"time": s.sweep_time, "type": "sweep", "side": side, "note": ""})
    shown = raw.cut(max(0, len(raw) - count), len(raw))
    return {"symbol": base, "name": name, "tf": tf, "digits": spec.digits, "candles": _candles(shown), "zones": zones,
            "swings": swings, "events": events, "volume_kind": raw.volume_kind, "engine": p.engine}


def create_app(core: App, run_monitor=True) -> FastAPI:
    @asynccontextmanager
    async def life(_):
        if run_monitor:
            core.monitor.start()
        yield
        core.execution.stop("The application was closed")
        core.monitor.halt()
        core.research.cancel()
        if run_monitor:
            core.monitor.join(5)
        core.mt5.shutdown()

    api = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)

    @api.middleware("http")
    async def guard(req: Request, call_next):
        # Only this computer's own dashboard page may use the API, not other websites in the browser.
        host = (req.headers.get("host") or "").rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "Forbidden"}, 403)
        if req.url.path.startswith("/api/") and req.url.path != "/api/ping" \
                and not secrets.compare_digest(req.headers.get("x-psr-token", ""), core.token):
            return JSONResponse({"detail": "This page is out of date. Reload it."}, 403)
        res = await call_next(req)
        res.headers["Cache-Control"] = "no-store"
        res.headers["X-Frame-Options"] = "DENY"
        return res

    for kind, code in ((ConfigError, 400), (TradeRefused, 409), (MT5Error, 503)):
        def handler(_, e, code=code):
            return JSONResponse({"detail": str(e)}, code)
        api.add_exception_handler(kind, handler)

    @api.exception_handler(Exception)
    async def oops(_, e):
        log.exception("Request failed", exc_info=e)
        return JSONResponse({"detail": f"Unexpected error: {e}. See data/pure_sr.log."}, 500)

    @api.get("/", response_class=HTMLResponse)
    def index():
        return (WEB / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", core.token)

    @api.get("/api/ping")
    def ping():
        return {"app": "PURE_SR", "started": core.started}

    @api.get("/api/state")
    def state():
        ex, snap = core.execution, core.monitor.snapshot()
        now = snap["server_now"]
        return finite({**snap, "connection": {"ok": core.mt5.connected, "message": core.mt5.message},
                       "live": ex.live, "emergency": ex.emergency, "stop_reason": ex.stop_reason, "armed_account": ex.armed_account,
                       "signals": core.db.signals(40), "signals_today": core.db.signal_count_since(time.time() - 86400),
                       "executions": core.db.executions(60), "alerts": core.db.alerts(80), "engine": core.cfg.strategy.engine,
                       "risk_percent": core.cfg.risk.risk_percent, "risk_money": core.cfg.risk.risk_money, "backtest": core.research.status, "server_now": now})

    @api.get("/api/config")
    def get_config():
        return {"config": core.cfg.to_dict(), "combos": [f"{a}/{b}" for a, b in COMBOS], "engines": ENGINES, "timeframes": TF_ORDER, "pairs": PAIRS}

    @api.post("/api/config")
    def set_config(body: dict):
        new = config_from(body)
        save_config(new)
        core.apply(new)
        return {"ok": True}

    @api.get("/api/symbols")
    def symbols():
        if not core.mt5.ensure():
            raise MT5Error(core.mt5.message)
        return [{"name": n, "group": (p or "").replace("/", "\\").split("\\")[0]} for n, p in sorted(core.mt5.symbol_names().items())]

    @api.get("/api/chart")
    def chart(symbol: str, tf: str, parents: str = "", signals: str = "", count: int = 400):
        ps = [x for x in parents.split(",") if x in TF_SECONDS]
        if tf not in TF_SECONDS:
            raise ConfigError("Unknown timeframe")
        return finite(chart_payload(core, symbol, tf, ps, signals, min(max(count, 100), 1500)))

    # ---- live trading ---------------------------------------------------------------------
    @api.post("/api/live/preflight")
    def preflight():
        return finite(core.execution.preflight(core.monitor.server_now, [n for n in core.monitor.names.values() if n]))

    @api.post("/api/live/start")
    def start_live(body: dict):
        core.execution.start(str(body.get("token", "")), body.get("understood"), str(body.get("phrase", "")), core.monitor.server_now)
        return {"live": core.execution.live}

    @api.post("/api/live/stop")
    def stop_live():
        core.execution.stop()
        return {"live": core.execution.live}

    @api.post("/api/live/emergency")
    def emergency():
        core.execution.emergency_stop()
        return {"live": core.execution.live}

    @api.post("/api/live/emergency/reset")
    def emergency_reset():
        core.execution.reset_emergency()
        return {"live": core.execution.live}

    @api.post("/api/live/close_all")
    def close_all(body: dict):
        return {"results": core.execution.close_all(body.get("confirm"))}

    # ---- backtests ------------------------------------------------------------------------
    @api.post("/api/backtest/start")
    def bt_start(body: dict):
        core.research.start(body)
        return core.research.status

    @api.post("/api/backtest/cancel")
    def bt_cancel():
        core.research.cancel()
        return {"ok": True}

    @api.get("/api/backtest/runs")
    def bt_runs():
        return core.db.runs()

    def _run(rid):
        r = core.db.run(rid)
        if r is None:
            raise HTTPException(404, "That backtest no longer exists")
        return r

    @api.get("/api/backtest/runs/{rid}")
    def bt_run(rid: int):
        return _run(rid)

    @api.get("/api/backtest/runs/{rid}/csv")
    def bt_csv(rid: int):
        trades = _run(rid)["body"].get("trades") or []
        buf = io.StringIO()
        if trades:
            w = csv.DictWriter(buf, fieldnames=list(trades[0]))
            w.writeheader()
            w.writerows(trades)
        return Response(buf.getvalue(), media_type="text/csv")

    @api.get("/api/backtest/runs/{rid}/trade/{n}")
    def bt_trade(rid: int, n: int):
        body = _run(rid)["body"]
        if not 0 <= n < len(body.get("trades") or []):
            raise HTTPException(404, "No such trade")
        t = body["trades"][n]
        sec = TF_SECONDS[t["entry_tf"]]
        end = min(t["exit_time"] + 40 * sec, t["entry_time"] + 1200 * sec)
        name, b = core.bars(body["symbol"], t["entry_tf"], int((end - t["rejection_time"]) / sec) + 200, end)
        keep = b.cut(max(0, int(np.searchsorted(b.t, t["rejection_time"])) - 90), len(b))
        return finite({"trade": t, "candles": _candles(keep), "digits": body["digits"], "symbol": body["symbol"]})

    api.mount("/static", StaticFiles(directory=WEB), name="static")
    return api


def _already_running(port) -> str | None:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return "ours" if b"PURE_SR" in r.read() else "other"
    except OSError:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return None
            except OSError:
                return "other"


def _open_when_ready(port, url):
    for _ in range(60):
        if _already_running(port) == "ours":
            break
        time.sleep(0.5)
    webbrowser.open(url)


def main(mt5=None, open_browser=True):
    DATA_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for h in (logging.handlers.RotatingFileHandler(DATA_DIR / "pure_sr.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"),
              logging.StreamHandler()):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)
    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"\nconfig.json has a problem: {e}\nFix it, or delete config.json to return to the defaults.")
        return 1
    port = cfg.port
    for port in range(cfg.port, cfg.port + 10):
        who = _already_running(port)
        if who == "ours":
            print("PURE S&R is already running. Opening the dashboard.")
            if open_browser:
                webbrowser.open(f"http://127.0.0.1:{port}")
            return 0
        if who is None:
            break
    else:
        print("No free local port was found. Change 'port' in config.json.")
        return 1
    core = App(cfg, mt5)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  PURE S&R dashboard: {url}\n  Mode: SIGNAL ONLY. No orders are sent until you start live trading.\n"
          "  Keep this window open. Close it to stop the program.\n")
    if open_browser:
        threading.Thread(target=_open_when_ready, args=(port, url), daemon=True).start()
    uvicorn.run(create_app(core), host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
