# A3 In-Place TCvt Aliasing Corruption

## Summary

When using TASSIGN/TRESHAPE to alias multiple tiles (different types) to the same UB buffer,
in-place type conversion via TCVT can corrupt data if the source and destination have different
row strides in bytes and the tile has a "tail" (cols > elementsPerRepeat).

## Root Cause

TCvt splits conversions into:
1. **TCvtHead**: processes aligned portion (e.g., cols 0-63 for s32→fp16) for ALL rows
2. **TCvtTail**: processes remainder (e.g., cols 64-71) for ALL rows

When converting from a wider type (s32, 4B) to a narrower type (fp16, 2B) in-place:
- s32 row stride = Cols × 4 bytes (e.g., 72×4 = 288 bytes)
- fp16 row stride = PadCols × 2 bytes (e.g., 80×2 = 160 bytes)

TCvtHead writes fp16 for row N at byte offset N×160. This can overwrite row (N-1)'s s32
tail data at byte offset (N-1)×288 + 64×4 = (N-1)×288 + 256.

**Overlap condition**: Row 1's head fp16 write [160, 287] overlaps row 0's tail s32 source [256, 287].

## Symptoms

- Test failures ONLY at columns > 64 (the tail region)
- Output values are 255 (saturated max) for uint8 or -128/127 for int8
- Not ALL rows fail — every 5th row (4, 9, 14, 19, 24, 29) passes because those rows'
  tail data falls in a "gap" between fp16 row writes
- Pattern: `(row * srcRowBytes + tailByteOffset) % dstRowBytes == dstRowBytes` → passes

## Detection in Simulator Logs

Look at `core0.veccore0.instr_log.dump`:
1. Count VCONV DEQ instructions for s32→fp16:
   - 32 individual DEQ calls (one per row, head = cols 0-63)
   - 1 batched DEQ call (32 repeats, tail = cols 64+)
2. The head calls all complete BEFORE the tail call
3. Head writes corrupt tail source data in the shared buffer

## Fix Pattern

Process row-by-row instead of head-all-then-tail-all:

```cpp
constexpr int kElemsPerRepeat = REPEAT_BYTE / sizeof(int32_t); // 64
if constexpr (Cols > kElemsPerRepeat) {
    set_deqscale(static_cast<half>(1.0));
    pipe_barrier(PIPE_V);
    for (uint32_t i = 0; i < validRow; i++) {
        vconv_deq(fp16Ptr + i * fp16Stride, s32Ptr + i * s32Stride, 1, 1, 1, 1, 1);
        SetContinuousMask(tailElems);
        vconv_deq(fp16Ptr + i * fp16Stride + kElemsPerRepeat,
                  s32Ptr + i * s32Stride + kElemsPerRepeat, 1, 1, 1, 1, 1);
        set_vector_mask(-1, -1);
    }
} else {
    TCVT_IMPL(dst, src, mode); // Safe: no tail
}
```

## Affected Instructions

- **TQuant** (A3): s32→fp16 step when cols > 64 (e.g., 72, 96, 128...)
- Any instruction that aliases tiles of different element sizes to the same buffer
  and calls TCvt when the tile has a "tail"

## Key Insight

Row-by-row processing is safe because within a single row:
- Head writes fp16 to bytes [i×dstStride, i×dstStride + headElems×2 - 1]
- Tail reads s32 from bytes [i×srcStride + headElems×4, ...]
- Since headElems×2 < headElems×4, head write never reaches tail source in same row
