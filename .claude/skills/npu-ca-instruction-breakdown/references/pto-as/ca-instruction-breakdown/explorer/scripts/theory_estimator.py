#!/usr/bin/env python3
"""
theory_estimator.py — automated theory cycle estimation per docs/vf_perf_estimation.md §4.

Parses each CCE kernel's __VEC_SCOPE__ block, classifies intrinsics into sub-units,
and applies the throughput-roofline formula:

    total_cycle = 44 + loop_count × per_iter_cycle
    loop_count = ceil(Cols / VF_LEN) × Rows   (VF_LEN = 64 fp32 / 128 fp16 / 256 int8)
    per_iter = max(load, store, compute_exu, gather, sfu)

Per the doc: "give the performance estimation range [lower, higher]"
    lower = throughput rooftop (the equation above)
    higher = critical-path via greedy cycle-by-cycle simulation (§3.2 step 4)

SFU is modeled as independent parallel: total = max(exu_total, sfu_total) + overhead.

Output: ~/pto-vmi/docs/theory_estimates_all.json
"""
import os, re, json, math

REPO = os.environ.get("PTO_VMI_REPO", os.path.expanduser("~/pto-vmi"))
REPORT = os.path.join(REPO, "docs", "cce_vmi_ca_report_real.json")
OUT = os.path.join(REPO, "docs", "theory_estimates_all.json")

# --- latency/throughput table from vf_perf_estimation.md §3.1 ---
SUBUNIT = {
    # ADD: thpt=1, lat=4-6, dual-issue 2/cyc
    "vadd":"ADD","vsub":"ADD","vadds":"ADD","vmax":"ADD","vmaxs":"ADD","vmin":"ADD","vmins":"ADD",
    "vabs":"ADD","vneg":"ADD","vnot":"ADD","vand":"ADD","vor":"ADD","vxor":"ADD",
    "vshl":"ADD","vshls":"ADD","vshr":"ADD","vshrs":"ADD",
    "vcmp":"ADD","vcmps":"ADD",
    "vsel":"ADD","vselr":"ADD","vselrv2":"ADD",
    "vcvt":"ADD","vfcvt":"ADD","vsfcvt":"ADD","vscvt":"ADD",
    "plt":"ADD","plt_b32":"ADD","plt_b16":"ADD","plt_b8":"ADD","pltm":"ADD","plt_2xvl_b64":"ADD",
    "pset":"ADD","pset_b32":"ADD","pset_b16":"ADD","pset_b8":"ADD","pset_2xvl_b64":"ADD",
    "pge_b16":"ADD","pge_b32":"ADD","pge_b8":"ADD",
    "pand":"ADD","por":"ADD","pxor":"ADD","pnot":"ADD","psel":"ADD","ppack":"ADD","punpack":"ADD",
    "vrelu":"ADD","vlrelu":"ADD","vprelu":"ADD","vext":"ADD","vextfa":"ADD",
    # MUL: thpt=1, lat=7, dual-issue 2/cyc
    "vmul":"MUL","vmula":"MUL","vmadd":"MUL","vmla":"MUL","vmuls":"MUL","vmulscvt":"MUL",
    "vaxpy":"MUL","vfma":"MUL","vmulcmps":"MUL","vmulcvt":"MUL","vmull":"MUL",
    # MOV: thpt=1, lat=5, dual-issue 2/cyc
    "vmov":"MOV","vdup":"MOV","vdups":"MOV","vbr":"MOV","vci":"MOV","vcp":"MOV",
    "vcpadd":"MOV","vcpaddv2":"MOV","vsld":"MOV","vsldb":"MOV","vslide":"MOV",
    # LNEXP: thpt=4(f32)/8(f16), lat=13-17, dual-issue across EXQ
    "vexp":"LNEXP","vexpdif":"LNEXP","vdiv":"LNEXP","vln":"LNEXP",
    "vrecip":"LNEXP","vsqrt":"LNEXP","vrsqrt":"LNEXP",
    # SLIDE: thpt~1, lat=10-21, NO dual-issue (EXQ0 only)
    "vcmax":"SLIDE","vcmin":"SLIDE","vcadd":"SLIDE","vcgmax":"SLIDE","vcgmin":"SLIDE",
    "vcgadd":"SLIDE","vcgaddv2":"SLIDE","vcmaxs":"SLIDE","vcmins":"SLIDE",
    "vintlv":"SLIDE","vintlvv2":"SLIDE","vdintlv":"SLIDE","vdintlvv2":"SLIDE",
    "vpack":"SLIDE","vpackv2":"SLIDE","vsqz":"SLIDE","vusqz":"SLIDE",
    "vtrc":"SLIDE",
    # LSU load
    "vld":"LDU","vlds":"LDU","vldi":"LDU","vldu":"LDU","vldui":"LDU","vldus":"LDU",
    "vldas":"LDU","vldsx2":"LDU","vload":"LDU",
    # LSU store (vstui = accumulate write, does NOT consume UB bandwidth; vsta = flush, counts as 1)
    "vst":"STU","vsts":"STU","vstus":"STU","vstas":"STU","vstai":"STU",
    "vstar":"STU","vstsx2":"STU","vsst":"STU","vsstb":"STU","vstore":"STU",
    "vstui":"STU_NOBW",
    # SFU (independent unit — parallel to EXU)
    "vnchwconv":"SFU","vbs32":"SFU","vms4":"SFU","sprclr":"SFU","chistv2":"SFU","dhistv2":"SFU","sprsts":"SFU","vdsts":"SFU",
    # GSU (gather/scatter)
    "vgather2":"GSU","vgatherb":"GSU","vgather2_bc":"GSU","vscatter":"GSU",
}
LATENCY = {"ADD":6,"MUL":7,"MOV":5,"LNEXP":16,"SLIDE":15,"LDU":10,"STU":9,"STU_NOBW":9,"SFU":16,"GSU":30}
THROUGHPUT = {"ADD":1,"MUL":1,"MOV":1,"LNEXP":4,"SLIDE":1,"LDU":2,"STU":1,"STU_NOBW":1,"SFU":8,"GSU":27}
# dual-issue: ADD/MUL/MOV/LNEXP can dual-issue (2/cyc); SLIDE cannot; LDU=2/cyc; STU=1/cyc
DUAL_ISSUE = {"ADD":True,"MUL":True,"MOV":True,"LNEXP":True,"SLIDE":False,"LDU":True,"STU":False,"STU_NOBW":False,"SFU":False,"GSU":False}
LNEXP_THPT = {"f32":4,"f16":8,"bf16":4,"int32":4,"uint32":4,"uint8":4}
VF_LEN = {"f32":64,"f16":128,"bf16":128,"int32":64,"uint32":64,"uint8":256,"int8":256}
CALL_RE = re.compile(r'\b([a-z_][a-z0-9_]*)\s*\(')

def find_kernel_cpp(kernel):
    dpath = os.path.join(REPO, "cce", kernel)
    if not os.path.isdir(dpath): return None
    cpps = [f for f in os.listdir(dpath) if f.endswith(".cpp") and f != "main.cpp"]
    if not cpps: cpps = [f for f in os.listdir(dpath) if f.endswith(".cpp")]
    return os.path.join(dpath, cpps[0]) if cpps else None

def extract_vec_scope(src):
    m = re.search(r'__(?:VEC|VF)_SCOPE__\s*\{', src)
    if not m: return None
    start = m.end()
    depth = 1; i = start
    while i < len(src) and depth > 0:
        if src[i] == '{': depth += 1
        elif src[i] == '}': depth -= 1
        i += 1
    return src[start:i-1] if depth == 0 else None

def extract_loop_body(block):
    for_positions = [m.start() for m in re.finditer(r'\bfor\b', block)]
    if not for_positions: return block, None, None
    pos = for_positions[-1]
    i = pos + 3
    while i < len(block) and block[i] in ' \t\n': i += 1
    if i >= len(block) or block[i] != '(': return block, None, None
    depth = 1; i += 1; cond_start = i
    while i < len(block) and depth > 0:
        if block[i] == '(': depth += 1
        elif block[i] == ')': depth -= 1
        i += 1
    cond = block[cond_start:i-1]
    while i < len(block) and block[i] in ' \t\n': i += 1
    if i >= len(block) or block[i] != '{': return block, None, None
    depth = 1; start = i + 1; i = start
    while i < len(block) and depth > 0:
        if block[i] == '{': depth += 1
        elif block[i] == '}': depth -= 1
        i += 1
    body = block[start:i-1] if depth == 0 else block[start:]
    bm = re.search(r'(\w+)\s*<\s*(\w+)', cond)
    return body, (bm.group(1) if bm else None), (bm.group(2) if bm else None)

def strip_comments_cpp(text):
    text = re.sub(r'/\*[\s\S]*?\*/', '', text)
    text = re.sub(r'//[^\n]*', '', text)
    return text

def classify_calls(text):
    hits = []
    for m in CALL_RE.finditer(text):
        name = m.group(1)
        if name in SUBUNIT:
            hits.append((name, text[m.end():m.end()+80]))
    return hits

def is_special_load(call_text):
    t = call_text.upper()
    return any(tok in t for tok in ['DINTLV','BRC','UNPK','BRC_B32','BRC_B16'])

# Manual overrides for kernels with non-standard loop structures
# Format: kernel_name -> {loop_count: N, note: "reason", auto: False}
MANUAL_OVERRIDES = {
    "ExpertTokenHistVfKernel": {
        "loop_count": 4,  # ceil(Count=256 / VL_INT32=64) = 4, not rows×cols
        "note": "Histogram kernel: loop over Count=256 expert tokens in chunks of VL_INT32=64, not rows×cols",
        "auto": False,
    },
    "DintlvCmpHistVfKernel": {
        "loop_count": 4,  # Same histogram pattern as ExpertTokenHistVfKernel
        "note": "Histogram kernel: loop over Count=256 tokens in chunks of VL_INT32=64, not rows×cols",
        "auto": False,
    },
}

def get_dtype_and_shape(case_id, kernel):
    """Extract dtype, rows, cols from case_id. Returns (dtype, rows, cols, vf_len)."""
    dt = "f32"
    cid = case_id.lower()
    if "_half" in cid or "_f16" in cid: dt = "f16"
    elif "_bf16" in cid: dt = "bf16"
    elif "_uint8" in cid or "_u8" in cid or "_int8" in cid: dt = "uint8"
    elif "_int32" in cid or "_int16" in cid or "_uint32" in cid or "_u32" in cid or "_s32" in cid: dt = "int32"
    elif "_float" in cid or "_f32" in cid: dt = "f32"

    rows, cols = 128, 64  # defaults
    # Try _real_ format first: _real_<dtype>_Rows_<N>_Cols_<N>
    rm = re.search(r'Rows_(\d+)', case_id)
    cm = re.search(r'Cols_(\d+)', case_id)
    if rm: rows = int(rm.group(1))
    if cm: cols = int(cm.group(1))
    # Try case0 format: case0_<dtype>_<dtype>_<rows>_<cols>
    if not rm or not cm:
        # Handle KernelName.case0_dtype_dtype_rows_cols format
        cid_clean = case_id.split(".")[-1]  # take part after last dot
        parts = cid_clean.split("_")
        case_idx = None
        for i, p in enumerate(parts):
            if p.startswith("case") and p[4:].isdigit():
                case_idx = i
                break
        if case_idx is not None:
            rest = parts[case_idx+1:]
            # Extract trailing numbers (rows, cols) — skip dtype tokens
            nums = []
            for p in rest:
                if p.isdigit():
                    nums.append(int(p))
            if len(nums) >= 2:
                rows, cols = nums[0], nums[1]
            elif len(nums) == 1:
                rows = nums[0]

    vlen = VF_LEN.get(dt, 64)
    return dt, rows, cols, vlen

# === FIX #3: proper greedy cycle-by-cycle simulation for the higher bound ===
# Implements vf_perf_estimation.md §3.2 step 4:
# "greedy cycle-by-cycle simulation: data dependency readiness + resource throughput constraints"
def simulate_critical_path(calls):
    """Greedy cycle-by-cycle issue simulation. Returns total cycles for one iteration.

    Tracks:
    - reg_ready[reg] = cycle when register becomes available (RAW dependency)
    - resource_busy[unit] = next cycle the unit can accept an instruction (throughput)
    - dual-issue: EXU can issue 2 non-SLIDE instructions per cycle (EXQ0+EXQ1)

    This gives the 'higher bound' — the latency-bound estimate with resource constraints.
    """
    # parse instructions: (name, subunit, latency, throughput, dual_issue, dst_reg, src_regs)
    instrs = []
    for name, call_text in calls:
        su = SUBUNIT.get(name, "ADD")
        lat = LATENCY.get(su, 6)
        thpt = THROUGHPUT.get(su, 1)
        dual = DUAL_ISSUE.get(su, False)
        # parse Vd (dest) + Vn/Vm (sources) from operands
        vd_m = re.search(r'Vd\[(\d+)\]', call_text)
        vn_m = re.search(r'Vn\[(\d+)\]', call_text)
        vm_m = re.search(r'Vm\[(\d+)\]', call_text)
        sn_m = re.search(r'Sn\[(\d+)\]', call_text)  # scalar source (no dep)
        dst = vd_m.group(1) if vd_m else None
        srcs = []
        for src_m in [vn_m, vm_m]:
            if src_m: srcs.append(src_m.group(1))
        instrs.append({
            "name": name, "su": su, "lat": lat, "thpt": thpt, "dual": dual,
            "dst": dst, "srcs": srcs,
        })

    # simulate: track register ready times + resource availability
    reg_ready = {}  # reg → ready cycle
    # resource tracking: for each sub-unit, track when it can next accept an instruction
    # EXU dual-issue: 2 slots per cycle (EXQ0 + EXQ1), but SLIDE only uses EXQ0
    exq0_busy = 0  # next cycle EXQ0 is free
    exq1_busy = 0  # next cycle EXQ1 is free
    ldu_busy = 0   # LDU: 2/cyc for NORM, 1/cyc for special
    stu_busy = 0   # STU: 1/cyc
    sfu_busy = 0   # SFU: independent, thpt=8-16
    gsu_busy = 0   # GSU: ~1/27

    max_ready = 0
    for ins in instrs:
        su = ins["su"]
        lat = ins["lat"]
        # data dependency: issue >= max(source register ready times)
        dep_ready = 0
        for src in ins["srcs"]:
            if src in reg_ready:
                dep_ready = max(dep_ready, reg_ready[src])

        # resource constraint: when can this instruction issue?
        if su in ("ADD", "MUL", "MOV", "LNEXP"):
            # EXU dual-issue: can use EXQ0 or EXQ1
            thpt = ins["thpt"]
            # LNEXP throughput: occupies the LNEXP sub-unit for `thpt` cycles
            # but can still dual-issue with ADD/MUL (different sub-unit)
            # simplified: issue at max(dep_ready, min(exq0_busy, exq1_busy))
            issue = max(dep_ready, min(exq0_busy, exq1_busy))
            # assign to the free EXQ slot
            if exq0_busy <= exq1_busy:
                exq0_busy = issue + thpt
            else:
                exq1_busy = issue + thpt
        elif su == "SLIDE":
            # SLIDE: EXQ0 only, no dual-issue
            issue = max(dep_ready, exq0_busy)
            exq0_busy = issue + ins["thpt"]
        elif su == "LDU":
            issue = max(dep_ready, ldu_busy)
            ldu_busy = issue + 1  # simplified: 1 cycle per load (throughput)
        elif su in ("STU", "STU_NOBW"):
            issue = max(dep_ready, stu_busy)
            stu_busy = issue + 1  # 1/cyc
        elif su == "SFU":
            issue = max(dep_ready, sfu_busy)
            sfu_busy = issue + ins["thpt"]
        elif su == "GSU":
            issue = max(dep_ready, gsu_busy)
            gsu_busy = issue + ins["thpt"]
        else:
            issue = dep_ready

        ready = issue + lat
        if ins["dst"]:
            reg_ready[ins["dst"]] = ready
        max_ready = max(max_ready, ready)

    return max_ready


def estimate(kernel, case_id, cce_row):
    cpp = find_kernel_cpp(kernel)
    if not cpp:
        return {"kernel":kernel,"case_id":case_id,"theory":None,"theory_lower":None,"theory_higher":None,
                "note":"no _kernel.cpp found","cce":cce_row.get("vf_real"),"vmi":None}
    src = open(cpp, encoding="utf-8", errors="replace").read()
    block = extract_vec_scope(src)
    if not block:
        return {"kernel":kernel,"case_id":case_id,"theory":None,"theory_lower":None,"theory_higher":None,
                "note":"no __VEC_SCOPE__ found","cce":cce_row.get("vf_real"),"vmi":None}
    block_clean = strip_comments_cpp(block)
    body, loop_var, loop_bound = extract_loop_body(block_clean)
    body_clean = strip_comments_cpp(body)
    calls = classify_calls(body_clean)
    auto = True  # default: auto-computed loop_count
    pre_loop = block_clean
    if loop_var:
        for_positions = [m.start() for m in re.finditer(r'\bfor\b', block_clean)]
        if for_positions: pre_loop = block_clean[:for_positions[-1]]
    pre_calls = classify_calls(strip_comments_cpp(pre_loop))

    # count per-iter instructions by sub-unit
    counts = {"L_norm":0,"L_spec":0,"ST":0,"ST_noBW":0,"ADD":0,"MUL":0,"MOV":0,"LNEXP":0,"SLIDE":0,"SFU":0,"GSU":0}
    for name, call_text in calls:
        su = SUBUNIT[name]
        if su == "LDU":
            if is_special_load(call_text): counts["L_spec"] += 1
            else: counts["L_norm"] += 1
        elif su == "STU": counts["ST"] += 1
        elif su == "STU_NOBW": counts["ST_noBW"] += 1
        elif su == "GSU": counts["GSU"] += 1
        elif su in counts: counts[su] += 1

    # === loop_count: manual override or formula ===
    dt, rows, cols, vlen = get_dtype_and_shape(case_id, kernel)
    override = MANUAL_OVERRIDES.get(kernel)
    if override:
        loop_count = override["loop_count"]
        note = override.get("note", "manual override")
        auto = False
    else:
        loop_count = math.ceil(cols / vlen) * rows if cols > 0 else rows
        note = None
        auto = True
    lnexp_thpt = {"f32":4,"f16":8,"bf16":4,"int32":4,"uint32":4,"uint8":4}.get(dt, 4)

    # === LOWER bound: throughput rooftop (§4) ===
    load_cycles = math.ceil(counts["L_norm"] / 2) + counts["L_spec"]
    store_cycles = counts["ST"]
    non_slide_ex = counts["ADD"] + counts["MUL"] + counts["MOV"]
    compute_exu = max(
        math.ceil(non_slide_ex / 2) if non_slide_ex else 0,
        counts["SLIDE"],
        math.ceil(counts["LNEXP"] * lnexp_thpt / 2) if counts["LNEXP"] else 0,
    )
    # gather_cycles (GSU §2.9)
    gather_cycles = 0
    if counts["GSU"] > 0:
        coalesce = 4
        elems_per_vl = vlen
        requests_per_gather = math.ceil(elems_per_vl / coalesce)
        gather_cycles = math.ceil(counts["GSU"] * requests_per_gather / 0.97)

    # === FIX #2: SFU independent parallel ===
    sfu_cycles = 0
    if counts["SFU"] > 0:
        sfu_thpt = 8  # conservative (doc says 8-16)
        sfu_cycles = math.ceil(counts["SFU"] * sfu_thpt)

    loop_overhead = 5  # SMOV + SNOP + VLOOP per iteration (§4)
    per_iter_lower = max(load_cycles, store_cycles, compute_exu, gather_cycles, sfu_cycles) + loop_overhead
    if per_iter_lower == 0: per_iter_lower = 1 + loop_overhead
    vf_overhead = 44
    theory_lower = vf_overhead + loop_count * per_iter_lower

    # === FIX #3: HIGHER bound via greedy cycle-by-cycle simulation (§3.2) ===
    dep_chain_latency = simulate_critical_path(calls)
    per_iter_higher = dep_chain_latency + loop_overhead
    # SFU is independent: higher bound = max(exu_dep_chain, sfu_total)
    if sfu_cycles > 0:
        per_iter_higher = max(per_iter_higher, sfu_cycles)
    theory_higher = vf_overhead + loop_count * per_iter_higher

    theory_cycles = theory_lower

    # bound type (§3.3)
    bounds = {"load":load_cycles,"store":store_cycles,"compute":compute_exu,"gather":gather_cycles,"sfu":sfu_cycles}
    bound_type = max(bounds, key=bounds.get) if any(bounds.values()) else "unknown"
    if bound_type == "compute":
        if counts["SLIDE"] >= compute_exu and counts["SLIDE"] > 0: bound_type = "SLIDE-bound"
        elif counts["LNEXP"] > 0: bound_type = "LNEXP-bound"
        else: bound_type = "EX-compute"
    elif bound_type == "sfu": bound_type = "SFU-bound"
    # EXQ-saturation heuristic (§3.3): if non-slide EX > 13 (EXQ depth)
    if non_slide_ex > 13 and compute_exu >= max(load_cycles, store_cycles):
        bound_type = "EXQ-saturation"

    # actual data
    cce_vf = cce_row.get("vf_real")
    instr_num = cce_row.get("instr_num")
    per_iter_instrs = sum(v for k,v in counts.items() if k not in ("ST_noBW",))
    total_instrs = per_iter_instrs * loop_count + (instr_num or 9)
    th_ipc = round(total_instrs / theory_cycles, 3) if theory_cycles else None
    cce_ipc = cce_row.get("ipc")
    if cce_ipc is None and cce_vf: cce_ipc = round(total_instrs / cce_vf, 3)
    gap = None
    if cce_vf and theory_cycles:
        g = (cce_vf - theory_cycles) / theory_cycles * 100
        gap = f"{g:+.0f}%"

    # === FIX #4: EPC metric (§5) ===
    epc = round(rows * cols / theory_cycles, 3) if theory_cycles else None
    cce_epc = round(rows * cols / cce_vf, 3) if cce_vf else None

    return {
        "kernel":kernel,"case_id":case_id,
        "theory":theory_cycles,
        "theory_lower":theory_lower,"theory_higher":theory_higher,
        "per_iter_lower":per_iter_lower,"per_iter_higher":per_iter_higher,
        "dep_chain_latency":dep_chain_latency,
        "loop_count":loop_count,"vf_overhead":vf_overhead,
        "dtype":dt,"rows":rows,"cols":cols,"vf_len":vlen,
        "bound":bound_type,
        "instr_mix":counts,"instr_num":instr_num,"total_instrs":total_instrs,
        "cce":cce_vf,"vmi":None,
        "th_ipc":th_ipc,"cce_ipc":cce_ipc,"vmi_ipc":None,
        "th_epc":epc,"cce_epc":cce_epc,
        "gap":gap,"note":note,"auto":auto,
    }

def main():
    rep = json.load(open(REPORT))
    vmi_lookup = {r["kernel"]: r["vmi"] for r in rep["rows"]}
    matched = [r for r in rep["rows"] if r.get("vmi") and r["vmi"].get("vf_real") is not None and not r.get("excluded")]
    print(f"matched kernels to estimate: {len(matched)}")
    results = []
    for r in matched:
        k = r["kernel"]; cid = r["case_id"]
        est = estimate(k, cid, r["cce"])
        vmi = vmi_lookup.get(k)
        if vmi and vmi.get("vf_real"):
            est["vmi"] = vmi["vf_real"]
            est["vmi_ipc"] = vmi.get("ipc")
            if est["vmi_ipc"] is None and vmi["vf_real"]:
                est["vmi_ipc"] = round(est.get("total_instrs",0) / vmi["vf_real"], 3) if est.get("total_instrs") else None
            # VMI EPC
            if est.get("rows") and est.get("cols"):
                est["vmi_epc"] = round(est["rows"] * est["cols"] / vmi["vf_real"], 3) if vmi["vf_real"] else None
        results.append(est)
        lo = est.get("theory_lower"); hi = est.get("theory_higher")
        status = f"theory=[{lo}, {hi}]" if lo else "SKIP"
        note = f" ({est['note']})" if est.get('note') else ""
        print(f"  {k:40} {status}{note}")
    results.sort(key=lambda x: -(x["theory"] or 0))
    with open(OUT, "w") as f:
        json.dump(results, f, indent=2)
    ok = sum(1 for r in results if r["theory"])
    print(f"\nwrote {OUT}: {ok}/{len(results)} with theory estimates")
    # validation
    for vk, vv in [("BrcAddKernel",182),("GeluTanhKernel",828),("RowMaxKernel",187)]:
        e = next((r for r in results if r["kernel"]==vk), None)
        if e and e["theory_lower"]:
            pct = abs(e["theory_lower"]-vv)/vv*100
            print(f"  validate {vk}: lower={e['theory_lower']} higher={e['theory_higher']} expected={vv} diff={pct:.0f}% {'OK' if pct<20 else 'FAIL'}")

if __name__ == "__main__":
    main()
