# A5 VLD/VST Mode Latency Report

## Test Summary

| Test | Status | Description |
|------|--------|-------------|
| TADDTest.case_float_64x64_64x64_64x64_64x64 | ✅ PASS | Basic VADD with VLD/VST NORM |
| TTRANSTest.case_float_8x8_8x8_8x8 | ✅ PASS | Transpose with VST only |
| TGATHERTest.case1_float | ✅ PASS | Gather with VGATHER2 |

---

## Instruction Latency Analysis

### 1. RV_VLD (NORM mode) - Contiguous Load
**From TADD test:**

| Metric | Value |
|--------|-------|
| Issue → Retire | 9-10 cycles |
| Throughput | 2 per cycle (dual issue) |
| Data size | 256B (64×f32) |

**Pipeline observations:**
- VLD + VLD can dual-issue in same cycle
- VLD + VST can dual-issue in same cycle
- 4-cycle RAW hazard before VADD can consume data

### 2. RV_VADD (F32)
**From TADD test:**

| Metric | Value |
|--------|-------|
| Issue → Retire | 7 cycles |
| Throughput | 1 per cycle |

### 3. RV_VST (NORM_B32 mode)
**From TADD test:**

| Metric | Value |
|--------|-------|
| Issue → Retire | 9 cycles |
| Throughput | 1 per cycle |

### 4. RV_VGATHER2 (Gather Load)
**From TGATHER test:**

| Metric | Value |
|--------|-------|
| Issue → Retire | **28 cycles** |
| Throughput | ~1 per 10 cycles |

**Example trace:**
```
ID=130: Issue@6131, Retire@6159 → 28 cycles
ID=142: Issue@6141, Retire@6168 → 27 cycles
```

---

## VLD Dist Modes Observed

| Mode | Used In | Description |
|------|---------|-------------|
| `NORAML` | TADD, TGATHER | Contiguous 256B load |
| `NORM_B32` | TADD, TTRANS, TGATHER | Contiguous 32-bit store |

---

## Latency Comparison Table

| Instruction | Mode | Latency (cycles) | Notes |
|-------------|------|------------------|-------|
| RV_VLD | NORM | 9-10 | Contiguous, dual-issue |
| RV_VST | NORM_B32 | 9 | With predicate |
| RV_VADD | F32 | 7 | Vector add |
| RV_VGATHER2 | B32 | 27-28 | Index-based, ~3x VLD |

---

## Key Findings

1. **Contiguous load (VLD NORM)** is ~3x faster than gather (VGATHER2)
2. **Multi-issue capability**: VLD×2 or VLD+VST can issue together
3. **Pipeline depth**: ~9-10 cycles from issue to retire for memory ops
4. **VADD latency**: 7 cycles, but can overlap with VLD pipelining

---

## VLD Dist Modes (Not Yet Tested)

High priority modes requiring dedicated tests:
- `US_B8/B16` - Upsample (element duplication)
- `DS_B8/B16` - Downsample (skip elements)
- `DINTLV_B8/B16/B32` - Deinterleave
- `INTLV_B8/B16/B32` - Interleave (VST)
- `PK_B16/B32/B64` - Pack (VST with mask)
- `BLK` - Block-strided access

---

## Data Correctness

All tests verified with `max_diff=0`:
- TADD: Element-wise add verified
- TTRANS: Transpose verified
- TGATHER: Indexed gather verified
