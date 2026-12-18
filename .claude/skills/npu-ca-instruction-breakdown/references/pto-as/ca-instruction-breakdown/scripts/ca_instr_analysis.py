#!/usr/bin/env python3
"""
ca_instr_analysis.py — Enhanced CA-model instruction analysis.

Parses core0.veccore0.instr_log.dump and extracts, PER CASE:
  1. Full instruction list (name -> count, by unit)
  2. Category breakdown (compute/load/store/predicate/dma/scalar/flowctrl + subcats)
  3. Dual-issue stats (instrs sharing a tick; pairs/triples; per-unit combos)
  4. Latency analysis (tick gaps between consecutive same-unit instrs; long stalls)
  5. IPC metrics (overall IPC, EX IPC, issue efficiency)

Focus is the VF (Vector Function) section — between PUSH_PB and the VF summary —
where EX/SU/predicate/LD/ST live. SCALAR prologue + MTE2 DMA are captured too.

Usage:
    python3 scripts/ca_instr_analysis.py --log-root logs/run_cce_part1_logs \
        --log-root logs/run_cce_part2_logs --json docs/cce_ca_instr_analysis.json
    python3 scripts/ca_instr_analysis.py --log-root logs/run_vmi_logs \
        --json docs/vmi_ca_instr_analysis.json
"""
import os, re, json, argparse
from collections import OrderedDict, defaultdict, Counter

ROOT = os.environ.get("PTO_VMI_REPO", os.path.expanduser("~/pto-vmi"))

# line: [info] [tick] (PC: 0x...) UNIT: (Binary: 0x...) (ID: N) INSTR ...
LINE_RE = re.compile(
    r'^\[info\]\s+\[(\d+)\]\s+\(PC:\s+0x[0-9a-fA-F]+\)\s+([A-Z][A-Z0-9]*)\s*:\s+'
    r'\(Binary:\s+0x[0-9a-fA-F]+\s*\)\s+\(ID:\s+(\d+)\)\s+(\S+)'
)
VF_REAL_RE = re.compile(r'vf_real_execute_time:\s*(\d+)')
VF_EXEC_RE  = re.compile(r'vf_execute_time:\s*(\d+)')
VF_INSTR_RE = re.compile(r'instr_num:\s*0x([0-9a-fA-F]+)')

RVEC_UNITS = {"RVECEX", "RVECSU", "RVECLD", "RVECST"}

# --------------------------------------------------------------------------
# UB traffic byte widths — from npu_skills/architecture/isa-reference.md
# ("Distribution Mode Summary") and the SIMT LDS/STS table in
# .cursor/skills/simt-inline-asm/SKILL.md. Vector VL = 256 B; SIMT warp = 32 thr.
# --------------------------------------------------------------------------
DIST_BYTES = {
    "NORM": 256, "NORAML": 256, "NORM_B8": 256, "NORM_B16": 256, "NORM_B32": 256,
    "DINTLV_B16": 512, "DINTLV_B32": 512,
    "E2B_B32": 64, "E2B_B16": 128,
    "BRC_B32": 4,
    "PK4_B32": 16, "PK_B32": 128,
}
DIST_RE = re.compile(r'dist:\s*([A-Za-z0-9_]+)')
# SIMT LDS `[type:N]` / STS `[btype:N]` -> bytes per instruction.
# Empirically calibrated against the SIMD twin's DIST_BYTES (exact, from
# isa-reference.md) as ground truth on the elementwise cast kernels:
#   LDS type:1 (int8)=32 B (1x32-lane); type:4 (bf16/f16)=128 B, type:5 (f32)=256 B
#   (16/32-bit do 2x32-lane vectorized accesses). type:2 (coalesced bf16) = 2 B/lane = 64 B/instr.
#   execMask is always ffffffff in these kernels, so per-instr widths are exact.
# NOTE: the exact SIMT LSU width is set by more than [type:]; these are calibrated
# averages and may be off for non-elementwise access patterns.
SIMT_LDS_TYPE_BYTES = {1: 32, 4: 128, 5: 256, 2: 64, 0: 64, 3: 128}
SIMT_STS_BTYPE_BYTES = {2: 128, 3: 256, 0: 64, 1: 64, 4: 512}
LDS_TYPE_RE = re.compile(r'\[type:(\d+)\]')
STS_BTYPE_RE = re.compile(r'\[btype:(\d+)\]')
# MTE2/MTE3 GM<->UB DMA: MOV_SRC_TO_DST(_ALIGNv2) carries the transfer byte count
# in the LOW 16 bits of the XT descriptor register (empirically validated on the
# Bf16ToF32/Amax/Fp32ToFp16/S8ToS32 cast kernels: XT low bits == total bytes).
MTE_SRC_RE = re.compile(r'Src:(\w+)')
MTE_DST_RE = re.compile(r'Dst:(\w+)')
MTE_XT_RE = re.compile(r'XT:X\d+=0x([0-9a-fA-F]+)')
# Camodel clock: Ascend950pr_9599_model.toml core_period = 200 ps → 5 GHz.
# GB/s = bytes_per_cycle × CLOCK_GHZ.
CLOCK_GHZ = 5.0
# MTE3 teardown store (UB → GM) is issued by the host and NOT logged in
# core0.veccore0.instr_log.dump, so mte_dma_bytes sees no XT line for it.
# Fallback estimate for the undercount: mte3_busy × 128 / 5.5 (calibrated 5.3–6.4).
MTE3_WRITE_FALLBACK = 128 / 5.5


def ub_bytes(name, unit, line):
    """Return (read_bytes, write_bytes) moved through UB by one executed instr.

    read_bytes  = data pulled OUT of UB (loads: vector RV_VLD / SIMT_LDS)
    write_bytes = data pushed INTO UB (stores: vector RV_VST / SIMT_STS)
    """
    n = name.upper()
    if unit == "RVECLD":
        if n.startswith("SIMT_LDS"):
            m = LDS_TYPE_RE.search(line)
            return (SIMT_LDS_TYPE_BYTES.get(int(m.group(1)) if m else 2, 64), 0)
        m = DIST_RE.search(line)
        return (DIST_BYTES.get(m.group(1).upper() if m else "", 256), 0)
    if unit == "RVECST":
        if n.startswith("SIMT_STS"):
            m = STS_BTYPE_RE.search(line)
            return (0, SIMT_STS_BTYPE_BYTES.get(int(m.group(1)) if m else 2, 128))
        m = DIST_RE.search(line)
        return (0, DIST_BYTES.get(m.group(1).upper() if m else "", 256))
    return (0, 0)


def mte_dma_bytes(name, unit, line):
    """Return (read_bytes, write_bytes) for an MTE DMA move (GM<->UB).

    read  = GM/OUT -> UB (MTE2 input load)
    write = UB -> GM/OUT (MTE3 output store)
    """
    if "MOV_SRC_TO_DST" not in name:
        return (0, 0)
    xt = MTE_XT_RE.search(line)
    if not xt:
        return (0, 0)
    nbytes = int(xt.group(1), 16) & 0xFFFF  # low 16 bits = transfer bytes (empirical)
    sm = MTE_SRC_RE.search(line); dm = MTE_DST_RE.search(line)
    src = sm.group(1).upper() if sm else ""
    dst = dm.group(1).upper() if dm else ""
    if dst == "UB" and src != "UB":
        return (nbytes, 0)
    if src == "UB" and dst != "UB":
        return (0, nbytes)
    return (0, 0)

# --------------------------------------------------------------------------
# Instruction categorization (by name)
# --------------------------------------------------------------------------
def categorize(name, unit):
    """Return (category, subcategory) for an instruction."""
    n = name.upper()
    if unit == "PUSHQ":
        if "PUSH_PB" in n: return ("predicate", "push_pb")
        if n.startswith("VF"): return ("vf_summary", "summary")
        return ("predicate", "other_pushq")
    if unit == "MTE2": return ("dma", "mte2")
    if unit == "FLOWCTRL":
        if "FLAG" in n: return ("membar", "flag_sync")
        if "DCCI" in n or "CACHE" in n: return ("membar", "cache_flush")
        return ("flowctrl", "ctrl")
    if unit == "SCALAR": return ("scalar", "addr_loop")
    if unit in RVEC_UNITS:
        if unit == "RVECLD": return ("vec_load", "vld")
        if unit == "RVECST": return ("vec_store", "vst" if n != "RV_SEND" else "send")
        if unit == "RVECSU": return ("store_desc", "su" if n != "RV_SEND" else "send")
        # RVECEX — vector compute, subcategorize
        # SIMT per-thread instructions: separate EX compute (float F-ops) from
        # control/address (integer I-ops + LEA/SHFI/MOV/S2R/ISETP state ops).
        if n.startswith("SIMT_F"):
            if n.startswith(("SIMT_FCVT", "SIMT_F2F", "SIMT_F2I")): return ("vec_compute", "cast")
            if n.startswith(("SIMT_FSEL", "SIMT_FCMP")): return ("vec_compute", "select_cmp")
            return ("vec_compute", "arith")
        if n.startswith("SIMT_"):
            return ("control", "addr")
        if n in ("FCVT", "F2F", "F2I", "I2F"): return ("vec_compute", "cast")
        if n in ("IMAD", "IMAD_X", "LEA", "MAD"): return ("control", "addr")
        if n.startswith("RV_VCVT"): return ("vec_compute", "cast")
        if n.startswith(("RV_VCMAX", "RV_VCMIN", "RV_VRSUM", "RV_VRMAX", "RV_VRMIN")): return ("vec_compute", "reduce")
        if n.startswith(("RV_VBR", "RV_VDUP", "RV_VDUPS", "RV_VBCAST")): return ("vec_compute", "broadcast")
        if n.startswith(("RV_VAND", "RV_VOR", "RV_VXOR", "RV_VNOT")): return ("vec_compute", "logical")
        if n.startswith(("RV_VSHL", "RV_VSHR", "RV_VROL", "RV_VROR")): return ("vec_compute", "shift")
        if n.startswith(("RV_VMUL", "RV_VADD", "RV_VSUB", "RV_VDIV", "RV_VABS", "RV_VMAX", "RV_VMIN", "RV_VMLS", "RV_VMLA")): return ("vec_compute", "arith")
        if n.startswith(("RV_VSEL", "RV_VCMP", "RV_VCMV")): return ("vec_compute", "select_cmp")
        if n.startswith(("RV_PSET", "RV_PLT", "RV_PTRUE", "RV_PFALSE", "RV_PBR")): return ("vec_compute", "predicate_setup")
        if n.startswith(("RV_VDINTLV", "RV_VINTLV", "RV_VDEINTLV")): return ("vec_compute", "interleave")
        if n == "RV_SEND": return ("vec_compute", "send")
        return ("vec_compute", "other_ex")
    return ("other", "unknown")

# --------------------------------------------------------------------------
def parse_dump(path):
    """Parse one instr_log.dump. Return rich per-case analysis dict."""
    # Pass 1: collect all instruction records (tick, unit, id, name) in order,
    # dedup by ID (the RV_SEND line is logged once per consuming unit — same ID).
    # Also find VF section bounds (PUSH_PB start, VF summary end) and summary nums.
    records = []           # (tick, unit, id, name, category, subcat)
    seen_id_ticks = set()  # dedup by (id, tick) — removes RV_SEND-per-unit log dups
    vf_real = vf_exec = instr_num = None
    vf_start_tick = None   # PUSH_PB tick
    vf_end_tick = None     # VF summary tick
    raw_unit_counts = Counter()
    ub_read_bytes = 0
    ub_write_bytes = 0
    ub_dma_read = 0
    ub_dma_write = 0

    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = LINE_RE.match(line)
            if not m:
                continue
            tick = int(m.group(1)); unit = m.group(2); id_ = m.group(3); name = m.group(4)
            # VF summary line: name=="VF", carries vf_real/vf_exec/instr_num in the rest
            if name == "VF" or "vf_real_execute_time" in line:
                mv = VF_REAL_RE.search(line)
                if mv: vf_real = int(mv.group(1))
                me = VF_EXEC_RE.search(line)
                if me: vf_exec = int(me.group(1))
                mi = VF_INSTR_RE.search(line)
                if mi: instr_num = int(mi.group(1), 16)
                vf_end_tick = tick
            key = (id_, tick)
            if key in seen_id_ticks:
                continue  # dedup exact-duplicate log line (RV_SEND per consuming unit)
            seen_id_ticks.add(key)
            cat, subcat = categorize(name, unit)
            records.append((tick, unit, id_, name, cat, subcat))
            raw_unit_counts[unit] += 1
            rb, wb = ub_bytes(name, unit, line)
            ub_read_bytes += rb
            ub_write_bytes += wb
            dr, dw = mte_dma_bytes(name, unit, line)
            ub_dma_read += dr
            ub_dma_write += dw
            if cat == "predicate" and subcat == "push_pb" and vf_start_tick is None:
                vf_start_tick = tick

    if not records:
        return None

    # VF-section records (between PUSH_PB and VF summary); fallback: all RVEC+PUSHQ
    vf_recs = [r for r in records if vf_start_tick is not None and r[0] >= vf_start_tick
               and (vf_end_tick is None or r[0] <= vf_end_tick)]
    if not vf_recs:
        vf_recs = [r for r in records if r[1] in RVEC_UNITS or r[1] == "PUSHQ"]

    # ---- 1. Full instruction list (name -> count, by unit) — VF section ----
    instr_counts = defaultdict(lambda: defaultdict(int))  # unit -> name -> count
    for tick, unit, id_, name, cat, subcat in vf_recs:
        instr_counts[unit][name] += 1

    # ---- 2. Category breakdown (VF section) ----
    cat_counts = defaultdict(int)
    subcat_counts = defaultdict(int)
    for tick, unit, id_, name, cat, subcat in vf_recs:
        cat_counts[cat] += 1
        subcat_counts[subcat] += 1

    # ---- 3. Dual-issue: ticks with >1 unique-ID instruction (VF section) ----
    by_tick = defaultdict(list)
    for tick, unit, id_, name, cat, subcat in vf_recs:
        by_tick[tick].append((unit, name, cat))
    dual_ticks = {t: v for t, v in by_tick.items() if len(v) > 1}
    dual_issue_count = len(dual_ticks)
    dual_instr_count = sum(len(v) for v in dual_ticks.values())
    # unit-combo breakdown (e.g. "RVECEX+RVECEX", "RVECLD+RVECEX+RVECEX")
    combo_counts = Counter()
    for t, v in dual_ticks.items():
        units = sorted(set(u for u, _, _ in v))
        combo_counts["+".join(units)] += 1

    # ---- 4. Latency: tick gaps between consecutive same-unit instrs (VF RVEC only) ----
    per_unit_ticks = defaultdict(list)  # unit -> [tick, ...]
    for tick, unit, id_, name, cat, subcat in vf_recs:
        if unit in RVEC_UNITS:
            per_unit_ticks[unit].append((tick, name))
    latency = {}
    long_stalls = []          # all RVEC units: (unit, from_name, to_name, gap)
    ex_long_stalls = []       # RVECEX only (for EX-IPC diagnosis)
    LONG_STALL_THRESH = {"RVECEX": 4, "RVECLD": 8, "RVECST": 8, "RVECSU": 8}
    for unit, seq in per_unit_ticks.items():
        gaps = []
        for i in range(1, len(seq)):
            gap = seq[i][0] - seq[i-1][0]
            gaps.append(gap)
            if gap >= LONG_STALL_THRESH.get(unit, 8):
                stall = (unit, seq[i-1][1], seq[i][1], gap)
                long_stalls.append(stall)
                if unit == "RVECEX":
                    ex_long_stalls.append(stall)
        latency[unit] = {
            "count": len(seq),
            "gaps": gaps,
            "max_gap": max(gaps) if gaps else 0,
            "avg_gap": round(sum(gaps)/len(gaps), 2) if gaps else 0,
            "span": (seq[-1][0] - seq[0][0]) if len(seq) > 1 else 0,
        }

    # ---- 5. IPC metrics ----
    # vf_compute_span = last RVEC tick - first RVEC tick
    rvec_ticks = [r[0] for r in vf_recs if r[1] in RVEC_UNITS]
    first_rvec_tick = min(rvec_ticks) if rvec_ticks else None
    last_rvec_tick = max(rvec_ticks) if rvec_ticks else None
    vf_compute_span = (last_rvec_tick - first_rvec_tick) if rvec_ticks else 0
    # MTE2 wait = last WAIT_FLAG before first RVEC -> first RVEC (VEC stalled on GM->UB data)
    last_wait_before_rvec = None
    for tick, unit, id_, name, cat, subcat in records:
        if first_rvec_tick is not None and tick >= first_rvec_tick:
            break
        if "WAIT_FLAG" in name:
            last_wait_before_rvec = tick
    mte2_wait = (first_rvec_tick - last_wait_before_rvec) if (last_wait_before_rvec and first_rvec_tick) else None
    # EX-specific span
    ex_ticks = [r[0] for r in vf_recs if r[1] == "RVECEX"]
    ex_span = (max(ex_ticks) - min(ex_ticks)) if len(ex_ticks) > 1 else 0
    ex_count = cat_counts.get("vec_compute", 0)  # all RVECEX
    # Total DYNAMIC executed RVEC instructions in the VF section (EX+SU+LD+ST).
    # At real shapes this scales with row count (~n_iters), unlike instr_num (the
    # static opcode count from the VF summary line, ~9). Used for the true IPC.
    total_rvec_executed = sum(cat_counts.get(c, 0) for c in ("vec_compute", "store_desc", "vec_load", "vec_store"))
    # Real IPC = executed RVEC instrs / VF compute span — matches performance_analysis_0804.md
    # IPC column (e.g. BrcAddKernel: 389/155 = 2.51). The old formula (instr_num/vf_real)
    # was launch-bound and ~10-30x too low at Rows=128 because instr_num is static.
    # Falls back to /vf_real if VFcomp unavailable.
    if vf_compute_span:
        overall_ipc = round(total_rvec_executed / vf_compute_span, 3)
    elif vf_real:
        overall_ipc = round(total_rvec_executed / vf_real, 3)
    else:
        overall_ipc = None
    ex_ipc = round(ex_count / ex_span, 3) if ex_span else None
    # issue efficiency = EX issued / compute span cycles (1.0 = 1 EX/cycle)
    ex_issue_eff = round(ex_count / vf_compute_span, 3) if vf_compute_span else None

    return {
        "dump": os.path.relpath(path, ROOT),
        "total_records": len(records),
        "vf_records": len(vf_recs),
        "raw_unit_counts": dict(raw_unit_counts),
        "ub_lsu": {
            "read_bytes": ub_read_bytes,
            "write_bytes": ub_write_bytes,
            "total_bytes": ub_read_bytes + ub_write_bytes,
        },
        "ub_dma": {
            "read_bytes": ub_dma_read,
            "write_bytes": ub_dma_write,
            "total_bytes": ub_dma_read + ub_dma_write,
        },
        "instr_counts": {u: dict(sorted(d.items(), key=lambda x: (-x[1], x[0])))
                         for u, d in instr_counts.items()},
        "category_counts": dict(sorted(cat_counts.items(), key=lambda x: -x[1])),
        "subcategory_counts": dict(sorted(subcat_counts.items(), key=lambda x: -x[1])),
        "dual_issue": {
            "dual_ticks": dual_issue_count,
            "dual_instr_count": dual_instr_count,
            "combo_counts": dict(sorted(combo_counts.items(), key=lambda x: -x[1])),
            "max_per_tick": max((len(v) for v in dual_ticks.values()), default=0),
        },
        "latency": {u: v for u, v in latency.items()},
        "long_stalls": long_stalls[:20],         # all RVEC stalls
        "ex_long_stalls": ex_long_stalls[:20],   # RVECEX stalls only
        "stall_targets": dict(sorted(Counter(s[2] for s in long_stalls).items(), key=lambda x: -x[1])[:10]),
        "timing": {
            "vf_real_execute_time": vf_real,
            "vf_execute_time": vf_exec,
            "vf_instr_num": instr_num,
            "vf_compute_span": vf_compute_span,
            "mte2_wait": mte2_wait,
            "first_rvec_tick": first_rvec_tick,
            "last_rvec_tick": last_rvec_tick,
            "total_instr_lines": len(records),
            "ex_span": ex_span,
            "ex_count": ex_count,
            "total_rvec_executed": total_rvec_executed,
            "overall_ipc": overall_ipc,
            "ex_ipc": ex_ipc,
            "ex_issue_efficiency": ex_issue_eff,
        },
    }

# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Enhanced CA instruction analysis.")
    ap.add_argument("--log-root", action="append", default=None)
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--markdown", dest="md_out", default=None,
                    help="Write per-case raw instruction table to this markdown file")
    args = ap.parse_args()
    roots = args.log_root if args.log_root else [
        os.path.join(ROOT, "logs", "run_cce_part1_logs"),
        os.path.join(ROOT, "logs", "run_cce_part2_logs"),
    ]
    results = []
    for root in roots:
        root = os.path.abspath(root)
        if not os.path.isdir(root): continue
        for case_dir in sorted(os.listdir(root)):
            cp = os.path.join(root, case_dir)
            if not os.path.isdir(cp): continue
            dump = os.path.join(cp, "core0.veccore0.instr_log.dump")
            status_file = os.path.join(cp, "status")
            # Parse status: "FAIL:139" → "FAIL", "PASS" → "PASS"
            status = "UNKNOWN"
            if os.path.isfile(status_file):
                raw = open(status_file).read().strip()
                status = raw.split(":")[0].split(";")[0] if raw else "FAIL"
            # Build stub record for failed/empty cases (no dump or empty dump)
            dump_exists = os.path.isfile(dump)
            dump_empty = dump_exists and os.path.getsize(dump) == 0
            if not dump_exists or dump_empty:
                if status != "PASS":
                    kernel = case_dir.split(".", 1)[0] if "." in case_dir else case_dir
                    spec = case_dir.split(".", 1)[1] if "." in case_dir else ""
                    results.append({"case_id": case_dir, "kernel": kernel, "case_spec": spec,
                                    "log_root": os.path.basename(root), "status": status,
                                    "raw_unit_counts": {}, "timing": {}, "instr_counts": {},
                                    "category_counts": {}, "subcategory_counts": {},
                                    "dual_issue": {"dual_ticks":0,"dual_instr_count":0,"combo_counts":{},"max_per_tick":0},
                                    "latency": {}, "long_stalls": [], "ex_long_stalls": [],
                                    "stall_targets": {}, "total_records": 0, "vf_records": 0})
                continue
            r = parse_dump(dump)
            if r is None:
                # parse_dump returned None (corrupted/unparseable dump) — record stub if FAIL
                if status != "PASS":
                    kernel = case_dir.split(".", 1)[0] if "." in case_dir else case_dir
                    spec = case_dir.split(".", 1)[1] if "." in case_dir else ""
                    results.append({"case_id": case_dir, "kernel": kernel, "case_spec": spec,
                                    "log_root": os.path.basename(root), "status": status,
                                    "raw_unit_counts": {}, "timing": {}, "instr_counts": {},
                                    "category_counts": {}, "subcategory_counts": {},
                                    "dual_issue": {"dual_ticks":0,"dual_instr_count":0,"combo_counts":{},"max_per_tick":0},
                                    "latency": {}, "long_stalls": [], "ex_long_stalls": [],
                                    "stall_targets": {}, "total_records": 0, "vf_records": 0})
                continue
            kernel = case_dir.split(".", 1)[0] if "." in case_dir else case_dir
            spec = case_dir.split(".", 1)[1] if "." in case_dir else ""
            r.update({"case_id": case_dir, "kernel": kernel, "case_spec": spec,
                      "log_root": os.path.basename(root), "status": status})
            results.append(r)

    # stdout summary
    print(f"# Enhanced CA analysis: {len(results)} cases")
    print(f"{'case_id':50s} {'EX':>4s} {'LD':>4s} {'ST':>4s} {'SU':>4s} {'pred':>4s} "
          f"{'dual':>5s} {'stalls':>6s} {'IPC':>5s} {'EXIPC':>5s} {'EFF':>5s} {'vfreal':>6s}")
    for r in results:
        c = r["raw_unit_counts"]
        t = r.get("timing", {}) or {}
        print(f"{r['case_id']:50s} {c.get('RVECEX',0):4d} {c.get('RVECLD',0):4d} "
              f"{c.get('RVECST',0):4d} {c.get('RVECSU',0):4d} "
              f"{r['category_counts'].get('predicate',0):4d} "
              f"{r['dual_issue']['dual_ticks']:5d} {len(r['long_stalls']):6d} "
              f"{str(t.get('overall_ipc') or '-'):>5s} {str(t.get('ex_ipc') or '-'):>5s} "
              f"{str(t.get('ex_issue_efficiency') or '-'):>5s} {str(t.get('vf_real_execute_time') or '-'):>6s}")

    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(results, f, indent=2)
        print(f"\nwrote JSON: {args.json_out}")
    if args.md_out:
        write_md(results, args.md_out)
        print(f"wrote MD: {args.md_out}")


def write_md(results, path):
    L=[]
    def w(s=""): L.append(s)
    w("# CA Instruction Analysis (per-case raw)")
    w()
    w("Executed-instruction counts per unit from the CA simulator `instr_log.dump`.")
    w("`RV_SEND` lines (logged once per consuming unit) are deduped by (ID, tick).")
    w()
    w(f"{len(results)} cases parsed.")
    w()
    w("| case_id | EX | SU | LD | ST | pred | SCALAR | MTE2 | FLOWCTRL | dual | stalls | IPC | EX-IPC | vf_real | VFcomp | instr_num |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in results:
        u=r["raw_unit_counts"]; cc=r["category_counts"]; di=r["dual_issue"]; t=r["timing"]
        w(f"| {r['case_id']} | {u.get('RVECEX',0)} | {u.get('RVECSU',0)} | {u.get('RVECLD',0)} | "
          f"{u.get('RVECST',0)} | {cc.get('predicate',0)} | {u.get('SCALAR',0)} | {u.get('MTE2',0)} | "
          f"{u.get('FLOWCTRL',0)} | {di['dual_ticks']} | {len(r['long_stalls'])} | "
          f"{t['overall_ipc']} | {t['ex_ipc']} | {t['vf_real_execute_time']} | {t['vf_compute_span']} | {t['vf_instr_num']} |")
    w()
    with open(path,"w") as f: f.write("\n".join(L)+"\n")

if __name__ == "__main__":
    main()
