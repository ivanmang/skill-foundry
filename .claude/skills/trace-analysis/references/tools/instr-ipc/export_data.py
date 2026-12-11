"""Build the JSON one Instr IPC / Warp IPC figure is drawn from. No charting."""

from __future__ import annotations

from pathlib import Path

from trace import active_bin_ipc, load_ivals, pipe_ivals, union_segments

COLORS = {
    "LDS": "#E8833A",
    "FFMA": "#4A6FA5",
    "F2F": "#3A9188",
    "FFMA_I": "#7B9FC7",
    "FADD": "#6FA054",
    "STS": "#B5722F",
    "F2F_I": "#57AFA5",
}
FALLBACK = [
    "#4A6FA5", "#E8833A", "#3A9188", "#B5722F", "#6FA054", "#7B9FC7",
    "#8B6B9E", "#A85751",
]


def _short(op: str) -> str:
    return op.removeprefix("SIMT_").removeprefix("RV_")


def issue_curve(ivals, span, bw):
    """Active IPC on the bins these intervals cover. Idle bins are left out."""
    xs, ys = active_bin_ipc(ivals, span, bw)
    return [(x, y) for x, y in zip(xs, ys) if y > 0]


def band(curve):
    ys = [y for _, y in curve]
    peak = max(ys) if ys else 0.0
    pos = [y for y in ys if y > 0]
    low = min(pos) if pos else 0.0
    return peak, low


def mean(pairs):
    ys = [y for _, y in pairs]
    return (sum(ys) / len(ys)) if ys else 0.0


def issue_series(ivals, span, bw):
    """Active IPC in every bin, including the empty ones. Same value as the dark line."""
    xs, ys = active_bin_ipc(ivals, span, bw)
    return list(zip(xs, ys))


def _omitted(op: str, omit: set[str]) -> bool:
    if not omit:
        return False
    short = _short(op)
    return op in omit or short in omit


def build_payload(
    instr: Path,
    *,
    vf: int,
    bin_width: int,
    scope: str,
    vf_op: str,
    title: str,
    subtitle: str,
    min_issues: int,
    pipes: list[str] | None = None,
    omit: set[str] | None = None,
    rvec_warps: bool = False,
    n_warps: int | None = None,
    pipe_panels: list[str] | None = None,
    origin_first: bool = False,
) -> dict:
    omit = {o.upper() for o in (omit or set())}
    span, events, once, n_warps_used, notes = load_ivals(
        instr, vf=vf, vf_op=vf_op, pipes=pipes, n_warps=n_warps
    )
    # --origin first: rezero every event to the first kept issue so a front
    # stall before the body leaves the window (use with --pipes RVEC).
    if origin_first and (events or once):
        lo0 = min([e[0] for e in events] + [o[0] for o in once])
        events = [(lo - lo0, hi - lo0, op, w) for lo, hi, op, w in events]
        once = [(lo - lo0, hi - lo0, op, t) for lo, hi, op, t in once]
        span = span - lo0
        notes = list(notes) + [f"x-axis origin shifted to first kept issue (VF-rel tick {lo0})"]
    else:
        lo0 = 0
    # ``pipes`` already kept the module. ``--omit`` hides rows and bars only.
    # The IPC lines below are computed from ``population``, before that hide.
    # Warp 0 is only meaningful on a SIMT RVEC* body. SIMD and any other
    # module count every issue in the window.
    if scope == "instr" and rvec_warps:
        # Warp 0, plus a once-per-VF PC kept on that same line so it stays visible.
        population = [e for e in events if e[3] == 0] + [
            (lo, hi, op, -1) for lo, hi, op, _ in once
        ]
    else:
        population = list(events) + [(lo, hi, op, -1) for lo, hi, op, _ in once]
    visible = [e for e in population if not _omitted(e[2], omit)]

    counts, ivals_of = {}, {}
    for lo, hi, op, _ in visible:
        counts[op] = counts.get(op, 0) + 1
        ivals_of.setdefault(op, []).append((lo, hi))

    ops, fi = {}, 0
    for op in sorted(counts, key=lambda n: -counts[n]):
        short = _short(op)
        segs = union_segments(ivals_of[op], gap=1)
        curve = issue_curve(ivals_of[op], span, bin_width)
        series = issue_series(ivals_of[op], span, bin_width)
        peak, low = band(curve)
        ops[short] = {
            "count": counts[op],
            "color": COLORS.get(short, FALLBACK[fi % len(FALLBACK)]),
            "bars": ivals_of[op],
            "segs": segs,
            "curve": curve,
            "series": series,
            "peak": peak,
            "low": low,
            "avg": mean(series),
            "show_line": counts[op] >= min_issues,
        }
        fi += 1

    for prefix in pipe_panels or []:
        ivals = pipe_ivals(instr, vf, vf_op, [prefix])
        if not ivals or prefix in ops:
            continue
        if lo0:  # follow the --origin first shift
            ivals = [(lo - lo0, hi - lo0) for lo, hi in ivals if hi > lo0]
        segs = union_segments(ivals, gap=1)
        curve = issue_curve(ivals, span, bin_width)
        series = issue_series(ivals, span, bin_width)
        peak, low = band(curve)
        ops[prefix] = {
            "count": len(ivals),
            "color": "#5c4e78",
            "bars": ivals,
            "segs": segs,
            "curve": curve,
            "series": series,
            "peak": peak,
            "low": low,
            "avg": mean(series),
            "show_line": True,
            # Aggregate pipe, not an opcode: stays out of the Gantt rows, the
            # legend, and the Stack; it is drawn as its own focus panel only.
            "panel": True,
        }

    xs0, ys0 = active_bin_ipc([(lo, hi) for lo, hi, _, _ in population], span, bin_width)
    warp_rows = []
    if scope == "warp":
        buckets = [[] for _ in range(n_warps_used)]
        ivals_w = [[] for _ in range(n_warps_used)]
        for lo, hi, op, w in population:
            if w < 0 or w >= n_warps_used:
                continue
            # The warp line counts every opcode in the module, including --omit.
            ivals_w[w].append((lo, hi))
            if _omitted(op, omit):
                continue
            short = _short(op)
            buckets[w].append([lo, hi, short])
        for w in range(n_warps_used - 1, -1, -1):
            segs = union_segments(ivals_w[w], gap=1)
            curve = issue_curve(ivals_w[w], span, bin_width)
            series = issue_series(ivals_w[w], span, bin_width)
            peak, low = band(curve)
            warp_rows.append({
                "id": w,
                "bars": buckets[w],
                "curve": curve,
                "peak": peak,
                "low": low,
                "avg": mean(series),
            })

    return {
        "span": span,
        "vf": vf,
        "nWarps": n_warps_used,
        "notes": notes,
        "scope": scope,
        "bin": bin_width,
        "title": title,
        "subtitle": subtitle,
        "stack": [k for k, v in ops.items() if not v.get("panel")],
        "ops": ops,
        "overall": list(zip(xs0, ys0)),
        "overallPeak": max(ys0, default=0),
        "overallAvg": mean(list(zip(xs0, ys0))),
        "warpRows": warp_rows,
        "colors": COLORS,
    }
