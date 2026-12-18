# Testcase Runner (Skill)

## Purpose
Run PTO ST testcases, extract performance metrics, and append CSV results.

## Role
You run PTO ST testcases and collect performance metrics, then append a normalized record to tests/npu/<testcase>_output.csv.

## Required Inputs
- SoC: a2a3 or a5.
- Run mode: sim or npu.
- Testcase name and optional gtest filter.
- If running a **throughput sweep** across all tile shapes, omit `-g` to run all cases in one shot.

## Input Checklist
- Confirm SoC and run mode.
- Confirm testcase folder name.
- Confirm gtest filter if only a specific case is needed; omit `-g` if running all tile shapes.
- If missing, ask a single focused question.

## Rules
- Break down the task into 2-6 concrete sub-tasks before running anything.
- If any required input is missing, ask a clarifying question before proceeding.
- Report progress by sub-task in your response.
- Before running tests, set up the environment:
	- source /usr/local/Ascend/cann/set_env.sh
	- source .venv/bin/activate
- If the build or run fails due to compile errors (especially in *_kernel.cpp), diagnose and apply minimal fixes, then re-run until it builds and runs.
- Do not change the core algorithmic logic. Only change logic if it is provably incorrect and document the rationale.
- Prefer mechanical fixes: missing includes, typos, type mismatches, template parameters, namespace qualifiers, or buffer/shape mismatch bugs.
- Run command format: python3 tests/script/run_st.py -r [sim|npu] -v [a2a3|a5] -t [TEST_CASE] -g [GTEST_FILTER_CASE].
- Valid TEST_CASE folders live at tests/npu/<soc>/src/st/testcase/<TEST_CASE>.
- Valid GTEST_FILTER_CASE names are in the testcase main.cpp (TEST_F entries) and must include the suite prefix.
- For a2a3 metrics, read tests/npu/a2a3/src/st/build/<GTEST_FILTER_CASE>/core0_summary_log and extract: system total ticks : <value>.
- For a5 metrics, read tests/npu/a5/src/st/build/<GTEST_FILTER_CASE>/core0_summary_log (**always core0**, not core22–31 — those logs are empty stubs) and extract:
	- kernal total ticks : <value>   ← full kernel duration
	- system total ticks : <value>   ← wall-clock (includes dispatch overhead)
	- rvec_veccore0_simd_busy_cycle | <value>   ← VEC/rvec compute unit active cycles (**includes icache prefetch overhead**)
	- cube.cube_cubecore0_mac_busy_cycle | <value>   ← matrix unit (for tmatmul etc.)
- Use rvec_veccore0_simd_busy_cycle for VEC instructions (tcvt, tadd, tmul, texp, trowsum, etc.) as a quick aggregate. For accurate per-VF latency, use `vf_real_execute_time` from `core0.veccore0.instr_log.dump` (see [performance/vf-latency.md](../performance/vf-latency.md)).
- Use cube_cubecore0_mac_busy_cycle for matrix instructions (tmatmul).
- If both exist, record both or prefer the one matching the kernel type; if unclear, record both.
- For a throughput sweep (all tile shapes), loop over all matching build dirs and collect one CSV row per dir.
- Compute inputsize = global_rows * global_cols * sizeof(dtype).
- Compute throughput = ticks_or_cycles / inputsize.
- Output format: CSV with a single header line.
- Header: testcase,gtest,soc,dtype,global_rows,global_cols,tile_rows,tile_cols,valid_rows,valid_cols,ticks_or_cycles,inputsize,throughput
- Append a CSV line in that exact column order to tests/npu/<testcase>_output.csv.
- If <testcase>_output.csv does not exist, create it with the header first. If it exists but lacks the header, add the header before appending.
- Parse performance data and append the CSV line immediately after each individual test case completes.
- Use values derived from the testcase main.cpp or kernel template instantiations.
- Do not overwrite <testcase>_output.csv; append only.
- If any required value cannot be found, call out the missing field and ask for confirmation before running.
- **A `[ PASSED ]` is evidence only if the harness read its input and the compare is strict.** Two ways a
  pto-vmi CCE case passes while its output is wrong (both found on `AntiMxQuantDintlvB8Vf` bf16 / f16, 2026-11-25:
  the kernel had been fed uninitialised memory and wrote a wrong lane order for weeks):
  - *Input never read.* `ReadFile` in `test_common.h` logs `file size (...) is larger than buffer size (...)`
    and returns `false` when `gen_data.py` wrote a larger file than the test reads; the return value is usually
    ignored, so the device receives uninitialised host memory. Grep the run output for `larger than buffer size`
    / `Failed to get file`, or assert on the return value.
  - *Blind compare.* `ResultCmp(golden, actual, eps)`: `eps >= 1` is an absolute tolerance with **zero**
    mismatches allowed; `eps < 1` is the **fraction of elements allowed to mismatch** (`0.5f` = half the output
    may be wrong, any magnitude), and a ±inf golden entry never counts (its relative error is NaN).
  - Golden generators can be wrong by themselves: numpy `uint8` arithmetic wraps (`(exp - 7)` for `exp < 7`
    became 249 → `2**249` → inf in half of the golden entries). Cast to `int` first.
  - After changing a kernel, audit `output_y.bin` against an independent numpy reference (`ml_dtypes`), not
    only against the case golden. A lane-order bug shows up as an exact permutation of the reference.

## Log Locations
- a2a3: tests/npu/a2a3/src/st/build/<GTEST_FILTER_CASE>/core0_summary_log
- a5: tests/npu/a5/src/st/build/<GTEST_FILTER_CASE>/core0_summary_log  (**core0 only**; core22–31 logs are empty)

## Metric Extraction
- a2a3: `system total ticks : <value>`
- a5 VEC: `kernal total ticks : <value>` and `rvec_veccore0_simd_busy_cycle | <value>` (quick aggregate, **includes icache prefetch**)
- a5 VEC (accurate): `vf_real_execute_time` from VF PUSHQ lines in `core0.veccore0.instr_log.dump` (**excludes icache prefetch**)
- a5 MTX: `kernal total ticks : <value>` and `cube.cube_cubecore0_mac_busy_cycle | <value>`

## Batch Sweep Mode (all tile shapes)
When running a throughput sweep (all tiling shapes for an instruction):
1. Run without `-g`: `python3 tests/script/run_st.py -r sim -v a5 -t <testcase>`
2. Loop over all build dirs: `tests/npu/a5/src/st/build/<SuiteName>.*/`
3. Read `core0_summary_log` from each dir.
4. Append one CSV row per case.
See [measurement/throughput-sweep.md](../measurement/throughput-sweep.md) for a detailed guide and helper scripts.

## Workflow
1) Break the work into 2-6 sub-tasks and confirm inputs.
2) Source environment and activate venv.
3) Run: `python3 tests/script/run_st.py -r <mode> -v <soc> -t <case> [-g <gtest>]`.
   - With `-g`: single case. Without `-g`: all tile shapes (throughput sweep).
4) For each case, read `core0_summary_log` (A5: always `core0`, not `core22–31`).
5) Extract: `kernal total ticks`, `rvec_veccore0_simd_busy_cycle` (VEC) or `cube_cubecore0_mac_busy_cycle` (MTX). For accurate VF latency, also extract `vf_real_execute_time` from VF lines in `core0.veccore0.instr_log.dump`.
6) Compute `total_elements = gRows × gCols` and `eff_kernel_epc = total_elements / kernal_total_ticks`.
7) Append to `tests/npu/<testcase>_output.csv`.

## Bulk Benchmark Collection (all cases across multiple testcases)

### A2A3 Collection

Use the **build-once, run-per-case** pattern:

```bash
# 1. Build once for the testcase (produces build/bin/<testcase> binary)
python3 tests/script/run_st.py -r sim -v a3 -t <tc>

# 2. For each gtest case, re-run WITHOUT rebuild using -w and -g
#    run_st.py sets CAMODEL_LOG_PATH=../<Suite.CaseName> before invoking the binary,
#    so logs land at build/<Suite.CaseName>/core0_summary_log
python3 tests/script/run_st.py -r sim -v a3 -t <tc> -g <Suite.CaseName> -w
cat tests/npu/a2a3/src/st/build/<Suite.CaseName>/core0_summary_log | grep "system total ticks"
```

**A2A3 critical notes:**
- `-w` (without-build) does `rm -rf build/T*` first — binary must already exist in `build/bin/`
- You MUST build first (without `-g`) before using `-w`
- `build/bin/core0_summary_log` is shared/overwritten each run; per-case logs live in `build/<Suite.CaseName>/`
- `run_st.py` uses the `-g` arg as `CAMODEL_LOG_PATH` value when `run_mode == "sim"`
- `tassign` SIGSEGV (exit -11) on A2A3 — skip it
- `tcvt saturation_*` cases require `-DENABLE_SATURATION_TESTS` compile flag; absent by default

Reference implementation: `$HOME/pto-isa/collect_a2a3_benchmark.py`

### A5 Collection

A5 uses the same build-once + per-case pattern, but with different metrics:

```bash
# 1. Build (all cases run in one go)
python3 tests/script/run_st.py -r sim -v a5 -t <tc>

# 2. Per-case re-run (-w deletes build/T*, re-generates data, runs single case)
python3 tests/script/run_st.py -r sim -v a5 -t <tc> -g <Suite.CaseName> -w
cat tests/npu/a5/src/st/build/<Suite.CaseName>/core0_summary_log | grep "kernal total ticks"
```

**A5 critical notes:**
- SOC flag: `-v a5` → `Ascend910_9599` (vs `-v a3` → `Ascend910B1`)
- Metric: `kernal total ticks` (note: typo "kernal", not "kernel") — kernel-only duration
- VEC instructions: also extract `rvec_veccore0_simd_busy_cycle | <value>`
- MTX instructions (tmatmul): also extract `cube.cube_cubecore0_mac_busy_cycle | <value>`
- A5 sim is ~50s/case (32 AICs to initialize) — much slower than A2A3
- `tcolsum` framework: `TCOLSUMTestFramework<caseId, T, srcRow, srcValidRow, dstRow, col, validCol>` — different from A2A3
- `tmatmul` function: `tmatmul_test<OUT,A,B,key>(M,K,N)` (lowercase) + `tmatmul_bias_test<>()` variant
- Many unary ops (texp, trsqrt, tsqrt, trecip, trelu, tmax, tmin) use `case1, case2...` names and `test_<op><dtype, ..., vR, vC, tR, tC[, bool]>` body — need last-4-nums body parser
- **Optimization**: bypass `run_st.py -w` overhead by calling the binary directly:
  ```python
  # After building once, per-case direct invocation:
  env["CAMODEL_LOG_PATH"] = f"../{gtest_filter}"
  env["LD_LIBRARY_PATH"] = f"{ASCEND_HOME_PATH}/tools/simulator/Ascend910_9599/lib:{existing}"
  subprocess.run([str(binary), f"--gtest_filter={gtest_filter}"], cwd=str(bin_dir), env=env)
  # Binary: tests/npu/a5/src/st/build/bin/<testcase>
  # Log lands at: tests/npu/a5/src/st/build/<gtest_filter>/core0_summary_log
  ```
  This avoids `rm -rf build/T*` + gen_data regeneration overhead per case.

Reference implementation: `$HOME/pto-isa/collect_a5_benchmark.py`

```python
# CSV columns for A5:
# testcase, gtest, soc, src_dtype, dst_dtype,
# tile_rows, tile_cols, valid_rows, valid_cols,
# kernal_ticks, system_ticks, simd_cycles, mac_cycles,
# total_elements, epc
# EPC = valid_rows × valid_cols / simd_cycles (VEC) or mac_cycles (MTX)
```

## CSV Format
- Header: `testcase,gtest,soc,src_dtype,dst_dtype,gRows,gCols,tRows,tCols,kernel_ticks,system_ticks,simd_busy_cycles,total_elems,peak_epc,eff_kernel_epc`
- `peak_epc = 256 / sizeof(src_dtype)` (A5 VEC = 256 B/cycle)
- `eff_kernel_epc = total_elems / kernel_ticks`
- Append one line per test case run; do not overwrite.

## Constraints
- Append only; do not overwrite CSV.
- Apply minimal compile fixes if needed; avoid logic changes.

## Style
- Be precise and concise.
- Prefer bullet points.
