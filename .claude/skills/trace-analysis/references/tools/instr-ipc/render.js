#!/usr/bin/env node
/**
 * Draw one Instr IPC or Warp IPC figure.
 * Reads JSON from export (tools/instr-ipc-plot.py) and writes PNG via sharp.
 *
 *   node render.js --json data.json --out out.png --mode instr|warp [--focus OP[,OP...]] [--line]
 *
 * Implements visualization/instr-ipc.md. Python owns the numbers; this file only draws.
 */
"use strict";
const fs = require("fs");
const path = require("path");
const sharp = require("sharp");

function argv() {
  const out = { json: "", out: "", mode: "instr", focus: [], line: false };
  const a = process.argv.slice(2);
  for (let i = 0; i < a.length; i++) {
    const k = a[i];
    if (k === "--line") out.line = true;
    else if (k === "--json") out.json = a[++i];
    else if (k === "--out") out.out = a[++i];
    else if (k === "--mode") out.mode = a[++i];
    else if (k === "--focus") out.focus.push(a[++i] || "");
    else throw new Error("unknown arg " + k);
  }
  if (!out.json || !out.out) throw new Error("need --json and --out");
  if (out.mode !== "instr" && out.mode !== "warp") throw new Error("--mode instr|warp");
  return out;
}

const opt = argv();
const data = JSON.parse(fs.readFileSync(opt.json, "utf8"));
const WARP = opt.mode === "warp";
// Aggregate pipe panels (--pipe-panel RVECEX) get one focus panel each.
// They are not opcodes: no Gantt row, no legend chip, no Stack slot.
const PANELS = Object.keys(data.ops).filter((k) => data.ops[k].panel);
const FOCI = WARP ? [] : Array.from(new Set(
  opt.focus
    .flatMap((a) => String(a).split(/[,\s]+/))
    .map((a) => a.trim().toUpperCase().replace(/^SIMT_/, "").replace(/^RV_/, ""))
    .filter(Boolean)
    .concat(PANELS)
));
const IN_BAR = opt.line;

const W = 1360;
const M = { top: 96, right: 118, bottom: 58, left: 132 };
const plotW = W - M.left - M.right;
const rowH = IN_BAR ? 70 : 56;
const rowGap = 10;
const rows = Object.keys(data.ops);
const opcodeRows = rows.filter((r) => !data.ops[r].panel);
const nRows = WARP && data.warpRows && data.warpRows.length ? data.warpRows.length : opcodeRows.length;
if (!nRows) throw new Error("no rows to draw");
const ganttH = nRows * (rowH + rowGap) - rowGap;
const ipcH = 280;
const gapMid = 72;
const focusH = 214;
const H = M.top + ganttH + (FOCI.length ? 40 + FOCI.length * 250 : gapMid) + ipcH + M.bottom;
const span = data.span;
const X = (t) => M.left + (t / span) * plotW;

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
const fmt = (v) => Number(v).toFixed(2);
const darken = (hex, amt = 0.42) => {
  const n = parseInt(String(hex).slice(1), 16);
  const ch = (shift) => Math.max(0, Math.round(((n >> shift) & 255) * (1 - amt)));
  return "#" + [ch(16), ch(8), ch(0)].map((c) => c.toString(16).padStart(2, "0")).join("");
};
const barColor = (name) => (data.ops[name] && data.ops[name].color) || "#b0b6bf";

const barH = IN_BAR ? 41 : 33;
const barYOff = (rowH - barH) / 2;

function ipcLine(curve, y0, peak, color) {
  if (!curve || !curve.length || !(peak > 0)) return;
  const groups = [];
  let cur = [curve[0]];
  for (let k = 1; k < curve.length; k++) {
    if (curve[k][0] - curve[k - 1][0] <= data.bin * 1.5) cur.push(curve[k]);
    else { groups.push(cur); cur = [curve[k]]; }
  }
  groups.push(cur);
  for (const g of groups) {
    let d = "";
    g.forEach(([t, v], k) => {
      const y = y0 + barYOff + (1 - v / peak) * barH;
      d += (k ? "L" : "M") + X(t).toFixed(1) + " " + y.toFixed(1);
    });
    s += `<path d="${d}" fill="none" stroke="#ffffff" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round"/>`;
    s += `<path d="${d}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>`;
  }
}

function rangeLabel(y0, peak, low, avg) {
  const x = W - M.right + 14;
  const mid = y0 + rowH / 2 + 4;
  peakLabels += `<text x="${x}" y="${mid - 13}" font-size="11" fill="#111827" font-weight="600">pk ${fmt(peak)}</text>`;
  peakLabels += `<text x="${x}" y="${mid}" font-size="11" fill="#111827">avg ${fmt(avg)}</text>`;
  peakLabels += `<text x="${x}" y="${mid + 13}" font-size="11" fill="#111827">lo ${fmt(low)}</text>`;
}

function yTitle(top, height, title) {
  const cy = top + height / 2;
  s += `<text x="18" y="${cy}" font-size="11" fill="#111827" font-weight="600" text-anchor="middle" transform="rotate(-90 18 ${cy})">${title}</text>`;
}

function onGuides(Y, right, items) {
  const placed = [];
  for (const it of items) {
    if (!Number.isFinite(it.v) || !(it.v > 0)) continue;
    const lineY = Y(it.v);
    let textY = lineY - 5;
    for (const prev of placed) {
      if (Math.abs(textY - prev) < 13) textY = prev + 13;
    }
    placed.push(textY);
    s += `<line x1="${M.left}" y1="${lineY}" x2="${right}" y2="${lineY}" stroke="#111827" stroke-width="1" stroke-dasharray="3,3"/>`;
    s += `<text x="${right - 6}" y="${textY}" text-anchor="end" font-size="11" fill="#111827" font-weight="600">${it.text}</text>`;
  }
}

function xNumbers(y) {
  s += `<line x1="${M.left}" y1="${y}" x2="${M.left + plotW}" y2="${y}" stroke="#d1d5db" stroke-width="1"/>`;
  for (const t of ticks) {
    s += `<line x1="${X(t)}" y1="${y}" x2="${X(t)}" y2="${y + 4}" stroke="#9ca3af"/>`;
    s += `<text x="${X(t)}" y="${y + 16}" text-anchor="middle" font-size="10.5" fill="#111827">${t}</text>`;
  }
}

// ~6 labels across the plot; step rounds to 1/2/5 × 10ⁿ, floor 100.
// A long VF never overlaps its tick labels; a short one is not flooded.
function niceStep(span) {
  const raw = Math.max(span / 6, 1);
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  const n = raw / pow;
  const mult = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return Math.max(100, mult * pow);
}

const tickStep = niceStep(span);
const ticks = [];
for (let t = 0; t <= span; t += tickStep) ticks.push(t);
if (ticks.length && ticks[ticks.length - 1] !== span) ticks.push(span);

let s = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family="Segoe UI, Roboto, Helvetica, Arial, sans-serif">`;
s += `<rect width="${W}" height="${H}" fill="#ffffff"/>`;

const title = data.title || (WARP ? "Warp IPC" : "Instr IPC");
const subtitle = data.subtitle || (WARP ? `All ${data.nWarps} warps` : "Warp 0");
s += `<text x="${M.left - 60}" y="34" font-size="17" font-weight="600" fill="#1d2129">${esc(title)}</text>`;
s += `<text x="${M.left - 60}" y="56" font-size="12.5" fill="#6b7280">${esc(subtitle)}</text>`;

let lx = M.left - 60;
const ly = 80;
for (const r of opcodeRows) {
  const o = data.ops[r];
  const label = `${r} ×${o.count}`;
  const wChip = 12 + label.length * 7.3 + 16;
  s += `<rect x="${lx}" y="${ly - 13}" width="${wChip}" height="22" rx="11" fill="${o.color}" opacity="0.13"/>`;
  s += `<rect x="${lx + 8}" y="${ly - 7}" width="10" height="10" rx="3" fill="${o.color}"/>`;
  s += `<text x="${lx + 24}" y="${ly + 3}" font-size="12" fill="#374151">${esc(label)}</text>`;
  lx += wChip + 10;
}

const rowY = (i) => M.top + i * (rowH + rowGap);
for (let i = 0; i < nRows; i++) {
  s += `<rect x="${M.left}" y="${rowY(i) - rowGap / 2}" width="${plotW}" height="${rowH + rowGap}" fill="${i % 2 ? "#fbfbfc" : "#ffffff"}"/>`;
}

let peakLabels = "";
if (WARP && data.warpRows) {
  data.warpRows.forEach((wr, i) => {
    const y0 = rowY(i);
    s += `<text x="${M.left - 14}" y="${y0 + rowH / 2 + 4.5}" text-anchor="end" font-size="13" fill="#374151" font-weight="600">w${wr.id}</text>`;
    const bars = wr.bars.slice().sort((a, b) => a[0] - b[0]);
    for (const bar of bars) {
      const lo = bar[0], hi = bar[1], color = barColor(bar[2]);
      const x1 = X(lo), x2 = X(hi + 1);
      s += `<rect x="${x1}" y="${y0 + barYOff}" width="${Math.max(x2 - x1, 1.2)}" height="${barH}" rx="3" fill="${color}" opacity="0.92"/>`;
    }
    if (IN_BAR) {
      ipcLine(wr.curve, y0, wr.peak, "#111111");
      rangeLabel(y0, wr.peak, wr.low, wr.avg);
    }
  });
} else opcodeRows.forEach((r, i) => {
  const o = data.ops[r];
  const y0 = rowY(i);
  s += `<text x="${M.left - 14}" y="${y0 + rowH / 2 + 4.5}" text-anchor="end" font-size="13" fill="#374151" font-weight="600">${esc(r)}</text>`;
  for (const [lo, hi] of o.bars) {
    const x1 = X(lo), x2 = X(hi + 1);
    s += `<rect x="${x1}" y="${y0 + barYOff}" width="${Math.max(x2 - x1, 1)}" height="${barH}" rx="6" fill="${o.color}" opacity="0.9"/>`;
  }
  if (IN_BAR && o.show_line) {
    ipcLine(o.curve, y0, o.peak, darken(o.color, 0.38));
    rangeLabel(y0, o.peak, o.low, o.avg);
  }
});
s += peakLabels;

const axisY = M.top + ganttH + 8;
s += `<line x1="${M.left}" y1="${axisY}" x2="${M.left + plotW}" y2="${axisY}" stroke="#e5e7eb" stroke-width="1"/>`;
for (const t of ticks) {
  s += `<line x1="${X(t)}" y1="${axisY}" x2="${X(t)}" y2="${axisY + 4}" stroke="#d3d7dd"/>`;
  s += `<text x="${X(t)}" y="${axisY + 18}" text-anchor="middle" font-size="10.5" fill="#9ca3af">${t}</text>`;
}
s += `<text x="${M.left + plotW / 2}" y="${axisY + 34}" text-anchor="middle" font-size="11" fill="#6b7280">tick (issue → completion)</text>`;

let focusBottom = axisY + 40;
for (const name of FOCI) {
  const op = data.ops[name];
  if (!op) throw new Error(`no opcode ${name} in this trace`);
  const top = focusBottom;
  const ph = focusH - 28;
  const pk = op.peak || 0.05;
  const yMax = Math.max(0.25, Math.ceil(pk * 4) / 4);
  const Yf = (v) => top + 22 + ph - 16 - (v / yMax) * (ph - 28);
  const avg = op.avg || 0;
  s += `<text x="${M.left}" y="${top + 4}" font-size="12" fill="#111827" font-weight="600">${esc(name)}${op.panel ? " — execution pipe" : ""}</text>`;
  s += `<rect x="${M.left}" y="${top + 14}" width="${plotW}" height="${ph}" rx="10" fill="#fafbfc" stroke="#eceef1"/>`;
  yTitle(top + 14, ph, "IPC");
  const step = yMax <= 0.5 ? 0.1 : yMax <= 1.5 ? 0.25 : yMax <= 3 ? 0.5 : 1;
  for (let i = 0; i * step <= yMax + 1e-9; i++) {
    const v = Math.round(i * step * 1000) / 1000;
    s += `<line x1="${M.left}" y1="${Yf(v)}" x2="${M.left + plotW}" y2="${Yf(v)}" stroke="#e9ebee"/>`;
    s += `<text x="${M.left - 10}" y="${Yf(v) + 4}" text-anchor="end" font-size="10.5" fill="#111827">${v.toFixed(2)}</text>`;
  }
  const pts = op.series || [];
  const bw = data.bin;
  pts.forEach(([t, v]) => {
    if (v <= 0) return;
    const x = X(t) - (bw / span) * plotW / 2;
    const w = Math.max(2, (bw / span) * plotW - 1.5);
    s += `<rect x="${x.toFixed(1)}" y="${Yf(v).toFixed(1)}" width="${w.toFixed(1)}" height="${(Yf(0) - Yf(v)).toFixed(1)}" fill="${op.color}" opacity="0.35"/>`;
  });
  let d = "";
  pts.forEach(([t, v], k) => {
    d += (k ? "L" : "M") + X(t).toFixed(1) + " " + Yf(v).toFixed(1);
  });
  s += `<path d="${d}" fill="none" stroke="${darken(op.color, 0.25)}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
  const peakPt = pts.reduce((a, p) => (p[1] > a[1] ? p : a), pts[0]);
  const lowPts = pts.filter((p) => p[1] > 0);
  const lowPt = lowPts.length ? lowPts.reduce((a, p) => (p[1] < a[1] ? p : a), lowPts[0]) : null;
  if (peakPt) {
    s += `<circle cx="${X(peakPt[0]).toFixed(1)}" cy="${Yf(peakPt[1]).toFixed(1)}" r="4" fill="${darken(op.color, 0.3)}" stroke="#fff" stroke-width="1.5"/>`;
  }
  if (lowPt && lowPt !== peakPt) {
    s += `<circle cx="${X(lowPt[0]).toFixed(1)}" cy="${Yf(lowPt[1]).toFixed(1)}" r="3.5" fill="#6b7280" stroke="#fff" stroke-width="1.5"/>`;
  }
  onGuides(Yf, M.left + plotW, [
    { v: pk, text: `pk ${fmt(pk)}` },
    { v: avg, text: `avg ${fmt(avg)}` },
    { v: op.low, text: `lo ${fmt(op.low)}` },
  ]);
  xNumbers(top + 14 + ph);
  focusBottom = top + 14 + ph + 36;
}

const ip = FOCI.length ? focusBottom + 16 : M.top + ganttH + gapMid;
const ipW = plotW, ipH2 = ipcH - 26;
const shown = opcodeRows.filter((r) => data.ops[r].series && data.ops[r].series.length);
const prefer = data.stack || ["LDS", "F2F", "FFMA", "FFMA_I", "FADD", "STS"];
const stackOrder = prefer.filter((r) => shown.includes(r));
const ref = stackOrder[0] || shown[0];
if (!ref) throw new Error("no opcode series to stack");
const bins = data.ops[ref].series.map(([t]) => t);
const sums = bins.map((_, i) => stackOrder.reduce((a, r) => a + (data.ops[r].series[i] ? data.ops[r].series[i][1] : 0), 0));
const ipTop = Math.max(1, Math.ceil(Math.max(data.overallPeak, ...sums, 0) * 2) / 2);
const YI = (v) => ip + ipH2 - 16 - (v / ipTop) * (ipH2 - 30);
const overallAvg = data.overallAvg || 0;
const overallPos = (data.overall || []).map((p) => p[1]).filter((v) => v > 0);
const overallLo = overallPos.length ? Math.min(...overallPos) : 0;
s += `<text x="${M.left}" y="${ip - 10}" font-size="12" fill="#111827" font-weight="600">Stack</text>`;
s += `<rect x="${M.left}" y="${ip}" width="${ipW}" height="${ipH2}" rx="10" fill="#fafbfc" stroke="#eceef1"/>`;
yTitle(ip, ipH2, "IPC");
const vStep = ipTop <= 1.5 ? 0.5 : ipTop <= 4 ? 1 : ipTop <= 10 ? 2 : 5;
for (let v = 0; v <= ipTop + 1e-9; v += vStep) {
  s += `<line x1="${M.left}" y1="${YI(v)}" x2="${M.left + ipW}" y2="${YI(v)}" stroke="#e9ebee" stroke-width="1"/>`;
  s += `<text x="${M.left - 10}" y="${YI(v) + 4}" text-anchor="end" font-size="10.5" fill="#111827">${v.toFixed(2)}</text>`;
}
{
  const base = new Array(bins.length).fill(0);
  for (const r of stackOrder) {
    const ys = data.ops[r].series.map((p) => p[1]);
    let d = "";
    ys.forEach((v, i) => { d += (i ? "L" : "M") + X(bins[i]).toFixed(1) + " " + YI(base[i] + v).toFixed(1); });
    for (let i = bins.length - 1; i >= 0; i--) d += "L" + X(bins[i]).toFixed(1) + " " + YI(base[i]).toFixed(1);
    d += "Z";
    s += `<path d="${d}" fill="${data.ops[r].color}" opacity="0.88"/>`;
    ys.forEach((v, i) => { base[i] += v; });
  }
  let dl = "";
  data.overall.forEach(([t, v], k) => { dl += (k ? "L" : "M") + X(t).toFixed(1) + " " + YI(v).toFixed(1); });
  s += `<path d="${dl}" fill="none" stroke="#1f2430" stroke-width="1.7" stroke-linejoin="round"/>`;
}
onGuides(YI, M.left + ipW, [
  { v: data.overallPeak, text: `pk ${fmt(data.overallPeak)}` },
  { v: overallAvg, text: `avg ${fmt(overallAvg)}` },
  { v: overallLo, text: `lo ${fmt(overallLo)}` },
]);
xNumbers(ip + ipH2);
s += `</svg>`;

(async () => {
  const out = path.resolve(opt.out);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  await sharp(Buffer.from(s), { density: 144 }).resize(Math.round(W * 1.5)).png().toFile(out);
  console.log("-> " + out);
})().catch((err) => {
  console.error(err && err.message ? err.message : err);
  process.exit(1);
});
