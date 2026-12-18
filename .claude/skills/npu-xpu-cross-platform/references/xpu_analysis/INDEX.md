# XPU Analysis Index

Cross-platform analysis of AI accelerator compiler stacks, scheduling, and fusion strategies.

## Summary Documents

| Document | Description |
|----------|-------------|
| [NPU Compiler Fusion Summary](xla_gpu/npu_compiler_fusion_summary.md) | **Start here!** Why high-level fusion is essential for AI workloads |
| [Fusion & Scheduling Comparison](xla_gpu/fusion_scheduling_comparison.md) | Where fusion decisions happen across different vendors |

---

## By Platform

### XLA GPU (Open Source Reference)
*Best reference for NPU compiler design — fusion pass and cost model are open source*

| Document | Description |
|----------|-------------|
| [NPU Compiler Fusion Summary](xla_gpu/npu_compiler_fusion_summary.md) | Why tile-based AI needs high-level fusion, XLA GPU as reference |
| [Fusion & Scheduling Comparison](xla_gpu/fusion_scheduling_comparison.md) | XLA cost model source walkthrough, tested HLO dumps |

**Key Source Files:**
- `xla/backends/gpu/transforms/priority_fusion.cc` — Fusion pass
- `xla/service/gpu/model/gpu_performance_model.cc` — Cost model

---

### Google TPU
*HLO passes visible via dumps, LLO is closed source*

| Document | Description |
|----------|-------------|
| [TPU v5e Real Hardware Analysis](tpu/tpu_v5e_real_hardware_analysis.md) | Pass-by-pass HLO dumps from real TPU v5e |
| [TPU LLO Pipeline](tpu/tpu_llo_pipeline.md) | Low-Level Optimizer architecture |
| [XLA Softmax Fusion Analysis](tpu/xla_softmax_fusion_analysis.md) | How TPU fuses softmax stages |

**Test Scripts:**
- [tpu_softmax_analysis.py](tpu/tpu_softmax_analysis.py) — JAX softmax with HLO dump
- [tpu_pallas_softmax.py](tpu/tpu_pallas_softmax.py) — Pallas kernel example

**Key Findings:**
- Tile shape: `T(8, 128)` — 8 sublanes × 128 lanes
- TPU recomputes `exp()` twice rather than materializing intermediate
- Memory: 104KB total, no spills (vs Hexagon's 5KB spills)

---

### Intel Habana (Gaudi)
*TPC LLVM is open source, Graph Compiler is closed*

| Document | Description |
|----------|-------------|
| [Habana TPC Scheduling Deep Dive](habana/habana_tpc_scheduling_deep_dive.md) | TPCSoftwareLoopPipelining, TPCMachineScheduler analysis |
| [Habana TPC VLIW Scheduling](habana/habana_tpc_vliw_scheduling.md) | VLIW slot types, latency handling |

**Key Findings:**
- Graph Compiler (closed) makes fusion decisions
- TPC LLVM (open) only does instruction scheduling
- Has modulo scheduling (`TPCSoftwareLoopPipelining.cpp`)
- Non-deterministic latency handling with conservative static estimates

---

### Qualcomm Hexagon
*Full LLVM backend is open source, good for understanding VLIW*

| Document | Description |
|----------|-------------|
| [Hexagon vs TPC VLIW Scheduling](hexagon/hexagon_vs_tpc_vliw_scheduling.md) | Detailed comparison of slot types, latencies, bank conflicts |
| [Hexagon V73 Pass Analysis](hexagon/hexagon_v73_pass_analysis.md) | Complete pass-by-pass analysis with HVX |
| [Hexagon IR Stage Analysis](hexagon/hexagon_ir_stage_analysis.md) | LLVM IR → Machine IR → Packetizer |
| [Hexagon HVX Vectorization Examples](hexagon/hexagon_hvx_vectorization_examples.md) | V68 vs V73, when HVX kicks in |
| [Hexagon E2E Compilation Examples](hexagon/hexagon_e2e_compilation_examples.md) | eltwise_add, reduce_sum, broadcast_mul |
| [Hexagon Softmax Analysis](hexagon/hexagon_softmax_analysis.md) | Why LLVM can't fuse PTO-style stages |

**Key Findings:**
- V73 HVX: 32 floats per vector, 128-byte registers
- Latencies: `vL32Ub=3cy, vadd_sf=2cy, vS32Ub=1cy`
- Key passes: `hexagon-isel → hwloops → pipeliner → machine-scheduler → greedy → hexagon-packetizer`
- **LLVM cannot fuse producer-consumer loops** — no semantic knowledge

---

### NVIDIA GPU — Atomic / Coalescing (TileLang group_count)
*NV baseline for MoE group_count_kernel; GB10 coalescing and shared-atomic sensitivity*

| Document | Description |
|----------|-------------|
| [GPU Atomic Add Analysis](gpu_atomic_add/SKILL.md) | **Start here** for group_count GB10 baseline, elem/cycle, NCU sectors/request, Phase 2 single-block atomic |
| [README](gpu_atomic_add/README.md) | Human summary + reproduce commands |
| [Reference](gpu_atomic_add/reference.md) | Kernel excerpt, metric notes, TILEKERNELS_ROOT |

**Bundled scripts:** `gpu_atomic_add/phase1/microbench.py`, `profile_patterns.py`, `phase2/single_block_atomic.py`

**Key findings (GB10, topk=8):**
- End-to-end ~30 elem/cycle; expert pattern insensitive
- Global load stride (topk=8) ~7.9× worse than contiguous; NCU 32 sectors/request
- Phase 2 `grid=1×128`: shared atomic spread not sensitive

---

### NVIDIA GPU — PTX/SASS FP32 Division
*Fast reciprocal-multiply vs IEEE-compatible division lowering*

| Document | Description |
|----------|-------------|
| [GPU PTX Division](gpu_ptx_div/README.md) | Repro harness for `--use_fast_math`, `__fdividef`, `__fdiv_rn`, PTX, SASS, and ULP checks |
| [Skill](gpu_ptx_div/SKILL.md) | Quick commands and expected instruction patterns |

**Key expectations:**
- Fast divide: approximate reciprocal (`MUFU.RCP`) plus `FMUL`, commonly about 2-4 ulp for ordinary normalized FP32 inputs
- IEEE divide: reciprocal seed plus `FFMA`/`FMUL` refinement and correction, targeting correctly rounded FP32, within 0.5 ulp of the exact quotient

---

### TileLang
*TVM-based tile DSL for GPU kernels; useful as comparison point for PyPTO tile model*

| Document | Description |
|----------|-------------|
| [TileLang Compiler Analysis](tilelang/tilelang_compiler_analysis.md) | Full pipeline: TileLang DSL → TVM TIR → PTX; online_softmax walkthrough |
| [Layout Conformance](tilelang/layout_conformance.md) | Fragment/shared memory layout rules |
| [Layout Reduce Analysis](tilelang/layout_reduce_analysis.md) | Reduction pattern lowering |
| [Mixed Precision Analysis](tilelang/mixed_precision_analysis.md) | FP16/BF16/FP8 mixed-precision patterns |
| [Register Fusion Analysis](tilelang/register_fusion_analysis.md) | When ops stay in registers vs spill |
| [Source-to-Source Evolution](tilelang/source_to_source_evolution.md) | DSL version changes |

**Key Findings:**
- Tile shape: `T.alloc_fragment([BN], dtype)` — fragment stays in registers
- Uses TVM `T.Kernel(M, threads=128)` — explicit thread-block control
- Reference comparison for PyPTO vs GPU tiling strategies

---

### NVIDIA CuTeDSL
*Python DSL wrapping CUTLASS for fine-grained CUDA kernel authoring*

| Document | Description |
|----------|-------------|
| [CuTeDSL Library Patterns](cutedsl/cutedsl_library_patterns.md) | Multi-dtype polymorphism, branch handling, dynamic shape support |

---

### Huawei AscendNPU-IR
*MLIR-based IR for Ascend NPU operator compilation; bridges Torch-MLIR/Triton to hardware*

| Document | Description |
|----------|-------------|
| [AscendNPU-IR Overview](AscendNPU-IR/README.md) | Multi-level abstraction: Linalg → HFusion dialect → hardware; correlation with AscendC |
| [Triton → Ascend Translation](AscendNPU-IR/triton_ascend_translation.md) | Triton kernel patterns translated to Ascend IR |

**Key Findings:**
- HFusion dialect makes hardware-aware fusion decisions (analogous to XLA HLO fusion)
- Supports Torch-MLIR, Triton, and TileLang as frontend layers
- Directly relevant for understanding where PyPTO fits in the Ascend compiler stack

---

## Key Insights Across Platforms

### Where Fusion Happens

| Vendor | High-Level (Fusion) | Low-Level (Scheduling) | Open Source? |
|--------|--------------------|-----------------------|--------------|
| **XLA GPU** | HLO `priority_fusion` | LLVM PTX | ✅ Fusion OPEN |
| **XLA TPU** | HLO `tpu_fusion` | LLO | ❌ Both closed |
| **Habana** | Graph Compiler | TPC LLVM | ❌ Fusion closed |
| **Hexagon** | N/A (no fusion) | LLVM Hexagon | ✅ Scheduling OPEN |
| **TileLang** | TVM TIR transforms | TVM CodeGen | ✅ OPEN |
| **AscendNPU-IR** | HFusion dialect | CANN codegen | ❌ Closed |
| **CuTeDSL** | User-directed (Python) | CUTLASS | ✅ OPEN |

### The Pattern

```
High-Level IR (HLO, Graph IR)     ← FUSION DECISIONS (architecture-aware)
         ↓
Low-Level IR (LLVM, LLO, TPC)     ← SCHEDULING DECISIONS (register alloc, VLIW)
         ↓
Hardware
```

### Why LLVM Can't Do NPU Fusion

Tested with PTO-style softmax on Hexagon:
- Dynamic size: Separate loops, no fusion
- Fixed size 4×128: **5KB stack spills** — full unroll disaster

LLVM lacks:
- Loop tiling transforms
- Memory hierarchy modeling (L1/L2/HBM)
- Semantic knowledge of ops
- Cross-stage dependency analysis

---

## Test Commands

### XLA GPU HLO Dump
```bash
export XLA_FLAGS="--xla_dump_to=/tmp/xla_dump --xla_dump_hlo_as_text --xla_dump_hlo_pass_re=.*"
python -c "
import jax.numpy as jnp
import jax
@jax.jit
def softmax(x):
    return jax.nn.softmax(x, axis=-1)
softmax(jnp.ones((8, 1024))).block_until_ready()
"
```

### Hexagon LLVM Compilation
```bash
clang -target hexagon -mcpu=hexagonv73 -mhvx=v73 -mhvx-length=128B \
      -O3 -ffast-math -S -o output.s input.c
```

### TPU v5e (requires GCP)
```bash
gcloud compute tpus tpu-vm create test --zone=us-west4-a --accelerator-type=v5litepod-1 --version=tpu-ubuntu2204-base
```

---

## Repository Structure

```
xpu_analysis/
├── INDEX.md                 # This file
├── xla_gpu/                 # XLA GPU (open source reference)
│   ├── npu_compiler_fusion_summary.md
│   └── fusion_scheduling_comparison.md
├── tpu/                     # Google TPU
│   ├── tpu_v5e_real_hardware_analysis.md
│   ├── tpu_llo_pipeline.md
│   ├── xla_softmax_fusion_analysis.md
│   ├── tpu_softmax_analysis.py
│   └── tpu_pallas_softmax.py
├── habana/                  # Intel Habana/Gaudi
│   ├── habana_tpc_scheduling_deep_dive.md
│   └── habana_tpc_vliw_scheduling.md
├── hexagon/                 # Qualcomm Hexagon
│   ├── hexagon_vs_tpc_vliw_scheduling.md
│   ├── hexagon_v73_pass_analysis.md
│   ├── hexagon_ir_stage_analysis.md
│   ├── hexagon_hvx_vectorization_examples.md
│   ├── hexagon_e2e_compilation_examples.md
│   └── hexagon_softmax_analysis.md
├── gpu_atomic_add/          # NVIDIA GPU: group_count coalescing / atomic sensitivity (GB10)
│   ├── SKILL.md
│   ├── README.md
│   ├── reference.md
│   ├── phase1/              # microbench + NCU harness + results
│   └── phase2/              # single-block shared atomic isolation
├── tilelang/                # TileLang (TVM-based tile DSL for GPU kernels)
│   ├── tilelang_compiler_analysis.md  — TileLang DSL → TVM TIR → PTX compilation pipeline
│   ├── layout_conformance.md
│   ├── layout_reduce_analysis.md
│   ├── mixed_precision_analysis.md
│   ├── register_fusion_analysis.md
│   ├── source_to_source_evolution.md
│   └── passes/
├── cutedsl/                 # CuTeDSL (NVIDIA Python DSL for CUTLASS)
│   └── cutedsl_library_patterns.md  — multi-dtype polymorphism, branching, dynamic shapes
└── AscendNPU-IR/            # Huawei AscendNPU-IR (MLIR-based Ascend operator IR)
    ├── README.md            — Architecture overview; HFusion dialect, multi-level abstraction
    └── triton_ascend_translation.md  — Triton → Ascend IR translation patterns
```
