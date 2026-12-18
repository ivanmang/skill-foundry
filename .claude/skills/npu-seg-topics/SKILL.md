---
name: npu-seg-topics
description: >
  Segment-stack deep dives: FA4 computation flow and control, TPipe local-FIFO reuse, TPUSH-FIXP feature analysis, the PTO hardware-design summary, PyPTO stack overviews (incl. the Qwen studies' pass analyses and regression notes), and the HKSeg keynote. Use when the seg-stack internals (FA4/TPipe/TPUSH) are what matters. Not for kernel-writing patterns (npu-vf-patterns). Generated compiler dumps (passes_dump, pto kernels) stay in the source repo.
relations:
  composes_with: [npu-ptoas-tpush-tpop, npu-pypto-pipeline]
license: See references/LICENSE
category: npu-studies
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 58eea96714fac54f0ac8cb5cf41d23ff99bd54fde41c48e51665d01b87ffc076
---

# npu-seg-topics

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Segment-stack deep dives: FA4 computation flow and control, TPipe local-FIFO reuse, TPUSH-FIXP feature analysis, the PTO hardware-design summary, PyPTO stack overviews (incl. the Qwen studies' pass analyses and regression notes), and the HKSeg keynote. Use when the seg-stack internals (FA4/TPipe/TPUSH) are what matters. Not for kernel-writing patterns (npu-vf-patterns). Generated compiler dumps (passes_dump, pto kernels) stay in the source repo.

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/seg_topics/FA4_computation_flow_and_control.md` | FA4 on Ascend 950PR (A5): Computation Flow, Conditional Rescale, and Cross-Core Control |
| `references/seg_topics/a5-tpipe-local-fifo-reuse.md` | A5 `TPipe` Local FIFO Reuse Analysis |
| `references/seg_topics/a5-tpush-fixp-features-analysis.md` | A5 `TMOV(L0C->UB)` FIXP Feature Analysis for `TPipe` / `TPUSH` / `TPOP` |
| `references/seg_topics/pto_hardware_design_summary.md` | PTO Hardware Design Summary |
| `references/seg_topics/hkseg-keynote-0410.txt` | — |
| `references/seg_topics/fa4_msprof_pipeline_correlation.svg` | — |
| `references/seg_topics/tpush_tpop_overview.pptx` | — |
| `references/seg_topics/vf_fusion_performance_v1.pptx` | — |
| `references/seg_topics/pypto_stack_overview/00_top_level.mmd` | — |
| `references/seg_topics/pypto_stack_overview/00_top_level.png` | — |
| `references/seg_topics/pypto_stack_overview/01_stack_passes.mmd` | — |
| `references/seg_topics/pypto_stack_overview/01_stack_passes.png` | — |
| `references/seg_topics/pypto_stack_overview/01_stack_simple.mmd` | — |
| `references/seg_topics/pypto_stack_overview/01_stack_simple.png` | — |
| `references/seg_topics/pypto_stack_overview/02_pypto_frontend.mmd` | — |
| `references/seg_topics/pypto_stack_overview/02_pypto_frontend.png` | — |
| `references/seg_topics/pypto_stack_overview/03_ptoas_passes.mmd` | — |
| `references/seg_topics/pypto_stack_overview/03_ptoas_passes.png` | — |
| `references/seg_topics/pypto_stack_overview/04_hardware_mapping.mmd` | — |
| `references/seg_topics/pypto_stack_overview/04_hardware_mapping.png` | — |
| `references/seg_topics/pypto_stack_overview/05_b1_flow.mmd` | — |
| `references/seg_topics/pypto_stack_overview/05_b1_flow.png` | — |
| `references/seg_topics/pypto_stack_overview/06_levels.mmd` | — |
| `references/seg_topics/pypto_stack_overview/06_levels.png` | — |
| `references/seg_topics/pypto_stack_overview/07_cluster.mmd` | — |
| `references/seg_topics/pypto_stack_overview/07_cluster.png` | — |
| `references/seg_topics/pypto_stack_overview/08_pass_simple.mmd` | — |
| `references/seg_topics/pypto_stack_overview/08_pass_simple.png` | — |
| `references/seg_topics/pypto_stack_overview/11_info_flow.mmd` | — |
| `references/seg_topics/pypto_stack_overview/11_info_flow.png` | — |
| `references/seg_topics/pypto_stack_overview/README.md` | PyPTO Stack Overview |
| `references/seg_topics/pypto_stack_overview/diagrams/01_stack_overview.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/01_stack_overview.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/02_pypto_schedule_api.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/02_pypto_schedule_api.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/03_pattern_detection.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/03_pattern_detection.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/04_tile_split_assembly.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/04_tile_split_assembly.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/05_incore_nonincore.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/05_incore_nonincore.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/06_cube_vector_split.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/06_cube_vector_split.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/07_vf_fusion_micro_api.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/07_vf_fusion_micro_api.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/08_pass_pipeline.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/08_pass_pipeline.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/09_e2e_sequence.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/09_e2e_sequence.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3b_memory_layout.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3b_memory_layout.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3b_tile_complete.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3b_tile_grid.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3b_tile_grid.png` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3e_attention_flow.mmd` | — |
| `references/seg_topics/pypto_stack_overview/diagrams/a3e_attention_flow.png` | — |
| `references/seg_topics/pypto_stack_overview/examples/test_expand_mixed.py` | Set backend first - must be Ascend950 for ExpandMixedKernel |
| `references/seg_topics/pypto_stack_overview/pypto_qwen3_lowering.md` | PyPTO → PTO → CPU Sim: Qwen3 Lowering Deep Dive |
| `references/seg_topics/pypto_stack_overview/pypto_stack_overview.md` | PyPTO Stack Overview |
| `references/seg_topics/pypto_stack_overview/pypto_stack_overview_v22.pptx` | — |
| `references/seg_topics/pypto_stack_overview_qwen_study/README.md` | PyPTO Stack Overview — Qwen3 Decode Study |
| `references/seg_topics/pypto_stack_overview_qwen_study/incore5_pass_analysis.md` | PyPTO Compiler Passes — Deep Dive: `incore_5` (Decode Attention) |
| `references/seg_topics/pypto_stack_overview_qwen_study/regression_skill.md` | regression_skill.md — PyPTO Qwen3 E2E Regression Workflow |
| `references/seg_topics/pypto_stack_overview_qwen_study/regression_2026-05-10/README.md` | pyPTO Qwen3-32B Decode Regression — 2026-05-10 |
| `references/seg_topics/pypto_stack_overview_qwen_study_0511/README.md` | PyPTO Qwen3 Regression — A5 (Ascend 950) |
| `references/seg_topics/pypto_stack_overview_qwen_study_0511/incore5_pass_analysis.md` | PyPTO Compiler Passes — Deep Dive: `incore_5` (Decode Attention) |
| `references/seg_topics/pypto_stack_overview_qwen_study_0511/regression_skill.md` | regression_skill.md — PyPTO Qwen3 E2E Regression Workflow |
| `references/seg_topics/pypto_stack_overview_qwen_study_0511/regression_2026-05-10/README.md` | pyPTO Qwen3-32B Decode Regression — 2026-05-10 |

## Start here

Open `references/seg_topics/FA4_computation_flow_and_control.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
