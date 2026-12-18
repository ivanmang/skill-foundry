# Case 01: Plan Memory - Nested Loops

This case demonstrates how `PTOPlanMemory` pass handles memory allocation for tiles in nested loop scopes.

## Files
- `input.pto` - Original PTO-IR input
- `output.cce` - Final generated CCE (C++ code)
- `full_ir_dump.txt` - Complete IR dump with all pass outputs

## Key Transformation: PTOPlanMemory

### Before (memref.alloc)
```mlir
%alloc = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>   // outer loop
%alloc_0 = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>> // middle loop
%alloc_1 = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>> // inner loop
```

### After (pto.pointer_cast with offsets)
```mlir
%c0_i64 = arith.constant 0 : i64
%c8192_i64 = arith.constant 8192 : i64
%c16384_i64 = arith.constant 16384 : i64
%0 = pto.pointer_cast(%c0_i64) : memref<...>     // outer: offset 0
%1 = pto.pointer_cast(%c8192_i64) : memref<...>  // middle: offset 8192
%2 = pto.pointer_cast(%c16384_i64) : memref<...> // inner: offset 16384
```

## Memory Layout Analysis

| Tile | Loop Level | Offset | Size | Live During |
|------|------------|--------|------|-------------|
| outer | L0 | 0 | 8192 | Entire function |
| middle | L1 | 8192 | 8192 | Each L0 iteration |
| inner | L2 | 16384 | 8192 | Each L1 iteration |

**Peak memory:** 24576 bytes (3 tiles × 16×16×16×f16)

The allocator assigns non-overlapping offsets because all three tiles are live simultaneously during the inner loop execution.
