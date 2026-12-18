#!/usr/bin/env python3
"""
cce_vmi_ca_report.py — THE single merged CCE-vs-VMI CA-model report.

Consolidates the former cce_vmi_ca_comparison.py + cce_vmi_instr_report.py
(both retired) into one comprehensive report covering:
  §0  Data availability + unit/category mapping
  §1  Full instruction list — EX/SU/pred/LD/ST/SCALAR/MTE2 + IPC + dual + stalls (CCE vs VMI)
  §2  Category breakdown & major differences (Δ)
  §3  Dual-issue analysis
  §4  Long-latency dependency stalls
  §5  IPC & EX-IPC — which part has the problem
  §6  Aggregate findings + diagnostic pattern

Inputs:
  docs/cce_ca_instr_analysis.json   (scripts/ca_instr_analysis.py)
  docs/vmi_ca_instr_analysis.json   (scripts/ca_instr_analysis.py)
  docs/cce_vmi_instruction_breakdown.json  (scripts/cce_vmi_breakdown.py — matching)
Output:
  docs/cce_vmi_ca_report.md  +  .json
"""
import os, json
from collections import defaultdict

ROOT = os.environ.get("PTO_VMI_REPO", os.path.expanduser("~/pto-vmi"))
# Public source browser for kernel dirs (cce/<Kernel>/, dsl/<Kernel>/). Used to make
# flagged-kernel names in §0b/§0c clickable so a reader can jump straight to source.
PTO_VMI_REPO_URL = "https://gitcode.com/csjlchen/pto-vmi/tree/main"
def src_link(kernel, side):
    return f"[`{kernel}`]({PTO_VMI_REPO_URL}/{side}/{kernel})"
# All paths env-overridable so the same script drives both the small-shape report
# (defaults) and the real-shape report (run_ca.sh `real` mode sets CCE_CA_JSON /
# VMI_CA_JSON / CCE_VMI_REPORT_MD etc. to the real-shape outputs).
def _envpath(var, default):
    v = os.environ.get(var)
    return v if v else default
CCE_JSON   = _envpath("CCE_CA_JSON",         os.path.join(ROOT, "docs", "cce_ca_instr_analysis.json"))
VMI_JSON   = _envpath("VMI_CA_JSON",         os.path.join(ROOT, "docs", "vmi_ca_instr_analysis.json"))
MATCH_JSON = _envpath("CCE_VMI_MATCH_JSON",   os.path.join(ROOT, "docs", "cce_vmi_instruction_breakdown.json"))
OUT_MD     = _envpath("CCE_VMI_REPORT_MD",    os.path.join(ROOT, "docs", "cce_vmi_ca_report.md"))
OUT_JSON   = _envpath("CCE_VMI_REPORT_JSON",  os.path.join(ROOT, "docs", "cce_vmi_ca_report.json"))
# Log-root labels shown in §0 (cosmetic, but should match what was actually run).
CCE_LOG_LABEL = os.environ.get("CCE_LOG_LABEL", "logs/run_cce_30k/")
VMI_LOG_LABEL = os.environ.get("VMI_LOG_LABEL", "logs/run_vmi_30k/")

RVEC_UNITS = {"RVECEX", "RVECSU", "RVECLD", "RVECST"}

# ---------------------------------------------------------------------------
# Semantic-divergence exclusion list.
# These CCE↔VMI pairs are NOT valid matches: the two test cases consume
# different inputs and produce different golden outputs, so their instruction
# counts / IPC are not apples-to-apples (typically VMI's input is loop-invariant
# so VPTO hoists compute out of the loop, cratering EX-IPC vs CCE).
# They are kept in `rows` (with an `excluded` flag) for visibility but dropped
# from `matched` and every summary/stat so they don't pollute the comparison.
# Fix = a pto-vmi source edit to align the test semantics (out of skill scope).
# ---------------------------------------------------------------------------
SEMANTIC_DIVERGENCE = {
    "VFComputeScaleMXFP4VfKernel": (
        "VMI/DSL test loads a single global max scalar (loop-invariant) while CCE "
        "loads 128 per-row maxes; VPTO correctly hoists vmuls+vcvt out of the loop "
        "(VMI EX 3 vs CEX 257), but the two produce DIFFERENT golden outputs "
        "(1 broadcast scale vs 128 per-row scales). Not a valid matched pair. "
        "Fix: rewrite dsl/VFComputeScaleMXFP4VfKernel/*.py to mte_load ROWS*4 bytes "
        "and vload the per-row max inside the loop (pto-vmi source edit, out of scope)."
    ),
    # A6 (dav_9201) — kernel runs but the golden is not yet final, so ResultCmp
    # fails against provisional reference values (not a kernel/toolchain bug).
    "DequantHiF4Kernel": (
        "Semantic divergence (provisional golden): the A6-only HiF4/E1M2 golden table "
        "is provisional (bias 1, max 0x7=1.75 per PadValueMap), so CCE ResultCmp fails "
        "against provisional values while the kernel itself runs. Excluded until the "
        "HiF4 golden is confirmed."
    ),
}

# Toolchain-bug exclusions (ptoas / simulator lowering bug).
# These pairs ARE functionally equivalent AND pass correctness, but the CA model
# sim instruction stream is not representative of real hardware: a ptoas lowering
# bug mangles the loop structure, so the simulated vf_real / IPC are untrustworthy.
# Kept in `rows` (with an `excluded` flag) for visibility, dropped from stats.
# Re-visit when the ptoas / simulator bug is fixed.
SIM_BUG_EXCLUSION = {
    "FaDnSoftmaxMxfp8NotInitKernel": (
        "Toolchain bug (ptoas/simulator): ptoas-vmi 0.1.6 fully unrolls "
        "pto.static_range() and emits many SLDI/SSTI scalar ops instead of a "
        "hardware loop, so the simulated VMI instruction mix (and vf_real/IPC) "
        "is not representative of real hardware. Only pto.range() maps 100% to "
        "the hardware loop primitive in ptoas 0.1.6. Excluded pending a ptoas "
        "fix (rework the kernel to use pto.range())."
    ),
    # A6 (dav_9201) — functionally-equivalent toolchain/simulator blockers.
    "DequantMXFp8Kernel": (
        "Toolchain bug (camodel): the dav_9201 camodel's UNPK4_B8 layout is wrong, "
        "so CCE correctness fails while the instruction stream / cycle counts are "
        "still valid (README §7). Excluded pending a camodel fix."
    ),
    "VcvtMergeModeFp32Kernel": (
        "Toolchain bug (compile-gated): the A6 CCE port does not build for "
        "dav-920r1 (12 cases compile-gated), so there is no CCE instruction stream. "
        "The DSL twin passes; CCE is shown as a zero-length dump."
    ),
}

def load(p): return json.load(open(p)) if os.path.isfile(p) else []

def na(x):
    if x is None: return "—"
    if isinstance(x, float): return f"{x:.3f}"
    return str(x)

def major_diff(c, v):
    """Return a short notice of the dominant CCE-vs-VMI instruction difference for one row.
    c, v are the flattened cce/vmi dicts from build_row(). Returns '' if unmatched.

    Scalar prologue overhead is near-universal (CCE +~26 in 88/90 pairs) and documented
    globally in §A1, so it is reported here ONLY when it is the *only* difference —
    otherwise the more distinctive per-kernel difference (EX/SU/pred/ST/LD) is surfaced.
    """
    if c["ex"] is None or v["ex"] is None:
        return "— (no VMI counterpart)"
    deltas = []
    # EX (VMI-minus-CCE: positive = VMI emits more)
    if c["ex"] is not None and v["ex"] is not None:
        dex = v["ex"] - c["ex"]
        if dex != 0: deltas.append(("EX", dex, abs(dex)))
    # SU (CCE-minus-VMI: positive = CCE emits more)
    if c["su"] is not None and v["su"] is not None:
        dsu = c["su"] - v["su"]
        if dsu != 0: deltas.append(("SU", dsu, abs(dsu)))
    # predicate (either direction)
    if c["pred"] is not None and v["pred"] is not None and c["pred"] != v["pred"]:
        deltas.append(("pred", c["pred"] - v["pred"], abs(c["pred"] - v["pred"])))
    # ST (VMI-minus-CCE)
    if c["st"] is not None and v["st"] is not None:
        dst = v["st"] - c["st"]
        if dst != 0: deltas.append(("ST", dst, abs(dst)))
    # LD (VMI-minus-CCE)
    if c["ld"] is not None and v["ld"] is not None:
        dld = v["ld"] - c["ld"]
        if dld != 0: deltas.append(("LD", dld, abs(dld)))
    # scalar (CCE-minus-VMI) — near-universal overhead; report ONLY if no other difference exists
    if not deltas and c["scalar"] is not None and v["scalar"] is not None:
        dsc = c["scalar"] - v["scalar"]
        if dsc != 0: deltas.append(("scalar", dsc, abs(dsc)))
    if not deltas:
        return "identical instr mix"
    deltas.sort(key=lambda d: d[2], reverse=True)
    dim, val, _ = deltas[0]
    # normalize display: "<who> +<N> <dim>"
    if dim in ("SU", "scalar", "pred"):  # stored CCE-minus-VMI
        who = "CCE" if val > 0 else "VMI"
        return f"{who} +{abs(val)} {dim}"
    # EX/ST/LD stored VMI-minus-CCE
    who = "VMI" if val > 0 else "CCE"
    return f"{who} +{abs(val)} {dim}"

def write_exec_summary(L, rows, matched):
    """§A — Executive summary comparing CCE vs VMI instruction differences (data-driven)."""
    if not matched:
        return
    n = len(matched)
    def w(s=""): L.append(s)
    w("## A. Executive summary — CCE vs VMI instruction differences")
    w()
    w(f"Comparison across **{n} matched kernel pairs** (same functionality, different CCE/VMI lowering). ")
    w("Counts are **executed** instructions from the CA simulator. This section identifies *where* the two ")
    w("lowerings diverge and *which side* has the problem.")
    w()

    # ---- A1: aggregate verdict tally ----
    ex_more_vmi = sum(1 for r in matched if r["vmi"]["ex"] > r["cce"]["ex"])
    ex_more_cce = sum(1 for r in matched if r["cce"]["ex"] > r["vmi"]["ex"])
    su_more_cce = sum(1 for r in matched if r["cce"]["su"] > r["vmi"]["su"])
    scalar_more_cce = sum(1 for r in matched if r["cce"]["scalar"] > r["vmi"]["scalar"])
    ipc_better_vmi = sum(1 for r in matched if r["cce"]["ipc"] and r["vmi"]["ipc"] and r["vmi"]["ipc"] > r["cce"]["ipc"])
    exipc_better_vmi = sum(1 for r in matched if r["cce"]["ex_ipc"] and r["vmi"]["ex_ipc"] and r["vmi"]["ex_ipc"] > r["cce"]["ex_ipc"])
    rvec_dual_more_vmi = sum(1 for r in matched if r["vmi"]["rvec_dual"] > r["cce"]["rvec_dual"])
    w("### A1. Who has the problem — aggregate tally")
    w()
    w("| Dimension | CCE worse | VMI worse / tie | Interpretation |")
    w("|---|---|---|---|")
    w(f"| EX count (more instrs) | CCE more in {ex_more_cce} | VMI more in {ex_more_vmi} | VMI lowering decomposes into more vector-compute ops (often workarounds for missing fused ops) |")
    w(f"| SU (store-desc setup) | CCE more in {su_more_cce}/{n} | tie/rest {n-su_more_cce} | CCE does manual per-stream store-descriptor setup; VMI consolidates |")
    w(f"| Scalar prologue | CCE more in {scalar_more_cce}/{n} | {n-scalar_more_cce} | CCE's manual addr/loop setup is ~5× heavier than VMI's MLIR prologue |")
    w(f"| Overall IPC (lower = worse) | CCE lower in {ipc_better_vmi} | VMI lower in {n-ipc_better_vmi} | VMI's leaner prologue + MTE2 overlap lifts wall-clock throughput |")
    w(f"| EX-IPC (vector throughput) | CCE lower in {exipc_better_vmi} | VMI lower in {n-exipc_better_vmi} | VMI dual-issues the EX pipe more effectively (EX+EX, LD+EX) |")
    w(f"| RVEC dual-issue (fewer = worse) | CCE fewer in {rvec_dual_more_vmi} | VMI fewer in {n-rvec_dual_more_vmi} | CCE produces sequential dependency chains; VMI interleaves independent ops |")
    w()
    w("**Bottom line:** CCE has the *systemic* problems (scalar prologue bloat, SU overhead, no dual-issue, low IPC). ")
    w("VMI's main problem is *EX explosion* (missing fused ops) — but VMI compensates with better dual-issue, so the extra EX instructions rarely hurt EX-IPC.")
    w()

    # ---- A2: VMI EX explosion (ΔEX ≥ 4) ----
    big_ex = sorted([r for r in matched if r["vmi"]["ex"] is not None and r["cce"]["ex"] is not None
                     and r["vmi"]["ex"] - r["cce"]["ex"] >= 4],
                    key=lambda x: x["vmi"]["ex"] - x["cce"]["ex"], reverse=True)
    w("### A2. VMI EX explosion — missing fused ops (ΔEX ≥ 4)")
    w()
    w(f"{len(big_ex)} pairs where VMI emits ≥4 more EX instructions than CCE. Root cause: VMI MLIR lowering ")
    w("lacks fused ops that CCE has natively, so it decomposes into a multi-op chain (correct but redundant).")
    w()
    w("| Kernel | CCE EX | VMI EX | ΔEX | EX-IPC ratio (VMI/CCE) | Note |")
    w("|---|---|---|---|---|---|")
    seen_k = set()
    for r in big_ex:
        if r["kernel"] in seen_k: continue
        seen_k.add(r["kernel"])
        c, v = r["cce"], r["vmi"]
        ratio = (v["ex_ipc"]/c["ex_ipc"]) if c["ex_ipc"] and v["ex_ipc"] else None
        kn = r["kernel"].lower()
        if "cast" in kn or "convert" in kn or "widen" in kn or "narrow" in kn:
            note = "VMI lacks direct multi-stage cast → vcvt chain"
        elif "gelu" in kn or "swiglu" in kn or "swish" in kn or "sigmoid" in kn or "silu" in kn:
            note = "VMI decomposes activation (gelu/tanh/silu) into vexp+vdiv chain"
        elif "quant" in kn or "mxfp" in kn:
            note = "VMI unfused quant (separate scale + clip + cast)"
        elif "gather" in kn or "select" in kn:
            note = "VMI emits explicit gather/select ops CCE lacks"
        elif "rowmax" in kn or "amax" in kn or "max" in kn:
            note = "VMI decomposes reduce-max (vcmax + vbrc)"
        else:
            note = "VMI multi-op decomposition (no native fused op)"
        w(f"| `{r['kernel']}` | {c['ex']} | {v['ex']} | +{v['ex']-c['ex']} | {na(ratio)} | {note} |")
    w()
    w("**Fix direction:** add fused ops to VMI (direct f32→int cast, fused gelu+quant, tanh fusion). ")
    w("Note VMI's EX-IPC often stays ≥ CCE's despite more EX — the extra ops dual-issue, so this is a *code-size* ")
    w("issue more than a *throughput* issue, except when ΔEX is large (≥8) AND EX-IPC ratio < 1 (e.g. GeluDynamicQuantWorkspace).")
    w()

    # ---- A3: CCE emits MORE EX (tile-unrolling / manual deintlv) ----
    cce_more = sorted([r for r in matched if r["cce"]["ex"] is not None and r["vmi"]["ex"] is not None
                       and r["cce"]["ex"] - r["vmi"]["ex"] >= 3],
                      key=lambda x: x["cce"]["ex"] - x["vmi"]["ex"], reverse=True)
    w("### A3. CCE EX explosion — tile-unrolling / manual deintlv (ΔEX ≥ 3, CCE worse)")
    w()
    w(f"{len(cce_more)} pairs where CCE emits ≥3 more EX than VMI. Root cause: CCE manually unrolls per-tile ")
    w("or per-shape, or manually deinterleaves in EX; VMI uses high-level abstractions (`dist_mode=\"dintlv\"` in ")
    w("load/store, shape-independent lowering) that map to hardware features directly.")
    w()
    w("| Kernel | CCE EX | VMI EX | ΔEX (CCE−VMI) | Root cause |")
    w("|---|---|---|---|---|")
    seen_k = set()
    for r in cce_more:
        if r["kernel"] in seen_k: continue
        seen_k.add(r["kernel"])
        c, v = r["cce"], r["vmi"]
        cause = "manual deintlv in EX" if "deintlv" in r["kernel"].lower() else ("tile-unrolled per shape" if "confusion" in r["kernel"].lower() or "softmax" in r["kernel"].lower() else "tile-unrolled / manual op")
        w(f"| `{r['kernel']}` | {c['ex']} | {v['ex']} | +{c['ex']-v['ex']} | {cause} |")
    w()
    w("**Fix direction:** CCE should adopt VMI-style shape-independent lowering + hardware `dist_mode` for deintlv.")
    w()

    # ---- A4: vf_real gap (one side much slower) ----
    big_gap = sorted([r for r in matched if r["cce"]["vf_real"] and r["vmi"]["vf_real"]
                      and abs(r["cce"]["vf_real"] - r["vmi"]["vf_real"]) >= 30],
                     key=lambda x: abs(x["cce"]["vf_real"] - x["vmi"]["vf_real"]), reverse=True)
    w("### A4. vf_real gap — where one side is much slower (|Δ| ≥ 30 cycles)")
    w()
    w("| Kernel | CCE vf_real | VMI vf_real | Δ | Slower side | Likely cause |")
    w("|---|---|---|---|---|---|")
    seen_k = set()
    for r in big_gap:
        if r["kernel"] in seen_k: continue
        seen_k.add(r["kernel"])
        c, v = r["cce"], r["vmi"]
        gap = c["vf_real"] - v["vf_real"]
        who = "CCE" if gap > 0 else "VMI"
        cause = ("prologue/MTE2-bound (low IPC)" if (gap > 0 and c["ipc"] and v["ipc"] and c["ipc"] < v["ipc"]) else
                 "EX workaround (VMI emits 2× more EX)" if gap < 0 else "tile-unrolled EX explosion")
        w(f"| `{r['kernel']}` | {c['vf_real']} | {v['vf_real']} | {gap:+d} | {who} | {cause} |")
    w()

    # ---- A5: predicate differences ----
    pred_diff = [r for r in matched if r["cce"]["pred"] != r["vmi"]["pred"]]
    w("### A5. Predicate instruction differences")
    w()
    w(f"{len(pred_diff)} pairs where CCE and VMI emit a different number of `PUSH_PB` (predicate-block) instructions.")
    w()
    if pred_diff:
        w("| Kernel | CCE pred | VMI pred | Issue |")
        w("|---|---|---|---|")
        for r in pred_diff:
            cp, vp = r["cce"]["pred"], r["vmi"]["pred"]
            issue = ("CCE pushes a 2nd predicate block (extra cost)" if cp > vp else
                     "CCE has no VF predicate (possible correctness gap)" if cp == 0 else
                     "VMI pushes extra predicate")
            w(f"| `{r['kernel']}` | {cp} | {vp} | {issue} |")
        w()
    w("**Pattern:** CCE's `clippedSwiglu` is the standout — a 2nd predicate block for the clip threshold costs cycles. ")
    w("VMI folds the clip into a single predicate. The `Gather` pred=0 cases warrant a correctness check.")
    w()

    # ---- A6: stall-source difference (CCE PLT vs VMI VDUPS) ----
    cce_plt_stalls = sum(1 for r in matched if r["cce"]["top_stall"] and "RV_PLT" in r["cce"]["top_stall"])
    cce_pset_stalls = sum(1 for r in matched if r["cce"]["top_stall"] and "RV_PSET" in r["cce"]["top_stall"])
    vmi_vdups_stalls = sum(1 for r in matched if r["vmi"]["top_stall"] and "RV_VDUPS" in r["vmi"]["top_stall"])
    vmi_pset_stalls = sum(1 for r in matched if r["vmi"]["top_stall"] and "RV_PSET" in r["vmi"]["top_stall"])
    w("### A6. Stall-source difference — CCE PLT vs VMI VDUPS")
    w()
    w("CCE's dependency stalls most often start from `RV_PLT` (predicate-load-true) → first compute (6–7c gap). ")
    w("VMI's stalls start from `RV_VDUPS` (broadcast-scalar) → compute (4–5c gap). VMI's broadcast has lower latency ")
    w("than CCE's predicate-load, so VMI's stall chains are shorter.")
    w()
    w(f"- CCE stalls rooted in `RV_PLT`/`RV_PSET` (predicate setup): {cce_plt_stalls + cce_pset_stalls} pairs")
    w(f"- VMI stalls rooted in `RV_VDUPS`/`RV_PSET` (broadcast/predicate): {vmi_vdups_stalls + vmi_pset_stalls} pairs")
    w()
    w("CCE store-pipe stalls (top stall is `ST:RV_VSTI→RV_VSTI`) appear in a few tile-unrolled kernels ")
    w("(VFProcessGroupIndex, GeluDynamicQuantWorkspace) — back-to-back VSTI serialize at 1 store/cycle.")
    w()

    # ---- A7: diagnostic conclusion ----
    w("### A7. Diagnostic conclusion")
    w()
    w("| Problem area | Who has it | Pairs | Fix direction |")
    w("|---|---|---|---|")
    w(f"| EX explosion (missing fused ops) | VMI | {len(big_ex)} | Add fused ops to VMI (f32→int cast, gelu+quant, tanh) |")
    w(f"| EX explosion (tile-unrolling) | CCE | {len(cce_more)} | Shape-independent lowering + hardware `dist_mode` deintlv |")
    w(f"| SU overhead (store-desc) | CCE | {su_more_cce} | Auto-generate consolidated store descriptors (VMI approach) |")
    w(f"| Scalar prologue bloat | CCE | {scalar_more_cce} | MLIR-generated prologue (VMI approach) |")
    w("| Predicate overhead | CCE | 2 | Fold clip-threshold into single predicate (clippedSwiglu) |")
    w("| No dual-issue | CCE | most | Interleave independent ops; avoid PSET→compute chains |")
    w("| Store-port stalls | CCE | 4 | Consolidate stores; avoid back-to-back VSTI |")
    w(f"| Low overall IPC | CCE | {ipc_better_vmi}/{n} | Leaner prologue + MTE2 overlap |")
    w(f"| Low EX-IPC | CCE | {exipc_better_vmi}/{n} | Better dual-issue + shorter predicate-setup latency |")
    w()
    w("**Net:** CCE's problems are *architectural* (manual prologue, store-desc, sequential lowering). ")
    w("VMI's problems are *compiler-coverage* (missing fused ops). VMI's better dual-issue means its extra EX ")
    w("instructions are usually free — the real VMI cost is only when ΔEX ≥ 8 AND EX-IPC ratio < 1.")
    w()

def extract(rec):
    """Collapse a per-case analysis record into the flat fields the report uses."""
    if rec is None:
        return {"ex":None,"su":None,"ld":None,"st":None,"pred":None,"scalar":None,
                "dma":None,"flowctrl":None,"membar":None,"dual":0,"rvec_dual":0,"max_issue":0,
                "stalls":0,"ex_stalls":0,"max_stall":0,"top_stall":None,
                "ipc":None,"ex_ipc":None,"vf_real":None,"vf_compute":None,"instr_num":None,
                "mte2_wait":None,
                "ex_arith":None,"ex_cast":None,"ex_broadcast":None,"ex_pred_setup":None,
                "ex_interleave":None,"ex_select_cmp":None,"ex_reduce":None,
                "ub_read_bytes":None,"ub_write_bytes":None,"ub_total_bytes":None,
                "subcats":{},"instr_list":{}}
    u = rec.get("raw_unit_counts",{}) or {}; cc = rec.get("category_counts",{}) or {}; di = rec.get("dual_issue",{}) or {"combo_counts":{},"dual_ticks":0,"max_per_tick":0}
    ub = rec.get("ub_lsu") or {}
    rvec_dual = sum(1 for combo in di.get("combo_counts",{}) if any(p in combo for p in RVEC_UNITS))
    stalls = rec.get("long_stalls", [])
    ex_stalls = rec.get("ex_long_stalls", [])
    # longest stall across ALL RVEC units, labeled with unit prefix (consistent max)
    top = max(stalls, key=lambda s: s[3]) if stalls else None
    top_s = f"{top[0][-2:]}:{top[1]}→{top[2]}={top[3]}c" if top else None
    max_stall = top[3] if top else 0
    t = rec.get("timing",{}) or {}
    sc = rec.get("subcategory_counts",{}) or {}
    return {"ex":u.get("RVECEX",0),"su":u.get("RVECSU",0),"ld":u.get("RVECLD",0),
            "st":u.get("RVECST",0),"pred":cc.get("predicate",0),"scalar":cc.get("scalar",0),
            "dma":cc.get("dma",0),"flowctrl":cc.get("flowctrl",0),"membar":cc.get("membar",0),
            "dual":di.get("dual_ticks",0),"rvec_dual":rvec_dual,"max_issue":di.get("max_per_tick",0),
            "stalls":len(stalls),"ex_stalls":len(ex_stalls),"max_stall":max_stall,"top_stall":top_s,
            "ipc":t.get("overall_ipc"),"ex_ipc":t.get("ex_ipc"),"vf_real":t.get("vf_real_execute_time"),
            "vf_compute":t.get("vf_compute_span"),"instr_num":t.get("vf_instr_num"),
            "mte2_wait":t.get("mte2_wait"),
            "ex_arith":sc.get("arith",0),"ex_cast":sc.get("cast",0),
            "ex_broadcast":sc.get("broadcast",0),"ex_pred_setup":sc.get("predicate_setup",0),
            "ex_interleave":sc.get("interleave",0),"ex_select_cmp":sc.get("select_cmp",0),
            "ex_reduce":sc.get("reduce",0),
            "ub_read_bytes":ub.get("read_bytes"),"ub_write_bytes":ub.get("write_bytes"),
            "ub_total_bytes":ub.get("total_bytes"),
            "subcats":rec.get("subcategory_counts",{}) or {},"instr_list":rec.get("instr_counts",{}) or {}}

def build_row(cce_id, kernel, vmi_k, cce_rec, vmi_rec):
    return {"case_id":cce_id,"kernel":kernel,"vmi_kernel":vmi_k,
            "cce":extract(cce_rec),"vmi":extract(vmi_rec),
            "cce_status":(cce_rec or {}).get("status","PASS"),
            "vmi_status":(vmi_rec or {}).get("status","N/A")}

def main():
    cce = {c["case_id"]: c for c in load(CCE_JSON)}
    vmi = {c["case_id"]: c for c in load(VMI_JSON)}
    match = load(MATCH_JSON)
    cce2vmi = {p["cce"]: p["vmi"] for p in match.get("matched", [])} if isinstance(match, dict) else {}

    rows = [build_row(cid, rec["kernel"], cce2vmi.get(rec["kernel"], "—"), rec,
                      vmi.get(cce2vmi.get(rec["kernel"], "—")))
            for cid, rec in cce.items()]
    # Mark semantic-divergence pairs (kept in rows for visibility, excluded from stats).
    for r in rows:
        if r["kernel"] in SEMANTIC_DIVERGENCE:
            r["excluded"] = SEMANTIC_DIVERGENCE[r["kernel"]]
    # Mark simulator-bug pairs (functionally equivalent but untrustworthy sim cycles).
    for r in rows:
        if r["kernel"] in SIM_BUG_EXCLUSION:
            r["excluded"] = SIM_BUG_EXCLUSION[r["kernel"]]
    # Mark correctness-failed pairs (CCE or VMI test did not pass).
    # These are excluded from all stats/charts but kept in rows for visibility.
    for r in rows:
        cce_st = r.get("cce_status", "PASS")
        vmi_st = r.get("vmi_status", "PASS")
        has_vmi = r["vmi_kernel"] != "—" and r["vmi_kernel"] != ""
        if r.get("excluded"):
            continue  # already excluded (semantic divergence)
        # Only check VMI correctness if there IS a VMI counterpart
        vmi_fail = has_vmi and vmi_st != "PASS"
        cce_fail = cce_st != "PASS"
        if cce_fail and vmi_fail:
            r["excluded"] = f"Correctness check failed: CCE={cce_st}, VMI={vmi_st}. " \
                             f"Both kernels produced incorrect output (or timed out). " \
                             f"Excluded from comparison."
        elif cce_fail:
            r["excluded"] = f"Correctness check failed: CCE={cce_st}. " \
                             f"CCE kernel produced incorrect output (or timed out/errored). " \
                             f"Excluded from comparison."
        elif vmi_fail:
            r["excluded"] = f"Correctness check failed: VMI={vmi_st}. " \
                             f"VMI/DSL kernel produced incorrect output (or timed out/errored). " \
                             f"Excluded from comparison."
    rows_active = [r for r in rows if not r.get("excluded")]
    matched = [r for r in rows_active if r["vmi_kernel"] != "—" and r["cce"]["ex"] is not None and r["vmi"]["ex"] is not None]
    excluded_meta = [{"kernel": r["kernel"], "case_id": r["case_id"], "vmi_kernel": r["vmi_kernel"],
                      "reason": r["excluded"], "cce_ex": r["cce"]["ex"], "vmi_ex": r["vmi"]["ex"],
                      "cce_vf_real": r["cce"]["vf_real"], "vmi_vf_real": r["vmi"]["vf_real"],
                      "cce_status": r.get("cce_status", "PASS"), "vmi_status": r.get("vmi_status", "PASS")}
                     for r in rows if r.get("excluded")]

    with open(OUT_JSON, "w") as f:
        json.dump({"rows": rows, "matched_count": len(matched),
                   "excluded_count": len(excluded_meta), "excluded": excluded_meta}, f, indent=2)

    L = []
    def w(s=""): L.append(s)

    w("# CCE vs VMI — CA-Model Instruction & IPC Report")
    w()
    w("Full instruction list with **EX / SU / predicate / LD / ST**, **dual-issue**,")
    w("**long-latency stalls**, and **IPC / EX-IPC** for both CCE and VMI")
    w("(same functionality, different lowering). Counts are **executed** instructions")
    w("from the CA simulator `core0.veccore0.instr_log.dump`. `RV_SEND` (logged once per")
    w("consuming unit) is deduped by (ID, tick).")
    w()

    # §0
    w("## 0. Data availability & mapping")
    w()
    w("| side | cases | instruction-level CA dump | EX/SU/pred + IPC |")
    w("|---|---|---|---|")
    w(f"| **CCE** | {len(cce)} | ✅ `{CCE_LOG_LABEL}` | ✅ |")
    w(f"| **VMI** | {len(vmi)} | ✅ `{VMI_LOG_LABEL}` | ✅ |")
    w(f"| **matched pairs** | {len(matched)} | — | both sides populated |")
    if excluded_meta:
        # split exclusions into the three real categories
        correctness = [e for e in excluded_meta if str(e["reason"]).startswith("Correctness check failed")]
        toolchain = [e for e in excluded_meta if str(e["reason"]).startswith("Toolchain bug")]
        semantic = [e for e in excluded_meta
                    if not str(e["reason"]).startswith("Correctness check failed")
                    and not str(e["reason"]).startswith("Toolchain bug")]
        parts = []
        if correctness:
            parts.append(f"{len(correctness)} correctness-failed")
        if toolchain:
            parts.append(f"{len(toolchain)} toolchain bug")
        if semantic:
            parts.append(f"{len(semantic)} semantic divergence")
        w(f"| **excluded ({' + '.join(parts)})** | {len(excluded_meta)} | — | not comparable (see §0a/§0b/§0c) |")
    w()
    w("**Scope:** all counts are **VF-section only** (between `PUSH_PB` and the `VF` summary line) — i.e. executed instructions *inside* the vector function, NOT the whole-dump scalar prologue. `SCALAR` here = VF-internal address/loop setup, which is a subset of the total SCALAR in the dump.")
    w()
    # §0a — excluded pairs: correctness-failed (CCE or VMI test did not pass)
    # These are pairs where one side's test reported FAIL (compile/correctness/timeout).
    # They are not comparable and excluded from all stats — but the root cause is a
    # test/compiler bug, not a semantic mismatch (unlike §0c).
    if excluded_meta:
        correctness = [e for e in excluded_meta if str(e["reason"]).startswith("Correctness check failed")]
        if correctness:
            w("## 0a. Excluded pairs — correctness failure (CCE or VMI test did not pass)")
            w()
            w("These pairs were dropped because one side's test did not pass — the CCE or VMI/DSL ")
            w("kernel failed to compile, produced incorrect output, or timed out/errored. Their ")
            w("instruction counts are therefore not trustworthy and are excluded from every comparison. ")
            w("Unlike the §0c semantic-divergence pairs, these ARE functionally equivalent tests; the ")
            w("failure is a bug in the lowering or test harness (out of skill scope to fix).")
            w()
            w("| CCE kernel | VMI kernel | CCE EX | VMI EX | CCE vf_real | VMI vf_real | CCE status | VMI status | reason |")
            w("|---|---|---|---|---|---|---|---|---|")
            for e in correctness:
                w(f"| {src_link(e['kernel'],'cce')} | {src_link(e['vmi_kernel'],'dsl')} | {e['cce_ex']} | {e['vmi_ex']} | {e['cce_vf_real']} | {e['vmi_vf_real']} | {e['cce_status']} | {e['vmi_status']} | {e['reason'].split(';')[0]} |")
            w()
    # §0b — excluded pairs: toolchain bug (ptoas/simulator lowering)
    if excluded_meta:
        toolchain = [e for e in excluded_meta if str(e["reason"]).startswith("Toolchain bug")]
        if toolchain:
            w("## 0b. Excluded pairs — toolchain bug (ptoas/simulator lowering)")
            w()
            w("These pairs are functionally equivalent AND pass correctness, but the CA model sim ")
            w("instruction stream is not representative of real hardware: a ptoas lowering bug mangles ")
            w("the loop structure (e.g. `pto.static_range()` is fully unrolled into SLDI/SSTI scalar ops ")
            w("instead of a hardware loop), so the simulated vf_real / IPC numbers are untrustworthy. ")
            w("Re-visit when the ptoas / simulator bug is fixed.")
            w()
            w("| CCE kernel | VMI kernel | CCE EX | VMI EX | CCE vf_real | VMI vf_real | reason |")
            w("|---|---|---|---|---|---|---|")
            for e in toolchain:
                w(f"| {src_link(e['kernel'],'cce')} | {src_link(e['vmi_kernel'],'dsl')} | {e['cce_ex']} | {e['vmi_ex']} | {e['cce_vf_real']} | {e['vmi_vf_real']} | {e['reason'].split(';')[0]} |")
            w()
    # §0c — excluded pairs: semantic divergence (not valid matched pairs)
    if excluded_meta:
        semantic = [e for e in excluded_meta
                    if not str(e["reason"]).startswith("Correctness check failed")
                    and not str(e["reason"]).startswith("Toolchain bug")]
        if semantic:
            w("## 0c. Excluded pairs — semantic divergence (not valid matched pairs)")
            w()
            w("These pairs were dropped from every comparison below because the CCE and VMI/DSL test ")
            w("cases consume *different inputs* and produce *different golden outputs* — so their ")
            w("instruction counts and IPC are not apples-to-apples. The typical signature is VMI's ")
            w("input being loop-invariant, so VPTO hoists compute out of the loop (EX collapses to a ")
            w("small constant while CCE's scales with the loop), cratering VMI's EX-IPC purely as an ")
            w("artifact. Fixing them is a `pto-vmi` source edit (align test semantics), out of scope ")
            w("for this skill.")
            w()
            w("| CCE kernel | VMI kernel | CCE EX | VMI EX | CCE vf_real | VMI vf_real | reason |")
            w("|---|---|---|---|---|---|---|")
            for e in semantic:
                w(f"| {src_link(e['kernel'],'cce')} | {src_link(e['vmi_kernel'],'dsl')} | {e['cce_ex']} | {e['vmi_ex']} | {e['cce_vf_real']} | {e['vmi_vf_real']} | {e['reason'].split(';')[0]} |")
            w()
    w("**Unit → category mapping:**")
    w()
    w("| user term | CA unit | category | meaning |")
    w("|---|---|---|---|")
    w("| EX | `RVECEX` | vec_compute | vector compute (VMUL/VCVT/VDINTLV/PSET…) |")
    w("| SU | `RVECSU` | store_desc | scalar store-descriptor setup (SMOV/SADD…) |")
    w("| LD | `RVECLD` | vec_load | vector load (VLD) |")
    w("| ST | `RVECST` | vec_store | vector store data (VST) |")
    w("| predicate | `PUSH_PB` | predicate | push predicate block |")
    w("| — | `MTE2` | dma | GM↔UB DMA |")
    w("| — | `SCALAR` | scalar | addr / loop setup |")
    w("| — | `FLOWCTRL` | flowctrl | JUMP / END / loop control |")
    w("| — | `FLOWCTRL` | membar | SET_FLAG / WAIT_FLAG / DCCI (memory barriers) |")
    w()
    w("`vf_real` = `vf_real_execute_time` (VF wall-clock). `VFcomp` = `last_RVEC − first_RVEC` tick.")
    w("`IPC` = `instr_num / vf_real`. `EX-IPC` = `EX / (last_EX − first_EX)` (higher ⇒ better EX throughput; can exceed 1.0 via dual-issue).")
    w("`stalls` = RVEC tick-gaps ≥ threshold (EX≥4, SU/LD/ST≥8). `dual` = ticks issuing >1 unique instruction.")
    w("**Scope:** all counts are **VF-section only** (between `PUSH_PB` and the `VF` summary line) — i.e. executed instructions *inside* the vector function, NOT the whole-dump scalar prologue. `SCALAR` here = VF-internal address/loop setup, which is a subset of the total SCALAR in the dump.")
    w()

    # §0d — IPC-misleading LICM-hoisted pairs (data-driven)
    # VMI's VPTO performs loop-invariant code motion (LICM) that bisheng/CCE does not.
    # When a kernel computes a loop-invariant value (constant or broadcast scalar),
    # VMI hoists the EX op out of the loop (1 exec) while CCE re-executes it every
    # iteration (N execs). Both do the same real work in the same wall-clock time,
    # but IPC = instr_num/vf_compute_span rewards CCE for the redundant ops and
    # penalizes VMI for being smarter. Signature: VMI_EX/CCE_EX very small, vf_real
    # similar, both sides have a hardware loop (RVECLP).
    licm_candidates = []
    for r in matched:
        c, v = r["cce"], r["vmi"]
        if not (c.get("ex") and v.get("ex") and c.get("vf_real") and v.get("vf_real")):
            continue
        ex_ratio = v["ex"] / c["ex"]
        vf_ratio = v["vf_real"] / c["vf_real"] if c["vf_real"] else 1
        # Also detect predicate-hoisting: CCE has many ex_pred_setup, VMI has few
        # (e.g. narrowIntKernel: CCE 128 PLT vs VMI 2 PSET — same LICM pattern but for predicate ops)
        pred_ratio = 1.0
        if c.get("ex_pred_setup", 0) and v.get("ex_pred_setup", 0):
            pred_ratio = v["ex_pred_setup"] / c["ex_pred_setup"]
        # LICM signature: VMI_EX/CCE_EX ≤ 0.05 AND vf_real within ±15%
        # OR predicate hoisting: CCE ex_pred_setup >> VMI (ratio ≤ 0.1) AND vf_real within ±2×
        is_licm = (ex_ratio <= 0.05 and 0.85 <= vf_ratio <= 1.15)
        is_pred_hoist = (pred_ratio <= 0.1 and c.get("ex_pred_setup", 0) >= 10 and 0.3 <= vf_ratio <= 3.0)
        if is_licm or is_pred_hoist:
            licm_candidates.append({"kernel": r["kernel"], "cce_ex": c["ex"], "vmi_ex": v["ex"],
                                    "ex_ratio": round(ex_ratio, 3),
                                    "cce_vf_real": c["vf_real"], "vmi_vf_real": v["vf_real"],
                                    "cce_ipc": c["ipc"], "vmi_ipc": v["ipc"],
                                    "cce_pred": c.get("ex_pred_setup", 0), "vmi_pred": v.get("ex_pred_setup", 0),
                                    "pred_ratio": round(pred_ratio, 3),
                                    "type": "pred_hoist" if is_pred_hoist else "ex_hoist"})
    licm_candidates.sort(key=lambda x: x["ex_ratio"])
    w("## 0d. IPC-misleading pairs — LICM-hoisted kernels")
    w()
    w("For these matched pairs, VMI's VPTO lowering performs **loop-invariant code motion (LICM)**")
    w("that bisheng/CCE does not: a loop-invariant EX op (constant generation, broadcast scalar,")
    w("or predicate mask generation) is hoisted out of the loop (1 execution) instead of re-executed")
    w("every iteration (N executions). Both sides do the **same real work in similar wall-clock time**, but")
    w("the `IPC` metric (instr_num / vf_compute_span) **rewards CCE for the redundant ops** (higher")
    w("issue rate) and **penalizes VMI for being smarter** (lower issue rate). This is a metric")
    w("artifact, not a VMI performance problem — **use `vf_real` for these pairs, not `IPC`.**")
    w()
    w("Signature: `VMI_EX / CCE_EX` ≤ 0.05 (EX collapses on the VMI side), OR `VMI_pred / CCE_pred` ≤ 0.1")
    w("(predicate ops hoisted). `vf_real` similar. EX-IPC stays ~1.0 on both sides (EX keeps up")
    w("with the store pipe either way), confirming the extra CCE EX ops are free, not costly.")
    w()
    if licm_candidates:
        w("| CCE kernel | type | CCE EX | VMI EX | EX ratio | CCE pred | VMI pred | pred ratio | CCE vf_real | VMI vf_real | CCE IPC | VMI IPC |")
        w("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for x in licm_candidates:
            w(f"| {src_link(x['kernel'],'cce')} | {x['type']} | {x['cce_ex']} | {x['vmi_ex']} | {x['ex_ratio']} | {x['cce_pred']} | {x['vmi_pred']} | {x['pred_ratio']} | {x['cce_vf_real']} | {x['vmi_vf_real']} | {x['cce_ipc']:.3f} | {x['vmi_ipc']:.3f} |")
        w()
        w("**Example (`ReverseIndexVfKernel`):** generates a pure constant tensor (`[63..0]` tiled 128×),")
        w("no input. The `vci` (vector-constant-immediate) is loop-invariant; VMI hoists it (1 exec),")
        w("CCE re-executes it 128× — but `vf_real` is 602 vs 592 (VMI *slightly faster*). IPC reads as")
        w("CCE 1.84 vs VMI 0.94, which is backwards as a performance signal.")
        w()
        w("**Example (`narrowIntKernel`):** CCE generates a predicate mask (`plt_b32`) every loop")
        w("iteration (128×) for tail handling, even though the mask is loop-invariant (the tail shape")
        w("doesn't change per row). VMI uses `create_mask` hoisted outside the loop (2 PSET total).")
        w("CCE: 128 PLT + 128 PUNPACK = 256 extra predicate EX ops → vf_real=931c. VMI: 2 PSET →")
        w("vf_real=489c (VMI ~2× faster). The Predicate IPC scatter is distorted by these redundant")
        w("CCE predicate ops — narrowIntKernel's CCE pred IPC (0.138) is an outlier caused by the")
        w("unhoisted PLT, not by genuine predicate-heavy compute.")
        w()
    else:
        w("_No LICM-hoisted pairs in this report run._")
        w()
    w("**Why not exclude them?** Unlike the §0c semantic-divergence pairs, these are **valid matches**:")
    w("both sides consume the same input and produce the same golden output. VMI's hoisting is a")
    w("*legitimate compiler win* (CCE's missing LICM is a real bisheng gap). They are kept in the")
    w("comparison but flagged here so the `IPC` column/scatter is not misread. The `vf_real` gap and")
    w("`EX-IPC` columns remain honest signals for these pairs.")
    w()

    # §A — Executive summary: CCE vs VMI problem comparison (computed from data)
    write_exec_summary(L, rows_active, matched)
    w()

    # §1 — split into 1a (matched pairs with both sides of data, full comparison) + 1b (CCE-only / no VMI data)
    matched_rows = [r for r in rows_active if r["vmi_kernel"] != "—" and r["vmi"]["ex"] is not None]
    cce_only_rows = [r for r in rows_active if r["vmi_kernel"] == "—" or r["vmi"]["ex"] is None]
    w("## 1. Instruction count comparison — CCE vs VMI (EX / SU / pred / LD / ST / SCALAR / MTE2)")
    w()
    w(f"### 1a. Matched pairs — CCE vs VMI side-by-side ({len(matched_rows)} cases)")
    w()
    w("Side-by-side per-instruction comparison. `Δ` = VMI − CCE (positive ⇒ VMI emits more; negative ⇒ CCE emits more). ")
    w("`vf_real` = VF wall-clock cycles. `IPC` = instr_num/vf_real. `EX-IPC` = EX/ex_span. `Major difference` = largest non-scalar Δ.")
    w()
    w("| CCE case_id | VMI kernel | CCE EX | VMI EX | ΔEX | CCE SU | VMI SU | ΔSU | CCE pred | VMI pred | Δpred | CCE LD | VMI LD | ΔLD | CCE ST | VMI ST | ΔST | CCE SCAL | VMI SCAL | ΔSCAL | CCE MTE2 | VMI MTE2 | ΔMTE2 | CCE vf_real | VMI vf_real | CCE IPC | VMI IPC | CCE EX-IPC | VMI EX-IPC | Major difference |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in matched_rows:
        c, v = r["cce"], r["vmi"]
        def delta(a, b):
            if a is None or b is None: return "—"
            d = b - a; return f"{d:+d}" if d != 0 else "0"
        w(f"| {r['case_id']} | `{r['vmi_kernel']}` | "
          f"{na(c['ex'])} | {na(v['ex'])} | {delta(c['ex'],v['ex'])} | "
          f"{na(c['su'])} | {na(v['su'])} | {delta(c['su'],v['su'])} | "
          f"{na(c['pred'])} | {na(v['pred'])} | {delta(c['pred'],v['pred'])} | "
          f"{na(c['ld'])} | {na(v['ld'])} | {delta(c['ld'],v['ld'])} | "
          f"{na(c['st'])} | {na(v['st'])} | {delta(c['st'],v['st'])} | "
          f"{na(c['scalar'])} | {na(v['scalar'])} | {delta(c['scalar'],v['scalar'])} | "
          f"{na(c['dma'])} | {na(v['dma'])} | {delta(c['dma'],v['dma'])} | "
          f"{na(c['vf_real'])} | {na(v['vf_real'])} | {na(c['ipc'])} | {na(v['ipc'])} | {na(c['ex_ipc'])} | {na(v['ex_ipc'])} | {major_diff(c,v)} |")
    w()
    if cce_only_rows:
        w(f"### 1b. CCE-only cases — no VMI counterpart ({len(cce_only_rows)} cases)")
        w()
        w("These CCE kernels have no matching VMI implementation, or their VMI counterpart has no CA sim data (e.g. `.pto`-based kernels not runnable by `run_vmi_sim.sh`). Listed for completeness; no comparison possible.")
        w()
        w("| CCE case_id | VMI kernel | EX | SU | pred | LD | ST | SCALAR | MTE2 | vf_real | IPC | EX-IPC | Note |")
        w("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for r in cce_only_rows:
            c = r["cce"]
            note = "no VMI dir" if r["vmi_kernel"] == "—" else "VMI matched but no CA sim (.pto-based)"
            w(f"| {r['case_id']} | {r['vmi_kernel']} | {na(c['ex'])} | {na(c['su'])} | {na(c['pred'])} | "
              f"{na(c['ld'])} | {na(c['st'])} | {na(c['scalar'])} | {na(c['dma'])} | "
              f"{na(c['vf_real'])} | {na(c['ipc'])} | {na(c['ex_ipc'])} | {note} |")
        w()
        w("> These kernels are candidates for VMI porting (currently CCE-only). See `cce_vmi_instruction_breakdown.json` `cce_only` list.")
        w()

    # §1c — EX subcategory breakdown + MTE2 wait (deeper compute/memory analysis)
    w(f"### 1c. EX subcategory breakdown + MTE2 wait ({len(matched_rows)} matched pairs)")
    w()
    w("EX broken into subcategories to show *what kind* of compute differs. `arith`=VMUL/VADD/VDIV, `cast`=VCVT, ")
    w("`broadcast`=VBR/VDUP, `pred_setup`=PSET/PLT, `interleave`=VDINTLV, `select_cmp`=VSEL/VCMP, `reduce`=VCMAX. ")
    w("`MTE2 wait` = cycles VEC stalled waiting for GM→UB data (last WAIT_FLAG → first RVEC). `Δ` = VMI − CCE.")
    w()
    w("| CCE case_id | VMI kernel | CCE arith | VMI arith | Δ | CCE cast | VMI cast | Δ | CCE bcast | VMI bcast | Δ | CCE pred_set | VMI pred_set | Δ | CCE intlv | VMI intlv | Δ | CCE sel/cmp | VMI sel/cmp | Δ | CCE reduce | VMI reduce | Δ | CCE MTE2_wait | VMI MTE2_wait | Δ |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in matched_rows:
        c, v = r["cce"], r["vmi"]
        def d2(a, b):
            if a is None or b is None: return "—"
            x = b - a; return f"{x:+d}" if x != 0 else "0"
        w(f"| {r['case_id']} | `{r['vmi_kernel']}` | "
          f"{c['ex_arith']} | {v['ex_arith']} | {d2(c['ex_arith'],v['ex_arith'])} | "
          f"{c['ex_cast']} | {v['ex_cast']} | {d2(c['ex_cast'],v['ex_cast'])} | "
          f"{c['ex_broadcast']} | {v['ex_broadcast']} | {d2(c['ex_broadcast'],v['ex_broadcast'])} | "
          f"{c['ex_pred_setup']} | {v['ex_pred_setup']} | {d2(c['ex_pred_setup'],v['ex_pred_setup'])} | "
          f"{c['ex_interleave']} | {v['ex_interleave']} | {d2(c['ex_interleave'],v['ex_interleave'])} | "
          f"{c['ex_select_cmp']} | {v['ex_select_cmp']} | {d2(c['ex_select_cmp'],v['ex_select_cmp'])} | "
          f"{c['ex_reduce']} | {v['ex_reduce']} | {d2(c['ex_reduce'],v['ex_reduce'])} | "
          f"{na(c['mte2_wait'])} | {na(v['mte2_wait'])} | {d2(c['mte2_wait'],v['mte2_wait'])} |")
    w()
    w("**Reading guide:** `cast Δ>0` ⇒ VMI emits more casts (multi-stage cast workaround). `pred_setup Δ<0` ⇒ CCE emits more ")
    w("predicate setup (PLT latency). `MTE2_wait Δ<0` ⇒ CCE waits longer on GM→UB transfer (memory-bound).")
    w()

    # §1d — consolidated dual-issue + stall + IPC detail (merges old §3+§4+§5 unique columns)
    w(f"### 1d. Pipeline detail — dual-issue, stalls, IPC verdict ({len(matched_rows)} matched pairs)")
    w()
    w("Consolidates dual-issue width, dependency stalls, and IPC verdict. `RVEC dual` = ticks with >1 RVEC instr (EX+EX/LD+EX). ")
    w("`max/cycle` = peak issue width. `ex_stalls` = EX-only stalls (≥4c gap). `max_stall` = longest RVEC gap. `verdict` = EX-IPC comparison.")
    w()
    w("| CCE kernel | VMI kernel | CCE RVEC dual | VMI RVEC dual | CCE max/cyc | VMI max/cyc | CCE ex_stalls | VMI ex_stalls | CCE max_stall | VMI max_stall | CCE top stall | VMI top stall | CCE EX-IPC | VMI EX-IPC | ratio | verdict |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    seen = set()
    for r in matched_rows:
        if r["kernel"] in seen: continue
        seen.add(r["kernel"])
        c, v = r["cce"], r["vmi"]
        ratio = (v['ex_ipc']/c['ex_ipc']) if c['ex_ipc'] and v['ex_ipc'] else None
        verdict = "—"
        if c['ex_ipc'] and v['ex_ipc']:
            if v['ex_ipc'] > c['ex_ipc'] * 1.15: verdict = "VMI hotter"
            elif c['ex_ipc'] > v['ex_ipc'] * 1.15: verdict = "CCE hotter"
            else: verdict = "similar"
        if c['ipc'] and v['ipc'] and c['ipc'] < v['ipc'] * 0.7 and verdict == "similar":
            verdict = "CCE IPC low"
        w(f"| `{r['kernel']}` | `{r['vmi_kernel']}` | {c['rvec_dual']} | {v['rvec_dual']} | {c['max_issue']} | {v['max_issue']} | "
          f"{c['ex_stalls']} | {v['ex_stalls']} | {c['max_stall']} | {v['max_stall']} | {c['top_stall'] or '—'} | {v['top_stall'] or '—'} | "
          f"{na(c['ex_ipc'])} | {na(v['ex_ipc'])} | {na(ratio)} | {verdict} |")
    w()
    w("**Diagnostic:** `verdict=CCE hotter` + high `max_stall` ⇒ CCE has long dependency chains (investigate `top stall`). ")
    w("`verdict=VMI hotter` + low `RVEC dual` on CCE ⇒ CCE can't dual-issue (sequential PSET→compute chains).")
    w()

    # §2 (was §7) — outliers + long-latency instruction inventory
    w("## 2. Notable outliers & long-latency instruction inventory")
    w()
    w("### 2a. Outliers (CCE side, sorted by vf_real / EX count)")
    w()
    w("| CCE kernel | EX | SU | LD | ST | vf_real | IPC | EX-IPC | note |")
    w("|---|---|---|---|---|---|---|---|---|")
    cce_outliers = sorted(rows_active, key=lambda r: -(r["cce"]["vf_real"] or 0))[:6]
    for r in cce_outliers:
        c = r["cce"]
        note = ""
        if c["vf_real"] and c["vf_real"] > 200: note = "very high latency"
        elif (c["ex"] or 0) > 50: note = "EX-heavy"
        elif c["ipc"] is not None and c["ipc"] < 0.05: note = "IPC very low (prologue/MTE2 bound)"
        elif c["ex_ipc"] is not None and c["ex_ipc"] < 0.15: note = "EX-IPC very low (stall-bound)"
        w(f"| `{r['kernel']}` | {c['ex']} | {c['su']} | {c['ld']} | {c['st']} | {c['vf_real']} | {na(c['ipc'])} | {na(c['ex_ipc'])} | {note} |")
    w()
    w("### 2b. Long-latency instruction inventory (which opcodes stall most, all cases)")
    w()
    w("Aggregated `to_name` of all RVEC stalls across CCE + VMI — the instructions that wait longest on a dependency.")
    w()
    from collections import Counter as _C
    targets = _C()
    for src in (load(CCE_JSON), load(VMI_JSON)):
        for rec in src:
            for unit, frm, to, gap in rec.get("long_stalls", []):
                targets[(to, unit)] += 1
    w("| instruction | unit | stall occurrences |")
    w("|---|---|---|")
    for (to, unit), cnt in targets.most_common(15):
        w(f"| `{to}` | {unit} | {cnt} |")
    w()
    with open(OUT_MD, "w") as f:
        f.write("\n".join(L) + "\n")
    print(f"wrote {OUT_MD}")
    print(f"wrote {OUT_JSON}")
    print(f"rows: {len(rows)} ({len(matched)} matched pairs)")

if __name__ == "__main__":
    main()
