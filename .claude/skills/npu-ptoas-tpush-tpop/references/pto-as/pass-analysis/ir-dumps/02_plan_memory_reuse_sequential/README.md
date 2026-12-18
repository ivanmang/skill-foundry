# Case 02: Plan Memory - Sequential Reuse

This case demonstrates buffer reuse optimization when tiles have non-overlapping lifetimes.

## Files
- `input.pto` - 30 sequential tload/tstore pairs
- `output.cce` - Final CCE with single buffer reuse
- `full_ir_dump.txt` - Complete IR dump

## Key Optimization: Buffer Reuse

### Before (30 separate allocs)
```mlir
%alloc = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
pto.tload ... outs(%alloc)
pto.tstore ins(%alloc) ...

%alloc_0 = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
pto.tload ... outs(%alloc_0)
pto.tstore ins(%alloc_0) ...
// ... 28 more
```

### After (single offset reused)
```mlir
%c0_i64 = arith.constant 0 : i64
%0 = pto.pointer_cast(%c0_i64) : memref<...>  // offset 0
pto.tload ... outs(%0)
pto.tstore ins(%0) ...

%1 = pto.pointer_cast(%c0_i64) : memref<...>  // SAME offset 0!
pto.tload ... outs(%1)
pto.tstore ins(%1) ...
// all 30 use offset 0
```

## Memory Savings

| Before | After | Savings |
|--------|-------|---------|
| 30 × 8192 = 245760 bytes | 8192 bytes | 97% reduction |

The allocator detects that each tile's lifetime ends (tstore) before the next begins (tload), enabling full buffer reuse.
