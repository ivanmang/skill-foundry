---
name: npu-mixed-kernel-profiling
description: >
  Profile mixed Cube/Vector kernels on device: mark_stamp instrumentation, msprof op collection, trace.json schema notes, trace-to-swimlane SVG and stage-CSV conversion, FlashAttention stage maps, and msprof-on-simulator profiling. Use when correlating pipeline stages to code on real hardware. Not for simulator dump/PMU analysis (npu-sim-log-analysis).
relations:
  composes_with: [npu-sim-log-analysis]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 156962adcba4b2402c08444a96e67ac9bf53b577468d6c648f1ba728bc3198d7
---

# npu-mixed-kernel-profiling

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

Profile mixed Cube/Vector kernels on device: mark_stamp instrumentation, msprof op collection, trace.json schema notes, trace-to-swimlane SVG and stage-CSV conversion, FlashAttention stage maps, and msprof-on-simulator profiling. Use when correlating pipeline stages to code on real hardware. Not for simulator dump/PMU analysis (npu-sim-log-analysis).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/profiling/INDEX.md` | Mixed-Kernel Pipeline Profiling |
| `references/profiling/flash_attention_stage_map.md` | FlashAttention Profiling Stage Map |
| `references/profiling/mark_stamp_examples.md` | Mark-Stamp Instrumentation Examples |
| `references/profiling/mixed-kernel-profiling.md` | PTO Mixed-Kernel Pipeline Profiling |
| `references/profiling/scripts/trace_to_swimlane_svg.py` | -------------------------------------------------------------------------------- |
| `references/profiling/trace_schema_notes.md` | msprof `trace.json` Notes |
| `references/performance/msprof-simulator-profiling.md` | NPU msprof Simulator Profiling |

## Start here

Open `references/profiling/mixed-kernel-profiling.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
