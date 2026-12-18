# TPU LLO vs PyPTO: Cube/Vector Pipeline Scheduling Comparison

## Overview

This document compares how TPU LLO (Low-Level Optimizer) and PyPTO handle the scheduling of matrix operations (MXU/Cube) interleaved with vector operations (VPU/Vector).

**Key Finding**: TPU uses **push/pop FIFO queues**, similar in concept to PyPTO's TPUSH/TPOP, but with important differences in representation and hardware abstraction level.

---

## Part 1: TPU LLO Push/Pop Model

### 1.1 MXU Push/Pop Instructions

From the TPU LLO dump (`fusion-02-original.txt`):

```llvm
// Push weight matrix rows to MXU
%1058 = vmatpush.bf16.msra.mxu0 %v1057   // Push row to MXU weight FIFO
%1060 = vmatmul.bf16.gmra.mxu0 %v1059    // Trigger matmul with activation
%v1061 = vpop.f32.mrf.mxu0               // Pop result from MXU output FIFO
```

**Instruction breakdown:**
- `vmatpush.bf16.msra.mxu0` — Push vector to MXU0's **weight FIFO** (Matrix Systolic Row Accumulate)
- `vmatmul.bf16.gmra.mxu0` — Perform matmul with **activation data**, result goes to output FIFO
- `vpop.f32.mrf.mxu0` — Pop result from MXU0's **Matrix Register File** (output FIFO)

### 1.2 Pipeline Flow

The TPU LLO shows this pipeline pattern:

```
Step 1: Push 8 weight rows to MXU
    vmatpush.bf16.msra.mxu0 %row7
    vmatpush.bf16.msra.mxu0 %row6
    ...
    vmatpush.bf16.msra.mxu0 %row0

Step 2: Stream activations + compute
    vmatmul.bf16.gmra.mxu0 %activation  // MXU computes, result queued

Step 3: Pop results + apply elementwise
    vpop.f32.mrf.mxu0                   // Pop matmul result
    vadd.f32 %prev_result, %popped      // VPU adds to accumulator
    vpack.c.bf16 0.0, %sum              // Pack for output
    vst [vmem:...] %packed              // Store to VMEM
```

### 1.3 Key Observations

1. **In-order push/pop**: Push order matches computation order (reverse row order for systolic array)
2. **No explicit sync**: Push/pop FIFOs handle producer-consumer synchronization implicitly
3. **Same-core interleaving**: MXU and VPU share the same core, just different functional units
4. **Fused pattern**: MatMul → Add → Pack all within same kernel (no separate Cube/Vector kernels)

---

## Part 2: PyPTO TPUSH/TPOP Model

### 2.1 After ExpandMixedKernel Pass

From PyPTO pass dump (`08_after_ExpandMixedKernel.py`):

```python
# AIC (Cube) Kernel
def paged_attention_incore_0_aic(...):
    pl.comm.aic_initialize_pipe()
    
    # Pop data from Vector cores
    qi_0__h0 = pl.comm.tpop_from_aiv(0)  # Pop from AIV0
    qi_0__h1 = pl.comm.tpop_from_aiv(1)  # Pop from AIV1
    
    # Assemble halves
    qi_0 = pl.tensor.assemble(qi_0__tmp, qi_0__h0, [0, 0])
    qi_0 = pl.tensor.assemble(qi_0, qi_0__h1, [8, 0])
    
    # Signal slot free
    pl.comm.tfree_to_aiv(0)
    pl.comm.tfree_to_aiv(1)
    
    # Cube compute
    sij = pl.tensor.matmul(qi_0, kj_0, b_trans=True)
    
    # Push result back to Vector cores
    pl.comm.tpush_to_aiv(__half0__, 0)
    pl.comm.tpush_to_aiv(__half1__, 1)

# AIV (Vector) Kernel
def paged_attention_incore_0_aiv(..., AIV_IDX):
    pl.comm.aiv_initialize_pipe()
    
    # Load from GM
    qi_0 = pl.tensor.view(query_0, [8, 128], [cur_offset_0 + AIV_IDX * 8, 0])
    
    # Push to Cube
    pl.comm.tpush_to_aic(qi_0, AIV_IDX)
    
    # Pop matmul result from Cube
    sij_0 = pl.comm.tpop_from_aic(AIV_IDX)
    pl.comm.tfree_to_aic(AIV_IDX)
    
    # Vector compute: softmax
    mi_0 = pl.tensor.row_max(scaled_0)
    exp_vals_0 = pl.tensor.exp(sij_centered_0)
```

### 2.2 Key Characteristics

1. **Cross-core communication**: Cube and Vector are separate cores (AIC vs AIV0/AIV1)
2. **1:2 tile split**: Cube tile `[16, 128]` splits to `[8, 128]` per Vector core
3. **Explicit FIFO management**: `tpush`, `tpop`, `tfree` primitives
4. **Bidirectional flow**: V→C for inputs, C→V for outputs
5. **Dual Vector cores**: AIV0 and AIV1 each handle half the data

---

## Part 3: Key Differences

| Aspect | TPU LLO | PyPTO |
|--------|---------|-------|
| **Core model** | Single core, multiple functional units | Separate Cube/Vector cores |
| **Push/pop target** | MXU register file | Cross-core FIFO |
| **Sync mechanism** | Implicit (FIFO blocking) | Explicit (`tfree` signal) |
| **Tile split** | No split needed | 1:2 split to AIV0/AIV1 |
| **Data movement** | VPU loads → MXU push | AIV loads → tpush to AIC |
| **Abstraction level** | Hardware register file | Logical cross-core FIFO |

---

## Part 4: TPU XLU Transpose

TPU has a specialized **XLU (Cross-Lane Unit)** for transpose operations:

```llvm
// Rotate across lanes (transpose operation)
%38 = vrot.lane.b32.xlu0 %v37, 127
%v39 = vpop.permute.xlu0 %38
```

This is analogous to Ascend's NZ format handling, where data layout transformation happens transparently.

---

## Part 5: Design Implications for PTO-ISA

### 5.1 What TPU Gets Right

1. **Implicit synchronization**: Push/pop FIFOs naturally handle producer-consumer timing
2. **In-order semantics**: Push order defines computation order — no explicit IDs needed
3. **Fused kernels**: MXU and VPU interleave freely within same kernel

### 5.2 What PyPTO/PTO-ISA Must Handle

1. **Cross-core split**: The 1:2 tile split is fundamental to Ascend's Cube-Vector separation
2. **Explicit flow control**: `tfree` needed because physical cores have independent control flow
3. **Layout transformation**: NZ format assembly/disassembly must be explicit

### 5.3 Recommended PTO-ISA Approach

Based on TPU's model, the PTO-ISA TPUSH/TPOP should:

1. **Use FIFO semantics**: In-order push/pop without explicit tag IDs
2. **Split axis on instruction**: `tpush(..., TILE_UP_DOWN)` like our current design
3. **Implicit sync where possible**: Let hardware handle basic FIFO blocking
4. **Explicit tfree for flow control**: Signal when consumer has extracted data

---

## Part 6: Example Comparison

### Flash Attention MatMul → Softmax Flow

**TPU LLO:**
```llvm
// Weights already in MXU
vmatmul.bf16.gmra.mxu0 %activation    // Q @ K^T
vpop.f32.mrf.mxu0                      // Pop result

// Immediate VPU softmax (same core)
vmax.f32 ...                           // row_max
vsub.f32 ...                           // center
vexp.f32 ...                           // exp
vsum.f32 ...                           // row_sum
```

**PyPTO (after ExpandMixedKernel):**
```python
# AIC (Cube core)
sij = pl.tensor.matmul(qi, kj)
pl.comm.tpush_to_aiv(__half0__, 0)     # Push to AIV0
pl.comm.tpush_to_aiv(__half1__, 1)     # Push to AIV1

# AIV0 (Vector core 0)
sij_half = pl.comm.tpop_from_aic(0)
mi = pl.tensor.row_max(sij_half)
exp_vals = pl.tensor.exp(centered)
li = pl.tensor.row_sum(exp_vals)
```

**Key Difference**: TPU does MXU→VPU within same instruction stream; PyPTO requires explicit cross-core communication.

---

## Summary

Both TPU LLO and PyPTO use **push/pop FIFO abstractions** for Cube-Vector communication:

- **TPU**: `vmatpush` / `vpop.mrf` for MXU register file
- **PyPTO**: `tpush_to_aic/aiv` / `tpop_from_aic/aiv` for cross-core FIFO

The main difference is that TPU's functional units share a core, while Ascend's Cube and Vector are physically separate cores requiring explicit data transfer and flow control.

This analysis validates our TPUSH/TPOP ISA design direction — using in-order FIFO semantics with explicit split axis and flow control signals is architecturally sound and follows industry precedent.
