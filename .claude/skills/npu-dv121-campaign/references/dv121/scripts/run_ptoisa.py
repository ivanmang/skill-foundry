#!/usr/bin/env python3
"""Run a subset of the pto-isa A5 regression suite and capture gtest results
into the bench container's per-case log layout (so bench_registry.py can scan
it with no changes).

pto-isa's `tests/script/run_st.py -r sim -v a5 -t <test>` builds the testcase
with bisheng and runs the gtest binary on the Ascend910_9599 (A5) camodel
simulator. It prints gtest output to stdout and exits nonzero on failure — but
emits no `status`/`vf_ticks.txt` files like pto-vmi does. This adapter wraps it:
for each test, run it, parse gtest stdout, and write:

    <LOG_ROOT>/run_ptoisa_a5_logs/<test>/
        status      -> "PASS" | "FAIL (exit=N)"
        run.log     -> full stdout
        gtest.json  -> {passed:[...], failed:[...], n_passed, n_failed}

Then `bench_registry.py capture --logs <LOG_ROOT>` scans it unchanged.

The A5 camodel sim is ~200x slower than hardware and builds a full 32-core die
model (~5-6 GB RSS, minutes of init). A single small test is minutes; the full
161-test suite is a multi-hour overnight job. Run this on a box with enough RAM
(e.g. the A5 sim host), not a 7.4 GB laptop.

Usage:
    python3 run_ptoisa.py -t tadd                       # one test
    python3 run_ptoisa.py -T tests.txt                   # tests, one per line
    python3 run_ptoisa.py --all                          # all 161 a5 testcases
    python3 run_ptoisa.py -t tadd,tcvt                   # a few
    python3 run_ptoisa.py -t tadd --timeout 900

Env:
    PTO_ISA_DIR    (default $HOME/pto-isa)
    CANN_SETENV    (default $HOME/Ascend/cann-9.0.0-alpha.1/bin/setenv.bash)
    LOG_ROOT       (default <pto-isa>/logs  — same tree pto-vmi uses)
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

PTO_ISA_DIR = Path(os.environ.get("PTO_ISA_DIR", os.environ.get("PTO_ISA_DIR", str(Path.home() / "pto-isa"))))
CANN_SETENV = Path(os.environ.get("CANN_SETENV",
                                  os.environ.get("CANN_SETENV", str(Path.home() / "Ascend" / "cann-9.0.0-alpha.1" / "bin" / "setenv.bash"))))
LOG_ROOT = Path(os.environ.get("LOG_ROOT", str(PTO_ISA_DIR / "logs")))
SUITE_DIR_NAME = "run_ptoisa_a5_logs"
RUN_ST = "tests/script/run_st.py"
A5_TESTCASE_DIR = PTO_ISA_DIR / "tests" / "npu" / "a5" / "src" / "st" / "testcase"

# gtest markers
RE_OK = re.compile(r"^\[\s+OK\s+\]\s+(\S+)")
RE_FAIL = re.compile(r"^\[\s+FAILED\s+\]\s+(\S+)")
RE_PASSED_SUMMARY = re.compile(r"^\[\s+PASSED\s+\]\s+(\d+)\s+test")
RE_FAILED_SUMMARY = re.compile(r"^\[\s+FAILED\s+\]\s+(\d+)\s+test")


def list_all_tests() -> list[str]:
    if not A5_TESTCASE_DIR.is_dir():
        return []
    return sorted(p.name for p in A5_TESTCASE_DIR.iterdir()
                  if p.is_dir() and (p / "main.cc").exists() or (p / "main.cpp").exists())


def parse_gtest(stdout: str) -> dict:
    """Extract pass/fail case lists + counts from gtest stdout."""
    passed, failed = [], []
    for line in stdout.splitlines():
        m = RE_OK.match(line)
        if m:
            passed.append(m.group(1))
        m = RE_FAIL.match(line)
        if m and "test" not in m.group(1).lower():  # skip summary "X tests" lines
            failed.append(m.group(1))
    # summary lines are authoritative for counts when present
    n_passed = None
    n_failed = None
    for line in stdout.splitlines():
        m = RE_PASSED_SUMMARY.match(line)
        if m:
            n_passed = int(m.group(1))
        m = RE_FAILED_SUMMARY.match(line)
        if m:
            n_failed = int(m.group(1))
    if n_passed is None:
        n_passed = len(passed)
    if n_failed is None:
        n_failed = len(failed)
    return {"passed": passed, "failed": failed, "n_passed": n_passed, "n_failed": n_failed}


def run_one(test: str, timeout: int, env_source: Path) -> tuple[int, str, float]:
    """Run run_st.py for one test; return (exit_code, stdout, elapsed_s)."""
    cmd = ["python3", RUN_ST, "-r", "sim", "-v", "a5", "-t", test]
    # run_st.py needs ASCEND_HOME_PATH; source the CANN env in the same shell.
    shell_cmd = f"source {shlex.quote(str(env_source))} && {shlex.join(cmd)}"
    t0 = time.time()
    try:
        proc = subprocess.run(
            ["bash", "-c", shell_cmd], cwd=str(PTO_ISA_DIR),
            capture_output=True, text=True, timeout=timeout,
        )
        out = proc.stdout + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode, out, time.time() - t0
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") + ("\n" + (e.stderr or "") if e.stderr else "")
        out += f"\n[run_ptoisa] TIMEOUT after {timeout}s\n"
        return 124, out, time.time() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description="Run pto-isa A5 tests, capture gtest results for the bench container.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("-t", "--tests", help="comma-separated test names (e.g. tadd,tcvt)")
    g.add_argument("-T", "--tests-file", help="file with one test name per line")
    g.add_argument("--all", action="store_true", help="all a5 testcases")
    ap.add_argument("--timeout", type=int, default=600, help="per-test timeout in seconds (default 600)")
    ap.add_argument("--log-root", default=str(LOG_ROOT), help=f"log root (default {LOG_ROOT})")
    args = ap.parse_args()

    if args.all:
        tests = list_all_tests()
        if not tests:
            print(f"error: no testcases found under {A5_TESTCASE_DIR}", file=sys.stderr)
            return 2
    elif args.tests_file:
        tests = [ln.strip() for ln in Path(args.tests_file).read_text().splitlines()
                 if ln.strip() and not ln.startswith("#")]
    else:
        tests = [t.strip() for t in args.tests.split(",") if t.strip()]

    suite_dir = Path(args.log_root) / SUITE_DIR_NAME
    suite_dir.mkdir(parents=True, exist_ok=True)

    if not CANN_SETENV.is_file():
        print(f"error: CANN setenv not found: {CANN_SETENV}", file=sys.stderr)
        return 2
    if not (PTO_ISA_DIR / RUN_ST).is_file():
        print(f"error: run_st.py not found at {PTO_ISA_DIR / RUN_ST}", file=sys.stderr)
        return 2

    print(f"[run_ptoisa] {len(tests)} test(s) -> {suite_dir}  (per-test timeout {args.timeout}s)")
    summary = []
    for i, test in enumerate(tests, 1):
        case_dir = suite_dir / test
        case_dir.mkdir(parents=True, exist_ok=True)
        print(f"[{i}/{len(tests)}] {test} ...", flush=True)
        rc, out, elapsed = run_one(test, args.timeout, CANN_SETENV)
        gtest = parse_gtest(out)
        status = "PASS" if (rc == 0 and gtest["n_failed"] == 0) else f"FAIL (exit={rc})"
        (case_dir / "status").write_text(status)
        (case_dir / "run.log").write_text(out)
        import json
        (case_dir / "gtest.json").write_text(json.dumps(gtest, indent=2) + "\n")
        bucket = "PASS" if status == "PASS" else "FAIL"
        print(f"   -> {bucket}  ({gtest['n_passed']} passed, {gtest['n_failed']} failed, {elapsed:.0f}s)")
        summary.append((test, bucket, gtest["n_passed"], gtest["n_failed"], elapsed))

    print("\n=== run_ptoisa summary ===")
    np = sum(1 for s in summary if s[1] == "PASS")
    nf = len(summary) - np
    for test, bucket, p, f, e in summary:
        print(f"  {bucket:4s}  {test:28s} pass={p} fail={f}  {e:.0f}s")
    print(f"\n{np}/{len(summary)} tests PASS, {nf} FAIL")
    print(f"[run_ptoisa] results under {suite_dir}/  -> "
          f"capture with: python3 scripts/bench_registry.py capture --logs {args.log_root}")
    return 0 if nf == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
