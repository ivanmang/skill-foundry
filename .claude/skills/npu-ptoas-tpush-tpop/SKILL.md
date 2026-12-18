---
name: npu-ptoas-tpush-tpop
description: >
  PTO-AS backend and TPUSH/TPOP ring-buffer dataflow: the ISA design plus next-gen BMU and ST variants, cluster-ID/CVID mapping, pass analysis over IR dumps, shape sweeps, the e2e incore regression, and the testcase generator. Use when the compiler backend, dataflow path, or ID mapping is the subject. Not for VMI/CA metrics (npu-vmi-performance, npu-ca-instruction-breakdown).
relations:
  composes_with: [npu-pypto-pipeline]
license: See references/LICENSE
category: npu-uarch
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 0e0ff5c202145736b4c2c26c4f84dad70b769b59a0ba56c4d0f010d6a5860fcc
---

# npu-ptoas-tpush-tpop

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

PTO-AS backend and TPUSH/TPOP ring-buffer dataflow: the ISA design plus next-gen BMU and ST variants, cluster-ID/CVID mapping, pass analysis over IR dumps, shape sweeps, the e2e incore regression, and the testcase generator. Use when the compiler backend, dataflow path, or ID mapping is the subject. Not for VMI/CA metrics (npu-vmi-performance, npu-ca-instruction-breakdown).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/pto-as/INDEX.md` | PTO-AS (PTO Assembler/Backend) Index |
| `references/pto-as/tpush_tpop_isa_design.md` | Enhanced TPUSH/TPOP ISA Design for Intra-Cluster Function Group Data Communication |
| `references/pto-as/tpush_tpop_next_gen_bmu.md` | Next-Gen BMU Design: Dynamic Slot Allocation for TPUSH/TPOP |
| `references/pto-as/tpush_tpop_st.md` | TPushPop ST Development Process |
| `references/pto-as/appendix_cluster_id_mapping.md` | Appendix: Cluster ID Mapping and Core Architecture Assumptions |
| `references/pto-as/ptoas-e2e-incore-regression.md` | PTOAS E2E Incore Regression |
| `references/pto-as/generate_testcase.py` | Copyright (c) 2026 Huawei Technologies Co., Ltd. |
| `references/pto-as/pass-analysis/README.md` | PTO-AS Pass Analysis |
| `references/pto-as/pass-analysis/ir-dumps/01_plan_memory_nested_loops/README.md` | Case 01: Plan Memory - Nested Loops |
| `references/pto-as/pass-analysis/ir-dumps/01_plan_memory_nested_loops/full_ir_dump.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/01_plan_memory_nested_loops/input.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/01_plan_memory_nested_loops/output.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/02_plan_memory_reuse_sequential/README.md` | Case 02: Plan Memory - Sequential Reuse |
| `references/pto-as/pass-analysis/ir-dumps/02_plan_memory_reuse_sequential/full_ir_dump.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/02_plan_memory_reuse_sequential/input.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/02_plan_memory_reuse_sequential/output.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/03_left_blayout_parser_a5/README.md` | Case 03: Left BLayout Parser (A5) |
| `references/pto-as/pass-analysis/ir-dumps/03_left_blayout_parser_a5/full_ir_dump.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/03_left_blayout_parser_a5/input.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/03_left_blayout_parser_a5/output.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/04_insert_sync_level3/README.md` | Case 04: Insert Sync (Level 3) |
| `references/pto-as/pass-analysis/ir-dumps/04_insert_sync_level3/full_ir_dump.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/04_insert_sync_level3/input.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/04_insert_sync_level3/output.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/README.md` | Case 05: Left BLayout — A3 vs A5 Architecture Comparison |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/full_ir_dump_a3.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/full_ir_dump_a5.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/input_a3.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/input_a5.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/output_a3.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/05_left_blayout_a3_vs_a5/output_a5.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/README.md` | Case 06: Matmul Data Path — A3 vs A5 Layout |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/full_ir_dump_a3.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/full_ir_dump_a5.txt` | — |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/input.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/matmul_simple.pto` | — |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/output_a3.cce` | — |
| `references/pto-as/pass-analysis/ir-dumps/06_matmul_a3_vs_a5/output_a5.cce` | — |
| `references/pto-as/shape-sweep/README.md` | Shape-Sweep Harness for VMI/VF Baseline |
| `references/pto-as/shape-sweep/gen_dsl_grid.py` | cols>VL only works if the DSL case uses vload(size=COLS) (VMI tiles) |
| `references/pto-as/shape-sweep/gen_final_report.py` | IPC: cap at 2.0 (architectural max; values >2.0 are a metric artifact where |
| `references/pto-as/shape-sweep/results/regression-report-ecs-20260803_125728.md` | VMI/CCE Performance Analysis — Shape Variation & Bound Classification |
| `references/pto-as/shape-sweep/run_regression.sh` | ============================================================================ |
| `references/pto-as/shape-sweep/sweep_host.sh` | ============================================================================ |
| `references/pto-as/shape-sweep/theory_predict.py` | SLIDE is EXQ0-only (no dual-issue); LNEXP thpt=4 fp32 / 8 fp16 |
| `references/pto-as/shape-sweep/update_skills.py` | cases |

## Start here

Open `references/pto-as/tpush_tpop_isa_design.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
