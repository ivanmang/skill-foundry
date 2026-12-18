---
name: single-opcode-rate
description: >
  Measure one opcode's busy cycles, IPC, and warps across a thread sweep (128/256/512/1024), and draw the single-opcode/uarch chart. Use to build the uarch reference table for an ST study.
license: Apache-2.0
category: tilelang
relations:
  composes_with: [cce-opcode-burst, trace-analysis]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: 5b6c06c8028541488305fd8c2a25bafb1d5a190cdeeba9a2517f276502e33a49
---

# Single-opcode rate

Measure one opcode's busy cycles, IPC, and warps across a thread sweep (128/256/512/1024), and draw the single-opcode/uarch chart. Use to build the uarch reference table for an ST study.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/tilelang/techniques/single-opcode-rate.md` | Single-opcode rate |

## Start here

Open `references/tilelang/techniques/single-opcode-rate.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
