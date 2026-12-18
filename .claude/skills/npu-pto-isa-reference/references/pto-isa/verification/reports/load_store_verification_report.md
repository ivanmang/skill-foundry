# A5 Load/Store ISA Verification Report

## Summary

| Test | Status | Correctness | Notes |
|------|--------|-------------|-------|
| TADDTest.case_float_64x64 | ✅ PASS | max_diff=0 | VLD NORM + VADD + VST NORM_B32 |
| TGATHERTest.case1_float | ✅ PASS | max_diff=0 | VLD + VGATHER2 + VST |
| TLOADTest.case_float_128x128 | ✅ PASS | verified | Uses MTE2 (DMA), not VLD |

---

## Latency Measurements

### Measured from Simulator Instruction Logs

| Instruction | Mode | Issue→Retire | Sample IDs |
|-------------|------|--------------|------------|
| **RV_VLD** | NORM | **9 cycles** | ID=112: 2655→2664 |
| **RV_VADD** | F32 | **7 cycles** | ID=115: 2662→2669 |
| **RV_VST** | NORM_B32 | **9 cycles** | ID=116: 2667→2676 |
| **RV_VGATHER2** | B32 | **28 cycles** | ID=130: 6132→6160 |

### Throughput Analysis

| Instruction | Observed Throughput | Notes |
|-------------|---------------------|-------|
| RV_VLD | 2 per cycle | Dual-issue capable (ID 112,113 same cycle) |
| RV_VADD | 2 per cycle | Dual-issue capable (16 ops in 8 cycles observed) |
| RV_VST | 1 per cycle | With predicate mask |
| RV_VGATHER2 | ~0.1 per cycle | Index-based, much slower |

---

## Dist Modes Verified

### VLD (Vector Load)

| Mode | Test | Math | Verified |
|------|------|------|----------|
| `NORM` (NORAML) | TADD, TGATHER | `dst[i] = mem[base + i*sizeof(T)]` | ✅ |
| `BRC_B8/16/32` | - | Broadcast | 🔲 TODO |
| `US_B8/16` | - | Upsample | 🔲 TODO |
| `DS_B8/16` | - | Downsample | 🔲 TODO |
| `DINTLV_B8/16/32` | - | Deinterleave | 🔲 TODO |
| `UNPK_B8/16/32` | - | Unpack | 🔲 TODO |
| `BLK` | - | Block stride | 🔲 TODO |

### VST (Vector Store)

| Mode | Test | Math | Verified |
|------|------|------|----------|
| `NORM_B32` | TADD, TGATHER | `mem[base + i*4] = src[i]` | ✅ |
| `NORM_B8/16` | - | - | 🔲 TODO |
| `PK_B16/32/64` | - | Pack | 🔲 TODO |
| `INTLV_B8/16/32` | - | Interleave | 🔲 TODO |

### Special Ops

| Op | Test | Math | Verified |
|----|------|------|----------|
| `VGATHER2` | TGATHER | `dst[i] = mem[base + idx[i]*sizeof(T)]` | ✅ |
| `VSCATTER` | - | `mem[base + idx[i]] = src[i]` | 🔲 TODO |

---

## Math Verification

### VADD (from TADD test)
```
UB[0x0] = 0x40c00000 (6.0f)  → src0[0]
UB[0x10000] = 0x40400000 (3.0f) → src1[0]
Expected: 6.0 + 3.0 = 9.0 = 0x41100000
Output: 0x41100000 ✓
```

### VGATHER2 (from TGATHER test)
```
Index[0] = 0x4b83
Address = 0x4b83 * 4 = 0x12e0c
mem[0x12e0c] = 0xc0c00000 (-6.0f) → dst[0]

Verified: index × sizeof(float) = actual read address ✓
```

---

## Logs Location

```
npu_skills/pto-isa/verification/logs/
├── tadd_float_64x64/
│   ├── instr_log.dump
│   ├── instr_popped_log.dump
│   ├── ub.rd_log.dump
│   └── ub.wr_log.dump
└── tgather_float/
    ├── instr_log.dump
    └── instr_popped_log.dump
```

---

## Key Findings

1. **TLOAD uses MTE (DMA engine)**, not vector unit VLD instructions
   - TLOAD: GM → UB via MTE2 (`MOV_SRC_TO_DST_ALIGNv2`)
   - For VLD/VST testing, use TADD/TGATHER which operate on UB directly

2. **VLD dual-issue confirmed**: Two VLD can issue in same cycle

3. **VGATHER2 is ~3x slower than VLD**: 28 vs 9 cycles
   - Due to index-based address calculation

4. **Instruction pipeline**: ~9 cycles latency for memory ops, ~7 cycles for compute

---

## Next Steps

1. 🔲 Test TSCATTER for VSCATTER verification
2. 🔲 Find test cases that use US/DS/DINTLV/INTLV modes
3. 🔲 Test different data types (fp16, int8, etc.)
4. 🔲 Test unaligned load/store (VLDU/VSTU)
