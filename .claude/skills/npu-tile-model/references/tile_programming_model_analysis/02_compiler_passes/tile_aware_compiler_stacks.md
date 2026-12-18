# Compiler Stacks for Tile-Aware Scheduling

## The Problem

PTO-style code writes whole-tile operations per stage:
```c
stage1_rowmax(tile);   // whole tile pass 1
stage2_exp(tile);      // whole tile pass 2  
stage3_sum(tile);      // whole tile pass 3
stage4_div(tile);      // whole tile pass 4
```

We need a compiler that can:
1. **Split** outer loops to bound working set to register count
2. **Reorder** so innermost loop is modulо-schedulable
3. **Fuse** producer-consumer across stages
4. **Allocate** to explicit local buffers (not stack spills)

---

## Available Compiler Stacks

### 1. Halide (halide-lang.org)

**Scheduling Primitives:**
```cpp
Func softmax;
Var x, y, xi, yi, xo, yo;

// Split into tiles that fit in registers
softmax.split(x, xo, xi, 32)   // 32 = HVX vector width
       .split(y, yo, yi, 4)    // 4 rows = bounded live range
       .reorder(xi, yi, xo, yo) // Inner loops first
       .vectorize(xi)
       .unroll(yi);

// Fuse stages
exp_result.compute_at(softmax, yi);  // Fuse into inner loop
row_max.compute_at(softmax, yi);
```

**Key Features:**
| Primitive | Purpose |
|-----------|---------|
| `split(x, xo, xi, factor)` | Tile dimension |
| `reorder(...)` | Change loop order |
| `compute_at(f, var)` | Fuse producer into consumer loop |
| `store_at(f, var)` | Control buffer lifetime |
| `vectorize(var)` | Inner loop → SIMD |
| `unroll(var)` | Static unroll |

**Buffer Control:**
```cpp
// Explicit local buffer allocation
Func cached = input.cache_at(softmax, yi);
cached.store_in(MemoryType::Register);  // or Stack/Heap
```

**Pros:** Mature, separation of algorithm/schedule, GPU+CPU+HVX targets
**Cons:** No NPU backend, limited modulo scheduling

---

### 2. TVM (tvm.apache.org)

**Scheduling Primitives (TE):**
```python
import tvm
from tvm import te

# Define computation
A = te.placeholder((M, N), name='A')
row_max = te.compute((M,), lambda i: te.max(A[i, k], axis=k))
exp_A = te.compute((M, N), lambda i, j: te.exp(A[i,j] - row_max[i]))

s = te.create_schedule(exp_A.op)

# Tile
xo, xi = s[exp_A].split(exp_A.op.axis[0], factor=4)
yo, yi = s[exp_A].split(exp_A.op.axis[1], factor=32)
s[exp_A].reorder(xo, yo, xi, yi)

# Fuse producer into consumer
s[row_max].compute_at(s[exp_A], xo)

# Local buffer
AL = s.cache_read(A, "local", [exp_A])  # "local" = L1/registers
s[AL].compute_at(s[exp_A], xi)

# Tensorize (map to hardware intrinsic)
s[exp_A].tensorize(yi, my_hvx_exp_intrin)
```

**Memory Scopes:**
```python
"local"   → Registers / L0
"shared"  → L1 / Shared memory
"global"  → DRAM
```

**Tensorize for NPU:**
```python
# Define tensor intrinsic
def intrin_hvx_vadd():
    a = te.placeholder((32,), dtype='float32')
    b = te.placeholder((32,), dtype='float32')
    c = te.compute((32,), lambda i: a[i] + b[i])
    
    def intrin_func(ins, outs):
        return tvm.tir.call_intrin('handle', 'llvm.hexagon.V6.vadd_sf', ...)
    
    return te.decl_tensor_intrin(c.op, intrin_func)

# Use in schedule
s[C].tensorize(xi, intrin_hvx_vadd())
```

**Pros:** Python API, auto-tuning (AutoTVM/Ansor), NPU targets (VTA, custom)
**Cons:** TE API being deprecated for TensorIR

---

### 3. TVM TensorIR (newer API)

```python
from tvm.script import tir as T

@T.prim_func
def softmax(A: T.Buffer[(M, N), "float32"], 
            Out: T.Buffer[(M, N), "float32"]):
    row_max = T.alloc_buffer((M,), "float32", scope="local")
    exp_sum = T.alloc_buffer((M,), "float32", scope="local")
    
    for i in T.serial(M):
        # Stage 1: row max
        row_max[i] = T.float32(-inf)
        for j in T.serial(N):
            row_max[i] = T.max(row_max[i], A[i, j])
        
        # Stage 2: exp + sum (fused!)
        exp_sum[i] = T.float32(0)
        for j in T.serial(N):
            Out[i, j] = T.exp(A[i, j] - row_max[i])
            exp_sum[i] += Out[i, j]
        
        # Stage 3: divide
        for j in T.serial(N):
            Out[i, j] = Out[i, j] / exp_sum[i]

# Schedule transformations
sch = tir.Schedule(softmax)
block = sch.get_block("...")
i, j = sch.get_loops(block)
io, ii = sch.split(i, factors=[None, 4])
jo, ji = sch.split(j, factors=[None, 32])
sch.reorder(io, jo, ii, ji)
sch.vectorize(ji)
```

**Pros:** First-class loop scheduling, explicit buffer scopes
**Cons:** Still maturing, less auto-tuning than TE

---

### 4. MLIR Linalg + Transform Dialect

**Tile-and-Fuse:**
```mlir
// Original: two separate linalg ops
%max = linalg.reduce ins(%input) outs(%max_init) ...
%exp = linalg.generic ins(%input, %max) outs(%exp_init) ...

// Transform script
transform.sequence failures(propagate) {
^bb0(%arg0: !transform.any_op):
  // Find ops
  %max = transform.structured.match ops{["linalg.reduce"]} in %arg0
  %exp = transform.structured.match ops{["linalg.generic"]} in %arg0
  
  // Tile consumer
  %loop, %tiled_exp = transform.structured.tile_using_forall %exp 
    tile_sizes [4, 32] : ...
  
  // Fuse producer into tiled loop
  %fused_max = transform.structured.fuse_into_containing_op %max into %loop
  
  // Lower to SCF
  transform.structured.convert_to_loops %tiled_exp
}
```

**Result:**
```mlir
scf.forall (%i, %j) in (M/4, N/32) {
  // Fused: max + exp in same tile
  %local_max = ... compute max for tile ...
  %local_exp = ... compute exp using local_max ...
}
```

**Memory Allocation:**
```mlir
// Promote to local buffer (like L1)
transform.structured.promote %op {
  memory_space = "local"  // or specific NPU memory
}
```

**Pros:** Composable transforms, extensible, NPU backends (AMD AIE, Intel)
**Cons:** Lower-level than Halide/TVM, steep learning curve

---

### 5. Habana TPC Compiler Approach

From our earlier TPC LLVM analysis:

```
Source → TPCFrontend → LLVM IR
                         ↓
                  TPCInstructionSelector
                         ↓
                  TPCSoftwareLoopPipelining  ← Modulo scheduling
                         ↓
                  TPCMachineScheduler        ← Cost-aware reordering
                         ↓
                  TPCLatencyResolver         ← Bank conflict avoidance
                         ↓
                  TPCVLIWPacketizer          ← Bundle formation
```

**Key TPC Passes:**

| Pass | Purpose |
|------|---------|
| `TPCSoftwareLoopPipelining` | Modulo schedule inner loops (Unroll-Shift-Align) |
| `TPCMachineScheduler` | Iterative cost-based instruction reordering |
| `TPCLatencyResolver` | Add NOPs for bank conflicts, conservative latencies |
| `TPCVLIWPacketizer` | Group into VLIW bundles |

**TPC Memory Model:**
```
VRF (Vector Register File) ← Explicit allocation
SRF (Scalar Register File)
VMEM (Vector Memory = L1)
```

The compiler knows register file sizes and schedules to avoid spills.

---

### 6. TPU XLA/Pallas Approach

**Pallas (JAX tile programming):**
```python
import jax
from jax.experimental import pallas as pl

def softmax_kernel(x_ref, o_ref):
  # Explicit block/tile scope
  x = x_ref[...]  # Load tile to VMEM
  
  # Compute in registers
  row_max = jnp.max(x, axis=-1, keepdims=True)
  exp_x = jnp.exp(x - row_max)
  sum_exp = jnp.sum(exp_x, axis=-1, keepdims=True)
  o_ref[...] = exp_x / sum_exp

# Tile specification
grid = (M // BLOCK_M, N // BLOCK_N)
block_spec = pl.BlockSpec((BLOCK_M, BLOCK_N), lambda i, j: (i, j))

pl.pallas_call(
  softmax_kernel,
  out_shape=jax.ShapeDtypeStruct((M, N), jnp.float32),
  grid=grid,
  in_specs=[block_spec],
  out_specs=[block_spec],
)
```

**TPU Memory Hierarchy:**
```
HBM (High Bandwidth Memory) ← Global
VMEM (Vector Memory) ← Local tiles  
VRF (Vector Register File) ← Compute
```

XLA/Pallas handles:
- Automatic tile loading/storing
- Fusion within tiles
- Register allocation to VRF

---

## Comparison: Which Stack for NPU?

| Feature | Halide | TVM TE | TVM TIR | MLIR Linalg | TPC | Pallas |
|---------|--------|--------|---------|-------------|-----|--------|
| **Tile + Reorder** | ✓ | ✓ | ✓ | ✓ | ✓ | Grid-based |
| **Loop Fusion** | compute_at | compute_at | sch.fuse | tile-and-fuse | Source-level | Automatic |
| **Memory Scopes** | ✓ | ✓ | ✓ | ✓ | Explicit | Automatic |
| **Tensorize/Intrinsics** | Limited | ✓ | ✓ | tensor-ext | ✓ | TPU-specific |
| **Modulo Scheduling** | ✗ | ✗ | ✗ | ✗ | ✓ | TPU backend |
| **NPU Targets** | HVX | VTA, custom | VTA, custom | AMD AIE, Intel | Gaudi | TPU |
| **Auto-tuning** | Limited | AutoTVM | MetaSchedule | ✗ | ✗ | ✗ |

---

## Recommended Approach for PTO

### Option A: Use MLIR Linalg + Custom Backend

```
PTO Source (Tile DSL)
        ↓
MLIR Linalg Dialect
        ↓
Transform Dialect (tile, fuse, reorder)
        ↓
SCF Dialect (loops)
        ↓
Custom NPU Dialect
        ↓
PTO ISA
```

**Why:** Composable transforms, explicit memory model, active development

### Option B: TVM TensorIR + Custom Target

```
TVM TensorIR
        ↓
Schedule (split, reorder, compute_at)
        ↓
TIR Lowering
        ↓
Custom NPU Codegen
        ↓
PTO ISA
```

**Why:** Python-friendly, existing NPU targets (VTA) as reference

### Option C: Copy TPC/Habana Approach

Write custom LLVM passes:
1. **LoopTiling** — Split to match L1/register sizes
2. **LoopFusion** — Fuse producer-consumer  
3. **SoftwareLoopPipelining** — Modulo schedule inner loops
4. **RegisterAllocator** — NPU-aware allocation with L1 spill

---

## Key Insight: The Gap

**Standard LLVM cannot:**
- Tile loops based on memory hierarchy
- Fuse across function boundaries
- Model NPU register files / scratchpads
- Do modulo scheduling without explicit loop structure

**NPU compilers add:**
1. **Tile-aware loop transforms** (split, fuse, reorder)
2. **Memory hierarchy modeling** (L0, L1, L2, HBM)
3. **Explicit buffer allocation** (not stack-based)
4. **Modulo scheduling** for inner loops
5. **Target-specific tensorization** (map to ISA)

This is why Halide/TVM/MLIR Linalg exist — they provide the abstraction layer that LLVM lacks for tile programming!
