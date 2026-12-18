#!/usr/bin/env python3
"""kernel_decisions.py - run the search over a whole kernel set and rank the optimization candidates.

Input: a decisions CSV, one row per (kernel, decision point), saying what the kernel does TODAY:
    kernel,arch,decision,family,W,context,metric,current_strategy,current_U,elements,note
  kernel            kernel directory (or any id)          arch         a5 | a6
  decision          the stage, e.g. "stage3_pack"         family       weights family (convert_pack, broadcast, ...)
  W                 workload density (convert_pack)       context      scenario of a measured family
  metric            metric of a measured family           current_strategy / current_U   the kernel's present choice
  elements          elements the kernel processes (scales the predicted deltas)

For every row the tool estimates each candidate, prints the shortlist, and the expected gain of the
shortlist's best over the kernel's present choice. Rows are printed best-gain first: that is the list
of "highest optimization candidates". A present choice with nothing measured to anchor on is listed
as `current unmeasured` - it is a measurement to do, not a gain.

  kernel_decisions.py --decisions decisions.csv [--min-gain 0.0] [--json out.json]
  kernel_decisions.py --decisions decisions.csv --kernel QuantBf16toMXFp4Kernel --json p.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lowering_rank as LR  # noqa: E402

REQUIRED = ["kernel", "arch", "decision", "family", "current_strategy"]


def decide(rows_w, d, tol=0.33, max_k=4, u_max=4):
    """Estimates + shortlist + expected gain for one decision row."""
    arch, fam = d["arch"], d["family"]
    out = dict(kernel=d["kernel"], arch=arch, decision=d["decision"], family=fam, note=d.get("note", ""))
    if fam == "convert_pack":
        w = int(d.get("W") or 0)
        cands = LR.estimate_convert_pack(rows_w, arch, w, u_max=u_max)
        out.update(W=w, workload_bin=LR.bin_of_w(w))
    else:
        ctx = d.get("context") or None
        try:
            cands, ctxs, mets = LR.estimate_measured(rows_w, fam, arch, context=ctx,
                                                     workload_bin=d.get("workload_bin") or None, metric=d.get("metric") or None)
        except ValueError as e:
            out.update(error=str(e), candidates=[], shortlist=[])
            return out
        out.update(context=ctx, metric=(cands[0]["metric"] if cands else None))
    picks = LR.shortlist(cands, tol=tol, max_k=max_k)
    cur_s, cur_u = d["current_strategy"], int(d.get("current_U") or 1)
    cur = next((c for c in cands if c["strategy"] == cur_s and int(c["U"]) == cur_u), None)
    out["current"] = f"{cur_s}u{cur_u}" if fam == "convert_pack" else cur_s
    out["candidates"] = cands
    out["shortlist"] = [dict(strategy=c["strategy"], U=c["U"], estimate=c["estimate"], tag=c["tag"]) for c in picks]
    out["current_measured"] = cur is not None and cur.get("estimate") is not None
    out["current_in_shortlist"] = any(c["strategy"] == cur_s and int(c["U"]) == cur_u for c in picks) or \
        (cur is not None and cur["estimate"] is not None and picks and cur["estimate"] <= picks[0]["estimate"] * (1 + tol))
    if cur is not None and cur.get("estimate") is not None and picks:
        out["expected_current"] = cur["estimate"]
        out["expected_best"] = picks[0]["estimate"]
        out["expected_gain"] = 1 - picks[0]["estimate"] / cur["estimate"]
    else:
        out["expected_current"] = out["expected_best"] = out["expected_gain"] = None
    return out


def fmt(r):
    if r.get("error"):
        return f"{r['kernel']:<34} {r['arch']} {r['decision']:<18} ERROR: {r['error']}"
    short = ", ".join(f"{c['strategy']}u{c['U']}={c['estimate']:.0f}" if r["family"] == "convert_pack" else f"{c['strategy']}={c['estimate']:.0f}"
                      for c in r["shortlist"])
    if r["expected_gain"] is None:
        gain = "current unmeasured"
    else:
        gain = f"gain {r['expected_gain']:+6.1%}" + ("" if r["current_in_shortlist"] else "  <- current OUTSIDE the band")
    where = f"W={r['W']} bin {r['workload_bin']}" if r["family"] == "convert_pack" else f"{r['context']}"
    return (f"{r['kernel']:<34} {r['arch']} {r['decision']:<18} {where:<16} current {r['current']:<8} "
            f"{'-' if r['expected_current'] is None else format(r['expected_current'], '.0f'):>5} | shortlist: {short:<58} | {gain}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--weights", default=str(LR.DEFAULT_WEIGHTS))
    ap.add_argument("--kernel", help="only this kernel; also writes its predictions as a lowering_rank-style JSON")
    ap.add_argument("--arch", choices=["a5", "a6"])
    ap.add_argument("--min-gain", type=float, default=0.0, help="hide rows with an expected gain below this")
    ap.add_argument("--tol", type=float, default=0.33)
    ap.add_argument("--u-max", type=int, default=4)
    ap.add_argument("--json")
    a = ap.parse_args(argv)

    with open(a.decisions, newline="") as f:
        decs = [d for d in csv.DictReader(f) if d.get("kernel")]
    miss = [i for i, d in enumerate(decs) if any(not d.get(k) for k in REQUIRED)]
    if miss:
        sys.exit(f"decision rows {miss} miss a required column {REQUIRED}")
    rows_w = LR.load_weights(a.weights)
    res = [decide(rows_w, d, tol=a.tol, u_max=a.u_max) for d in decs
           if (not a.kernel or d["kernel"] == a.kernel) and (not a.arch or d["arch"] == a.arch)]
    if a.kernel and len(res) == 1 and a.json:
        r = res[0]
        r.update(family=r["family"], arch=r["arch"], tol=a.tol, u_max=a.u_max)
        r["candidates"] = [{k: v for k, v in c.items()} for c in r["candidates"]]
        Path(a.json).write_text(json.dumps(r, indent=1, default=str))
    shown = [r for r in res if r.get("error") or r["expected_gain"] is None or r["expected_gain"] >= a.min_gain or not r["current_in_shortlist"]]
    shown.sort(key=lambda r: -(r["expected_gain"] if r.get("expected_gain") is not None else -1.0))
    print(f"{len(res)} decision rows; {len(shown)} shown (gain >= {a.min_gain:.0%}, current outside the band, or nothing to anchor on)")
    for r in shown:
        print(fmt(r))
    if a.json and not a.kernel:
        Path(a.json).write_text(json.dumps(res, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
