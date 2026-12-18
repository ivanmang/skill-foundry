#!/usr/bin/env python3
"""
compute_wipc.py — compute per-kernel peak wIPC separated by pipe (EX vs LD/ST).

For each kernel, parses the instr_log.dump, extracts the VF section, and computes:
  - EX wIPC: peak RVECEX instructions in a 20c window / 20 (max 2.0 due to dual-issue)
  - LD/ST wIPC: peak RVECLD+RVECST instructions in a 20c window / 20
  - Overall wIPC: peak ALL RVEC instructions in a 20c window / 20
  - Instruction mix at the overall peak window

Output: ~/pto-vmi/docs/wipc_all.json
"""
import os, re, json
from collections import Counter

REPO = os.environ.get("PTO_VMI_REPO", os.path.expanduser("~/pto-vmi"))
REPORT = os.path.join(REPO, "docs", "cce_vmi_ca_report_real.json")
OUT = os.path.join(REPO, "docs", "wipc_all.json")
WINDOW = 20

# Unit classification
EX_UNITS = {"RVECEX"}          # compute (EXU)
LDST_UNITS = {"RVECLD", "RVECST"}  # load/store (LDU+STU)
SU_UNITS = {"RVECSU"}       # store unit / ASU (RV_SEND, RV_SMOVI — store descriptors)
ALL_RVEC = {"RVECEX", "RVECSU", "RVECLD", "RVECST", "RVECLP"}

def parse_dump(path):
    instructions = []
    vf_start = None
    vf_end = None
    seen_ids = set()
    for line in open(path, errors="replace"):
        m = re.match(r"\[info\]\s*\[(\d+)\]\s*\(PC:[^)]+\)\s*(\w+)\s*:", line)
        if not m: continue
        tick = int(m.group(1))
        unit = m.group(2)
        name = ""
        instr_m = re.search(r"INSTR:\s*(\w+)", line)
        if instr_m:
            name = instr_m.group(1)
        else:
            id_m2 = re.search(r"\(ID:\s*\d+\)\s*(\w+)", line)
            if id_m2:
                name = id_m2.group(1)
        id_m = re.search(r"\(ID:\s*(\d+)\)", line)
        id_key = (id_m.group(1), tick) if id_m else (str(tick)+unit, tick)
        if id_key in seen_ids: continue
        seen_ids.add(id_key)
        if name == "PUSH_PB" and vf_start is None:
            vf_start = tick
        if "vf_real_execute_time" in line:
            vf_end = tick
        instructions.append({"tick": tick, "unit": unit, "name": name})
    return instructions, vf_start, vf_end

def peak_wipc_for_subset(instrs, window=WINDOW):
    """Find the peak wIPC for a subset of instructions (by unit filter)."""
    ticks = sorted([i["tick"] for i in instrs])
    if not ticks:
        return 0, 0, []
    max_count = 0
    peak_start = ticks[0]
    peak_items = []
    for i, t in enumerate(ticks):
        window_end = t + window
        window_items = [i2 for i2 in instrs if t <= i2["tick"] < window_end]
        if len(window_items) > max_count:
            max_count = len(window_items)
            peak_start = t
            peak_items = window_items
    return max_count / window, max_count, peak_items

def compute_wipc(instructions, vf_start, vf_end):
    vf_instrs = [i for i in instructions if vf_start and vf_end and vf_start <= i["tick"] <= vf_end]
    vf_span = vf_end - vf_start if vf_start and vf_end else 1

    # Separate by pipe
    ex_instrs = [i for i in vf_instrs if i["unit"] in EX_UNITS]
    ldst_instrs = [i for i in vf_instrs if i["unit"] in LDST_UNITS]
    su_instrs = [i for i in vf_instrs if i["unit"] in SU_UNITS]
    all_rvec_instrs = [i for i in vf_instrs if i["unit"] in ALL_RVEC]

    # Peak wIPC per pipe
    ex_wipc, ex_peak_count, ex_peak_items = peak_wipc_for_subset(ex_instrs)
    ldst_wipc, ldst_peak_count, ldst_peak_items = peak_wipc_for_subset(ldst_instrs)
    su_wipc, su_peak_count, su_peak_items = peak_wipc_for_subset(su_instrs)
    overall_wipc, overall_peak_count, overall_peak_items = peak_wipc_for_subset(all_rvec_instrs)

    # UB Bandwidth: each VLD/VSTS transfers 256 bytes (1024-bit VL)
    # UB BW = (LD + ST count) * 256 / vf_span (bytes/cycle)
    ld_count = sum(1 for i in vf_instrs if i["unit"] == "RVECLD")
    st_count = sum(1 for i in vf_instrs if i["unit"] == "RVECST")
    su_count = len(su_instrs)
    ub_bw = (ld_count + st_count) * 256 / vf_span if vf_span else 0
    # Peak UB BW = (peak LD + peak ST in 20c) * 256 / 20
    ub_bw_peak = ldst_peak_count * 256 / WINDOW

    # Instruction mix at the overall peak window
    peak_mix = Counter(i["name"] for i in overall_peak_items if i["name"])
    peak_mix_list = [{"name": n, "count": c, "unit": next((i["unit"] for i in overall_peak_items if i["name"]==n), "?")} for n, c in peak_mix.most_common()]

    # Instruction mix at the EX peak window
    ex_peak_mix = Counter(i["name"] for i in ex_peak_items if i["name"])
    ex_peak_mix_list = [{"name": n, "count": c} for n, c in ex_peak_mix.most_common()]

    # Instruction mix at the SU peak window
    su_peak_mix = Counter(i["name"] for i in su_peak_items if i["name"])
    su_peak_mix_list = [{"name": n, "count": c} for n, c in su_peak_mix.most_common()]

    # Instruction mix at the LD/ST peak window
    ldst_peak_mix = Counter(i["name"] for i in ldst_peak_items if i["name"])
    ldst_peak_mix_list = [{"name": n, "count": c} for n, c in ldst_peak_mix.most_common()]

    # Bottleneck classification: which pipe is the limiter?
    # Normalize each pipe to its theoretical max: EX=2.0 (dual-issue), LD/ST=2.0, SU=1.0 (single)
    ex_util = ex_wipc / 2.0
    ldst_util = ldst_wipc / 2.0
    su_util = su_wipc / 1.0
    # The bottleneck is the pipe with highest utilization
    utils = [("EX", ex_util, ex_wipc), ("LD/ST", ldst_util, ldst_wipc), ("SU", su_util, su_wipc)]
    utils.sort(key=lambda x: -x[1])
    bottleneck = utils[0][0] + "-bound" if utils[0][1] >= 0.5 else "Balanced"
    # For ASU-bound: identify the specific SU instruction that's the bottleneck
    bottleneck_instr = ""
    if bottleneck == "SU-bound" and su_peak_mix_list:
        top_su = su_peak_mix_list[0]
        bottleneck_instr = top_su["name"] + " (" + str(top_su["count"]) + "x in peak window)"

    return {
        "vf_span": vf_span,
        "overall_wipc": round(overall_wipc, 4),
        "ex_wipc": round(ex_wipc, 4),
        "ldst_wipc": round(ldst_wipc, 4),
        "su_wipc": round(su_wipc, 4),
        "ub_bw": round(ub_bw, 2),
        "ub_bw_peak": round(ub_bw_peak, 2),
        "ld_count": ld_count,
        "st_count": st_count,
        "su_count": su_count,
        "bottleneck": bottleneck,
        "bottleneck_instr": bottleneck_instr,
        "total_instrs": len(vf_instrs),
        "overall_peak_count": overall_peak_count,
        "ex_peak_count": ex_peak_count,
        "ldst_peak_count": ldst_peak_count,
        "su_peak_count": su_peak_count,
        "peak_instr_mix": peak_mix_list,
        "ex_peak_mix": ex_peak_mix_list,
        "ldst_peak_mix": ldst_peak_mix_list,
        "su_peak_mix": su_peak_mix_list,
        "per_instr": [{"name": n, "count": c} for n, c in Counter(i["name"] for i in vf_instrs if i["name"]).most_common()],
    }

def find_dump(kernel, case_id, side):
    if side == "cce":
        d = os.path.join(REPO, "logs", "run_cce_30k", case_id)
    else:
        d = os.path.join(REPO, "logs", "run_vmi_30k", kernel)
    p = os.path.join(d, "core0.veccore0.instr_log.dump")
    return p if os.path.isfile(p) else None

def main():
    rep = json.load(open(REPORT))
    matched = [r for r in rep["rows"] if r.get("vmi") and r["vmi"].get("vf_real") is not None and not r.get("excluded")]
    print("kernels to process:", len(matched))
    results = []
    for r in matched:
        k = r["kernel"]
        cid = r["case_id"]
        for side in ["cce", "vmi"]:
            dump = find_dump(k, cid, side)
            if not dump: continue
            instrs, vfs, vfe = parse_dump(dump)
            if not vfs or not vfe: continue
            w = compute_wipc(instrs, vfs, vfe)
            w["kernel"] = k
            w["case_id"] = cid
            w["side"] = side
            results.append(w)
            ex_mix = ", ".join("{}x{}".format(i["count"], i["name"]) for i in w["ex_peak_mix"][:3])
            print("  {:<35} {:>3} EX={:.2f} LD/ST={:.2f} all={:.2f} [EX: {}]".format(
                k, side, w["ex_wipc"], w["ldst_wipc"], w["overall_wipc"], ex_mix))

    with open(OUT, "w") as f:
        json.dump(results, f, indent=2)
    print("\nwrote {}: {} entries".format(OUT, len(results)))

if __name__ == "__main__":
    main()
