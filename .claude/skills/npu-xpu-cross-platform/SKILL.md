---
name: npu-xpu-cross-platform
description: >
  Cross-platform compiler and accelerator analysis: XLA GPU, TPU, Habana, Hexagon, TileLang, CuTeDSL, and AscendNPU-IR stack comparisons, plus the GPU atomic-add and PTX-div studies. Use when an Ascend design decision should be informed by how other accelerator stacks solved the same problem. Not for Ascend kernel authoring or measurement.
relations:
  similar_to: [npu-tile-model]
license: See references/LICENSE
category: npu-studies
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 74a2e88eda24d56b6b8dd5ba7302a7242acaeaadb00f2f0e5e604ee49c17cf59
---

# npu-xpu-cross-platform

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Cross-platform compiler and accelerator analysis: XLA GPU, TPU, Habana, Hexagon, TileLang, CuTeDSL, and AscendNPU-IR stack comparisons, plus the GPU atomic-add and PTX-div studies. Use when an Ascend design decision should be informed by how other accelerator stacks solved the same problem. Not for Ascend kernel authoring or measurement.

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/xpu_analysis/AscendNPU-IR/README.md` | AscendNPU-IR Analysis Report |
| `references/xpu_analysis/AscendNPU-IR/triton_ascend_translation.md` | Triton-Ascend: TTIR → AscendNPU-IR Translation |
| `references/xpu_analysis/INDEX.md` | XPU Analysis Index |
| `references/xpu_analysis/cutedsl/cutedsl_library_patterns.md` | CuTeDSL Library-Level Patterns: Polymorphism, Branching & Dynamic Shapes |
| `references/xpu_analysis/gpu_atomic_add/README.md` | GPU Atomic Add — group_count sensitivity (GB10) |
| `references/xpu_analysis/gpu_atomic_add/SKILL.md` | GPU Atomic Add / group_count Analysis |
| `references/xpu_analysis/gpu_atomic_add/phase1/_tilekernels.py` | Default: sibling of npu_skills checkout (e.g. ~/TileKernels). |
| `references/xpu_analysis/gpu_atomic_add/phase1/microbench.py` | --------------------------------------------------------------------------- |
| `references/xpu_analysis/gpu_atomic_add/phase1/profile_patterns.py` | — |
| `references/xpu_analysis/gpu_atomic_add/phase1/results/gb10_microbench.txt` | — |
| `references/xpu_analysis/gpu_atomic_add/phase1/results/launch_config.txt` | — |
| `references/xpu_analysis/gpu_atomic_add/phase1/results/ncu_pattern_comparison.txt` | — |
| `references/xpu_analysis/gpu_atomic_add/phase2/results/gb10_single_block.txt` | — |
| `references/xpu_analysis/gpu_atomic_add/phase2/single_block_atomic.py` | align(256, 128) = 256 slots, same as group_count_kernel shared buffer |
| `references/xpu_analysis/gpu_atomic_add/reference.md` | Reference — GPU atomic / group_count analysis |
| `references/xpu_analysis/gpu_ptx_div/README.md` | GPU PTX Division — fast reciprocal-multiply vs IEEE mode |
| `references/xpu_analysis/gpu_ptx_div/SKILL.md` | GPU PTX Division Skill |
| `references/xpu_analysis/gpu_ptx_div/div_modes.cu` | — |
| `references/xpu_analysis/gpu_ptx_div/inspect_div.py` | — |
| `references/xpu_analysis/gpu_ptx_div/results/README.md` | Results |
| `references/xpu_analysis/gpu_ptx_div/results/disasm_report_sm_121.md` | FP32 division disassembly report — GB10 `sm_121` |
| `references/xpu_analysis/gpu_ptx_div/results/div_fast_sm_121.ptx` | — |
| `references/xpu_analysis/gpu_ptx_div/results/div_fast_sm_121.sass` | — |
| `references/xpu_analysis/gpu_ptx_div/results/div_ieee_sm_121.ptx` | — |
| `references/xpu_analysis/gpu_ptx_div/results/div_ieee_sm_121.sass` | — |
| `references/xpu_analysis/gpu_ptx_div/results/summary_sm_121.txt` | fast mode |
| `references/xpu_analysis/gpu_ptx_div/results/ulp_sm_121.txt` | fast executable |
| `references/xpu_analysis/habana/habana_tpc_scheduling_deep_dive.md` | Habana TPC Scheduling Deep Dive |
| `references/xpu_analysis/habana/habana_tpc_vliw_scheduling.md` | Habana TPC LLVM VLIW Scheduling Analysis |
| `references/xpu_analysis/hexagon/hexagon_e2e_compilation_examples.md` | Hexagon VLIW Compilation: End-to-End Examples |
| `references/xpu_analysis/hexagon/hexagon_hvx_vectorization_examples.md` | Hexagon HVX Vectorization: E2E Examples |
| `references/xpu_analysis/hexagon/hexagon_ir_stage_analysis.md` | Hexagon VLIW Compilation: IR Stage Analysis for AI Workloads |
| `references/xpu_analysis/hexagon/hexagon_softmax_analysis.md` | Hexagon Softmax Compilation Analysis: PTO-Style Stages vs Fused |
| `references/xpu_analysis/hexagon/hexagon_v73_pass_analysis.md` | Hexagon V73 HVX Compilation: Pass-by-Pass IR Analysis |
| `references/xpu_analysis/hexagon/hexagon_vs_tpc_vliw_scheduling.md` | Hexagon vs TPC VLIW Scheduling: Deep Architecture Analysis |
| `references/xpu_analysis/tilelang/layout_conformance.md` | TileLang Layout Conformance: Tile→Thread Mapping Rules |
| `references/xpu_analysis/tilelang/layout_reduce_analysis.md` | TileLang Layout & Reduce Lowering: How Register Fusion is Determined |
| `references/xpu_analysis/tilelang/mixed_precision_analysis.md` | TileLang Mixed Precision & Quantization Analysis |
| `references/xpu_analysis/tilelang/passes/000_initial.txt` | Pass 0: initial |
| `references/xpu_analysis/tilelang/passes/008_LayoutInference.txt` | Pass 8: LayoutInference |
| `references/xpu_analysis/tilelang/passes/009_LowerTileOp.txt` | Pass 9: LowerTileOp |
| `references/xpu_analysis/tilelang/passes/021_PipelinePlanning.txt` | Pass 21: PipelinePlanning |
| `references/xpu_analysis/tilelang/passes/024_Simplify_3.txt` | Pass 24: Simplify_3 |
| `references/xpu_analysis/tilelang/passes/026_FlattenBuffer.txt` | Pass 26: FlattenBuffer |
| `references/xpu_analysis/tilelang/passes/029_VectorizeLoop.txt` | Pass 29: VectorizeLoop |
| `references/xpu_analysis/tilelang/passes/030_StorageRewrite.txt` | Pass 30: StorageRewrite |
| `references/xpu_analysis/tilelang/passes/032_UnrollLoop.txt` | Pass 32: UnrollLoop |
| `references/xpu_analysis/tilelang/passes/040_LowerThreadAllreduce.txt` | Pass 40: LowerThreadAllreduce |
| `references/xpu_analysis/tilelang/passes/045_MergeSharedMemoryAllocations.txt` | Pass 45: MergeSharedMemoryAllocations |
| `references/xpu_analysis/tilelang/passes/final_tir.txt` | Final TIR (before CUDA codegen) |
| `references/xpu_analysis/tilelang/register_fusion_analysis.md` | TileLang Register Fusion Analysis |
| `references/xpu_analysis/tilelang/source_to_source_evolution.md` | TileLang Softmax: Source-to-Source Pass Evolution |
| `references/xpu_analysis/tilelang/tilelang_compiler_analysis.md` | TileLang Compiler Stack Analysis |
| `references/xpu_analysis/tpu/tpu_dependent_add_forwarding_ubm.md` | TPU dependent-add forwarding microbenchmark (offline compile) |
| `references/xpu_analysis/tpu/tpu_large_softmax.py` | Large tensor: 128 rows x 8192 cols |
| `references/xpu_analysis/tpu/tpu_large_tensor_tiling_analysis.md` | TPU Tiling & Scheduling: Pass-by-Pass Analysis |
| `references/xpu_analysis/tpu/tpu_llo_pipeline.md` | TPU Pallas → LLO Compilation Pipeline |
| `references/xpu_analysis/tpu/tpu_llo_push_pop_analysis.md` | TPU LLO Push/Pop Instruction Insertion Analysis |
| `references/xpu_analysis/tpu/tpu_pallas_softmax.py` | TPU Pallas Softmax - Explicit Tile Programming |
| `references/xpu_analysis/tpu/tpu_softmax_analysis.py` | TPU v5e Softmax Compilation Analysis |
| `references/xpu_analysis/tpu/tpu_v5e_real_hardware_analysis.md` | TPU v5e Softmax Compilation Analysis (Real Hardware) |
| `references/xpu_analysis/tpu/xla_softmax_fusion_analysis.md` | XLA Softmax Compilation Analysis: How XLA Fuses PTO-Style Stages |
| `references/xpu_analysis/xla_gpu/fusion_scheduling_comparison.md` | Fusion & Scheduling: Where Decisions Are Made |
| `references/xpu_analysis/xla_gpu/npu_compiler_fusion_summary.md` | NPU Compiler Stack: Why Higher-Level Fusion Passes Are Essential |

## Start here

Open `references/xpu_analysis/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
