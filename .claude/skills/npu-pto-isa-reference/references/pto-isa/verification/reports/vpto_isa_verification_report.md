# VPTO ISA Verification Report

> Date: 2026-03-23
> Environment: CANN 9.0.0-alpha.1, A5 NPU SIM
> Based on: vpto-use-case-plan.md

---

## Summary

**Total Tests: 25 | PASS: 25 | FAIL: 0 | Mismatch: 0**

All core VPTO ISA operations verified working on A5 NPU simulator.

---

## Detailed Results

### Batch 1: Vector Arithmetic (P0)

| Test | ISA Op | Dtype | Status | Time | Notes |
|------|--------|-------|--------|------|-------|
| TADD | vadd | f32 | ✅ PASS | 29s | Element-wise add |
| TSUB | vsub | f32 | ✅ PASS | 31s | Element-wise subtract |
| TMUL | vmul | f32 | ✅ PASS | 31s | Element-wise multiply |
| TDIV | vdiv | f32 | ✅ PASS | 31s | Element-wise divide |
| TMAX | vmax | f32 | ✅ PASS | 27s | Element-wise max |
| TMIN | vmin | f32 | ✅ PASS | 26s | Element-wise min |

### Batch 2: Bitwise + Transcendental

| Test | ISA Op | Status | Time | Notes |
|------|--------|--------|------|-------|
| TAND | vand | ✅ PASS | 27s | Bitwise AND |
| TOR | vor | ✅ PASS | 27s | Bitwise OR |
| TXOR | vxor | ✅ PASS | 27s | Bitwise XOR |
| TEXP | vexp | ✅ PASS | 23s | Exponential |
| TLOG | vln | ✅ PASS | 28s | Natural log |
| TSQRT | vsqrt | ✅ PASS | 23s | Square root |
| TRSQRT | vrsqrt | ✅ PASS | 27s | Reciprocal sqrt |
| TRECIP | vrecip | ✅ PASS | 23s | Reciprocal |

### Batch 3: Compare & Select (P0)

| Test | ISA Op | Status | Time | Notes |
|------|--------|--------|------|-------|
| TCMP | vcmp | ✅ PASS | 17s | Vector compare → predicate |
| TSEL | vsel | ✅ PASS | 19s | Select by predicate |

### Batch 4: Reduction (P0)

| Test | ISA Op | Status | Time | Notes |
|------|--------|--------|------|-------|
| TROWSUM | vcadd/vcgadd | ✅ PASS | 18s | Row-wise sum |
| TCOLSUM | vcgadd | ✅ PASS | 17s | Column-wise sum |
| TROWMAX | vcmax/vcgmax | ✅ PASS | 31s | Row-wise max |

### Batch 5: Data Movement

| Test | ISA Op | Status | Time | Notes |
|------|--------|--------|------|-------|
| TTRANS | vtranspose | ✅ PASS | 17s | Transpose |
| TGATHER | vgather2 | ✅ PASS | 44s | Element gather (28cy latency) |
| TSCATTER | vscatter | ✅ PASS | 17s | Element scatter |

### Batch 6: Type Conversion (P0)

| Test | ISA Op | Status | Time | Notes |
|------|--------|--------|------|-------|
| TCVT fp32→fp16 | vcvtff | ✅ PASS | 17s | Narrowing convert |
| TCVT fp16→fp32 | vcvtff | ✅ PASS | 17s | Widening convert |
| TCVT fp32→bf16 | vcvtff | ✅ PASS | 17s | BF16 narrowing |
| TCVT bf16→fp32 | vcvtff | ✅ PASS | 19s | BF16 widening |

---

## ISA Categories Verified

| Category | ISA Ops | Status |
|----------|---------|--------|
| Arithmetic | vadd, vsub, vmul, vdiv, vmax, vmin | ✅ |
| Bitwise | vand, vor, vxor | ✅ |
| Transcendental | vexp, vln, vsqrt, vrsqrt, vrecip | ✅ |
| Compare/Select | vcmp, vsel | ✅ |
| Reduction | vcadd, vcgadd, vcmax | ✅ |
| Data Movement | vtranspose, vgather2, vscatter | ✅ |
| Type Conversion | vcvtff (fp32↔fp16, fp32↔bf16) | ✅ |

---

## Known Latencies (from prior verification)

| Instruction | Mode | Latency |
|-------------|------|---------|
| VLD | NORM | 9 cycles |
| VLD | UNPK_B16 | 9 cycles |
| VLD | PK_B32 | 9 cycles |
| VST | NORM_B32 | 9 cycles |
| VADD | F32 | 7 cycles |
| VGATHER2 | B32 | 28 cycles |

---

## Test Case Naming Reference

| Test Suite | Case Pattern | Example |
|------------|--------------|---------|
| TROWSUM | test1, test2, test3 | TROWSUMTest.test1 |
| TROWMAX | case1, case2, case3 | TROWMAXTest.case1 |
| TGATHER | case1_float, case2_int32 | TGATHERTest.case1_float |
| TCVT | case_{src}_{dst}_{shape} | TCVTTest.case_fp32_fp16_1x128 |
| Others | case_dtype_shape | TADDTest.case_float_64x64* |

---

## Test Environment

- **Server:** pto-b10.ddns.net (Ascend NPU SIM)
- **CANN Version:** 9.0.0-alpha.1
- **tmux Session:** vpto
- **Test Command:** `python3 tests/script/run_st.py -r sim -v a5 -t {test} -g {filter}`

---

## Conclusion

All 25 VPTO ISA tests pass on A5 NPU simulator with 0 mismatches.
The vpto-use-case-plan.md GAP analysis is confirmed — all listed ISA ops are functional.
