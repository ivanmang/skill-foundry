# VPTO Use Cases — Draft for Review

Updated: 2026-03-23

> This document provides concrete VPTO ISA use case examples for user-facing
> programming, based on real implementations found in the pto-isa tile-op library
> (`~/pto-isa/include/pto/npu/a5/`) and AscendC basic API (`dav_c310/`).
> Each example shows the ISA-level decomposition using VPTO ops.

---

## 1. Compare + Select (`vcmp` / `vsel`)

### 1.1 ReLU — Element-wise Clamp at Zero

**What:** `dst[i] = max(src[i], 0)` — the most common activation function.

**ISA pattern:**
```
vcmps_lt(preg, src, 0.0, preg_all)    // preg[i] = (src[i] < 0)
vsel(dst, zero_reg, src, preg)         // dst[i] = preg[i] ? 0 : src[i]
```

**VPTO pseudo-code (f16):**
```
%zero   = pto.vdup  0.0 : !pto.vreg<128xf16>
%preg_a = pto.pset  PAT_ALL, b16 : !pto.mask
%preg   = pto.vcmps %src, 0.0, LT, %preg_a : !pto.mask
%dst    = pto.vsel  %zero, %src, %preg : !pto.vreg<128xf16>
```

**Source ref:** `TTri.hpp` — uses `vcmps_lt` + `vsel` for triangular mask generation
(same pattern: compare → select between two register values).

**AscendC ref:** Unary Rsqrt (`kernel_operator_vec_unary_impl.h`) uses
`CompareScalar` + `Select` to handle the x=0 special case.

---

### 1.2 Clamp — Clamping Values to a Range

**What:** `dst[i] = clamp(src[i], lo, hi) = min(max(src[i], lo), hi)`

**ISA pattern:**
```
vcmps_lt(preg_lo, src, lo, preg_all)   // preg_lo[i] = (src[i] < lo)
vsel(tmp, lo_reg, src, preg_lo)        // tmp[i] = (src[i] < lo) ? lo : src[i]
vcmps_gt(preg_hi, tmp, hi, preg_all)   // preg_hi[i] = (tmp[i] > hi)
vsel(dst, hi_reg, tmp, preg_hi)        // dst[i] = (tmp[i] > hi) ? hi : tmp[i]
```

**VPTO pseudo-code (f32):**
```
%lo_reg = pto.vdup  -6.0 : !pto.vreg<64xf32>
%hi_reg = pto.vdup   6.0 : !pto.vreg<64xf32>
%p_all  = pto.pset  PAT_ALL, b32 : !pto.mask
%p_lo   = pto.vcmps %src, -6.0, LT, %p_all : !pto.mask
%tmp    = pto.vsel  %lo_reg, %src, %p_lo : !pto.vreg<64xf32>
%p_hi   = pto.vcmps %tmp,  6.0, GT, %p_all : !pto.mask
%dst    = pto.vsel  %hi_reg, %tmp, %p_hi : !pto.vreg<64xf32>
```

**Use in practice:** HardSwish activation uses `clamp(x+3, 0, 6)`.

---

### 1.3 Rsqrt — Reciprocal Square Root with Zero Guard

**What:** `dst[i] = (src[i] == 0) ? 0 : 1/sqrt(src[i])`

**ISA pattern (AscendC software sequence):**
```
vcmps_eq(preg, src, 0.0, preg_all)   // preg[i] = (src[i] == 0)
vsqrt(tmp, src, preg_all)            // tmp = sqrt(src)
vdiv(dst, one_reg, tmp, preg_all)    // dst = 1.0 / sqrt(src)
vsel(dst, zero_reg, dst, preg)       // if src==0 → 0, else 1/sqrt
```

**VPTO pseudo-code (f32):**
```
%one    = pto.vdup  1.0 : !pto.vreg<64xf32>
%zero   = pto.vdup  0.0 : !pto.vreg<64xf32>
%p_all  = pto.pset  PAT_ALL, b32 : !pto.mask
%p_zero = pto.vcmps %src, 0.0, EQ, %p_all : !pto.mask
%tmp    = pto.vsqrt %src, %p_all : !pto.vreg<64xf32>
%inv    = pto.vdiv  %one, %tmp, %p_all : !pto.vreg<64xf32>
%dst    = pto.vsel  %zero, %inv, %p_zero : !pto.vreg<64xf32>
```

**Source ref:** AscendC `kernel_operator_vec_unary_impl.h` —
`VecUnaryLevel2ImplFloat` for Rsqrt uses exactly this Compare→Sqrt→Div→Select.

---

### 1.4 Tile-level Compare — `TCmp` with Predicate Store

**What:** Element-wise compare over a tile, producing a packed bit-mask in UB.

**ISA pattern for b16 types (from `TCmp.hpp`):**
```
loop i in repeatTimes:
    preg0 = plt_b16(sreg, POST_UPDATE)   // variable-length predicate
    vlds(vreg0, src0, offset, NORM)
    vlds(vreg1, src1, offset, NORM)
    vcmp_lt(preg1, vreg0, vreg1, preg0)  // compare under predicate
    psts(preg1, dstPtr, ..., PK)         // store predicate as packed bits
```

**ISA pattern for b32 types:** Same but pairs two repeats and uses
`pdintlv_b8` to interleave two half-width predicate results before `psts`.

**Key insight:** The 32-bit compare produces a half-width predicate (64 bits
for 64 elements). Two consecutive repeats are interleaved via `pdintlv_b8`
then packed-stored in one `psts`.

---

### 1.5 Tile-level Select — `TSel` with Predicate Load

**What:** Ternary select: `dst[i] = mask[i] ? src0[i] : src1[i]` where the
mask is stored in UB as packed bits (output of `TCmp`).

**ISA pattern for b32 (from `TSel.hpp`):**
```
loop (row, repeat_pair):
    vlds(vreg0, src0, offset0, NORM)
    vlds(vreg1, src1, offset0, NORM)
    plds(tmpMask0, maskPtr, ..., US)       // load packed predicate
    pintlv_b16(selMask0, selMask1,         // unpack for 2 repeats
               tmpMask0, tmpMask1)
    vsel(dreg0, vreg0, vreg1, selMask0)    // select repeat 0
    preg = CreatePredicate<T>(count)       // tail predicate
    vsts(dreg0, dstPtr, offset0, NORM, preg)
    // ... repeat 1 uses selMask1 ...
```

**ISA pattern for b16/b8 (simpler):**
```
plds(maskreg, maskPtr, ..., US)    // load predicate from UB
vsel(vreg2, vreg0, vreg1, maskreg)
vsts(vreg2, dstPtr, ..., NORM, preg)
```

**Key insight for b32:** The predicate is packed at b16 density in memory.
When loading for b32 `vsel`, you need to unpack:
- Load 1× packed predicate via `plds(..., US)`
- Split into two via `pintlv_b16(even, odd, packed, allMask)`
- Use each half for one b32 repeat

For odd-count tails, use `punpack(mask, mask, LOWER)` instead.

---

### 1.6 Triangular Mask — `TTri` for Causal Attention

**What:** Generate an upper/lower triangular matrix of 0s and 1s.

**ISA pattern (from `TTri.hpp`):**
```
vbr(v_ones, 1)                            // broadcast 1
vbr(v_zeros, 0)                           // broadcast 0
for each row i:
    for each column repeat j:
        preg_st = CreatePredicate<T>(remaining)
        vci(vreg_idx, j * elementsPerRepeat)   // column index vector
        vcmps_lt(preg_cmp, vreg_idx, threshold, preg_st)
        vsel(vreg_out, v_ones, v_zeros, preg_cmp)  // (or v_zeros, v_ones for upper)
        vsts(vreg_out, dstPtr, offset, NORM, preg_st)
```

**VPTO pseudo-code:**
```
%ones  = pto.vdup 1.0 : !pto.vreg<64xf32>
%zeros = pto.vdup 0.0 : !pto.vreg<64xf32>
%idx   = pto.vci  0   : !pto.vreg<64xs32>   // [0,1,2,...,63]
%p_all = pto.pset PAT_ALL, b32 : !pto.mask
// for row i with threshold = i+diagonal+1:
%p_cmp = pto.vcmps %idx, %threshold, LT, %p_all : !pto.mask
%row   = pto.vsel  %ones, %zeros, %p_cmp : !pto.vreg<64xf32>
```

**Use in practice:** Causal (autoregressive) attention masking in transformers.

---

## 2. Transpose (`vtranspose` / `vnchwconv`)

### 2.1 NCHW ↔ NHWC Layout Conversion — `scatter_vnchwconv`

**What:** Transpose a 16×N or N×16 block between channel-first and
channel-last memory layouts.

**ISA intrinsics (from `kernel_operator_vec_transpose_impl.h`):**
```
// Set up 16 source and 16 destination addresses in VA registers
set_va_reg_sb(VA0, dstList);    // dst addresses [0..7]
set_va_reg_sb(VA1, dstList+8);  // dst addresses [8..15]
set_va_reg_sb(VA2, srcList);    // src addresses [0..7]
set_va_reg_sb(VA3, srcList+8);  // src addresses [8..15]

// Execute the hardware transpose
scatter_vnchwconv_b16(VA0, VA2, repeatTimes, dstRepStride, srcRepStride);
// or scatter_vnchwconv_b32 for 32-bit types
// or scatter_vnchwconv_b8 for 8-bit types (with highHalf flags)
```

**How it works:**
- Input: 16 source buffers of N elements each (e.g., 16 channels × H*W pixels)
- Output: 16 destination buffers, transposed
- The hardware reads column-wise from src and writes row-wise to dst
  (or vice versa depending on stride configuration)

**For b32 types:** 16 addresses are paired (8×2), so dstList uses interleaved
addressing:
```c++
for (int m = 0; m < 16; m += 2) {
    dstList[m]   = &dst[8 * (m/2)];
    dstList[m+1] = &dst[8 * (m/2) + blockSize];
}
```

**For b8 types:** Requires 4 passes with `dstHighHalf`/`srcHighHalf` flags:
```
(dst=lo, src=lo) → (dst=hi, src=lo) → (dst=lo, src=hi) → (dst=hi, src=hi)
```

**VPTO pseudo-code (f16, 16×N transpose):**
```
%va_dst = pto.vaddr_set [%d0, %d1, ..., %d15] : !pto.addr_list
%va_src = pto.vaddr_set [%s0, %s1, ..., %s15] : !pto.addr_list
pto.vnchwconv %va_dst, %va_src, %repeat, %dst_stride, %src_stride, b16
```

**Source ref:** AscendC `TransDataTo5HDImpl` — all dtype dispatches through
`scatter_vnchwconv_bN`, with `PipeBarrier<PIPE_V>()` between stages.

---

### 2.2 In-Register Transpose — `vtranspose`

**What:** Transpose within a single 256B register (8 DataBlocks of 32B).

**ISA intrinsic:**
```
bisheng::cce::vtranspose(dst_reg, src_reg);
```

**Use case:** Transposing a small 8×8 (f32) or 16×16 (f16) sub-matrix
within a register for matmul micro-kernels.

**Note:** `vtranspose` operates on the register file directly. The mapping
between logical matrix dimensions and DataBlocks depends on element width:
- f32: 8 elements per DataBlock → effectively an 8×8 transpose
- f16: 16 elements per DataBlock → effectively a 16×16 transpose

---

### 2.3 Confusion Transpose — Gather-Based General Permutation

**What:** Arbitrary dimension permutations (e.g., [0,2,1,3]) that don't
align with the NCHW↔NHWC fast path.

**ISA pattern (from `confusion_transpose_c310_impl.h`):**
```
// Build index vector for gather
vci(idx_reg, 0)                    // [0,1,2,...,N-1]
vmuls(idx_reg, idx_reg, stride)    // scale by source stride
vadds(idx_reg, idx_reg, offset)    // add row offset
// Execute gather-based transpose
DataCopyGather(dst, src, idx_reg, ...)
```

**Key insight:** General transposes decompose to scatter/gather with computed
index vectors. The index generation uses `vci` (create index) + scalar
arithmetic (`vmuls`/`vadds`/`vdiv`).

---

## 3. Predicate Construction (`pset` / `plt`)

### 3.1 Full Mask — `pset(PAT_ALL)`

**What:** Create a predicate where all lanes are active. Most basic and most
commonly used predicate.

**ISA:**
```
preg = pset_b32(PAT_ALL)    // all 64 bits set for b32
preg = pset_b16(PAT_ALL)    // all 128 bits set for b16
preg = pset_b8(PAT_ALL)     // all 256 bits set for b8
```

**Where used:** Nearly everywhere. Examples from pto-isa lib:
- `TCvt.hpp:347` — `pset_b8(PAT_ALL)` for zeroing via `vdup`
- `TFillPad.hpp:24-28` — `pset_bN(dist)` to fill padding lanes
- `TSels.hpp:35` — `pset_b8(PAT_ALL/PAT_ALLF)` for conditional select
- `TRowExpandBinOp.hpp:37` — `pset_b8(PAT_ALL)` for broadcast expand

**VPTO pseudo-code:**
```
%p_all = pto.pset PAT_ALL, b16 : !pto.mask
```

---

### 3.2 Variable-Length Predicate — `plt` (Predicate from Length/Tail)

**What:** Create a predicate that activates only the first N lanes. Essential
for handling tile tails where `validCount < VL`.

**ISA:**
```
preg = plt_b16(count, POST_UPDATE)  // activate first `count` lanes, auto-decrement
preg = plt_b32(count, POST_UPDATE)  // same for b32
preg = plt_b8(count, POST_UPDATE)   // same for b8
```

**Where used (pto-isa lib):**
- `TCmp.hpp:75-77` — tail handling in compare loops
- `TGather.hpp:141` — `plt_b16(count, POST_UPDATE)` for gather tail
- `TScatter.hpp:113` — `plt_b16(count, POST_UPDATE)` for scatter tail
- `TSort32.hpp:98-99` — `plt_b16(st_count, POST_UPDATE)` for sort tail

**POST_UPDATE semantics:** Each call to `plt_bN(sreg, POST_UPDATE)` creates a
predicate for up to VL elements, then decrements `sreg` by VL. This allows a
simple loop to process a variable-length vector:

```
sreg = total_elements              // e.g., 200
loop:
    preg = plt_b16(sreg, POST_UPDATE)  // iter0: [1]*128+[0]*0, sreg→72
    vlds(vreg, src, offset, NORM)      // iter1: [1]*72+[0]*56, sreg→0
    // ... compute under preg ...
    vsts(vreg, dst, offset, NORM, preg)
```

**VPTO pseudo-code (variable-length loop):**
```
%count = pto.sreg %total_elements : i32
%preg  = pto.plt  %count, b16, POST_UPDATE : !pto.mask
%data  = pto.vlds %src_addr, NORM, %preg : !pto.vreg<128xf16>
// ... compute ...
pto.vsts %data, %dst_addr, NORM, %preg
```

---

### 3.3 Predicate Store/Load — `psts` / `plds`

**What:** Store a predicate register to UB memory (packed bits) or load it back.
Needed when compare results must persist across vector function boundaries or
be used as select masks later.

**ISA (from `TCmp.hpp` and `TSel.hpp`):**
```
// Store: compare result → packed bits in UB
psts(preg, dstPtr, offset, PK)        // store predicate as packed bits

// Load: packed bits from UB → predicate register
plds(maskreg, maskPtr, offset, US)     // US = unpack to full width
plds(maskreg, maskPtr, offset, NORM)   // NORM = load directly (b16/b8)
```

**Key bit-packing:** One predicate bit per element. For b16 data, 128 elements
→ 128 bits = 16 bytes. For b32 data, 64 elements → 64 bits = 8 bytes.

---

### 3.4 Predicate Manipulation — `pintlv` / `punpack` / `ppack` / `pdintlv`

**What:** Rearrange predicate bits between different widths or halves.

**ISA (from `TCmp.hpp` and `TSel.hpp`):**
```
// Interleave: split one packed predicate into even/odd halves
pintlv_b16(even, odd, packed, allMask)

// Deinterleave: merge two predicates into packed form
pdintlv_b8(merged, unused, pred0, pred1)

// Pack: narrow a predicate (b32 → b16 density)
ppack(narrow, wide, LOWER)

// Unpack: widen a predicate (b16 → b32 density)
punpack(wide, narrow, LOWER)
```

**Why needed:** When computing b32 compare, the result predicate is at b32
density (64 bits). To store efficiently or to use with the next b32 repeat,
you need `pdintlv_b8` to merge two results, or `ppack`/`punpack` to convert
between b16 and b32 predicate widths.

---

## 4. Broadcast Load

### 4.1 Scalar Broadcast to Full Register — `vbr` / `vdup`

**What:** Fill all lanes of a vector register with a single scalar value.

**ISA:**
```
vbr(vreg, scalar_value)                        // broadcast immediate
vdup(vreg, scalar_value, preg, MODE_ZEROING)   // broadcast with predicate
vdup(vreg1, vreg0, preg, POS_LOWEST, MODE_ZEROING)  // broadcast lowest lane
```

**Where used (pto-isa lib):**
- `TRowReduce.hpp:120,132` — `vbr(vregdst, ReduceOp::InitVal)` init accumulators
- `TDivS.hpp:40,65` — `vdup(vregdst, src1/src0, preg, MODE_ZEROING)` scalar div
- `TFillPad.hpp:77` — `vdup(vreg_pad0, padValue, pg_all, MODE_ZEROING)` pad fill
- `TRowExpand.hpp:54` — `vdup(vreg1, vreg0, pg0, POS_LOWEST, MODE_ZEROING)` 
  broadcast reduction result to all lanes for row-wise expand ops
- `TPartBinOps.hpp:115` — `vbr(vreg, Op::PadVal)` to pad partial tiles

**VPTO pseudo-code:**
```
// Broadcast a scalar constant
%init = pto.vdup 0.0 : !pto.vreg<128xf16>

// Broadcast the lowest lane of a register (row-expand pattern)
%bcast = pto.vdup %reduced, POS_LOWEST, %preg : !pto.vreg<128xf16>
```

---

### 4.2 Block-Level Broadcast Load — `vlds BLK`

**What:** Load a single 32B DataBlock from UB and replicate it across all 8
DataBlocks of the destination register.

**ISA:**
```
vlds(vreg, src, offset, BLK)   // load 1 block, broadcast to 8
```

**VPTO pseudo-code:**
```
%bcast = pto.vlds %addr, BLK : !pto.vreg<128xf16>
```

**Use in practice:** Used in `TRowExpand` pattern where a single reduced value
(stored in one DataBlock) needs to be broadcast across the full register for
element-wise operations (e.g., `x - rowmax` in softmax).

---

### 4.3 Element-to-Block Broadcast — `E2B_B16/B32` (AscendC `Brcb`)

**What:** Take N scalar elements (one per block) and broadcast each element
across its entire DataBlock.

**ISA (from `kernel_operator_vec_brcb_impl.h`):**
```
// For b16: element → broadcast to 16 lanes within each block
DataCopy<T, LoadDist::DIST_E2B_B16>(srcReg, src + offset)
DataCopy<T, DATA_BLOCK_COPY>(dst, srcReg, dstBlkStride, fullMask)

// For b32: similar with DIST_E2B_B32
// For b8: uses DIST_BRC_B8 + Duplicate pattern
// For b64: uses DIST_BRC_B32 + Duplicate + Interleave
```

**VPTO pseudo-code:**
```
%bcast = pto.vlds %addr, E2B_B16 : !pto.vreg<128xf16>
```

---

## 5. Narrowing Store (`DIST_PACK`)

### 5.1 f32 → f16 Narrowing Store

**What:** Convert f32 register data to f16 on-the-fly during store, packing
two adjacent f32 values into one f16 pair.

**ISA (from AscendC `kernel_operator_vec_mulcast_impl.h`):**
```
// Store with packing distribution
DataCopy<T, StoreDist::DIST_PACK_B16>(dst, reg, blkStride, mask)
```

**VPTO pseudo-code:**
```
pto.vsts %data, %addr, PK_B16, %preg  // pack b32→b16 on store
```

**Use in practice:** `TCvt.hpp` uses UNPK on load side and PK on store side for
type conversions. The `DIST_PACK_B16` store is the inverse of `DIST_UNPK_B16` load.

**ISA trick from pto-isa lib:** For `tcvt fp32→fp16`:
1. `vcvtff` converts f32→f16 in register (result is still in 4B lanes)
2. `vsts(..., PK_B16)` packs the 4B lanes to 2B lanes during store

---

## 6. Argmax / Argmin Demo

### 6.1 Row-wise Argmax — `vcmax` Returns Value + Index

**What:** Find the maximum value and its index (position) within a row.

**ISA (from `vpto-spec-draft.md`, C2 fix):**
```
vcmax(preg, dst_val, dst_idx, src, preg_all)
```

The `vcmax` instruction produces **two outputs**:
- `dst_val`: the column-maximum value per DataBlock (lowest lane)
- `dst_idx`: the column-maximum index per DataBlock (lowest lane, in `s32`)

**VPTO pseudo-code:**
```
%p_all = pto.pset PAT_ALL, b16 : !pto.mask
%val, %idx = pto.vcmax %src, %p_all : !pto.vreg<128xf16>, !pto.vreg<64xs32>
```

**Usage pattern for full-row argmax:**
```
// Phase 1: intra-block max via vcmax
%blk_max, %blk_idx = pto.vcmax %row_data, %p_all

// Phase 2: cross-block reduce via tree of vmax + vcmps
// Compare block maxima, select the index of the winner
%p_gt = pto.vcmps %blk_max_0, %blk_max_1, GT, %p_all
%final_idx = pto.vsel %blk_idx_0, %blk_idx_1, %p_gt
```

**Source ref:** `TRowReduce.hpp` — uses `vcmax`/`vcmin` with `vmax`/`vmin` for
cross-block tree reduction.

---

## 7. Squeeze / GatherMask

### 7.1 Squeeze — Compact Active Lanes Under Mask

**What:** Given a mask, extract the active-lane elements and pack them
contiguously. The count of extracted elements is stored in the `AR` SPR.

**ISA (from `kernel_operator_vec_gather_mask_impl.h`):**
```
ClearSpr<AR>()                                  // reset element counter
loadMask = CreateMask<T>(PAT_ALL)               // or custom squeeze pattern
DataCopy<T, DATA_BLOCK_COPY, POST_MODE_UPDATE>( // load src register
    srcReg, src, blkStride, repStride, loadMask)
GatherMask<T, STORE_REG>(dstReg, srcReg, patternMask)  // compact
DataCopyUnAlign(dst, dstReg, ureg)              // stream out
// after loop:
DataCopyUnAlignPost(dst, ureg)
rsvdCnt = GetSpr<AR>() / sizeof(T)              // actual count written
```

**Squeeze patterns (bit masks):**
- `0x5555...` → select every even lane (stride-2 downsample)
- `0xAAAA...` → select every odd lane
- `0x1111...` → select every 4th lane (stride-4)
- Custom mask from `vcmp` → conditional squeeze (e.g., filter values > threshold)

**VPTO pseudo-code:**
```
%p_mask = pto.vcmps %data, %threshold, GT, %p_all : !pto.mask
pto.vspr_clear AR
%packed = pto.vgather_mask %data, %p_mask : !pto.vreg<128xf16>
%count  = pto.vspr_load AR : i32
```

**Source ref:** AscendC `GatherMaskSqueezeNormal` — used in sort/TopK to
compact elements matching a predicate.

---

## 8. Quantize — f16/f32 → int8

### 8.1 Per-Tensor Symmetric Quantization

**What:** `dst[i] = round(src[i] * scale)` clamped to [-128, 127].

**ISA pattern (from AscendC `kernel_operator_vec_mulcast_impl.h`):**
```
vmuls(tmp, src, scale, preg)             // scale
vcvt_f2s(tmp_int, tmp, preg, ROUND)      // float → int32
// pack int32 → int8 with saturation:
vsts(tmp_int, dst, offset, DIST_PACK_B16, preg)  // 32→16 bit pack on store
// (or explicit Pack + Cast for full int32→int8 path)
```

**VPTO pseudo-code (f16 → s8):**
```
%scale  = pto.vdup %scale_val : !pto.vreg<128xf16>
%p_all  = pto.pset PAT_ALL, b16 : !pto.mask
%scaled = pto.vmuls %src, %scale_val, %p_all : !pto.vreg<128xf16>
%int16  = pto.vcvt  %scaled, f16_to_s16, ROUND, %p_all : !pto.vreg<128xs16>
// Pack s16 → s8 via narrowing store
pto.vsts %int16, %addr, PK_B8, %p_all
```

---

## 9. Dequantize — int8 → f16/f32

### 9.1 Per-Tensor Dequantization

**What:** `dst[i] = (float)(src[i]) * scale + zero_point`

**ISA pattern:**
```
vlds(vreg, src, offset, UNPK_B16)   // load int8, unpack to int16
vcvt_s2f(tmp, vreg, preg)           // int16 → f16
vmuls(dst, tmp, scale, preg)        // scale
vadds(dst, dst, zero_pt, preg)      // add zero point
```

**VPTO pseudo-code (s8 → f16):**
```
%p_all  = pto.pset PAT_ALL, b16 : !pto.mask
%int16  = pto.vlds %addr, UNPK_B8, %p_all : !pto.vreg<128xs16>
%fp16   = pto.vcvt %int16, s16_to_f16, NONE, %p_all : !pto.vreg<128xf16>
%scaled = pto.vmuls %fp16, %scale_val, %p_all : !pto.vreg<128xf16>
%dst    = pto.vadds %scaled, %zp_val, %p_all : !pto.vreg<128xf16>
```

---

## 10. Unaligned Load Stream

### 10.1 Unaligned Memory Access Pattern

**What:** Load data from UB addresses that are not 32B-aligned. Uses a 3-phase
protocol: Pre → Main (repeated) → Post.

**ISA pattern (from AscendC `DataCopyUnAlign*`):**
```
// Phase 1: Prefetch alignment state
DataCopyUnAlignPre(uReg, src)

// Phase 2: Main loop — each iteration loads one VL and aligns
for i in range(N):
    DataCopyUnAlign(dstReg, uReg, src + i*VL)

// Phase 3: Flush remaining bytes in alignment register
DataCopyUnAlignPost<T, POST_MODE_NORMAL>(dst, uReg, 0)
```

**VPTO pseudo-code:**
```
%align = pto.vlds_unalign_pre %addr : !pto.align
%data0, %align1 = pto.vlds_unalign %addr, 0, %align : !pto.vreg<128xf16>, !pto.align
%data1, %align2 = pto.vlds_unalign %addr, 256, %align1 : !pto.vreg<128xf16>, !pto.align
pto.vsts_unalign_post %dst, %align2
```

**Where used:**
- Compare result spill (predicate → memory): `kernel_operator_vec_cmp_impl.h`
- GatherMask output streaming: `kernel_operator_vec_gather_mask_impl.h`
- Any tile-tail processing where start address isn't block-aligned

---

## 11. Predicated Load / Predicated Store

### 11.1 Tail-Safe Load with Variable Predicate

**What:** Load a partial vector (fewer than VL elements) without reading past
the valid data boundary. Inactive lanes produce zero.

**ISA pattern (from `TCmp.hpp`, `TGather.hpp`):**
```
sreg = remaining_elements            // e.g., 47 elements
preg = plt_b16(sreg, POST_UPDATE)    // activate first 47 lanes
vlds(vreg, src, offset, NORM)        // load under predicate
                                     // lanes 47..127 are zeroed (ZEROING mode)
```

**VPTO pseudo-code:**
```
%count = pto.sreg 47 : i32
%preg  = pto.plt %count, b16, POST_UPDATE : !pto.mask
%data  = pto.vlds %addr, NORM, %preg : !pto.vreg<128xf16>
// lanes [47:127] are zero due to default zeroing predication
```

**Predicated store (same pattern):**
```
preg = plt_b16(sreg, POST_UPDATE)
vsts(vreg, dst, offset, NORM, preg)  // only first `sreg` lanes written
```

**Why this matters:** Without predicated tail loads, the last iteration of a
tile loop would read garbage memory. The `plt + POST_UPDATE` pattern makes
loop tails trivial — the same loop body handles both full and partial iterations.

---

## Summary: What These Examples Cover

| # | Category | Ops Used | Status |
|---|----------|----------|--------|
| 1.1-1.3 | Compare+Select basics | `vcmps_*`, `vsel`, `vdup`, `pset` | Ready for ST |
| 1.4-1.5 | Tile-level cmp/sel | `vcmp_*`, `psts`, `plds`, `pintlv`, `punpack` | Ready for ST |
| 1.6 | Triangular mask | `vci`, `vcmps_lt`, `vsel`, `vbr` | Ready for ST |
| 2.1 | NCHW transpose | `scatter_vnchwconv_bN`, `set_va_reg_sb` | Ready for ST |
| 2.2 | In-register transpose | `vtranspose` | Needs HW verification |
| 2.3 | General transpose | `vci`, `vmuls`, gather | Ready for ST |
| 3.1-3.4 | Predicate ops | `pset`, `plt`, `psts`, `plds`, `pintlv`, `punpack`, `ppack` | Ready for ST |
| 4.1-4.3 | Broadcast load | `vbr`, `vdup`, `vlds BLK`, `E2B_B16` | Ready for ST |
| 5.1 | Narrowing store | `vsts PK_B16` | Ready for ST |
| 6.1 | Argmax | `vcmax`, `vcmps`, `vsel` | Ready for ST |
| 7.1 | Squeeze/GatherMask | `GatherMask`, `ClearSpr AR`, `GetSpr AR` | Ready for ST |
| 8.1 | Quantize | `vmuls`, `vcvt`, `vsts PK` | Ready for ST |
| 9.1 | Dequantize | `vlds UNPK`, `vcvt`, `vmuls`, `vadds` | Ready for ST |
| 10.1 | Unaligned stream | `UnAlignPre/Main/Post` | Ready for ST |
| 11.1 | Predicated load/store | `plt`, `vlds`, `vsts` | Ready for ST |
