# Fusion & Scheduling: Where Decisions Are Made

## The Key Question

**Where does the "fuse sub+exp" vs "keep separate" decision happen?**

The answer depends on the abstraction level:

| System | Level | Fusion Decision | Source Code |
|--------|-------|-----------------|-------------|
| **XLA/TPU** | HLO (high-level) | Cost-model based (closed source) | TPU-specific passes in libtpu |
| **XLA/GPU** | HLO → Fused HLO | Priority queue + cost model | `xla/backends/gpu/transforms/priority_fusion.cc` |
| **LLVM** | LLVM IR → LLVM IR | Dependence analysis | `llvm/lib/Transforms/Scalar/LoopFuse.cpp` |
| **TPC/Habana** | LLVM IR → Machine | N/A (no loop fusion) | Only scheduling: `TPCSoftwareLoopPipelining.cpp` |
| **Hexagon** | LLVM IR → Machine | N/A (no loop fusion) | Standard LLVM passes |

---

## TPU Compiler Stack: HLO vs LLO

### The Full Pipeline

```
JAX Code
    ↓
StableHLO (platform-agnostic IR)
    ↓
┌─────────────────────────────────────────┐
│  HLO Passes (High-Level Optimizer)      │  ← FUSION DECISIONS HERE!
│  - tpu-tiling-rewriter (add T(8,128))   │
│  - tpu_fusion (merge sub+exp+reduce)    │
│  - tpu-loop-fusion-enhancer             │
│  - final_scheduler (reorder ops)        │
└─────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────┐
│  LLO (Low-Level Optimizer)              │  ← SCHEDULING DECISIONS HERE!
│  - Programs TPU directly                 │
│  - Schedules DMAs between memories      │
│  - Pushes buffers to systolic array     │
│  - VLIW bundle packing                  │
└─────────────────────────────────────────┘
    ↓
TPU Machine Code (IMEM)
```

### What HLO Does (Fusion)

HLO passes decide **what to fuse**:
- `tpu_fusion`: Creates `fused_computation` with `kind=kLoop`
- `tpu-loop-fusion-enhancer`: Additional fusion opportunities
- Decision is based on **cost model** (memory traffic vs compute)

Example from our dump:
```
; HLO Pass 31: tpu_fusion
%fused_computation.2 = fusion(%input, %row_max), kind=kLoop, calls=%sub_exp_reduce
```

### What LLO Does (Scheduling)

LLO passes decide **how to schedule**:
- DMA scheduling (async copy-start/copy-done)
- MXU (Matrix Multiply Unit) scheduling
- VLIW bundle packing
- Memory placement (VMEM vs HBM)

Example from our dump:
```
; LLO Pass 52: VMEM assignment
%param_0.8 = f32[8,1024]{1,0:T(8,128)S(1)}  ← S(1) = VMEM!
%copy-start = copy-start(%Arg_0.1)          ← Async DMA
```

### The Key Insight

**Fusion happens in HLO (high-level)**, NOT in LLO (low-level).

The `tpu-loop-fusion-enhancer` you saw in pass names is an HLO pass that:
1. Takes already-fused computations from `tpu_fusion`
2. Looks for additional fusion opportunities (e.g., fuse across loop iterations)
3. Outputs enhanced fused HLO

The LLO then takes the fused HLO and decides:
- Which operations go to MXU vs VPU
- When to issue DMAs
- How to pack into VLIW bundles

---

## HLO Passes Are Architecture-Aware!

### How XLA Knows the Target

XLA HLO passes receive `DeviceDescription` containing hardware specs:

```cpp
// From priority_fusion.cc (GPU)
class PriorityFusionQueue {
  PriorityFusionQueue(...,
      const se::DeviceDescription* device_info,  // ← Hardware info!
      ...) :
    device_info_(device_info),
    cost_analysis_(cost_analysis_options, *device_info),
    gpu_performance_model_(*device_info, ...) {
    ...
  }
};
```

### What DeviceDescription Contains

```cpp
// From stream_executor/device_description.h
class DeviceDescription {
  // GPU-specific
  int64_t threads_per_block_limit();
  int64_t registers_per_block_limit();
  int64_t shared_memory_per_block();
  GpuComputeCapability gpu_compute_capability();  // e.g., sm_90, sm_121
  
  // Memory hierarchy
  int64_t memory_bandwidth();
  int64_t l2_cache_size();
  
  // Compute
  int64_t core_count();
  int64_t clock_rate_ghz();
};
```

### Architecture-Specific Fusion Decisions

The cost model uses hardware specs to decide fusion:

```cpp
// From gpu_performance_model.cc
absl::Duration EstimateRunTimeForFusion(...) {
  // Uses device_info to calculate:
  // - Memory bandwidth utilization
  // - Compute throughput (FLOPs/cycle)
  // - Register pressure limits
  // - Shared memory constraints
  
  float memory_bandwidth = device_info_.memory_bandwidth();
  float compute_throughput = GetComputeThroughput(device_info_);
  
  // Fusion is beneficial if:
  // time_fused < time_unfused
  return EstimatedTime(bytes_accessed / memory_bandwidth,
                       flops / compute_throughput);
}
```

### Different Compilers for Different Targets

XLA has separate compiler implementations:

| Target | Compiler Class | HLO Passes |
|--------|---------------|------------|
| **GPU (NVIDIA/AMD)** | `GpuCompiler` | `priority_fusion.cc`, GEMM fusion, Triton |
| **CPU** | `CpuCompiler` | Different fusion rules, no Triton |
| **TPU** | Internal (libtpu) | `tpu_fusion`, `tpu-loop-fusion-enhancer` |

Each compiler registers its own HLO pass pipeline:

```cpp
// gpu_compiler.cc
absl::Status GpuCompiler::OptimizeHloModule(HloModule* module, ...) {
  HloPassPipeline pipeline("optimization");
  
  // GPU-specific passes
  pipeline.AddPass<PriorityFusion>(thread_pool, gpu_device_info, ...);
  pipeline.AddPass<TritonGemmFusion>(...);
  
  return pipeline.Run(module).status();
}
```

### TPU Architecture Awareness

For TPU, the passes know about:
- **Tile shape**: `T(8,128)` — matches TPU MXU dimensions (128×128 systolic array, 8 sublanes)
- **Memory hierarchy**: HBM → VMEM (on-chip SRAM) → VRF (vector registers)
- **MXU vs VPU**: Matrix ops go to MXU, element-wise ops go to VPU

Example from our dump:
```
%Arg_0.1 = f32[8,1024]{1,0:T(8,128)} parameter(0)
                          ↑
                    TPU-specific tiling!
```

---

## Habana/Intel Gaudi: SynapseAI Stack

### Full Compiler Stack

```
PyTorch / TensorFlow
        ↓
┌─────────────────────────────────────────────────────────────┐
│  Intel Gaudi PyTorch Bridge (Lowering Module)               │
│  - Converts PyTorch ops → SynapseAI graph                   │
│  - Accumulates ops in Lazy mode / torch.compile             │
│  - Applies optimization passes:                              │
│    • Fusion of beneficial ops                                │
│    • Optimal placement of permutations                       │
│    • Memory aliasing identification                          │
└─────────────────────────────────────────────────────────────┘
        ↓
┌─────────────────────────────────────────────────────────────┐
│  SynapseAI Graph Compiler (GC) — CLOSED SOURCE              │  ← FUSION HERE!
│  - Operator fusion                                           │
│  - Data layout management                                    │
│  - Parallelization & pipelining                              │
│  - Memory management                                         │
│  - Graph-level optimizations                                 │
│  - Maps ops to MME (Matrix) or TPC (Vector)                 │
│  - Outputs: "Recipe" (compiled binary)                       │
└─────────────────────────────────────────────────────────────┘
        ↓
┌─────────────────────────────────────────────────────────────┐
│  TPC LLVM Compiler — OPEN SOURCE                            │  ← SCHEDULING HERE!
│  - Compiles TPC-C kernels → TPC ISA                         │
│  - TPCSoftwareLoopPipelining (modulo sched)                 │
│  - TPCMachineScheduler (VLIW scheduling)                    │
│  - TPCVLIWPacketizer (bundle packing)                       │
│  - github.com/HabanaAI/tpc_llvm                             │
└─────────────────────────────────────────────────────────────┘
        ↓
┌─────────────────────────────────────────────────────────────┐
│  Gaudi Hardware                                              │
│  - MME: Matrix Multiply Engine (like TPU MXU)               │
│  - TPC: Tensor Processing Cores (VLIW vector units)         │
│  - DMA: Async memory transfers                               │
└─────────────────────────────────────────────────────────────┘
```

### What's Open Source vs Closed

| Component | Status | Location |
|-----------|--------|----------|
| **TPC LLVM Compiler** | ✅ Open | github.com/HabanaAI/tpc_llvm |
| **SynapseAI Core** | ✅ Open (reference only) | github.com/HabanaAI/SynapseAI_Core |
| **Graph Compiler (GC)** | ❌ Closed | Part of SynapseAI SDK |
| **PyTorch Bridge** | ❌ Closed | Part of habana_frameworks |

### SynapseAI Graph Compiler (GC) — The Fusion Engine

The Graph Compiler is the key component that makes fusion decisions. From official docs:

> "The Intel Gaudi graph compiler generates optimized binary code that implements the given model topology on Gaudi. It performs **operator fusion**, data layout management, parallelization, pipelining and memory management, as well as graph-level optimizations."

**What GC Does:**
1. **Operator Fusion** — Decides which ops to fuse (like XLA's `tpu_fusion`)
2. **Op Placement** — Routes to MME (matrix) or TPC (element-wise)
3. **Parallelization** — Distributes across multiple TPCs
4. **Pipelining** — Overlaps compute with DMA
5. **Memory Management** — Places tensors in HBM vs SRAM

### PyTorch Bridge Optimization Passes

Before reaching the Graph Compiler, the PyTorch Bridge applies its own passes:

```python
# From docs: "Various optimization passes are applied to the graph"
# - Fusion of ops that are beneficial for Gaudi
# - Optimal placement of permutations for channel last memory format
# - Identification of persistent, non-persistent and tensors with 
#   duplicate or aliased memory
```

### Architecture Awareness

The Graph Compiler is architecture-aware:
- **Gaudi 1** vs **Gaudi 2** vs **Gaudi 3** have different specs
- Different MME sizes, TPC counts, memory bandwidth
- GC optimizes based on target device

### Execution Modes

| Mode | How It Works | Graph Compilation |
|------|--------------|-------------------|
| **Eager + torch.compile** | Ops wrapped in graph, compiled once | Best of both |
| **Lazy Mode** (legacy) | Accumulates ops, compiles on `mark_step()` | Per-iteration overhead |
| **Pure Eager** | One op at a time | No fusion possible |

### Comparison: SynapseAI vs XLA

| Aspect | SynapseAI (Habana) | XLA (TPU/GPU) |
|--------|-------------------|---------------|
| **Graph IR** | SynapseAI Graph | HLO |
| **Fusion Pass** | Graph Compiler (closed) | `tpu_fusion` / `priority_fusion` |
| **Low-Level Compiler** | TPC LLVM (open) | LLO (closed) / LLVM (GPU) |
| **Architecture Aware** | Yes (Gaudi 1/2/3) | Yes (TPU v5e/v6, GPU sm_*) |
| **Cost Model** | Yes (closed) | Yes (GPU open, TPU closed) |

### Key Insight for Habana

**Fusion happens in Graph Compiler (GC)**, NOT in TPC LLVM.

TPC LLVM only sees individual kernels after GC has already decided:
- Which ops to fuse into one kernel
- Which ops to run on MME vs TPC
- Memory layout and data movement

This is the same pattern as TPU:
- **High-level**: GC (Habana) / HLO passes (TPU) → fusion decisions
- **Low-level**: TPC LLVM (Habana) / LLO (TPU) → instruction scheduling

### Location
```
xla/backends/gpu/transforms/priority_fusion.cc
xla/service/gpu/model/gpu_performance_model.cc
```

### Decision Logic

The fusion pass uses a **cost model** that estimates execution time:

```cpp
// From priority_fusion.cc
GpuPerformanceModel::RunTimes EstimateRunTimes(
    const HloInstruction* producer,
    const GpuHloCostAnalysis* cost_analysis,
    absl::Span<const HloInstruction* const> fused_consumers) {
  
  // Estimate time WITHOUT fusion
  EstimateRunTimeData producer_runtime = 
      EstimateRunTimeForInstruction(producer, cost_analysis);
  
  // Estimate time WITH fusion
  absl::Duration fused_runtime = EstimateRunTimeForFusion(
      producer, consumer, producer_runtime, consumer_runtime, cost_analysis);
  
  // Fusion is beneficial if fused < unfused
  return {unfused_time, fused_time};
}
```

### Fusion Types (kLoop vs kInput)

```cpp
// IsFusible() from priority_fusion.cc
bool IsFusible(const HloInstruction& instr) {
  // Element-wise operations are always fusible
  if (instr.IsElementwise()) {
    return true;
  }
  
  // These ops supported by elemental fusion:
  switch (instr.opcode()) {
    case HloOpcode::kReduce:
    case HloOpcode::kBroadcast:
    case HloOpcode::kConcatenate:
    case HloOpcode::kDynamicSlice:
    case HloOpcode::kPad:
    case HloOpcode::kReshape:
    case HloOpcode::kTranspose:
      return true;
    default:
      return false;
  }
}
```

### Why TPU Fused sub+exp+reduce

The cost model determined that:
1. **Memory traffic saved**: Avoid writing 8×1024 intermediate `exp_x` to HBM
2. **Recomputation cheaper**: Computing exp twice < storing + loading 32KB
3. **Register pressure OK**: Fits in TPU VRF (vector register file)

---

## LLVM Loop Fusion Pass

### Location
```
llvm/lib/Transforms/Scalar/LoopFuse.cpp
```

### Conditions for Fusion

```cpp
// From LoopFuse.cpp
// The necessary conditions for fusion are:
//    1. The loops must be adjacent (no statements between them)
//    2. The loops must be conforming (same iteration count)
//    3. The loops must be control flow equivalent
//    4. No negative distance dependencies

bool LoopFuser::canFuse(FusionCandidate& FC0, FusionCandidate& FC1) {
  // Check adjacency
  if (!areControlFlowEquivalent(FC0, FC1))
    return false;
  
  // Check trip counts
  if (FC0.getTripCount() != FC1.getTripCount())
    return false;
  
  // Check dependencies (SCEV or DA)
  if (hasNegativeDistanceDependencies(FC0, FC1))
    return false;
  
  return true;
}
```

### Why LLVM Didn't Fuse PTO-Style Softmax

1. **Stages are NOT adjacent loops** — they're separate function calls or blocks
2. **No loop structure visible** — PTO writes `whole_tile_op()` which LLVM sees as:
   ```llvm
   ; Stage 1
   for (i = 0; i < 1024; i++) max = max(max, x[i]);
   ; ← BARRIER: control flow, function call, etc.
   ; Stage 2
   for (i = 0; i < 1024; i++) exp_x[i] = exp(x[i] - max);
   ```
3. **Dependence prevents fusion** — Stage 2 depends on Stage 1's result (`max`)

---

## TPC/Habana: No Loop Fusion (Different Approach)

### What TPC Has

TPC doesn't have loop fusion at all! Instead, it has:

| Pass | File | Purpose |
|------|------|---------|
| `TPCHardwareLoops` | TPCHardwareLoops.cpp | Convert loops to HW loop instructions |
| `TPCSoftwareLoopPipelining` | TPCSoftwareLoopPipelining.cpp | Modulo scheduling within loops |
| `TPCMachineScheduler` | TPCMachineScheduler.cpp | VLIW instruction scheduling |
| `TPCVLIWPacketizer` | TPCVLIWPacketizer.cpp | Pack instructions into bundles |

### Why No Fusion?

TPC operates at a **lower level**:
- Input is already **kernel-level code** (single fused kernel)
- Graph-level fusion happens in **SynapseAI** (Habana's compiler stack above LLVM)
- LLVM just handles **instruction scheduling** within kernels

---

## Hexagon: Standard LLVM (No NPU Extensions)

Hexagon uses stock LLVM passes:
- `LoopFusion` exists but has strict requirements (see LLVM section)
- No custom fusion for AI workloads
- No tiling passes

### Why Hexagon Couldn't Fuse Softmax

Same as generic LLVM — the PTO-style stages don't meet adjacency/CFG requirements.

---

## The Real Comparison

### What We Want to Understand

| Question | XLA/TPU | TPC | LLVM |
|----------|---------|-----|------|
| **Who decides fusion?** | XLA cost model | SynapseAI (above LLVM) | LoopFuse pass |
| **What level?** | HLO (ops like `reduce`, `exp`) | Graph IR (above LLVM) | LLVM IR (loops) |
| **Cost model?** | Yes (memory BW, compute) | Yes (in SynapseAI) | No (rule-based) |
| **Handles recomputation?** | Yes (exp 2x cheaper than store) | Yes (in SynapseAI) | No |

### Key Insight

**The fusion decision happens at DIFFERENT levels:**

```
┌─────────────────────────────────────────────────────────────┐
│  Graph Level (XLA HLO, SynapseAI, TVM, etc.)               │
│  - Sees: reduce, exp, broadcast, div as OPERATIONS          │
│  - Can decide: "fuse sub+exp" based on cost model           │
│  - Has semantic knowledge: "exp is recomputable"            │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│  Loop Level (LLVM LoopFuse)                                 │
│  - Sees: for loops with load/store/compute                  │
│  - Can decide: "merge adjacent conforming loops"            │
│  - Limited: can't see semantic meaning of ops               │
└────────────────────────────┬────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────┐
│  Instruction Level (TPC, Hexagon packetizers)               │
│  - Sees: machine instructions                               │
│  - Can decide: "pack into VLIW bundle"                      │
│  - No fusion: just scheduling within one kernel             │
└─────────────────────────────────────────────────────────────┘
```

---

## Repos to Clone & Build for Testing

### 1. XLA (GPU fusion, open source)
```bash
git clone https://github.com/openxla/xla.git
# Key files:
# - xla/backends/gpu/transforms/priority_fusion.cc
# - xla/service/gpu/model/gpu_performance_model.cc
```

### 2. TPC LLVM (Habana, scheduling only)
```bash
git clone https://github.com/nicoryo/tpc-llvm.git  # or HabanaAI fork
# Key files:
# - llvm/lib/Target/TPC/TPCSoftwareLoopPipelining.cpp
# - llvm/lib/Target/TPC/TPCMachineScheduler.cpp
```

### 3. Standard LLVM (loop fusion)
```bash
git clone https://github.com/llvm/llvm-project.git
# Key file:
# - llvm/lib/Transforms/Scalar/LoopFuse.cpp
```

### 4. TVM (graph-level fusion, Python-friendly)
```bash
git clone https://github.com/apache/tvm.git
# Key files:
# - src/relay/transforms/fuse_ops.cc
# - src/tir/transforms/loop_fusion.cc
```

---

## What to Test

### Compile Same Softmax Through Each Stack

1. **XLA GPU**: Run JAX softmax, dump HLO passes, see fusion decisions
2. **TVM**: Write `te.compute()` softmax, check TIR fusion
3. **LLVM LoopFuse**: Write C loops, compile with `-mllvm -enable-loopfusion`
4. **TPC**: Write TPC-C kernel, compile with Gaudi SDK

### Compare Fusion Decisions

| Test Case | XLA | TVM | LLVM | TPC |
|-----------|-----|-----|------|-----|
| sub+exp | ✅ Fused | ✅ Fused | ❌ No | N/A (input already fused) |
| exp+reduce | ✅ Fused | ✅ Fused | ❌ Dep | N/A |
| broadcast+div | ✅ Fused | ✅ Fused | ❌ CFG | N/A |

---

## Next Steps

1. **Build XLA locally** and add debug prints to `priority_fusion.cc`
2. **Run softmax** and trace the `EstimateRunTimeForFusion()` calls
3. **Compare with TVM** `fuse_ops.cc` to see if similar cost model
4. **Write up findings** on what makes XLA/TVM fusion work vs LLVM's limitations

---

## XLA GPU/CPU: Open Source Cost Model (Tested on pto-b10!)

### Source Code Locations

```
xla/backends/gpu/transforms/priority_fusion.cc       # Main fusion pass
xla/service/gpu/model/gpu_performance_model.cc       # Cost model
xla/service/gpu/model/gpu_performance_model_base.cc  # Base calculations
xla/service/gpu/model/gpu_hlo_cost_analysis.cc       # FLOPs/bytes counting
```

### How to Dump HLO Passes

```python
import os
os.environ["XLA_FLAGS"] = (
    "--xla_dump_to=/tmp/xla_dump "
    "--xla_dump_hlo_as_text "
    "--xla_dump_hlo_pass_re=.* "
)
import jax
# ... your code
```

### Real Example: Softmax Fusion (Tested!)

**Before Optimization (4 separate stages):**
```
ENTRY %main.3 (x.1: f32[8,1024]) -> f32[8,1024] {
  %x.1 = f32[8,1024] parameter(0)
  %reduce_max.7 = f32[8] reduce(%x.1, %constant.3)      ; Stage 1
  %sub.7 = f32[8,1024] subtract(%x.1, %broadcast)       ; Stage 2
  %exp.1 = f32[8,1024] exponential(%sub.7)              ; Stage 2
  %reduce_sum.7 = f32[8] reduce(%exp.1, %constant.2)    ; Stage 3
  ROOT %div.7 = f32[8,1024] divide(%exp.1, %broadcast)  ; Stage 4
}
```

**After Optimization (fused):**
```
; Fusion 1: subtract + exp  ← FUSED!
%fused_computation.1 (param_0.2: f32[8,1024], param_1.3: f32[8]) -> f32[8,1024] {
  %sub.1 = f32[8,1024] broadcast(%param_1.3)
  %sub.0 = f32[8,1024] subtract(%param_0.2, %sub.1)
  ROOT %exp.0 = f32[8,1024] exponential(%sub.0)
}

; Fusion 2: broadcast + divide  ← FUSED!
%fused_computation (param_0: f32[8,1024], param_1.1: f32[8]) -> f32[8,1024] {
  %div.1 = f32[8,1024] broadcast(%param_1.1)
  ROOT %div.0 = f32[8,1024] divide(%param_0, %div.1)
}

ENTRY %main.3 {
  %wrapped_reduce = f32[8] fusion(...)                   ; reduce_max
  %subtract_exponential_fusion = f32[8,1024] fusion(...) ; sub+exp
  %wrapped_reduce.1 = f32[8] fusion(...)                 ; reduce_sum
  ROOT %broadcast_divide_fusion = f32[8,1024] fusion(...); broadcast+div
}
```

### XLA Fusion Decision Logic (from source)

```cpp
// From gpu_performance_model.cc - THE KEY DECISION!
GpuPerformanceModel::RunTimes EstimateRunTimes(...) {
  // Time WITHOUT fusion
  absl::Duration time_unfused =
      kKernelLaunchOverhead * (fused_consumers.size() + 1) +
      producer_runtime.exec_time;

  // Time WITH fusion (for each consumer)
  absl::Duration time_fused = kKernelLaunchOverhead * fused_consumers.size();
  for (auto fused_consumer : fused_consumers) {
    time_fused += EstimateRunTimeForFusion(producer, consumer, ...);
  }
  
  return {time_unfused, time_fused};  // Fusion wins if time_fused < time_unfused
}
```

### Cost Model Components (from source)

```cpp
// From gpu_performance_model_base.cc

// 1. Compute Time
absl::Duration compute_time = ComputeTime(device_info, flops, num_blocks, threads);

// 2. Memory Read Time (with cache heuristics!)
absl::Duration ReadTimeWithDRAMHeuristic(...) {
  float dram_bandwidth = device_info.memory_bandwidth() * utilization_rate;
  
  // Apply L1/L2 cache speedup if data fits
  if (n_bytes_net < device_info.l2_cache_size()) {
    rest_bandwidth *= kL2CacheSpeedup;  // ~2x faster
    if (n_bytes_net < device_info.l1_cache_size_per_SM() * core_count) {
      rest_bandwidth *= kL1CacheSpeedup;  // ~4x faster
    }
  }
  
  return Seconds(n_bytes_read_dram / dram_bandwidth) +
         Seconds(n_bytes_read_cache / rest_bandwidth);
}

// 3. Memory Write Time
absl::Duration write_time = Seconds(bytes_written / memory_bandwidth);

// 4. Combined Time (roofline-style: max of compute vs memory)
absl::Duration exec_time = CombineComputeAndMemoryAccessTime(
    compute_time, read_time + write_time);
```

### Key Cost Model Factors

| Factor | Source | Example Value |
|--------|--------|---------------|
| `memory_bandwidth` | `device_info` | 3.35 TB/s (H100) |
| `l2_cache_size` | `device_info` | 50 MB (H100) |
| `l1_cache_size_per_SM` | `device_info` | 256 KB |
| `core_count` | `device_info` | 132 SMs (H100) |
| `clock_rate_ghz` | `device_info` | 1.83 GHz |
| `fpus_per_core` | `device_info` | 128 |
| `kL2CacheSpeedup` | Constant | 2.0x |
| `kL1CacheSpeedup` | Constant | 4.0x |

### Why XLA Fused sub+exp But Not exp+reduce

| Operation Pair | Fused? | Reason |
|---------------|--------|--------|
| **sub + exp** | ✅ Yes | Both element-wise, same iteration space |
| **broadcast + div** | ✅ Yes | Both element-wise, producer feeds consumer directly |
| **exp + reduce_sum** | ❌ No | Different iteration patterns (elem-wise vs reduction) |
| **reduce_max + sub** | ❌ No | Reduction must complete before element-wise can start |

### Test It Yourself!

```bash
# On any machine with JAX installed:
export XLA_FLAGS="--xla_dump_to=/tmp/xla_dump --xla_dump_hlo_as_text --xla_dump_hlo_pass_re=.*"
python -c "
import jax.numpy as jnp
import jax

@jax.jit
def softmax(x):
    row_max = jnp.max(x, axis=-1, keepdims=True)
    exp_x = jnp.exp(x - row_max)
    return exp_x / jnp.sum(exp_x, axis=-1, keepdims=True)

x = jnp.ones((8, 1024))
softmax(x).block_until_ready()
"
# Check /tmp/xla_dump/*.txt for fusion decisions!
```
