# A5 Instruction-Level Throughput Analysis

How to extract **data type**, **tile size**, and **elements-per-cycle** from a completed A5 simulation run.

## When to Use

- You ran `python3 tests/script/run_st.py -r sim -v a5 -t <testcase> -g <GTEST_FILTER>` and want to know the throughput of the underlying vector instruction.
- You want to verify a testcase passed (binary output vs golden) before analysing performance.
- You need to understand what tile shape and data type the GENERATE macro expanded to.

> **A3 equivalent**: for A2A3 see [a2a3-throughput.md](a2a3-throughput.md). Key differences are the log path, the core selection trick, the instruction name, and the tick-summary location.

---

## Step 1 — Verify Pass/Fail (binary comparison)

Log directory: `tests/npu/a5/src/st/build/<GTEST_FILTER>/`

Two files hold the result:
| File | Description |
|------|-------------|
| `output_z.bin` | Actual kernel output written to GM |
| `golden.bin`   | Reference (CPU-computed) output |

```bash
cmp output_z.bin golden.bin && echo PASS || echo FAIL
```

Or with Python for element-level diagnostics:

```python
import numpy as np

with open("output_z.bin", "rb") as f: data = f.read()
with open("golden.bin",   "rb") as f: gold = f.read()

out = np.frombuffer(data, dtype=np.float16)  # replace dtype with actual dst dtype
ref = np.frombuffer(gold, dtype=np.float16)

mismatches = np.where(out != ref)[0]
print(f"Mismatches: {len(mismatches)} / {len(out)}")
```

- **0 mismatches** → test passed.
- File size (bytes) / element size gives the total element count = `global_rows × global_cols`.

---

## Step 2 — Read Data Type and Tile Parameters from Source

The test case name encodes shape and type: `case_<type_name>_<gR>x<gC>`.

Source location: `tests/npu/a5/src/st/testcase/<TESTCASE>/main.cpp`

Macro pattern to look for:

```cpp
#define GENERATE_TCVT_TESTS(dst_type, src_type, type_name)
    TEST_F(TCVTTest, case_##type_name##_2x64)
    {
        test_tcvt<dst_type, src_type, /*gR*/2, /*gC*/64, /*tR*/2, /*tC*/64>();
    }
GENERATE_TCVT_TESTS(aclFloat16, float, fp32_fp16)
```

Template parameter order: `<DstType, SrcType, kGRows, kGCols, kTRows, kTCols>`.

So for `case_fp32_fp16_2x64`:
- **src dtype**: fp32 (float, 4 bytes)
- **dst dtype**: fp16 (aclFloat16/half, 2 bytes)
- **global shape**: 2 × 64 = 128 elements
- **tile shape**: 2 rows × 64 cols

---

## Step 3 — Find the Active Core (A5 Gotcha!)

**Problem**: `list_dir` on the build directory shows cores 22–31, each with `rvec.*` sub-logs. These are **empty** — they are just pre-allocated log slots.

The **actual executing core is core0**. Check with:

```bash
find tests/npu/a5/src/st/build/<GTEST_FILTER>/ -name "*.dump" -size +1k
```

All populated (>1 KB) dump files belong to `core0.*`. Example output:

```
.../core0.veccore0.rvec.ISU.dump
.../core0.veccore0.rvec.EXU.dump
.../core0.veccore0.ub.rd_log.dump
.../core0.veccore0.ub.wr_log.dump
```

> Do **not** look at `core22.veccore0.instr_log.dump` or similar — these are zero-byte files on A5 for single-core tests.

### Why A5 log structure differs from A3

| Aspect | A3 | A5 |
|--------|----|----|
| Active core | core0 | core0 (but core22–31 present in directory) |
| Main VEC log | `core0.veccore0.instr_log.dump` | `core0.veccore0.rvec.EXU.dump` |
| Pipeline model | In-order CCU Vec pipe | Out-of-order rvec engine (dual EXU0/EXU1) |
| Summary file | `core0_summary_log` (populated) | `core0_summary_log` (**also populated** — has `kernal total ticks` + PMU counters) |

---

## Step 4 — Extract Elements-per-Cycle from `rvec.EXU.dump`

File: `tests/npu/a5/src/st/build/<GTEST_FILTER>/core0.veccore0.rvec.EXU.dump`

### 4a. Find the vector conversion instruction

```bash
grep "RV_VCVT\|VCVT\|start:\|done" core0.veccore0.rvec.EXU.dump
```

Sample output for `case_fp32_fp16_2x64`:

```
[info] [0000001657] EXU instr_name RV_VCVT_F2F type.F322F16 instr_id 154 PC 13b50d20 retire 1663 vloop_id 1 vloop_pc 13b50d14 ele_cnt 0 exu_id:1
[info] [0000001658] EXU instr_name RV_VCVT_F2F type.F322F16 instr_id 158 PC 13b50d20 retire 1664 vloop_id 1 vloop_pc 13b50d14 ele_cnt 0 exu_id:0
[info] ++++++++++++++++++++++core: 0, subcore: 1, start: 210, tick: 2142, kernelId: 0, blkID: 0, blkDim: 1, ...done++++++++++++++++++++++.
```

### 4b. Interpret the RV_VCVT_F2F entries

| Field | Meaning |
|-------|---------|
| `[tick]` | Simulator cycle the instruction is issued |
| `instr_name RV_VCVT_F2F` | Rvec vector fp-to-fp conversion |
| `type.F322F16` | fp32 → fp16 |
| `exu_id:0` / `exu_id:1` | Dispatch target: EXU0 or EXU1 (dual execution units) |
| `vloop_id 1` | Vectorisation loop index (one per tile row) |
| `retire <tick>` | Cycle the instruction retires |

### 4c. Cross-check with ISU dispatch log (`rvec.ISU.dump`)

```bash
grep "RV_VCVT" core0.veccore0.rvec.ISU.dump
```

Expected output per row of the tile:
```
[0000001655] ISU_ISSUE RV_VCVT_F2F instr_id 154 ... pipe RVECEX vloop_id 1
[0000001656] ISU_ISSUE RV_VCVT_F2F instr_id 158 ... pipe RVECEX vloop_id 1
```

One ISU_ISSUE dispatched to EXU1 (tick 1655) and one to EXU0 (tick 1656), consecutively.

### 4d. Confirm bandwidth with `ub.rd_log.dump`

```bash
grep "RV_VLD" core0.veccore0.ub.rd_log.dump
```

Each `RV_VLD` (UB read feeding a VCVT) reads one tile row:

```
RV_VLD id:152 addr range 0x0000 – 0x00FF   # row 0: 256 bytes = 64 fp32 × 4B
RV_VLD id:156 addr range 0x0100 – 0x01FF   # row 1: 256 bytes = 64 fp32 × 4B
```

Address stride between rows = `kTCols × sizeof(src_dtype)` = 64 × 4 = 256 bytes.

### 4e. Compute elements-per-cycle

**A5 rvec VEC unit processes 256 bytes per cycle per EXU.**

```
bytes_per_RV_VCVT  = kTCols × sizeof(src_dtype)
                   = 64 × 4 (fp32) = 256 bytes

cycles_per_RV_VCVT = bytes_per_RV_VCVT / 256 = 1 cycle

elements_per_cycle = kTCols / cycles_per_RV_VCVT = 64
```

Number of RV_VCVT_F2F = `kGRows` (one per tile row) = 2 (ticks 1657 and 1658, delta = 1 cycle).

**Result: 64 elements / cycle** for fp32→fp16 on A5.

---

## General Formula

```
bytes_per_instr  = kTCols × sizeof(src_dtype)
cycles_per_instr = bytes_per_instr / 256          # A5 rvec EXU = 256 B/cycle
elems_per_cycle  = kTCols / cycles_per_instr
```

| src dtype | kTCols | bytes/instr | cycles/instr | elems/cycle |
|-----------|--------|-------------|--------------|-------------|
| fp32 (4B) | 64     | 256         | 1            | **64**      |
| fp16 (2B) | 128    | 256         | 1            | **128**     |
| int8 (1B) | 256    | 256         | 1            | **256**     |

---

## Step 5 — Extract Kernel Ticks and PMU Metrics from `core0_summary_log`

**A5 `core0_summary_log` is fully populated** (same as A3). It has both tick totals and PMU counters.

```bash
cat tests/npu/a5/src/st/build/<GTEST_FILTER>/core0_summary_log
```

Full sample output for `case_fp32_fp16_2x64`:

```
----------------------------- AiCore Summary Log -----------------------------
kernal total ticks : 1932
system total ticks : 2142
Trace_Name                                    | Total_Num
mte2_veccore0_su_busy_cycle                 | 513
mte3_veccore0_su_busy_cycle                 | 454
rvec_veccore0_busy_cycle                    | 57
rvec_veccore0_simd_busy_cycle               | 57
rvec_veccore0_simt_busy_cycle               | 0
CCU.scalar_veccore0_su_busy_cycle           | 1052
rvec_veccore0_sfu_busy_cycle                | 0
++++...core: 0, subcore: 1, start: 210, tick: 2142, ...done++++
```

| Field | Value | Meaning |
|-------|-------|---------|
| `kernal total ticks` | 1932 | Ticks from kernel entry to exit (compute window) |
| `system total ticks` | 2142 | End-to-end wall clock (includes task dispatch overhead) |
| `rvec_veccore0_simd_busy_cycle` | 57 | Cycles the rvec SIMD pipeline was active |
| `rvec_veccore0_sfu_busy_cycle` | 0 | Cycles the rvec SFU (special-function unit) was active |
| `mte2_veccore0_su_busy_cycle` | 513 | MTE2 (load) unit busy cycles |
| `mte3_veccore0_su_busy_cycle` | 454 | MTE3 (store) unit busy cycles |

> **Important**: Only `core0_summary_log` is populated. `core22_summary_log` through `core31_summary_log` contain only the header line (80 bytes). Always use `core0_summary_log`.

### Which metric is "elements per cycle"?

| Metric | Formula | Interpretation |
|--------|---------|----------------|
| Peak datapath | `kTCols / cycles_per_RV_VCVT` | Raw 256B/cycle datapath width (see Step 4) |
| Effective compute (accurate) | `total_elems / vf_real_execute_time` | Amortized over real VF execution (excl. icache prefetch) |
| Effective compute (approx) | `total_elems / rvec_veccore0_simd_busy_cycle` | Amortized over SIMD-active cycles (**includes icache prefetch overhead**) |
| Effective kernel | `total_elems / kernal_total_ticks` | Amortized over full kernel duration |

For the `case_fp32_fp16_2x64` example (128 elements):
- Peak: **64 elements/cycle** (256B datapath ÷ 4B fp32)
- Effective compute: 128 / 57 ≈ **2.24 elements/simd_cycle** (overhead dominates for small tiles)
- Effective kernel: 128 / 1932 ≈ **0.066 elements/kernel_tick**

> **Important**: `rvec_veccore0_simd_busy_cycle` includes icache prefetch time. For accurate per-VF compute latency, use `vf_real_execute_time` from `core0.veccore0.instr_log.dump` instead. See [VF Latency Extraction](../performance/vf-latency.md) for details.

> Small tiles show low effective throughput; larger tiles converge toward the peak. Use a **tiling sweep** to observe this convergence — see [Throughput Sweep](throughput-sweep.md).

---

## Step 5b — Extract Accurate VF Latency from Pop/Retired Logs

For precise per-VF cycle measurement (excluding icache prefetch), use `instr_popped_log.dump` and `instr_log.dump` instead of `simd_busy_cycle`.

```bash
# Find VF entries in the retired log — these contain vf_execute_time and vf_real_execute_time
grep "VF" core0.veccore0.instr_log.dump
```

Sample output:
```
[info] [00001671] (PC: 0x13b3e98c) PUSHQ : (Binary: 0x15420000) (ID: 000048) VF  addr: 0x13b56f00,instr_num: 0xf,, vf_execute_time: 125, vf_real_execute_time: 125
```

| Field | Meaning |
|-------|--------|
| `vf_execute_time` | Total VF latency (pop→retire), **includes icache prefetch** |
| `vf_real_execute_time` | Actual rvec execution time, **excludes icache prefetch** |
| icache overhead | `vf_execute_time - vf_real_execute_time` |

For single-VF ST testcases with warm icache, both values are typically equal. For multi-VF kernels (e.g. FlashAttention), icache overhead can be ~5-10%.

> → Full methodology: [VF Latency Extraction](../performance/vf-latency.md)

---

## Key Log Files (A5 reference)

| File | When to check |
|------|---------------|
| `output_z.bin` + `golden.bin` | Pass/fail verification |
| `core0_summary_log` | **Primary timing source**: `kernal total ticks`, `system total ticks`, `rvec_veccore0_simd_busy_cycle` |
| `core0.veccore0.instr_log.dump` | **VF latency source**: `vf_execute_time` and `vf_real_execute_time` per VF block (more accurate than `simd_busy_cycle`) |
| `core0.veccore0.instr_popped_log.dump` | VF pop (dispatch) timestamps; match with `instr_log.dump` by ID |
| `core0.veccore0.rvec.EXU.dump` | VEC instruction names, types, dispatch/retire ticks; `start`/`tick` line at end |
| `core0.veccore0.rvec.ISU.dump` | ISU dispatch to EXU0/EXU1, pipe assignment |
| `core0.veccore0.ub.rd_log.dump` | UB read addresses per RV_VLD (stride = row size in bytes) |
| `core0.veccore0.ub.wr_log.dump` | UB write trace for output |
| `core0.biu.rd_log.dump` + `wr_log.dump` | GM reads/writes |
| `ffts_verify_log0.log` | Task lifecycle — may be empty for tiny tests |

---

## Worked Example: `TCVTTest.case_fp32_fp16_2x64` on A5

| Property | Value | Source |
|----------|-------|--------|
| Source dtype | fp32 | `GENERATE_TCVT_TESTS(aclFloat16, float, fp32_fp16)` in main.cpp |
| Dest dtype | fp16 | same |
| Global shape | 2 × 64 = 128 elements | case name suffix `_2x64` |
| Tile shape | 2 × 64 | template params `kTRows=2, kTCols=64` |
| Active core | core0 | only core0 logs are >1 KB (core22–31 logs empty) |
| VEC instruction | RV_VCVT_F2F type.F322F16 | `rvec.EXU.dump` grep |
| VCVT count | 2 (one per row) | 2 tick entries at 1657, 1658 |
| Cycles per VCVT | 1 | tick delta = 1 |
| **Elements per cycle** | **64** | kTCols=64 / 1 cycle |
| Test result | Pass | 0/128 mismatches in output_z.bin vs golden.bin |
| Kernel ticks | 1932 | `core0_summary_log` → `kernal total ticks` |
| System ticks | 2142 | `core0_summary_log` → `system total ticks` |
| SIMD busy cycles | 57 | `core0_summary_log` → `rvec_veccore0_simd_busy_cycle` |

---

## A2A3 vs A5 Comparison Table

| | A3 | A5 |
|---|---|---|
| Run command | `run_st.py -r sim -v a3` | `run_st.py -r sim -v a5` |
| Build log dir | `tests/npu/a2a3/src/st/build/` | `tests/npu/a5/src/st/build/` |
| Active core | core0 always | core0 (core22–31 are empty stubs) |
| VEC log file | `core0.veccore0.instr_log.dump` | `core0.veccore0.rvec.EXU.dump` |
| Instruction name | `VCONV Conv_type:F32_F16R` | `RV_VCVT_F2F type.F322F16` |
| Pipeline model | In-order CCU Vec | Out-of-order rvec, dual EXU0/EXU1 |
| Throughput (fp32→fp16) | 64 elems/cycle | 64 elems/cycle |
| Kernel tick summary | `core0_summary_log` (`kernal total ticks`) | `core0_summary_log` (`kernal total ticks` + `rvec_veccore0_simd_busy_cycle`); EXU.dump last line is redundant |
| VF latency (accurate) | N/A (in-order pipe) | `instr_log.dump` VF line: `vf_real_execute_time` (excl. icache prefetch) |
