---
name: skills-library-router
description: >
  Route a task to the right skills-library entry: match a formula by signature, run an ST study, write or run TileLang/CCE bodies, measure an opcode, or draw a trace. Use first, before opening any specific skills-library skill.
license: Apache-2.0
category: tilelang
entry: true
relations:
  composes_with: [tilelang-run, cce-run, formula-block-scale, formula-column-scale, formula-dot-product, formula-group-scale-broadcast, st-analysis, stage-model, trace-analysis]
origin: library
owner: skills-library
maturity: ready
metadata:
  source: skills-library
  location: ~/skills-library
  fingerprint: c76359bc8f5235260d80fefc403c4ab22255ce801b9b88ea1a7101bfd60efbfd
---

# skills-library — read this first

Route a task to the right skills-library entry: match a formula by signature, run an ST study, write or run TileLang/CCE bodies, measure an opcode, or draw a trace. Use first, before opening any specific skills-library skill.

Imported from `skills-library` (`~/skills-library`) — reference snapshot. Run `./harness import skills-library --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/AGENTS.md` | skills-library — read this first |
| `references/HOW-TO-READ.md` | How to read this library |
| `references/README.md` | skills-library |
| `references/CONTRIBUTING.md` | Contributing |
| `references/ADDING-A-SKILL.md` | Adding a skill |

## Start here

Open `references/AGENTS.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
