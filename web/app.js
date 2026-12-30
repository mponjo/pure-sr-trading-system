"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const TOKEN = $("meta[name=psr-token]").content;
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v, d = 2) => v === null || v === undefined || !isFinite(v) ? "–" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const signed = (v, d = 2) => v === null || v === undefined ? "–" : `<span class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : ""}${num(v, d)}</span>`;
const when = t => t ? new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ") : "–";     // broker time
const clock = t => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
async function api(path, body) {
  const r = await fetch(path, { method: body === undefined ? "GET" : "POST", headers: { "x-psr-token": TOKEN, ...(body === undefined ? {} : { "content-type": "application/json" }) }, body: body === undefined ? undefined : JSON.stringify(body) });
  const type = r.headers.get("content-type") || "", out = type.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof out.detail === "string" ? out.detail : "The request failed. See data/pure_sr.log.");
  return out;
}
function setHTML(el, html) { if (el._h !== html) { el.innerHTML = html; el._h = html; } }
const table = (heads, rows, empty) => rows.length ? `<table><thead><tr>${heads.map(h => `<th class="${h[0] === "#" ? "n" : ""}">${h.replace("#", "")}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>` : `<p class="empty">${empty}</p>`;

let S = null, CFG = null, sel = null, main = null, chartTf = null, zoneTfs = new Set(), chartKey = "", chartAt = 0, chartBusy = false, lastAlert = null;

/* ---------- state polling ---------- */
async function poll() {
  try { S = await api("/api/state"); render(); }
  catch (e) { $("#conn").className = "conn off"; $("#conn").innerHTML = `<b>Program not answering</b>${esc(e.message === "Failed to fetch" ? "Start it again with START.bat" : e.message)}`; }
  setTimeout(poll, 1000);
}
function render() {
  const c = S.connection, a = S.account;
  document.body.classList.toggle("live", S.live);
  $("#conn").className = "conn" + (c.ok ? "" : " off");
  setHTML($("#conn"), c.ok && a ? `<b>MT5 connected</b>${esc(a.type)} ${esc(a.login)}, ${esc(a.server)}` : `<b>MT5 not connected</b>`);
  setHTML($("#account"), a ? [["Balance", num(a.balance)], ["Equity", num(a.equity)], ["Floating P/L", signed(a.profit)],
    ["Today (this app)", signed(S.pl?.day)], ["This week", signed(S.pl?.week)], ["Positions", (S.positions || []).length], ["Signals, 24 h", S.signals_today]]
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("") : "");
  setHTML($("#mode-label"), S.live ? `<b>LIVE TRADING</b><span>Real orders may be sent, ${S.risk_money ? num(S.risk_money) + " " + esc(a?.currency) : num(S.risk_percent, 2) + "%"} risk each</span>` : `<b>Signal only</b><span>${esc(S.stop_reason || "No orders are sent")}</span>`);
  $("#btn-live").hidden = S.live; $("#btn-stop").hidden = !S.live; $("#btn-live").disabled = !c.ok || S.emergency;
  const errs = Object.entries(S.errors || {}).map(([k, v]) => `${esc(k)}: ${esc(v)}`);
  const msg = !c.ok ? esc(c.message) : S.emergency ? `Emergency stop is active. No orders can be sent. <button id="reset-em">Reset emergency stop</button>` : errs.join(". ");
  $("#banner").hidden = !msg; setHTML($("#banner"), msg);
  setHTML($("#cycle"), S.server_now ? `Broker time ${when(S.server_now)}, scan took ${S.cycle_ms} ms` : "Waiting for the first scan");
  renderScan(); renderTrading(); renderAlerts(); liveChart();
  if (window.btStatus) btStatus(S.backtest);
}
const tone = side => side === "BUY" ? "buy" : side === "SELL" ? "sell" : "dim";
function renderScan() {
  const rows = S.rows || [];
  if (!sel && rows.length) select(rows[0], false);
  const f = (v, r) => v == null ? "–" : num(v, r.digits);
  setHTML($("#scan tbody"), rows.map((r, i) => {
    const z = r.zone, hue = r.side === "BUY" ? "var(--buyfill)" : "var(--sellfill)", on = r.signal !== undefined || r.entry != null;
    const labelCls = /BREAKOUT|CONFLICT/.test(r.label || "") && !/FAILED/.test(r.label) ? "sell" : "dim";
    return `<tr data-i="${i}" tabindex="0" class="${sel && sel.symbol === r.symbol && sel.combo === r.combo ? "sel" : ""}">
    <td><b>${esc(r.symbol)}</b></td><td class="n">${f(r.bid, r)}</td><td>${esc(r.parent)} / ${esc(r.entry_tf)}</td>
    <td>${z ? `<span class="${tone(r.side)}">${esc(z.kind)}</span> ${num(z.bottom, r.digits)} – ${num(z.top, r.digits)}<small>${z.major ? "Major, " : ""}${z.touches} touch${z.touches === 1 ? "" : "es"}${z.equal ? (z.kind === "Support" ? ", equal lows" : ", equal highs") : ""}</small>` : "–"}</td>
    <td class="${tone(r.side)}">${z ? r.side : "–"}</td><td class="n">${z ? f(r.distance, r) : "–"}</td>
    <td>${z ? `<div class="gauge" style="--c:${hue}"><span><i></i><u style="left:${(r.proximity * .53).toFixed(1)}px"></u></span><em>${num(r.proximity, 0)}%</em></div>` : "–"}</td>
    <td>${r.volume ? `<span class="${r.volume.high ? "wait" : "dim"}">${num(r.volume.rvol, 1)}x ${r.volume.high ? "high" : "normal"}</span><small>${r.volume_kind} volume</small>` : "–"}</td>
    <td><span class="steps ${r.steps >= 4 ? "full" : ""}" style="--c:${hue}" title="${r.steps} of 5 steps complete">${[1, 2, 3, 4, 5].map(k => `<i class="${k <= r.steps ? "on" : ""}"></i>`).join("")}</span><b>${esc(r.status)}</b><small>${r.label ? `<span class="${labelCls}">${esc(r.label)}</span>. ` : ""}${esc(r.note)}${r.size_note ? ` ${esc(r.size_note)}` : ""}</small></td>
    <td class="n">${on ? f(r.entry, r) : "–"}</td><td class="n">${on ? f(r.sl, r) : "–"}</td><td class="n">${on ? f(r.tp, r) : "–"}</td><td class="n">${on ? num(r.rr, 2) : "–"}</td>
    <td class="n">${on ? `${r.lots || "0"}<small>risk ${num(r.risk_money)}<br>reward ${num(r.reward_money)}</small>` : "–"}</td></tr>`;
  }).join("") || `<tr><td colspan="14" class="empty">${S.connection.ok ? "Loading price history. The first scan can take a minute." : "Open MetaTrader 5 and log in. Scanning starts by itself."}</td></tr>`);
}
function renderTrading() {
  const p = S.positions || [];
  setHTML($("#positions"), table(["Instrument", "Side", "#Lots", "#Entry", "#Now", "#SL", "#TP", "#At risk", "#Profit", "Opened"], p.map(x => `<tr><td><b>${esc(x.symbol)}</b></td><td class="${tone(x.side)}">${x.side}</td><td class="n">${x.lots}</td><td class="n">${num(x.entry, x.digits)}</td><td class="n">${num(x.price, x.digits)}</td><td class="n">${x.sl ? num(x.sl, x.digits) : '<span class="neg">none</span>'}</td><td class="n">${x.tp ? num(x.tp, x.digits) : "–"}</td><td class="n">${num(x.risk)}</td><td class="n">${signed(x.profit)}</td><td>${when(x.time)}</td></tr>`), "No open positions."));
  $("#btn-close-all").hidden = !p.length;
  setHTML($("#signals"), table(["Broker time", "Instrument", "Side", "Zone / entry", "Zone", "#Entry", "#SL", "#TP", "#R:R", "Volume", "Sweep"], (S.signals || []).map(x => `<tr><td>${when(x.time)}</td><td><b>${esc(x.symbol)}</b></td><td class="${tone(x.side)}">${x.side}</td><td>${esc(x.combo)}, engine ${esc(x.engine)}</td><td>${esc(x.zone)}</td><td class="n">${num(x.entry, x.digits)}</td><td class="n">${num(x.sl, x.digits)}</td><td class="n">${num(x.tp, x.digits)}</td><td class="n">${num(x.rr)}</td><td>${num(x.rvol, 1)}x</td><td>${x.swept ? "Yes" : "No"}</td></tr>`), "No confirmed signals yet. They appear here when a volume rejection is followed by a separate engulfing candle at a zone."));
  setHTML($("#executions"), table(["Time", "Instrument", "Side", "Result", "#Lots", "#Price", "#SL", "#TP", "Ticket", "Detail"], (S.executions || []).map(x => `<tr><td>${clock(x.created)}</td><td><b>${esc(x.symbol)}</b></td><td class="${tone(x.side)}">${x.side}</td><td class="${x.status === "FILLED" ? "" : "neg"}">${esc(x.status)}</td><td class="n">${x.lots}</td><td class="n">${x.price}</td><td class="n">${x.sl}</td><td class="n">${x.tp}</td><td>${x.ticket ?? "–"}</td><td><small>${esc(x.message || x.detail)}</small></td></tr>`), "No orders have been sent by this app."));
}

/* ---------- alerts and sound ---------- */
let audio = null, soundOn = false, soundFree = 0;
const STAGE_SOUNDS = [[1, "Entry approaching"], [2, "Entry reached"], [3, "Volume rejection"], [4, "Confirmation completed"]];
// Every tone: wave, volume, seconds per note, notes in Hz (0 is a rest). 0 = warning, 5 = order filled or system message.
const TONES = {
  1: ["sine", .16, .22, [392]],
  2: ["triangle", .24, .13, [740, 0, 740]],
  3: ["triangle", .24, .15, [659, 523, 659, 523]],
  4: ["triangle", .4, .15, [523, 659, 784, 1047, 0, 523, 659, 784, 1047, 1047]],
  0: ["square", .12, .2, [220, 196, 220, 196]],
  5: ["sine", .16, .12, [330, 440]],
};
const stageOn = { 1: true, 2: true, 3: true, 4: true };
try { const saved = JSON.parse(localStorage.getItem("psr-stage-sounds")) || {}; for (const k in stageOn) if (typeof saved[k] === "boolean") stageOn[k] = saved[k]; } catch { }
function sound(kind) {             // sounds queue one after another, so two stages never blur together
  audio ??= new AudioContext();
  if (audio.state === "suspended") audio.resume();
  const [wave, vol, len, notes] = TONES[kind], start = Math.max(audio.currentTime + .03, soundFree);
  notes.forEach((f, i) => {
    if (!f) return;
    const o = audio.createOscillator(), g = audio.createGain(), t = start + i * len;
    o.type = wave; o.frequency.value = f;
    g.gain.setValueAtTime(.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + .02); g.gain.exponentialRampToValueAtTime(.0001, t + len * .95);
    o.connect(g).connect(audio.destination); o.start(t); o.stop(t + len);
  });
  soundFree = start + notes.length * len + .3;
}
function ring(fresh) {             // confirmation first, then warnings, then the lower stages
  if (!soundOn) return;
  const kinds = new Set(fresh.map(a => a.level === "error" || a.level === "warning" ? 0 : a.stage || 5));
  for (const k of [4, 0, 3, 2, 1, 5]) {
    if (!kinds.has(k) || stageOn[k] === false) continue;
    if (k !== 4 && k !== 0 && audio && soundFree - audio.currentTime > 3) continue;   // a busy market must not delay a confirmation
    sound(k);
  }
}
function setSound(on) {
  soundOn = on;
  if (!on && audio) { audio.close(); audio = null; soundFree = 0; }
  drawSounds();
}
function drawSounds() {
  const b = $("#btn-sound"); b.textContent = soundOn ? "Sound on" : "Sound off"; b.setAttribute("aria-pressed", soundOn);
  $("#stage-sounds").classList.toggle("muted", !soundOn);
  $$("#stage-sounds [data-stage]").forEach(x => { const on = stageOn[x.dataset.stage]; x.setAttribute("aria-pressed", on); $("em", x).textContent = on ? "On" : "Off"; });
}
$("#stage-sounds").innerHTML = STAGE_SOUNDS.map(([k, name]) => `<div><button type="button" data-stage="${k}">${name}<em></em></button><button type="button" class="quiet" data-play="${k}" aria-label="Play the ${name} sound" title="Play this sound">&#9654;</button></div>`).join("");
$("#stage-sounds").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.play) return sound(b.dataset.play);
  const k = b.dataset.stage;
  stageOn[k] = soundOn ? !stageOn[k] : true;      // with sound off, pressing a stage switches it and the sound on
  try { localStorage.setItem("psr-stage-sounds", JSON.stringify(stageOn)); } catch { }
  setSound(true); if (stageOn[k]) sound(k);
};
$("#btn-sound").onclick = () => { setSound(!soundOn); if (soundOn) sound(5); };
drawSounds();
function renderAlerts() {
  const list = S.alerts || [];
  if (list.length) {
    if (lastAlert !== null) { const fresh = list.filter(a => a.id > lastAlert); if (fresh.length) ring(fresh); }
    lastAlert = list[0].id;
  } else lastAlert = lastAlert ?? 0;
  setHTML($("#alerts"), list.map(a => `<li data-s="${a.stage}" class="${a.level === "error" || a.level === "warning" ? "bad" : ""}"><time>${clock(a.created)}</time>${a.symbol ? `<b>${esc(a.symbol)}</b> ` : ""}${esc(a.text)}</li>`).join("") || `<li>Alerts appear when a setup moves to a higher stage.</li>`);
}

/* ---------- market chart ---------- */
function select(r, scroll = true) {
  sel = { symbol: r.symbol, combo: r.combo, parent: r.parent, entry: r.entry_tf }; chartTf = r.entry_tf; zoneTfs = new Set([r.parent]); drawControls(); loadChart(true);
  if (scroll) $(".chart-head").scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" });
}
function drawControls() {
  const tfs = CFG.timeframes;
  $("#chart-tf").innerHTML = tfs.map(t => `<button type="button" data-tf="${t}" aria-pressed="${t === chartTf}">${t}</button>`).join("");
  $("#chart-zones").innerHTML = "Zones from " + tfs.slice(2).reverse().map(t => `<label><input type="checkbox" value="${t}" ${zoneTfs.has(t) ? "checked" : ""}>${t}</label>`).join("");
}
$("#chart-tf").onclick = e => { if (e.target.dataset.tf) { chartTf = e.target.dataset.tf; drawControls(); loadChart(true); } };
$("#chart-zones").onchange = e => { e.target.checked ? zoneTfs.add(e.target.value) : zoneTfs.delete(e.target.value); loadChart(false); };
async function loadChart(fit) {
  if (!sel || !S?.connection.ok) return;
  const key = `${sel.symbol}|${sel.combo}|${chartTf}|${[...zoneTfs]}`; chartKey = key; chartBusy = true;
  $("#chart-title").textContent = `${sel.symbol} ${chartTf}`;
  try {
    const sig = CFG.combos.includes(`${sel.parent}/${chartTf}`) ? sel.parent : "";
    const d = await api(`/api/chart?symbol=${encodeURIComponent(sel.symbol)}&tf=${chartTf}&parents=${[...zoneTfs]}&signals=${sig}`);
    if (chartKey !== key) return;
    $("#chart .empty")?.remove(); main ??= new PriceChart($("#chart"));
    main.data(d.candles, d.digits, fit);
    const newest = [...d.zones].sort((a, b) => b.from - a.from);
    main.setBoxes(newest.map(z => ({ ...z, support: z.kind === "Support", color: z.kind === "Support" ? C.buy : C.sell, alpha: z.major ? .3 : .17, label: `${z.tf} ${z.kind.toLowerCase()}${z.touches > 1 ? `, ${z.touches} touches` : ""}` })));
    const last = Object.fromEntries(["high", "low"].map(k => [k, [...d.swings].reverse().find(s => s.kind === k)?.time]));
    main.setMarks([...d.swings.map(s => ({ time: s.time, position: s.kind === "high" ? "aboveBar" : "belowBar", shape: "circle", size: .4, color: C.dim, text: last[s.kind] === s.time ? (s.kind === "high" ? "Prev swing high" : "Prev swing low") : "" })), ...eventMarks(d.events)]);
    $("#legend").innerHTML = `<span><i style="background:${C.buy}"></i>Support, BUY entry</span><span><i style="background:${C.sell}"></i>Resistance, SELL entry</span><span><i style="background:${C.wait}"></i>Volume rejection candle</span><span><i style="background:${C.dim};border-radius:50%"></i>Swing or liquidity sweep</span><span>${d.volume_kind === "real" ? "Exchange volume" : "Broker tick volume, not exchange volume"}</span>${sig ? "" : `<span>Pick an entry timeframe paired with ${esc(sel.parent)} to see signals</span>`}`;
    chartAt = Date.now(); chartLines();
  } catch (e) { if (chartKey === key && !main) $("#chart").innerHTML = `<p class="empty">${esc(e.message)}</p>`; chartAt = Date.now(); }
  finally { if (chartKey === key) chartBusy = false; }
}
function chartLines() {
  const r = (S.rows || []).find(x => x.symbol === sel.symbol && x.combo === sel.combo), key = r && r.entry != null ? [r.entry, r.sl, r.tp].join() : "";
  if (main._lk === key) return; main._lk = key;
  main.setLines(key ? [{ price: r.entry, color: C.ink, title: `${r.side} entry` }, { price: r.sl, color: C.sell, title: "SL", dash: 1 }, { price: r.tp, color: C.buy, title: "TP", dash: 1 }] : []);
}
function liveChart() {
  if (!sel || $("#tab-market").hidden) return;
  if (!main && !chartBusy && S.connection.ok && Date.now() - chartAt > 4000) return void loadChart(true);
  if (!main || !main.rows) return;
  const r = (S.rows || []).find(x => x.symbol === sel.symbol); if (r) main.tick(r.bid);
  chartLines(); if (!chartBusy && Date.now() - chartAt > 15000) loadChart(false);
}
const pick = e => { const tr = e.target.closest("tr[data-i]"); if (tr) select(S.rows[+tr.dataset.i]); };
$("#scan").onclick = pick; $("#scan").onkeydown = e => { if (e.key === "Enter") pick(e); };

/* ---------- tabs ---------- */
$$("nav [data-tab]").forEach(b => b.onclick = () => { $$("nav [data-tab]").forEach(x => x.setAttribute("aria-selected", x === b)); $$("main>section").forEach(s => s.hidden = s.id !== `tab-${b.dataset.tab}`); });
const openTab = n => $(`nav [data-tab=${n}]`).click();

/* ---------- dialogs and live trading ---------- */
const dlg = $("#dialog");
function ask(html, onsubmit) {
  dlg.innerHTML = `<form method="dialog">${html}<p class="note bad" id="dlg-err" hidden></p></form>`; dlg.showModal();
  $("[data-cancel]", dlg).onclick = () => dlg.close();
  $("form", dlg).onsubmit = async e => { e.preventDefault(); const b = $("[type=submit]", dlg); b.disabled = true; try { await onsubmit(); dlg.close(); } catch (x) { const n = $("#dlg-err", dlg); n.hidden = false; n.textContent = x.message; b.disabled = false; } };
}
const notice = t => ask(`<h2>${esc(t)}</h2><div class="actions"><button type="button" data-cancel>Close</button><button type="submit" hidden></button></div>`, async () => {});
$("#btn-live").onclick = async () => {
  let p; try { p = await api("/api/live/preflight", {}); } catch (e) { return notice(e.message); }
  const a = p.account, bad = p.problems.length;
  ask(`<h2>Start live trading?</h2>
    ${bad ? `<div class="note bad">${p.problems.map(esc).join("<br>")}</div>` : `<div class="note warn">This app will send real orders to MetaTrader 5 on its own, without asking again, until you stop it. You can lose money.</div><div class="note bad">Research on 26 Dec 2026 found no proven edge in these rules. Before costs they performed like random entries, and after costs they lost money.</div>`}
    <dl><dt>Account</dt><dd class="${a.type === "Demo" ? "" : "neg"}">${esc(a.type)} ${esc(a.login)}, ${esc(a.server)}</dd><dt>Balance / equity</dt><dd>${num(a.balance)} / ${num(a.equity)} ${esc(a.currency)}</dd>
    <dt>Instruments</dt><dd>${p.symbols.map(esc).join(", ") || "none"}</dd><dt>Timeframes</dt><dd>${p.combos.map(esc).join(", ")}, engine ${esc(p.engine)}</dd>
    <dt>Risk per trade</dt><dd>${num(p.risk_money)} ${esc(a.currency)}${p.risk.risk_money ? "" : ` (${num(p.risk.risk_percent)}%)`}</dd><dt>Limits</dt><dd>${p.risk.max_open_positions} positions, ${num(p.risk.max_total_risk_percent, 1)}% total risk, stop at ${num(p.risk.max_daily_loss_percent, 1)}% daily or ${num(p.risk.max_weekly_loss_percent, 1)}% weekly loss</dd></dl>
    ${p.other_positions ? `<div class="note warn">This account also has ${p.other_positions} position${p.other_positions > 1 ? "s" : ""} from you or another bot. They use the same balance and margin, and this app does not manage them.</div>` : ""}
    ${bad ? "" : `<label class="agree"><input type="checkbox" id="agree"><span>I understand that real orders may be executed on this account.</span></label>${p.phrase ? `<label class="field">This is a real-money account. Type REAL to continue<input id="phrase" autocomplete="off"></label>` : ""}`}
    <div class="actions"><button type="button" data-cancel>${bad ? "Close" : "Stay in signal-only mode"}</button><button type="submit" class="go" ${bad ? "hidden" : ""}>Start live trading</button></div>`,
    () => api("/api/live/start", { token: p.token, understood: $("#agree").checked, phrase: $("#phrase")?.value || "" }));
};
$("#btn-stop").onclick = () => api("/api/live/stop", {}).catch(e => notice(e.message));
$("#btn-emergency").onclick = async () => {
  try { await api("/api/live/emergency", {}); } catch (e) { return notice(e.message); }
  const n = (S.positions || []).length; if (n) closeAll(`New orders are blocked. Also close ${n} open position${n > 1 ? "s" : ""}?`);
};
const closeAll = t => ask(`<h2>${t}</h2><p>Positions opened by this app are closed at the market price. Trades from you or other bots are not touched.</p><div class="actions"><button type="button" data-cancel>Keep them open</button><button type="submit" class="danger">Close positions</button></div>`,
  async () => { const r = await api("/api/live/close_all", { confirm: true }); setTimeout(() => notice(r.results.join(". ")), 50); });
$("#btn-close-all").onclick = () => closeAll("Close all positions from this app?");
document.addEventListener("click", e => { if (e.target.id === "reset-em") api("/api/live/emergency/reset", {}); });

/* ---------- settings ---------- */
const ENGINE_HELP = () => Object.entries(CFG.engines).map(([k, v]) => [k, `${k}: ${v}`]);
const FIELDS = {
  "Entry rules": ["strategy", [["engine", "Entry engine", ENGINE_HELP], ["rvol_threshold", "Relative volume at least", null, "Times the average of previous candles"], ["rvol_lookback", "Volume average, candles"],
    ["wick_mode", "Rejection wick rule", [["wick_body", "Wick compared with body"], ["wick_range", "Wick as share of candle"]]], ["wick_body_ratio", "Wick / body at least"], ["wick_range_ratio", "Wick share at least", null, "0.40 means 40% of the range"],
    ["close_location", "Close location at least", null, "0.5: close in the rejecting half"], ["engulf_mode", "Engulfing definition", [["body", "Engulf previous body"], ["body_opposite", "Previous body, opposite colour"], ["range", "Close beyond previous range"]]],
    ["max_bars_to_engulf", "Engulf within, candles", null, "1 means the very next candle"], ["engulf_tolerance_atr", "Open tolerance, ATR", null, "0 is the strict rule"], ["reclaim_mode", "Reclaim rule", [["inside", "Close back inside the zone"], ["beyond", "Close through the zone"]]], ["min_rr", "Minimum reward-to-risk"], ["sl_mode", "SL placement", [["signal", "Beyond the signal and sweep"], ["structure", "Also beyond the whole zone"]]], ["sl_buffer_atr", "SL buffer, ATR"], ["tp_buffer_atr", "TP buffer, ATR"], ["sweep_lookback", "Sweep lookback, candles"]]],
  "Zones and swings": ["strategy", [["pivot_left", "Pivot candles left"], ["pivot_right", "Pivot candles right", null, "Confirmation candles that must close"], ["min_swing_atr", "Minimum swing size, ATR"], ["atr_period", "ATR period", null, "Used only to scale sizes"], ["zone_width_atr", "Zone width, ATR"], ["zone_max_age", "Zone expires after, candles"], ["equal_level_atr", "Equal high/low tolerance, ATR"], ["major_swing_atr", "Major swing size, ATR"], ["major_touches", "Major after touches"]]],
  "Breakout and conflict": ["strategy", [["accept_closes", "Closes outside to accept a breakout"], ["accept_strong_atr", "Or one close beyond by, ATR"], ["accept_buffer_atr", "Ignore closes within, ATR"], ["reclaim_closes", "Closes inside to reclaim"], ["reclaim_window", "Zone retires if not reclaimed in, candles"], ["block_on_pending", "Block while a higher close is unresolved"]]],
  "Trading session": ["strategy", [["session_filter", "Only take signals in a session"], ["session_start", "From hour, broker time"], ["session_end", "Until hour, broker time"]]],
  "Risk and execution": ["risk", [["risk_money", "Loss at SL per trade, money", null, "0 uses the percentage instead"], ["risk_percent", "Risk per trade, % of equity"], ["max_open_positions", "Maximum open positions"], ["max_positions_per_symbol", "Maximum per instrument"], ["max_total_risk_percent", "Maximum total risk, %"], ["max_daily_loss_percent", "Daily loss limit, %"], ["max_weekly_loss_percent", "Weekly loss limit, %"],
    ["loss_limit_scope", "Loss limits count", [["app", "This app's trades"], ["account", "Every trade on the account"]]], ["max_spread_points", "Maximum spread, points", null, "0 turns this off"], ["max_spread_risk_fraction", "Spread at most, share of risk", null, "0.06 means 6%. Used live and in backtests"], ["max_entry_drift_r", "Price may move at most, R"], ["max_signal_age_sec", "Signal valid for, seconds"], ["deviation_points", "Allowed slippage, points"], ["magic", "Order ID number of this app"]]],
  "Monitoring": ["monitor", [["approach_atr", "Approach radius, zone-timeframe ATR", null, "Where proximity starts counting"], ["poll_seconds", "Scan every, seconds"], ["history_bars", "Candles of history to scan"]]],
  "Backtest defaults": ["backtest", [["initial_balance", "Starting balance"], ["spread_points", "Minimum spread, points", null, "0 uses the typical recorded spread"], ["slippage_points", "Slippage, points"], ["commission_per_lot", "Commission per lot, round turn"], ["dev_fraction", "Development share"], ["val_fraction", "Validation share", null, "The rest stays out of sample"]]],
};
function field(group, [k, label, opts, help], value, prefix = "") {
  const id = `${prefix}${group}.${k}`;
  if (typeof value === "boolean") return `<label class="picks"><span><input type="checkbox" name="${id}" ${value ? "checked" : ""}> ${label}</span></label>`;
  if (typeof opts === "function") opts = opts();
  return `<label class="field">${label}${opts ? `<select name="${id}">${opts.map(([v, t]) => `<option value="${v}" ${v === value ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>` : `<input type="number" step="any" name="${id}" value="${value}" required>`}${help ? `<small>${help}</small>` : ""}</label>`;
}
async function drawSettings() {
  const c = CFG.config; let all = [];
  $("#settings").innerHTML = `<fieldset><legend>Instruments</legend><div class="picks wide" id="set-symbols"></div><label class="field">Add an instrument<input id="add-symbol" list="all-symbols" placeholder="For example ETHUSD"><datalist id="all-symbols"></datalist><small>Your broker's suffix is found automatically</small></label></fieldset>
  <fieldset><legend>Timeframe combinations (zone / entry)</legend><div class="picks wide">${CFG.combos.map(x => `<label><input type="checkbox" name="combo" value="${x}" ${c.combos.includes(x) ? "checked" : ""}>${x}</label>`).join("")}</div></fieldset>
  ${Object.entries(FIELDS).map(([t, [g, fs]]) => `<fieldset><legend>${t}</legend>${fs.map(f => field(g, f, c[g][f[0]])).join("")}</fieldset>`).join("")}
  <div class="actions"><button class="go" type="submit">Save settings</button><span id="set-msg">Saving stops live trading, so new rules are never used without your confirmation.</span></div>`;
  const list = new Set(c.symbols), draw = () => $("#set-symbols").innerHTML = [...list].map(s => `<label><input type="checkbox" name="symbol" value="${esc(s)}" checked>${esc(s)}</label>`).join("");
  draw();
  $("#add-symbol").onchange = e => { const v = e.target.value.trim(); if (v) { list.add(v); draw(); e.target.value = ""; } };
  $("#add-symbol").onfocus = async () => { if (!all.length) try { all = await api("/api/symbols"); $("#all-symbols").innerHTML = all.map(s => `<option value="${esc(s.name)}">${esc(s.group)}</option>`).join(""); } catch { } };
}
function readForm(form, base, prefix = "") {
  const out = structuredClone(base);
  $$("[name]", form).forEach(el => { if (!el.name.startsWith(prefix)) return; const [g, k] = el.name.slice(prefix.length).split("."); if (!k || !(g in out)) return; out[g][k] = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value) : el.value; });
  return out;
}
$("#settings").onsubmit = async e => {
  e.preventDefault(); const f = e.target, body = readForm(f, CFG.config), msg = $("#set-msg");
  body.symbols = $$("[name=symbol]:checked", f).map(x => x.value); body.combos = $$("[name=combo]:checked", f).map(x => x.value);
  try { await api("/api/config", body); CFG = await api("/api/config"); await drawSettings(); $("#set-msg").textContent = "Settings saved."; sel = null; main && (main._lk = null); if (window.btForm) btForm(); }
  catch (x) { msg.className = "neg"; msg.textContent = x.message; }
};
addEventListener("DOMContentLoaded", async () => { try { CFG = await api("/api/config"); drawSettings(); btForm(); drawControls(); } catch (e) { $("#banner").hidden = false; $("#banner").textContent = e.message; } poll(); });
