"""Backtest jobs: single runs, comparison experiments, and the sealed out-of-sample test."""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone

import numpy as np

from .backtesting_engine import Costs, run, segment_bounds
from .configuration import ENGINES, TF_SECONDS, ConfigError, judge_timeframes, parse_combo, strategy_from
from .entry_engine import SetupContext
from .market_data import bars_from_rates, drop_coarse_history
from .performance_analytics import adjusted_p, analyse, expectancy_ci, finite, group

log = logging.getLogger("pure_sr")
RVOLS = (1.5, 2.0, 2.5)
WICKS = (("wick_body", 1.0), ("wick_body", 1.5), ("wick_range", 0.40))
WICK_NAMES = {("wick_body", 1.0): "wick/body 1.0", ("wick_body", 1.5): "wick/body 1.5", ("wick_range", .4): "wick 40% of range"}


def _day(text: str) -> int:
    try:
        return int(datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        raise ConfigError("Dates must look like 2025-01-31") from None


class Research:
    def __init__(self, mt5, config, storage):
        self.mt5, self.cfg, self.db = mt5, config, storage
        self._thread, self._cancel, self._lock = None, threading.Event(), threading.Lock()
        self.status = {"state": "idle", "progress": 0, "text": "", "run_id": None, "error": ""}

    # ---- job control ------------------------------------------------------------------
    def start(self, req: dict):
        job = self._parse(req)          # raise input errors before starting
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise ConfigError("A backtest is already running")
            self._cancel.clear()
            self.status = {"state": "running", "progress": 0, "text": "Loading history from MT5", "run_id": None, "error": ""}
            self._thread = threading.Thread(target=self._work, args=(job,), daemon=True, name="backtest")
            self._thread.start()

    def cancel(self):
        self._cancel.set()

    def _say(self, frac, text):
        self.status |= {"progress": round(100 * frac), "text": text}

    def _parse(self, r: dict) -> dict:
        kind = r.get("kind")
        if kind not in ("single", "compare", "test", "pairs"):
            raise ConfigError("Unknown backtest type")
        symbols = r.get("symbols") or []
        combos = r.get("combos") or []
        if not symbols or not combos or (kind not in ("compare", "pairs") and len(symbols) * len(combos) != 1):
            raise ConfigError("Choose an instrument and a timeframe combination")
        for c in combos:
            parse_combo(c)
        start, end = _day(r.get("start")), _day(r.get("end")) + 86400
        if end - start < 14 * 86400:
            raise ConfigError("Choose at least two weeks of history")
        params = strategy_from({**asdict(self.cfg.strategy), **(r.get("strategy") or {})})
        d = self.cfg.backtest
        num = lambda k, default, lo, hi: self._num(r.get(k), default, lo, hi, k)
        return {"kind": kind, "symbols": symbols, "combos": combos, "start": start, "end": end, "params": params,
                "balance": num("balance", d.initial_balance, 10, 1e9), "risk": num("risk_percent", self.cfg.risk.risk_percent, .01, 10),
                "money": num("risk_money", self.cfg.risk.risk_money, 0, 1e6),
                "spread": num("spread_points", d.spread_points, 0, 1e7), "slippage": num("slippage_points", d.slippage_points, 0, 1e6),
                "commission": num("commission_per_lot", d.commission_per_lot, 0, 1000), "use_ticks": bool(r.get("use_ticks", True)),
                "vary": bool(r.get("vary_thresholds", False)), "engines": [e for e in r.get("engines") or ENGINES if e in ENGINES]}

    @staticmethod
    def _num(v, default, lo, hi, name):
        if v is None or v == "":
            return default
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ConfigError(f"{name} must be between {lo:g} and {hi:g}")
        return float(v)

    def _work(self, job):
        t0 = time.time()
        try:
            body = {"compare": self._compare, "pairs": self._pairs}.get(job["kind"], self._single)(job)
            body["seconds"] = round(time.time() - t0, 1)
            body = finite(body)
            rid = self.db.save_run(job["kind"], body["title"], body)
            self.status = {"state": "done", "progress": 100, "text": "Finished", "run_id": rid, "error": ""}
        except InterruptedError:
            self.status = {"state": "cancelled", "progress": 0, "text": "Cancelled", "run_id": None, "error": ""}
        except Exception as e:
            log.exception("Backtest failed")
            self.status = {"state": "failed", "progress": 0, "text": "", "run_id": None, "error": str(e)}

    # ---- data -------------------------------------------------------------------------
    def _load(self, base, combo, start, end, p, cache):
        if not self.mt5.ensure():
            raise RuntimeError(self.mt5.message)
        name = self.mt5.resolve(base)
        if name is None:
            raise RuntimeError(f"{base} is not offered by this broker")
        parent, entry = parse_combo(combo)
        warm = TF_SECONDS[parent] * int((p.zone_max_age + 40) * 1.5)
        out = {}
        for tf in dict.fromkeys((parent, *judge_timeframes(parent, entry), entry)):
            lead = warm if tf != entry else TF_SECONDS[tf] * 700
            key, a = (name, tf), max(start - lead, 0)
            if key not in cache or cache[key][0] > a:
                cache[key] = (a, drop_coarse_history(bars_from_rates(self.mt5.rates_range(name, tf, a, end, self._cancel.is_set), tf)))
            out[tf] = cache[key][1]
        return name, out

    def _context(self, base, combo, bars, end, p, point):
        parent, entry = parse_combo(combo)
        cut = {tf: b.completed_by(end) for tf, b in bars.items()}      # nothing after the segment exists
        if len(cut[parent]) < 40 or len(cut[entry]) < 100:
            raise RuntimeError(f"Not enough {combo} history for {base} in this period")
        return SetupContext(base, cut[parent], cut[entry], cut, p, point)

    @staticmethod
    def typical_spread(bars, spec):
        """Median recorded spread. The live quote is only a fallback: it is unusually wide at weekends."""
        seen = bars.spread[bars.spread > 0]
        return float(np.median(seen)) if len(seen) > len(bars) / 4 else spec.spread_points

    def _costs(self, job, spec, bars):
        return Costs(job["spread"] or self.typical_spread(bars, spec), job["slippage"], job["commission"],
                     self.cfg.risk.max_spread_risk_fraction)

    def _notes(self, job, spec, ctx, entry_tf, first):
        b = ctx.entry
        n = [f"Volume is {'real exchange' if b.volume_kind == 'real' else 'broker tick'} volume"
             + ("." if b.volume_kind == "real" else ", a count of price changes at your broker. It is not centralised market volume."),
             f"Spread: each candle's recorded spread, never less than {job['spread'] or self.typical_spread(b, spec):g} points. "
             f"Slippage {job['slippage']:g} points on market entries and stops. {self._swap_note(spec)}"]
        n.append(f"Trades whose spread would cost more than {self.cfg.risk.max_spread_risk_fraction:.0%} of the risk are skipped, exactly as in live trading.")
        if spec.tick_value_loss:
            n.append("Money values use today's tick value; for pairs not quoted in your account currency they are approximate. R values are not affected.")
        if first > job["start"] + 5 * 86400:
            n.insert(0, f"Your terminal only has {entry_tf} history from {datetime.fromtimestamp(first, timezone.utc):%d %b %Y}, so testing starts there.")
        if entry_tf == "M1":
            n.append("M1 candles hide the order of prices inside them. Ticks settle candles that touch both SL and TP when the broker has them; "
                     "otherwise the stop is assumed to come first.")
        return n

    # ---- single run and sealed test ------------------------------------------------------
    def _single(self, job):
        base, combo, p, d = job["symbols"][0], job["combos"][0], job["params"], self.cfg.backtest
        name, bars = self._load(base, combo, job["start"], job["end"], p, {})
        spec, entry_tf = self.mt5.spec(name), combo.split("/")[1]
        first = max(job["start"], int(bars[entry_tf].t[0]))
        last = min(job["end"], int(bars[entry_tf].close_t[-1]))
        seg = segment_bounds(first, last, d.dev_fraction, d.val_fraction)
        test = job["kind"] == "test"
        a, z = seg["test"] if test else (seg["development"][0], seg["validation"][1])
        self._say(.15, "Building zones")
        ctx = self._context(base, combo, bars, z, p, spec.point)
        ticks = (lambda x, y: self.mt5.ticks(name, x, y)) if job["use_ticks"] else None
        res = run(ctx, spec, p.engine, a, z, job["balance"], job["risk"], self._costs(job, spec, ctx.entry), ticks,
                  lambda f: self._say(.2 + .75 * f, "Simulating trades"), self._cancel.is_set, job["money"])
        stats, notes = analyse(res["trades"], job["balance"]), self._notes(job, spec, ctx, entry_tf, first)
        if test:
            looks = self.db.log_oos(f"{base}|{combo}", json.dumps(asdict(p)))
            stats["segments"] = {"Out-of-sample": group(res["trades"])}
            if looks > 1:
                notes.insert(0, f"This is look number {looks} at out-of-sample data for {base} {combo}. After the first look it "
                                "is no longer truly unseen, so treat the result with less trust.")
        else:
            cut = seg["development"][1]
            stats["segments"] = {"Development": group([t for t in res["trades"] if t.signal_time < cut]),
                                 "Validation": group([t for t in res["trades"] if t.signal_time >= cut])}
            notes.insert(0, f"The newest {100 * (1 - d.dev_fraction - d.val_fraction):.0f}% of the period is sealed and was not used here.")
        fmt = lambda x: datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m-%d")
        return {"title": f"{base} {combo} engine {p.engine}" + (" out-of-sample" if test else ""), "symbol": base, "broker_symbol": name,
                "combo": combo, "engine": p.engine, "engine_name": ENGINES[p.engine], "period": [fmt(a), fmt(z)], "digits": spec.digits,
                "currency": spec.account_currency, "params": asdict(p), "request": {"risk_money": job["money"],
                    "start": fmt(job["start"]), "end": fmt(job["end"] - 86400), "risk_percent": job["risk"], "balance": job["balance"],
                    "spread_points": job["spread"], "slippage_points": job["slippage"], "commission_per_lot": job["commission"],
                    "use_ticks": job["use_ticks"]},
                "stats": stats, "trades": [t.to_dict() for t in res["trades"]], "skipped": res["skipped"],
                "blocked": res["blocked"], "candidates": res["candidates"], "notes": notes, "volume_kind": ctx.entry.volume_kind}

    @staticmethod
    def _swap_note(spec):
        if spec.swap_mode == 0 or not (spec.swap_long or spec.swap_short):
            return "This broker reports no overnight swap for this instrument."
        if spec.swap_money(True, 1, 1, 1) is None:
            return "This broker's swap type is not supported, so overnight swap is NOT included."
        return "Overnight swap is included at today's rates."

    # ---- profit and loss by pair --------------------------------------------------------
    def _pairs(self, job):
        """Money result per instrument over the whole period, one row each, with real lot sizes."""
        p, rows, notes, every = job["params"], [], [], []
        money = job["money"] or job["balance"] * job["risk"] / 100
        for n, base in enumerate(job["symbols"]):
            cache, seen, trades, small, spec, firsts = {}, set(), [], 0, None, []
            for combo in job["combos"]:
                self._say(n / len(job["symbols"]), f"{base} {combo} ({n + 1} of {len(job['symbols'])})")
                try:
                    name, bars = self._load(base, combo, job["start"], job["end"], p, cache)
                    spec, b = self.mt5.spec(name), bars[combo.split("/")[1]]
                    first, last = max(job["start"], int(b.t[0])), min(job["end"], int(b.close_t[-1]))
                    ctx = self._context(base, combo, bars, last, p, spec.point)
                except InterruptedError:
                    raise
                except Exception as e:
                    notes.append(f"{base} {combo} skipped: {e}")
                    continue
                firsts.append(first)
                # A huge balance: only the fixed loss per trade decides the lot size, and nothing compounds.
                res = run(ctx, spec, p.engine, first, last, 1e12, 1, self._costs(job, spec, ctx.entry), None, None, self._cancel.is_set, money)
                small += res["skipped"].get("Minimum lot exceeds the risk limit", 0)
                for t in res["trades"]:
                    key = (t.entry_tf, t.bar_time, t.side)
                    if key not in seen:            # the same candle through two zone timeframes is one trade
                        seen.add(key)
                        trades.append(t)
            if spec is None:
                continue
            a = analyse(trades, 1e6)
            every += trades
            rows.append({"symbol": base, "trades": a["trades"], "wins": a.get("wins", 0), "losses": a.get("losses", 0), "win_rate": a["win_rate"],
                         "profit": a.get("gross_profit", 0), "loss": a.get("gross_loss", 0), "net": a["net"], "avg_r": a["avg_r"],
                         "profit_factor": a["profit_factor"], "ci_low": a.get("ci_low"), "ci_high": a.get("ci_high"),
                         "drawdown": a.get("max_drawdown", 0), "swap": a.get("swap_total", 0), "too_small": small,
                         "nights": sum(int(t.exit_time // 86400 - t.entry_time // 86400) for t in trades), "avg_lots": float(np.mean([t.lots for t in trades])) if trades else 0,
                         "swap_mode": spec.swap_mode, "swap_long": spec.swap_long, "swap_short": spec.swap_short, "tick_value": spec.tick_value_loss, "point": spec.point, "tick_size": spec.tick_size,
                         "buys": sum(t.side == "BUY" for t in trades), "by_side": {s: [sum(t.side == s for t in trades), sum(t.pnl for t in trades if t.side == s), sum(t.swap for t in trades if t.side == s)] for s in ("BUY", "SELL")},
                         "from": datetime.fromtimestamp(min(firsts), timezone.utc).strftime("%Y-%m-%d") if firsts else ""})
        if not rows:
            raise RuntimeError(" ".join(notes) or "Nothing could be tested")
        rows.sort(key=lambda r: -r["net"])
        total = analyse(every, 1e6)
        keep = ("trades", "wins", "losses", "win_rate", "gross_profit", "gross_loss", "net", "avg_r", "profit_factor", "ci_low", "ci_high", "max_drawdown", "swap_total")
        return {"title": f"Profit and loss by pair, engine {p.engine}", "rows": rows, "total": {k: total.get(k) for k in keep}, "verdict": total["verdict"],
                "money": money, "currency": spec.account_currency, "combos": job["combos"], "engine": p.engine, "engine_name": ENGINES[p.engine],
                "notes": notes + [f"Every trade risks at most {money:g} {spec.account_currency} at the stop loss. Lots are rounded down; if the smallest lot would lose more, the trade is skipped.",
                                  "Results are added up without compounding. Spread, slippage and overnight swap are included.",
                                  "A pair that made money in the past is not proven to keep doing so. Check the 95% range: if it includes zero, the result may be luck."]}

    # ---- experiments --------------------------------------------------------------------
    def _compare(self, job):
        p0, d, rows, notes = job["params"], self.cfg.backtest, [], []
        variants = []
        for e in job["engines"]:
            for rv in (RVOLS if job["vary"] and e != "B" else (p0.rvol_threshold,)):
                for mode, ratio in (WICKS if job["vary"] else ((None, None),)):
                    q = replace(p0, engine=e, rvol_threshold=rv)
                    if mode:
                        q = replace(q, wick_mode=mode, **({"wick_body_ratio": ratio} if mode == "wick_body" else {"wick_range_ratio": ratio}))
                    variants.append(q)
        total, done = len(job["symbols"]) * len(job["combos"]) * len(variants), 0
        for base in job["symbols"]:
            cache = {}
            for combo in job["combos"]:
                self._say(done / total, f"{base} {combo}: loading")
                try:
                    name, bars = self._load(base, combo, job["start"], job["end"], p0, cache)
                    spec, etf = self.mt5.spec(name), combo.split("/")[1]
                    first, last = max(job["start"], int(bars[etf].t[0])), min(job["end"], int(bars[etf].close_t[-1]))
                    seg = segment_bounds(first, last, d.dev_fraction, d.val_fraction)
                    ctx = self._context(base, combo, bars, seg["validation"][1], p0, spec.point)
                except InterruptedError:
                    raise
                except Exception as e:
                    notes.append(f"{base} {combo} skipped: {e}")
                    done += len(variants)
                    continue
                for q in variants:
                    self._say(done / total, f"{base} {combo} engine {q.engine} ({done + 1} of {total})")
                    c = ctx.with_params(q)
                    res = run(c, spec, q.engine, seg["development"][0], seg["validation"][1], job["balance"], job["risk"],
                              self._costs(job, spec, ctx.entry), None, None, self._cancel.is_set, job["money"])
                    cut = seg["development"][1]
                    dev = [t for t in res["trades"] if t.signal_time < cut]
                    val = [t for t in res["trades"] if t.signal_time >= cut]
                    g = group(dev)
                    if len(dev) >= 2:
                        lo, hi, tail = expectancy_ci(np.array([t.r for t in dev]), 2000, when=[t.signal_time for t in dev])
                        g |= {"ci_low": lo, "ci_high": hi, "p": max(tail, 1 / 2000)}
                    rows.append({"symbol": base, "combo": combo, "engine": q.engine, "rvol": None if q.engine == "B" else q.rvol_threshold,
                                 "wick": WICK_NAMES.get((q.wick_mode, q.wick_body_ratio if q.wick_mode == "wick_body" else q.wick_range_ratio),
                                                        f"{q.wick_mode} {q.wick_body_ratio if q.wick_mode == 'wick_body' else q.wick_range_ratio:g}"),
                                 "dev": g, "val": group(val),
                                 "strategy": {k: getattr(q, k) for k in ("engine", "rvol_threshold", "wick_mode", "wick_body_ratio", "wick_range_ratio")}})
                    done += 1
        if not rows:
            raise RuntimeError(" ".join(notes) or "Nothing could be tested")
        for r in rows:
            r["dev"]["p_adjusted"] = adjusted_p(r["dev"].get("p", 1.0), len(rows))
            dv, vl = r["dev"], r["val"]
            r["finding"] = ("Too few trades" if dv["trades"] < 30 else
                            "Holds up so far" if dv["p_adjusted"] < .05 and (vl["avg_r"] or -1) > 0 and vl["trades"] >= 20 else
                            "Lost money" if dv.get("ci_high", 0) < 0 else "Not proven")
        rows.sort(key=lambda r: (r["dev"]["trades"] >= 30, r["dev"]["avg_r"] if r["dev"]["avg_r"] is not None else -9), reverse=True)
        good = sum(r["finding"] == "Holds up so far" for r in rows)
        return {"title": f"{len(rows)} variants on {', '.join(job['symbols'])}", "rows": rows, "notes": notes, "tried": len(rows), "passed": good,
                "request": {"symbols": job["symbols"], "combos": job["combos"]},
                "summary": (f"{good} of {len(rows)} variants stayed positive in validation and passed the correction for multiple testing. "
                            if good else f"None of the {len(rows)} variants showed a proven positive expectancy after costs. ")
                + "With many variants the best one often wins by luck, so significance is adjusted for the number tried."}
