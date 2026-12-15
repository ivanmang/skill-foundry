---
name: st-analysis
description: >
  Run a full ST study on a TileLang (or sibling) program: promote a working-best cell through schedule and thread stages, measure single-opcode rates, and write the note up to the head-to-head table. Use when analyzing a kernel's SIMT vs SIMD performance and writing the ANALYSIS report.
license: Apache-2.0
category: tilelang
entry: true
stages: tilelang-run, cce-run, stage-model, trace-analysis, single-opcode-rate
relations:
  depends_on: [tilelang-run]
  composes_with: [cce-run, stage-model, trace-analysis, single-opcode-rate]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: b01cdf644729edebb8d24e9595136e489b7178817622bd95e40181f16f0c2a79
---

# ST analysis

Run a full ST study on a TileLang (or sibling) program: promote a working-best cell through schedule and thread stages, measure single-opcode rates, and write the note up to the head-to-head table. Use when analyzing a kernel's SIMT vs SIMD performance and writing the ANALYSIS report.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/analyze/st-analysis/README.md` | ST analysis |
| `references/analyze/st-analysis/claims.md` | Claim rules |
| `references/analyze/st-analysis/comparison.md` | Two languages, one formula |
| `references/analyze/st-analysis/other-mode.md` | SIMT and SIMD |
| `references/analyze/st-analysis/procedure.md` | ST analysis |
| `references/analyze/st-analysis/spine.md` | ST analysis spine |
| `references/analyze/st-analysis/terms.md` | Terms |

## Start here

Open `references/analyze/st-analysis/procedure.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).

## Flow

1. `tilelang-run` (or `cce-run` for a hand-written body) — compile, launch, read counters.
2. `stage-model` — staged theoretical model, schedule patterns, roof, I-cache stall.
3. `single-opcode-rate` — per-opcode busy cycles across the thread sweep.
4. `trace-analysis` — pair the trace with numbers and draw Instr IPC / Warp IPC.
5. This skill — write `Analysis.baseline.md` and `ANALYSIS.md` up to the head-to-head table.

Start at `references/analyze/st-analysis/procedure.md`. Section order is `spine.md`.
