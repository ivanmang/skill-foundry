# A5 ISA Verification Plan

> Full plan for verifying untested A5 intrinsics on NPU SIM
> Created: 2026-03-22
> Status: IN PROGRESS

---

## Prerequisites

### Build Fix Required (DONE)

`TCvt.hpp` has a namespace issue with CANN 9.0.0-alpha.1. The fix has been applied:

```cpp
// File: include/pto/npu/a5/TCvt.hpp (lines 66-71)
// BEFORE (broken with CANN 9.0):
using ::RoundRType;   // etc.

// AFTER (fixed):
using __cce_simd::RoundRType;
using __cce_simd::RoundAType;
using __cce_simd::RoundFType;
using __cce_simd::RoundCType;
using __cce_simd::RoundZType;
using __cce_simd::RoundOType;
```

**Verify fix is in place before running any tests:**
```bash
grep '__cce_simd::RoundRType' ~/pto-isa/include/pto/npu/a5/TCvt.hpp
# Should return a match. If not, apply the fix above.
```

### Environment Setup

```bash
cd ~/pto-isa
source /usr/local/Ascend/cann/set_env.sh
```

### Test Command Template

**CRITICAL:** You MUST specify `--soc Ascend910_9599` for A5 tests, or you'll get linker errors:
```
ld.lld: error: unable to find library -lruntime_camodel
```

```bash
# Run single test suite on A5 SIM:
python3 tests/script/run_st.py -r sim -v a5 -t <testcase> --soc Ascend910_9599

# Run specific test case:
python3 tests/script/run_st.py -r sim -v a5 -t <testcase> -g "<TestSuite>.<case_name>" --soc Ascend910_9599
```

---

## Already Verified (Baseline)

| Test | Instruction | Types | Latency | Status |
|------|-------------|-------|---------|--------|
| tadd | VADD + VLD NORM + VST NORM_B32 | f32 | VADD=7cy, VLD=9cy, VST=9cy | ✅ PASS |
| tgather | VGATHER2 | f32 (B32) | 28cy | ✅ PASS |
| tload | TLOAD (MTE2 DMA) | f32 | - | ✅ PASS |
| tcvt (partial) | VLD UNPK/DINTLV + VST PK/NORM | f16↔f32, i8↔i16, etc. | VLD=9cy | ✅ PASS |

---

## Phase 1: Core Arithmetic (HIGH PRIORITY)

### 1.1 tmul — Vector Multiply

**What it verifies:** `vmul` intrinsic (VMUL instruction)
**Types available:** f32, i32, i16, f16
**Test cases:**
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tmul --soc Ascend910_9599
```

Individual cases if full suite is slow:
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tmul --soc Ascend910_9599 -g "TMULTest.case_float_64x64_64x64_64x64_64x64"
python3 tests/script/run_st.py -r sim -v a5 -t tmul --soc Ascend910_9599 -g "TMULTest.case_int32_64x64_64x64_64x64_64x64"
python3 tests/script/run_st.py -r sim -v a5 -t tmul --soc Ascend910_9599 -g "TMULTest.case_int16_64x64_64x64_64x64_64x64"
python3 tests/script/run_st.py -r sim -v a5 -t tmul --soc Ascend910_9599 -g "TMULTest.case_half_16x256_16x256_16x256_16x256"
```

**Expected:** All PASS. Record VMUL latency from instruction logs.
**IR doc cross-check:** vmul supports i16, i32, f16, f32, bf16. i8/u8 NOT supported.

---

### 1.2 tdiv — Vector Divide

**What it verifies:** `vdiv` intrinsic (FP-only division)
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tdiv --soc Ascend910_9599
```
**Expected:** PASS for f16, f32. Integer types should NOT be present (vdiv is FP-only on A5).

---

### 1.3 tsub — Vector Subtract

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tsub --soc Ascend910_9599
```
**Expected:** PASS. Complement to already-verified vadd.

---

## Phase 2: Transcendental Operations (HIGH PRIORITY)

### 2.1 texp — Vector Exponential

**What it verifies:** `vexp` intrinsic
```bash
python3 tests/script/run_st.py -r sim -v a5 -t texp --soc Ascend910_9599
```
**IR doc:** vexp supports f16, f32 only.

---

### 2.2 tlog — Vector Logarithm

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tlog --soc Ascend910_9599
```
**IR doc:** vln supports f16, f32 only.

---

### 2.3 tsqrt — Vector Square Root

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tsqrt --soc Ascend910_9599
```

---

### 2.4 trecip — Vector Reciprocal

```bash
python3 tests/script/run_st.py -r sim -v a5 -t trecip --soc Ascend910_9599
```

---

### 2.5 trsqrt — Reciprocal Square Root

```bash
python3 tests/script/run_st.py -r sim -v a5 -t trsqrt --soc Ascend910_9599
```

---

## Phase 3: Comparison & Predicate Operations (HIGH PRIORITY)

### 3.1 tcmp — Vector Compare (generates predicates)

**What it verifies:** `vcmp` intrinsic → predicate register generation
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tcmp --soc Ascend910_9599
```
**Cross-check:** This is the main way to verify predicate generation on A5.

---

### 3.2 tcmps — Vector Compare Scalar

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tcmps --soc Ascend910_9599
```

---

### 3.3 tsel — Predicated Select

**What it verifies:** `vsel` — select between two sources based on predicate
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tsel --soc Ascend910_9599
```

---

## Phase 4: Memory Patterns (MEDIUM PRIORITY)

### 4.1 tscatter — Indexed Scatter Store

**What it verifies:** VSCATTER instruction (complement to verified VGATHER2)
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tscatter --soc Ascend910_9599
```
**Cases:** case1 through case8

---

### 4.2 tcvt — Full Type Conversion Suite

**What it verifies:** All UNPK/DINTLV/PK dist modes + vcvt with RS_ENABLE/PART params
```bash
python3 tests/script/run_st.py -r sim -v a5 -t tcvt --soc Ascend910_9599
```
**This is a large suite** — covers fp32↔fp16, fp16↔i8, fp32↔i32, fp16↔fp8, etc.
Many individual dist modes (UNPK_B8, UNPK_B16, DINTLV_B16, DINTLV_B32, PK_B16, PK_B32) are tested through these conversions.

---

### 4.3 tgatherb — Gather with Broadcast

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tgatherb --soc Ascend910_9599
```

---

### 4.4 tstore — Vector Store Patterns

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tstore --soc Ascend910_9599
```

---

## Phase 5: Reduction Operations (MEDIUM PRIORITY)

### 5.1 trowsum — Row Sum (vcgadd full vector)

```bash
python3 tests/script/run_st.py -r sim -v a5 -t trowsum --soc Ascend910_9599
```
**Already partially verified** via TROWSUM in test coverage, but needs standalone confirmation.

---

### 5.2 trowmax / trowmin — Row Max/Min

```bash
python3 tests/script/run_st.py -r sim -v a5 -t trowmax --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t trowmin --soc Ascend910_9599
```

---

### 5.3 tcolsum / tcolmax / tcolmin — Column Reductions

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tcolsum --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tcolmax --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tcolmin --soc Ascend910_9599
```

---

### 5.4 tpartadd / tpartmax / tpartmin — Partial Reductions

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tpartadd --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tpartmax --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tpartmin --soc Ascend910_9599
```

---

## Phase 6: Bitwise & Shift (LOW PRIORITY)

### 6.1 Bitwise Ops

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tand --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tor --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t txor --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tnot --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tneg --soc Ascend910_9599
```

### 6.2 Shift Ops

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tshl --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tshr --soc Ascend910_9599
```

### 6.3 Scalar Variants

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tands --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tors --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t txors --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tshls --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tshrs --soc Ascend910_9599
```

---

## Phase 7: Data Rearrangement (LOW PRIORITY)

### 7.1 ttrans — Transpose

```bash
python3 tests/script/run_st.py -r sim -v a5 -t ttrans --soc Ascend910_9599
```

### 7.2 tmov — Data Movement Variants

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tmov --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tmov_vect --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tmov_ub2l1
python3 tests/script/run_st.py -r sim -v a5 -t tmov_acc2vec
python3 tests/script/run_st.py -r sim -v a5 -t tmov_acc2mat
```

### 7.3 tsort32 / tmrgsort — Sort Operations

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tsort32
python3 tests/script/run_st.py -r sim -v a5 -t tmrgsort --soc Ascend910_9599
```

---

## Phase 8: Fused & Special Operations

### 8.1 Fused Ops

```bash
python3 tests/script/run_st.py -r sim -v a5 -t trelu --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tlrelu --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tmul_tadds --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tmuls_trowsum --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tsub_texp --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tadd_tdiv --soc Ascend910_9599
```

### 8.2 Expand Operations

```bash
python3 tests/script/run_st.py -r sim -v a5 -t trowexpand --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tcolexpand --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t trowexpandadd --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t trowexpandmul --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t trowexpanddiv --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t trowexpandsub --soc Ascend910_9599
```

### 8.3 Other

```bash
python3 tests/script/run_st.py -r sim -v a5 -t tassign --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tfillpad --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t textract --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t ttri --soc Ascend910_9599
python3 tests/script/run_st.py -r sim -v a5 -t tci --soc Ascend910_9599
```

---

## Quick-Run Script

To run all tests in sequence and log results:

```bash
#!/bin/bash
cd ~/pto-isa
source /usr/local/Ascend/cann/set_env.sh

TESTS=(
  # Phase 1: Core Arithmetic
  tmul tdiv tsub
  # Phase 2: Transcendental
  texp tlog tsqrt trecip trsqrt
  # Phase 3: Compare & Predicate
  tcmp tcmps tsel tsels
  # Phase 4: Memory Patterns
  tscatter tcvt tgatherb tstore
  # Phase 5: Reduction
  trowsum trowmax trowmin tcolsum tcolmax tcolmin tpartadd tpartmax tpartmin
  # Phase 6: Bitwise & Shift
  tand tor txor tnot tneg tshl tshr
  # Phase 7: Data Rearrangement
  ttrans tmov tsort32 tmrgsort
  # Phase 8: Fused & Special
  trelu tlrelu tassign tfillpad textract ttri tci
)

LOGFILE=~/npu_skills/pto-isa/verification/reports/a5_full_test_results.md
echo "# A5 Full Test Results" > $LOGFILE
echo "> Run date: $(date)" >> $LOGFILE
echo "" >> $LOGFILE
echo "| Test | Status | Notes |" >> $LOGFILE
echo "|------|--------|-------|" >> $LOGFILE

for t in "${TESTS[@]}"; do
  echo ">>> Running $t ..."
  OUTPUT=$(python3 tests/script/run_st.py -r sim -v a5 -t $t 2>&1)
  EXIT=$?
  if [ $EXIT -eq 0 ]; then
    echo "| $t | ✅ PASS | exit=$EXIT |" >> $LOGFILE
    echo "  ✅ $t PASS"
  else
    # Extract error summary
    ERR=$(echo "$OUTPUT" | tail -5 | tr '\n' ' ' | cut -c1-100)
    echo "| $t | ❌ FAIL | exit=$EXIT: $ERR |" >> $LOGFILE
    echo "  ❌ $t FAIL: $ERR"
  fi
done

echo "" >> $LOGFILE
echo "Done. Results in $LOGFILE"
```

Save as `~/npu_skills/pto-isa/verification/run_all_a5_tests.sh` and run with:
```bash
chmod +x ~/npu_skills/pto-isa/verification/run_all_a5_tests.sh
bash ~/npu_skills/pto-isa/verification/run_all_a5_tests.sh
```

---

## Post-Test Actions

1. Update `a5_test_coverage.md` with new results
2. Update `load_store_verification_report.md` with any new dist mode findings
3. Extract latency data from SIM instruction logs for newly verified ops
4. Update `a5_intrinsic_ir.md` if any new contradictions are found
5. Commit and push to npu_skills repo

---

## Known Issues

1. **TCvt.hpp namespace fix** — Must be applied before any test will compile (see Prerequisites)
2. **Build is shared** — All tests compile through a shared CMake build; a failure in one header blocks all tests
3. **SIM is single-threaded** — Tests run sequentially, expect ~30s-2min per test suite

---

*Plan version: 1.0*
*Author: AI Assistant*
*Last updated: 2026-03-22*

---

## Verification Plan (2026-03-23 Session 2)

### Phase 1: Complete Arithmetic dtypes (~4 min)
| Test | Target dtypes | Est Time |
|------|---------------|----------|
| tmul | i32, i16 | 50s |
| tsub | f16, i32, i16 | 75s |
| tdiv | f16 | 25s |
| tneg | f16 | 25s |

### Phase 2: Reduction ops (~2 min)
| Test | Target | Est Time |
|------|--------|----------|
| trowsum | case1 | 30s |
| tcolsum | case1 | 30s |
| tmax | f32 | 25s |
| tmin | f32 | 25s |

### Phase 3: Remaining Bitwise (~1.5 min)
| Test | Target | Est Time |
|------|--------|----------|
| txor | case1 | 25s |
| tnot | case1 | 25s |
| tshl | case1 | 25s |

### Phase 4: Activation/Fused (~2 min)
| Test | Target | Est Time |
|------|--------|----------|
| trelu | f32 | 25s |
| tabs | f32 | 25s |
| tfillpad | case1 | 25s |

**Total: ~19 tests, ~10-15 min**

---
