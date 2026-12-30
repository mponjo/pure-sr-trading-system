"use strict";
/* Price chart built on lightweight-charts, with zones drawn as true price rectangles. */
const LC = LightweightCharts;
const C = { ground: "#131a26", ink: "#e8eef7", dim: "#9aabc4", grid: "#1d283a", line: "#2d3b53", buy: "#338ced", sell: "#e5605a", wait: "#dba63d" };
const baseOptions = {
  layout: { background: { color: C.ground }, textColor: C.dim, fontFamily: "Plex, Segoe UI, sans-serif", fontSize: 13 },
  grid: { vertLines: { color: C.grid }, horzLines: { color: C.grid } },
  rightPriceScale: { borderColor: C.line }, timeScale: { borderColor: C.line, timeVisible: true, secondsVisible: false, rightOffset: 8 },
  crosshair: { mode: 0 }, autoSize: true,
};

class Boxes {                       // series primitive: rectangles in price/time space
  constructor() { this.items = []; this.times = []; }
  attached(p) { this.chart = p.chart; this.series = p.series; this.redraw = p.requestUpdate; }
  set(items, times) { this.items = items; this.times = times; this.redraw && this.redraw(); }
  index(t) { let a = 0, b = this.times.length; while (a < b) { const m = (a + b) >> 1; this.times[m] < t ? a = m + 1 : b = m; } return a; }
  updateAllViews() {}
  paneViews() {
    const self = this;
    return [{ zOrder: () => "bottom", renderer: () => ({ draw(target) {
      target.useBitmapCoordinateSpace(s => {
        const x = s.context, hr = s.horizontalPixelRatio, vr = s.verticalPixelRatio, ts = self.chart.timeScale();
        x.save(); x.font = `${12 * vr}px Plex, Segoe UI`;
        const used = [];
        for (const z of self.items) {
          const y1 = self.series.priceToCoordinate(z.top), y2 = self.series.priceToCoordinate(z.bottom);
          if (y1 === null || y2 === null) continue;
          const xa = z.from <= self.times[0] ? 0 : ts.logicalToCoordinate(self.index(z.from));
          const xb = z.to ? ts.logicalToCoordinate(self.index(z.to)) : s.mediaSize.width;
          if (xa === null || xb === null || xb < 0) continue;
          const l = Math.max(0, xa) * hr, r = Math.min(s.mediaSize.width, xb) * hr, t = y1 * vr, h = Math.max(1, (y2 - y1) * vr);
          if (r <= l || t > s.bitmapSize.height || t + h < 0) continue;
          x.globalAlpha = z.alpha ?? .2; x.fillStyle = z.color; x.fillRect(l, t, r - l, h);
          x.globalAlpha = .75; x.fillRect(l, z.support === undefined ? t : z.support ? t + h - vr : t, r - l, Math.max(1, vr));
          if (z.label && !used.some(u => Math.abs(u - y1) < 15)) {
            used.push(y1); x.globalAlpha = 1; x.fillStyle = C.ink; x.textAlign = z.left ? "left" : "right"; x.textBaseline = "middle";
            x.fillText(z.label, z.left ? l + 8 * hr : r - 8 * hr, t + h / 2);
          }
        }
        x.restore();
      });
    } }) }];
  }
}

class PriceChart {
  constructor(el) {
    this.chart = LC.createChart(el, baseOptions);
    this.candles = this.chart.addSeries(LC.CandlestickSeries, { upColor: C.buy, downColor: C.sell, wickUpColor: C.buy, wickDownColor: C.sell, borderVisible: false });
    this.volume = this.chart.addSeries(LC.HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    this.chart.priceScale("vol").applyOptions({ scaleMargins: { top: .86, bottom: 0 } });
    this.boxes = new Boxes(); this.candles.attachPrimitive(this.boxes);
    this.marks = LC.createSeriesMarkers(this.candles, []); this.lines = [];
  }
  data(rows, digits, fit) {
    this.rows = rows;
    this.candles.applyOptions({ priceFormat: { type: "price", precision: digits, minMove: Math.pow(10, -digits) } });
    this.candles.setData(rows);
    this.volume.setData(rows.map(r => ({ time: r.time, value: r.volume, color: r.close >= r.open ? "#338ced44" : "#e5605a44" })));
    if (fit) this.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, rows.length - 150), to: rows.length + 10 });
  }
  setBoxes(items) { this.boxes.set(items, this.rows.map(r => r.time)); }
  setMarks(m) {
    const have = new Set(this.rows.map(r => r.time));
    this.marks.setMarkers(m.filter(x => have.has(x.time)).sort((a, b) => a.time - b.time));
  }
  setLines(ls) {
    this.lines.forEach(l => this.candles.removePriceLine(l));
    this.lines = ls.map(l => this.candles.createPriceLine({ price: l.price, color: l.color, lineWidth: 1, lineStyle: l.dash ? 2 : 0, axisLabelVisible: true, title: l.title }));
  }
  tick(price) {
    const r = this.rows && this.rows[this.rows.length - 1]; if (!r || !price) return;
    r.close = price; r.high = Math.max(r.high, price); r.low = Math.min(r.low, price); this.candles.update(r);
  }
  destroy() { this.chart.remove(); }
}
const below = s => s === "BUY";
function eventMarks(events) {
  const look = { rejection: { color: C.wait, shape: "square", text: "" }, sweep: { color: C.dim, shape: "circle", text: "Sweep" }, blocked: { color: C.dim, shape: "square", text: "Blocked" } };
  return events.map(e => e.type === "entry"
    ? { time: e.time, position: below(e.side) ? "belowBar" : "aboveBar", color: below(e.side) ? C.buy : C.sell, shape: below(e.side) ? "arrowUp" : "arrowDown", text: e.side }
    : { time: e.time, position: below(e.side) ? "belowBar" : "aboveBar", ...look[e.type] });
}
