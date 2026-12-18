# AscendC MicroAPI Analysis

> Analysis of the CANN MicroAPI layer (documented from CANN 9.0.0-alpha.1)
> Source: `/usr/local/Ascend/cann-<version>/compiler/asc/include/micro_api/`

## Architecture

```
User Code
    ↓
AscendC::MicroAPI namespace (arch-agnostic interface)
    ↓
Arch-specific impl (dav_l210, dav_l300, dav_l310, dav_l311, dav_c310, dav_m510)
    ↓
Intrinsics (vadd, vsub, vmul, vld, vst, etc.)
```

The MicroAPI provides a thin abstraction over vector intrinsics, allowing the same code to compile for different NPU architectures (Ascend 310, 910, etc.) via `#if __NPU_ARCH__` dispatch.

## Core Abstractions

| Concept | Type | Purpose |
|---------|------|---------|
| `RegTensor<T, RegTrait>` | Register container | Holds 1-2 vector registers, typed by element type |
| `MaskReg` (`vector_bool`) | Predicate register | Lane-wise enable/disable, like SVE predicates |
| `AddrReg` (`vector_address`) | Address descriptor | Multi-stride addressing (up to 4 index/stride pairs) |
| `UnalignRegForLoad/Store` (`vector_align`) | Alignment state | For unaligned access pipelining |

### RegTensor

```cpp
template <typename T, const RegTrait& regTrait = RegTraitNumOne>
struct RegTensor {
    using ActualT = T;
    static constexpr int REG_NUM = trait.REG_NUM;  // 1 or 2
    using RegType = typename TypeGet<T>::T;
    RegType reg[trait.REG_NUM];
};
```

The `RegTrait` allows operations on 1 or 2 registers at once (for dual-register ops).

## What User Provides vs What's Inferred

| User Provides Explicitly | Compiler/API Infers |
|--------------------------|---------------------|
| Element type `<T>` | Vector width (from arch) |
| `MaskReg` predicate | Active lane handling |
| `MaskMergeMode` (ZEROING/MERGING) | Instruction variant selection |
| `LoadDist`/`StoreDist` distribution pattern | Memory coalescing |
| `PostLiteral` (pointer update mode) | Address increment encoding |
| Precision/rounding modes | - |
| Memory space (`__ubuf__`) | Buffer tier (UB implied) |

## API Categories

### 1. Mask Management (`kernel_micro_maskreg_intf.h`)

```cpp
// Create masks with patterns
MaskReg CreateMask<T, MaskPattern>();        // ALL, VL1, VL2... VL128, H, Q
MaskReg UpdateMask<T>(uint32_t& scalarValue);

// Mask operations
Not/And/Or/Xor/Select(dst, src0, src1, mask);
MaskInterleave/MaskDeInterleave(...);
Pack/UnPack<HighLowPart>(...);
MaskSlide(dstMask, srcMask0, srcMask1, slideAmount);  // L2xx/L3xx
```

**MaskPattern values:** ALL, VL1, VL2, VL3, VL4, VL8, VL16, VL32, VL64, VL128, M3, M4, H, Q, ALLF

### 2. Address Register (`kernel_micro_addrreg_intf.h`)

```cpp
// Multi-stride addressing for gather/scatter
AddrReg CreateAddrReg<T>(index0, stride0);
AddrReg CreateAddrReg<T>(idx0, s0, idx1, s1);
AddrReg CreateAddrReg<T>(idx0, s0, idx1, s1, idx2, s2);
AddrReg CreateAddrReg<T>(idx0, s0, idx1, s1, idx2, s2, idx3, s3);
```

Supports up to 4 index/stride pairs for complex memory access patterns.

### 3. Data Movement (`kernel_micro_datacopy_intf.h`)

**Aligned loads/stores:**
```cpp
LoadAlign<T, LoadDist>(dstReg, srcAddr);
LoadAlign<T, PostLiteral, LoadDist>(dstReg, srcAddr, stride);
LoadAlign<T, LoadDist>(dstReg, srcAddr, AddrReg offset);

StoreAlign<T, StoreDist>(dstAddr, srcReg, mask);
StoreAlign<T, PostLiteral, StoreDist>(dstAddr, srcReg, stride, mask);

// Dual register variants
LoadAlign<T, LoadDist>(dstReg0, dstReg1, srcAddr);
StoreAlign<T, StoreDist>(dstAddr, srcReg0, srcReg1, mask);
```

**Unaligned access (two-phase for pipelining):**
```cpp
LoadUnAlignPre(ureg, srcAddr);              // Prime the pipeline
LoadUnAlign(dstReg, ureg, srcAddr);         // Actual load
LoadUnAlign<T, PostLiteral>(dstReg, ureg, srcAddr, stride);

StoreUnAlign<T, PostLiteral>(dstAddr, srcReg, ureg, stride);
StoreUnAlignPost<T, PostLiteral>(dstAddr, ureg, stride);
```

**Gather/Scatter:**
```cpp
Gather<T0, T1>(dstReg, baseAddr, indexReg, mask);
GatherB(dstReg, baseAddr, index, mask);     // Byte-indexed
Scatter(baseAddr, srcReg, index, mask);
```

**Block copies:**
```cpp
LoadAlign<T, DataCopyMode::DATA_BLOCK_COPY>(dstReg, srcAddr, blockStride, mask);
StoreAlign<T, DataCopyMode::DATA_BLOCK_COPY>(dstAddr, srcReg, blockStride, mask);
```

**Mask load/store:**
```cpp
LoadAlign<T, MaskDist>(mask, srcAddr);
StoreAlign<T, MaskDist>(dstAddr, mask);
```

### 4. Binary Vector Ops (`kernel_micro_vec_binary_intf.h`)

```cpp
// Basic arithmetic
Add<T, MaskMergeMode>(dst, src0, src1, mask);
Sub<T, MaskMergeMode>(dst, src0, src1, mask);
Mul<T, MaskMergeMode>(dst, src0, src1, mask);
Div<T, mode>(dst, src0, src1, mask);        // mode can be MaskMergeMode or DivSpecificMode*
Max<T, MaskMergeMode>(dst, src0, src1, mask);
Min<T, MaskMergeMode>(dst, src0, src1, mask);

// Bitwise
And/Or/Xor<T, MaskMergeMode>(dst, src0, src1, mask);
ShiftLeft<T, ShiftT, MaskMergeMode>(dst, src0, src1, mask);
ShiftRight<T, ShiftT, MaskMergeMode>(dst, src0, src1, mask);

// Fused/special
MulAddDst<T, mode>(dst, src0, src1, mask);  // dst = dst + src0 * src1
Mull<T>(dst0, dst1, src0, src1, mask);      // Widening multiply
Prelu<T, mode>(dst, src0, src1, mask);

// With carry (for extended precision)
Add(carry, dst, src0, src1, mask);          // carry = overflow mask
Sub(carry, dst, src0, src1, mask);
AddC(carry, dst, src0, src1, carrySrc, mask);  // Add with carry in
SubC(carry, dst, src0, src1, carrySrc, mask);

// L2xx/L3xx only
SaturationAdd<T, mode>(dst, src0, src1, mask);
SaturationSub<T, mode>(dst, src0, src1, mask);
Slide<T>(dst, src0, src1, slideAmount);     // Cross-register slide
Add3<T, mode>(dst, src0, src1, mask);       // 3-operand add (dst = dst + src0 + src1)
Mean<T, RoundControl>(dst, src0, src1, mask);
Mod<T>(dst, src0, src1, mask);
Round<T, IndexT, mode>(dst, src0, src1, mask);
```

### 5. Binary Scalar Ops (`kernel_micro_vec_binary_scalar_intf.h`)

```cpp
Adds<T, mode>(dst, src, scalarValue, mask);  // vector + scalar
Subs<T, mode>(dst, src, scalarValue, mask);
Muls<T, mode>(dst, src, scalarValue, mask);
Maxs<T, mode>(dst, src, scalarValue, mask);
Mins<T, mode>(dst, src, scalarValue, mask);
Ands/Ors/Xors<T, mode>(dst, src, scalarValue, mask);
```

### 6. Unary Vector Ops (`kernel_micro_vec_unary_intf.h`)

```cpp
// Basic
Abs<T, MaskMergeMode>(dst, src, mask);
Abs<DstT, SrcT, mode>(dst, src, mask);      // With type conversion
Relu<T, mode>(dst, src, mask);
Neg<T, mode>(dst, src, mask);
Not<T, mode>(dst, src, mask);

// Transcendental (mode can be MaskMergeMode or *SpecificMode)
Exp<T, mode>(dst, src, mask);
Sqrt<T, mode>(dst, src, mask);
Ln<T, mode>(dst, src, mask);
Log<T, mode>(dst, src, mask);
Log2<T, mode>(dst, src, mask);
Log10<T, mode>(dst, src, mask);

// L2xx/L3xx only
Rec<T, mode>(dst, src, mask);               // Reciprocal
Rsqrt<T, mode>(dst, src, mask);             // Reciprocal square root
CountBit<T, SrcT, mode>(dst, src, mask);    // Population count
CountLeadingSignBits<T, mode>(dst, src, mask);
```

### 7. Ternary Scalar Ops (`kernel_micro_vec_ternary_scalar_intf.h`)

```cpp
// Fused multiply-add with scalar
Madds<T, mode>(dst, src0, src1, scalarValue, mask);  // dst = src0 * src1 + scalar
Msubs<T, mode>(dst, src0, src1, scalarValue, mask);  // dst = src0 * src1 - scalar
```

### 8. Reduce Ops (`kernel_micro_vec_reduce_intf.h`)

```cpp
// Full vector reduction
Reduce<ReduceType::SUM, DstT, SrcT, MaskMergeMode>(dstReg, srcReg, mask);
Reduce<ReduceType::MAX, ...>(...);
Reduce<ReduceType::MIN, ...>(...);

// Data block reduction
ReduceDataBlock<ReduceType::SUM, T, mode>(dst, src, mask);

// Pairwise reduction
PairReduceElem<PairReduce::SUM, T, mode>(dst, src, mask);
```

### 9. Type Conversion (`kernel_micro_vec_vconv_intf.h`)

```cpp
// General cast
Cast<DstT, SrcT, CastTrait>(dstReg, srcReg, mask);

// Truncation with rounding control
Truncate<T, RoundMode, MaskMergeMode>(dst, src, mask);
```

**CastTrait struct:**
```cpp
struct CastTrait {
    RegLayout layoutMode;     // ZERO, ONE, TWO, THREE
    SatMode satMode;          // NO_SAT, SAT
    MaskMergeMode mrgMode;    // ZEROING, MERGING
    RoundMode roundMode;      // CAST_NONE, CAST_ROUND, CAST_FLOOR, CAST_CEIL, CAST_TRUNC
};
```

### 10. Fused Ops (`kernel_micro_vec_fused_intf.h`)

```cpp
MulsCast<DstT, SrcT, ScalarT, RegLayout>(dst, src, scalar, mask);  // Cast(src * scalar)
AbsSub<T, mode>(dst, src0, src1, mask);     // dst = |src0 - src1|
ExpSub<T, U, layout, mode>(dst, src0, src1, mask);  // dst = exp(src0 - src1)
MulDstAdd<T, mode>(dst, src0, src1, mask);  // dst = dst + src0 * src1
```

### 11. Gather/Compress (`kernel_micro_gather_mask_intf.h`)

```cpp
// Compress active lanes (like AVX-512 VPCOMPRESSD)
Squeeze<T, GatherMaskMode>(dstReg, srcReg, mask);

// Expand (opposite of squeeze)
Unsqueeze<T>(dstReg, mask);

// Permute by index
Gather<DstT, SrcT>(dstReg, srcReg, indexReg);

// Special purpose register access (L3xx only)
int64_t GetSpr<SpecialPurposeReg::AR>();
ClearSpr<SpecialPurposeReg::AR>();
```

### 12. Other Ops

**Duplicate (`kernel_micro_vec_duplicate_intf.h`):**
```cpp
Duplicate<T>(dstReg, scalarValue, mask);    // Broadcast scalar to vector
```

**Compare/Select (`kernel_micro_vec_cmpsel_intf.h`):**
```cpp
Compare<T, CompareMode>(dstMask, src0, src1, mask);
Select<T, mode>(dst, src0, src1, selectMask, mask);
```

**Arange (`kernel_micro_vec_arange_intf.h`):**
```cpp
Arange<T, IndexOrder>(dstReg, start, step, mask);  // Generate sequence
```

**Pack (`kernel_micro_pack_intf.h`):**
```cpp
Pack<T, HighLowPart>(dst, src0, src1, mask);
```

**Histograms (`kernel_micro_histograms_intf.h`):**
```cpp
Histograms<T, HistogramsBinType, HistogramsType>(dst, src, mask);
```

## Compile-Time Enum Controls

| Enum | Values | Purpose |
|------|--------|---------|
| `MaskMergeMode` | ZEROING, MERGING | Inactive lane behavior |
| `MaskPattern` | ALL, VL1..VL128, H, Q, M3, M4, ALLF | Predefined mask patterns |
| `LoadDist` | DIST_NORM, BRC_B8/16/32, US_B8/16, DS_B8/16, INTLV, UNPACK, BLK... | Load distribution |
| `StoreDist` | DIST_NORM_B8/16/32, PACK_B16/32/64, INTLV_B8/16/32, FIRST_ELEMENT... | Store distribution |
| `MaskDist` | DIST_NORM, DIST_US, DIST_DS, DIST_PACK | Mask load/store distribution |
| `PostLiteral` | POST_MODE_NORMAL, POST_MODE_UPDATE | Auto-increment pointer |
| `RoundMode` | CAST_NONE, ROUND, FLOOR, CEIL, TRUNC | Rounding for casts |
| `ReduceType` | SUM, MAX, MIN | Reduction operation |
| `PairReduce` | SUM | Pairwise reduction |
| `SatMode` | NO_SAT, SAT | Saturation arithmetic |
| `RegLayout` | ZERO, ONE, TWO, THREE | Register layout for casts |
| `HighLowPart` | LOWEST, HIGHEST | Which half for pack/unpack |
| `IndexOrder` | INCREASE_ORDER, DECREASE_ORDER | For arange |
| `GatherMaskMode` | NO_STORE_REG, STORE_REG | For squeeze ops |
| `DataCopyMode` | DATA_BLOCK_COPY | Block copy mode |
| `MemType` | VEC_STORE, VEC_LOAD, SCALAR_STORE, SCALAR_LOAD, VEC_ALL, SCALAR_ALL | Memory barrier |

### Precision Control Enums

| Enum | Values |
|------|--------|
| `ExpAlgo` | INTRINSIC, PRECISION_1ULP_FTZ_TRUE, PRECISION_1ULP_FTZ_FALSE |
| `LnAlgo` | INTRINSIC, PRECISION_1ULP_FTZ_TRUE, PRECISION_1ULP_FTZ_FALSE |
| `DivAlgo` | INTRINSIC, DIFF_COMPENSATION, PRECISION_0ULP/1ULP_FTZ_TRUE/FALSE |
| `SqrtAlgo` | INTRINSIC, FAST_INVERSE, PRECISION_0ULP/1ULP_FTZ_TRUE/FALSE |
| `RsqrtAlgo` | INTRINSIC, FAST_INVERSE, PRECISION_0ULP/1ULP_FTZ_TRUE/FALSE |
| `ReciprocalAlgo` | INTRINSIC, PRECISION_1ULP_FTZ_TRUE, PRECISION_1ULP_FTZ_FALSE |

## Memory Barriers

```cpp
LocalMemBar<MemType::VEC_STORE, MemType::VEC_LOAD>();
```

Synchronization between memory operations.

## Supported Architectures

The implementation dispatches based on `__NPU_ARCH__`:

| Arch ID | Codename | Notes |
|---------|----------|-------|
| 2103 | dav_l210 | Extended ops (saturation, slide, etc.) |
| 3003 | dav_l300 | Extended ops |
| 3101 | dav_c310 | Base implementation |
| 3103 | dav_l310 | Extended ops |
| 3113 | dav_l311 | Extended ops |
| 5102 | dav_m510 | |

## Key Design Observations

### 1. Register-Centric, Not Tile-Centric
User works with `RegTensor<T>` directly. There's no tile descriptor like PTO's `TileDType`. The abstraction is at the single-instruction level.

### 2. Predication is First-Class
Every compute operation takes `MaskReg&` as the last parameter, similar to ARM SVE. This enables:
- Tail handling without branches
- Conditional operations
- Gather/scatter patterns

### 3. Distribution Modes are Explicit
User chooses `LoadDist`/`StoreDist` to control memory access patterns:
- Broadcasting (BRC_B8/16/32)
- Up/down sampling (US/DS)
- Interleaving (INTLV)
- Packing/unpacking

### 4. Address Descriptors for Strided Access
`AddrReg` encapsulates complex addressing with up to 4 index/stride pairs, useful for:
- Multi-dimensional array access
- Gather with strided indices

### 5. Arch-Specific Dispatch
Same API surface, different intrinsics per chip via `#if __NPU_ARCH__`.

### 6. No Loop/Pipeline Abstractions
MicroAPI is single-instruction level. Software pipelining, loop unrolling, and multi-buffering must be handled by higher layers.

### 7. UB-Only Memory Space
Everything assumes `__ubuf__` (Unified Buffer). L1/L0 memory tier movement is not in this layer — that's handled by the basic_api DataCopy functions.

## Comparison with Other Low-Level APIs

| Aspect | AscendC MicroAPI | ARM SVE ACLE | NVIDIA PTX | Triton |
|--------|------------------|--------------|------------|--------|
| Abstraction | Register | Register | Register | Block/Tile |
| Predication | MaskReg (every op) | svbool_t (every op) | @pred prefix | mask= param |
| Vector Width | Arch-defined | VLA (runtime) | Fixed | Block dims |
| Memory | Explicit dist modes | VLA addressing | Explicit spaces | Auto-coalesce |
| Loop Control | None (single instr) | svwhilelt | None | tl.range hints |
| Pipeline | None | None | None | num_stages |

## What's Missing for A5 Lower-Layer Design

Based on this analysis, potential gaps for A5:

1. **Tile Descriptors** — No equivalent to PTO's TileDType shape/memory-tier binding
2. **Loop Scheduling Hints** — No `num_stages`, `unroll_factor` like Triton
3. **Memory Tier Control** — No explicit UB↔L1↔L0 movement APIs (handled elsewhere)
4. **Software Pipeline Primitives** — Would need a layer above MicroAPI
5. **Cube/MTE Ops** — MicroAPI is Vector Unit focused; matrix ops in `adv_api/matmul`

## File Structure

```
micro_api/
├── kernel_micro_intf.h                    # Main include (aggregates all)
├── kernel_micro_common_intf.h             # Core types (RegTensor, MaskReg, AddrReg)
├── kernel_micro_utils.h                   # Enums and config structs
├── kernel_micro_maskreg_intf.h            # Mask operations
├── kernel_micro_addrreg_intf.h            # Address register creation
├── kernel_micro_datacopy_intf.h           # Load/Store operations
├── kernel_micro_copy_intf.h               # Simple copy ops
├── kernel_micro_vec_binary_intf.h         # Binary vector ops
├── kernel_micro_vec_binary_scalar_intf.h  # Vector-scalar ops
├── kernel_micro_vec_unary_intf.h          # Unary vector ops
├── kernel_micro_vec_ternary_scalar_intf.h # Ternary with scalar
├── kernel_micro_vec_reduce_intf.h         # Reductions
├── kernel_micro_vec_vconv_intf.h          # Type conversions
├── kernel_micro_vec_fused_intf.h          # Fused ops
├── kernel_micro_vec_cmpsel_intf.h         # Compare/select
├── kernel_micro_vec_duplicate_intf.h      # Broadcast
├── kernel_micro_vec_arange_intf.h         # Sequence generation
├── kernel_micro_gather_mask_intf.h        # Squeeze/unsqueeze/gather
├── kernel_micro_pack_intf.h               # Pack operations
└── kernel_micro_histograms_intf.h         # Histogram ops
```
