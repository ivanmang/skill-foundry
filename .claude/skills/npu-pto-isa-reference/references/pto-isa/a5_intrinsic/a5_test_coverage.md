# A5 ISA Verification Test Coverage

> Summary of hardware intrinsic tests executed on A5 (NPU_ARCH 3101 / c310-vec)
> Last updated: 2026-03-23

## Overview

| Metric | Count |
|--------|-------|
| **Total ISA Test Suites** | 97 |
| **Total Test Cases** | 1110 |
| **Verified (PASS)** | 23 suites |
| **Coverage** | ~23.7% of suites |

---

## Test Environment

- **Hardware:** Ascend A5 Simulator (SIM)
- **CANN Version:** 9.0.0-alpha.1
- **Compiler:** bisheng (clang 15.0.5)
- **Test Framework:** PTO ST (System Tests)
- **Strategy:** 1 case per dtype per instruction (not full suites)

---

## ✅ Verified Intrinsics (23 suites)

### Arithmetic Operations (6 suites)

| Test | ISA Instruction | Cases | Dtypes Verified | Time | Status |
|------|-----------------|-------|-----------------|------|--------|
| tadd | vadd | 13 | f32 ✅, f16 ✅, i32 ✅, i16 ✅ | ~25s | ✅ ALL |
| tmul | vmul | 12 | f32 ✅, f16 ✅ | ~25s | ✅ 2/4 |
| tsub | vsub | 12 | f32 ✅ | 29s | ✅ 1/4 |
| tdiv | vdiv | 12 | f32 ✅ | 29s | ✅ 1/4 |
| tneg | vneg | 4 | f32 ✅ | 21s | ✅ 1/4 |
| tassign | (data move) | 1 | generic ✅ | 18s | ✅ ALL |

### Transcendental Operations (5 suites)

| Test | ISA Instruction | Cases | Dtypes Verified | Time | Status |
|------|-----------------|-------|-----------------|------|--------|
| texp | vexp | 8 | f32 ✅ | 26s | ✅ 1/2 |
| tlog | vln | 4 | f32 ✅ | 22s | ✅ 1/2 |
| tsqrt | vsqrt | 8 | generic ✅ | 26s | ✅ 1/? |
| trecip | vrec | 6 | f32 ✅ | ~28s | ✅ 1/2 |
| trsqrt | vrsqrt | 8 | generic ✅ | ~27s | ✅ 1/? |

### Comparison & Predicate Operations (2 suites)

| Test | ISA Instruction | Cases | Dtypes Verified | Time | Status |
|------|-----------------|-------|-----------------|------|--------|
| tcmp | vcmp | 11 | f32 ✅ | 19s | ✅ 1/4 |
| tsel | vsel | 10 | generic ✅ | 20s | ✅ 1/? |

### Bitwise Operations (2 suites)

| Test | ISA Instruction | Cases | Dtypes Verified | Time | Status |
|------|-----------------|-------|-----------------|------|--------|
| tand | vand | 9 | generic ✅ | 21s | ✅ 1/? |
| tor | vor | 9 | generic ✅ | 25s | ✅ 1/? |

### Memory Operations (4 suites)

| Test | ISA Instruction | Cases | Dtypes Verified | Time | Status |
|------|-----------------|-------|-----------------|------|--------|
| tload | MTE2 DMA | 12 | f32 ✅ | - | ✅ 1/5 |
| tgather | vgather2 | 33 | f32 ✅ (28cy) | - | ✅ 1/? |
| tscatter | vscatter | 8 | generic ✅ | 18s | ✅ 1/? |
| tassign | (data move) | 1 | generic ✅ | 18s | ✅ ALL |

### Data Rearrangement (1 suite)

| Test | ISA Instruction | Cases | Dtypes Verified | Time | Status |
|------|-----------------|-------|-----------------|------|--------|
| ttrans | vtrans | 19 | f32 ✅ | 20s | ✅ 1/3 |

### Type Conversion (1 suite)

| Test | ISA Instruction | Cases | Modes Verified | Status |
|------|-----------------|-------|----------------|--------|
| tcvt | vcvt + dist modes | 7 | UNPK_B16 ✅, PK_B32 ✅, DINTLV_B32 ✅ | ✅ partial |

### Latency Measurements

| Instruction | Mode | Latency (cycles) | Status |
|-------------|------|------------------|--------|
| VLD | NORM | 9 | ✅ Verified |
| VLD | UNPK_B16 | 9 | ✅ Verified |
| VLD | PK_B32 | 9 | ✅ Verified |
| VST | NORM_B32 | 9 | ✅ Verified |
| VADD | F32 | 7 | ✅ Verified |
| VGATHER2 | B32 | 28 | ✅ Verified |

---

## 📋 Full ISA Test Suite Inventory (97 suites, 1110 cases)

### Category: Arithmetic (12 suites, 88 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tadd | 13 | f32, f16, i32, i16 | ✅ 4/4 |
| tadds | 6 | generic | ⬜ |
| tmul | 12 | f32, f16, i32, i16 | ✅ 2/4 |
| tmuls | 6 | generic | ⬜ |
| tsub | 12 | f32, f16, i32, i16 | ✅ 1/4 |
| tsubs | 6 | generic | ⬜ |
| tdiv | 12 | f32, f16, i32, i16 | ✅ 1/4 |
| tdivs | 5 | generic | ⬜ |
| tneg | 4 | f32, f16, i32, i16 | ✅ 1/4 |
| tabs | 4 | f32, f16 | ⬜ |
| tmax | 12 | f32, f16, i32, i16 | ⬜ |
| tmin | 12 | f32, f16, i32, i16 | ⬜ |

### Category: Transcendental (8 suites, 46 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| texp | 8 | generic | ✅ 1/? |
| tlog | 4 | f32, f16 | ✅ 1/2 |
| tsqrt | 8 | generic | ✅ 1/? |
| trsqrt | 8 | generic | ✅ 1/? |
| trecip | 6 | f32, f16 | ✅ 1/2 |
| trelu | 3 | f32, f16, i32 | ⬜ |
| tlrelu | 4 | generic | ⬜ |
| tci | 10 | generic | ⬜ |

### Category: Compare & Select (4 suites, 42 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tcmp | 11 | f32, f16, i32, i16 | ✅ 1/4 |
| tcmps | 8 | f32, f16, i32 | ⬜ |
| tsel | 10 | generic | ✅ 1/? |
| tsels | 13 | f32, i32, i16, i8, u32, u16, u8 | ⬜ |

### Category: Bitwise & Shift (10 suites, 75 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tand | 9 | generic | ✅ 1/? |
| tands | 9 | generic | ⬜ |
| tor | 9 | generic | ✅ 1/? |
| tors | 9 | generic | ⬜ |
| txor | 9 | generic | ⬜ |
| txors | 9 | generic | ⬜ |
| tnot | 6 | i32, i16, i8, u32, u16, u8 | ⬜ |
| tshl | 9 | generic | ⬜ |
| tshls | 6 | i16, u16 | ⬜ |
| tshr | 9 | generic | ⬜ |
| tshrs | 6 | i16, u16 | ⬜ |

### Category: Reduction (15 suites, 167 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| trowsum | 3 | generic | ⬜ |
| tcolsum | 15 | generic | ⬜ |
| trowmax | 18 | generic | ⬜ |
| trowmin | 18 | generic | ⬜ |
| tcolmax | 24 | generic | ⬜ |
| tcolmin | 24 | generic | ⬜ |
| tpartadd | 9 | f32, f16, i32, i16 | ⬜ |
| tpartmax | 13 | f32, f16, s32, s16, s8, u32, u16, u8 | ⬜ |
| tpartmin | 13 | f32, f16, s32, s16, s8, u32, u16, u8 | ⬜ |
| tmaxs | 12 | f32, f16, i32, i16, i8, u32, u16, u8 | ⬜ |
| tmins | 12 | f32, f16, i32, i16, i8, u32, u16, u8 | ⬜ |

### Category: Memory (14 suites, 214 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tload | 12 | f32, i64, s16, u8, u64 | ✅ 1/5 |
| tload_mix | 28 | generic | ⬜ |
| tload_mx_* | 54 | generic (MX formats) | ⬜ |
| tload_shape2d | 16 | generic | ⬜ |
| tstore | 15 | generic | ⬜ |
| tstore_acc2gm | 58 | relu | ⬜ |
| tgather | 33 | generic | ✅ 1/? |
| tgatherb | 8 | f32, i32, i16, i8, u32, u16, u8 | ⬜ |
| tscatter | 8 | generic | ✅ 1/? |
| tassign | 1 | generic | ✅ ALL |

### Category: Data Movement (9 suites, 165 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tmov | 13 | various | ⬜ |
| tmov_vect | 15 | generic | ⬜ |
| tmov_ub2l1 | 9 | generic | ⬜ |
| tmov_acc2vec | 43 | nz2dn, nz2nd, nz2nz | ⬜ |
| tmov_acc2mat | 42 | nz2dn, nz2nd, nz2nz | ⬜ |
| tmov_mx | 24 | generic | ⬜ |
| ttrans | 19 | f32, f16, u8 | ✅ 1/3 |
| textract | 37 | generic | ⬜ |
| textract_compact | 28 | generic | ⬜ |

### Category: Type Conversion (2 suites, 14 cases)

| Suite | Cases | Modes | Verified |
|-------|-------|-------|----------|
| tcvt | 7 | UNPK/PK/DINTLV | ✅ partial |
| tfillpad | 11 | f32, s32, s16, s8, u16 | ⬜ |

### Category: Fused Operations (18 suites, 67 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tadd_tdiv | 2 | f32, f16 | ⬜ |
| tmul_tadds | 4 | f32, f16, i32, i16 | ⬜ |
| tmuls_trowsum | 2 | f32, f16 | ⬜ |
| tsub_texp | 2 | f32, f16 | ⬜ |
| trowexpand_* | 22 | f32, f16 | ⬜ |
| tcolexpand_* | 22 | f32, f16, i8 | ⬜ |
| texpands | 8 | f32, f16, i32, i16 | ⬜ |

### Category: Sort (2 suites, 24 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| tsort32 | 4 | generic | ⬜ |
| tmrgsort | 20 | various | ⬜ |

### Category: Matrix Multiply (2 suites, 36 cases)

| Suite | Cases | Formats | Verified |
|-------|-------|---------|----------|
| tmatmul | 20 | with bias | ⬜ |
| tmatmul_mx | 16 | e4m3, e5m2, e2m1, e1m2 | ⬜ |

### Category: Other (2 suites, 13 cases)

| Suite | Cases | Dtypes | Verified |
|-------|-------|--------|----------|
| ttri | 12 | f32 | ⬜ |
| trowsum_trowexpand | 2 | f32, f16 | ⬜ |

---

## ❌ Confirmed NOT Supported

| Operation | Result |
|-----------|--------|
| TADD i64/u64 | Compilation fails - `static_assert` rejects |
| vmul i8/u8 | Not available in ISA |
| vdiv integer | Not available in ISA (FP only) |
| vcgadd i64/u64 | Not available (32-bit max) |

---

## Test Methodology

### Strategy

- Run 1 representative case per dtype per instruction
- Use `timeout 60` to avoid hanging on large test suites
- Filter with `-g "TestSuite.case_name"` for specific cases

### Commands

```bash
# Single dtype case (60s timeout)
timeout 60 python3 tests/script/run_st.py -r sim -v a5 -t tadd -g "TADDTest.case_float*"

# Specific numbered case  
timeout 60 python3 tests/script/run_st.py -r sim -v a5 -t texp -g "TEXPTest.case1"

# Full suite (may timeout)
python3 tests/script/run_st.py -r sim -v a5 -t tadd
```

### Verification Criteria

1. **Functional:** Output matches golden reference (max_diff=0)
2. **Timing:** Completes within timeout
3. **Status:** `[OK]` and `[PASSED]` in test output

---

## References

- Test source: `~/pto-isa/tests/npu/a5/src/st/`
- Intrinsic header: `__clang_cce_vector_intrinsics.h`
- Architecture doc: `a5_intrinsic/a5_intrinsic_ir.md`
- Verification plan: `verification/a5_verification_plan.md`

---

*Version: 4.0*
*Updated: 2026-03-23*
