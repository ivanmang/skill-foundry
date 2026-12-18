# A2A3 Instruction-Level Throughput Analysis

How to extract **data type**, **tile size**, and **elements-per-cycle** from a completed A2A3 simulation run.

## When to Use

- You ran `python3 tests/script/run_st.py -r sim -v a3 -t <testcase> -g <GTEST_FILTER>` and want to know the throughput of the underlying vector instruction.
- You want to verify a testcase passed (binary output vs golden) before analysing performance.
- You need to understand what tile shape and data type the GENERATE macro expanded to.

---

## Step 1 — Verify Pass/Fail (binary comparison)

Log directory: `tests/npu/a2a3/src/st/build/<GTEST_FILTER>/`

Two files hold the result:
| File | Description |
|------|-------------|
| `output_z.bin` | Actual kernel output written to GM |
| `golden.bin`   | Reference (CPU-computed) output |

**Quick check with Python:**

```python
import numpy as np

with open("output_z.bin", "rb") as f: data = f.read()
with open("golden.bin",   "rb") as f: gold = f.read()

# Replace np.float16 with the actual dst dtype
out = np.frombuffer(data, dtype=np.float16)
ref = np.frombuffer(gold, dtype=np.float16)

mismatches = np.where(out != ref)[0]
print(f"Mismatches: {len(mismatches)} / {len(out)}")
```

- **0 mismatches** → test passed.
- File size (bytes) / element size gives the total element count = `global_rows × global_cols`.

---

## Step 2 — Read Data Type and Tile Parameters from Source

The test case name encodes shape and type: `case_<type_name>_<gR>x<gC>`.

- `gR` = global rows (= tile rows when no separate tile dim is specified)
- `gC` = global cols (= tile cols)
- `type_name` = e.g. `fp32_fp16` → src=fp32, dst=fp16

Source location: `tests/npu/a2a3/src/st/testcase/<TESTCASE>/main.cpp`

Macro pattern to look for:

```cpp
#define GENERATE_TCVT_TESTS(dst_type, src_type, type_name)
    TEST_F(TCVTTest, case_##type_name##_2x64)
    {
        test_tcvt<dst_type, src_type, /*gR*/2, /*gC*/64, /*tR*/2, /*tC*/64>();
    }
```

Template parameter order: `<DstType, SrcType, kGRows, kGCols, kTRows, kTCols, kValidRows=kTRows, kValidCols=kTCols>`.

**Tile instantiations used in kernel** (from `tcvt_kernel.cpp`):

```cpp
using TileDataSrc = Tile<TileType::Vec, S, kTRows_, kTCols_, BLayout::RowMajor>;
using TileDataDst = Tile<TileType::Vec, T, kTRows_, kTCols_, BLayout::RowMajor>;
```

So for `case_fp32_fp16_2x64`:
- **src dtype**: fp32 (float, 4 bytes)
- **dst dtype**: fp16 (aclFloat16/half, 2 bytes)
- **global shape**: 2 × 64 = 128 elements
- **tile shape**: 2 rows × 64 cols

---

## Step 3 — Extract Elements-per-Cycle from `instr_log.dump`

File: `tests/npu/a2a3/src/st/build/<GTEST_FILTER>/core0.veccore0.instr_log.dump`

### 3a. Find the vector conversion instruction

```bash
grep "VCONV\|MTE2\|MTE3\|WAIT_FLAG\|SET_FLAG" core0.veccore0.instr_log.dump
```

Sample output for `case_fp32_fp16_2x64`:

```
[00002037] MTE2   : SET_FLAG   PIPE:MTE2, TRIGGER PIPE:VEC, FLAG ID:0
[00002037] MTE2   : MOV_SRC_TO_DST_ALIGN  ... Dtype:B32  (src load, fp32)
[00002038] VEC    : WAIT_FLAG  PIPE:MTE2, TRIGGER PIPE:VEC, FLAG ID:0
[00002059] VEC    : VCONV  XD:X1=..., XN:X3=0,    XT:X4=..., Conv_type:F32_F16R, Id:37
[00002060] VEC    : VCONV  XD:X5=..., XN:X3=0x100, XT:X4=..., Conv_type:F32_F16R, Id:40
[00002060] VEC    : SET_FLAG   PIPE:VEC, TRIGGER PIPE:MTE3, FLAG ID:0
[00002061] MTE3   : WAIT_FLAG  PIPE:VEC, TRIGGER PIPE:MTE3, FLAG ID:0
```

### 3b. Interpret the VCONV entries

| Field | Meaning |
|-------|---------|
| `[tick]` | Simulator cycle the instruction completes |
| `Conv_type:F32_F16R` | fp32 → fp16 with round (RINT) |
| `XN:X3=0` / `XN:X3=0x100` | UB source address — offset by `kTCols × sizeof(src)` per row |
| `Id:37`, `Id:40` | Sequential instruction IDs |

### 3c. Compute elements-per-cycle

**A3 VEC unit processes 256 bytes per cycle.**

```
bytes_per_VCONV = kTCols × sizeof(src_dtype)
                = 64 × 4 (fp32) = 256 bytes

elements_per_VCONV = kTCols = 64

cycles_for_VCONV = bytes_per_VCONV / 256 = 1 cycle
```

Number of VCONV instructions = `kGRows / (rows_per_VCONV)` = 2 rows → 2 × VCONV.

Tick delta between VCONVs = **1 cycle** (ticks 2059 and 2060) → each VCONV takes 1 cycle.

**Result: 64 elements / cycle** for fp32→fp16 on A3.

---

## General Formula

```
bytes_per_instr  = kTCols × sizeof(src_dtype)
cycles_per_instr = bytes_per_instr / 256          # A3 VEC = 256 B/cycle
elems_per_cycle  = kTCols / cycles_per_instr
```

| src dtype | kTCols | bytes/instr | cycles/instr | elems/cycle |
|-----------|--------|-------------|--------------|-------------|
| fp32 (4B) | 64     | 256         | 1            | **64**      |
| fp16 (2B) | 128    | 256         | 1            | **128**     |
| int8 (1B) | 256    | 256         | 1            | **256**     |
| fp32 (4B) | 32     | 128         | 0.5 → rounds to 1 | **32** |

---

## Step 4 — Cross-check with `core0_summary_log`

```bash
cat tests/npu/a2a3/src/st/build/<GTEST_FILTER>/core0_summary_log
```

Key fields:
```
kernal total ticks : <N>
system total ticks : <M>
```

`system total ticks` includes MTE2 load + VEC compute + MTE3 store + overhead.
`kernal total ticks` is the inner compute window.

For `case_fp32_fp16_2x64`: kernel=1468, system=2377 (large overhead due to tiny 128-element tile; tile size dominates amortization).

---

## Key Log Files (A2A3 reference)

| File | When to check |
|------|---------------|
| `output_z.bin` + `golden.bin` | Pass/fail verification |
| `core0_summary_log` | Total ticks (kernel + system) |
| `core0.veccore0.instr_log.dump` | VEC instruction types, timing, conv_type |
| `ffts_verify_log0.log` | Task lifecycle (ENQUE/START/END/DEQUE) |
| `core0.veccore0.ub.log.dump` / `ub.rd_log.dump` / `ub.wr_log.dump` | UB memory access trace |
| `core0.biu.rd_log.dump` + `wr_log.dump` | GM reads/writes |

---

## Worked Example: `TCVTTest.case_fp32_fp16_2x64`

| Property | Value | Source |
|----------|-------|--------|
| Source dtype | fp32 | `GENERATE_TCVT_TESTS(aclFloat16, float, fp32_fp16)` in main.cpp |
| Dest dtype | fp16 | same |
| Global shape | 2 × 64 = 128 elements | case name suffix `_2x64` |
| Tile shape | 2 × 64 | template params `kTRows=2, kTCols=64` |
| VEC instruction | VCONV F32_F16R | `instr_log.dump` grep |
| VCONV count | 2 (one per row) | 2 tick entries at 2059, 2060 |
| Cycles per VCONV | 1 | tick delta = 1 |
| **Elements per cycle** | **64** | kTCols=64 / 1 cycle |
| Test result | Pass | 0/128 mismatches in output_z.bin vs golden.bin |
| System ticks | 2377 | `core0_summary_log` |
| Kernel ticks | 1468 | `core0_summary_log` |
