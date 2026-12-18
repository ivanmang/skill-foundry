---
name: npu-tile-model
description: >
  Generic tile programming model analysis: frontend IR, compiler passes, hardware lowering, algorithms, and case studies — the design space of tile-based programming models beyond PTO. Use when reasoning about tile-IR design decisions generically. Not for PTO-ISA specifics (npu-pto-isa-reference).
license: See references/LICENSE
category: npu-studies
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 01a72464273a89b2c073e7a97685ba8c65954809f8613eda95d859fe44482279
---

# npu-tile-model

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Generic tile programming model analysis: frontend IR, compiler passes, hardware lowering, algorithms, and case studies — the design space of tile-based programming models beyond PTO. Use when reasoning about tile-IR design decisions generically. Not for PTO-ISA specifics (npu-pto-isa-reference).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/tile_programming_model_analysis/01_frontend_ir/INDEX.md` | Tile Programming Model Analysis |
| `references/tile_programming_model_analysis/01_frontend_ir/dynamic_shapes_and_schedules.md` | Dynamic Shapes, Schedules, and Runtime Adaptation |
| `references/tile_programming_model_analysis/01_frontend_ir/per_element_control_flow.md` | Per-Element Control Flow in AI/NN Workloads |
| `references/tile_programming_model_analysis/02_compiler_passes/tile_aware_compiler_stacks.md` | Compiler Stacks for Tile-Aware Scheduling |
| `references/tile_programming_model_analysis/02_compiler_passes/why_tiles_are_better.md` | Why Tile Representation is Better |
| `references/tile_programming_model_analysis/03_hardware_lowering/simd_simt_vliw_comparison.md` | Hardware Lowering: SIMD, SIMT, VLIW Comparison |
| `references/tile_programming_model_analysis/03_hardware_lowering/sync_mechanisms.md` | Hardware Synchronization Mechanisms |
| `references/tile_programming_model_analysis/04_algorithms/key_algorithms.md` | Key Algorithms in Tile Compilers |
| `references/tile_programming_model_analysis/05_case_studies/tile_dsls.md` | Case Study: Tile-Based DSLs |
| `references/tile_programming_model_analysis/INDEX.md` | Tile Programming Model Analysis |

## Start here

Open `references/tile_programming_model_analysis/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
