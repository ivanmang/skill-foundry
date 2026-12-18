---
name: formula-dot-product
description: >
  Write and check the dot-product formula (one sum per output row) in TileLang and hand-written CCE: signatures, SIMT spellings to write vs refuse, measured rows, and run/read recipes for both shelves. Use when the kernel sums a row or vector down to one scalar per output row.
license: Apache-2.0
category: tilelang
relations:
  similar_to: [formula-block-scale]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: 869d209bcd32172429d8178daffe027d11800bff0875448afe7f963cf71c459d
---

# dot-product

Write and check the dot-product formula (one sum per output row) in TileLang and hand-written CCE: signatures, SIMT spellings to write vs refuse, measured rows, and run/read recipes for both shelves. Use when the kernel sums a row or vector down to one scalar per output row.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/tilelang/formulas/dot-product/analyze.md` | dot-product — analyze |
| `references/tilelang/formulas/dot-product/formula.md` | dot-product |
| `references/tilelang/formulas/dot-product/measure.md` | dot-product — measured grid |
| `references/tilelang/formulas/dot-product/simt.md` | dot-product — SIMT |
| `references/cce/formulas/dot-product/analyze.md` | dot-product — CCE analyze |
| `references/cce/formulas/dot-product/formula.md` | dot-product — CCE |
| `references/cce/formulas/dot-product/measure.md` | dot-product — CCE measured |
| `references/cce/formulas/dot-product/simt.md` | dot-product — CCE SIMT |

## Start here

Open `references/tilelang/formulas/dot-product/formula.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
