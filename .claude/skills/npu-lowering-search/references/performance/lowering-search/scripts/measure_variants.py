#!/usr/bin/env python3
"""measure_variants.py - step 7 of the search process: run every shortlisted variant on the A5 simulator.

Takes a plan (one line per variant = one gtest case of one kernel), runs each through the repo
runner (`cce/run_st.py`: sources the CANN env, builds once per kernel, runs the case), and writes
measured rows in the weights.csv schema, ready for
    update_weights.py residuals --predictions p.json --measured rows.csv --elements N
    update_weights.py append --rows rows.csv --write

plan.csv columns (a header line is required):
    kernel,case,strategy,U,family,context,W,elements,note
  kernel    kernel dir under cce/a5/            case   the gtest case (Suite.case) that runs this variant
  strategy  candidate name (s1..s3 / route …)   U      unroll (1 if none)      family  weights family
  context   free text for the scenario          W      workload density (optional)  elements  elements the kernel processes

  measure_variants.py --plan plan.csv --out rows.csv --cann /path/to/cann-9.1.0-beta.3 --build-dir build91
  measure_variants.py --plan plan.csv --dry-run            # print the commands only
A6: the runner refuses `-r sim -v a6` where no dav_9201 model exists - compile-check only.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lowering_rank as LR  # noqa: E402

DEFAULT_CCE = "/home/omarzohir/huawei/csjlchen/pto-vmi/cce"
DEFAULT_CANN = "/mnt/fluxdata/Ascend/cann_91b3/cann-9.1.0-beta.3"
MEASURED_ON = "Ascend950PR_9599 lib, CANN 9.1.0-beta.3 (edgexpert-59a6)"


def parse_stdout(text):
    out = dict(vf_real=None, busy=None, ticks=None, passed=None)
    m = re.search(r"vf_real_execute_time:\s*(\d+) VF block\(s\), sum = (\d+) cycles", text)
    if m:
        out["vf_real"] = int(m.group(2))
        out["vf_blocks"] = int(m.group(1))
    m = re.search(r"rvec_veccore0_simd_busy_cycle\s*\|\s*(\d+)", text)
    if m:
        out["busy"] = int(m.group(1))
    m = re.search(r"kernal total ticks\s*:\s*(\d+)", text)
    if m:
        out["ticks"] = int(m.group(1))
    # A gtest filter that matches nothing prints "[  PASSED  ] 0 tests" and leaves the previous run's logs in
    # place, so the summarised cycles belong to ANOTHER case (seen 2026-11-25: a mistyped case name returned
    # the previous case's number as a PASS). At least one test must have run.
    m = re.search(r"\[\s+PASSED\s+\]\s+(\d+)\s+tests?", text)
    out["tests_ran"] = int(m.group(1)) if m else 0
    if m or re.search(r"^\[run_st\] exit code: 0", text, re.M):
        out["passed"] = out["tests_ran"] > 0 and not re.search(r"\[\s+FAILED\s+\]|FAIL", text)
    return out


INSTR_LINE = re.compile(r"^\[info\] \[([0-9a-f]+)\] \(PC: 0x[0-9a-f]+\) +([A-Z0-9_]+) *: (?:\(Binary: 0x[0-9a-f]+\) )?\(ID: [0-9]+\) ?(.*)$")
SLOW_OPS = ("VEXP", "VDIV", "VLN", "VSQZ", "VCADD", "VCG", "VREC", "VSQRT", "VCPADD")
VF_FLOOR = 130          # cycles: a VF block below this is entry / exit overhead, not work
CPI_NOT_VECTOR_WORK = 6  # cycles per issued vector instruction above which a block is spending them elsewhere


def instruction_mix(log_path):
    """Dynamic vector instructions per VF block from core0.veccore0.instr_log.dump.

    `vf_real_execute_time` is the wall-clock of the VF section, scalar prelude included: a cold data-cache
    miss and a cache clean that the compiler places BEFORE the first vector instruction are reported as SIMD
    cycles (seen 2026-11-25: a 256-element control reported 587 cycles for 49 vector instructions, while the
    same vector code with the scalar block placed after the body reported 97). The vector cores issue one
    instruction per cycle and queue, so cycles per issued vector instruction is the sanity check.
    Returns dict(instrs, slow, blocks=[(reported, instrs, slow, cpi), ...]) or None without a log."""
    if not os.path.isfile(log_path):
        return None
    cnt = slow = 0
    blocks = []
    for ln in open(log_path, errors="replace"):
        m = INSTR_LINE.match(ln)
        if not m:
            continue
        kind, rest = m.group(2), m.group(3)
        if kind.startswith("RVEC"):
            cnt += 1
            slow += any(t in rest for t in SLOW_OPS)
        elif kind == "PUSHQ" and "vf_real_execute_time:" in rest and cnt:
            real = int(re.search(r"vf_real_execute_time:\s*(\d+)", rest).group(1))
            blocks.append((real, cnt, slow, real / cnt))
            cnt = slow = 0
    return dict(instrs=sum(b[1] for b in blocks), slow=sum(b[2] for b in blocks), blocks=blocks)


def mix_verdict(mix):
    """(ok, note): is the reported number explained by vector work? LNEXP-class ops may take many cycles each."""
    if not mix or not mix["blocks"]:
        return True, ""
    notes = []
    for i, (real, n, slow, cpi) in enumerate(mix["blocks"], 1):
        if cpi > CPI_NOT_VECTOR_WORK and slow < 0.05 * n:
            return False, (f"NOT VECTOR WORK: VF{i} reports {real} cycles for {n} vector instructions "
                           f"({cpi:.1f} cycles each, {slow} LNEXP-class) - scalar prelude in the VF section "
                           f"(cold data-cache miss / cache clean before the first vector instruction)")
        if real < VF_FLOOR:
            notes.append(f"VF{i} is a tiny block ({real} cycles, {n} vector instructions): entry / exit floor")
    return True, "; ".join(notes)


def print_mix(mix):
    """One line per VF block: reported cycles, issued vector instructions, cycles per instruction."""
    print(f"{'VF':>2s} {'reported':>8s} {'vec instrs':>10s} {'LNEXP-class':>11s} {'cyc/instr':>9s}  verdict")
    for i, (real, n, slow, cpi) in enumerate(mix["blocks"], 1):
        one = mix_verdict(dict(instrs=n, slow=slow, blocks=[(real, n, slow, cpi)]))
        print(f"{i:2d} {real:8d} {n:10d} {slow:11d} {cpi:9.1f}  {'OK' if one[0] else 'NOT VECTOR WORK'}"
              f"{(' ' + one[1]) if one[1] else ''}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan")
    ap.add_argument("--out")
    ap.add_argument("--mix", help="do not run: print the instruction mix of the last run in this build dir "
                                  "(cycles per issued vector instruction per VF block)")
    ap.add_argument("--cce", default=DEFAULT_CCE)
    ap.add_argument("--cann", default=DEFAULT_CANN)
    ap.add_argument("--build-dir", default="build91")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    if a.mix:
        mix = instruction_mix(os.path.join(a.mix, "camodel_log", "core0.veccore0.instr_log.dump"))
        if not mix or not mix["blocks"]:
            sys.exit(f"no VF block with vector instructions under {a.mix}/camodel_log (run the case first)")
        print_mix(mix)
        return 0 if mix_verdict(mix)[0] else 2
    if not a.plan or not a.out:
        sys.exit("--plan and --out are required (or --mix <build dir>)")

    with open(a.plan, newline="") as f:
        plan = list(csv.DictReader(f))
    if not plan:
        sys.exit("empty plan")
    rows, built = [], set()
    today = datetime.date.today().isoformat()
    for p in plan:
        kern, case = p["kernel"], p["case"]
        cmd = [sys.executable, "run_st.py", "-r", "sim", "-v", "a5", "-t", kern, "-g", case,
               "--cann", a.cann, "--build-dir", a.build_dir, "--brief"]
        if kern in built:
            cmd.append("-w")
        print(f"== {kern} {case} [{p['strategy']} U={p.get('U') or 1}]", flush=True)
        if a.dry_run:
            print("   " + " ".join(cmd))
            continue
        try:
            r = subprocess.run(cmd, cwd=a.cce, capture_output=True, text=True, timeout=a.timeout)
            text, rc = r.stdout + "\n" + r.stderr, r.returncode
        except subprocess.TimeoutExpired as e:
            text, rc = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), -1
        built.add(kern) if "clean build" in text else None
        m = parse_stdout(text)
        if rc == 0 and (kern, "build") not in built and "--without-build" not in " ".join(cmd):
            built.add(kern)
        ok = rc == 0 and m["passed"] is not False and m["vf_real"] is not None
        mix = instruction_mix(os.path.join(a.cce, "a5", kern, a.build_dir, "camodel_log",
                                           "core0.veccore0.instr_log.dump"))
        mix_ok, mix_note = mix_verdict(mix)
        instrs = str(mix["instrs"]) if mix and mix["blocks"] else ""
        ipc = f"{mix['instrs'] / m['vf_real']:.2f}" if mix and mix["blocks"] and m["vf_real"] else ""
        note = "; ".join(x for x in [f"kernel ticks {m['ticks']}" if m["ticks"] else "",
                                     f"simd busy {m['busy']}" if m["busy"] else "",
                                     f"{mix['instrs']} vector instructions" if instrs else "",
                                     f"{mix['slow']} LNEXP-class" if instrs and mix["slow"] else "",
                                     mix_note, f"exit {rc}" if rc else "", p.get("note", "")] if x)
        if not ok or not mix_ok:
            ok = False
            tail = [l for l in text.splitlines() if re.search(r"error|Error|FAIL|fail|die|no simulator|not built", l)][:3]
            if m["tests_ran"] == 0:
                tail.insert(0, "0 TESTS RAN (gtest filter matched nothing - check the case name)")
            note = (note + "; " if note else "") + " | ".join(tail) + " | INVALID ROW"
        w = int(p["W"]) if p.get("W") else ""
        rows.append(dict(arch="a5", stack="A5-sim", family=p["family"], kernel=kern,
                         case_id=f"{kern}.{case}.{p['strategy']}u{p.get('U') or 1}", context=p.get("context", ""),
                         W=w, workload_bin=LR.bin_of_w(w) if w != "" else "", strategy=p["strategy"],
                         U=p.get("U") or 1, metric="vf_real", value=m["vf_real"] if m["vf_real"] is not None else "",
                         instrs=instrs, ipc=ipc, stall_top="", source="measure_variants.py via cce/run_st.py",
                         measured_on=MEASURED_ON, date=today, provenance="measured", valid=str(ok), note=note))
        print(f"   -> {'PASS' if ok else 'FAIL/NO-NUMBER'}  vf_real={m['vf_real']}  {note}", flush=True)
        with open(a.out, "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=LR.COLUMNS, lineterminator="\n")
            wr.writeheader()
            wr.writerows(rows)                                  # checkpoint after every run
    if not a.dry_run:
        good = sum(r["valid"] == "True" for r in rows)
        print(f"\n{good}/{len(rows)} runs produced a number; rows in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
