---
name: cce-run
description: >
  Compile, launch, and read a hand-written CCE body on Ascend, with the __simt_vf__ language reference. Use after writing a CCE body and before measuring it.
license: Apache-2.0
category: tilelang
relations:
  specializes: [run-on-ascend]
  similar_to: [tilelang-run]
  composes_with: [trace-analysis, cce-opcode-burst]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: d8816bd08d14ffa8ef76144c75189c1cbe2fa8a9166ac7ca4a22610fe18de65e
---

# Run a CCE body on Ascend

Compile, launch, and read a hand-written CCE body on Ascend, with the __simt_vf__ language reference. Use after writing a CCE body and before measuring it.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/cce/run/ascend.md` | Run a CCE body on Ascend |
| `references/cce/examples/simt-vf.md` | A __simt_vf__ body |

## Start here

Open `references/cce/run/ascend.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
