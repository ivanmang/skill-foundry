# PTO-IR to MDPT Lowering Analysis

This document analyzes how the PTO-IR `masked_tile` design maps to our MDPT predication implementation, covering flexibility, A5 template versions, and E2E broadcast/reduce patterns.

---

## Table of Contents

1. [IR to MDPT Mapping](#ir-to-mdpt-mapping)
2. [Mask Representation](#mask-representation)
3. [A5 Template Versions](#a5-template-versions)
4. [Flexibility Analysis](#flexibility-analysis)
5. [E2E Reduce/Broadcast Examples](#e2e-reducebroadcast-examples)
6. [PTO-ISA Changes Required](#pto-isa-changes-required)
7. [Gap Analysis](#gap-analysis)
8. [Appendix: Control Flow Use Cases](#appendix-control-flow-use-cases)

---

## IR to MDPT Mapping

### Type Correspondence

| PTO-IR Type | MDPT Type | Notes |
|-------------|-----------|-------|
| `mask_buf<rows, cols, packed>` | `PredTensor1D` (uncompressed) | Contains `TileVec<uint8>` member |
| `partition_tensor_view<valid_shape>` | `PredCompressed4D` | Rectangular bounds only |
| `masked_tile<collapse, lane_order>` | Combined tile + pred | Binds data and mask |

### IR Operations to MDPT Functions

| PTO-IR Op | MDPT Function | Description |
|-----------|---------------|-------------|
| `gen_valid_mask` | Expand compressed 4D → bits | Materialize ND valid bounds to per-lane bits |
| `tload_pack` | Access `mask.vecTile` member | No new API needed |
| `tstore_pack` | Access `mask.vecTile` member | No new API needed |
| mask combining (binary ops) | `TAND/TOR` on `mask.vecTile` | Standard tile AND/OR ops |

### Collapse Rule Mapping

The IR's `collapse = [[0], [1, 2, ..., n]]` maps directly to our axis concept:

```
collapse = [[0], [1,2,...,n]]
           │      │
           │      └── dims merged to N (inner) → PTILE_N
           └── dim 0 maps to M (outer) → PTILE_M
```

---

## Mask Representation

### Uncompressed Mask: PredTensor1D

The uncompressed mask **directly contains a `TileVec<uint8>` member**. No special load/store API needed — just access the `vecTile` member:

```cpp
struct PredTensor1D {
    // The mask IS a VecTile — direct member, not separate allocation
    TileVec<uint8_t, M, (N+7)/8> vecTile;
    
    // Convenience accessors
    bool get(int row, int col) const {
        int bit_idx = row * N + col;
        int byte_idx = bit_idx / 8;
        int bit_offset = bit_idx % 8;
        return (vecTile.data[byte_idx] >> bit_offset) & 1;
    }
    
    void set(int row, int col, bool val) {
        int bit_idx = row * N + col;
        int byte_idx = bit_idx / 8;
        int bit_offset = bit_idx % 8;
        if (val) {
            vecTile.data[byte_idx] |= (1 << bit_offset);
        } else {
            vecTile.data[byte_idx] &= ~(1 << bit_offset);
        }
    }
};
```

**Key point:** `TLOAD(mask.vecTile, gm_ptr)` uses existing TLOAD — no new `TLOAD_PRED` API!

**Purpose:** Type-safe template overload — distinguishes mask operand from data operands:
```cpp
// Clear intent: mask is PredTensor1D, not another TileVec
void TAdd(TileVec& dst, TileVec& src0, TileVec& src1, PredTensor1D& mask);
```

### Compressed Mask: PredCompressed4D

```cpp
struct PredCompressed4D {
    uint16_t dim0;  // Innermost valid count
    uint16_t dim1;
    uint16_t dim2;
    uint16_t dim3;  // Outermost valid count
    
    enum TargetAxis { PTILE_N, PTILE_M } axis;
};
```

### gen_valid_mask: Expand Compressed → Uncompressed

Uses **vector VF function** to create predicates — no scalar element-by-element setting:

```cpp
// IR input: valid_shape = [3, 8, 5] with shape = [4, 8, 16]
// collapse = [[0], [1,2]]  →  M=4, N=8*16=128

template <typename T>
void gen_valid_mask(PredTensor1D& mask,
                    int* shape, int* valid_shape,
                    int rank, int** collapse) {
    
    constexpr unsigned ElementsPerRepeat = REPEAT_BYTE / sizeof(T);
    int N = compute_N_from_collapse(shape, collapse);  // e.g., 8*16=128
    int M = compute_M_from_collapse(shape, collapse);  // e.g., 4
    uint16_t repeatTimes = CeilDivision(N, ElementsPerRepeat);
    
    __VEC_SCOPE__ {
        RegTensor<uint8_t> vmask;
        
        for (int m = 0; m < M; m++) {
            // Compute valid cols for this row from valid_shape
            int valid_cols = compute_valid_cols_for_row(m, shape, valid_shape, collapse);
            
            // Use VF to generate and store predicate bits
            uint32_t remaining = valid_cols;
            for (uint16_t j = 0; j < repeatTimes; ++j) {
                MaskReg preg = CreatePredicate<T>(remaining);
                
                // Convert MaskReg → uint8 bits and store to mask.vecTile
                save_predicate_to_mask(vmask, preg);
                vsts(vmask, mask.vecTile.data, 
                     m * ((N + 7) / 8) + j * (ElementsPerRepeat / 8), NORM);
            }
        }
    }
}
```

**Key insight:** `CreatePredicate<T>(count)` + vector store, not scalar `mask.set(m, n, true)` loops.

---

## A5 Template Versions

Each elementwise, reduce, and broadcast template has **3 versions** with A5 SIMD VF loop structure:

| Version | Mask Type | Loop Structure | Use Case |
|---------|-----------|----------------|----------|
| **V1: 2D Tile Only** | None | SIMD VF 2-level | Full tiles, no masking |
| **V2: Uncompressed Mask** | `PredTensor1D` | SIMD VF 2-level + mask bit load | Sparse/irregular per-element |
| **V3: Compressed 5D** | `PredCompressed4D` | SIMD VF 5-level | ND valid shape, efficient |

### Version 1: 2D Tile Only (Existing A5 Pattern)

Based on actual A5 `TBinOps_2D_NoPostUpdate` from TBinOp.hpp:

```cpp
// Existing A5 binary op template
template <typename Op, typename T, unsigned ElementsPerRepeat, unsigned DstRowStride>
PTO_INTERNAL void TBinOps_2D_NoPostUpdate(
    __ubuf__ T *dstPtr, __ubuf__ T *src0Ptr, __ubuf__ T *src1Ptr, 
    unsigned validRows, unsigned validCols) {
    
    uint16_t repeatTimes = CeilDivision(validCols, ElementsPerRepeat);

    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vreg2;
        MaskReg preg;
        constexpr auto distValue = std::integral_constant<::DistVST, 
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_NORM>())>();
        
        // Outer loop: rows
        for (uint16_t i = 0; i < (uint16_t)(validRows); ++i) {
            uint32_t sreg = (uint32_t)(validCols);
            
            // Inner SIMD loop: repeats over columns
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; ++j) {
                preg = CreatePredicate<T>(sreg);  // Tail predicate
                vlds(vreg0, src0Ptr, i * Src0RowStride + j * ElementsPerRepeat, NORM);
                vlds(vreg1, src1Ptr, i * Src1RowStride + j * ElementsPerRepeat, NORM);
                Op::BinInstr(vreg2, vreg0, vreg1, preg);  // vadd with predicate
                vsts(vreg2, dstPtr, i * DstRowStride + j * ElementsPerRepeat, distValue, preg);
            }
        }
    }
}

// Existing A5 row reduce (from TRowSum.hpp)
template <typename ReduceOp, typename TileDataOut, typename TileDataIn, unsigned elementsPerRepeat>
PTO_INTERNAL void TRowReduceImpl(
    __ubuf__ typename TileDataOut::DType *dstPtr,
    __ubuf__ typename TileDataIn::DType *srcPtr,
    uint32_t rows, uint32_t cols) {
    
    using T = typename TileDataIn::DType;
    uint16_t repeatTimes = CeilDivision(cols, elementsPerRepeat);
    
    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vregdst;
        MaskReg preg, pregdst;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_ONEPT>())>();
        uint32_t destItems = 1;
        pregdst = CreatePredicate<T>(destItems);
        
        // Outer loop: rows
        for (uint16_t i = 0; i < (uint16_t)rows; ++i) {
            vbr(vregdst, ReduceOp::InitVal);  // Init accumulator
            uint32_t sreg = cols;
            
            // Inner SIMD loop: reduce over columns
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; j++) {
                preg = CreatePredicate<T>(sreg);
                vlds(vreg0, srcPtr, i * TileDataIn::RowStride + j * elementsPerRepeat, NORM);
                ReduceOp::Reduce(vreg1, vreg0, preg);     // vcadd
                ReduceOp::Accumulate(vregdst, vregdst, vreg1, pregdst);
            }
            vsts(vregdst, dstPtr, i * TileDataOut::RowStride, distValue, pregdst);
        }
    }
}
```

### Version 2: Uncompressed Mask (Per-Element Predicate)

**Key change:** Load mask bits in SIMD inner loop, convert to `MaskReg`:

```cpp
// V2: Binary op with uncompressed mask
template <typename Op, typename T, unsigned ElementsPerRepeat, unsigned DstRowStride>
PTO_INTERNAL void TBinOps_2D_Uncompressed(
    __ubuf__ T *dstPtr, __ubuf__ T *src0Ptr, __ubuf__ T *src1Ptr,
    __ubuf__ uint8_t *maskPtr,  // Mask tile vecTile.data in UB
    unsigned validRows, unsigned validCols) {
    
    uint16_t repeatTimes = CeilDivision(validCols, ElementsPerRepeat);

    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vreg2;
        RegTensor<uint8_t> vmask;
        MaskReg preg;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_NORM>())>();
        
        // Outer loop: rows
        for (uint16_t i = 0; i < (uint16_t)(validRows); ++i) {
            
            // Inner SIMD loop: repeats over columns
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; ++j) {
                // === Load mask bits for this repeat ===
                uint32_t maskOffset = (i * validCols + j * ElementsPerRepeat) / 8;
                vlds(vmask, maskPtr, maskOffset, NORM);
                
                // Convert mask bits to MaskReg predicate
                preg = CreatePredicateFromBits<T>(vmask, j * ElementsPerRepeat % 8);
                
                // Load data, compute, store with mask
                vlds(vreg0, src0Ptr, i * Src0RowStride + j * ElementsPerRepeat, NORM);
                vlds(vreg1, src1Ptr, i * Src1RowStride + j * ElementsPerRepeat, NORM);
                Op::BinInstr(vreg2, vreg0, vreg1, preg);
                vsts(vreg2, dstPtr, i * DstRowStride + j * ElementsPerRepeat, distValue, preg);
            }
        }
    }
}

// V2: Row reduce with uncompressed mask
template <typename ReduceOp, typename T, unsigned elementsPerRepeat>
PTO_INTERNAL void TRowReduce_Uncompressed(
    __ubuf__ T *dstPtr, __ubuf__ T *srcPtr, __ubuf__ uint8_t *maskPtr,
    uint32_t rows, uint32_t cols) {
    
    uint16_t repeatTimes = CeilDivision(cols, elementsPerRepeat);
    
    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vregdst;
        RegTensor<uint8_t> vmask;
        MaskReg preg, pregdst;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_ONEPT>())>();
        uint32_t destItems = 1;
        pregdst = CreatePredicate<T>(destItems);
        
        // Outer loop: rows
        for (uint16_t i = 0; i < (uint16_t)rows; ++i) {
            vbr(vregdst, ReduceOp::InitVal);
            
            // Inner SIMD loop with mask check
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; j++) {
                // === Load mask bits ===
                uint32_t maskOffset = (i * cols + j * elementsPerRepeat) / 8;
                vlds(vmask, maskPtr, maskOffset, NORM);
                preg = CreatePredicateFromBits<T>(vmask, j * elementsPerRepeat % 8);
                
                vlds(vreg0, srcPtr, i * RowStride + j * elementsPerRepeat, NORM);
                ReduceOp::Reduce(vreg1, vreg0, preg);  // vcadd with mask
                ReduceOp::Accumulate(vregdst, vregdst, vreg1, pregdst);
            }
            vsts(vregdst, dstPtr, i * OutRowStride, distValue, pregdst);
        }
    }
}
```

### Version 3: Compressed 5-Level Loop (ND Valid Shape)

**Key change:** Extend outer loop to 5 levels from compressed dims; SIMD inner loop processes d0:

```cpp
// V3: Binary op with compressed 5-level loop
template <typename Op, typename T, unsigned ElementsPerRepeat>
PTO_INTERNAL void TBinOps_5D_Compressed(
    __ubuf__ T *dstPtr, __ubuf__ T *src0Ptr, __ubuf__ T *src1Ptr,
    const PredCompressed4D& pred,
    unsigned tileRows, unsigned tileCols) {
    
    uint16_t repeatTimes = CeilDivision(pred.dim0, ElementsPerRepeat);

    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vreg2;
        MaskReg preg;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_NORM>())>();
        
        // 5-level outer loops from compressed dims
        for (uint16_t d3 = 0; d3 < pred.dim3; ++d3) {           // Level 3
            for (uint16_t d2 = 0; d2 < pred.dim2; ++d2) {       // Level 2
                for (uint16_t d1 = 0; d1 < pred.dim1; ++d1) {   // Level 1
                    
                    // Compute M index from outer dims
                    uint32_t m_idx = (d3 * pred.dim2 + d2) * pred.dim1 + d1;
                    
                    // SIMD inner loop over d0 (innermost dim)
                    uint32_t sreg = pred.dim0;
                    for (uint16_t j = 0; j < repeatTimes; ++j) {
                        preg = CreatePredicate<T>(sreg);
                        
                        uint32_t n_offset = j * ElementsPerRepeat;
                        vlds(vreg0, src0Ptr, m_idx * tileCols + n_offset, NORM);
                        vlds(vreg1, src1Ptr, m_idx * tileCols + n_offset, NORM);
                        Op::BinInstr(vreg2, vreg0, vreg1, preg);
                        vsts(vreg2, dstPtr, m_idx * tileCols + n_offset, distValue, preg);
                    }
                }
            }
        }
    }
}

// V3: Row reduce with compressed 5-level loop
template <typename ReduceOp, typename T, unsigned ElementsPerRepeat>
PTO_INTERNAL void TRowReduce_5D_Compressed(
    __ubuf__ T *dstPtr, __ubuf__ T *srcPtr,
    const PredCompressed4D& pred,
    unsigned tileRows, unsigned tileCols) {
    
    uint16_t repeatTimes = CeilDivision(pred.dim0, ElementsPerRepeat);
    
    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vregdst;
        MaskReg preg, pregdst;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_ONEPT>())>();
        uint32_t destItems = 1;
        pregdst = CreatePredicate<T>(destItems);
        
        // 5-level outer loops — d0 is reduce axis
        for (uint16_t d3 = 0; d3 < pred.dim3; ++d3) {
            for (uint16_t d2 = 0; d2 < pred.dim2; ++d2) {
                for (uint16_t d1 = 0; d1 < pred.dim1; ++d1) {
                    
                    // Output index (d0 collapsed out)
                    uint32_t out_idx = (d3 * pred.dim2 + d2) * pred.dim1 + d1;
                    uint32_t m_idx = out_idx;
                    
                    // Initialize accumulator
                    vbr(vregdst, ReduceOp::InitVal);
                    
                    // SIMD reduce loop over d0 (innermost)
                    uint32_t sreg = pred.dim0;
                    for (uint16_t j = 0; j < repeatTimes; ++j) {
                        preg = CreatePredicate<T>(sreg);
                        
                        uint32_t n_offset = j * ElementsPerRepeat;
                        vlds(vreg0, srcPtr, m_idx * tileCols + n_offset, NORM);
                        ReduceOp::Reduce(vreg1, vreg0, preg);  // vcadd
                        ReduceOp::Accumulate(vregdst, vregdst, vreg1, pregdst);
                    }
                    
                    // Store single reduced value
                    vsts(vregdst, dstPtr, out_idx, distValue, pregdst);
                }
            }
        }
    }
}

// V3: Broadcast with compressed 5-level loop
template <typename Op, typename T, unsigned ElementsPerRepeat>
PTO_INTERNAL void TBroadcastAdd_5D_Compressed(
    __ubuf__ T *dstPtr, __ubuf__ T *srcPtr, __ubuf__ T *biasPtr,
    const PredCompressed4D& pred,
    unsigned tileRows, unsigned tileCols) {
    
    uint16_t repeatTimes = CeilDivision(pred.dim0, ElementsPerRepeat);
    
    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vregbias, vregdst;
        MaskReg preg;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_NORM>())>();
        
        // 5-level outer loops — bias broadcast over d0
        for (uint16_t d3 = 0; d3 < pred.dim3; ++d3) {
            for (uint16_t d2 = 0; d2 < pred.dim2; ++d2) {
                for (uint16_t d1 = 0; d1 < pred.dim1; ++d1) {
                    
                    // Bias index from outer dims (d1 is bias axis)
                    uint32_t bias_idx = d1;
                    
                    // Load bias once, broadcast to register
                    vlds(vregbias, biasPtr, bias_idx, NORM);
                    vbr(vreg1, vregbias);  // Broadcast to all lanes
                    
                    // M index in tile
                    uint32_t m_idx = (d3 * pred.dim2 + d2) * pred.dim1 + d1;
                    
                    // SIMD inner loop over d0 — add broadcast bias
                    uint32_t sreg = pred.dim0;
                    for (uint16_t j = 0; j < repeatTimes; ++j) {
                        preg = CreatePredicate<T>(sreg);
                        
                        uint32_t n_offset = j * ElementsPerRepeat;
                        vlds(vreg0, srcPtr, m_idx * tileCols + n_offset, NORM);
                        Op::BinInstr(vregdst, vreg0, vreg1, preg);  // vadd
                        vsts(vregdst, dstPtr, m_idx * tileCols + n_offset, distValue, preg);
                    }
                }
            }
        }
    }
}
```

### Template Selection

| Condition | Template Version |
|-----------|------------------|
| No mask, full tile | V1: 2D Tile Only |
| Sparse/irregular mask | V2: Uncompressed (mask bits in SIMD inner loop) |
| ND valid_shape (rectangular) | V3: Compressed 5-level |

---

## Flexibility Analysis

### Collapse Rule

Per IR Verifier Rules, collapse groups must be:
- **Contiguous** — dims in each group are consecutive
- **Disjoint** — each dim appears exactly once
- **Cover all dims** — no dim left out

**Allowed patterns:**

| Collapse | M dims | N dims | Use Case |
|----------|--------|--------|----------|
| `[[0], [1,2,3]]` | dim0 | dims 1-3 | Elementwise, reduce N, broadcast to N |
| `[[0,1,2], [3]]` | dims 0-2 | dim3 | Reduce over dim3, broadcast from dim3 |

> **Note:** Balanced split like `[[0,1], [2,3]]` is not necessary — elementwise ops can always use `[[0], [1..n]]` packing.

**Not allowed (V1):**

| Collapse | Reason |
|----------|--------|
| `[[0,2], [1,3]]` | Non-contiguous (dim0 and dim2 not adjacent) |

### Key Constraint: No Reduce/Broadcast at Concat Axis

**Critical assumption:** Reduce and broadcast operations **cannot operate at the concatenation boundary** within a collapsed group.

| Operation | Allowed Axis | Not Allowed |
|-----------|--------------|-------------|
| Reduce | Last dim of N group (e.g., dim3 in `[[0], [1,2,3]]`) | Middle of N group |
| Broadcast | First dim of N group expands | Middle of collapsed group |

**Why:** When dims are concatenated, the linearized axis loses boundary information. Reducing/broadcasting at a concat boundary would require re-materializing the original dim structure.

**Solution:** Choose collapse to put reduce/broadcast axis at group boundary.

---

## E2E Reduce/Broadcast Examples

### Example 1: Reduce Inner Axis

```
Input: [100, 2, 2, 2] with valid_shape [80, 2, 1, 2]
Goal: Reduce over last axis (dim3) → Output: [100, 2, 2]

Collapse = [[0,1,2], [3]]
  M = 100 * 2 * 2 = 400 (outer dims)
  N = 2 (reduce axis)
```

**Using Compressed 5-Level Template:**

```cpp
// Compressed predication
PredCompressed4D pred = {
    .dim0 = 2,   // N axis (reduce dim), valid=2
    .dim1 = 1,   // dim2 valid=1
    .dim2 = 2,   // dim1 valid=2
    .dim3 = 80,  // dim0 valid=80
    .axis = PTILE_N
};

// 5-level reduce template
TileVec<float, 400, 2> tile_in;
TileVec<float, 400, 1> tile_out;

for (int d3 = 0; d3 < pred.dim3; d3++) {       // dim0: 0..79
    for (int d2 = 0; d2 < pred.dim2; d2++) {   // dim1: 0..1
        for (int d1 = 0; d1 < pred.dim1; d1++) { // dim2: 0..0 (only 1 valid)
            
            int m = (d3 * 2 + d2) * 2 + d1;  // M index
            
            // Reduce over d0 (N axis)
            float sum = 0;
            for (int d0 = 0; d0 < pred.dim0; d0++) {  // dim3: 0..1
                sum += tile_in[m][d0];
            }
            tile_out[m][0] = sum;
        }
    }
}

// Only processes valid region: 80*2*1 = 160 rows
// Invalid rows (160-399) untouched
```

### Example 2: Broadcast Bias

```
Input: [4, 8, 16], Bias: [8] → broadcast to [4, 8, 16]
valid_shape: [3, 8, 5]

Collapse = [[0], [1,2]]
  M = 4, N = 128
  Bias applies at dim1 boundary
```

**Using Compressed 5-Level Template:**

```cpp
PredCompressed4D pred = {
    .dim0 = 5,   // dim2 valid (innermost of N)
    .dim1 = 8,   // dim1 valid (bias axis)
    .dim2 = 1,   // unused
    .dim3 = 3,   // dim0 valid (M axis)
    .axis = PTILE_N
};

TileVec<float, 4, 128> tile_in, tile_out;
TileVec<float, 1, 8> bias;

for (int d3 = 0; d3 < pred.dim3; d3++) {       // M: 0..2
    for (int d1 = 0; d1 < pred.dim1; d1++) {   // dim1 (bias index): 0..7
        
        float bias_val = bias[0][d1];  // Load bias once per d1
        
        // Broadcast to all valid d0
        for (int d0 = 0; d0 < pred.dim0; d0++) {  // dim2: 0..4
            int n = d1 * 16 + d0;  // N index
            tile_out[d3][n] = tile_in[d3][n] + bias_val;
        }
    }
}
```

### Example 3: LayerNorm with Uncompressed Mask

For sparse/irregular masks, use V2 template with predicate check in inner loop:

```cpp
PredTensor1D mask;
gen_valid_mask(mask, shape, valid_shape, collapse);

// Load mask tile (mask.vecTile is a TileVec<uint8>)
TLOAD(mask.vecTile, mask_gm_ptr);

// Reduce mean — check mask in inner loop
float sum = 0;
int count = 0;
for (int m = 0; m < M; m++) {
    for (int n = 0; n < N; n++) {
        if (mask.get(m, n)) {  // Predicate check
            sum += tile_x[m][n];
            count++;
        }
    }
}
float mean = sum / count;

// Broadcast subtract — same pattern
for (int m = 0; m < M; m++) {
    for (int n = 0; n < N; n++) {
        if (mask.get(m, n)) {
            tile_x[m][n] -= mean;
        }
    }
}
```

---

## PTO-ISA Changes Required

### Key Insight: Minimal New APIs

**The mask `vecTile` member is a regular tile** — use existing TLOAD/TSTORE:

| Operation | Implementation | New API? |
|-----------|----------------|----------|
| Load mask | `TLOAD(mask.vecTile, ptr)` | ❌ No |
| Store mask | `TSTORE(ptr, mask.vecTile)` | ❌ No |
| Mask AND/OR/NOT | `TAND/TOR/TNOT(mask.vecTile, ...)` | ❌ No |

### Only New Operation: gen_valid_mask

Expand compressed 4D bounds to uncompressed bits:

```cpp
void GEN_VALID_MASK(
    PredTensor1D& mask,           // Output: mask with vecTile member
    int* shape,                    // Logical shape
    int* valid_shape,              // Valid bounds
    int rank,
    int** collapse,
    LaneOrder lane_order
);
```

### Template Changes

Each template gains 2 new versions:

| Template | V1 (existing) | V2 (new) | V3 (new) |
|----------|---------------|----------|----------|
| `tadd` | 2D loop | + predicate in inner | 5-level loop |
| `treduce` | 2D loop | + predicate in inner | 5-level, reduce innermost |
| `tbroadcast` | 2D loop | + predicate in inner | 5-level, broadcast innermost |

---

## Gap Analysis

### ✅ No New API Needed

| Feature | Implementation | Status |
|---------|----------------|--------|
| Mask load/store | `TLOAD/TSTORE(mask.vecTile, ...)` | ✅ Existing |
| Mask AND/OR/NOT | `TAND/TOR/TNOT` on `mask.vecTile` | ✅ Existing |
| Mask reduce | `TREDUCE` on `mask.vecTile` | ✅ Existing |

### 🔄 Needs Implementation

| Feature | Priority | Effort |
|---------|----------|--------|
| `GEN_VALID_MASK` function | High | Medium |
| V2 templates (uncompressed mask) | High | Medium |
| V3 templates (compressed 5-level) | High | Medium |
| `PredTensor1D` struct with `vecTile` member | High | Low |
| `PredCompressed4D` struct | High | Low |

---

## Summary

### Template Versions

| Version | Loop | Mask | Use Case |
|---------|------|------|----------|
| V1 | 2D (M, N) | None | Full tiles |
| V2 | 2D + inner pred | Uncompressed | Sparse per-element |
| V3 | 5-level | Compressed | ND valid shape |

### Key Design Points

1. **Mask struct contains `vecTile` member** — no new load/store API
2. **Uncompressed mask:** predicate check in innermost loop
3. **Compressed mask:** extend to 5-level loop structure
4. **Only new op:** `GEN_VALID_MASK` (expand bounds → bits)

---

## Appendix: Control Flow Use Cases

### A.1 Embedding Lookup with Collision Detection

This is a use case example showing dynamic control flow with masks. **No new PTO-ISA/PTO-AS requirements** — implemented using existing mask operations.

```cpp
// Hash table lookup: find slot for each key, handle collisions
// Keys: [batch_size], Table: [table_size, embed_dim]

void embedding_lookup_with_collision(
    uint32_t* keys,
    float* table,
    float* output,
    int batch_size,
    int table_size,
    int embed_dim,
    int max_probes
) {
    // Predication: which keys still need lookup
    PredTensor1D active_mask;
    // Initialize: all keys active (set all bits)
    memset(active_mask.vecTile.data, 0xFF, ...);
    
    int probe = 0;
    while (probe < max_probes) {
        // Compute hash slots for active keys
        // Load table entries at computed slots
        // Check for match or empty slot
        
        // Update predication: clear matched/empty keys
        for (int i = 0; i < batch_size; i++) {
            if (matched[i] || empty_slot[i]) {
                active_mask.set(i, 0, false);
            }
        }
        
        // Early exit check using existing TREDUCE
        uint8_t any_active = TREDUCE_OR(active_mask.vecTile);
        if (any_active == 0) {
            break;  // All keys resolved
        }
        
        probe++;
    }
}
```

### A.2 Early Exit Pattern

```cpp
// Skip computation if all elements masked
PredTensor1D mask;
TLOAD(mask.vecTile, mask_ptr);

// Check if any valid elements
uint8_t any_valid = TREDUCE_OR(mask.vecTile);
if (any_valid == 0) {
    return;  // Early exit, nothing to compute
}

// Continue with masked computation...
```

### A.3 Density-Based Path Selection

```cpp
// Choose compute path based on mask density
int popcount = 0;
for (int i = 0; i < mask_bytes; i++) {
    popcount += __builtin_popcount(mask.vecTile.data[i]);
}

if (popcount == total_elements) {
    // Full tile - use V1 (no mask)
    tadd_2d(C, A, B);
} else if (popcount > threshold) {
    // Dense - use V2 (uncompressed mask)
    tadd_uncompressed(C, A, B, mask);
} else {
    // Very sparse - use gather/scatter
    tadd_sparse(C, A, B, mask);
}
```
