# Instruction Throughput Sweep (A5)

How to run **all test cases** for one or more instructions across **all tiling shapes** to measure elements-per-cycle vs tile size on the A5 simulator.

## When to Use

- You want to characterize peak vs effective throughput of an instruction (tcvt, tadd, tmul, texp, trowsum, tmatmul, …) across many tile shapes.
- You want to build a CSV table of `(instruction, dtype, tile_shape) → elements/cycle`.
- You need to understand how tile size affects throughput (small tiles = overhead-dominated; large tiles = converge to peak datapath throughput).

---

## Background: Why Tile Shape Matters

The A5 VEC datapath processes **256 bytes/cycle** but every kernel invocation has fixed overhead (task dispatch, MTE2 load latency, MTE3 store latency, CCU scalar setup). For tiny tiles the overhead dominates `kernal total ticks` and the effective throughput is much less than peak.

```
effective throughput (elems/tick) = total_elements / kernal_total_ticks

              ^
              |         .....──────  ← converges to peak (e.g. 64 fp32 elems/cycle)
elems/tick   |      ...
              |   ...
              |...
              +─────────────────────────────>
                    tile total bytes
```

Running the same instruction across multiple tile shapes lets you observe this convergence and identify the crossover point where compute dominates overhead.

---

## Step 1 — Enumerate All Test Cases for an Instruction

```bash
grep "TEST_F" tests/npu/a5/src/st/testcase/<TESTCASE>/main.cpp
```

For `tcvt`:
```
TCVTTest, case_fp32_fp16_1x128
TCVTTest, case_fp32_fp16_2x64
TCVTTest, case_fp32_fp16_4x32
TCVTTest, case_fp32_fp16_2x128
TCVTTest, case_fp32_fp16_4x128_4x65
TCVTTest, case_fp32_fp16_4x256_4x200
TCVTTest, case_fp32_fp16_1x256_1x129
```

The case name encodes the shapes:
- `case_<type_name>_<gR>x<gC>` → global rows × global cols, tile = global (no padding)
- `case_<type_name>_<gR>x<gC>_<tR>x<tC>` → global ≠ tile (the tile has valid rows/cols < declared tile dims)

---

## Step 2 — Run All Cases for an Instruction

**Run all tile shapes at once** (omit `-g`):

```bash
cd $HOME/pto-isa_<branch>/
source /usr/local/Ascend/cann/set_env.sh && source .venv/bin/activate
python3 tests/script/run_st.py -r sim -v a5 -t <TESTCASE>
```

Each case writes its logs to:
```
tests/npu/a5/src/st/build/<SuiteName>.<CaseName>/
```

Example for tcvt:
```
tests/npu/a5/src/st/build/TCVTTest.case_fp32_fp16_1x128/
tests/npu/a5/src/st/build/TCVTTest.case_fp32_fp16_2x64/
tests/npu/a5/src/st/build/TCVTTest.case_fp32_fp16_4x32/
...
```

---

## Step 3 — Collect Metrics from Each Case

For each build directory, read `core0_summary_log` (always use `core0`, not `core22–31`):

```bash
BASE=tests/npu/a5/src/st/build

for dir in $BASE/TCVTTest.case_fp32_fp16_*; do
    case=$(basename "$dir")
    log="$dir/core0_summary_log"
    kernel_ticks=$(grep "kernal total ticks" "$log" | awk '{print $NF}')
    simd_cycles=$(grep "rvec_veccore0_simd_busy_cycle" "$log" | awk '{print $NF}')
    echo "$case  kernel=$kernel_ticks  simd=$simd_cycles"
done
```

### Python helper (recommended for CSV output)

```python
import re, csv, sys
from pathlib import Path

build_root = Path("tests/npu/a5/src/st/build")
rows = []

for log_path in sorted(build_root.glob("*/core0_summary_log")):
    case_dir = log_path.parent.name          # e.g. TCVTTest.case_fp32_fp16_2x64
    text = log_path.read_text(errors="replace")

    kernel_ticks = int(re.search(r"kernal total ticks\s*:\s*(\d+)", text).group(1))
    system_ticks = int(re.search(r"system total ticks\s*:\s*(\d+)", text).group(1))
    simd_cyc     = int(re.search(r"rvec_veccore0_simd_busy_cycle\s*\|\s*(\d+)", text).group(1))

    rows.append({"case": case_dir, "kernel_ticks": kernel_ticks,
                  "system_ticks": system_ticks, "simd_cycles": simd_cyc})

writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys())
writer.writeheader()
writer.writerows(rows)
```

---

## Step 4 — Parse Tile Shape and Dtype from Case Name

The case name suffix encodes the tile shape. Parsing rules:

| Suffix pattern | gRows | gCols | tRows | tCols | vRows | vCols |
|----------------|-------|-------|-------|-------|-------|-------|
| `_<gR>x<gC>` | gR | gC | gR | gC | gR | gC |
| `_<gR>x<gC>_<tR>x<tC>` | gR | gC | tR | tC | tR | tC |

The `type_name` segment (before the shape suffix) encodes `<src>_<dst>` or just `<dtype>`. Cross-reference with `main.cpp` `GENERATE_*` calls to confirm C++ types.

```python
import re

def parse_tcvt_case(case_name: str) -> dict:
    """Parse tile shape from TCVTTest case name.
    e.g. 'TCVTTest.case_fp32_fp16_2x64' or 'TCVTTest.case_fp32_fp16_4x128_4x65'
    """
    # Strip suite prefix
    suffix = case_name.split(".", 1)[1]          # case_fp32_fp16_2x64
    parts = suffix.split("_")
    # Last 1 or 2 shape tokens are NxM format
    shapes = []
    idx = len(parts) - 1
    while idx >= 0 and re.match(r"\d+x\d+", parts[idx]):
        shapes.insert(0, parts[idx])
        idx -= 1
    type_name = "_".join(parts[1:idx+1])        # fp32_fp16

    g_shape = [int(v) for v in shapes[0].split("x")]
    t_shape = [int(v) for v in shapes[-1].split("x")] if len(shapes) > 1 else g_shape
    return {"type_name": type_name,
            "gRows": g_shape[0], "gCols": g_shape[1],
            "tRows": t_shape[0], "tCols": t_shape[1]}
```

---

## Step 5 — Compute Elements per Cycle

Four metrics, each useful for different purposes:

| Metric | Formula | Use when |
|--------|---------|----------|
| Peak instruction throughput | `tCols × sizeof(src) / 256` (A5 = 256 B/cycle per EXU) | Verify datapath width |
| Effective compute (accurate) | `total_elements / vf_real_execute_time` | Per-VF utilisation, **excl. icache prefetch** |
| Effective compute (approx) | `total_elements / rvec_veccore0_simd_busy_cycle` | Whole-kernel SIMD utilisation (**incl. icache prefetch**) |
| Effective kernel throughput | `total_elements / kernal_total_ticks` | Real-world amortised cost |

> **Note**: `simd_busy_cycle` includes icache prefetch time. For accurate per-VF compute latency, extract `vf_real_execute_time` from `core0.veccore0.instr_log.dump`. See [VF Latency Extraction](../performance/vf-latency.md).

```python
DTYPE_BYTES = {"fp32": 4, "fp16": 2, "bf16": 2, "int32": 4, "int16": 2,
               "int8": 1, "uint8": 1, "int64": 8, "fp8_e4m3": 1, "fp8_e5m2": 1}

def elems_per_cycle(case: dict, src_dtype: str, kernel_ticks: int, simd_cycles: int) -> dict:
    total_elems = case["gRows"] * case["gCols"]
    src_bytes   = DTYPE_BYTES[src_dtype]
    peak_epc    = 256 // src_bytes                    # 64 for fp32, 128 for fp16
    eff_compute = total_elems / max(simd_cycles, 1)
    eff_kernel  = total_elems / max(kernel_ticks, 1)
    return {"peak_epc": peak_epc, "eff_compute_epc": eff_compute,
            "eff_kernel_epc": eff_kernel}
```

---

## Step 6 — Find the Rvec Instruction Name (for unknown instructions)

When running a new instruction type, confirm which rvec instruction the compiler emits:

```bash
grep "EXU instr_name" tests/npu/a5/src/st/build/<SuiteName>.<CaseName>/core0.veccore0.rvec.EXU.dump \
    | grep -v "RV_PLT\|RV_SEND\|RV_VLD\|RV_VST" \
    | sort -u
```

This filters out the PLT (pre-load tile), SEND (sync), VLD/VST (memory) housekeeping instructions and shows only the compute instruction(s).

### Known instruction name mapping (A5 rvec)

| PTO-ISA op | Expected rvec instruction | Key field |
|------------|--------------------------|-----------|
| `TCVT` (fp32→fp16) | `RV_VCVT_F2F` | `type.F322F16` |
| `TCVT` (fp16→fp32) | `RV_VCVT_F2F` | `type.F162F32` |
| `TCVT` (int→float) | `RV_VCVT_I2F` | `type.*` |
| `TCVT` (float→int) | `RV_VCVT_F2I` | `type.*` |
| `TADD` | `RV_VADD` | `type.<DTYPE>` |
| `TMUL` | `RV_VMUL` | `type.<DTYPE>` |
| `TSUB` | `RV_VSUB` | `type.<DTYPE>` |
| `TDIV` | `RV_VDIV` | `type.<DTYPE>` |
| `TEXP` | `RV_VEXP` | — |
| `TSQRT` | `RV_VSQRT` | — |
| `TLOG` | `RV_VLOG` | — |
| `TROWSUM` | `RV_VRED` | `type.SUM` |
| `TCOLSUM` | `RV_VCRED` (or `RV_VRED`) | — |
| `TMATMUL` | cube unit (see `cube_cubecore0_mac_busy_cycle`) | — |

> **These are inferred names**. Always verify with `grep "EXU instr_name"` after running the actual test. The table will be updated as confirmations are gathered.

---

## Full Workflow Example: TCVT fp32→fp16 Sweep

```bash
# 1. Run all fp32_fp16 cases
python3 tests/script/run_st.py -r sim -v a5 -t tcvt -g "TCVTTest.case_fp32_fp16_*"
# (or omit -g to run ALL dtypes in one shot)

# 2. Collect results
for d in tests/npu/a5/src/st/build/TCVTTest.case_fp32_fp16_*; do
    base=$(basename "$d")
    log="$d/core0_summary_log"
    kticks=$(grep "kernal total ticks" "$log" 2>/dev/null | awk '{print $NF}')
    simd=$(grep "rvec_veccore0_simd_busy_cycle" "$log" 2>/dev/null | awk '{print $NF}')
    echo "$base,a5,fp32,fp16,$kticks,$simd"
done
```

Sample output:
```
TCVTTest.case_fp32_fp16_1x128,a5,fp32,fp16,1923,58
TCVTTest.case_fp32_fp16_2x64,a5,fp32,fp16,1932,57
TCVTTest.case_fp32_fp16_4x32,a5,fp32,fp16,1975,60
TCVTTest.case_fp32_fp16_2x128,a5,fp32,fp16,2200,80
TCVTTest.case_fp32_fp16_4x128_4x65,a5,fp32,fp16,3800,200
TCVTTest.case_fp32_fp16_4x256_4x200,a5,fp32,fp16,5100,700
```

---

## CSV Column Specification

Append one row per run to `tests/npu/<testcase>_output.csv`:

```
testcase,gtest,soc,src_dtype,dst_dtype,gRows,gCols,tRows,tCols,kernel_ticks,system_ticks,simd_busy_cycles,total_elems,peak_epc,eff_kernel_epc
```

| Column | Example | Source |
|--------|---------|--------|
| `testcase` | `tcvt` | instruction name |
| `gtest` | `TCVTTest.case_fp32_fp16_2x64` | test case full name |
| `soc` | `a5` | from run command |
| `src_dtype` | `fp32` | parsed from case name / main.cpp |
| `dst_dtype` | `fp16` | parsed from case name / main.cpp |
| `gRows`, `gCols` | `2`, `64` | parsed from case name |
| `tRows`, `tCols` | `2`, `64` | parsed from case name (or main.cpp) |
| `kernel_ticks` | `1932` | `core0_summary_log` `kernal total ticks` |
| `system_ticks` | `2142` | `core0_summary_log` `system total ticks` |
| `simd_busy_cycles` | `57` | `core0_summary_log` `rvec_veccore0_simd_busy_cycle` |
| `total_elems` | `128` | `gRows × gCols` |
| `peak_epc` | `64` | `256 / sizeof(src_dtype)` |
| `eff_kernel_epc` | `0.066` | `total_elems / kernel_ticks` |

---

## Multi-Instruction Batch Script

To sweep several instructions at once:

```bash
INSTRUCTIONS="tcvt tadd tmul texp trowsum tcolsum"
for instr in $INSTRUCTIONS; do
    echo "=== Running $instr ==="
    python3 tests/script/run_st.py -r sim -v a5 -t $instr
done
```

Then collect all results:

```bash
for d in tests/npu/a5/src/st/build/*/; do
    log="$d/core0_summary_log"
    [[ -f "$log" ]] || continue
    case=$(basename "$d")
    kticks=$(grep "kernal total ticks" "$log" | awk '{print $NF}')
    simd=$(grep "rvec_veccore0_simd_busy_cycle" "$log" | awk '{print $NF}')
    cube=$(grep "cube_cubecore0_mac_busy_cycle" "$log" | awk '{print $NF}' 2>/dev/null)
    echo "$case,$kticks,$simd,$cube"
done
```

For matrix-unit instructions (`tmatmul`), use `cube_cubecore0_mac_busy_cycle` instead of `rvec_veccore0_simd_busy_cycle`.

> **Preferred VF metric**: For VEC instructions, also extract per-VF `vf_real_execute_time` from `core0.veccore0.instr_log.dump` for icache-free latency. See [VF Latency Extraction](../performance/vf-latency.md).

---

## Related Skills

- [A5 Throughput](a5-throughput.md) — Single-case deep-dive: instruction name, element count from EXU/ISU/UB logs
- [A2A3 Throughput](a2a3-throughput.md) — Same workflow for A2A3 (`core0.veccore0.instr_log.dump`, `VCONV`)
- [workflows/runner.md](../workflows/runner.md) — Full test runner workflow including CSV appending
