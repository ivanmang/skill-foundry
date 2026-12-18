# A5 VLD/VST Dist Mode Verification Plan (Updated)

## Overview

**Goal:** Verify all VLD/VST dist modes with use cases from pto-isa library.

---

## VLD Dist Modes (Load)

### 1. NORM (Normal Load) - `dist:NORAML`
**Use Case:** Basic contiguous vector load
```cpp
// From TGather.hpp, TCvt.hpp
vlds(index, src1Ptr, offset, NORM);
vlds(v_input_0, src, i * ELE_CNT_B16, NORM);
```
**Math:** `dst[i] = mem[base + i * sizeof(T)]`
**Status:** ✅ Verified (TADD, TGATHER tests)
**Latency:** 9 cycles

---

### 2. UNPK_B8 (Unpack 8→16 bit)
**Use Case:** Type conversion int8 → int16/half
```cpp
// From TCvt.hpp - cast8to16
vlds(v_input_0, src, i * ELE_CNT_B16, UNPK_B8);
vcvt(v_output, v_input_0, preg_b8, PART_EVEN);
```
**Math:** 
```
Input:  [a0 a1 a2 a3 a4 a5 a6 a7 ...] (8-bit, 256 elements)
Output: [a0 0 a1 0 a2 0 a3 0 ...] (16-bit, 128 elements zero-extended)
```
**Status:** 🔲 TODO
**Test:** `tcvt/case_*_s8_to_s16*` or `case_*_u8_to_u16*`

---

### 3. UNPK_B16 (Unpack 16→32 bit)
**Use Case:** Type conversion int16/half → int32/float
```cpp
// From TCvt.hpp - cast16to32
vlds(v_input_0, src, i * ELE_CNT_B32, UNPK_B16);
vcvt(v_output, v_input_0, preg_b16, R(), PART_EVEN);
```
**Math:**
```
Input:  [a0 a1 a2 a3 ...] (16-bit, 128 elements)
Output: [a0 0 a1 0 ...] (32-bit, 64 elements zero-extended)
```
**Status:** 🔲 TODO
**Test:** `tcvt/case_*_half_to_float*`

---

### 4. UNPK_B32 (Unpack 32→64 bit)
**Use Case:** Type conversion int32/float → int64
```cpp
// From TCvt.hpp - cast32toS64
vlds(v_input_0, src, i * ELE_CNT_B64, UNPK_B32);
vcvt(v_output, v_input_0, preg_b32, PART_EVEN);
```
**Math:**
```
Input:  [a0 a1 ...] (32-bit, 64 elements)
Output: [a0 0 ...] (64-bit, 32 elements zero-extended)
```
**Status:** 🔲 TODO
**Test:** `tcvt/case_*_int32_to_int64*`

---

### 5. DINTLV_B16 (Deinterleave 16-bit)
**Use Case:** Type conversion requiring even/odd split (e.g., fp16 → fp8)
```cpp
// From TCvt.hpp - cast16to8
vlds(v_input_0, v_input_1, src, srcOffset, DINTLV_B16);
vcvt(v_output_odd, v_input_1, preg_b16, R(), RS_ENABLE, PART_ODD);
vcvt(v_output_even, v_input_0, preg_b16, R(), RS_ENABLE, PART_EVEN);
vor(v_output, v_output_even, v_output_odd, preg_b8);
```
**Math:**
```
Input:  [a0 a1 a2 a3 a4 a5 a6 a7 ...] (interleaved)
Output0: [a0 a2 a4 a6 ...] (even elements)
Output1: [a1 a3 a5 a7 ...] (odd elements)
```
**Status:** 🔲 TODO
**Test:** `tcvt/case_*_half_to_u8*` or `case_*_s16_to_s8*`

---

### 6. DINTLV_B32 (Deinterleave 32-bit)
**Use Case:** Type conversion float → int16 requiring even/odd split
```cpp
// From TCvt.hpp - cast32to16
vlds(v_input_0, v_input_1, src, srcOffset, DINTLV_B32);
vcvt(v_output_odd, v_input_1, preg_b32, R(), RS_ENABLE, PART_ODD);
vcvt(v_output_even, v_input_0, preg_b32, R(), RS_ENABLE, PART_EVEN);
vor(v_output, v_output_even, v_output_odd, preg_b16);
```
**Math:** Same as DINTLV_B16 but for 32-bit elements
**Status:** 🔲 TODO
**Test:** `tcvt/case_*_float_to_half*`

---

## VST Dist Modes (Store)

### 1. NORM_B8/B16/B32 (Normal Store)
**Use Case:** Basic contiguous vector store
```cpp
// From TCvt.hpp, TGather.hpp
vsts(v_output, dst, i * ELE_CNT_B16, NORM_B16, preg_b16);
vsts(v_output, dst, offset, NORM_B32, preg);
```
**Math:** `mem[base + i * sizeof(T)] = src[i]`
**Status:** ✅ NORM_B32 Verified (TADD, TGATHER tests)
**Latency:** 9 cycles

---

### 2. PK_B16 (Pack to 16-bit)
**Use Case:** Pack active lanes after conversion (e.g., s16→s8)
```cpp
// From TGather.hpp (fp8 case)
vsts((vector_u8)vOutput, (__ubuf__ uint8_t *)dstPtr, offset, PK_B16, preg);

// From TCvt.hpp - cast16to8
vsts(v_output_even, dst, i * ELE_CNT_B16, PK_B16, preg_b16_st);
```
**Math:** Pack every other element, compressing data
**Status:** 🔲 TODO
**Test:** `tgather/case1_half*` or `tcvt/case_*_s16_to_s8*`

---

### 3. PK_B32 (Pack to 32-bit)
**Use Case:** Pack active lanes for 32-bit data
```cpp
// From TGather.hpp (broadcast case)
vsts(v_output, dstPtr, offset, PK_B32, preg);

// From TCvt.hpp - cast32to16
vsts(v_output_even, dst, dstOffset, PK_B32, preg_b32_st);
```
**Math:** Pack every other 32-bit element
**Status:** 🔲 TODO
**Test:** `tgather/case1_float_P*`

---

### 4. PK_B64 (Pack to 64-bit)
**Use Case:** Pack active lanes for 64-bit data
```cpp
// From TCvt.hpp - castS64to32
vsts(v_output, dst, i * ELE_CNT_B64, PK_B64, preg_b32);
```
**Math:** Pack every other 64-bit element
**Status:** 🔲 TODO
**Test:** `tcvt/case_*_int64_to_int32*`

---

### 5. INTLV_B8/B16/B32 (Interleave)
**Use Case:** Interleave two vectors into one output
```cpp
// Reverse of DINTLV - used in TTrans
// Expected: vsts(v0, v1, dst, offset, INTLV_B32, preg);
```
**Math:**
```
Input0: [a0 a2 a4 a6 ...]
Input1: [a1 a3 a5 a7 ...]
Output: [a0 a1 a2 a3 a4 a5 a6 a7 ...]
```
**Status:** 🔲 TODO (need to find test case)

---

## Special Load Operations

### VGATHER2 (Indexed Gather)
**Use Case:** Index-based lookup (embedding, transpose)
```cpp
// From TGather.hpp
vgather2(v_output, src0Ptr, (vector_u32 &)index, preg);
```
**Math:** `dst[i] = mem[base + index[i] * sizeof(T)]`
**Status:** ✅ Verified
**Latency:** 28 cycles (~3x VLD)

---

## Summary Table

| Mode | Category | Use Case | Source File | Status |
|------|----------|----------|-------------|--------|
| NORM | VLD | Basic load | All | ✅ 9cy |
| UNPK_B8 | VLD | int8→int16 | TCvt.hpp:329 | 🔲 |
| UNPK_B16 | VLD | int16→int32 | TCvt.hpp:273 | 🔲 |
| UNPK_B32 | VLD | int32→int64 | TCvt.hpp:217 | 🔲 |
| DINTLV_B16 | VLD | fp16→fp8 | TCvt.hpp:703 | 🔲 |
| DINTLV_B32 | VLD | float→int16 | TCvt.hpp:522 | 🔲 |
| NORM_B32 | VST | Basic store | All | ✅ 9cy |
| PK_B16 | VST | Pack 16-bit | TGather.hpp:145 | 🔲 |
| PK_B32 | VST | Pack 32-bit | TGather.hpp:116 | 🔲 |
| PK_B64 | VST | Pack 64-bit | TCvt.hpp:136 | 🔲 |
| VGATHER2 | Special | Index lookup | TGather.hpp | ✅ 28cy |

---

## Next Steps

1. 🔲 Run tcvt tests to verify UNPK/DINTLV modes
2. 🔲 Analyze tcvt logs for mode-specific latency
3. 🔲 Run tgather with fp8/predicate cases for PK modes
4. 🔲 Find/create INTLV test case
5. 🔲 Update a5_intrinsic_ir.md with complete mode documentation
