# A3 Vector Mask Behavior (from Simulator Logs)

## Mask Register Structure

The A3 vector mask is a 256-bit register split into two 64-bit positions:
- **Pos:0** (low 64 bits): Controls elements 0-63
- **Pos:1** (high 64 bits): Controls elements 64-127

Set via `MOVEMASK` instruction (two writes needed for full mask):
```
MOVEMASK XN=0xffffffffffffffff, Pos:1   // set high 64 bits
MOVEMASK XN=0xffffffffffffffff, Pos:0   // set low 64 bits
```

## Mask Patterns in Logs

### Full mask (all elements active):
```
MOVEMASK XN=0xffffffffffffffff, Pos:1
MOVEMASK XN=0xffffffffffffffff, Pos:0
```

### 8-element tail mask (cols 64-71 only):
```
MOVEMASK XN=0, Pos:1             // clear high bits
MOVEMASK XN=0xff, Pos:0          // 8 bits set in low position
```
NOTE: This is 8 bits in Pos:0 because after head processing, the pointer advances.
The tail instruction operates on the remaining elements starting at offset 0 relative
to the tail pointer, so only Pos:0 bits 0-7 are needed.

### 72-element mask (for fp16→u8 full-row conversion):
```
MOVEMASK XN=0xff, Pos:1            // 8 bits in high = elements 64-71
MOVEMASK XN=0xffffffffffffffff, Pos:0  // all 64 in low = elements 0-63
```
Total: 64 + 8 = 72 elements.

## Which Ops Respect the Mask

### Mask-controlled (mask limits active elements):
- **VMUL, VADD** (vector arithmetic): Only process elements where mask bit = 1
- **vector_dup**: Only writes to positions where mask = 1
- **vand, vor, vnot**: Bitwise ops respect mask
- **vconv_deq (DEQ)**: Appears to respect mask for element count per repeat
- **vconv_f162u8r (F16_U8R)**: Respects mask for element count per repeat

### Stride-controlled (mask irrelevant — per existing skill):
- Standard vconv_* (f32→s32, s32→s16, etc.) for repeat-based processing
- Note: The existing skill says "vconv ignores mask" but DEQ and narrowing
  conversions (F16_U8R) DO appear to use the mask from log evidence.

## Key Observation from TQuant Logs

The conversion chain for 32×72 INT8 ASYM:
1. **VMUL** (scale): 2 calls — full mask (64 elems) + tail mask 0xFF (8 elems)
2. **VADD** (offset): Same pattern as VMUL
3. **VCONV F32_S32R**: 32 individual calls (one per row, 64 elems each) + 1 batched (32 repeats, 8 tail)
4. **VCONV DEQ** (s32→fp16): 32 individual calls (one per row, 64 elems) + 1 batched (32 repeats, mask=8)
5. **VCONV F16_U8R** (fp16→u8): 1 call (32 repeats, mask=72)

## Debugging Tips

1. **grep for MOVEMASK** to see mask transitions
2. **grep for VCONV** to count conversion instructions and check tail handling
3. **Check XT register** for repeat config: byte[7]=numRepeat, byte[5]=srcRepStride, byte[4]=dstRepStride
4. **Compare src/dst offsets** between instructions to verify correct addressing
5. **Simulator dumps ALL instructions** — use `core0.veccore0.instr_log.dump` for vec pipe
