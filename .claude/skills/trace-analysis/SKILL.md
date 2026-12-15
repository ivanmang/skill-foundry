---
name: trace-analysis
description: >
  Pair a recorded trace with its numbers: get one opcode's busy cycles, draw instruction/IPC/warp figures, and lay out result tables. Use when you have a trace dump and need figures or per-opcode numbers.
license: Apache-2.0
category: tilelang
relations:
  composes_with: [cce-run, single-opcode-rate]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: dfd8658dc635724780f445d2382af761610952579eb42c3a2a9e89aca28bad52
---

# Instr IPC and Warp IPC

Pair a recorded trace with its numbers: get one opcode's busy cycles, draw instruction/IPC/warp figures, and lay out result tables. Use when you have a trace dump and need figures or per-opcode numbers.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/tools/op-busy-cycles.py` | Busy cycles for one opcode, from a paired instruction trace. |
| `references/tools/instr-ipc-plot.py` | Draw Instr IPC, Instr IPC with focus panels, or Warp IPC. |
| `references/tools/README.md` | tools |
| `references/tools/instr-ipc/export_data.py` | --origin first: rezero every event to the first kept issue so a front |
| `references/tools/instr-ipc/trace.py` | Fallback: a completion-only VF marker (a PUSHQ-pipe instruction named |
| `references/tools/instr-ipc/render.js` | — |
| `references/tools/instr-ipc/package.json` | — |
| `references/visualization/README.md` | visualization |
| `references/visualization/instr-ipc.md` | Instr IPC and Warp IPC |
| `references/visualization/ratio-chart.md` | Ratio chart (SIMT / SIMD head-to-head) |
| `references/visualization/tables.md` | Tables |

## Start here

Open `references/visualization/instr-ipc.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
