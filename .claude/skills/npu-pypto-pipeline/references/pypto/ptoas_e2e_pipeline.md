# PyPTO → PTOAS End-to-End Compilation Pipeline Analysis

## Overview

This document provides a complete analysis of the compilation flow from PyPTO's high-level Tensor/Tile IR down to PTOAS's PTO bytecode and final C++ codegen for Ascend NPU.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              PyPTO (Frontend)                               │
│  Python DSL → Tensor IR → Tile IR → PTO IR (MLIR text)                      │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼ .pto file
┌─────────────────────────────────────────────────────────────────────────────┐
│                              PTOAS (Backend)                                 │
│  PTO IR → Passes → EmitC → C++ Code (pto-isa calls)                         │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼ .cpp file
┌─────────────────────────────────────────────────────────────────────────────┐
│                           NPU Compilation                                    │
│  C++ → AscendCL Compiler → NPU Binary                                       │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Part 1: PyPTO IR Levels

### 1.1 Tensor IR (High-Level)

**Location:** `pypto/ir/op/tensor_ops.py`

Tensor operations work on `TensorType` — DDR/Global Memory arrays:

```python
# Tensor-level operations (DDR memory)
tensor.create([M, N], dtype=FP32)      # Allocate tensor
tensor.matmul(a, b)                    # Matrix multiply
tensor.add(a, b)                       # Element-wise add
tensor.row_sum(x)                      # Reduction
tensor.slice(x, shape, offset)         # View/slice
tensor.assemble(target, source, offset) # Write subtensor
```

### 1.2 Tile IR (Mid-Level)

**Location:** `pypto/ir/op/tile_ops.py`

Tile operations work on `TileType` — on-chip memory buffers:

```python
# Tile-level operations (on-chip memory)
tile.load(tensor, offsets, shapes, target_memory=Vec)  # GM → UB/L1
tile.store(tile, offsets, output_tensor)               # UB → GM
tile.move(tile, target_memory=Left)                    # L1 → L0A
tile.matmul(a, b)                                      # Cube compute
tile.add(a, b)                                         # Vector compute
tile.row_sum(x, tmp)                                   # Vector reduction
```

### 1.3 Memory Spaces

| PyPTO Space | Hardware | PTOAS Mapping |
|-------------|----------|---------------|
| `MemorySpace.Vec` | UB (Unified Buffer) | `loc=vec` |
| `MemorySpace.Mat` | L1 Cache | `loc=mat` |
| `MemorySpace.Left` | L0A | `loc=left` |
| `MemorySpace.Right` | L0B | `loc=right` |
| `MemorySpace.Acc` | L0C | `loc=acc` |

---

## Part 2: PyPTO Compilation Passes

### 2.1 Pass Pipeline (Tensor → Tile)

**Location:** `pypto/src/ir/transforms/`

```
Tensor IR
    │
    ▼ ConvertTensorToTileOpsPass
Tile IR (tensor.* → tile.*)
    │
    ▼ InitMemRefPass
Tile IR + MemRef allocation
    │
    ▼ InsertSyncPass
Tile IR + sync.set/sync.wait
    │
    ▼ PTOCodegen
PTO IR (MLIR text output)
```

### 2.2 Key Transformation: Tensor → Tile Conversion

**File:** `convert_tensor_to_tile_ops_pass.cpp`

This pass:
1. Converts `tensor.*` ops to `tile.*` equivalents
2. Inserts `tile.load` at function entry for tensor params
3. Inserts `tile.store` before return
4. Preserves SSA data flow

```cpp
// Example transformation:
// tensor.add(a, b) → tile.add(tile_a, tile_b)
// Where tile_a/tile_b are loaded via tile.load
```

### 2.3 Dependency Analysis

**File:** `dependency_analyzer.cpp`

Analyzes three types of dependencies:
- **RAW** (Read-After-Write): True data dependency
- **WAR** (Write-After-Read): Anti-dependency
- **WAW** (Write-After-Write): Output dependency

```cpp
struct DependencyEdge {
    StmtPtr producer;
    StmtPtr consumer;
    VarPtr variable;
    DependencyType type;  // RAW, WAR, WAW
    PipeType producer_pipe;
    PipeType consumer_pipe;
};
```

### 2.4 Sync Insertion Pass

**File:** `insert_sync_pass.cpp`

Inserts hardware synchronization based on pipeline dependencies:

```cpp
// Example: MTE2 → Cube dependency
pto.tload ...  // PIPE_MTE2 (GM → L1)
sync.set[MTE2, Cube, EVENT_ID0]
sync.wait[MTE2, Cube, EVENT_ID0]
pto.tmov ...   // PIPE_MTE1 (L1 → L0)
```

---

## Part 3: PTO IR (MLIR Dialect)

### 3.1 IR Levels in PTOAS

**File:** `docs/PTO_IR_manual.md`

| Level | Description | Buffer Semantics |
|-------|-------------|------------------|
| Level-1 | SSA-centric | `pto.tile` as SSA value |
| Level-2 | DPS tile-buffer | `pto.tile_buf` explicit buffers |
| Level-3 | Low-level scheduling | Explicit sync/events |

### 3.2 Core Types

```mlir
// Pointer to GM
!pto.ptr<f32>

// Tensor view (GM descriptor)
!pto.tensor_view<1024x512xf16>

// Partition view (tile-sized slice)
!pto.partition_tensor_view<32x32xf16>

// Tile buffer (on-chip)
!pto.tile_buf<loc=vec, dtype=f16, rows=32, cols=32, 
              v_row=32, v_col=32, blayout=row_major, 
              slayout=none_box, fractal=512, pad=0>
```

### 3.3 Sample PTO IR (MatMul)

```mlir
module attributes {"pto.device-spec" = "Ascend910B1"} {
  func.func @RunTMATMUL(%a: !pto.ptr<f32>, %b: !pto.ptr<f32>, %c: !pto.ptr<f32>) {
    // Create tensor views
    %tv_a = pto.make_tensor_view %a, shape=[32,256] strides=[256,1]
    %tv_b = pto.make_tensor_view %b, shape=[256,32] strides=[32,1]
    %tv_c = pto.make_tensor_view %c, shape=[32,32] strides=[32,1]
    
    // Allocate tile buffers
    %mat_a = pto.alloc_tile : !pto.tile_buf<loc=mat, ...>
    %mat_b = pto.alloc_tile : !pto.tile_buf<loc=mat, ...>
    %left  = pto.alloc_tile : !pto.tile_buf<loc=left, ...>
    %right = pto.alloc_tile : !pto.tile_buf<loc=right, ...>
    %acc   = pto.alloc_tile : !pto.tile_buf<loc=acc, ...>
    
    // K-loop
    scf.for %k = %c0 to %c8 step %c1 {
      %pv_a = pto.partition_view %tv_a, offsets=[0,%k*32], sizes=[32,32]
      %pv_b = pto.partition_view %tv_b, offsets=[%k*32,0], sizes=[32,32]
      
      pto.tload ins(%pv_a) outs(%mat_a)
      pto.tload ins(%pv_b) outs(%mat_b)
      
      pto.set_flag[<PIPE_MTE2>, <PIPE_MTE1>, <EVENT_ID0>]
      pto.wait_flag[<PIPE_MTE2>, <PIPE_MTE1>, <EVENT_ID0>]
      
      pto.tmov ins(%mat_a) outs(%left)
      pto.tmov ins(%mat_b) outs(%right)
      
      pto.set_flag[<PIPE_MTE1>, <PIPE_M>, <EVENT_ID0>]
      pto.wait_flag[<PIPE_MTE1>, <PIPE_M>, <EVENT_ID0>]
      
      pto.tmatmul.acc ins(%acc, %left, %right) outs(%acc)
    }
    
    %pv_c = pto.partition_view %tv_c, offsets=[0,0], sizes=[32,32]
    pto.tstore ins(%acc) outs(%pv_c)
    return
  }
}
```

---

## Part 4: PTOAS Compilation Passes

### 4.1 Pass Pipeline

**File:** `tools/ptoas/ptoas.cpp`

```
PTO IR Input (.pto)
    │
    ▼ InferPTOLayoutPass
Layout inference (ND/DN/NZ)
    │
    ▼ PTOConvertToDPSPass (Level 1→2)
Value semantics → DPS
    │
    ▼ OneShotBufferizePass
Tensor → MemRef
    │
    ▼ InferPTOMemScopePass
Memory scope propagation
    │
    ▼ PlanMemoryPass
Buffer allocation planning
    │
    ▼ PTOInsertSyncPass (Level 2→3)
Pipeline synchronization
    │
    ▼ PTORemoveRedundantBarrierPass
Sync optimization
    │
    ▼ EmitPTOManualPass (PTOToEmitC)
C++ code generation
    │
    ▼ Output (.cpp)
```

### 4.2 Key Pass: InsertSync

**Location:** `lib/PTO/Transforms/InsertSync/`

Components:
- `PTOIRTranslator.cpp` — Convert MLIR ops to sync IR
- `InsertSyncAnalysis.cpp` — Pipeline dependency analysis
- `SyncCodegen.cpp` — Generate set_flag/wait_flag ops
- `SyncEventIdAllocation.cpp` — Hardware event ID allocation

```cpp
// Pipeline types
enum class PipelineType {
  PIPE_S,      // Scalar
  PIPE_V,      // Vector (UB compute)
  PIPE_M,      // Matrix (Cube compute)
  PIPE_MTE1,   // L1 → L0 data movement
  PIPE_MTE2,   // GM → L1 load
  PIPE_MTE3,   // L1 → GM store
  PIPE_FIX,    // L0C → GM (acc store)
  // ...
};
```

### 4.3 CV Partitioning Pass

**File:** `InsertLoadStoreForMixCV.cpp`

Handles mixed Cube-Vector kernels:
1. Cube computes MatMul → ACC
2. ACC → GM workspace → UB (cross-core transfer)
3. Vector computes on UB
4. Store back to GM

---

## Part 5: Code Generation

### 5.1 EmitC Lowering

**File:** `PTOToEmitC.cpp` (305K lines!)

Converts PTO ops to EmitC dialect, which then emits C++ code calling pto-isa library:

```cpp
// PTO IR op:
pto.tload ins(%pv) outs(%tile)

// Generated C++ (via EmitC):
TLOAD(tile, pv.ptr, pv.offset, ...);
```

### 5.2 Generated C++ Structure

```cpp
#include "pto_isa.h"

extern "C" void kernel_matmul(
    __gm__ float* a, __gm__ float* b, __gm__ float* c) {
  
  TensorView tv_a = make_tensor_view(a, {32, 256}, {256, 1});
  TensorView tv_b = make_tensor_view(b, {256, 32}, {32, 1});
  TensorView tv_c = make_tensor_view(c, {32, 32}, {32, 1});
  
  TileBuf<MAT, f32, 32, 32> mat_a, mat_b;
  TileBuf<LEFT, f32, 32, 32> left;
  TileBuf<RIGHT, f32, 32, 32> right;
  TileBuf<ACC, f32, 32, 32> acc;
  
  for (int k = 0; k < 8; k++) {
    auto pv_a = partition_view(tv_a, {0, k*32}, {32, 32});
    auto pv_b = partition_view(tv_b, {k*32, 0}, {32, 32});
    
    TLOAD(mat_a, pv_a);
    TLOAD(mat_b, pv_b);
    
    SET_FLAG(PIPE_MTE2, PIPE_MTE1, EVENT_ID0);
    WAIT_FLAG(PIPE_MTE2, PIPE_MTE1, EVENT_ID0);
    
    TMOV(left, mat_a);
    TMOV(right, mat_b);
    
    SET_FLAG(PIPE_MTE1, PIPE_M, EVENT_ID0);
    WAIT_FLAG(PIPE_MTE1, PIPE_M, EVENT_ID0);
    
    TMATMUL_ACC(acc, left, right);
  }
  
  auto pv_c = partition_view(tv_c, {0, 0}, {32, 32});
  TSTORE(pv_c, acc);
}
```

---

## Part 6: Dynamic Shape Handling

### 6.1 PyPTO Level

```python
M = pl.dynamic("M")
N = pl.dynamic("N")

@pl.function(type=pl.FunctionType.InCore)
def kernel(
    a: pl.Tensor[[M, N], pl.FP32],
    output: pl.Out[pl.Tensor[[M, N], pl.FP32]],
) -> pl.Tensor[[M, N], pl.FP32]:
    actual_M = pl.tensor.dim(a, 0)
    tile = pl.load(a, [0, 0], [128, 128], valid_shapes=[actual_M, 128])
    # ...
```

### 6.2 PTOAS Level

```mlir
// Dynamic dims become function args
func.func @kernel(%a: !pto.ptr<f32>, %arg_M: index, %arg_N: index) {
  %tv = pto.make_tensor_view %a, shape=[%arg_M, %arg_N] strides=[%arg_N, 1]
  
  // valid_shapes become tile_buf params
  %tile = pto.alloc_tile valid_row=%arg_M valid_col=128 : 
          !pto.tile_buf<loc=vec, rows=128, cols=128, v_row=?, v_col=128, ...>
}
```

---

## Part 7: Cross-Layer Tile Pipeline (Advanced)

### 7.1 The Problem

MatMul output is tiled, but LayerNorm needs full N-dimension for reduction.

### 7.2 Current Solutions

**Option A: Fused Kernel with iter_arg**

```python
@pl.function(type=pl.FunctionType.InCore)
def fused_matmul_layernorm(...):
    partial_sum = pl.create_tile([M, 1], dtype=pl.FP32)
    
    for i, (sum_acc,) in pl.range(0, N//TILE_N, init_values=(partial_sum,)):
        tile_mm = compute_matmul_tile(...)
        tile_sum = pl.row_sum(tile_mm, tmp)
        sum_acc = pl.add(sum_acc, tile_sum)  # Accumulate across tiles
        pl.yield_(sum_acc)
    
    # sum_acc now has full reduction
    mean = pl.mul(sum_acc, 1.0 / N)
```

**Option B: TPUSH/TPOP Cross-Core Streaming**

```python
# AIC (Cube)
tile_mm = pl.matmul(a, b)
pl.tpush_to_aiv(tile_mm, tag=i % 8)

# AIV (Vector)
tile_recv = pl.tpop_from_aic(tag=i % 8)
tile_ln = compute_layernorm(tile_recv)
```

### 7.3 What's NOT Automatic

PyPTO does **not** automatically:
- Infer `tensor.assemble` → `tile.load` subtile dependencies
- Generate cross-kernel tile-level pipelining
- Insert TPUSH/TPOP for implicit producer-consumer

You must explicitly use `iter_arg` or TPUSH/TPOP patterns.

---

## Summary: Key Files Reference

| Component | PyPTO Location | PTOAS Location |
|-----------|---------------|----------------|
| Tensor Ops | `pypto/ir/op/tensor_ops.py` | N/A |
| Tile Ops | `pypto/ir/op/tile_ops.py` | `include/PTO/IR/PTOOps.td` |
| Tensor→Tile | `src/ir/transforms/convert_tensor_to_tile_ops_pass.cpp` | `lib/PTO/Transforms/PTOConvertToDPS.cpp` |
| Dependency Analysis | `src/ir/transforms/dependency_analyzer.cpp` | `lib/PTO/Transforms/InsertSync/InsertSyncAnalysis.cpp` |
| Sync Insertion | `src/ir/transforms/insert_sync_pass.cpp` | `lib/PTO/Transforms/InsertSync/` |
| Memory Planning | `src/ir/transforms/allocate_memory_addr_pass.cpp` | `lib/PTO/Transforms/PTOPlanMemory.cpp` |
| CV Partitioning | N/A | `lib/PTO/Transforms/InsertLoadStoreForMixCV.cpp` |
| CodeGen | `pypto/ir/pto_codegen.py` | `lib/PTO/Transforms/PTOToEmitC.cpp` |
| Python Binding | `python/bindings/` | `lib/Bindings/Python/PTOModule.cpp` |

---

## Next Steps for Analysis

1. **Trace a specific operator** (e.g., LayerNorm) through all passes
2. **Compare generated sync patterns** between PyPTO and PTOAS
3. **Profile memory allocation** strategies
4. **Investigate Level-1 SSA tile** design in PTOAS
