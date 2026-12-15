---
name: cce-opcode-burst
description: >
  Drive a hand-written CCE opcode (LDS, F2F, FFMA, STS) to its best line via the burst ladder, using the reference single-op schedules. Use when tuning a single-opcode CCE schedule against the measured floor.
license: Apache-2.0
category: tilelang
relations:
  depends_on: [single-opcode-rate]
  composes_with: [cce-run]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: 77175a102979960aa3d2f31b43e1844930a4f429537da842d580acf7cd3be3e8
---

# CCE single-opcode burst

Drive a hand-written CCE opcode (LDS, F2F, FFMA, STS) to its best line via the burst ladder, using the reference single-op schedules. Use when tuning a single-opcode CCE schedule against the measured floor.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/cce/techniques/README.md` | techniques |
| `references/cce/techniques/op-bursts.md` | Per-operator burst playbooks |
| `references/cce/techniques/simd-op-bursts.md` | SIMD per-opcode registry |
| `references/cce/techniques/single-opcode-burst.md` | CCE single-opcode burst |
| `references/cce/examples/README.md` | CCE examples |
| `references/cce/examples/f2f/README.md` | F2F single-op Schedules |
| `references/cce/examples/f2f/schedule-1.asc` | — |
| `references/cce/examples/f2f/schedule-2.asc` | — |
| `references/cce/examples/f2f/schedule-3.asc` | — |
| `references/cce/examples/f2f/schedule-4.asc` | — |
| `references/cce/examples/ffma/README.md` | FFMA single-op Schedules |
| `references/cce/examples/ffma/schedule-1.asc` | — |
| `references/cce/examples/ffma/schedule-2.asc` | — |
| `references/cce/examples/ffma/schedule-3.asc` | — |
| `references/cce/examples/lds/README.md` | LDS single-op Schedules |
| `references/cce/examples/lds/schedule-1.asc` | — |
| `references/cce/examples/lds/schedule-2.asc` | — |
| `references/cce/examples/lds/schedule-3.asc` | — |
| `references/cce/examples/lds/schedule-4.asc` | — |
| `references/cce/examples/lds/schedule-fp32-size.asc` | — |
| `references/cce/examples/sts/README.md` | STS single-op Schedules |
| `references/cce/examples/sts/schedule-1.asc` | — |

## Start here

Open `references/cce/techniques/single-opcode-burst.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
