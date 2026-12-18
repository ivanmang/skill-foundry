#!/usr/bin/env python3
"""lowering_rank.py - expected cost and candidate shortlist for one lowering decision.

Steps 4-5 of the search process (../search-method.md):
  estimate    expected cost per candidate, by provenance:
                measured  a measured cell exists for (arch, family, W, strategy, U)
                interp    linear in W between measured grid points
                model     measured cell x DP cost ratio (baseline pressure / custom profile)
                -         nothing to anchor on
  shortlist   every candidate with expected cost <= (1 + tol) x best, capped at --max
              (minimum --min, so the model's margin always gets one check)

The DP for the convert+pack family is transcribed from vcvt_dp_selector.py, embedded in
pto-vmi/docs/merge_mode_report_gen.txt Part 8c, with the Part-6 revision (arch_spill_penalty).
Stdlib only.

  lowering_rank.py --family convert_pack --arch a6 --w 2
  lowering_rank.py --family convert_pack --arch a5 --w 6 --current s2,1
  lowering_rank.py --family convert_pack --arch a6 --pick s3,2
  lowering_rank.py --family broadcast --arch a6 --context B16_real_256x256
  lowering_rank.py --family layout_residual --arch a5 --metric vf_real
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import socket
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_WEIGHTS = HERE.parent / "weights.csv"

# ----------------------------------------------------------------------------- workload bins
# merge_mode_4slide_marp.md: W measured across 240 convert+pack kernels.
BIN_SHARE = {"0": 0.28, "1": 0.03, "2-3": 0.21, "4-5": 0.19, "6-12": 0.30}
BIN_ORDER = ["0", "1", "2-3", "4-5", "6-12"]
BIN_OF_W = {"0": 0, "1": 1, "2-3": 2, "4-5": 4, "6-12": 8}   # bin -> grid W that represents it
BIN_LIVES = {
    "0": "bare casts - load, convert, store",
    "1": "affine casts - convert, mul/add, convert",
    "2-3": "dequant + bf16-input quant",
    "4-5": "fp32-input quant + sigmoid/silu",
    "6-12": "FA softmax + fused activation casts (gelu / swiglu / rope)",
}


def bin_of_w(w: int) -> str:
    """Workload bin of a workload density W (independent EXU fill ops between producer and consumer)."""
    if w <= 0:
        return "0"
    if w == 1:
        return "1"
    if w <= 3:
        return "2-3"
    if w <= 5:
        return "4-5"
    return "6-12"


# ----------------------------------------------------------------------------- DP: convert+pack
# Strategy table (vcvt_dp_selector.py STRATEGIES).  D = chain depth the consumer waits on,
# n = narrow-stage EXU instrs, r = dest VREGs per window, accumulates = dests stay live.
STRATEGIES = {
    "s0": dict(label="MERGING", D=4, n=4, r=1, accumulates=True, stores=1),
    "s3": dict(label="MERGE2PK", D=2, n=4, r=2, accumulates=True, stores=2),
    "s2": dict(label="PK2", D=1, n=6, r=2, accumulates=False, stores=2),
    "s1": dict(label="ZEROING", D=1, n=7, r=1, accumulates=False, stores=1),
}
S_ORDER = ["s0", "s1", "s2", "s3"]
U_AVAIL = [1, 2, 4, 8]
# A5 has no MODE_MERGING -> s0/s3 are unspellable (merge_mode_summary_marp.md slide 14).
LEGAL = {"a6": ["s0", "s1", "s2", "s3"], "a5": ["s1", "s2"]}

# Cost coefficients, grounded in the davidV121 CA model (vcvt_dp_selector.py).
DP = dict(
    P_PORTS=2,            # ADD_CONV issue ports (EXU0+EXU1) - same on A5 and A6
    SRC_LIVE=8,           # source regs live at the narrow stage
    VREG_BUDGET=32,       # architectural (compiler-visible) VREG budget
    CONV_FU="ADD_CONV",   # VCVT's functional unit
    FU_CONTENTION=0.40,   # fill lost when the workload instr shares the convert's FU
    U_MERGE_CAP=4,        # overlapping MERGE chains the scheduler handles cleanly
    OVERLAP_PEN=3.0,
    HIDDEN_RESID=0.10,
    EXPOSED_PEN=1.00,
    WORK_COST=1.00,
    DISCOUNT_K=0.05,
    INSTR_K=0.15,
    STORE_K=0.05,
    SLACK_REWARD=0.02,
    SPILL_PEN=1.5,
    SPILL_BAR_COST=2.0,   # Part 6: SMEM_BAR stalls per spill pair (measured 1.5-2.8)
)
CA_LATENCIES = {"VCVT_F2F": 4, "VADD_f32": 4, "VMUL": 5, "VABS_FP": 3, "VOR_b32": 3, "VABS_INT": 3}
FU_OF = {"VCVT_F2F": "ADD_CONV", "VADD_f32": "ADD_CONV", "VMUL": "MUL",
         "VABS_FP": "MOV", "VOR_b32": "MOV", "VABS_INT": "ADD_CONV"}


def synthetic_profile(w: int, fu: str = "ADD_CONV"):
    """One window of the synthetic uniform workload: W independent EXU fill units."""
    return [{"fill": 0.5, "tput": 1.0, "fu": fu} for _ in range(w)]


def latency_aware_profile(names):
    """Profile from actual instruction names (latency + FU from the CA-model table)."""
    return [{"name": n, "fill": None, "tput": 1.0, "fu": FU_OF.get(n, "ADD_CONV"),
             "lat": CA_LATENCIES.get(n, 4)} for n in names]


def effective_fill(instr, D=None):
    fu = instr.get("fu", "ADD_CONV")
    base = instr["fill"]
    if base is None:
        base = min(instr["lat"] - 1, D - 1) * 0.5
    return base * (1.0 - DP["FU_CONTENTION"]) if fu == DP["CONV_FU"] else base


def peak_pressure(U, S, baseline):
    st = STRATEGIES[S]
    conv_live = U * st["r"] if st["accumulates"] else 2 * st["r"]
    return baseline + DP["SRC_LIVE"] + conv_live


def arch_spill_penalty(U, S, W):
    """Part 6 revision: architectural overflow (32) -> compiler spill -> SMEM_BAR stall."""
    D = STRATEGIES[S]["D"]
    if D <= 1 or U < 8:
        return 0.0
    w_factor = max(0.0, 1.0 - abs(W - 2) / 6.0)      # inverted-U, worst at W=2 (measured)
    return DP["SPILL_BAR_COST"] * (U - 4) * D * 8 * (0.3 + 0.7 * w_factor)


def dp_cost(profile, U, S, baseline=0.0, model="original"):
    """cost = chain_cost + Marginal*W_ops + instr + store + pressure - slack_reward  (dimensionless).

    model 'original'  merge_overlap_penalty + vreg_spill          (validated 4/5 on the A6 grid)
    model 'revised'   arch_spill_penalty replaces both             (the cliff mechanism from the dumps)
    """
    st = STRATEGIES[S]
    D, n_conv, stores = st["D"], st["n"], st["stores"]
    Wfill = sum(effective_fill(u, D) for u in profile)
    W_ops = sum(u["tput"] for u in profile)
    W = int(round(W_ops))

    sib_fill = (U - 1) * 1.0
    eff_Wfill = Wfill if U >= 2 else 0.0
    total_fill = sib_fill + eff_Wfill
    bubbles = D - 1
    uncovered = max(0.0, bubbles - total_fill)
    hidden = uncovered == 0.0
    slack = max(0.0, total_fill - bubbles)
    chain_cost = uncovered * DP["EXPOSED_PEN"] + (D * DP["HIDDEN_RESID"] if hidden else 0.0)

    Marginal = DP["WORK_COST"] - D * DP["DISCOUNT_K"]
    if model == "revised":
        pressure = arch_spill_penalty(U, S, W)
    else:
        overlap = DP["OVERLAP_PEN"] * max(0, U - DP["U_MERGE_CAP"]) * st["r"] if st["accumulates"] else 0.0
        over = max(0.0, peak_pressure(U, S, baseline) - DP["VREG_BUDGET"])
        pressure = overlap + over * DP["SPILL_PEN"]
    instr_cost = n_conv * DP["INSTR_K"]
    store_cost = stores * DP["STORE_K"]
    slack_reward = DP["SLACK_REWARD"] * slack
    return chain_cost + Marginal * W_ops + instr_cost + store_cost + pressure - slack_reward


# ----------------------------------------------------------------------------- weights table
COLUMNS = ["arch", "stack", "family", "kernel", "case_id", "context", "W", "workload_bin", "strategy", "U",
           "metric", "value", "instrs", "ipc", "stall_top", "source", "measured_on", "date", "provenance", "valid", "note"]


def load_weights(path=DEFAULT_WEIGHTS):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def valid(rows):
    return [r for r in rows if r.get("valid", "True") == "True"]


def _f(r, k):
    try:
        return float(r[k])
    except (KeyError, TypeError, ValueError):
        return None


def _mean(xs):
    return sum(xs) / len(xs)


# ----------------------------------------------------------------------------- which measurement
# Numbers are per simulator generation and per box: never average one box's cells with another's.
# This box's rows win when it has the cell; LS_BOX=published forces the transcribed table.
SYNTH_KERNELS = ("vcvt_mode_workload", "LsMergeSweepKernel")


def this_box():
    return os.environ.get("LS_HOST", socket.gethostname()).lower()


def prefer_box(sel):
    """Of the rows of ONE cell: this box's measurements if it has any, else the transcribed ones.
    LS_BOX=published ignores this box's rows (used by the tests that pin the transcribed table)."""
    host, mode = this_box(), os.environ.get("LS_BOX", "").lower()
    if mode == "published":
        return [r for r in sel if host not in r.get("measured_on", "").lower()]
    mine = [r for r in sel if host in r.get("measured_on", "").lower()]
    rest = [r for r in sel if host not in r.get("measured_on", "").lower()]
    if mine:
        return mine
    transcribed = [r for r in rest
                  if r.get("kernel") == "vcvt_mode_workload" or not str(r.get("source", "")).startswith("measure_variants.py")]
    return transcribed if transcribed else rest        # another box's harness rows only if nothing transcribed exists


# ----------------------------------------------------------------------------- convert+pack
def _synth(rows, arch):
    return [r for r in rows if r["family"] == "convert_pack" and r["arch"] == arch and r["kernel"] in SYNTH_KERNELS]


def grid_ws(rows, arch):
    return sorted({int(r["W"]) for r in _synth(rows, arch)})


def measured_cell(rows, arch, w, s, u):
    sel = prefer_box([r for r in _synth(rows, arch) if int(r["W"]) == w and r["strategy"] == s and int(r["U"]) == u])
    return _mean([float(r["value"]) for r in sel]) if sel else None


def estimate_convert_pack(rows, arch, w, p0=0.0, profile=None, u_max=4, allow_cliff=False, model="original"):
    """Expected busy cycles for every legal (strategy, U); one record per candidate."""
    ws = grid_ws(rows, arch)
    out = []
    for s in LEGAL[arch]:
        st = STRATEGIES[s]
        for u in U_AVAIL:
            if u > u_max:
                continue
            rec = dict(family="convert_pack", arch=arch, W=w, workload_bin=bin_of_w(w), strategy=s, U=u,
                       D=st["D"], n=st["n"], stores=st["stores"], accumulates=st["accumulates"],
                       cliff=(st["accumulates"] and u == 8), estimate=None, tag="-")
            if rec["cliff"] and not allow_cliff:
                rec["policy"] = "excluded: merge at U=8 is the arch-VREG spill cliff"
            base, tag = None, "-"
            if w in ws:
                base, tag = measured_cell(rows, arch, w, s, u), "measured"
            elif ws:
                lo = max([x for x in ws if x <= w], default=None)
                hi = min([x for x in ws if x >= w], default=None)
                if lo is None or hi is None:                       # outside the grid: clamp
                    b = lo if lo is not None else hi
                    base, tag = measured_cell(rows, arch, b, s, u), "interp(clamped)"
                elif lo == hi:
                    base, tag = measured_cell(rows, arch, lo, s, u), "measured"
                else:
                    a, b = measured_cell(rows, arch, lo, s, u), measured_cell(rows, arch, hi, s, u)
                    if a is not None and b is not None:
                        base, tag = a + (b - a) * (w - lo) / (hi - lo), "interp"
            if base is not None and (p0 > 0 or profile is not None):
                prof = profile if profile is not None else synthetic_profile(w)
                ref = dp_cost(synthetic_profile(w), u, s, 0.0, model)
                if ref > 0:
                    base, tag = base * dp_cost(prof, u, s, p0, model) / ref, "model"
            rec["estimate"], rec["tag"] = base, tag
            out.append(rec)
    return out


# ----------------------------------------------------------------------------- any measured family
METRIC_PREFERENCE = ["busy_cycles", "simd_cycles", "vf_real", "kernel_ticks", "ticks", "simd", "delta_pct",
                     "issue_bound"]


def family_contexts(rows, family, arch):
    return sorted({r["context"] for r in valid(rows) if r["family"] == family and r["arch"] == arch})


def family_metrics(rows, family, arch):
    return sorted({r["metric"] for r in valid(rows) if r["family"] == family and r["arch"] == arch})


def estimate_measured(rows, family, arch, context=None, workload_bin=None, metric=None):
    """Expected cost = mean of the valid measured rows per (strategy, U) in one context."""
    sel = [r for r in valid(rows) if r["family"] == family and r["arch"] == arch]
    if not sel:
        return [], [], []
    if context is None:
        ctxs = {r["context"] for r in sel}
        if len(ctxs) > 1:
            # averaging a strategy across scenarios (e.g. B8 / B16 / B32 broadcasts) is meaningless
            raise ValueError(f"{family}/{arch} has {len(ctxs)} contexts - pass --context: {', '.join(sorted(ctxs))}")
        context = next(iter(ctxs))
    sel = [r for r in sel if r["context"] == context]
    if workload_bin is not None:
        sel = [r for r in sel if r["workload_bin"] == workload_bin]
    if metric is None:
        mets = family_metrics(rows, family, arch)
        metric = next((m for m in METRIC_PREFERENCE if m in mets), mets[0])
    sel = [r for r in sel if r["metric"] == metric]
    groups = {}
    for r in sel:
        groups.setdefault((r["strategy"], int(r["U"]) if r["U"] else 1), []).append(r)
    out = []
    for (s, u), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        rs = prefer_box(rs)
        if not rs:
            continue                    # e.g. LS_BOX=published and only this box measured the cell
        u = int(u) if u else 1
        # a cell built only of model rows stays a proposal in the output (family layout_model)
        tag = "model" if all(r.get("provenance") == "model" for r in rs) else "measured"
        out.append(dict(family=family, arch=arch, workload_bin=workload_bin or "", context=context or "", strategy=s, U=u,
                        metric=metric, estimate=_mean([float(r["value"]) for r in rs]), tag=tag,
                        cases=[r["case_id"] for r in rs], note=rs[-1].get("note", "")))
    return out, family_contexts(rows, family, arch), family_metrics(rows, family, arch)


# ----------------------------------------------------------------------------- working layouts (family layout_work)
# A "working layout" is where the elements sit in registers while the stage computes. Every stream
# (data, the other data operand, the per-group scales) arrives in some layout and the result must
# leave in the required output layout. The search must cost EVERY layout of the move graph as the
# working layout, not only "move the inputs to the reference layout" or "move the output":
#   baseline_*  the kernel as written
#   in_*        only the inputs were moved (to the reference / output layout)
#   out_*       only the output conversion was changed (compute in an input layout, convert at the end)
#   mid_*       an INTERMEDIATE working layout: streams on both sides moved part of the way, the
#               last step to the output layout taken by a store dist-mode or one op
# Nothing here is a default: the winner is per problem and per architecture (see the measured cells
# and the non-examples in case-writing/intermediate-layouts.md).

LAYOUT_KINDS = ("baseline", "in", "out", "mid")


def layout_key(strategy):
    """The layout name of a strategy: the kind prefix (and a baseline_ prefix) removed."""
    k = strategy
    if k.startswith("baseline_"):
        k = k[len("baseline_"):]
    return k.split("_", 1)[1] if k.split("_", 1)[0] in ("in", "out", "mid") else k


def kind_of(strategy):
    """(kind, moved) of a layout_work strategy name; moved = which ends were moved."""
    if strategy.startswith("baseline_"):
        moved = strategy[len("baseline_"):].split("_", 1)[0]
        return "baseline", (moved if moved in ("in", "out", "mid") else "?")
    kind = strategy.split("_", 1)[0]
    return kind, kind


LAYOUT_ARCHETYPES = {
    # one 16-bit data stream -> packed 8-bit / 4-bit output with a per-group scale
    "quant_narrow": dict(
        title="quantize: 16-bit data in UB -> packed 8/4-bit out (per-group scale)",
        streams="x (data), s (scales), packed output",
        candidates=[
            ("in_eo_vintlv", "DINTLV_B16 -> vintlv (back to natural) -> PART_P0 + 2x PK4_B32",
             "x moved to natural; the pack still needs pair streams, hence PK4 per half"),
            ("in_eo_f32part", "DINTLV_B16 -> widen -> PART_P0..P3 + vor tree -> NORM_B8",
             "element even/odd streams kept; 4-way pack + 3 vor; one store per window"),
            ("in_eo_4part_vor", "DINTLV_B32 -> PART_P0..P3 + 3 vor -> NORM_B8",
             "f32: element even/odd = pair streams, 4-way pack, 3 vor, 1 store"),
            ("mid_pair_dintlv_half", "data in pair layout (DINTLV_B32 for bf16 -> fp4; NORM bf16 + PART_EVEN/ODD widening to "
                                     "even/odd f32 for bf16 -> fp8) + scale table relaid (each scale twice, INTLV store) "
                                     "-> PART_P0 | PART_P1 + vor -> PK_B32", "the intermediate layout of this family"),
            ("mid_pair_bf16mul", "as mid_pair_dintlv_half, multiply in bf16, widen after",
             "when the scale is an exact power of two (bf16 multiply is exact)"),
            ("mid_pair_4acc", "as mid_pair_dintlv_half, with four independent running maxima",
             "for a kernel with a loop-carried running maximum: the pair leaf alone leaves the chain as the floor"),
            ("in_intlv_demux_merge", "A6: vintlv demux into mod-4 classes, then 4 MERGING vcvt -> NORM_B8",
             "A6-sim cell: +512 LNQ issues for the same result as mid_merge2pk", ("a6",)),
            ("mid_merge2pk", "A6: MERGE the PART channels into one register, PK store; LNQ idle",
             "A6-sim cell: the intermediate layout with the merge done by MODE_MERGING instead of vor", ("a6",)),
            ("in_natural_pk4", "NORM load -> PART_P0 + PK4_B32 per 64 elements",
             "no de-interleave at all: one packed store per 64 elements (store-bound)"),
            ("in_natural_halves_2xpk4", "f32: DINTLV_B32 -> bf16 PART_EVEN|ODD + vor (natural halves) -> 2x PK4_B32",
             "the bf16 narrowing of even/odd f32 streams yields NATURAL bf16; the pair layout would cost 2 vdintlv"),
            ("out_eo_intlv_store", "DINTLV_B16 -> compute -> 2-source INTLV store",
             "16-bit output: the re-interleave moves into the store"),
            # bf16 -> fp4 (QuantBf16toMXFp4Kernel): the same pair layout, four spellings of the NaN handling.
            # Three spellings force code 0x7, the vendor reference's code for the elements of a NaN-scale group (the
            # bf16 -> fp4 convert gives NaN code 0x0, so those lanes are forced to +Inf before the convert). OCP MX
            # leaves those codes undefined, so the fourth spelling drops the forcing: the A5 kernel since 2026-11-26.
            ("in_pair_nanmerge_vdup", "bf16 -> fp4: DINTLV_B32 pair layout, x2 scale table (E2B_B32) -> x*s -> ONE compare "
                                      "on the scale + 2 vdup(MODE_MERGING) force +Inf -> PART_P0 | PART_P1 + vor -> PK_B32",
             "the A5 kernel until 2026-11-26: 11 instructions per 256 elements (the scalar vdup is ONE instruction on A5)"),
            ("in_pair_nanmerge_vsel", "as in_pair_nanmerge_vdup with vsel(+Inf register) instead of vdup(MODE_MERGING)",
             "same cost on A5 (649 = 649, 1156 = 1156); on A6 the vdup merge is assumed to cost a select (the header "
             "hands it to the backend; not run here), so this is the safer spelling there"),
            ("in_pair_nanlane", "as in_pair_nanmerge_vdup with the NaN test on the products: 2 vand + 2 vcmps + 2 vsel",
             "the cce/a6 twin's spelling: six instructions for the NaN forcing instead of three (14 against 11 per 256)"),
            ("in_pair_nonan", "as in_pair_nanmerge_vdup without the NaN forcing (a NaN-scale group keeps the convert's "
                              "own code; E8M0 = 0xFF as before)",
             "OCP MX leaves the element codes under a NaN scale undefined (v1.1.0 5.1 / 3.1). A5: 649 -> 542, "
             "1156 -> 944. APPLIED on A5 since 2026-11-26 (533 / 936 with the INTLV store): the codes of NaN-scale "
             "groups differ from the vendor reference's 0x7"),
        ]),
    # packed 8/4-bit input -> wider output with a per-group scale
    "dequant_widen": dict(
        title="dequantize: packed 8/4-bit in UB -> f32 / bf16 / f16 out (per-group scale)",
        streams="q (packed data), s (scales), wider output",
        candidates=[
            ("baseline_in_natural_vintlv_tree", "DINTLV_B8 -> 8-way PART widen -> vintlv tree -> natural",
             "data moved all the way to the output layout"),
            ("in_fullPART", "NORM -> PART_P0..P3 -> compute in PART order (scales E2B + vdintlv) -> vintlv out",
             "compute in the widen's own layout; scales moved to it"),
            ("in_linear_unpk4_scale_relayout", "UNPK4_B8 + PART_P0 (linear) ; scale table relaid (x2 / x4 dup, "
                                                "self-INTLV stores) so one E2B_B32 covers a group",
             "working layout = the output layout; the data reaches it for free and the SCALE table is the stream that moves"),
            ("in_linear_unpk4_pk_store", "as in_linear_unpk4_scale_relayout; 16-bit output: PART_EVEN (b32 mask) + PK_B32 per 64 values",
             "the correct linear 16-bit leaf: PART_EVEN / PART_ODD are OUTPUT positions, so two consecutive linear "
             "registers cannot be merged into one natural register (A5 510 vs 550 for the even/odd merge)"),
            ("mid_unpk8_eo_intlv_store", "UNPK_B8 (128 B: byte j in 16-bit lane j) + fp8 -> f32 PART_P0 / PART_P2 = even / odd "
                                         "streams; x2 scale table (one register serves two multiplies); 2-source INTLV_B32 store",
             "f32 output: data loads and stores halve. Wins where the pushed form is bound by special-mode loads "
             "(8 per 256 values: AntiMxQuantDequant 388 -> 308, DequantMXFp8 662 -> 542); loses where it has 5 "
             "(AntiMxQuantDintlvB8Vf 795 -> 916) - the INTLV store costs more than two NORM stores"),
            ("mid_unpk8_eo_merge", "as mid_unpk8_eo_intlv_store; 16-bit output: PART_EVEN(even stream) | PART_ODD(odd stream) "
                                   "+ vor -> ONE NORM_B16 store per 128 values",
             "the streams are already even / odd, so the natural merge costs nothing (DequantMXFp8 bf16 668 -> 600); "
             "lost against in_linear_unpk4_pk_store where the pushed form has few special loads (550 vs 510)"),
            ("mid_unpk8_pair_intlv_store", "fp4: UNPK_B8 + PART_P0 / PART_P2 = pair streams (x4w, x4w+1) / (x4w+2, x4w+3); "
                                           "E2B_B16 of the compact scale table; 2-source INTLV_B32 store",
             "bf16 output of fp4 dequant: DequantMXFp4 410 -> 328; f32 output needs a 4-way interleave, not applicable"),
            ("mid_unpk8_eo_vintlv_norm", "as mid_unpk8_eo_intlv_store with the leaf vintlv + 2 NORM_B32 stores per 128 values",
             "prices the 2-source INTLV store: 387 against 308 on A5 (the SLIDE op costs more than the INTLV store)"),
            ("in_blockbcast_vselrv2", "A6: linear data path (UNPK4_B8 + PART_P0); scale registers from a normal "
                                       "NORM_B32 load of a 32-byte-stride table + one vselrv2 block broadcast each, "
                                       "instead of one E2B_B32 special-mode load each",
             "A6-only: moves the scale loads off the single special-mode port onto the idle LNQ (bound 8 -> 4.8 "
             "per 256 values); compile-checked spelling, not measured", ("a6",)),
            ("mid_intlv_free", "A6: keep the widen's EXQ stream, remove every vintlv from the LNQ stream",
             "A6-sim cell on DequantHiF4: 763 -> 501, EXQ stream identical; unverified on this box", ("a6",)),
            ("in_scale_table_vintlvfree", "data already linear; only the scale table rebuilt vintlv-free",
             "intermediate move on the coldest stream only - lost where 3 SLIDE ops per 128 scales were cheaper "
             "than two passes and two barriers"),
            ("out_eo_intlv_store", "even/odd wide streams -> 2-source INTLV_B32 store",
             "f32 output without a re-interleave op"),
        ]),
    # packed -> widen -> elementwise with a 16-bit operand -> narrow back to packed
    "roundtrip_residual": dict(
        title="re-quantize after an elementwise step: packed q in, 16-bit x in, packed q' out",
        streams="q (packed), x (16-bit), s (scales), packed output",
        candidates=[
            ("baseline_in_natural_vselr", "vselr (ror8 byte transpose) on q -> PART widen gives natural; residual "
                                           "through UB -> DINTLV_B32 + 2-way PK_B32", "q moved fully to x's layout"),
            ("baseline_in_natural_fused", "as above, residual kept in registers, vdintlv before the pack",
             "fusing alone does not fix the layout"),
            ("in_fullPART", "q untouched; x: DINTLV_B32 + vdintlv; scales: E2B + vdintlv (x8); 4-way PART + 3 vor + NORM",
             "x and the scales moved fully to q's layout"),
            ("mid_pair_dintlv_half", "x: DINTLV_B32 only; q: ONE vintlv over two tiles; scales: E2B x16; 2-way PK_B32",
             "the intermediate layout: every stream moves a little, the store finishes"),
            ("mid_half_vselr", "single-tile half-interleave vselr on q; x DINTLV_B32; scales E2B x16; "
                               "late vdintlv -> full PART -> 4-way NORM", "intermediate, but the pack pays 2 vdintlv"),
            ("mid_route2_hybrid", "half layout on half the residuals, PART on the rest; pack vdintlv -> NORM",
             "synthesizer-found hybrid"),
            ("mid_custom_4xpk4", "widen with vselr to natural, narrow each VL with P0 + PK4_B32 (4 stores per tile)",
             "INTERMEDIATE, lost: the 4 PK4_B32 stores saturate the store unit"),
        ]),
}


def layout_template(archetype, rows=None, arch=None):
    """The candidates to build for one archetype; marks the ones with a measured cell on this arch.
    A candidate tuple may carry a 4th element = the architectures it is legal on (default: all)."""
    spec = LAYOUT_ARCHETYPES[archetype]
    have = set()
    if rows is not None and arch is not None:
        have = {layout_key(r["strategy"]) for r in valid(rows) if r["family"] == "layout_work" and r["arch"] == arch}
    out = []
    for c in spec["candidates"]:
        if arch is not None and len(c) > 3 and arch not in c[3]:
            continue
        s, sp, nt = c[0], c[1], c[2]
        mix = LAYOUT_OPMIX.get((archetype, s))          # op mixes are keyed by the full strategy name
        model = None
        if mix:
            model = {}
            for a in ARCH_PROFILES:                      # only where the spelling is legal (vselrv2: A6 only)
                try:
                    model[a] = issue_bound(mix, a)
                except ValueError:
                    pass
        out.append(dict(strategy=s, kind=kind_of(s)[0], spelling=sp, note=nt, measured=(layout_key(s) in have),
                        model=model))
    return out


def search_sides(cands):
    """Which ends of the decision have been measured so far: dict kind -> count."""
    out = {k: 0 for k in LAYOUT_KINDS}
    for c in cands:
        kind, moved = kind_of(c["strategy"])
        out[moved if kind == "baseline" else kind] += 1
    return out


LAYOUT_KIND_NAME = {"baseline": "as written", "in": "input-side", "out": "output-side", "mid": "intermediate"}
TIE_PCT = 0.01        # two layouts closer than this lead together


def layout_tally(rows, arch, metric=None):
    """The measured answer to "is the intermediate layout a default?" - per problem, on one arch.

    A problem is a context with >= 2 measured working layouts (nothing to compare otherwise).
      best                leading kind per compared problem (`ties` excluded)
      ties                problems whose two best layouts of different kinds are within TIE_PCT
      one_side_unopposed  a one-end move leads and NO intermediate was ever built there: an open
                          search, not a defeat of the intermediate layout
      mid_lost            an intermediate was built and is slower than the leading one-end move
    """
    out = dict(contexts=0, compared=0, best={k: 0 for k in LAYOUT_KINDS}, ties=0, one_side_unopposed=0,
               mid_lost=0, open=[], lost=[])
    for ctx in family_contexts(rows, "layout_work", arch):
        out["contexts"] += 1
        cands, _, _ = estimate_measured(rows, "layout_work", arch, context=ctx, metric=metric)
        if len(cands) < 2:
            continue
        out["compared"] += 1
        ranked = sorted(cands, key=lambda c: c["estimate"])
        lead, kinds = kind_of(ranked[0]["strategy"])[0], {kind_of(c["strategy"])[0] for c in cands}
        if kind_of(ranked[1]["strategy"])[0] != lead and ranked[1]["estimate"] <= ranked[0]["estimate"] * (1 + TIE_PCT):
            out["ties"] += 1
            continue
        out["best"][lead] += 1
        if lead != "mid":
            (out["lost"] if "mid" in kinds else out["open"]).append(ctx)
    out["one_side_unopposed"], out["mid_lost"] = len(out["open"]), len(out["lost"])
    out["one_side_leads"] = sum(v for k, v in out["best"].items() if k != "mid")
    return out


# ----------------------------------------------------------------------------- per-architecture paths
# The same working layout costs differently on each architecture, so the search runs per arch: legality
# first (which spellings exist), then the op mix of every legal candidate on that arch's queues.
# A new architecture = one entry here (+ the arch-specific candidates of the templates).

ARCH_PROFILES = {
    "a5": dict(
        label="A5 (Ascend950PR_9599; __NPU_ARCH__ 3101 / 3510)",
        compute_queues=2,            # EXQ0 / EXQ1: ADD_CONV, MUL, MOV alternate, one instruction per queue per cycle
        lnq=False,                   # SLIDE sits on EXQ0: one slide op holds EXQ0 for `slide_cost` cycles while
        slide_cost=4.0,              #   EXQ1 may still issue one arithmetic op per cycle  [doc: "one per 4 cycles"]
        slide_ops_per_vintlv=1,      # one vintlv gives both halves
        merge_convert=False,         # PART channels are merged with vor (byte predicate)
        # What MODE_MERGING costs beyond the op itself (compiler headers of CANN 9.1 / 9.2; A5 probe 2026-11-26).
        # The 7-argument convert accepts MODE_MERGING "for DAV_920R1" only; every other op has the merge written
        # in the header as the op into a temporary + one select. The estimate must carry that instruction.
        merge_extra_ops=1,           # A5 measured: op + VSEL for vadd, vmax, vmin, vsub, vmul, vand, vor, vabs, vadds, vmuls
        vdup_merge_extra_ops=0,     # vdup with a scalar: ONE VDUPS instruction with the predicate (measured on A5)
        fma_sign_variants=False,     # vmula (dst = a*b + dst) and vmadd (dst = a*dst + c), positive forms only
        vselrv2=False,               # block-local gather is an A6-only instruction
        intlv_store_slots=3.2,       # a 2-source INTLV store takes this many store slots  [fit on 5 A5 cells, arch-paths.md]
        special_loads_per_cycle=1, loads_per_cycle=2, stores_per_cycle=1,
        simulated_here=True),
    "a6": dict(
        label="A6 (dav_9201 / 9202)",
        compute_queues=2,            # EXQ0 / EXQ1 as on A5
        lnq=True,                    # SLIDE and LNEXP on their own queue (EXU2), one instruction per cycle
        slide_cost=1.2,              #   [fit on ONE A6 cell pair (stage-3 MXFP8: 870 vs 1037) - measure]
        slide_ops_per_vintlv=2,      # vintlv = two VINTLVv2 (single output each)
        merge_convert=True,          # vcvt ... MODE_MERGING accumulates the PART channels: no vor (native on A6)
        merge_extra_ops=1,           # header: the op + one vsel on every V920 target
        vdup_merge_extra_ops=1,      # the header hands the scalar-vdup merge to the backend: ASSUMED + 1, not run here
        fma_sign_variants=True,      # +-a*b +- dst (accumulator form) and +-a*dst +- c (swap form), f16 / bf16 / f32
        vselrv2=True,                # block-local gather (B16, B8) on the LNQ: latency 10, throughput 1 (vselr 13 / 4) [doc]
        intlv_store_slots=1.0,       # ASSUMED equal to a NORM store of the same bytes ("LSU unchanged") - measure
        special_loads_per_cycle=1, loads_per_cycle=2, stores_per_cycle=1,
        simulated_here=False),
}

# Op mix of a working layout per unit of work (dequantize / quantize: 256 values, re-quantize: 512 values),
# read from the kernel spelling that was measured on A5. Counts are architecture neutral; the profile decides
# what they cost (vor disappears with a merging convert, a vintlv is 1 or 2 slide ops, a mul + add pair folds).
#   ldu  special-mode loads (UNPK*, E2B, BRC: one port)     ld  other loads (NORM, DINTLV: 2 per cycle)
#   st   NORM / PK stores        intlv_st  2-source INTLV stores
#   add  ADD_CONV (vadd, vsub, vmax, vcvt, vcmp)   mul  vmul   vor  PART merges (free with MODE_MERGING)
#   mov  other MOV-class ops     slide  vintlv / vdintlv / vselr (A5 instructions)     lnexp  vexp / vdiv / ...
#   vselrv2  block-local gathers (A6 only: one LNQ op each)
#   merge    non-convert ops written with MODE_MERGING (other than a scalar vdup): + merge_extra_ops each
#   vdup_merge  scalar vdups with MODE_MERGING: + vdup_merge_extra_ops each (0 on A5)
#   fma_pos  mul + add pairs with a positive addend (fold on A5 and A6)
#   fma_neg  mul + sub pairs, c - a*b (fold on A6 only)
UNIT = {"quant_narrow": 256, "dequant_widen": 256, "roundtrip_residual": 512}


def _mix(ldu=0, ld=0, st=0, intlv_st=0, add=0, mul=0, vor=0, mov=0, slide=0, lnexp=0, fma_pos=0, fma_neg=0,
        vselrv2=0, merge=0, vdup_merge=0, **kw):
    d = dict(ldu=ldu, ld=ld, st=st, intlv_st=intlv_st, add=add, mul=mul, vor=vor, mov=mov, slide=slide,
             lnexp=lnexp, fma_pos=fma_pos, fma_neg=fma_neg, vselrv2=vselrv2, merge=merge, vdup_merge=vdup_merge)
    d.update(kw)
    return d


LAYOUT_OPMIX = {
    # ---- dequantize, per 256 values (fp8 -> f32 unless the name says otherwise). Exact: read from the kernels.
    ("dequant_widen", "baseline_in_natural_vintlv_tree"): _mix(ld=2, ldu=4, st=4, add=8, mul=4, slide=6),
    ("dequant_widen", "in_fullPART"): _mix(ld=1, ldu=4, st=4, add=4, mul=4, slide=10),
    ("dequant_widen", "in_linear_unpk4_scale_relayout"): _mix(ldu=8, st=4, add=4, mul=4),
    ("dequant_widen", "in_scale_table_vintlvfree"): _mix(ldu=8, st=4, add=4, mul=4),
    ("dequant_widen", "in_blockbcast_vselrv2"): _mix(ldu=4, ld=4, st=4, add=4, mul=4, vselrv2=4),   # A6: 4 NORM + 4 vselrv2
    ("dequant_widen", "in_linear_unpk4_pk_store"): _mix(ldu=8, st=4, add=8, mul=4),           # 16-bit output
    ("dequant_widen", "mid_unpk8_eo_intlv_store"): _mix(ldu=4, intlv_st=2, add=4, mul=4),
    ("dequant_widen", "mid_unpk8_eo_vintlv_norm"): _mix(ldu=4, st=4, add=4, mul=4, slide=2),
    ("dequant_widen", "mid_unpk8_eo_merge"): _mix(ldu=4, st=2, add=8, mul=4, vor=2),           # 16-bit output
    ("dequant_widen", "mid_unpk8_pair_intlv_store"): _mix(ldu=2, intlv_st=1, add=2, mul=2),    # fp4 -> bf16
    ("dequant_widen", "out_eo_intlv_store"): _mix(ld=1, ldu=2, intlv_st=2, add=4, mul=4),
    # ---- quantize, per 256 elements, 16-bit data in. mid_pair_* = the bf16 -> fp8 form of QuantBf16toMXFp8Kernel
    #      (exact); the two A6 spellings from the A6 kernels of cce/a6 (QuantFP32toMXFp8, one window).
    ("quant_narrow", "mid_pair_dintlv_half"): _mix(ld=2, ldu=2, st=2, add=8, mul=2, vor=2),
    ("quant_narrow", "mid_pair_bf16mul"): _mix(ld=2, ldu=2, st=2, add=4, mul=2, vor=2),
    ("quant_narrow", "mid_pair_4acc"): _mix(ld=2, ldu=2, st=2, add=11, mul=2, vor=2),
    ("quant_narrow", "mid_merge2pk"): _mix(ld=1, ldu=2, st=2, add=4, mul=4),                   # A6: merge, no vor
    ("quant_narrow", "in_intlv_demux_merge"): _mix(ld=1, ldu=2, st=1, add=4, mul=4, slide=2),  # A6
    ("quant_narrow", "in_natural_pk4"): _mix(ld=1, ldu=2, st=4, add=1, mul=2),
    ("quant_narrow", "out_eo_intlv_store"): _mix(ld=1, intlv_st=1, add=1, mul=2),
    # ---- bf16 -> fp4, stage 3 of QuantBf16toMXFp4Kernel, per 256 elements (one window; exact).
    #      1 DINTLV_B32 (2 loads) + 1 E2B_B32 scale load + 2 vmul + NaN forcing + 2 vcvt + 1 vor + 1 PK_B32 store.
    #      NaN forcing: vcmps_gt on the scale + 2 selects (vsel, or vdup with MODE_MERGING: 1 instruction on A5,
    #      + 1 on A6); the A6 twin tests the products instead (2 vand + 2 vcmps + 2 vsel).
    ("quant_narrow", "in_pair_nanmerge_vdup"): _mix(ld=2, ldu=1, st=1, add=3, mul=2, vor=1, vdup_merge=2),
    ("quant_narrow", "in_pair_nanmerge_vsel"): _mix(ld=2, ldu=1, st=1, add=5, mul=2, vor=1),
    ("quant_narrow", "in_pair_nanlane"): _mix(ld=2, ldu=1, st=1, add=8, mul=2, vor=1),
    ("quant_narrow", "in_pair_nonan"): _mix(ld=2, ldu=1, st=1, add=2, mul=2, vor=1),
    # ---- re-quantize after a residual, per 512 elements (MSD pass 2, the applied fused loop; exact).
    #      2 pieces: 4 DINTLV_B32 x loads ... per 512: 2 x loads + 1 q load (NORM), 4 E2B_B16, 0.5 vintlv,
    #      widen 4 vcvt, vmul 8 (alpha, beta), vsub 4 (x - q*s), NaN -> +Inf 4 x (vand, vcmps_gt, vsel),
    #      narrow 4 vcvt, 2 vor, 2 PK_B32 stores.
    ("roundtrip_residual", "mid_pair_dintlv_half"): _mix(ld=3, ldu=4, st=2, add=16, mul=8, vor=2, mov=8, slide=0.5,
                                                         fma_neg=4),
}


def issue_bound(mix, arch):
    """Issue-limited lower bound per unit of work on one architecture, from the op mix of a layout.

    A roofline, not a prediction of the cycle count: the measured / bound ratio of the A5 cells is 1.1-1.6
    (arch-paths.md). What it is for: ordering candidates of the same archetype on one architecture."""
    p = ARCH_PROFILES[arch]
    fma_neg = mix["fma_neg"] if p["fma_sign_variants"] else 0
    fma = mix["fma_pos"] + fma_neg
    add, mul = mix["add"] - fma, mix["mul"] - fma            # each folded pair leaves one MUL op (= fma)
    vor = 0 if p["merge_convert"] else mix["vor"]
    # MODE_MERGING is native only for the convert on A6; every other merged op costs the extra select
    merge = mix["merge"] * p["merge_extra_ops"] + mix["vdup_merge"] * p["vdup_merge_extra_ops"]
    comp = add + mul + fma + vor + mix["mov"] + merge
    slide = mix["slide"] * p["slide_ops_per_vintlv"]
    if mix.get("vselrv2"):
        if not p["vselrv2"]:
            raise ValueError("vselrv2 is an A6-only instruction: this layout is not legal on " + arch)
        slide = slide + mix["vselrv2"]                        # one LNQ op each
    if p["lnq"]:
        compute = max(slide * p["slide_cost"] + mix["lnexp"], -(-comp // p["compute_queues"]))
    else:
        held = int(slide * p["slide_cost"])                   # cycles EXQ0 is busy with slide ops
        compute = held + max(0, -(-(comp - held) // p["compute_queues"]))
    ldu = -(-mix["ldu"] // p["special_loads_per_cycle"])
    ld = -(-mix["ld"] // p["loads_per_cycle"])
    st = mix["st"] + mix["intlv_st"] * p["intlv_store_slots"]
    return dict(bound=max(ldu, ld, st, compute), ldu=ldu, ld=ld, st=st, compute=compute, comp=comp,
                slide=slide, fma=fma, merge=merge)


def arch_candidates(archetype, arch):
    """The template candidates that are legal on one architecture (4th tuple element = allowed archs)."""
    out = []
    for c in LAYOUT_ARCHETYPES[archetype]["candidates"]:
        allowed = c[3] if len(c) > 3 else ("a5", "a6")
        if arch in allowed:
            out.append(c)
    return out


# Measured A5 cells that check the model: (measured context, archetype, strategy of the measured row,
# strategy of the op mix (None = the same), op-mix override, units of work per launch).
MODEL_CHECK_A5 = [
    ("fp8_to_f32_32x256", "dequant_widen", "in_linear_unpk4_scale_relayout", None, {}, 32),
    ("fp8_to_f32_32x256", "dequant_widen", "mid_unpk8_eo_intlv_store", None, {}, 32),
    ("fp8_to_f32_32x256", "dequant_widen", "mid_unpk8_eo_vintlv_norm", None, {}, 32),
    ("fp8_to_f32_32x256", "dequant_widen", "baseline_in_natural_vintlv_tree", None, {}, 32),
    ("fp8_to_f32_128x128", "dequant_widen", "in_linear_unpk4_scale_relayout", None, {}, 64),
    ("fp8_to_f32_128x128", "dequant_widen", "mid_unpk8_eo_intlv_store", None, {}, 64),
    ("fp8_to_bf16_128x128", "dequant_widen", "in_linear_unpk4_scale_relayout", "in_linear_unpk4_pk_store", {}, 64),
    ("fp8_to_bf16_128x128", "dequant_widen", "mid_unpk8_eo_merge", None, {}, 64),
    # one BRC_B32 scale per 256 values instead of four E2B_B32
    ("fp8_to_f32_32768", "dequant_widen", "in_linear_unpk4_scale_relayout", None, dict(ldu=5), 128),
    ("fp8_to_f32_32768", "dequant_widen", "mid_unpk8_eo_intlv_store", None, dict(ldu=3), 128),
    ("fp8_to_bf16_16384", "dequant_widen", "in_linear_unpk4_pk_store", None, dict(ldu=5), 64),
    ("fp8_to_bf16_16384", "dequant_widen", "mid_unpk8_eo_merge", None, dict(ldu=3), 64),
    ("fp8_to_f16_16384", "dequant_widen", "in_linear_unpk4_pk_store", None, dict(ldu=5), 64),
    ("fp8_to_f16_16384", "dequant_widen", "mid_unpk8_eo_merge", None, dict(ldu=3), 64),
    # fp4: two UNPK4_B8 + two E2B_B32, two widens / multiplies, two NORM_B16 stores per 256 values
    ("fp4_to_bf16_128x128", "dequant_widen", "in_linear_unpk4_scale_relayout", None,
     dict(ldu=4, st=2, add=2, mul=2), 64),
    ("fp4_to_bf16_128x128", "dequant_widen", "mid_unpk8_pair_intlv_store", None, {}, 64),
    ("bf16_to_fp8_128x128", "quant_narrow", "mid_pair_dintlv_half", None, {}, 128),   # whole kernel
    ("msd_panel_256x256_pass2_windows", "roundtrip_residual", "mid_pair_dintlv_half", None, {}, 128),  # 512 values each
]


def model_vs_measured(rows):
    """Issue bound and measured cycles per unit for every cell of MODEL_CHECK_A5 (A5 only: no A6 model here)."""
    out = []
    for ctx, archetype, strat, mix_strat, override, units in MODEL_CHECK_A5:
        mix = dict(LAYOUT_OPMIX[(archetype, mix_strat or strat)])
        mix.update(override)
        cands, _, _ = estimate_measured(rows, "layout_work", "a5", context=ctx)
        hit = [c for c in cands if c["strategy"] == strat]
        if not hit:
            continue
        per = hit[0]["estimate"] / units
        bound = issue_bound(mix, "a5")["bound"]
        out.append(dict(context=ctx, strategy=strat, bound=bound, measured=per, ratio=per / bound,
                        a6=issue_bound(mix, "a6")["bound"]))
    return out


def model_rows():
    """weights.csv rows of the family `layout_model`: the issue bound of every layout with an op mix, per arch
    and per archetype context. provenance=model - a proposal to be replaced by measured cells."""
    import datetime
    rows = []
    for (archetype, strategy), mix in sorted(LAYOUT_OPMIX.items()):
        cand = [c for c in LAYOUT_ARCHETYPES[archetype]["candidates"] if c[0] == strategy]
        assert cand, (archetype, strategy)              # every op mix belongs to a template candidate
        legal = cand[0][3] if len(cand[0]) > 3 else ("a5", "a6")
        for arch in ("a5", "a6"):
            if arch not in legal or (mix.get("vselrv2") and not ARCH_PROFILES[arch]["vselrv2"]):
                continue                               # an A6-only spelling has no A5 row
            ib = issue_bound(mix, arch)
            rows.append(dict(
                arch=arch, stack=("A5-sim" if arch == "a5" else "A6-model"), family="layout_model",
                kernel=f"{archetype} (op mix)",
                case_id=f"{archetype}.{strategy}.{arch}", context=f"{archetype}_per_{UNIT[archetype]}", W="",
                workload_bin="", strategy=strategy, U=1, metric="issue_bound", value=f"{ib['bound']:.1f}",
                instrs="", ipc="", stall_top="", source="lowering_rank.py issue_bound() on LAYOUT_OPMIX (arch-paths.md)",
                measured_on=("fitted on A5 cells" if arch == "a5" else "no A6 model on this box"),
                date=datetime.date.today().isoformat(), provenance="model", valid="True",
                note=(f"special loads {ib['ldu']} other loads {ib['ld']} stores {ib['st']:g} compute {ib['compute']:g} "
                      f"(comp {ib['comp']}, slide {ib['slide']:g}, fma {ib['fma']}"
                      + (f", merge {ib['merge']:g}" if ib.get("merge") else "") + f") per {UNIT[archetype]}; "
                      + mix.get("approx", "op mix read from the kernel spelling"))))
    return rows


# ----------------------------------------------------------------------------- shortlist
def _tie_key(c):
    return (c["estimate"], 1 if c.get("accumulates") else 0, c["U"], S_ORDER.index(c["strategy"]) if c["strategy"] in S_ORDER else 99)


REFERENCE_PREFIX = "baseline"   # the baseline is measured alongside, never shortlisted


def is_reference(c):
    return c["strategy"].startswith(REFERENCE_PREFIX)


def shortlist(cands, tol=0.33, max_k=4, min_k=2):
    """Candidates within tol of the expected best, best first, at most max_k, at least min_k.

    Reference rows (strategy starting with 'baseline') set no best and are never picked."""
    pool = sorted([c for c in cands if c["estimate"] is not None and "policy" not in c and not is_reference(c)], key=_tie_key)
    for c in cands:
        if c.get("estimate") is not None and is_reference(c) and "policy" not in c:
            c["reason"] = "reference"
    for c in pool:
        c.pop("shortlist", None)
        c.pop("reason", None)
    if not pool:
        return []
    best = pool[0]["estimate"]
    inside = [c for c in pool if c["estimate"] <= best * (1 + tol)]
    picks = inside[:max_k]
    if len(picks) < min_k:
        picks = pool[:min(min_k, len(pool))]
    for c in picks:
        c["shortlist"] = True
        c["reason"] = "within tol" if c in inside else "min_k control"
    for c in pool:
        if not c.get("shortlist"):
            c["reason"] = "outside tol"
    return picks


def expected_regression(pick, rows, arch, u_max=4, shares=None, tol=0.33):
    """E[regression] of a fixed (strategy, U) against the per-cell optimum under the workload-bin mix."""
    shares = shares or BIN_SHARE
    s, u = pick
    per_bin = []
    for b in BIN_ORDER:
        w = BIN_OF_W[b]
        cands = [c for c in estimate_convert_pack(rows, arch, w, u_max=u_max) if c["estimate"] is not None]
        mine = next((c for c in cands if c["strategy"] == s and c["U"] == u), None)
        if not cands or mine is None:
            continue
        best = min(c["estimate"] for c in cands)
        short = shortlist(estimate_convert_pack(rows, arch, w, u_max=u_max), tol=tol, max_k=4)
        per_bin.append(dict(workload_bin=b, W=w, share=shares[b], mine=mine["estimate"], best=best,
                            best_cand=f"{min(cands, key=lambda c: c['estimate'])['strategy']}u{min(cands, key=lambda c: c['estimate'])['U']}",
                            in_shortlist=any(c["strategy"] == s and c["U"] == u for c in short)))
    e_reg = sum(b["share"] * (b["mine"] / b["best"] - 1) for b in per_bin) * 100
    e_gap = sum(b["share"] * (b["mine"] - b["best"]) for b in per_bin)
    return dict(pick=f"{s}u{u}", expected_regression_pct=round(e_reg, 2), expected_cycle_gap=round(e_gap, 1), per_bin=per_bin)


# ----------------------------------------------------------------------------- CLI
def _cand(c):
    pol = f"  [{c['policy']}]" if c.get("policy") else ""
    sl = " *" if c.get("shortlist") else "  "
    est = "   -  " if c["estimate"] is None else f"{c['estimate']:6.0f}"
    extra = f" D={c['D']} n={c['n']} st={c['stores']}" if "D" in c else (f" {c['metric']}" if c.get("metric") else "")
    return f"{sl} {c['strategy']:>28} U={c['U']:<2} {est}  {c['tag']:<16}{extra}{pol}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", default=str(DEFAULT_WEIGHTS))
    ap.add_argument("--family", required=True)
    ap.add_argument("--arch", required=True, choices=["a5", "a6"])
    ap.add_argument("--w", type=int, help="workload density (convert_pack)")
    ap.add_argument("--bin", help="workload bin (measured families); default: all contexts")
    ap.add_argument("--context", help="context of a measured family; default: list them")
    ap.add_argument("--metric", help="metric of a measured family; default: the family's first")
    ap.add_argument("--p0", type=float, default=0.0, help="baseline register pressure at the decision point")
    ap.add_argument("--profile", help="comma-separated instruction names for a latency-aware fill profile")
    ap.add_argument("--u-max", type=int, default=4)
    ap.add_argument("--tol", type=float, default=0.33)
    ap.add_argument("--max", type=int, default=4)
    ap.add_argument("--min", type=int, default=2)
    ap.add_argument("--allow-cliff", action="store_true")
    ap.add_argument("--model", default="original", choices=["original", "revised"])
    ap.add_argument("--current", help="the kernel's present choice, as S,U (prints the expected gain over it)")
    ap.add_argument("--pick", help="fixed S,U: expected regression under the workload-bin mix (convert_pack)")
    ap.add_argument("--json", help="also write the estimates to this file")
    ap.add_argument("--all", action="store_true", help="print policy-excluded candidates too")
    ap.add_argument("--enumerate", choices=sorted(LAYOUT_ARCHETYPES),
                    help="layout_work: list the working layouts to build for a problem archetype on --arch "
                         "(marks the ones measured on --arch, prints the issue-bound model per arch) instead of ranking")
    ap.add_argument("--model-check", action="store_true",
                    help="layout_model: issue bound vs the measured A5 cells (MODEL_CHECK_A5), A5 and A6 bounds")
    ap.add_argument("--dump-model-rows", help="write the layout_model rows (issue bound of every layout with an op "
                                               "mix, per arch) to this CSV, for `update_weights.py append`")
    a = ap.parse_args(argv)

    rows = load_weights(a.weights)
    result = dict(family=a.family, arch=a.arch, tol=a.tol, u_max=a.u_max)
    if a.family == "convert_pack":
        own = sum(this_box() in r["measured_on"].lower() for r in rows if r["kernel"] in SYNTH_KERNELS)
        print(f"weights: {len(rows)} rows; convert_pack cells from this box: {own} "
              f"({'used' if own else 'none - using the transcribed table'})")

    if a.enumerate:
        if a.family != "layout_work":
            sys.exit("--enumerate applies to the layout_work family")
        spec = LAYOUT_ARCHETYPES[a.enumerate]
        print(f"working layouts to search: {a.enumerate} on {a.arch}")
        print(f"  problem: {spec['title']}")
        print(f"  streams: {spec['streams']}")
        print(f"  rule: cost every working layout below - moving only the inputs (in_*) or only the output "
              f"(out_*) is an incomplete search")
        for c in layout_template(a.enumerate, rows, a.arch):
            print(f"  {c['kind']:<9}{'measured ' if c['measured'] else 'unmeasured'}  {c['strategy']:<30} {c['spelling']}")
            print(f"            {c['note']}")
            if c["model"]:
                m = c["model"]
                both = " | ".join(f"{a} {m[a]['bound']:>4.1f}" for a in ("a5", "a6") if a in m)
                b = m[a.arch]
                print(f"            model, issue bound per {UNIT[a.enumerate]}: {both}   on {a.arch}: special loads "
                      f"{b['ldu']}, other loads {b['ld']}, stores {b['st']:g}, compute {b['compute']:g} "
                      f"({b['comp']} ops, {b['slide']:g} slide op(s), {b['fma']} fused)")
        print(f"  profile {a.arch}: {ARCH_PROFILES[a.arch]['label']}")
        if a.json:
            Path(a.json).write_text(json.dumps(dict(archetype=a.enumerate, arch=a.arch, candidates=layout_template(
                a.enumerate, rows, a.arch)), indent=1))
        return 0

    if a.model_check:
        chk = model_vs_measured(rows)
        print(f"{'context':24s} {'layout':32s} {'bound A5':>8s} {'measured':>9s} {'ratio':>6s} {'bound A6':>8s}")
        for c in chk:
            print(f"{c['context']:24s} {c['strategy']:32s} {c['bound']:8g} {c['measured']:9.1f} {c['ratio']:6.2f} "
                  f"{c['a6']:8g}")
        return 0

    if a.dump_model_rows:
        with open(a.dump_model_rows, "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=list(COLUMNS), lineterminator="\n")
            wr.writeheader()
            wr.writerows(model_rows())
        print(f"{len(model_rows())} layout_model rows written to {a.dump_model_rows}")
        return 0

    if a.pick:
        if a.family != "convert_pack":
            sys.exit("--pick applies to the convert_pack family")
        s, u = a.pick.split(",")
        rep = expected_regression((s, int(u)), rows, a.arch, u_max=a.u_max, tol=a.tol)
        print(f"fixed pick {rep['pick']} on {a.arch}: E[regression] {rep['expected_regression_pct']:+.2f}%  "
              f"E[cycle gap] {rep['expected_cycle_gap']:+.1f} cycles  (U>{a.u_max} excluded)")
        print(f"{'bin':<6}{'W':>3}{'share':>7}{'pick':>8}{'best':>8}  best cand  in shortlist")
        for b in rep["per_bin"]:
            print(f"{b['workload_bin']:<6}{b['W']:>3}{b['share']:>7.0%}{b['mine']:>8.0f}{b['best']:>8.0f}  {b['best_cand']:>9}  "
                  f"{'yes' if b['in_shortlist'] else 'NO'}")
        if a.json:
            Path(a.json).write_text(json.dumps(rep, indent=1))
        return 0

    if a.family == "convert_pack":
        if a.w is None:
            sys.exit("--w is required for convert_pack")
        prof = latency_aware_profile(a.profile.split(",")) if a.profile else None
        cands = estimate_convert_pack(rows, a.arch, a.w, p0=a.p0, profile=prof, u_max=a.u_max,
                                      allow_cliff=a.allow_cliff, model=a.model)
        result.update(W=a.w, workload_bin=bin_of_w(a.w), p0=a.p0)
        print(f"convert_pack on {a.arch}: W={a.w} (bin {bin_of_w(a.w)}: {BIN_LIVES[bin_of_w(a.w)]}), "
              f"tol={a.tol:.0%}, U<={a.u_max}{' (cliff allowed)' if a.allow_cliff else ''}")
    else:
        ctxs, mets = family_contexts(rows, a.family, a.arch), family_metrics(rows, a.family, a.arch)
        if a.context is None and len(ctxs) > 1:
            print(f"contexts for {a.family}/{a.arch}: {', '.join(ctxs)}")
            print(f"metrics: {', '.join(mets)}  -> pass --context (and --metric)")
            if a.family == "layout_work":
                t = layout_tally(rows, a.arch, metric=a.metric)
                leads = ", ".join(f"{LAYOUT_KIND_NAME[k]} {v}" for k, v in t["best"].items() if v)
                print(f"tally: {t['compared']} of {t['contexts']} contexts have >= 2 measured layouts - {leads}, "
                      f"ties {t['ties']}")
                print(f"  one-end move leads with no intermediate built (open searches, not defeats): "
                      f"{t['one_side_unopposed']}" + (f" -> {', '.join(t['open'])}" if t["open"] else ""))
                print(f"  intermediate built and slower than a one-end move: {t['mid_lost']}"
                      + (f" -> {', '.join(t['lost'])}" if t["lost"] else ""))
            return 2
        cands, _, _ = estimate_measured(rows, a.family, a.arch, context=a.context, workload_bin=a.bin, metric=a.metric)
        result.update(context=a.context, workload_bin=a.bin)
        print(f"{a.family} on {a.arch}: context={a.context or 'all'}, bin={a.bin or 'all'}, "
              f"metric={cands[0]['metric'] if cands else '?'}, tol={a.tol:.0%}")
        if not cands:
            if a.family == "layout_work":
                print(f"no measured working layout for this problem on {a.arch} - build the candidates of the "
                      f"matching archetype: --enumerate {' | '.join(sorted(LAYOUT_ARCHETYPES))}")
                return 2
            sys.exit("no measured rows for that selection")
        if a.family == "layout_work":
            sides = search_sides(cands)
            print("rows by ends moved (as-written rows under their own kind): " + ", ".join(f"{k} {v}" for k, v in sides.items())
                  + ("   -> SEARCH INCOMPLETE: no intermediate working layout (mid_*) and no output-side "
                     "change (out_*) measured; run --enumerate" if sides["mid"] == 0 and sides["out"] == 0 else ""))
            result["ends_moved"] = sides

    picks = shortlist(cands, tol=a.tol, max_k=a.max, min_k=a.min)
    for c in sorted(cands, key=_tie_key):
        if c["estimate"] is None or "policy" in c:
            if a.all:
                print(_cand(c))
            continue
        print(_cand(c))
    with_u = any(c["U"] != 1 for c in cands)
    print("shortlist: " + (", ".join(f"{c['strategy']}u{c['U']}" if with_u else c["strategy"] for c in picks)
                           or "(none measurable)"))

    if a.current:
        s, u = (a.current.split(",") + ["1"])[:2]
        cur = next((c for c in cands if c["strategy"] == s and c["U"] == int(u)), None)
        if cur and cur["estimate"] is not None and picks:
            gain = 1 - picks[0]["estimate"] / cur["estimate"]
            inband = cur in [c for c in cands if c.get("shortlist")]
            print(f"current {a.current}: expected {cur['estimate']:.0f} ({cur['tag']}); best {picks[0]['estimate']:.0f} "
                  f"-> expected gain {gain:+.1%}; current in shortlist: {'yes' if inband else 'NO'}")
            result["current"] = dict(strategy=s, U=int(u), estimate=cur["estimate"], tag=cur["tag"],
                                     expected_gain=gain, in_shortlist=inband)

    if a.json:
        result["candidates"] = cands
        result["shortlist"] = [dict(strategy=c["strategy"], U=c["U"]) for c in picks]
        Path(a.json).write_text(json.dumps(result, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
