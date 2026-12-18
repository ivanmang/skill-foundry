---
name: npu-sim-log-analysis
description: >
  Read A5 simulator and PMU evidence: log analysis over 200+ counters, pipeline timeline reconstruction, VF latency extraction, EXU/IPC analysis, UB grant analysis, VGATHER2 latency model, and the vf-to-pto-isa IPC/UB mapping tooling. Use when a kernel's measured behavior must be explained from dumps and counters instead of guessed. Not for on-device msprof profiling (npu-mixed-kernel-profiling) or roofline budgeting (skill:npu-perf-method).
relations:
  composes_with: [npu-perf-method, npu-fa-case-studies]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 22473595c30978bf32fac5d21b8e32a1cdeba10b8005ba3083dc7b4e6b996ee5
---

# npu-sim-log-analysis

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Read A5 simulator and PMU evidence: log analysis over 200+ counters, pipeline timeline reconstruction, VF latency extraction, EXU/IPC analysis, UB grant analysis, VGATHER2 latency model, and the vf-to-pto-isa IPC/UB mapping tooling. Use when a kernel's measured behavior must be explained from dumps and counters instead of guessed. Not for on-device msprof profiling (npu-mixed-kernel-profiling) or roofline budgeting (skill:npu-perf-method).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/performance/INDEX.md` | Performance Analysis & Modeling |
| `references/performance/log-analysis.md` | A5 Simulator Log Analysis |
| `references/performance/pipeline-reconstruction.md` | Pipeline Interval Reconstruction from A5 Logs |
| `references/performance/vf-latency.md` | A5 VF Latency Extraction (Pop/Retired Method) |
| `references/performance/exu-ipc-analysis.md` | EXU IPC Analysis Skill |
| `references/performance/ub-grant-analysis.md` | UB Dump Grant Analysis Skill |
| `references/performance/vgather2-latency-model.md` | VGATHER2 Latency Model (A5 vs A6) — Bank-Conflict Mathematical Predictor |
| `references/performance/a6-analysis.md` | A6 (DavidV121) Performance Analysis |
| `references/performance/vf-pto-isa-ipc-ub-mapping.md` | VF to PTO-ISA Mapping with IPC and UB Skill |
| `references/performance/gen_pipeline_svg.py` | Row index per stage (for AIC-only vs mixed layouts) |
| `references/performance/scripts/vf_pto_isa_ipc_ub_mapping.py` | Direct mapping from PTO-ISA implementation primitives in include/pto/npu/a5: |

## Start here

Open `references/performance/log-analysis.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
