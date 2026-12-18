---
name: npu-dv121-campaign
description: >
  DavidV121 (A6, NPU 9201) campaign record: a1-a6 performance, b1-b4 golden/timing/CV-sync/SO-hook verification, c1-c3 coverage/regression/VMI-vector, business ops, the e1 standardized pi-agent workflow, dead-loop and audit findings, plus bench, chains, and scripts. Use when prior A6 results should anchor new A6 work. Not for A5-to-A6 porting rules (skill:npu-a6-migration).
relations:
  composes_with: [npu-a6-migration]
license: See references/LICENSE
category: npu-studies
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: fd0f10411f335f9ab76fad198c56e98da4d43f8af18b3ac1d982acd675e6f3bf
---

# npu-dv121-campaign

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

DavidV121 (A6, NPU 9201) campaign record: a1-a6 performance, b1-b4 golden/timing/CV-sync/SO-hook verification, c1-c3 coverage/regression/VMI-vector, business ops, the e1 standardized pi-agent workflow, dead-loop and audit findings, plus bench, chains, and scripts. Use when prior A6 results should anchor new A6 work. Not for A5-to-A6 porting rules (skill:npu-a6-migration).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/dv121/INDEX.md` | DV121 Skills Index |
| `references/dv121/SKILL.md` | DV121 Router (E1) — Standardized Workflow & Pi Agent |
| `references/dv121/a1-moe-perf.md` | A1. MoE Performance Loop |
| `references/dv121/a2-ca-reverse.md` | A2. CA Model Reverse Engineering |
| `references/dv121/a3-roofline.md` | A3. Instruction Roofline |
| `references/dv121/a4-microbench.md` | A4. Microbenchmark Suite |
| `references/dv121/a5-simt-gpu-compare.md` | A5. NPU SIMT vs GPU Comparison |
| `references/dv121/a6-unified-perf.md` | A6. Unified Performance Analysis |
| `references/dv121/b1-golden.md` | B1. Python Golden Generation |
| `references/dv121/b2-timing.md` | B2. Timing Correlation |
| `references/dv121/b3-cv-sync.md` | B3. CV Sync Static Check |
| `references/dv121/b4-so-hook.md` | B4. .so Hook / Runtime Instrumentation |
| `references/dv121/bench/README.md` | DV121 Benchmark Container |
| `references/dv121/bench/baselines/2026-07-28_ptovmi.json` | — |
| `references/dv121/bench/config.json` | — |
| `references/dv121/bench/registry.json` | — |
| `references/dv121/c1-coverage.md` | C1. ISA Coverage & Minimization |
| `references/dv121/c2-regression.md` | C2. Yellow Zone & Daily Benchmark Regression |
| `references/dv121/c3-vmi-vector.md` | C3. VMI Vector Kernel Authoring |
| `references/dv121/chains/generate-operator.json` | — |
| `references/dv121/d1-d4-business-ops.md` | D1_D4. Business Operator Generation |
| `references/dv121/e1-standardized-workflow-pi-agent.md` | E1. Standardized Workflow & Pi Agent Skill |
| `references/dv121/e2-dead-loop.md` | E2. Dead-Loop Monitor (Wrapper-Level) |
| `references/dv121/e3-audit.md` | E3. Agent Audit |
| `references/dv121/scripts/bench_registry.py` | --- paths ----------------------------------------------------------------- |
| `references/dv121/scripts/daily_regression.sh` | DV121 daily benchmark regression — the full "baseline everyday + regression" loop. |
| `references/dv121/scripts/dispatch.py` | Single (stateless) |
| `references/dv121/scripts/generate.py` | Or as a deterministic sequence (wrapper-orchestrated, reliable skill loading): |
| `references/dv121/scripts/run_ptoisa.py` | gtest markers |

## Start here

Open `references/dv121/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
