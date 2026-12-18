# Multi-Dimensional Predication Tensor (MDPT) Design

Predication tensors for mapping ND tensor valid shapes to PTO 2D tiles, supporting A5 template versions and multi-axis merging.

---

## Table of Contents

1. [Overview](#overview)
2. [Representation Formats](#representation-formats)
   - [Format 1: Uncompressed 1D Bit Tensor](#format-1-uncompressed-1d-bit-tensor)
   - [Format 2: 4D Compressed Predication](#format-2-4d-compressed-predication)
3. [A5 Template Versions](#a5-template-versions)
4. [Use Cases](#use-cases)
5. [Utility Functions](#utility-functions)
6. [Appendix: Dynamic Control Flow](#appendix-dynamic-control-flow)

---

## Overview

### Problem Statement

PTO operates on 2D tiles `(M, N)`, but real workloads involve:
- **ND tensors** with dynamic valid shapes (masked elements)
- **Multi-axis operations** requiring reshape/merge to 2D

### Design Goals

| Goal | Description |
|------|-------------|
| **Generality** | Represent sparse valid elements for any ND→2D mapping |
| **Efficiency** | Compact format for common dense patterns |
| **Reuse** | No new load/store APIs — mask is a `TileVec` member |
| **Hardware Fit** | Direct mapping to A5 SIMD VF loop structure |

### Tile Coordinate Naming

For a 2D tile `(M, N)`:

| Name | Refers To | Example |
|------|-----------|---------|
| `ptile_m` | Outer dimension (rows) | M axis |
| `ptile_n` | Inner dimension (cols) | N axis |

---

## Representation Formats

### Format 1: Uncompressed 1D Bit Tensor

The most general representation — one bit per element. **Just a `TileVec<uint8>` wrapper** for type-safe parameter overloading in eltwise/reduce/broadcast templates.

#### Structure

```cpp
// Thin wrapper for template overload resolution
// NO get/set functions — just a vecTile member
template <int M, int N>
struct PredTensor1D {
    TileVec<uint8_t, M, (N + 7) / 8> vecTile;
};
```

**Purpose:** Enables clear datatype distinction in template parameters:
```cpp
// Without wrapper — ambiguous TileVec overload
void TAdd(TileVec& dst, TileVec& src0, TileVec& src1, TileVec& mask);

// With wrapper — clear intent
void TAdd(TileVec& dst, TileVec& src0, TileVec& src1, PredTensor1D& mask);
```

#### Key Point: No New Load/Store API

```cpp
// Load mask using existing TLOAD — just access vecTile member
PredTensor1D<16, 64> mask;
TLOAD(mask.vecTile, mask_gm_ptr);  // Existing API!

// Mask operations use existing tile ops
TAND(mask_c.vecTile, mask_a.vecTile, mask_b.vecTile);  // Existing!
```

---

### Format 2: 4D Compressed Predication

Compact representation for ND→2D tensor mapping with rectangular valid regions.

#### Structure

```cpp
// 64-bit packed: 4 × 16-bit counts
struct PredCompressed4D {
    uint16_t dim0;  // Innermost valid count
    uint16_t dim1;
    uint16_t dim2;
    uint16_t dim3;  // Outermost valid count
    
    enum TargetAxis {
        PTILE_N,  // Compressed dims map to inner (N) axis
        PTILE_M   // Compressed dims map to outer (M) axis
    };
    TargetAxis axis;
};
```

#### gen_valid_mask: Expand Compressed → Uncompressed

Uses **vector VF function** to create and save predicates — no scalar element-by-element setting:

```cpp
// Expand compressed bounds to per-lane bits using VF predicate generation
template <int M, int N, typename T>
void gen_valid_mask(PredTensor1D<M, N>& mask,
                    int* shape, int* valid_shape,
                    int rank, int** collapse) {
    
    constexpr unsigned ElementsPerRepeat = REPEAT_BYTE / sizeof(T);
    uint16_t repeatTimes = CeilDivision(N, ElementsPerRepeat);
    
    __VEC_SCOPE__ {
        RegTensor<uint8_t> vmask;
        
        // For each row
        for (int m = 0; m < M; m++) {
            // Check if row is valid (outer dims check)
            bool row_valid = check_outer_dims_valid(m, shape, valid_shape, collapse);
            
            if (!row_valid) {
                // Zero entire row using vector store
                vbr(vmask, 0);
                vsts(vmask, mask.vecTile.data, m * ((N + 7) / 8), NORM);
            } else {
                // Generate predicate for valid columns in this row
                // valid_cols = compute from valid_shape and collapse pattern
                uint32_t valid_cols = compute_valid_cols(m, shape, valid_shape, collapse);
                
                // Use CreatePredicate to generate mask bits, then store
                for (uint16_t j = 0; j < repeatTimes; ++j) {
                    MaskReg preg = CreatePredicate<T>(valid_cols);
                    
                    // Convert MaskReg to uint8 bits and store
                    save_predicate_to_mask(vmask, preg);
                    vsts(vmask, mask.vecTile.data, 
                         m * ((N + 7) / 8) + j * (ElementsPerRepeat / 8), NORM);
                }
            }
        }
    }
}
```

**Key insight:** Use `CreatePredicate<T>(count)` + `save_predicate_to_mask()` rather than scalar `set(m, n, true)` loops.

---

## A5 Template Versions

Each elementwise, reduce, and broadcast template has **3 versions**:

| Version | Mask Type | Loop Structure | Use Case |
|---------|-----------|----------------|----------|
| **V1: 2D Tile Only** | None | SIMD VF 2-level | Full tiles, no masking |
| **V2: Uncompressed Mask** | `PredTensor1D` | SIMD VF 2-level + bit check | Sparse/irregular per-element |
| **V3: Compressed 5-Level** | `PredCompressed4D` | SIMD VF 5-level | ND valid shape, efficient |

### Version 1: 2D Tile Only (Existing A5 Pattern)

Based on actual A5 `TBinOps_2D_NoPostUpdate` implementation:

```cpp
// Existing A5 binary op template (from TBinOp.hpp)
template <typename Op, typename T, unsigned ElementsPerRepeat, 
          unsigned BlockSizeElem, unsigned DstRowStride>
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
            
            // Inner loop: SIMD repeats over columns
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; ++j) {
                preg = CreatePredicate<T>(sreg);  // Tail predicate from remaining cols
                vlds(vreg0, src0Ptr, i * Src0RowStride + j * ElementsPerRepeat, NORM);
                vlds(vreg1, src1Ptr, i * Src1RowStride + j * ElementsPerRepeat, NORM);
                Op::BinInstr(vreg2, vreg0, vreg1, preg);  // vadd with predicate
                vsts(vreg2, dstPtr, i * DstRowStride + j * ElementsPerRepeat, distValue, preg);
            }
        }
    }
}
```

### Version 2: Uncompressed Mask (Per-Element Predicate)

**Key change:** Load mask bits and apply in SIMD inner loop.

```cpp
// V2: Binary op with uncompressed mask
template <typename Op, typename T, unsigned ElementsPerRepeat, 
          unsigned BlockSizeElem, unsigned DstRowStride>
PTO_INTERNAL void TBinOps_2D_Uncompressed(
    __ubuf__ T *dstPtr, __ubuf__ T *src0Ptr, __ubuf__ T *src1Ptr,
    __ubuf__ uint8_t *maskPtr,  // Mask tile in UB
    unsigned validRows, unsigned validCols) {
    
    uint16_t repeatTimes = CeilDivision(validCols, ElementsPerRepeat);
    constexpr unsigned maskBytesPerRepeat = (ElementsPerRepeat + 7) / 8;

    __VEC_SCOPE__ {
        RegTensor<T> vreg0, vreg1, vreg2;
        RegTensor<uint8_t> vmask;
        MaskReg preg;
        constexpr auto distValue = std::integral_constant<::DistVST,
            static_cast<::DistVST>(GetDistVst<T, DistVST::DIST_NORM>())>();
        
        // Outer loop: rows
        for (uint16_t i = 0; i < (uint16_t)(validRows); ++i) {
            
            // Inner loop: SIMD repeats over columns
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; ++j) {
                // Load mask bits for this repeat
                uint32_t maskOffset = (i * validCols + j * ElementsPerRepeat) / 8;
                vlds(vmask, maskPtr, maskOffset, NORM);
                
                // Convert mask bits to MaskReg predicate
                preg = CreatePredicateFromBits<T>(vmask, j * ElementsPerRepeat % 8);
                
                // Load data
                vlds(vreg0, src0Ptr, i * Src0RowStride + j * ElementsPerRepeat, NORM);
                vlds(vreg1, src1Ptr, i * Src1RowStride + j * ElementsPerRepeat, NORM);
                
                // Compute with mask predicate
                Op::BinInstr(vreg2, vreg0, vreg1, preg);
                
                // Store with mask predicate
                vsts(vreg2, dstPtr, i * DstRowStride + j * ElementsPerRepeat, distValue, preg);
            }
        }
    }
}

// V2: Row reduce with uncompressed mask
template <typename ReduceOp, typename TileDataOut, typename TileDataIn, 
          unsigned elementsPerRepeat>
PTO_INTERNAL void TRowReduce_Uncompressed(
    __ubuf__ typename TileDataOut::DType *dstPtr,
    __ubuf__ typename TileDataIn::DType *srcPtr,
    __ubuf__ uint8_t *maskPtr,
    uint32_t rows, uint32_t cols) {
    
    using T = typename TileDataIn::DType;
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
            
            // Inner loop: SIMD repeats over columns (with mask check)
            for (uint16_t j = 0; j < (uint16_t)repeatTimes; j++) {
                // Load mask bits for this repeat
                uint32_t maskOffset = (i * cols + j * elementsPerRepeat) / 8;
                vlds(vmask, maskPtr, maskOffset, NORM);
                preg = CreatePredicateFromBits<T>(vmask, j * elementsPerRepeat % 8);
                
                // Load data and reduce
                vlds(vreg0, srcPtr, i * TileDataIn::RowStride + j * elementsPerRepeat, NORM);
                ReduceOp::Reduce(vreg1, vreg0, preg);  // vcadd with mask
                ReduceOp::Accumulate(vregdst, vregdst, vreg1, pregdst);
            }
            vsts(vregdst, dstPtr, i * TileDataOut::RowStride, distValue, pregdst);
        }
    }
}
```

### Version 3: Compressed 5-Level Loop (ND Valid Shape)

**Key change:** Extend outer loop to 5 levels from compressed dims; SIMD inner loop processes d0.

```cpp
// V3: Binary op with compressed 5-level loop
template <typename Op, typename T, unsigned ElementsPerRepeat, unsigned BlockSizeElem>
PTO_INTERNAL void TBinOps_5D_Compressed(
    __ubuf__ T *dstPtr, __ubuf__ T *src0Ptr, __ubuf__ T *src1Ptr,
    const PredCompressed4D& pred,
    unsigned tileRows, unsigned tileCols) {
    
    // Elements per SIMD repeat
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
    __ubuf__ T *dstPtr,
    __ubuf__ T *srcPtr,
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
                    
                    // M index in source tile
                    uint32_t m_idx = out_idx;  // Same for collapse [[0..k], [k+1..n]]
                    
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
    __ubuf__ T *dstPtr,
    __ubuf__ T *srcPtr,
    __ubuf__ T *biasPtr,  // Bias indexed by outer dims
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

| Condition | Version | Why |
|-----------|---------|-----|
| Full tile, no mask | V1 | Fastest, existing code |
| Sparse/irregular mask | V2 | General per-element predicate |
| ND valid_shape (rectangular) | V3 | Efficient, loop bounds = valid bounds |

---

## Use Cases

### Elementwise Operations

#### Collapse Patterns

| Collapse | Use Case |
|----------|----------|
| `[[0], [1,2,3]]` | Elementwise, reduce over dims 1-3 |
| `[[0,1,2], [3]]` | Reduce over dim3 only |

> **Note:** Elementwise can always use `[[0], [1..n]]` — no need for balanced split.

### Reduce Operations

#### Key Constraint: No Reduce at Concat Boundary

Reduce can only operate on:
- **Last dim of N group** (innermost of collapsed N)
- **First dim of M group** (outermost of collapsed M)

### Broadcast Operations

#### Key Constraint: No Broadcast at Concat Boundary

Broadcast can only:
- **Expand innermost dim of N** (replicate along N)
- **Expand outermost dim of M** (replicate along M)

---

## Utility Functions

### Mask Combine Operations

Using existing TAND/TOR/TNOT on `vecTile`:

```cpp
// AND: dst = a & b
template <int M, int N>
void pred_and(PredTensor1D<M,N>& dst,
              const PredTensor1D<M,N>& a,
              const PredTensor1D<M,N>& b) {
    TAND(dst.vecTile, a.vecTile, b.vecTile);  // Existing op!
}

// OR: dst = a | b
template <int M, int N>
void pred_or(PredTensor1D<M,N>& dst,
             const PredTensor1D<M,N>& a,
             const PredTensor1D<M,N>& b) {
    TOR(dst.vecTile, a.vecTile, b.vecTile);  // Existing op!
}
```

### Reduce Mask to Scalar

```cpp
// Any bit set?
template <int M, int N>
bool pred_any(const PredTensor1D<M, N>& mask) {
    uint8_t result = TREDUCE_OR(mask.vecTile);
    return result != 0;
}
```

---

## Summary

### Template Versions

| Version | Outer Loop | Inner Loop | Mask |
|---------|------------|------------|------|
| **V1** | 2-level (rows, repeats) | SIMD `vlds/vadd/vsts` | None (tail preg only) |
| **V2** | 2-level (rows, repeats) | SIMD + mask bit load | `PredTensor1D` bits |
| **V3** | 5-level (d3,d2,d1,repeats) | SIMD over d0 | `PredCompressed4D` bounds |

### Key Design Points

1. **`PredTensor1D` has `vecTile` member** — no new TLOAD/TSTORE API
2. **V2:** Load mask bits → convert to `MaskReg` → apply in SIMD inner loop
3. **V3:** 5-level outer loops from compressed dims; SIMD reduces/broadcasts over d0
4. **Only new op:** `gen_valid_mask` (expand bounds → bits)

---

## Appendix: Dynamic Control Flow

### A.1 Early Exit Pattern

```cpp
PredTensor1D<M, N> mask;
TLOAD(mask.vecTile, mask_ptr);

uint8_t any_valid = TREDUCE_OR(mask.vecTile);
if (any_valid == 0) {
    return;  // Early exit
}
```

---

## References

- → [PTO-IR Lowering](pto-ir-mdpt-lowering.md)
- → [A5 TBinOp.hpp](../../../include/pto/npu/a5/TBinOp.hpp)
- → [A5 TRowSum.hpp](../../../include/pto/npu/a5/TRowSum.hpp)
