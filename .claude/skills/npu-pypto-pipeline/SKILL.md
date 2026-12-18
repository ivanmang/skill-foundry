---
name: npu-pypto-pipeline
description: >
  PyPTO-to-PTOAS compiler pipeline: the E2E stage flow, ExpandMixedKernel AIV coloring, PA4 paged-attention passes, bufid/cube sync analysis, pass dump examples, loop pipelining, memory-model comparison, and the TPU-LLO vs PyPTO CV pipeline comparison. Use when the compiler's transformations (not the kernel) are under analysis. Not for PyPTO operator development workflows (skill:pypto-op-orchestrator).
relations:
  composes_with: [pypto-op-orchestrator]
license: See references/LICENSE
category: npu-uarch
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 89e45e607fd20415e963c775d676372634a268e28035ae2d44d5156c5e918a25
---

# npu-pypto-pipeline

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

PyPTO-to-PTOAS compiler pipeline: the E2E stage flow, ExpandMixedKernel AIV coloring, PA4 paged-attention passes, bufid/cube sync analysis, pass dump examples, loop pipelining, memory-model comparison, and the TPU-LLO vs PyPTO CV pipeline comparison. Use when the compiler's transformations (not the kernel) are under analysis. Not for PyPTO operator development workflows (skill:pypto-op-orchestrator).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/pypto/INDEX.md` | PyPTO 3.0 Analysis Index |
| `references/pypto/bufid-cube-sync.md` | Buffer-ID Sync for Cube Matmul Kernels |
| `references/pypto/expand_mixed_kernel_pass.md` | ExpandMixedKernel Pass |
| `references/pypto/memory_model_comparison.md` | PyPTO vs Triton vs CUDA Tile IR (cuTile): Memory Allocation & Pipeline Scheduling Comparison |
| `references/pypto/pa4_passes_analysis.md` | PyPTO PA4 (Paged Attention) Pass-by-Pass Analysis |
| `references/pypto/pass_dump_examples.md` | PyPTO → PTO-IR Compilation Pipeline (with Pass Dump Examples) |
| `references/pypto/ptoas-insert-sync-analysis.md` | PTOAS InsertSync Pass Analysis (A5 Architecture) |
| `references/pypto/ptoas_e2e_pipeline.md` | PyPTO → PTOAS End-to-End Compilation Pipeline Analysis |
| `references/pypto/pypto-ir-loop-pipeline.md` | PyPTO IR Compilation Pipeline Report |
| `references/pypto/test_cases/README.md` | Cube Matmul Preload Test Cases |
| `references/pypto/test_cases/cube_matmul_4buf_baseline.pto` | — |
| `references/pypto/test_cases/cube_preload_4buf_baseline.pto` | — |
| `references/pypto/test_cases/dumps/4buf_output.cpp` | — |
| `references/pypto/test_cases/dumps/4buf_sync_debug.log` | — |
| `references/pypto/test_cases/st_reference/CMakeLists.txt` | -------------------------------------------------------------------------------- |
| `references/pypto/test_cases/st_reference/README.md` | Cube Matmul 4-Buffer ST Reference |
| `references/pypto/test_cases/st_reference/cube_matmul_4buf_kernel.cpp` | — |
| `references/pypto/test_cases/st_reference/gen_data.py` | coding=utf-8 |
| `references/pypto/test_cases/st_reference/main.cpp` | — |
| `references/pypto/tpu_llo_vs_pypto_cv_pipeline.md` | TPU LLO vs PyPTO: Cube/Vector Pipeline Scheduling Comparison |

## Start here

Open `references/pypto/ptoas_e2e_pipeline.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
