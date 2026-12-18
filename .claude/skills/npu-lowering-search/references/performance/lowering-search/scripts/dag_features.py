#!/usr/bin/env python3
"""dag_features.py - step 2 of the search process: structural features of a candidate from its DAG.

Two inputs:

1. An op-sequence JSON you write for one candidate (a few lines each):
     {"arch": "a6", "name": "s3", "steps": [
        {"op": "vcvt", "dst": ["p"], "src": ["s"], "rmw": false, "attrs": "PART_P0 MERGING"},
        {"op": "vcvt", "dst": ["p"], "src": ["s"], "rmw": true,  "attrs": "PART_P1 MERGING"},
        {"op": "vsts", "dst": [],   "src": ["p"], "mode": "PK_B32"}]}
   `rmw: true` marks a read-modify-write destination (MODE_MERGING): it adds the RAW edge that
   makes the merge chain serial.

2. JieonYoon's synthesiser (`JieonYoon/pto-isa/npu_synth`, left untouched, imported in place):
     dag_features.py --npu-synth-path /path/to/npu_synth --n-q-reg 1,2 [--companions] [--top 6]
   Every route `solve_plans` finds becomes a candidate. `--companions` adds the work each residual
   layout forces outside the synthesizer's model (scale broadcast in that layout, arithmetic,
   NaN saturation) - the part that inverted its ranking against hardware.

Features per candidate:
  D            chain depth the consumer waits on (longest RAW chain through the destinations)
  EXQ / LNQ    instruction counts per queue on the target arch (A6: ADD_CONV+MUL+MOV vs SLIDE+LNEXP;
               A5: SLIDE pinned to EXQ0 and counted separately)
  LSU          loads / stores
  dests        distinct destination registers; live = the most alive at once (live-range overlap)
  lb_a5 / lb_a6  issue lower bound: A5  n_slide + ceil(n_exq / 2)      A6  max(ceil(n_exq / 2), n_lnq)
These are issue lower bounds (`predicted (cost model)`), not cycle estimates.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

# ----------------------------------------------------------------------------- op classes
LNQ_A6 = {"vintlv", "vdintlv", "vselr", "vselrv2", "vpack", "vpackv2", "vcmax", "vcmaxv2", "vcadd", "vcpadd"}
SLIDE_A5 = LNQ_A6 | {"vcgmaxv2"}                      # pinned to EXQ0 on A5
EXQ_ADD_CONV = {"vcvt", "vcgmaxv2", "vcgmax", "vadd", "vsub", "vmax", "vmin", "vmaxs", "vmins", "vcmps", "vsel", "vabs", "vaddvs"}
EXQ_MUL = {"vmul", "vmuls", "vmadd", "vmula", "vfma", "vfms"}
EXQ_MOV = {"vor", "vand", "vxor", "vnot", "vdup", "vshl", "vshrs", "vshls", "vandvs"}
LOADS = {"vlds", "vld", "vldus"}
STORES = {"vsts", "vst", "vstus"}


def classify(op: str, arch: str) -> str:
    """Queue of one instruction on one architecture."""
    o = op.lower()
    if o in LOADS:
        return "LOAD"
    if o in STORES:
        return "STORE"
    if o in EXQ_ADD_CONV:
        return "EXQ"
    if o in EXQ_MUL:
        return "EXQ"
    if o in EXQ_MOV:
        return "EXQ"
    if o in SLIDE_A5:
        return "LNQ" if arch == "a6" else "SLIDE"
    if o in ("vexp", "vexpdif", "vdiv", "vsqrt", "vln", "vrec", "vrsqrt"):
        return "LNQ" if arch == "a6" else "EXQ"
    return "EXQ"                                  # unknown arithmetic: count it on the EXQ pair


def features(steps, arch="a6"):
    """steps: dicts with op, dst (list), src (list), optional rmw."""
    last_writer, depth = {}, []
    counts = {"EXQ": 0, "LNQ": 0, "SLIDE": 0, "LOAD": 0, "STORE": 0}
    dests, alive, max_live = set(), set(), 0
    edges = []
    for i, s in enumerate(steps):
        cls = classify(s["op"], arch)
        counts[cls] += 1
        producers = [last_writer[r] for r in s.get("src", []) if r in last_writer]
        for d in s.get("dst", []):
            if s.get("rmw") and d in last_writer:
                producers.append(last_writer[d])       # MODE_MERGING: the new PART merges into the old dest
        depth.append(1 + max((depth[p] for p in producers), default=0))
        edges += [(p, i) for p in producers]
        for d in s.get("dst", []):
            last_writer[d] = i
            dests.add(d)
            alive.add(d)
        max_live = max(max_live, len(alive))
        for r in s.get("src", []):                     # last consumer releases the register
            if r in alive and r not in s.get("dst", []) and \
                    not any(r in t.get("src", []) for t in steps[i + 1:]):
                alive.discard(r)
    n_exq, n_slide, n_lnq = counts["EXQ"], counts["SLIDE"], counts["LNQ"]
    lb_a5 = n_slide + math.ceil(n_exq / 2)
    lb_a6 = max(math.ceil((n_exq + (n_slide if arch == "a6" else 0)) / 2), n_lnq + (n_slide if arch == "a6" else 0))
    return dict(arch=arch, D=max(depth, default=0), **counts, dests=len(dests), max_live=max_live,
                accumulates=any(s.get("rmw") for s in steps), lb_a5=lb_a5, lb_a6=lb_a6, edges=edges)


# ----------------------------------------------------------------------------- npu_synth adapter
# Companion work per residual layout, per tile iteration, NOT modelled by npu_synth
# (JieonYoon/pto-isa msd_p1e_pass2_vf/LAYOUT_AND_MATH.md, README.md EXU mix):
#   natural      : scale broadcast E2B x32 + self-vintlv          (baseline)
#   full PART    : E2B x8 + one vdintlv per broadcast (alpha, beta)   -> 2 vdintlv / iteration
#   DINTLV half  : E2B x16 only (the route already holds the one vintlv that joins the two q VLs)
#   arithmetic   : per residual register: vcvt widen (already in the route), vmul (q*alpha),
#                  vcmps + vsel (NaN -> +Inf), vsub (x - .)
# Per PLAN (one tile or one quarter of it): npu_synth charges shared loads and shuffles once per
# plan, so a route built from several quarters (the half layout) re-charges them - a known
# limitation of the synthesiser, inherited here.
COMPANIONS = {
    "natural":     [("vlds", "LOAD", 2), ("vintlv", "SLIDE", 2)],
    "full_part":   [("vlds", "LOAD", 2), ("vdintlv", "SLIDE", 2)],
    "half":        [("vlds", "LOAD", 1)],
    "unclassified": [],
}


def _classify_residuals(plans, NL):
    """Layout class of a plan's residuals, by occupancy equality with the named layouts."""
    full = {NL.opt_part_x(k) for k in range(4)}
    halves = {NL.intermediate_half_x(k, h) for h in (0, 1) for k in range(4)}
    for p in plans:
        occs = [tuple(r.occ) for r in p.residuals]
        if all(o in full for o in occs):
            p.__dict__["layout_class"] = "full_part"
        elif all(o in halves for o in occs):
            p.__dict__["layout_class"] = "half"
        else:
            p.__dict__["layout_class"] = "unclassified"


def npu_synth_routes(path, n_q_regs, companions=False, top=6, mermaid=None):
    sys.path.insert(0, str(path))
    import synthesizer as S
    import named_layouts as NL
    import render as R
    out = []
    for n in n_q_regs:
        plans = S.solve_plans(S.TileSpec(n_q_reg=n))
        _classify_residuals(plans, NL)
        for rank, p in enumerate(plans[:top]):
            steps = list(p.meet_steps) + list(p.pack_path)
            seq = [dict(op=s.op, dst=list(s.dst), src=list(s.src)) for s in steps]
            f = features(seq, "a6")
            f5 = features(seq, "a5")
            comp = []
            if companions:
                for op, cls, n_i in COMPANIONS[p.layout_class]:
                    comp += [dict(op=op, dst=[], src=[])] * n_i
                comp += [dict(op="vmul", dst=[], src=[])] * len(p.residuals)
                comp += [dict(op="vcmps", dst=[], src=[])] * len(p.residuals)
                comp += [dict(op="vsel", dst=[], src=[])] * len(p.residuals)
                comp += [dict(op="vsub", dst=[], src=[])] * len(p.residuals)
                fc, fc5 = features(seq + comp, "a6"), features(seq + comp, "a5")
            else:
                fc, fc5 = f, f5
            cpe, tot = p.cost_per_elem, p.total_cost            # properties on Plan
            cpe, tot = (cpe(), tot()) if callable(cpe) else (cpe, tot)
            out.append(dict(n_q_reg=n, rank=rank + 1, synth_cost_per_elem=round(cpe, 3),
                            synth_total=tot, critical_path=S.critical_path(p),
                            layout_class=p.layout_class, n_residuals=len(p.residuals), n_out=p.n_out,
                            route_only_a6=f, route_only_a5=f5, with_companions_a6=fc, with_companions_a5=fc5,
                            steps=[f"{s.op}" + (f".{s.mode}" if s.mode else "") + (f"(P{s.part})" if s.part is not None else "")
                                   for s in steps]))
            if mermaid and rank < 3:
                Path(mermaid).parent.mkdir(parents=True, exist_ok=True)
                Path(f"{mermaid}.nq{n}.r{rank + 1}.mmd").write_text(R.fmt_dag_mermaid(p, title=f"n_q_reg={n} #{rank + 1}"))
    return out


# ----------------------------------------------------------------------------- CLI
def _row(name, f):
    return (f"{name:<34} D={f['D']:<3} EXQ={f['EXQ']:<3} " + (f"LNQ={f['LNQ']:<3} " if f["arch"] == "a6" else f"SLIDE={f['SLIDE']:<3} ")
            + f"LD={f['LOAD']:<2} ST={f['STORE']:<2} dests={f['dests']:<2} live={f['max_live']:<2} "
            f"acc={'y' if f['accumulates'] else 'n'}  lb_a5={f['lb_a5']:<3} lb_a6={f['lb_a6']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ops", nargs="?", help="op-sequence JSON (one candidate, or a list under 'candidates')")
    ap.add_argument("--npu-synth-path", help="directory of JieonYoon's npu_synth (synthesizer.py et al.)")
    ap.add_argument("--n-q-reg", default="1,2")
    ap.add_argument("--companions", action="store_true")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--mermaid", help="write Mermaid DAGs of the top 3 routes per tile to <prefix>.nqN.rK.mmd")
    ap.add_argument("--json", help="also write the features to this file")
    a = ap.parse_args(argv)

    if a.npu_synth_path:
        res = npu_synth_routes(a.npu_synth_path, [int(x) for x in a.n_q_reg.split(",")],
                               companions=a.companions, top=a.top, mermaid=a.mermaid)
        print(f"npu_synth routes ({'with' if a.companions else 'without'} companion work) - "
              f"synth cost is JieonYoon's unit-weight placeholder, NOT cycles")
        for r in res:
            f6 = r["with_companions_a6"] if a.companions else r["route_only_a6"]
            f5 = r["with_companions_a5"] if a.companions else r["route_only_a5"]
            print(f"\nn_q_reg={r['n_q_reg']} #{r['rank']}  layout={r['layout_class']}  residuals={r['n_residuals']}  "
                  f"synth cost/elem={r['synth_cost_per_elem']}  critical path={r['critical_path']}")
            print("  " + _row("A6", f6))
            print("  " + _row("A5", f5))
            print("  route: " + " ".join(r["steps"]))
        if a.json:
            Path(a.json).write_text(json.dumps(res, indent=1))
        return 0

    if not a.ops:
        ap.error("give an op-sequence JSON or --npu-synth-path")
    doc = json.loads(Path(a.ops).read_text())
    arch = doc.get("arch", "a6")
    cands = doc["candidates"] if "candidates" in doc else [(doc.get("name", "candidate"), doc["steps"])]
    res = {}
    for name, steps in cands:
        for ar in ("a6", "a5"):
            f = features(steps, ar)
            res[f"{name}@{ar}"] = f
            print(_row(f"{name} [{ar}]", f))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
