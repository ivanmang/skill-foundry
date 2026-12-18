# NPU Compiler Stack: Why Higher-Level Fusion Passes Are Essential

## The Core Problem

AI workloads are fundamentally **tile-based**: matrix multiplies, convolutions, attention — all operate on tiles that flow through memory hierarchies (HBM → L1/SRAM → Registers). Standard LLVM cannot optimize these workloads because:

| What's Needed | What LLVM Provides | Gap |
|--------------|-------------------|-----|
| Tile-level fusion (fuse sub+exp+reduce) | Loop-level fusion (adjacent loops only) | ❌ |
| Memory hierarchy awareness (HBM→L1→Reg) | Flat memory model | ❌ |
| Architecture-specific cost models | Generic heuristics | ❌ |
| Semantic understanding of ops | Opaque instruction sequences | ❌ |

## Compiler Stack Layers

```
┌─────────────────────────────────────────────────────────────────┐
│  Framework Layer (PyTorch, JAX, TensorFlow)                     │
│  - Captures computation graph                                    │
│  - Operator-level representation                                 │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│  HIGH-LEVEL IR (HLO, Relay, etc.)                               │  ← FUSION HERE!
│  - Knows op semantics (matmul, softmax, attention)              │
│  - Architecture-aware cost model                                 │
│  - Decides: fuse sub+exp? recompute vs materialize?             │
│  - Tile size selection, memory placement                         │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│  LOW-LEVEL IR (LLVM IR, LLO, TPC IR)                            │  ← SCHEDULING HERE!
│  - Instruction selection                                         │
│  - Register allocation                                           │
│  - VLIW packing, software pipelining                            │
│  - No semantic knowledge — just moves bytes                      │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│  Hardware (GPU, TPU, NPU)                                        │
└─────────────────────────────────────────────────────────────────┘
```

## Why Fusion Must Happen at High Level

### 1. Intermediate Tensor Elimination

```python
# Unfused: 3 HBM round-trips
y = x - row_max      # Write 8×1024 to HBM
z = exp(y)           # Read y, write z to HBM  
out = z / row_sum    # Read z, write out to HBM

# Fused: 1 HBM round-trip
out = softmax(x)     # Read x once, write out once
                     # y, z stay in registers/L1
```

**Memory traffic saved**: 2 × 8 × 1024 × 4 bytes = 64KB per tile

### 2. Semantic Knowledge Required

The compiler must know:
- `exp()` is element-wise → can fuse with subtract
- `reduce_sum()` has different iteration pattern → barrier needed
- `matmul` output can feed `softmax` input → can chain tiles

LLVM sees: "some loads, some FMAs, some stores" — no semantic context.

### 3. Architecture-Aware Decisions

| Decision | Needs to Know |
|----------|---------------|
| Tile size | L1/SRAM size, register file size |
| Fuse or not? | Memory bandwidth vs compute ratio |
| Recompute exp()? | Compute cost vs memory cost |
| Split across cores? | Number of cores, interconnect BW |

## Industry Examples: Where Fusion Happens

| Vendor | High-Level (Fusion) | Low-Level (Scheduling) | Open Source? |
|--------|--------------------|-----------------------|--------------|
| **NVIDIA/XLA GPU** | HLO priority_fusion | LLVM PTX | ✅ Fusion OPEN |
| **Google TPU** | HLO tpu_fusion | LLO | ❌ Both closed |
| **Intel Habana** | SynapseAI Graph Compiler | TPC LLVM | ❌ Fusion closed, sched open |
| **AMD** | HLO gpu_fusion | LLVM AMDGPU | ✅ Fusion OPEN |
| **Custom NPU** | ??? | ??? | Need to build! |

## XLA GPU: The Open Source Reference

XLA GPU's cost model is **the best open-source reference** for NPU compiler design.

### Key Source Files
```
xla/backends/gpu/transforms/priority_fusion.cc    # Fusion pass
xla/service/gpu/model/gpu_performance_model.cc    # Cost model
xla/service/gpu/model/coalescing_analysis.cc      # Memory access patterns
```

### The Fusion Decision Formula

```cpp
// From priority_fusion.cc — THE KEY DECISION
RunTimes EstimateRunTimes(producer, consumers) {
  // Time WITHOUT fusion: N+1 kernel launches, intermediate to HBM
  time_unfused = kKernelLaunchOverhead * (N + 1) + 
                 producer_exec_time + 
                 sum(consumer_exec_times);

  // Time WITH fusion: N kernel launches, intermediate in registers
  time_fused = kKernelLaunchOverhead * N +
               sum(EstimateRunTimeForFusion(producer, consumer));
  
  // Fuse if faster
  return {time_unfused, time_fused};
}
```

### Cost Model Components (Architecture-Aware!)

```cpp
// Memory bandwidth from device description
float bandwidth = device_info.memory_bandwidth();  // e.g., 3.35 TB/s for H100

// Cache hierarchy awareness
if (data_size < device_info.l2_cache_size()) {
    bandwidth *= 2.0;  // L2 hit
    if (data_size < device_info.l1_cache_size_per_SM() * num_SMs) {
        bandwidth *= 4.0;  // L1 hit
    }
}

// Coalescing analysis (memory access pattern)
bool coalesced = IsReadCoalescedHeuristic(fusion_kind, producer, consumer);
if (!coalesced) {
    // Waste bandwidth on partial cache line reads
    utilization = element_size / cache_line_size;  // e.g., 4/64 = 6.25%
}
```

### What XLA Assumes (Not Models Exactly)

| Aspect | XLA's Approach |
|--------|---------------|
| **Intermediate elimination** | Assumes fused ops don't write to HBM |
| **Register pressure** | **Ignores!** Assumes everything fits |
| **Shared memory** | Doesn't model explicitly at HLO level |
| **Exact schedule** | Estimates launch dimensions, not exact |

**Why it works**: The big wins (eliminating HBM traffic) dominate. Errors in fine-grained modeling cancel out when comparing fused vs unfused.

## For Custom NPU: What You Need to Build

### 1. High-Level IR with Op Semantics
```
Options:
- MLIR Linalg dialect (open source, extensible)
- Custom HLO-like IR
- TVM Relay/TIR
```

### 2. Architecture-Aware Cost Model
```cpp
struct NPUDeviceDescription {
  int64_t hbm_bandwidth;        // e.g., 1.5 TB/s
  int64_t l1_size_per_core;     // e.g., 512 KB
  int64_t register_file_size;   // e.g., 64 KB
  int64_t num_cores;            // e.g., 64
  int64_t vector_width;         // e.g., 256 elements
  int64_t mxu_size;             // e.g., 128×128
  
  // Tile shape constraints
  TileShape preferred_tile;     // e.g., T(8, 128)
};
```

### 3. Fusion Pass with Cost Model
```cpp
bool ShouldFuse(Op* producer, Op* consumer, NPUDeviceDescription& device) {
  // Estimate memory traffic
  int64_t unfused_traffic = producer->output_bytes() * 2;  // Write + read back
  int64_t fused_traffic = 0;  // Stays in L1/registers
  
  // Estimate compute
  int64_t producer_flops = producer->flop_count();
  int64_t consumer_flops = consumer->flop_count();
  
  // Check tile compatibility
  if (!TilesCompatible(producer->output_tile(), consumer->input_tile())) {
    return false;  // Would need reshape, may not be worth it
  }
  
  // Check memory pressure
  int64_t live_tensors = EstimateLiveTensors(producer, consumer);
  if (live_tensors > device.l1_size_per_core) {
    return false;  // Would spill to HBM anyway
  }
  
  // Simple roofline: is memory or compute bound?
  double arithmetic_intensity = (producer_flops + consumer_flops) / unfused_traffic;
  double device_balance = device.peak_flops() / device.hbm_bandwidth;
  
  // If memory bound (low AI), fusion helps more
  return arithmetic_intensity < device_balance;
}
```

### 4. Lowering to NPU-Specific IR
```
High-Level IR (fused ops)
    ↓ Tile size selection
    ↓ Memory placement (L1 vs registers)
    ↓ Synchronization insertion
NPU Low-Level IR
    ↓ Instruction selection
    ↓ Register allocation  
    ↓ VLIW packing
NPU Machine Code
```

## Summary

| Layer | Responsibility | Open Source Reference |
|-------|---------------|----------------------|
| **Framework** | Graph capture | PyTorch, JAX |
| **High-Level IR** | **Fusion decisions** | XLA HLO (`priority_fusion.cc`) |
| **Cost Model** | **Architecture-aware estimates** | XLA (`gpu_performance_model.cc`) |
| **Low-Level IR** | Instruction scheduling | TPC LLVM, MLIR |
| **Codegen** | VLIW packing, reg alloc | LLVM backends |

**The gap for custom NPU**: High-level fusion with architecture-aware cost model. XLA GPU is the best open-source reference — study `priority_fusion.cc` and `gpu_performance_model.cc` for the patterns.

---

## Appendix: Tested HLO Fusion Example

Ran on pto-b10 with JAX/XLA:

```bash
XLA_FLAGS="--xla_dump_to=/tmp/xla_dump --xla_dump_hlo_as_text" python softmax.py
```

**Before fusion (4 ops):**
```
%reduce_max = reduce(%x)           ; Stage 1
%sub = subtract(%x, %broadcast)    ; Stage 2  
%exp = exponential(%sub)           ; Stage 2
%reduce_sum = reduce(%exp)         ; Stage 3
%div = divide(%exp, %broadcast)    ; Stage 4
```

**After fusion (sub+exp fused, broadcast+div fused):**
```
%reduce_max = fusion(...)                    ; reduce_max alone
%subtract_exponential = fusion(%x, %max)     ; sub+exp FUSED!
%reduce_sum = fusion(...)                    ; reduce_sum alone  
%broadcast_divide = fusion(%exp, %sum)       ; broadcast+div FUSED!
```

**Why this pattern?**
- Element-wise chains (sub→exp, broadcast→div) fuse — same iteration space
- Reductions stay separate — different iteration pattern, need synchronization
