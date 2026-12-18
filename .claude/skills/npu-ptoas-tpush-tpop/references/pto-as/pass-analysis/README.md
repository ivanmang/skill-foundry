# PTO-AS Pass Analysis

This document provides a detailed analysis of the PTO-AS (PTO Assembler) pass pipeline, including IR dumps before/after each major pass and usage examples.

## Overview

PTO-AS transforms high-level PTO IR (tile operations) into target-specific code (EmitC for CCE or A5VM for VPTO). The compilation has three levels:

| Level | Description |
|-------|-------------|
| Level 1 | Basic lowering (parse → memory planning → codegen) |
| Level 2 | + Layout inference, synchronization |
| Level 3 | + Automatic sync insertion, optimization |

## Pass Pipeline Order

```
1. InferPTOLayout       - Infer tile layouts (NZ, ND, etc.)
2. PTOPlanMemory        - Memory allocation planning
3. AllocToPointerCast   - Convert alloc to pointer_cast
4. PTOInsertSync        - Insert synchronization barriers (level 3)
5. PTOToEmitC / A5VM    - Final code generation
```

---

## Pass 1: InferPTOLayout

**Purpose:** Infers tile data layouts (NZ, ND, ZZ, ZN) based on operation semantics.

**Key Transformations:**
- Adds `layout = #pto.layout<nz>` attribute to `pto.tload`/`pto.tstore`
- Infers layout from matmul operands (left=NZ, right=ZN for cube)
- Propagates layout through move operations

### Example: Layout Inference

**Before:**
```mlir
%alloc = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
pto.tload ins(%arg0) outs(%alloc)
```

**After:**
```mlir
%alloc = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
pto.tload ins(%arg0) outs(%alloc) {layout = #pto.layout<nz>, pto.inferred_layout = true}
```

---

## Pass 2: PTOPlanMemory

**Purpose:** Plans memory allocation for tiles in local memory (UB/L1/L0A/L0B/L0C).

**Key Features:**
- Liveness analysis for buffer reuse
- Nested loop scope handling
- Fragmentation-aware allocation
- Peak memory tracking

### Example: Nested Loop Memory Planning

**Input IR:**
```mlir
func.func @nested_loops(%arg0: memref<16x16x16xf16, #pto.address_space<gm>>) {
  %alloc = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
  pto.tload ins(%arg0) outs(%alloc) {layout = #pto.layout<nz>}
  scf.for %arg2 = %c0 to %c2 step %c1 {
    %alloc_0 = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
    pto.tload ins(%arg0) outs(%alloc_0) {layout = #pto.layout<nz>}
    scf.for %arg3 = %c0 to %c2 step %c1 {
      %alloc_1 = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
      pto.tload ins(%arg0) outs(%alloc_1) {layout = #pto.layout<nz>}
      pto.tstore ins(%alloc_1) outs(%arg1)
    }
    pto.tstore ins(%alloc_0) outs(%arg1)
  }
  pto.tstore ins(%alloc) outs(%arg1)
  return
}
```

**Memory Allocation Result:**
- Outer tile (%alloc): offset = 0, size = 8192 bytes
- Middle tile (%alloc_0): offset = 8192, size = 8192 bytes  
- Inner tile (%alloc_1): offset = 16384, size = 8192 bytes
- Peak usage: 24576 bytes (3 tiles × 16×16×16×f16)

---

## Pass 3: AllocToPointerCast

**Purpose:** Converts `memref.alloc()` to `pto.pointer_cast` with computed offsets.

### Example

**Before:**
```mlir
%alloc = memref.alloc() : memref<16x16x16xf16, #pto.address_space<vec>>
```

**After:**
```mlir
%c0_i64 = arith.constant 0 : i64
%0 = pto.pointer_cast(%c0_i64) : memref<16x16x16xf16, #pto.address_space<vec>>
```

---

## Pass 4: PTOInsertSync (Level 3)

**Purpose:** Automatically inserts synchronization operations based on memory dependency analysis.

**Key Features:**
- Pipe-based sync (MTE, Vector, Cube, etc.)
- Event-based sync for cross-pipe dependencies
- Redundant sync elimination

### Example: Sync Insertion

**Before:**
```mlir
pto.tload ins(%gm) outs(%vec_tile)  // MTE pipe
pto.tadd ins(%vec_tile) outs(%vec_tile)  // Vector pipe
pto.tstore ins(%vec_tile) outs(%gm)  // MTE pipe
```

**After (with sync):**
```mlir
pto.tload ins(%gm) outs(%vec_tile)
pto.pipe_barrier {pipe = "MTE"}  // Wait for load to complete
pto.tadd ins(%vec_tile) outs(%vec_tile)
pto.pipe_barrier {pipe = "V"}  // Wait for vector op
pto.tstore ins(%vec_tile) outs(%gm)
```

---

## Pass 5: PTOToEmitC

**Purpose:** Generates C++ code using PTO runtime templates.

**Key Mappings:**

| PTO IR | EmitC Output |
|--------|--------------|
| `pto.pointer_cast` | `TASSIGN(tile, offset)` |
| `pto.tload` | `TLOAD(tile, global_tensor)` |
| `pto.tstore` | `TSTORE(global_tensor, tile)` |
| `pto.tadd` | `TADD(out, in1, in2)` |
| `pto.tmul` | `TMUL(out, in1, in2)` |
| `pto.tmatmul` | `TMATMUL(acc, left, right)` |

### Example: Full EmitC Output

**Input IR:**
```mlir
func.func @nested_loops(%arg0: memref<16x16x16xf16, #pto.address_space<gm>>, 
                        %arg1: memref<16x16x16xf16, #pto.address_space<gm>>) {
  %c0_i64 = arith.constant 0 : i64
  %0 = pto.pointer_cast(%c0_i64) : memref<16x16x16xf16, #pto.address_space<vec>>
  pto.tload ins(%arg0) outs(%0) {layout = #pto.layout<nz>}
  pto.tstore ins(%0) outs(%arg1) {layout = #pto.layout<nz>}
  return
}
```

**Generated C++:**
```cpp
#include "pto/pto-inst.hpp"
using namespace pto;

extern "C" __global__ AICORE void nested_loops(__gm__ half* v1, __gm__ half* v2) {
  int64_t v3 = 0;
  using T = float;
  
  Tile<TileType::Vec, half, 16, 16, BLayout::RowMajor, 16, 16> v4;
  TASSIGN(v4, v3);
  
  using GTShape = pto::Shape<1, 1, 16, 16, 16>;
  using GTStride = pto::Stride<4096, 4096, 256, 16, 1>;
  constexpr pto::Layout GT_layout = pto::Layout::NZ;
  
  GT_219558525889280 v5 = GT_219558525889280(v1, GTShape(), GTStride());
  TLOAD(v4, v5);
  
  GT_219558525847776 v6 = GT_219558525847776(v2, GTShape(), GTStride());
  TSTORE(v6, v4);
  return;
}
```

---

## Address Space Mapping

| PTO Address Space | Memory | EmitC Type |
|-------------------|--------|------------|
| `#pto.address_space<gm>` | Global Memory | `__gm__ T*` |
| `#pto.address_space<vec>` | Unified Buffer | `__ubuf__ T*` |
| `#pto.address_space<mat>` | L1 Buffer | `__cbuf__ T*` |
| `#pto.address_space<left>` | L0A (Cube Left) | `__ca__ T*` |
| `#pto.address_space<right>` | L0B (Cube Right) | `__cb__ T*` |
| `#pto.address_space<acc>` | L0C (Accumulator) | `__cc__ T*` |

---

## Special Passes

### InsertLoadStoreForMixCV

**Purpose:** Inserts move operations for cube↔vector data transfers.

When a tile needs to move between cube (L0A/L0B/L0C) and vector (UB) memory:
- `pto.tmov` is inserted for Acc→Vec or Vec→Mat transfers
- Handles layout conversion (NZ↔ZZ, etc.)

### PTOResolveReservedBuffers

**Purpose:** Resolves pre-allocated buffers for cross-core communication (TPUSH/TPOP).

**A5 Backend:**
```mlir
pto.reserve_buffer "c2v_slot" : memref<131072xi8, #pto.address_space<vec>>
pto.aic_initialize_pipe %buffer, %slot_id {dir_mask = 1, slot_size = 16384}
pto.tpush_to_aiv %tile {split = 0}
```

### PTOVerifyTFree

**Purpose:** Verifies TFREE operations match TPUSH/TPOP pairs for proper buffer recycling.

---

## Test Cases Reference

| Test File | Purpose |
|-----------|---------|
| `plan_memory_nested_loops.pto` | Nested loop memory allocation |
| `plan_memory_reuse_sequential.pto` | Sequential buffer reuse |
| `plan_memory_peak_8_overlapping.pto` | Peak memory with overlapping tiles |
| `tpush_tpop_frontend_lowering_a5.pto` | Cross-core TPUSH/TPOP lowering |
| `insert_sync_level3_enable.pto` | Automatic sync insertion |
| `left_blayout_parser_a5.pto` | Cube left operand BLayout parsing |

---

## Running Tests

```bash
# Basic compilation
ptoas input.pto -o output.cpp

# With IR dump after each pass
ptoas input.pto --print-after-all 2>&1

# Level 3 with sync insertion
ptoas input.pto --pto-level=level3 --enable-insert-sync

# A5VM backend
ptoas input.pto --pto-backend=a5vm --emit-a5vm
```

---

## References

- Source: `PTOAS/lib/PTO/Transforms/`
- Tests: `PTOAS/test/basic/`
- PTO-ISA Docs: `npu_skills/pto-isa/`
