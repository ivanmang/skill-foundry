---
name: npu-vmi-performance
description: >
  VMI (DSL) performance analysis versus CCE: the measured gap, roofline and MTE2 decomposition, regression-skill notes, and the final report. Use when diagnosing why a DSL vector kernel is slower than its CCE counterpart. Not for the instruction-level view (npu-ca-instruction-breakdown).
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 6f9c89f326b6fb9a272daa78f9c7d7019c99a2dbd0df35d5e9be0f0f797d190f
---

# npu-vmi-performance

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

VMI (DSL) performance analysis versus CCE: the measured gap, roofline and MTE2 decomposition, regression-skill notes, and the final report. Use when diagnosing why a DSL vector kernel is slower than its CCE counterpart. Not for the instruction-level view (npu-ca-instruction-breakdown).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/pto-as/vmi-performance-analysis/README.md` | VMI Performance Analysis (DSL vs CCE) |
| `references/pto-as/vmi-performance-analysis/SKILL.md` | Performance Debug Skill for PTO DSL vs CCE Kernels |
| `references/pto-as/vmi-performance-analysis/regression-skill.md` | VMI/CCE Regression Suite — Auto-Trigger on pto-vmi DSL Changes |
| `references/pto-as/vmi-performance-analysis/vmi-performance-final-report.md` | VMI/CCE Performance Analysis — Shape Variation & Bound Classification |

## Start here

Open `references/pto-as/vmi-performance-analysis/SKILL.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
