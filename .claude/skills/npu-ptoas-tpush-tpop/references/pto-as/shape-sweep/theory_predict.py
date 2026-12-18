#!/usr/bin/env python3
"""
VF theory-cycle estimator for the Ascend A5 vector unit.

Implements the analytical model from Omar's `vf_perf_estimation.md`
(npu_skills sibling: pto-vmi/docs/vf_perf_estimation.md), Section 4:

    total_vf = VF_overhead + loop_count * per_iter_cycle
    VF_overhead = 44 + max_instruction_latency_in_loop
    loop_count  = ceil(Cols / VF_LEN) * Rows        # VF_LEN = 64 fp32 / 128 fp16,bf16 / 256 int8
    per_iter    = max(load_cycles, store_cycles, compute_cycles) + loop_overhead(5)
      load_cycles    = ceil(normal_loads / 2) + special_loads      # DINTLV/BRC/UNPK = 1/cyc
      store_cycles   = num_stores                                 # 1/cyc (vstui accum no UB bw)
      compute_cycles = max(ceil(non_slide_ex / 2), num_slide, ceil(lnexp * thpt / 2))
                      # SLIDE is EXQ0-only (no dual-issue); LNEXP thpt=4 fp32 / 8 fp16

This is the VF (vector-function) compute cost only. The simulator metric
`vf_ticks` (= PUSHQ vf_execute_time) additionally includes MTE2_wait and a ~2-cycle
overhead:  vf_ticks ~= MTE2_wait + VF_compute_span + 2  (SKILL.md, Step 1).
For tiny kernels MTE2_wait ~= 0, so vf_ticks ~= VF_compute_span.

Usage:
    python3 theory_predict.py --mix VLD:1,VCVT_F2F:1,VSTI:1 --dtype fp32 --rows 1 --cols 64
    python3 theory_predict.py --json   # validate against measured CCE logs (built-in cases)
"""
import argparse, json, math, sys

# ---- A5 latency/throughput table (Omar §3.1, NPU_ARCH 3101) ----
# (sub_unit, throughput, latency, dual_issue, special_load?)
INSTR = {
    # ADD family (EXQ0<->EXQ1, dual)
    "VADD": ("ADD", 1, 6, True), "VSUB": ("ADD", 1, 6, True), "VMAX": ("ADD", 1, 6, True),
    "VMIN": ("ADD", 1, 6, True), "VABS": ("ADD", 1, 6, True), "VNEG": ("ADD", 1, 6, True),
    "VAND": ("ADD", 1, 5, True), "VOR": ("ADD", 1, 5, True), "VXOR": ("ADD", 1, 5, True),
    "VSHL": ("ADD", 1, 6, True), "VSHR": ("ADD", 1, 6, True), "VCMP": ("ADD", 1, 6, True),
    "VSEL": ("ADD", 1, 6, True), "VCVT": ("ADD", 1, 6, True), "VCVT_F2F": ("ADD", 1, 6, True),
    "VCVT_F2I": ("ADD", 1, 6, True), "VCVT_I2I": ("ADD", 1, 6, True),
    "VADDS": ("ADD", 1, 6, True), "VMAXS": ("ADD", 1, 6, True),
    # MUL family
    "VMUL": ("MUL", 1, 7, True), "VMADD": ("MUL", 1, 7, True), "VMLA": ("MUL", 1, 7, True),
    "VMULS": ("MUL", 1, 7, True), "VMULSCVT": ("MUL", 1, 7, True),
    # MOV family
    "VMOV": ("MOV", 1, 5, True), "VDUP": ("MOV", 1, 5, True), "VDUPS": ("MOV", 1, 5, True),
    "VBR": ("MOV", 1, 5, True), "VCI": ("MOV", 1, 5, True),
    # LNEXP (transcendentals) thpt=4 fp32 / 8 fp16
    "VEXP": ("LNEXP", 4, 13, True), "VDIV": ("LNEXP", 4, 16, True), "VLN": ("LNEXP", 4, 17, True),
    "VRECIP": ("LNEXP", 4, 16, True), "VSQRT": ("LNEXP", 4, 16, True), "VRSQRT": ("LNEXP", 4, 16, True),
    "VEXPDIF": ("LNEXP", 4, 16, True),
    # SLIDE (EXQ0 only, NO dual-issue) thpt~1
    "VCADD": ("SLIDE", 1, 21, False), "VCGMAX": ("SLIDE", 1, 15, False),
    "VCMAX": ("SLIDE", 1, 15, False), "VCMIN": ("SLIDE", 1, 15, False),
    "VINTLV": ("SLIDE", 1, 10, False), "VDINTLV": ("SLIDE", 1, 10, False),
    "VPACK": ("SLIDE", 1, 10, False), "VSQZ": ("SLIDE", 1, 15, False), "VUSQZ": ("SLIDE", 1, 15, False),
    # LSU loads  (NORM=2/cyc; DINTLV/BRC/UNPK=1/cyc -> special)
    "VLD": ("LSU_LD", 2, 10, False), "VLDS": ("LSU_LD", 2, 10, False),
    "VLDI": ("LSU_LD", 2, 10, False),
    "VLDDINTLV": ("LSU_LD", 1, 10, False, True),  # special load
    # LSU stores (1/cyc)
    "VST": ("LSU_ST", 1, 9, False), "VSTS": ("LSU_ST", 1, 9, False), "VSTI": ("LSU_ST", 1, 9, False),
    "VSTUI": ("LSU_ST", 0, 9, False),  # accumulative write, no UB bw
    "VSSTB": ("LSU_ST", 1, 9, False), "VSTAS": ("LSU_ST", 1, 9, False),
    # SFU (independent)
    "VNCHWCONV": ("SFU", 16, 21, False), "VBS32": ("SFU", 16, 18, False), "VMS4": ("SFU", 8, 10, False),
}
# instructions that are NOT real EX compute (predicates/scalar/send) - excluded from compute count
NON_EX = {"PLT", "PSET", "POR", "PXOR", "PAND", "SMOVI", "SMOVK", "SMOV", "SADDI", "SADD",
          "SEND", "VLOOPV2", "VLOOP"}

VF_LEN = {"fp32": 64, "fp16": 128, "bf16": 128, "int8": 256, "int16": 128, "int32": 64,
          "uint8": 256, "uint32": 64}

# dtype tag -> VL key (load lane determines VL)
DTYPE_VLKEY = {"float":"fp32","half":"fp16","bf16":"bf16","uint32":"uint32",
               "uint8":"uint8","int8":"int8","int16":"int16","int32":"int32",
               "u8":"uint8","u32":"uint32"}

# ---- Shape grid (holistic coverage rules) ----
def grid(dtype_tag):
    """Return (vl, cols_list, rows_list) satisfying the 4 shape rules."""
    vl = VF_LEN.get(DTYPE_VLKEY.get(dtype_tag, "fp32"), 64)
    return vl, [vl//2, vl, 2*vl, 4*vl], [8, 16]

def loop_count(rows, cols, vl):
    """loop_count = ceil(cols/VL) * rows (Omar model)."""
    return max(1, math.ceil(cols / vl)) * rows

def regime(rows, cols, vl):
    """Classify shape: R1 (cols<VL), R2 (cols=VL), R3 (cols>VL)."""
    return "R1" if cols < vl else ("R2" if cols == vl else "R3")

def classify(instr_name):
    """Return (sub_unit, thpt, lat, dual, special_load) for a raw RVEC instr name."""
    n = instr_name.upper()
    # strip RV_ prefix and trailing variant bits
    if n.startswith("RV_"):
        n = n[3:]
    # direct match
    if n in INSTR:
        e = INSTR[n]
        return (e[0], e[1], e[2], e[3], e[4] if len(e) > 4 else False)
    # try prefix matches (e.g. VCVT_F2I, VLDI, VSSTB)
    for k in ("VCVT_F2I", "VCVT_I2I", "VCVT_F2F", "VLDDINTLV", "VLDI", "VSSTB", "VSTUI",
              "VSTAS", "VSTS", "VSTI", "VLD", "VMULSCVT", "VMULS", "VMUL", "VCVT"):
        if n.startswith(k):
            e = INSTR[k]
            return (e[0], e[1], e[2], e[3], e[4] if len(e) > 4 else False)
    return ("?", 1, 6, False, False)

def predict(mix, dtype, rows, cols, loop_overhead=5, has_vloop=False):
    """
    mix: dict instr_name -> count of the STEADY-STATE PER-ITERATION body
         (for unrolled single-iter kernels, this is the whole VF body).
    has_vloop: True if a hardware VLOOP instruction is present. The +5 loop
         overhead applies ONLY when VLOOP is present (unrolled bodies pay it once
         via VF_overhead, not per iter) -- validated on BlkScaleMul/B4ToB2Cast.
    Returns dict with theory breakdown + bound type.
    """
    vflen = VF_LEN.get(dtype, 64)
    loop_count = max(1, math.ceil(cols / vflen)) * rows

    normal_loads = special_loads = num_stores = num_slide = num_lnexp = num_non_slide_ex = 0
    max_lat = 0
    lnexp_thpt = 4 if dtype in ("fp32", "int32") else 8
    for name, cnt in mix.items():
        if name.upper().replace("RV_", "") in NON_EX or name.upper() in NON_EX:
            continue
        sub, thpt, lat, dual, special = classify(name)
        max_lat = max(max_lat, lat)
        if sub == "LSU_LD":
            if special:
                special_loads += cnt
            else:
                normal_loads += cnt
        elif sub == "LSU_ST":
            if thpt == 0:  # VSTUI accumulative - no bandwidth
                pass
            else:
                num_stores += cnt
        elif sub == "SLIDE":
            num_slide += cnt
        elif sub == "LNEXP":
            num_lnexp += cnt
        elif sub in ("ADD", "MUL", "MOV", "LUT"):
            num_non_slide_ex += cnt
        # SFU tracked separately (independent); omitted from EX max for simplicity

    load_cycles = math.ceil(normal_loads / 2) + special_loads
    store_cycles = num_stores
    compute_cycles = max(
        math.ceil(num_non_slide_ex / 2),
        num_slide,
        math.ceil(num_lnexp * lnexp_thpt / 2) if num_lnexp else 0,
    )
    per_iter = max(load_cycles, store_cycles, compute_cycles)
    # +5 loop overhead is a per-iteration VLOOP management cost, only when a
    # hardware VLOOP is present. Unrolled single/multi-iter bodies do not pay it.
    per_iter_with_oh = per_iter + (loop_overhead if has_vloop and loop_count > 1 else 0)

    vf_overhead = 44 + max_lat
    total_vf = vf_overhead + loop_count * per_iter_with_oh

    # bound classification
    res = {"load": load_cycles, "store": store_cycles, "compute": compute_cycles}
    bound = max(res, key=res.get)
    if res[bound] == 0:
        bound_type = "overhead-bound (single iter)"
    elif bound == "compute" and num_slide > 0 and num_slide >= max(num_non_slide_ex, 1):
        bound_type = "SLIDE-bound (compute)"
    elif bound == "compute" and num_lnexp > 0:
        bound_type = "LNEXP-bound (compute)"
    elif bound == "store":
        bound_type = "store-bound"
    elif bound == "load":
        bound_type = "load-bound"
    else:
        bound_type = "EX-compute-bound"

    # EPC/IPC use VF compute span (approx total_vf for tiny kernels)
    elems = rows * cols
    ipc = round((num_non_slide_ex + num_slide + num_lnexp) * loop_count / total_vf, 2) if total_vf else 0
    epc = round(elems / total_vf, 2) if total_vf else 0

    return {
        "dtype": dtype, "rows": rows, "cols": cols, "vflen": vflen, "loop_count": loop_count,
        "vf_overhead": vf_overhead, "max_lat": max_lat,
        "load_cycles": load_cycles, "store_cycles": store_cycles, "compute_cycles": compute_cycles,
        "per_iter": per_iter_with_oh, "theory_total_vf": total_vf,
        "bound": bound_type, "ipc": ipc, "epc": epc,
    }

# ---- measured CCE A5-sim validation cases (from pto-vmi/logs, 2026-07-28) ----
# mix = STEADY-STATE PER-ITERATION body (not totals). has_vloop from instr_log.dump.
MEASURED = [
    # (kernel, shape, dtype, measured vf_ticks, per-iter mix, has_vloop, notes)
    ("BlkScaleMulKernel", "1x128", "fp16", 54,
     {"VLDI": 2, "VMUL": 1, "VSTI": 1}, False, "scale*data, 1 iter (Cols=VF_LEN), unrolled"),
    ("BlkScaleMulKernel", "2x128", "fp16", 56,
     {"VLDI": 2, "VMUL": 1, "VSTI": 1}, False, "2 rows, unrolled; scale reloaded per row"),
    ("B4ToB2CastKernel", "1x64", "fp32->bf16", 53,
     {"VLDI": 1, "VCVT_F2F": 1, "VSTI": 1}, False, "f32->bf16, 1 iter, unrolled"),
    ("B4ToB2CastKernel", "1x64", "fp32->f16", 115,
     {"VLDI": 1, "VCVT_F2F": 1, "VSTI": 1}, False, "f32->f16, 1 iter (ANOMALY: ~2x theory)"),
    ("B4ToB2CastKernel", "2x48", "fp32->f16", 75,
     {"VLDI": 1, "VCVT_F2F": 1, "VSTI": 1}, False, "2 rows x 48 (sub-vector), per-row body"),
    ("Fa2VsstbNzStoreKernel", "256x64", "fp32", 1035,
     {"VLD": 1, "VMULSCVT": 1, "VST": 2, "VDINTLV": 1}, True,
     "deintlv nz-store, 2 VLOOP, SLIDE+store heavy (VDINTLV~0.5/iter rounded up)"),
]

def run_validation():
    rows = []
    for kernel, shape, dtype, measured, mix, has_vloop, notes in MEASURED:
        r, c = (int(x) for x in shape.lower().replace("->f16","").replace("->bf16","").split("x"))
        # for cast, compute dtype is the INPUT dtype (determines VF_LEN of the load lane)
        dt = "fp32" if dtype.startswith("fp32") else dtype
        p = predict(mix, dt, r, c, has_vloop=has_vloop)
        gap = round((measured - p["theory_total_vf"]) / p["theory_total_vf"] * 100, 0) if p["theory_total_vf"] else 0
        rows.append({**p, "kernel": kernel, "shape": shape, "measured": measured,
                     "gap_pct": gap, "notes": notes, "mix": mix})
    return rows

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mix", help="instruction mix, e.g. VLD:1,VCVT_F2F:1,VSTI:1")
    ap.add_argument("--dtype", default="fp32")
    ap.add_argument("--rows", type=int, default=1)
    ap.add_argument("--cols", type=int, default=64)
    ap.add_argument("--json", action="store_true", help="run measured-validation cases, print JSON")
    args = ap.parse_args()

    if args.json:
        print(json.dumps(run_validation(), indent=2))
        sys.exit(0)
    if not args.mix:
        ap.error("need --mix or --json")
    mix = {}
    for tok in args.mix.split(","):
        n, cnt = tok.split(":")
        mix[n.strip()] = int(cnt)
    print(json.dumps(predict(mix, args.dtype, args.rows, args.cols), indent=2))
