#!/usr/bin/env python3
"""
gen_pipeline_svg.py — Generate a dark-theme pipeline SVG from msprof trace.json.

Usage:
    python3 gen_pipeline_svg.py trace.json [--out pipeline.svg] [--title "My Kernel"] \
        [--tmin 0.0] [--tmax 7.0] [--width 980]

Works for:
    - Pure AIC kernels (core0.cubecore0 only)
    - Mixed AIC+AIV kernels (cubecore0 + veccore0 + veccore1)
    - TPUSH/TPOP events (classified under C2V pipe row)
    - RV_* instructions (CANN 9.x veccore ISA names)

Stage classification rules (cubecore0):
    MTE2  : MOV_OUT_TO_L1_MULTI_* (GM→L1 DMA)
    MTE1  : LOAD_2Dv2 (L1→L0A/L0B move)
    MMAD  : MMAD (matrix multiply)
    FIXP  : FIX_L0C_TO_DST, ZEROEXT (L0C→GM/UB conversion)
    TPUSH : TPUSH (C2V push, split=UP_DOWN kernels)
    SCALAR: everything else (control, address compute)

Stage classification rules (veccore0/1):
    TPOP  : TPOP (C2V pop, split=UP_DOWN kernels)
    VEC   : RV_VMULS, RV_VLDI, RV_VSTI, RV_VLOOPv2 (vector ALU/ld/st)
    LOAD  : RV_PLT (pre-load tile)
    SCALAR: RV_SMOV, RV_SMOVI, ADD*, MOV* etc (scalar control)
"""

import argparse
import json
import sys
from pathlib import Path

STAGE_COLOR = {
    "GET_BUF":  "#2171b5",
    "MTE2":     "#fd8d3c",
    "MTE1":     "#41ab5d",
    "MMAD":     "#d94801",
    "FIXP":     "#e6550d",
    "TPUSH":    "#f4a261",
    "TPOP":     "#e9c46a",
    "VEC":      "#9ecae1",
    "VLOAD":    "#74c476",
    "TSTORE":   "#457b9d",
    "SCALAR":   "#6baed6",
    "SYNC":     "#b5b5b5",
}

# Row index per stage (for AIC-only vs mixed layouts)
ROW_AIC = {
    "SCALAR": 0, "GET_BUF": 0,
    "MTE2":   1,
    "MTE1":   2,
    "MMAD":   3,
    "FIXP":   3,
    "TPUSH":  4,
}
ROW_AIV_OFFSET = 5  # veccore rows start here in mixed layout

ROW_AIV = {
    "TPOP":   0,
    "VEC":    1,
    "VLOAD":  1,
    "TSTORE": 2,
    "SCALAR": 3,
    "SYNC":   3,
}

ROW_LABELS_AIC = ["Scalar/control", "MTE2 ND2NZ", "MTE1 LOAD", "MMAD/FIXP", "TPUSH (C2V)"]
ROW_LABELS_AIV = ["TPOP (C2V)", "VEC/VMULS", "FIXP/TSTORE", "AIV scalar"]


def classify(name: str, pid: str) -> str:
    n = name.upper()
    if "veccore" in pid:
        if "TPOP"    in n: return "TPOP"
        if "TFREE"   in n: return "TPOP"   # treat TFREE same row as TPOP
        if n in ("RV_VMULS", "RV_VLDI", "RV_VSTI", "RV_VLOOPV2"): return "VEC"
        if n == "RV_PLT":  return "VLOAD"
        if "TSTORE"  in n: return "TSTORE"
        if n.startswith("RV_"): return "VEC"
        if "WAIT_INTRA" in n or "SET_INTRA" in n: return "SYNC"
        return "SCALAR"
    # cubecore
    if "TPUSH"    in n: return "TPUSH"
    if "MOV_OUT_TO_L1_MULTI" in n: return "MTE2"
    if "MOV_OUT_TO_L1" in n:       return "MTE2"
    if "LOAD_2DV2" in n or "LOAD_2D" in n: return "MTE1"
    if n == "MMAD":                return "MMAD"
    if "FIX_L0C" in n or "ZEROEXT" in n: return "FIXP"
    if "WAIT_INTRA" in n or "SET_INTRA" in n: return "SYNC"
    return "SCALAR"


def load_events(trace_path: str):
    with open(trace_path) as f:
        data = json.load(f)
    events = data if isinstance(data, list) else data.get("traceEvents", [])
    return [e for e in events if e.get("ph") == "X"]


def make_svg(events, title, tmin, tmax, width, out_path):
    has_aiv = any("veccore" in e.get("pid", "") for e in events)
    ROW_H   = 18
    HEADER_H = 44
    AXIS_H   = 16
    LABEL_W  = 118
    CHART_W  = width - LABEL_W - 10

    n_aic = len(ROW_LABELS_AIC)
    n_aiv = len(ROW_LABELS_AIV) if has_aiv else 0
    nrows = n_aic + n_aiv
    total_h = HEADER_H + nrows * ROW_H + AXIS_H + 10

    tspan = tmax - tmin
    def tx(t): return LABEL_W + (t - tmin) / tspan * CHART_W

    lines = []
    def emit(s): lines.append(s)

    emit('<?xml version="1.0" encoding="UTF-8"?>')
    emit(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{total_h}">')
    emit(f'<rect x="0" y="0" width="{width}" height="{total_h}" fill="#1e1e2e" rx="0"/>')
    emit(f'<text x="{width/2:.1f}" y="16" font-family="monospace" font-size="12" '
         f'fill="#cdd6f4" text-anchor="middle" font-weight="bold">{title}</text>')

    # Legend
    lx = LABEL_W
    legend = [("MTE2",  "#fd8d3c"), ("MTE1",  "#41ab5d"), ("MMAD",   "#d94801"),
              ("FIXP",  "#e6550d"), ("SCALAR","#6baed6"), ("TPUSH",  "#f4a261"),
              ("TPOP",  "#e9c46a"), ("VEC",   "#9ecae1")]
    for lname, lcolor in legend:
        emit(f'<rect x="{lx:.1f}" y="22" width="10" height="9" fill="{lcolor}" rx="1"/>')
        emit(f'<text x="{lx+12:.1f}" y="31" font-family="monospace" font-size="8" '
             f'fill="#a6adc8" text-anchor="start">{lname}</text>')
        lx += 65

    # Row backgrounds + labels
    all_labels = ROW_LABELS_AIC + (ROW_LABELS_AIV if has_aiv else [])
    for r, label in enumerate(all_labels):
        y = HEADER_H + r * ROW_H
        bg = "#181825" if r % 2 == 0 else "#1a1a2e"
        emit(f'<rect x="{LABEL_W}" y="{y}" width="{CHART_W}" height="{ROW_H}" fill="{bg}"/>')
        # Divider between AIC and AIV sections
        if r == n_aic and has_aiv:
            emit(f'<line x1="0" y1="{y}" x2="{width}" y2="{y}" stroke="#585b70" stroke-width="1" stroke-dasharray="4,3"/>')
            emit(f'<text x="4" y="{y+10}" font-family="monospace" font-size="8" fill="#cba6f7">AIC</text>')
            emit(f'<text x="4" y="{y+20}" font-family="monospace" font-size="8" fill="#89dceb">AIV</text>')
        emit(f'<text x="{LABEL_W-4}" y="{y+ROW_H//2+4}" font-family="monospace" font-size="8" '
             f'fill="#585b70" text-anchor="end">{label}</text>')

    # Grid lines (every 0.5us, major at 1us)
    t = round(int(tmin * 2) / 2.0, 1)
    while t <= tmax + 0.01:
        xg = tx(t)
        is_major = abs(t - round(t)) < 0.05
        emit(f'<line x1="{xg:.1f}" y1="{HEADER_H}" x2="{xg:.1f}" y2="{HEADER_H+nrows*ROW_H}" '
             f'stroke="{"#313244" if is_major else "#252535"}" stroke-width="{"0.8" if is_major else "0.3"}"/>')
        if is_major:
            emit(f'<text x="{xg:.1f}" y="{HEADER_H+nrows*ROW_H+12}" font-family="monospace" font-size="8" '
                 f'fill="#585b70" text-anchor="middle">{t:.0f}us</text>')
        t = round(t + 0.5, 2)

    # Draw events
    for e in events:
        ts  = e.get("ts", 0)
        dur = e.get("dur", 0)
        pid = e.get("pid", "")
        name = e.get("name", "")
        stage = classify(name, pid)
        color = STAGE_COLOR.get(stage, "#888")

        if "veccore" in pid:
            row = n_aic + ROW_AIV.get(stage, 3)
        else:
            row = ROW_AIC.get(stage, 0)

        t_s = max(ts, tmin)
        t_e = min(ts + dur, tmax)
        if t_e < tmin or t_s > tmax:
            continue

        x1 = tx(t_s)
        bw = max(tx(t_e) - x1, 0.4)
        y  = HEADER_H + row * ROW_H + 2
        h  = ROW_H - 4
        detail = str(e.get("args", {}).get("detail", ""))[:80].replace('"', "'")
        emit(f'<rect x="{x1:.2f}" y="{y}" width="{bw:.2f}" height="{h}" '
             f'fill="{color}" rx="1" opacity="0.85">'
             f'<title>{name} ts={ts:.3f}us dur={dur:.4f}us {detail}</title></rect>')

    emit('</svg>')

    svg_text = "\n".join(lines)
    # Validate XML
    try:
        import xml.etree.ElementTree as ET
        ET.fromstring(svg_text)
        print("XML valid OK")
    except Exception as ex:
        print(f"XML validation FAILED: {ex}", file=sys.stderr)

    with open(out_path, "w") as f:
        f.write(svg_text)
    print(f"Written: {out_path}  ({len(events)} events, {tmin:.1f}–{tmax:.1f}us)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("trace")
    p.add_argument("--out",   default=None)
    p.add_argument("--title", default=None)
    p.add_argument("--tmin",  type=float, default=None)
    p.add_argument("--tmax",  type=float, default=None)
    p.add_argument("--width", type=int,   default=980)
    args = p.parse_args()

    events = load_events(args.trace)
    if not events:
        print("No X-phase events found", file=sys.stderr); sys.exit(1)

    all_ts = [e.get("ts", 0) for e in events]
    all_te = [e.get("ts", 0) + e.get("dur", 0) for e in events]
    auto_min = min(all_ts)
    auto_max = max(all_te)

    tmin = args.tmin if args.tmin is not None else auto_min
    tmax = args.tmax if args.tmax is not None else min(auto_max, auto_min + 10.0)

    out_path = args.out or str(Path(args.trace).parent / "pipeline.svg")
    title    = args.title or f"Pipeline: {Path(args.trace).parent.name}"

    make_svg(events, title, tmin, tmax, args.width, out_path)


if __name__ == "__main__":
    main()
