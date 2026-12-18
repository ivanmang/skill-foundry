# debug_precision.py — PTO Precision Debugging Tool

General-purpose precision checker for A3/A5 simulator dump logs. Verifies data integrity at each stage of the hardware pipeline for any PTO-ISA operation.

---

## Quick Start

```bash
# Minimal: auto-detect op, run all stages
python3 debug_precision.py --dump-dir build/TADDTest.case_float_64x64_64x64_64x64_64x64

# With golden comparison
python3 debug_precision.py \
  --dump-dir build/TADDTest.case_float_64x64_64x64_64x64_64x64 \
  --golden-dir testcase/tadd \
  --dtype float32
```

---

## Command-Line Options

| Option | Default | Description |
|--------|---------|-------------|
| `--dump-dir` | *(required)* | Path to the simulator dump log directory |
| `--golden-dir` | `None` | Directory containing `input1.bin`, `input2.bin`, `golden.bin` for comparison |
| `--output-dir` | `./precision_output` | Where to save extracted `.bin` files and reports |
| `--op` | `auto` | PTO operation name. `auto` detects from `instr_log.dump` |
| `--arch` | `a5` | Architecture: `a3` or `a5` |
| `--pipe` | `auto` | Pipeline: `auto`, `vec`, or `cube` |
| `--dtype` | `float32` | Element data type: `float32`, `float16`, `int32`, `int16`, `int8` |
| `--check-stage` | `all` | Comma-separated list of stages to run (see below) |
| `--atol` | `-1` (auto) | Absolute tolerance override. `-1` = auto per op/dtype |
| `--json-report` | `None` | Path to write a structured JSON report |

---

## Pipelines and Stages

### VEC Pipeline (default for most ops)

Data flow: **GM → UB (TLOAD) → VF compute → UB → GM (TSTORE)**

| Stage | Name | What it checks |
|-------|------|----------------|
| 1 | `gm_load` | GM read (`biu.rd_log`) — compares against `input*.bin` if golden dir provided |
| 2 | `ub_write` | UB write (`ub.wr_log`) — verifies TLOAD data matches GM read |
| 3 | `vec_compute` | VF execution (`rvec_pv.dump`) — verifies compute output matches expected |
| 4 | `ub_read` | UB read (`ub.rd_log`) — extracts TSTORE source data |
| 5 | `gm_write` | GM write (`biu.wr_log`) — verifies UB_rd == GM_wr and GM_wr == `golden.bin` |

### CUBE Pipeline (for TMATMUL)

Data flow: **GM → L1 (TLOAD) → L0A/L0B (TEXTRACT) → Acc (MMAD) → GM (TSTORE)**

| Stage | Name | What it checks |
|-------|------|----------------|
| 1 | `cube_gm_load` | GM → L1 DMA read — compares against `input*.bin` |
| 2 | `cube_gm_write` | Acc → GM (FIXP store) — compares against `golden.bin` |

### Selecting stages

```bash
# Run only the VF compute check
python3 debug_precision.py --dump-dir build/... --check-stage vec_compute

# Run GM load and GM write only
python3 debug_precision.py --dump-dir build/... --check-stage gm_load,gm_write

# All stages (default)
python3 debug_precision.py --dump-dir build/... --check-stage all
```

---

## Supported Operations

### Binary (tile op tile)
`tadd`, `tsub`, `tmul`, `tdiv`, `tmax`, `tmin`, `tand`, `tor`, `txor`

### Unary
`tabs`, `trelu`, `texp`, `tsqrt`, `tlog`, `tneg`, `tnot`

### Scalar (tile op scalar)
`tadds`, `tmuls`, `tmaxs`, `tmins`

### Ternary
`taxpy`, `tlrelu`

### CUBE
`tmatmul`

### Composite (data path only, no compute verification)
`tcvt`, `thistogram`

The script auto-detects the operation by scanning `instr_log.dump` for the dominant VEC ISA instruction and mapping it back to the PTO op. To override:

```bash
python3 debug_precision.py --dump-dir build/... --op tsub
```

---

## Architecture Support (A3 vs A5)

| Feature | A5 | A3 |
|---------|----|----|
| VEC ISA prefix | `RV_` (e.g. `RV_VADD`) | none (e.g. `VADD`) |
| DMA ISA | `MOV_SRC_TO_DST_ALIGNv2` | `MOV_SRC_TO_DST_ALIGN` |
| BIU read log | `core0.biu.brif.rd_log.dump` | `core0.biu.rd_log.dump` |
| BIU write log | `core0.biu.bwif.wr_log.dump` | `core0.biu.wr_log.dump` |
| rvec_pv log | `core0.veccore0.rvec_pv.dump` | not available |

```bash
# A3 architecture
python3 debug_precision.py --dump-dir build/... --arch a3

# A5 architecture (default)
python3 debug_precision.py --dump-dir build/... --arch a5
```

---

## Tolerance System

Tolerance is determined automatically based on (operation, dtype) but can be overridden.

### Auto tolerance rules

| Category | Operations | float32 | float16 | int* |
|----------|-----------|---------|---------|------|
| Exact | tadd, tsub, tmax, tmin, tabs, trelu, tneg, tand, tor, txor, tnot | 0 | 1e-2 | 0 |
| Low error | tmul, tmuls | 1e-6 | 1e-2 | 0 |
| Medium error | tdiv, tsqrt, taxpy, tlrelu | 1e-5 to 1e-4 | 1e-2 | 0 |
| Higher error | texp, tlog, tmatmul, tcvt | 1e-3 | 1e-2 | 0 |

### Override

```bash
# Strict check
python3 debug_precision.py --dump-dir build/... --atol 0

# Relaxed check for float16 matmul
python3 debug_precision.py --dump-dir build/... --op tmatmul --dtype float16 --atol 0.05
```

---

## JSON Report

Use `--json-report` to generate a machine-readable report:

```bash
python3 debug_precision.py --dump-dir build/... --json-report results.json
```

Output structure:

```json
{
  "testcase": "build/TADDTest.case_float_64x64_64x64_64x64_64x64",
  "op": "tadd",
  "arch": "a5",
  "pipe": "vec",
  "dtype": "float32",
  "atol": 0,
  "stages": [
    {
      "name": "UB_write vs GM_read (TLOAD id:26)",
      "status": "PASS",
      "max_diff": 0.0,
      "elements": 4096,
      "mismatches": 0,
      "atol": 1e-06
    },
    {
      "name": "RV_VADD output vs expected (TADD)",
      "status": "PASS",
      "max_diff": 0.0,
      "elements": 4096,
      "mismatches": 0,
      "atol": 0
    }
  ],
  "files": [
    "TADD_rvec_input_vm.bin",
    "TADD_rvec_input_vn.bin",
    "TADD_rvec_output_vd.bin",
    "TLOAD_biu_rd_26.bin",
    "TLOAD_ub_wr_26.bin",
    "TSTORE_biu_wr_60.bin",
    "TSTORE_ub_rd_60.bin"
  ]
}
```

On failure, each stage entry also includes `first_err_idx`, `first_err_actual`, and `first_err_expected`.

---

## Output Files

The script extracts raw binary data from each pipeline stage into `--output-dir`:

| File pattern | Contents |
|-------------|----------|
| `TLOAD_biu_rd_{id}.bin` | GM read data per TLOAD ISA id |
| `TLOAD_ub_wr_{id}.bin` | UB write data per TLOAD ISA id |
| `{OP}_rvec_input_vn.bin` | VF input operand Vn (concatenated) |
| `{OP}_rvec_input_vm.bin` | VF input operand Vm (binary ops only) |
| `{OP}_rvec_output_vd.bin` | VF output Vd (concatenated) |
| `TSTORE_ub_rd_{id}.bin` | UB read data per TSTORE ISA id |
| `TSTORE_biu_wr_{id}.bin` | GM write data per TSTORE ISA id |
| `TLOAD_L1_biu_rd_{id}.bin` | CUBE: GM read for L1 load |
| `TSTORE_FIXP_biu_wr_{id}.bin` | CUBE: GM write from FIXP store |

These files can be inspected with numpy:

```python
import numpy as np
data = np.fromfile("precision_output/TADD_rvec_output_vd.bin", dtype=np.float32)
print(data[:10])
```

---

## Examples

### 1. Basic TADD check with golden comparison

```bash
python3 debug_precision.py \
  --dump-dir build/TADDTest.case_float_64x64_64x64_64x64_64x64 \
  --golden-dir testcase/tadd \
  --output-dir ./tadd_results \
  --json-report ./tadd_results/report.json
```

### 2. TSUB with float16 on A5

```bash
python3 debug_precision.py \
  --dump-dir build/TSUBTest.case_half_32x128 \
  --op tsub \
  --dtype float16 \
  --arch a5
```

### 3. TMATMUL (CUBE pipe) with relaxed tolerance

```bash
python3 debug_precision.py \
  --dump-dir build/TMATMULTest.case_float_16x16_16x16 \
  --op tmatmul \
  --pipe cube \
  --golden-dir testcase/tmatmul \
  --atol 0.01
```

### 4. Only check VF compute stage

```bash
python3 debug_precision.py \
  --dump-dir build/TMULTest.case_float_64x64_64x64 \
  --check-stage vec_compute \
  --op tmul
```

### 5. A3 architecture

```bash
python3 debug_precision.py \
  --dump-dir build/TADDTest_a3 \
  --arch a3 \
  --golden-dir testcase/tadd
```

### 6. CI integration (exit code + JSON)

```bash
python3 debug_precision.py \
  --dump-dir "$BUILD_DIR" \
  --golden-dir "$GOLDEN_DIR" \
  --json-report "$BUILD_DIR/precision_report.json" \
  || echo "PRECISION CHECK FAILED"
```

The script exits with code `0` on all-pass, `1` if any stage fails.

---

## Dump File Requirements

The script expects these files in `--dump-dir` (names vary by `--arch`):

### VEC pipe (A5)
- `core0.veccore0.instr_log.dump` — instruction retire log
- `core0.biu.brif.rd_log.dump` — GM read
- `core0.veccore0.ub.wr_log.dump` — UB write
- `core0.veccore0.rvec_pv.dump` — VF execution trace
- `core0.veccore0.ub.rd_log.dump` — UB read
- `core0.biu.bwif.wr_log.dump` — GM write

### CUBE pipe (A5)
- `core0.cubecore0.instr_log.dump` — CUBE instruction log
- `core0.biu.brif.rd_log.dump` — GM read (shared with VEC)
- `core0.biu.bwif.wr_log.dump` — GM write (shared with VEC)

### Golden directory (optional)
- `input1.bin` — first input operand
- `input2.bin` — second input operand (binary ops)
- `golden.bin` — expected output

---

## Adding Support for a New Operation

1. Add the PTO → ISA mapping in `PTO_TO_A5_ISA` and `PTO_TO_A3_ISA`
2. Set the arity in `OP_ARITY` (`binary`, `unary`, `scalar`, `ternary`, `cube`, `composite`)
3. Write a verify function `_verify_<op>(vn, vm=None, scalar=None, **kw)` and register it in `VERIFY_FN`
4. Optionally set a base tolerance in `_BASE_TOL`
