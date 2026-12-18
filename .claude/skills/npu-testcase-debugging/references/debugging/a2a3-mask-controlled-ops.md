# A2/A3 Mask-Controlled Operations: Overlap Bug Pattern

## Problem Class

On Ascend A2/A3, certain vector instructions are **mask-controlled** — they process elements based on the 256-bit vector mask register, independently of the repeat stride parameter. When the mask covers more elements than the repeat stride spacing, consecutive repeats overlap, corrupting data.

### Mask-Controlled vs Stride-Controlled Instructions

| Category | Instructions | Element count governed by |
|----------|-------------|--------------------------|
| **Mask-controlled** | `vand`, `vor`, `vnot`, `vector_dup`, `vadd`, `vmul`, other ALU ops | Vector mask register (set via `set_vector_mask` / `SetContinuousMask`) |
| **Stride-controlled** | `vconv_*` (all type conversion intrinsics) | Repeat stride parameter (elements between repeats) |

### When the Bug Occurs

```
mask_elements > repeat_stride_in_blocks * elements_per_block
```

Example: mask=128 elements, repeat stride=4 blocks (64 elements) → each repeat's mask-controlled op writes 128 elements starting from its base, but the next repeat starts only 64 elements later → elements 64-127 from repeat k overlap with elements 0-63 from repeat k+1.

## Concrete Case: GenCastCallFp16ToInt8_NonSatTorch

### Pipeline
```
fp16 → int32 → int16 → AND 255 → fp16 → int8
       (vconv)  (vconv)  (vand)    (vconv) (vconv)
                          ^^^^
                     MASK-CONTROLLED — BUG HERE
```

### Root Cause

When `srcRepeatStride >= 4`, the function splits logical repeats into hardware repeats with `hwFp16Stride = 4` (64 elements between repeats). Steps 3-4 use `vector_dup` and `vand` which process `mask_count` elements per repeat, not `stride * elems_per_block`. If the caller's mask > 64 (e.g., 128 from TCvtHead, or numRemainPerLine > 64 from TCvtTail), consecutive hw repeats overlap.

### Failing Shapes

- **[8, 128]** via TCvtHead: full mask=128, hwFp16Stride=4 (64 elements) → overlap
- **[4, 128, valid=4, 65]** via TCvtTail: mask=65, hwFp16Stride=4 (64 elements) → overlap
- Any shape where `numRemainPerLine > 64` or `srcRepeatStride >= 8` (factor > 1)

### Error Signature

```
idx:228, exp->-2, act->78
```

Element 228 = row 1, col 100 in an [8, 128] tile. Falls in the second hw repeat's overlap zone where `vand` from repeat 0 (mask=128) clobbered repeat 1's data.

## Fix Pattern

**Narrow the mask before mask-controlled ops, no restoration needed.**

```cpp
// Before mask-controlled steps:
const uint16_t elemsPerHwRepeat = hwFp16Stride * int16ElemsPerBlock;
SetContinuousMask(elemsPerHwRepeat);

// Steps 3-4: vector_dup + vand (now correctly bounded)
vector_dup(..., hwRepeatCount, ...);
vand(..., hwRepeatCount, ...);

// Steps 5-6: vconv (stride-controlled, mask value irrelevant)
vconv_s162f16(...);
vconv_f162s8z(...);
// No mask restoration needed — callers handle it:
//   TCvtHead: doesn't depend on mask between GenCastCall invocations
//   TCvtTail: unconditionally calls set_vector_mask(-1, -1) after its loop
```

### Why No Mask Restoration Is Needed

1. **vconv steps (1/2/5/6)** are stride-controlled — mask value doesn't affect them
2. **Between loop iterations**: the while loop re-executes SetContinuousMask before the next Steps 3-4
3. **After function return**: TCvtHead loops per-row calling GenCastCall (vconv doesn't care about mask). TCvtTail restores mask to `(-1, -1)` after its loop completes.

## Key Constraints on A2/A3

- **No mask read-back**: There is no `get_vector_mask()` instruction. The mask is write-only via `set_vector_mask(high64, low64)` or `SetContinuousMask(n)`.
- **MOVEMASK is write-only**: `movemask<index>(mask)` in utils.hpp writes to the mask register, cannot read it.

---

## Second Bug: Integer-Truncation in hwFp16Stride (Factor Miscalculation)

### Problem

When `srcRepeatStride` is not a multiple of `hwFp16Stride`, the integer division `factor = srcRepeatStride / hwFp16Stride` truncates, causing elements to be skipped. Additionally, for the fp16→int8 path, `hwFp16Stride` must be even so that the int8 dest stride (`hwFp16Stride / 2` blocks) is an exact integer.

### Root Cause

Original code always used `hwFp16Stride = 4` when `srcRepeatStride >= 4`:
```cpp
const uint16_t hwFp16Stride = (srcRepeatStride >= 4) ? 4 : srcRepeatStride;
const uint16_t factor = srcRepeatStride / hwFp16Stride;  // TRUNCATES for S=6: 6/4=1
```

For `srcRepeatStride = 6` (kTCols=96): `factor = 6/4 = 1` (truncated from 1.5). Only 1 hw repeat per logical row × 64 elements = 64 of 96 elements processed. The chunkSrc pointer advances by `hwFp16Stride * fp16ElemsPerBlock = 64` per hw repeat, but the actual row stride is `srcRepeatStride * 16 = 96`. After the first hw repeat, subsequent rows read from the wrong offset (src+64 instead of src+96), causing data corruption.

### Failing Shape

- **input [8,128], view [3,100], tile [3,96]**: `srcRepeatStride = 96/16 = 6`, `factor = 6/4 = 1 (truncated)`
- Error: `idx:228, exp->3, act->0` — row 2 data read from wrong source offset

### Fix

`hwFp16Stride` must **evenly divide** `srcRepeatStride`, and be **even** (for int8 dest block alignment) and **≤ 4** (int32 capacity). Pick the largest valid divisor:

```cpp
const uint16_t hwFp16Stride = (srcRepeatStride <= 4) ? srcRepeatStride :
                              (srcRepeatStride % 4 == 0) ? (uint16_t)4 :
                              (srcRepeatStride % 2 == 0) ? (uint16_t)2 : (uint16_t)1;
```

| srcRepeatStride | hwFp16Stride | factor | elements/hw repeat |
|-----------------|-------------|--------|-------------------|
| 8               | 4           | 2      | 64                |
| 6               | 2           | 3      | 32                |
| 10              | 2           | 5      | 32                |
| 12              | 4           | 3      | 64                |

### Note on Odd srcRepeatStride > 4

When `srcRepeatStride` is odd and > 4 (e.g., kTCols=80 → S=5), `hwFp16Stride=1` gives `hwDstStride=1` block (32 bytes) but each hw repeat only writes 16 int8 bytes (0.5 blocks), creating gaps in the dest output. This case is extremely rare (requires kTCols = odd×16 > 64) and may need a per-row loop fallback if it arises.
- **Cannot save/restore mask**: Must reconstruct from known state or restructure code to avoid needing restoration.

## Verification Checklist

When writing code that uses mask-controlled ops with multiple repeats:

1. **Check**: Is the vector mask wider than `repeatStride * elemsPerBlock`?
2. **If yes**: Set mask to exactly `repeatStride * elemsPerBlock` before the mask-controlled op
3. **After**: Determine if subsequent ops need the original mask. If they're all vconv (stride-controlled), no restoration needed.
4. **Edge case**: For TAnd/TOr via TBinOp.hpp, self-overlap is harmless because all three operands use the same stride — overlapping elements get the same result.

## Related Files

- `include/pto/npu/a2a3/TCvt.hpp` — GenCastCallFp16ToInt8_NonSatTorch (the fixed function)
- `include/pto/common/utils.hpp` — SetContinuousMask, movemask
- `include/pto/npu/a2a3/TBinOp.hpp` — BinaryInstr framework (TAnd/TOr dispatch)
- `include/pto/npu/a2a3/TAnd.hpp`, `TOr.hpp` — vand/vor wrappers
