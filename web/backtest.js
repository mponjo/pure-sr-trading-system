"use strict";
let btSeen = null, btRun = null, eqChart = null, tradeChart = null;
const pct = v => v == null ? "–" : `${num(v, 1)}%`, rr = v => v == null ? "–" : signed(v, 3);
function btForm() {
  const c = CFG.config, d = new Date(), iso = x => x.toISOString().slice(0, 10), from = new Date(d); from.setFullYear(d.getFullYear() - 1);
  const f = ["engine", "rvol_threshold", "wick_mode", "wick_body_ratio", "wick_range_ratio", "engulf_mode", "max_bars_to_engulf", "sl_mode", "min_rr"];
  const defs = FIELDS["Entry rules"][1].filter(x => f.includes(x[0]));
  $("#bt-form").innerHTML = `<fieldset><legend>Market and period</legend>
    <label class="field">Instrument<select name="symbol">${c.symbols.map(s => `<option>${esc(s)}</option>`).join("")}</select></label>
    <label class="field">Zone / entry timeframe<select name="combo">${CFG.combos.map(x => `<option ${x === c.combos[0] ? "selected" : ""}>${x}</option>`).join("")}</select></label>
    <label class="field">From<input type="date" name="start" value="${iso(from)}" required></label><label class="field">To<input type="date" name="end" value="${iso(d)}" required></label></fieldset>
  <fieldset><legend>Rules</legend>${defs.map(x => field("strategy", x, c.strategy[x[0]], "bt:")).join("")}${FIELDS["Trading session"][1].map(x => field("strategy", x, c.strategy[x[0]], "bt:")).join("")}</fieldset>
  <fieldset><legend>Money and costs</legend>
    <label class="field">Starting balance<input type="number" step="any" name="balance" value="${c.backtest.initial_balance}" required></label>
    <label class="field">Loss at SL per trade, money<input type="number" step="any" name="risk_money" value="${c.risk.risk_money}" required><small>0 uses the percentage</small></label>
    <label class="field">Risk per trade, %<input type="number" step="any" name="risk_percent" value="${c.risk.risk_percent}" required></label>
    <label class="field">Minimum spread, points<input type="number" step="any" name="spread_points" value="${c.backtest.spread_points}" required><small>0 uses the typical recorded spread</small></label>
    <label class="field">Slippage, points<input type="number" step="any" name="slippage_points" value="${c.backtest.slippage_points}" required></label>
    <label class="field">Commission per lot, round turn<input type="number" step="any" name="commission_per_lot" value="${c.backtest.commission_per_lot}" required></label>
    <label class="picks"><span><input type="checkbox" name="use_ticks" checked> Use ticks when one candle hits both SL and TP</span></label></fieldset>
  <div class="actions"><button class="go" type="submit">START BACKTEST</button><button type="button" id="bt-pairs">Profit and loss by pair</button><button type="button" id="bt-compare">Compare engines A to D</button><select id="bt-runs" aria-label="Earlier results" style="width:auto;max-width:330px"></select></div>`;
  $("#bt-form").onsubmit = e => { e.preventDefault(); launch("single"); };
  $("#bt-compare").onclick = compareDialog; $("#bt-pairs").onclick = pairsDialog; $("#bt-runs").onchange = e => e.target.value && showRun(+e.target.value); listRuns();
}
function request(kind) {
  const f = $("#bt-form"), v = n => f.elements[n].value, s = readForm(f, { strategy: CFG.config.strategy }, "bt:").strategy;
  return { kind, symbols: [v("symbol")], combos: [v("combo")], start: v("start"), end: v("end"), strategy: s, balance: +v("balance"), risk_percent: +v("risk_percent"), risk_money: +v("risk_money"), spread_points: +v("spread_points"), slippage_points: +v("slippage_points"), commission_per_lot: +v("commission_per_lot"), use_ticks: f.elements.use_ticks.checked };
}
async function launch(kind, extra = {}) {
  $("#bt-error").hidden = true;
  try { await api("/api/backtest/start", { ...request(kind), ...extra }); btSeen = "running"; $("#bt-progress").hidden = false; $("#bt-progress").scrollIntoView({ block: "center" }); }
  catch (e) { $("#bt-error").hidden = false; $("#bt-error").textContent = e.message; $("#bt-error").scrollIntoView({ block: "center" }); throw e; }
}
$("#bt-cancel").onclick = () => api("/api/backtest/cancel", {});
function btStatus(s) {
  const run = s.state === "running"; $("#bt-progress").hidden = !run;
  if (run) { $("#bt-progress progress").value = s.progress; $("#bt-progress span").textContent = `${s.text} (${s.progress}%)`; }
  if (btSeen === "running" && !run) { if (s.state === "done") { listRuns(); showRun(s.run_id); } if (s.state === "failed") { $("#bt-error").hidden = false; $("#bt-error").textContent = s.error; } }
  btSeen = s.state;
}
async function listRuns() { try { const r = await api("/api/backtest/runs"); $("#bt-runs").innerHTML = `<option value="">Earlier results</option>` + r.map(x => `<option value="${x.id}">${clock(x.created)}  ${esc(x.title)}</option>`).join(""); } catch { } }
function compareDialog() {
  const c = CFG.config, box = (n, list, on) => `<div class="picks">${list.map(x => `<label><input type="checkbox" name="${n}" value="${esc(x)}" ${on.includes(x) ? "checked" : ""}>${esc(x)}</label>`).join("")}</div>`;
  ask(`<h2>Compare entry engines</h2><p>Runs every engine separately with the rules and costs from the form.</p><h3>Instruments</h3>${box("s", c.symbols, [$("#bt-form").elements.symbol.value])}<h3>Zone / entry timeframes</h3>${box("c", CFG.combos, c.combos)}
  <label class="agree"><input type="checkbox" id="vary"><span>Also test volume 1.5, 2.0 and 2.5 with all three wick rules. Much slower.</span></label><div class="actions"><button type="button" data-cancel>Cancel</button><button type="submit" class="go">Compare</button></div>`,
    () => launch("compare", { symbols: $$("[name=s]:checked", dlg).map(x => x.value), combos: $$("[name=c]:checked", dlg).map(x => x.value), vary_thresholds: $("#vary").checked }));
}
function pairsDialog() {
  const c = CFG.config, box = (n, list, on) => `<div class="picks">${list.map(x => `<label><input type="checkbox" name="${n}" value="${esc(x)}" ${on.includes(x) ? "checked" : ""}>${esc(x)}</label>`).join("")}</div>`, all = [...new Set([...c.symbols, ...CFG.pairs])];
  ask(`<h2>Profit and loss by pair</h2><p>Uses the engine, dates and costs from the form.</p><h3>Instruments</h3>${box("s", all, all)}<h3>Zone / entry timeframes</h3>${box("c", CFG.combos, c.combos)}
  <div class="actions"><button type="button" data-cancel>Cancel</button><button type="submit" class="go">Test pairs</button></div>`, () => launch("pairs", { symbols: $$("[name=s]:checked", dlg).map(x => x.value), combos: $$("[name=c]:checked", dlg).map(x => x.value) }));
}
function showPairs(run) {
  const b = run.body, t = b.total, v = b.verdict, row = (n, r) => `<tr><td><b>${esc(n)}</b></td><td class="n">${signed(r.net)}</td><td class="n pos">+${num(r.profit)}</td><td class="n neg">-${num(r.loss)}</td><td class="n">${r.trades}</td><td class="n">${r.wins}</td><td class="n">${r.losses}</td><td class="n">${pct(r.win_rate)}</td><td class="n">${rr(r.avg_r)}</td><td class="n">${r.ci_low == null ? "–" : `${num(r.ci_low)} to ${num(r.ci_high)}`}</td><td class="n">${num(r.drawdown)}</td><td class="n" title="${r.swap_long == null ? "" : `Broker rate per night: buy ${r.swap_long}, sell ${r.swap_short}`}">${signed(r.swap)}</td><td class="n">${r.too_small ?? ""}</td><td>${esc(r.from ?? "")}</td></tr>`;
  $("#bt-result").innerHTML = `<div class="row-head"><h2>${esc(b.title)}</h2><span class="dim">${esc(b.engine_name)}, ${b.combos.map(esc).join(", ")}, ${num(b.money)} ${esc(b.currency)} risk per trade, took ${b.seconds} s</span></div>
  <div class="note ${v.level === "positive" ? "good" : v.level === "negative" ? "bad" : "warn"}">All pairs together: ${esc(v.text)}</div>
  <div class="scroll">${table(["Pair", `#Net, ${esc(b.currency)}`, "#Profit", "#Loss", "#Trades", "#Won", "#Lost", "#Win rate", "#Average R", "#95% range", "#Worst drop", "#Swap", "#Skipped, lot too big", "Data from"], [...b.rows.map(r => row(r.symbol, r)), row("Total", { ...t, profit: t.gross_profit, loss: t.gross_loss, drawdown: t.max_drawdown, swap: t.swap_total })], "None")}</div>
  <ul class="notes">${b.notes.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
}
async function showRun(id) {
  const r = await api(`/api/backtest/runs/${id}`); btRun = r; eqChart?.remove(); eqChart = null; tradeChart?.destroy(); tradeChart = null;
  r.kind === "compare" ? showCompare(r) : r.kind === "pairs" ? showPairs(r) : showSingle(r); $("#bt-result").scrollIntoView({ block: "start" });
}
const groupRows = o => Object.entries(o).map(([k, g]) => `<tr><td>${esc(k)}</td><td class="n">${g.trades}</td><td class="n">${pct(g.win_rate)}</td><td class="n">${rr(g.avg_r)}</td><td class="n">${num(g.profit_factor)}</td><td class="n">${signed(g.net)}</td></tr>`);
const groupTable = (t, o) => `<div><h3>${t}</h3><div class="scroll">${table(["", "#Trades", "#Win rate", "#Average R", "#Profit factor", "#Net"], groupRows(o), "None")}</div></div>`;
const counts = (t, o) => { const e = Object.entries(o).sort((a, b) => b[1] - a[1]); return `<div><h3>${t}</h3>${table(["Reason", "#Count"], e.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="n">${v}</td></tr>`), "None")}</div>`; };
function showSingle(run) {
  const b = run.body, s = b.stats, v = s.verdict, test = run.kind === "test", n = s.trades;
  const items = n ? [["Total trades", n], ["Winning", s.wins], ["Losing", s.losses], ["Win rate", pct(s.win_rate)], ["Net profit", signed(s.net)], ["Return", pct(s.return_pct)], ["Gross profit", num(s.gross_profit)], ["Gross loss", num(s.gross_loss)], ["Profit factor", num(s.profit_factor)],
    ["Average R", rr(s.avg_r)], ["Before costs", rr(s.before_cost_r)], ["Cost per trade", s.cost_r == null ? "–" : `${num(s.cost_r, 3)} R`], ["Win rate needed", pct(s.breakeven_win_rate)], ["Average win / loss", s.avg_win_r == null ? "–" : `${num(s.avg_win_r)} / ${num(s.avg_loss_r)} R`], ["95% range of average R", `${num(s.ci_low)} to ${num(s.ci_high)}`], ["Expected value per trade", signed(s.expectancy_money)], ["Maximum drawdown", `${num(s.max_drawdown)} (${pct(s.max_drawdown_pct)})`], ["Longest win streak", s.max_consecutive_wins], ["Longest loss streak", s.max_consecutive_losses],
    ["Average duration", `${num(s.avg_duration_hours, 1)} h`], ["Spread cost", num(s.spread_cost)], ["Slippage cost", num(s.slippage_cost)], ["Commission", num(s.commission_cost)], ["Overnight swap", signed(s.swap_total)], ["SL and TP in one candle", `${s.ambiguous_tick + s.ambiguous_assumed} (${s.ambiguous_tick} by ticks)`]] : [];
  $("#bt-result").innerHTML = `<div class="row-head"><h2>${esc(b.title)}</h2><span class="dim">${b.period[0]} to ${b.period[1]}, ${esc(b.currency)}, took ${b.seconds} s</span></div>
  <div class="note ${v.level === "positive" ? "good" : v.level === "negative" ? "bad" : "warn"}">${esc(v.text)}</div>
  ${n ? `<dl class="stats">${items.map(([k, x]) => `<div><dt>${k}</dt><dd>${x}</dd></div>`).join("")}</dl><h3>Balance after each trade, and drawdown from its peak (%)</h3><div class="chart eq" id="eq"></div>` : `<p class="empty">No trade met every rule. The tables below show what stopped the candidates.</p>`}
  <div class="cols">${groupTable("Period", s.segments)}${n ? groupTable("Direction", s.by_side) + groupTable("Session, broker time", s.by_session) + groupTable("Timeframes", s.by_combo) : ""}${counts("Blocked by higher timeframes", b.blocked)}${counts("Rejected by the rules", b.skipped)}</div>
  ${test ? "" : `<div class="note"><b>Final out-of-sample test.</b> Run this once, after you have finished choosing rules. It uses the sealed newest part of the period. <button type="button" id="bt-oos">Open the sealed test</button></div>`}
  <ul class="notes">${b.notes.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
  ${n ? `<div class="row-head"><h2>Trades</h2><button class="quiet" id="bt-csv">Download CSV</button><span class="dim">Click a trade to see it on the chart</span></div><div id="trade-view"></div>
  <div class="scroll" style="max-height:420px">${table(["Entry, broker time", "Side", "Zone", "#Entry", "#SL", "#TP", "#Exit", "Result", "#Lots", "#R", "#Profit"], b.trades.map((t, i) => `<tr data-i="${i}" tabindex="0"><td>${when(t.entry_time)}</td><td class="${tone(t.side)}">${t.side}</td><td>${esc(t.zone_label)}${t.swept ? ", swept" : ""}</td><td class="n">${num(t.entry, b.digits)}</td><td class="n">${num(t.sl, b.digits)}</td><td class="n">${num(t.tp, b.digits)}</td><td class="n">${num(t.exit, b.digits)}</td><td>${t.exit_reason === "END" ? "Closed at end" : t.exit_reason}${t.ambiguous ? ` (${esc(t.ambiguous)})` : ""}</td><td class="n">${t.lots}</td><td class="n">${signed(t.r)}</td><td class="n">${signed(t.pnl)}</td></tr>`), "")}</div>` : ""}`;
  if (n) {
    const by = new Map(); s.curve.forEach(p => by.set(p.t, p)); const pts = [...by.values()];
    eqChart = LC.createChart($("#eq"), baseOptions);
    const e = eqChart.addSeries(LC.LineSeries, { color: C.buy, lineWidth: 2, priceLineVisible: false }), d = eqChart.addSeries(LC.AreaSeries, { lineColor: C.sell, topColor: "#e5605a10", bottomColor: "#e5605a55", lineWidth: 2, priceLineVisible: false, invertFilledArea: true, priceFormat: { type: "custom", formatter: x => `${x.toFixed(1)}%` } }, 1);
    e.setData(pts.map(p => ({ time: p.t, value: p.equity }))); d.setData(pts.map(p => ({ time: p.t, value: p.drawdown })));
    eqChart.panes()[0].setStretchFactor(2.4); eqChart.panes()[1].setStretchFactor(1); eqChart.timeScale().fitContent();
    const tb = $("#bt-result tbody tr[data-i]").closest("tbody"), go = ev => { const tr = ev.target.closest("tr[data-i]"); if (tr) viewTrade(run.id, +tr.dataset.i); }; tb.onclick = go; tb.onkeydown = ev => ev.key === "Enter" && go(ev);
    $("#bt-csv").onclick = async () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([await api(`/api/backtest/runs/${run.id}/csv`)], { type: "text/csv" })); a.download = `${b.title.replace(/[^\w-]+/g, "_")}.csv`; a.click(); };
  }
  if (!test) $("#bt-oos").onclick = () => ask(`<h2>Open the sealed test data?</h2><p>It is only truly unseen the first time. Do this when your rules are final. Each look is counted.</p><div class="actions"><button type="button" data-cancel>Not yet</button><button type="submit" class="go">Run the final test</button></div>`,
    () => api("/api/backtest/start", { kind: "test", symbols: [b.symbol], combos: [b.combo], strategy: b.params, ...b.request }).then(() => { btSeen = "running"; }));
}
async function viewTrade(id, i) {
  const box = $("#trade-view"); tradeChart?.destroy(); tradeChart = null; box.innerHTML = `<div class="chart" id="tc"><p class="empty">Loading candles</p></div>`; box.scrollIntoView({ block: "start" });
  try {
    const d = await api(`/api/backtest/runs/${id}/trade/${i}`), t = d.trade; $("#tc").innerHTML = "";
    tradeChart = new PriceChart($("#tc")); tradeChart.data(d.candles, d.digits, false);
    const sup = t.side === "BUY", win = t.pnl > 0;
    tradeChart.setBoxes([{ bottom: t.zone_bottom, top: t.zone_top, from: t.zone_from, support: sup, color: sup ? C.buy : C.sell, alpha: .22, label: t.zone_label, left: true },
      { bottom: Math.min(t.entry, t.tp), top: Math.max(t.entry, t.tp), from: t.entry_time, to: t.exit_time, color: C.buy, alpha: .16 }, { bottom: Math.min(t.entry, t.sl), top: Math.max(t.entry, t.sl), from: t.entry_time, to: t.exit_time, color: C.sell, alpha: .16 }]);
    tradeChart.setLines([{ price: t.entry, color: C.ink, title: "Entry" }, { price: t.sl, color: C.sell, title: "SL", dash: 1 }, { price: t.tp, color: C.buy, title: "TP", dash: 1 }]);
    const ev = [{ time: t.rejection_time, type: "rejection", side: t.side }]; if (t.engine !== "C") ev.push({ time: t.bar_time, type: "entry", side: t.side }); if (t.sweep_time && t.sweep_time !== t.rejection_time) ev.push({ time: t.sweep_time, type: "sweep", side: t.side });
    const ex = [...d.candles].reverse().find(c => c.time < t.exit_time);
    const marks = eventMarks(ev); if (ex) marks.push({ time: ex.time, position: sup ? "aboveBar" : "belowBar", color: win ? C.buy : C.sell, shape: "circle", text: `Exit ${t.exit_reason} ${t.r > 0 ? "+" : ""}${t.r.toFixed(2)}R` });
    tradeChart.setMarks(marks); const k = d.candles.findIndex(c => c.time >= t.rejection_time); const z = d.candles.findIndex(c => c.time >= t.exit_time);
    tradeChart.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, k - 45), to: Math.max(k + 35, (z < 0 ? d.candles.length : z) + 15) });
  } catch (e) { $("#tc").innerHTML = `<p class="empty">${esc(e.message)}</p>`; }
}
function showCompare(run) {
  const b = run.body;
  $("#bt-result").innerHTML = `<div class="row-head"><h2>${esc(b.title)}</h2><span class="dim">took ${b.seconds} s</span></div><div class="note ${b.passed ? "good" : "warn"}">${esc(b.summary)}</div>
  <div class="scroll" style="max-height:600px">${table(["Instrument", "Zone / entry", "Engine", "Volume", "Wick rule", "#Dev trades", "#Win rate", "#Average R", "#95% range", "#Profit factor", "#Validation trades", "#Validation R", "Finding", ""], b.rows.map((r, i) => `<tr><td><b>${esc(r.symbol)}</b></td><td>${esc(r.combo)}</td><td title="${esc(CFG.engines[r.engine])}">${r.engine}</td><td>${r.rvol ? `${num(r.rvol, 1)}x` : "off"}</td><td>${esc(r.wick)}</td><td class="n">${r.dev.trades}</td><td class="n">${pct(r.dev.win_rate)}</td><td class="n">${rr(r.dev.avg_r)}</td><td class="n">${r.dev.ci_low == null ? "–" : `${num(r.dev.ci_low)} to ${num(r.dev.ci_high)}`}</td><td class="n">${num(r.dev.profit_factor)}</td><td class="n">${r.val.trades}</td><td class="n">${rr(r.val.avg_r)}</td><td>${esc(r.finding)}</td><td><button class="quiet" data-load="${i}" title="Load these rules into the form">Use</button></td></tr>`), "Nothing to show")}</div>
  <ul class="notes">${Object.entries(CFG.engines).map(([k, v]) => `<li>Engine ${k}: ${esc(v)}</li>`).join("")}<li>Development is the oldest part of the period, validation the next. The newest part stays sealed.</li>${b.notes.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
  $$("[data-load]").forEach(x => x.onclick = () => { const r = b.rows[+x.dataset.load], f = $("#bt-form").elements; f.symbol.value = r.symbol; f.combo.value = r.combo; for (const [k, v] of Object.entries(r.strategy)) if (f[`bt:strategy.${k}`]) f[`bt:strategy.${k}`].value = v; $("#bt-form").scrollIntoView({ behavior: "auto" }); });
}
